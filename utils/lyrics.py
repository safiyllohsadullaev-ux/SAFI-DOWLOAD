from __future__ import annotations

import asyncio
import logging
import re
import shutil
import uuid
from pathlib import Path

from config import DOWNLOADS_DIR
from downloader import DownloadError, cleanup_result, download_media, download_song
from utils.cyrillic import to_cyrillic
from utils.validators import MediaLink, parse_media_url

logger = logging.getLogger(__name__)

_model = None
_TAG_RE = re.compile(r"<[^>]+>")
_TIME_RE = re.compile(r"\d{2}:\d{2}:\d{2}[.,]\d{3}\s+-->")
_LANG_ORDER = ("tg", "ru", "fa", "uz", "en")


def _caption_text(raw: str) -> str:
    lines: list[str] = []
    previous = ""
    for line in raw.splitlines():
        clean = _TAG_RE.sub("", line).strip()
        if not clean or clean.startswith("WEBVTT") or clean.startswith("NOTE") or clean.isdigit():
            continue
        if _TIME_RE.search(clean) or "-->" in clean:
            continue
        if clean == previous:
            continue
        previous = clean
        lines.append(clean)
    return "\n".join(lines).strip()


def _pick_caption(folder: Path) -> str:
    files = [path for path in folder.iterdir() if path.suffix.lower() in {".vtt", ".srt"}]
    if not files:
        return ""

    def rank(path: Path) -> tuple[int, str]:
        name = path.name.lower()
        for index, code in enumerate(_LANG_ORDER):
            if f".{code}." in name or name.endswith(f".{code}{path.suffix.lower()}"):
                return index, name
        return len(_LANG_ORDER), name

    best = sorted(files, key=rank)[0]
    return _caption_text(best.read_text(encoding="utf-8", errors="ignore"))


def _download_captions(url: str, folder: Path) -> str:
    import yt_dlp

    opts = {
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": list(_LANG_ORDER),
        "subtitlesformat": "vtt/srt/best",
        "outtmpl": str(folder / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 60,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(url, download=True)
    return _pick_caption(folder)


def transcribe(path: Path) -> str:
    global _model
    from faster_whisper import WhisperModel

    if _model is None:
        _model = WhisperModel("base", device="cpu", compute_type="int8")
    segments, _info = _model.transcribe(str(path), vad_filter=False, beam_size=1)
    return " ".join(segment.text.strip() for segment in segments if segment.text.strip()).strip()


async def _text_from_result(result) -> str:
    if not result.files:
        raise DownloadError("no_lyrics")
    heard = await asyncio.to_thread(transcribe, result.files[0].path)
    if len(heard) < 2:
        raise DownloadError("no_lyrics")
    return to_cyrillic(heard)


async def lyrics_from_link(link: MediaLink) -> str:
    folder = DOWNLOADS_DIR / f"text_{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        try:
            written = await asyncio.to_thread(_download_captions, link.url, folder)
        except Exception:
            logger.info("No captions for %s", link.url)
            written = ""
        if len(written) >= 12:
            return to_cyrillic(written)
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    result = await download_media(link, audio_only=True)
    try:
        return await _text_from_result(result)
    finally:
        cleanup_result(result)


async def lyrics_from_query(query: str) -> str:
    result = await download_song(query)
    try:
        return await _text_from_result(result)
    finally:
        cleanup_result(result)


async def lyrics_from_file(path: Path) -> str:
    heard = await asyncio.to_thread(transcribe, path)
    if len(heard) < 2:
        raise DownloadError("no_lyrics")
    return to_cyrillic(heard)


def parsed_link(text: str) -> MediaLink | None:
    return parse_media_url(text)
