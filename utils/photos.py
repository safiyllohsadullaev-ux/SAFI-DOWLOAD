from __future__ import annotations

import json
import logging
import re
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
_BAD_TITLE = ("bomb", "accident", "demolished", "wreckage", "funeral", "obituary")
_SUBJECT_WORDS = {
    "car": ("car", "automobile", "vehicle"),
    "person": ("person", "human", "anatomy", "body", "skeleton"),
    "bird": ("bird", "avian"),
    "house": ("house", "building", "home"),
    "airplane": ("airplane", "aircraft", "aeroplane", "plane"),
    "rocket": ("rocket", "missile"),
    "rifle": ("rifle", "ar-15", "ar15", "firearm"),
    "pistol": ("pistol", "handgun", "1911"),
    "animal": ("animal",),
    "cat": ("cat",),
    "dog": ("dog",),
    "tree": ("tree",),
}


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


def _has_word(name: str, word: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", name) is not None


def is_exploded_view(title: str, phrase: str) -> bool:
    name = title.lower().replace("file:", "")
    if any(mark in name for mark in _BAD_TITLE):
        return False
    parts_picture = (
        "exploded view" in name
        or "cutaway" in name
        or "disassembled" in name
        or "parts laid out" in name
        or "expl-" in name
        or name.startswith("exploded ")
    )
    if not parts_picture:
        return False
    words = _SUBJECT_WORDS.get(phrase, tuple(phrase.split()))
    return any(_has_word(name, word) for word in words)


_PART_WORDS = (
    "motor",
    "engine",
    "brake",
    "cockpit",
    "wheel",
    "battery",
    "alternator",
    "gearbox",
    "suspension",
    "seat",
)


def exploded_rank(title: str, phrase: str) -> tuple:
    name = title.lower().replace("file:", "")
    part = 1 if any(_has_word(name, word) for word in _PART_WORDS) else 0
    whole = 0 if "exploded view" in name or name.startswith("exploded ") else 1
    subject = 0 if any(_has_word(name, word) for word in _SUBJECT_WORDS.get(phrase, (phrase,))) else 1
    return (part, whole, subject, name)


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


def _commons(query: str) -> list[dict]:
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": query,
            "gsrnamespace": "6",
            "gsrlimit": "20",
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


_EXTRA_LOOKUPS = {
    "car": ("exploded view automobile",),
    "person": ("human anatomy exploded view", "exploded view anatomy"),
}


def real_photo_bytes(query: str) -> bytes | None:
    for phrase in search_phrases(query):
        lookups = (f"{phrase} exploded view", f"exploded view of {phrase}", *_EXTRA_LOOKUPS.get(phrase, ()))
        found: list[dict] = []
        for lookup in lookups:
            for item in _commons(lookup):
                title = str(item.get("title") or "")
                if not is_exploded_view(title, phrase) or pick_photo([item]) is None:
                    continue
                found.append(item)
        found.sort(key=lambda item: exploded_rank(str(item.get("title") or ""), phrase))
        for item in found:
            data = _load(str(item["url"]))
            if data:
                return data
    return None
