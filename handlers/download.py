from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from html import escape
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message

import config
from callbacks import DownloadModeCB
from config import (
    DOWNLOADS_DIR,
    is_admin,
    telegram_send_limit_bytes,
)
from database import db
from downloader import DownloadError, cleanup_result, download_media, download_song, user_lock
from i18n import t
from keyboards import download_menu, main_menu
from states import DownloadStates
from utils.helpers import format_size
from utils.lyrics import lyrics_from_file, lyrics_from_link, lyrics_from_query, parsed_link
from utils.rate_limit import limiter
from utils.validators import looks_like_url, parse_media_url

logger = logging.getLogger(__name__)
router = Router(name="download")


def _download_meta(parsed, size_bytes: int = 0) -> dict:
    if parsed is None:
        return {}
    return {
        "source_url": parsed.url,
        "platform": parsed.platform,
        "title": parsed.shortcode or parsed.url,
        "size_bytes": size_bytes,
    }


async def _mapped_error(lang: str, code: str, extra: dict | None = None) -> str:
    extra = extra or {}
    if code in {"generic", "server"}:
        custom = (await db.get_setting("error_message")).strip()
        if custom:
            return custom
    try:
        return t(lang, f"errors.{code}", **extra)
    except Exception:
        return t(lang, "errors.generic")


def _song_query(text: str) -> str | None:
    query = " ".join(text.split())
    if not 2 <= len(query) <= 120:
        return None
    if not any(ch.isalnum() for ch in query):
        return None
    return query


def _is_menu(text: str) -> bool:
    return any(text.startswith(mark) for mark in ("📥", "📊", "🌐", "ℹ️", "👤", "🛠"))


def _caption(lang: str, media_type: str, index: int, total: int, title: str = "") -> str:
    if media_type == "audio":
        return t(lang, "download.caption_audio", title=title or "—")
    if media_type == "carousel":
        return t(lang, "download.caption_carousel", index=index, total=total)
    key = f"download.caption_{media_type}"
    try:
        return t(lang, key)
    except Exception:
        return t(lang, "download.caption_video")


def _upload(path: Path):
    """Local Bot API reads the file from disk, so a 1 GB video is not capped at 50 MB."""
    if config.TELEGRAM_API_URL:
        return "file:///" + path.resolve().as_posix()
    return FSInputFile(path)


async def _send_media(bot: Bot, chat_id: int, media, caption: str, title: str = "") -> bool:
    path = media.path.resolve()
    size = path.stat().st_size
    if size > telegram_send_limit_bytes():
        return False
    try:
        if media.kind == "audio":
            try:
                await bot.send_audio(chat_id, _upload(path), caption=caption, title=(title or path.stem)[:64])
            except TelegramBadRequest:
                await bot.send_document(chat_id, _upload(path), caption=caption)
        elif media.kind == "photo":
            try:
                await bot.send_photo(chat_id, _upload(path), caption=caption)
            except TelegramBadRequest:
                await bot.send_document(chat_id, _upload(path), caption=caption)
        else:
            try:
                await bot.send_video(chat_id, _upload(path), caption=caption, supports_streaming=True)
            except TelegramBadRequest:
                await bot.send_document(chat_id, _upload(path), caption=caption)
        return True
    except TelegramBadRequest as exc:
        logger.warning("Telegram rejected media %s: %s", path.name, exc)
        return False


@router.message(F.text.func(lambda text: bool(text) and "Download" in text and text.startswith("📥")))
async def prompt_download(message: Message, lang: str, state: FSMContext) -> None:
    await state.clear()
    await message.answer(t(lang, "download.choose"), reply_markup=download_menu(lang))


@router.callback_query(DownloadModeCB.filter())
async def choose_download(callback: CallbackQuery, callback_data: DownloadModeCB, lang: str, state: FSMContext) -> None:
    await callback.answer()
    if callback_data.mode == "video":
        await state.set_state(DownloadStates.video)
        if callback.message:
            await callback.message.answer(t(lang, "download.video_prompt"))
        return
    if callback_data.mode == "music":
        await state.set_state(DownloadStates.music)
        if callback.message:
            await callback.message.answer(t(lang, "download.music_prompt"))
        return
    if callback_data.mode == "text":
        await state.set_state(DownloadStates.text)
        if callback.message:
            await callback.message.answer(t(lang, "download.text_prompt"))
        return
    await state.clear()
    if callback.message:
        await callback.message.answer(
            t(lang, "start.choose"),
            reply_markup=main_menu(lang, callback.from_user.id if callback.from_user else None),
        )


@router.message(DownloadStates.video, F.text, ~F.text.startswith("/"))
async def handle_video_mode(message: Message, lang: str, db_user: dict, bot: Bot) -> None:
    text = (message.text or "").strip()
    if _is_menu(text):
        return
    if not looks_like_url(text):
        await message.answer(t(lang, "download.need_link"))
        return
    await process_link(message, lang, db_user, bot, text, audio_only=False)


@router.message(DownloadStates.music, F.text, ~F.text.startswith("/"))
async def handle_music_mode(message: Message, lang: str, db_user: dict, bot: Bot) -> None:
    text = (message.text or "").strip()
    if _is_menu(text):
        return
    user = message.from_user
    name = escape(((user.first_name if user else "") or "").strip()) or "—"
    if looks_like_url(text):
        await run_download(bot, message.chat.id, lang, db_user, name, text, audio_only=True)
        return
    query = _song_query(text)
    if query is None:
        await message.answer(t(lang, "download.need_song"))
        return
    await run_song(bot, message.chat.id, lang, db_user, name, query)


def _incoming_media(message: Message):
    for item in (message.video, message.audio, message.voice, message.video_note):
        if item is not None:
            return item
    document = message.document
    if document is not None and (document.mime_type or "").startswith(("audio/", "video/")):
        return document
    return None


async def _send_lyrics(bot: Bot, chat_id: int, lang: str, body: str) -> None:
    payload = f"{t(lang, 'download.lyrics_ready')}\n\n{body}"
    for start in range(0, len(payload), 3800):
        await bot.send_message(chat_id, payload[start : start + 3800], parse_mode=None)


async def _guarded(bot: Bot, chat_id: int, lang: str, db_user: dict, name: str):
    user_id = db_user["telegram_id"]
    if not await db.downloads_enabled() and not is_admin(user_id):
        await bot.send_message(chat_id, t(lang, "errors.downloads_disabled"))
        return None
    wait = limiter.hit(user_id)
    if wait:
        await bot.send_message(chat_id, t(lang, "errors.rate_limit", seconds=int(wait)))
        return None
    lock = user_lock(user_id)
    if lock.locked():
        await bot.send_message(chat_id, t(lang, "errors.busy"))
        return None
    status = await bot.send_message(chat_id, t(lang, "download.wait", name=name))
    return user_id, lock, status


async def _deliver_lyrics(bot, chat_id, lang, user_id, status, producer) -> None:
    try:
        body = await producer()
        try:
            await status.delete()
        except TelegramBadRequest:
            pass
        await _send_lyrics(bot, chat_id, lang, body)
        await db.add_log(user_id, "download_success", "lyrics")
    except DownloadError as exc:
        try:
            await status.edit_text(await _mapped_error(lang, exc.code, exc.extra))
        except TelegramBadRequest:
            await bot.send_message(chat_id, await _mapped_error(lang, exc.code, exc.extra))
    except Exception:
        logger.exception("Lyrics failed")
        await bot.send_message(chat_id, await _mapped_error(lang, "generic"))


@router.message(DownloadStates.text, F.video | F.audio | F.voice | F.video_note | F.document)
async def handle_text_file(message: Message, lang: str, db_user: dict, bot: Bot) -> None:
    media = _incoming_media(message)
    if media is None:
        await message.answer(t(lang, "download.text_prompt"))
        return
    if getattr(media, "file_size", 0) and media.file_size > 20 * 1024 * 1024 and not config.TELEGRAM_API_URL:
        await message.answer(t(lang, "errors.file_incoming"))
        return
    user = message.from_user
    name = escape(((user.first_name if user else "") or "").strip()) or "—"
    ready = await _guarded(bot, message.chat.id, lang, db_user, name)
    if ready is None:
        return
    user_id, lock, status = ready
    folder = DOWNLOADS_DIR / f"text_{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=True)
    suffix = Path(getattr(media, "file_name", "") or "media.bin").suffix or ".bin"
    dest = folder / f"media{suffix}"

    async def produce():
        await bot.download(media, destination=dest)
        return await lyrics_from_file(dest)

    async with lock:
        try:
            await _deliver_lyrics(bot, message.chat.id, lang, user_id, status, produce)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


@router.message(DownloadStates.text, F.text, ~F.text.startswith("/"))
async def handle_text_mode(message: Message, lang: str, db_user: dict, bot: Bot) -> None:
    text = (message.text or "").strip()
    if _is_menu(text):
        return
    user = message.from_user
    name = escape(((user.first_name if user else "") or "").strip()) or "—"
    link = parsed_link(text) if looks_like_url(text) else None
    if looks_like_url(text):
        if link is None or link.kind in {"stories", "unsupported"}:
            await message.answer(t(lang, "errors.invalid_link"))
            return
        ready = await _guarded(bot, message.chat.id, lang, db_user, name)
        if ready is None:
            return
        user_id, lock, status = ready
        async with lock:
            await _deliver_lyrics(bot, message.chat.id, lang, user_id, status, lambda: lyrics_from_link(link))
        return
    query = _song_query(text)
    if query is None:
        await message.answer(t(lang, "download.text_prompt"))
        return
    ready = await _guarded(bot, message.chat.id, lang, db_user, name)
    if ready is None:
        return
    user_id, lock, status = ready
    async with lock:
        await _deliver_lyrics(bot, message.chat.id, lang, user_id, status, lambda: lyrics_from_query(query))


@router.message(StateFilter(None), F.text, ~F.text.startswith("/"))
async def handle_text(message: Message, lang: str, db_user: dict, bot: Bot) -> None:
    text = (message.text or "").strip()
    if _is_menu(text):
        return
    if looks_like_url(text):
        await process_link(message, lang, db_user, bot, text, audio_only=False)
        return
    query = _song_query(text)
    if query is None:
        await message.answer(t(lang, "errors.invalid_link"))
        return
    user = message.from_user
    name = escape(((user.first_name if user else "") or "").strip()) or "—"
    await run_song(bot, message.chat.id, lang, db_user, name, query)


async def process_link(
    message: Message,
    lang: str,
    db_user: dict,
    bot: Bot,
    text: str,
    *,
    audio_only: bool = False,
) -> None:
    user = message.from_user
    name = escape(((user.first_name if user else "") or "").strip()) or "—"
    await run_download(bot, message.chat.id, lang, db_user, name, text, audio_only=audio_only)


async def _finish_download(bot, chat_id, lang, user_id, status_msg, result, meta, say, source: str) -> None:
    sent = 0
    total = len(result.files)
    for index, media in enumerate(result.files, start=1):
        caption = _caption(lang, result.media_type, index, total, result.title)
        if media.path.stat().st_size > telegram_send_limit_bytes():
            await say(
                t(
                    lang,
                    "errors.file_too_big",
                    size=format_size(media.path.stat().st_size),
                    limit=str(telegram_send_limit_bytes() // (1024 * 1024)),
                )
            )
            continue
        sent += 1 if await _send_media(bot, chat_id, media, caption, result.title) else 0
        if index < total:
            await asyncio.sleep(0.35)
    if sent == 0:
        await db.add_download(user_id, result.media_type, "failed", **meta)
        await db.add_log(user_id, "download_failed", source)
        await status_msg.edit_text(t(lang, "errors.no_media"))
        return
    meta = {**meta, "size_bytes": sum(media.path.stat().st_size for media in result.files)}
    if result.title:
        meta["title"] = result.title
    await db.add_download(user_id, result.media_type, "success", **meta)
    await db.add_log(user_id, "download_success", f"{result.media_type} {source}")
    try:
        await status_msg.delete()
    except TelegramBadRequest:
        pass
    await say(t(lang, "download.success"))


async def _fail_download(lang, user_id, status_msg, say, media_label, meta, exc: DownloadError, source: str) -> None:
    extra = dict(exc.extra)
    if exc.code == "file_too_big":
        extra.setdefault("size", extra.get("size", "—"))
        extra.setdefault("limit", str(telegram_send_limit_bytes() // (1024 * 1024)))
    await db.add_download(user_id, media_label, "failed", **meta)
    await db.add_log(user_id, "download_failed", f"{exc.code} {source}")
    try:
        await status_msg.edit_text(await _mapped_error(lang, exc.code, extra))
    except TelegramBadRequest:
        await say(await _mapped_error(lang, exc.code, extra))


async def run_song(
    bot: Bot,
    chat_id: int,
    lang: str,
    db_user: dict,
    name: str,
    query: str,
) -> None:
    async def say(body: str):
        return await bot.send_message(chat_id, body)

    user_id = db_user["telegram_id"]
    if not await db.downloads_enabled() and not is_admin(user_id):
        await say(t(lang, "errors.downloads_disabled"))
        return
    wait = limiter.hit(user_id)
    if wait:
        await say(t(lang, "errors.rate_limit", seconds=int(wait)))
        return
    lock = user_lock(user_id)
    if lock.locked():
        await say(t(lang, "errors.busy"))
        return
    status_msg = await say(t(lang, "download.wait", name=name))
    result = None
    meta = {"source_url": query, "platform": "youtube", "title": query, "size_bytes": 0}
    async with lock:
        try:
            result = await download_song(query)
            await _finish_download(bot, chat_id, lang, user_id, status_msg, result, meta, say, query)
        except DownloadError as exc:
            await _fail_download(lang, user_id, status_msg, say, "audio", meta, exc, query)
        except TelegramNetworkError:
            await db.add_download(user_id, "audio", "failed", **meta)
            await db.add_log(user_id, "download_failed", "network")
            await say(t(lang, "errors.network"))
        except Exception:
            logger.exception("Song search failed")
            await db.add_download(user_id, "audio", "failed", **meta)
            await db.add_log(user_id, "download_failed", "unexpected")
            await say(await _mapped_error(lang, "generic"))
        finally:
            cleanup_result(result)


async def run_download(
    bot: Bot,
    chat_id: int,
    lang: str,
    db_user: dict,
    name: str,
    text: str,
    *,
    audio_only: bool = False,
) -> None:
    async def say(body: str):
        return await bot.send_message(chat_id, body)

    user_id = db_user["telegram_id"]
    if not await db.downloads_enabled() and not is_admin(user_id):
        await say(t(lang, "errors.downloads_disabled"))
        return

    wait = limiter.hit(user_id)
    if wait:
        await say(t(lang, "errors.rate_limit", seconds=int(wait)))
        return

    parsed = parse_media_url(text)
    if parsed is None:
        await say(t(lang, "errors.invalid_link"))
        await db.add_download(user_id, "unknown", "failed", **_download_meta(parsed))
        await db.add_log(user_id, "link_error", "invalid_link")
        return
    if parsed.kind == "stories":
        await say(t(lang, "errors.stories"))
        await db.add_download(user_id, "stories", "failed", **_download_meta(parsed))
        await db.add_log(user_id, "link_error", "stories")
        return
    if parsed.kind == "unsupported":
        await say(t(lang, "errors.unsupported_link"))
        await db.add_download(user_id, parsed.platform, "failed", **_download_meta(parsed))
        await db.add_log(user_id, "link_error", f"unsupported:{parsed.platform}")
        return

    lock = user_lock(user_id)
    if lock.locked():
        await say(t(lang, "errors.busy"))
        return

    status_msg = await say(t(lang, "download.wait", name=name))
    result = None
    media_label = parsed.platform
    async with lock:
        try:
            result = await download_media(parsed, audio_only=audio_only)
            media_label = result.media_type
            await _finish_download(
                bot,
                chat_id,
                lang,
                user_id,
                status_msg,
                result,
                _download_meta(parsed),
                say,
                parsed.url,
            )
        except DownloadError as exc:
            await _fail_download(
                lang,
                user_id,
                status_msg,
                say,
                media_label,
                _download_meta(parsed),
                exc,
                parsed.url,
            )
        except TelegramNetworkError:
            await db.add_download(user_id, media_label, "failed", **_download_meta(parsed))
            await db.add_log(user_id, "download_failed", "network")
            await say(t(lang, "errors.network"))
        except Exception:
            logger.exception("Download handler failed")
            await db.add_download(user_id, media_label, "failed", **_download_meta(parsed))
            await db.add_log(user_id, "download_failed", "unexpected")
            await say(await _mapped_error(lang, "generic"))
        finally:
            cleanup_result(result)
