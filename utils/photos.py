from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

_FILLER = {
    "акс",
    "акси",
    "расм",
    "расми",
    "фото",
    "photo",
    "image",
    "picture",
}
_WORDS = {
    "мошин": "car",
    "moshin": "car",
    "mashin": "car",
    "машина": "car",
    "автомобиль": "car",
    "одам": "person",
    "odam": "person",
    "инсон": "person",
    "человек": "person",
    "парранда": "bird",
    "paranda": "bird",
    "птица": "bird",
    "хона": "house",
    "khona": "house",
    "hona": "house",
    "дом": "house",
    "самолёт": "airplane",
    "самолет": "airplane",
    "samalyot": "airplane",
    "samolyot": "airplane",
    "тайёра": "airplane",
    "ракета": "rocket",
    "raketa": "rocket",
    "автомат": "rifle",
    "avtomat": "rifle",
    "пистолет": "pistol",
    "pistolet": "pistol",
    "ҳайвон": "animal",
    "хайвон": "animal",
    "hayvon": "animal",
    "животное": "animal",
    "гурба": "cat",
    "саг": "dog",
    "дарахт": "tree",
}
_SKIP_EXT = (".svg", ".gif", ".pdf", ".tif", ".tiff")


def search_phrases(text: str) -> list[str]:
    words: list[str] = []
    for raw in text.split():
        word = raw.casefold().strip(".,!?:;\"'«»")
        if word and word not in _FILLER:
            words.append(word)
    if not words:
        return []
    phrases: list[str] = []
    mapped: list[str] = []
    known = True
    for word in words:
        english = _WORDS.get(word)
        if english is None:
            known = False
            break
        mapped.append(english)
    if known:
        phrases.append(" ".join(mapped))
    original = " ".join(words)
    if original not in phrases:
        phrases.append(original)
    return phrases


def pick_photo(items: list[dict]) -> dict | None:
    for item in items:
        url = str(item.get("url") or "")
        lower = url.lower()
        mime = str(item.get("mime") or "").lower()
        title = str(item.get("title") or "").lower()
        if not lower.startswith("https://"):
            continue
        if any(lower.split("?", 1)[0].endswith(ext) for ext in _SKIP_EXT):
            continue
        if mime and (not mime.startswith("image/") or "svg" in mime):
            continue
        if any(mark in title for mark in ("logo", "icon", "flag", "coat of arms", "map of")):
            continue
        width = int(item.get("width") or 0)
        if width and width < 400:
            continue
        return item
    return None


def _get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "SAFIDownloader/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8", "ignore"))


def _openverse(query: str) -> list[dict]:
    url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(
        {"q": query, "category": "photograph", "page_size": "8"}
    )
    try:
        payload = _get_json(url)
    except Exception as exc:
        logger.info("Photo search failed for %s: %s", query, type(exc).__name__)
        return []
    items = []
    for result in payload.get("results") or []:
        if not isinstance(result, dict):
            continue
        items.append(
            {
                "url": result.get("url") or "",
                "mime": "",
                "width": result.get("width") or 0,
                "title": result.get("title") or "",
            }
        )
    return items


def _commons(query: str) -> list[dict]:
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": query,
            "gsrnamespace": "6",
            "gsrlimit": "8",
            "prop": "imageinfo",
            "iiprop": "url|mime|size",
            "iiurlwidth": "1280",
        }
    )
    try:
        payload = _get_json(url)
    except Exception as exc:
        logger.info("Commons search failed for %s: %s", query, type(exc).__name__)
        return []
    pages = (payload.get("query") or {}).get("pages") or {}
    items = []
    for page in pages.values():
        if not isinstance(page, dict):
            continue
        info = (page.get("imageinfo") or [{}])[0]
        items.append(
            {
                "url": info.get("thumburl") or info.get("url") or "",
                "mime": info.get("mime") or "",
                "width": info.get("thumbwidth") or 0,
                "title": page.get("title") or "",
            }
        )
    return items


def _load(url: str) -> bytes | None:
    request = urllib.request.Request(url, headers={"User-Agent": "SAFIDownloader/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            mime = (response.headers.get("Content-Type") or "").lower()
            if mime and (not mime.startswith("image/") or "svg" in mime):
                return None
            data = response.read(7_000_000)
    except Exception as exc:
        logger.info("Photo download failed: %s", type(exc).__name__)
        return None
    if len(data) < 8000 or data[:4] == b"<svg" or data[:5].lower() == b"<?xml":
        return None
    if data[:3] != b"\xff\xd8\xff" and data[:8] != b"\x89PNG\r\n\x1a\n" and data[:4] != b"RIFF":
        return None
    return data


def real_photo_bytes(query: str) -> bytes | None:
    for phrase in search_phrases(query):
        for source in (_openverse, _commons):
            for item in source(phrase):
                chosen = pick_photo([item])
                if chosen is None:
                    continue
                data = _load(str(chosen["url"]))
                if data:
                    return data
    return None
