from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from config import DOWNLOADS_DIR
from downloader import DownloadError
from utils.cyrillic import to_lyrics_cyrillic
from utils.validators import MediaLink, parse_media_url

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_TIME_RE = re.compile(r"\d{2}:\d{2}:\d{2}[.,]\d{3}\s+-->")
_LANG_ORDER = ("tg", "ru", "fa", "uz", "en")
_NOISE_RE = re.compile(
    r"[\[(][^)\]]*(?:slowed|sped\s*up|reverb|remix|official|audio|video|lyric|nightcore|bass)[^)\]]*[\])]",
    re.IGNORECASE,
)
_STOP = {
    "a", "the", "de", "da", "do", "dos", "das", "official", "video", "audio",
    "lyrics", "lyric", "slowed", "remix", "reverb",
}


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
    best_text = ""
    best_key = (len(_LANG_ORDER) + 1, 0)
    for path in folder.iterdir():
        if path.suffix.lower() not in {".vtt", ".srt"}:
            continue
        text = _caption_text(path.read_text(encoding="utf-8", errors="ignore"))
        if len(text) < 12:
            continue
        name = path.name.lower()
        rank = len(_LANG_ORDER)
        for index, code in enumerate(_LANG_ORDER):
            if f".{code}." in name or name.endswith(f".{code}{path.suffix.lower()}"):
                rank = index
                break
        key = (rank, -len(text))
        if key < best_key:
            best_key = key
            best_text = text
    return best_text


def _norm(text: str) -> str:
    from utils.cyrillic import _FOLD

    text = _NOISE_RE.sub(" ", text.lower().translate(_FOLD))
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _tokens(text: str) -> list[str]:
    return [tok for tok in _norm(text).split() if len(tok) >= 2 and tok not in _STOP]


def _plain_from_item(item: dict) -> str:
    plain = (item.get("plainLyrics") or "").strip()
    if plain:
        return plain
    lines: list[str] = []
    for line in (item.get("syncedLyrics") or "").splitlines():
        clean = re.sub(r"^\[\d+:\d+(?:\.\d+)?\]\s*", "", line).strip()
        if clean:
            lines.append(clean)
    return "\n".join(lines).strip()


def pick_written_lyrics(items: list, query: str) -> str:
    want = _tokens(query)
    if not want:
        return ""
    if len(want) < 2:
        exact: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            lyrics = _plain_from_item(item)
            if len(lyrics) < 20:
                continue
            if _tokens(item.get("trackName") or "") == want:
                exact.append(lyrics)
        unique = list(dict.fromkeys(exact))
        return unique[0] if len(unique) == 1 else ""
    phrase = " ".join(want)
    best = ""
    best_score: tuple[int, int] | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        lyrics = _plain_from_item(item)
        if len(lyrics) < 20:
            continue
        hay = _tokens(f"{item.get('trackName') or ''} {item.get('artistName') or ''}")
        if any(tok not in set(hay) for tok in want):
            continue
        track = " ".join(_tokens(item.get("trackName") or ""))
        score = (0 if phrase in track or phrase in " ".join(hay) else 1, len(hay))
        if best_score is None or score < best_score:
            best_score = score
            best = lyrics
    return best


def fetch_written_lyrics(query: str) -> str:
    clean = " ".join(_NOISE_RE.sub(" ", query).split())
    if len(clean) < 2:
        return ""
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": clean})
    request = urllib.request.Request(url, headers={"User-Agent": "SAFIDownloader/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8", "ignore"))
    except Exception as exc:
        logger.info("Lyrics lookup failed for %s: %s", clean, type(exc).__name__)
        return ""
    if not isinstance(payload, list):
        return ""
    return pick_written_lyrics(payload, clean)


def _download_captions(url: str, folder: Path) -> tuple[str, str]:
    import yt_dlp

    opts = {
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": False,
        "subtitleslangs": ["all"],
        "subtitlesformat": "vtt/srt/best",
        "outtmpl": str(folder / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 60,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True) or {}
    title = ""
    if isinstance(info, dict):
        title = info.get("title") or ""
        entries = info.get("entries") or []
        first = next((item for item in entries if isinstance(item, dict)), None)
        if first and first.get("title"):
            title = first["title"]
    return _pick_caption(folder), str(title or "")


async def _written_or_captions(url: str) -> tuple[str, str]:
    folder = DOWNLOADS_DIR / f"text_{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        try:
            caption, title = await asyncio.to_thread(_download_captions, url, folder)
        except Exception:
            logger.info("No captions for %s", url)
            caption, title = "", ""
        if len(caption) >= 12:
            return caption, title
        looked = await asyncio.to_thread(fetch_written_lyrics, title) if title else ""
        return looked, title
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def lyrics_from_link(link: MediaLink) -> str:
    written, _title = await _written_or_captions(link.url)
    if len(written) >= 12:
        return to_lyrics_cyrillic(written)
    raise DownloadError("no_lyrics")


async def lyrics_from_query(query: str) -> str:
    written = await asyncio.to_thread(fetch_written_lyrics, query)
    if len(written) >= 12:
        return to_lyrics_cyrillic(written)
    clean = " ".join(query.replace("(", " ").replace(")", " ").replace("[", " ").replace("]", " ").split())
    written, _title = await _written_or_captions(f"ytsearch1:{clean}")
    if len(written) >= 12:
        return to_lyrics_cyrillic(written)
    raise DownloadError("no_lyrics")


async def lyrics_from_file(path: Path, hint: str = "") -> str:
    del path
    written = await asyncio.to_thread(fetch_written_lyrics, hint) if hint.strip() else ""
    if len(written) >= 12:
        return to_lyrics_cyrillic(written)
    raise DownloadError("no_lyrics")


def parsed_link(text: str) -> MediaLink | None:
    return parse_media_url(text)
