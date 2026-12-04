from __future__ import annotations

import asyncio
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, Message

from config import is_admin
from database import db
from downloader import user_lock
from i18n import t
from states import ImageStates
from utils.photos import real_photo_bytes
from utils.rate_limit import limiter

router = Router(name="image")

_MENU = ("📥", "📊", "🌐", "ℹ️", "👤", "🛠", "🖼")


def _is_photo_button(text: str | None) -> bool:
    return bool(text) and text.startswith("🖼") and "Photo" in text


def _is_search_text(text: str | None) -> bool:
    return bool(text) and not text.startswith("/") and not text.startswith(_MENU)


@router.message(F.text.func(_is_photo_button))
async def prompt_photo(message: Message, lang: str, state: FSMContext) -> None:
    await state.set_state(ImageStates.query)
    await message.answer(t(lang, "image.prompt"))


@router.message(ImageStates.query, F.text.func(_is_search_text))
async def send_real_photo(message: Message, lang: str, db_user: dict) -> None:
    query = " ".join((message.text or "").split())
    if not 2 <= len(query) <= 80 or not any(ch.isalpha() for ch in query):
        await message.answer(t(lang, "image.prompt"))
        return
    user_id = db_user["telegram_id"]
    if not await db.downloads_enabled() and not is_admin(user_id):
        await message.answer(t(lang, "errors.downloads_disabled"))
        return
    wait = limiter.hit(user_id)
    if wait:
        await message.answer(t(lang, "errors.rate_limit", seconds=int(wait)))
        return
    lock = user_lock(user_id)
    if lock.locked():
        await message.answer(t(lang, "errors.busy"))
        return
    status = await message.answer(t(lang, "image.wait"))
    async with lock:
        data = await asyncio.to_thread(real_photo_bytes, query)
        try:
            await status.delete()
        except Exception:
            pass
        if not data:
            await message.answer(t(lang, "errors.no_photo"))
            return
        safe = escape(query.replace("{", "").replace("}", ""))
        await message.answer_photo(
            BufferedInputFile(data, filename="photo.jpg"),
            caption=t(lang, "image.caption", query=safe),
        )
        await db.add_log(user_id, "download_success", "photo")
