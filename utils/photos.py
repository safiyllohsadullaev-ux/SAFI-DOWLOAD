from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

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
    "мошини": "car",
    "moshin": "car",
    "moshini": "car",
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
    "sag": "dog",
    "калашников": "kalashnikov",
    "kalashnikov": "kalashnikov",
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
    mapped = [_WORDS.get(word, word) for word in words]
    phrase = " ".join(mapped)
    original = " ".join(words)
    phrases = [phrase]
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
        or _has_word(name, "exploded")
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
        if any(host in lower for host in _STOCK):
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


_STOCK = ("shutterstock", "gettyimages", "istockphoto", "alamy", "dreamstime", "depositphotos")


def _openverse(query: str) -> list[dict]:
    url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({"q": query, "page_size": "12"})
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


def _duckduckgo(query: str) -> list[dict]:
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        page_url = "https://duckduckgo.com/?" + urllib.parse.urlencode({"q": query, "iax": "images", "ia": "images"})
        with opener.open(urllib.request.Request(page_url, headers=headers), timeout=20) as response:
            page = response.read().decode("utf-8", "ignore")
        match = re.search(r"vqd=([0-9-]+)", page) or re.search(r'vqd="([^"]+)"', page)
        if match is None:
            return []
        image_url = "https://duckduckgo.com/i.js?" + urllib.parse.urlencode(
            {"q": query, "vqd": match.group(1), "o": "json", "l": "us-en", "p": "1"}
        )
        with opener.open(
            urllib.request.Request(image_url, headers={**headers, "Referer": "https://duckduckgo.com/"}),
            timeout=20,
        ) as response:
            payload = json.loads(response.read().decode("utf-8", "ignore"))
    except Exception as exc:
        logger.info("Image search failed for %s: %s", query, type(exc).__name__)
        return []
    items = []
    for result in payload.get("results") or []:
        if not isinstance(result, dict):
            continue
        items.append(
            {
                "url": result.get("image") or "",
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


def _as_jpeg(data: bytes) -> bytes | None:
    if len(data) < 8000:
        return None
    if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n":
        return data
    if data[:4] != b"RIFF":
        return None
    from downloader import _ffmpeg_path

    ffmpeg = _ffmpeg_path()
    if not ffmpeg:
        return None
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "in.webp"
        target = Path(folder) / "out.jpg"
        source.write_bytes(data)
        subprocess.run(
            [ffmpeg, "-y", "-i", str(source), "-frames:v", "1", str(target)],
            capture_output=True,
            timeout=30,
        )
        if target.exists() and target.stat().st_size >= 8000:
            return target.read_bytes()
    return None


def _draw_exploded(phrase: str) -> bytes | None:
    prompt = (
        f"exploded view of one {phrase}, all main parts separated and floating, "
        "white background, photorealistic technical diagram, no text"
    )
    payload = json.dumps(
        {
            "prompt": prompt,
            "params": {"width": 512, "height": 512, "steps": 20, "n": 1},
            "nsfw": False,
            "censor_nsfw": True,
            "r2": True,
        }
    ).encode()
    request = urllib.request.Request(
        "https://stablehorde.net/api/v2/generate/async",
        data=payload,
        headers={
            "apikey": "0000000000",
            "Content-Type": "application/json",
            "Client-Agent": "SAFIDownloader:1.0",
            "User-Agent": "SAFIDownloader/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            job_id = json.loads(response.read().decode("utf-8", "ignore")).get("id")
    except Exception as exc:
        logger.info("Image draw failed: %s", type(exc).__name__)
        return None
    if not job_id:
        return None
    deadline = time.time() + 90
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"https://stablehorde.net/api/v2/generate/check/{job_id}",
                timeout=20,
            ) as response:
                state = json.loads(response.read().decode("utf-8", "ignore"))
        except Exception:
            time.sleep(3)
            continue
        if state.get("faulted"):
            return None
        if state.get("done"):
            break
        time.sleep(3)
    else:
        return None
    try:
        with urllib.request.urlopen(
            f"https://stablehorde.net/api/v2/generate/status/{job_id}",
            timeout=30,
        ) as response:
            status = json.loads(response.read().decode("utf-8", "ignore"))
    except Exception as exc:
        logger.info("Image result failed: %s", type(exc).__name__)
        return None
    generations = status.get("generations") or []
    image_url = generations[0].get("img") if generations else ""
    if not image_url:
        return None
    try:
        with urllib.request.urlopen(image_url, timeout=30) as response:
            data = response.read(7_000_000)
    except Exception as exc:
        logger.info("Image download failed: %s", type(exc).__name__)
        return None
    return _as_jpeg(data)


def real_photo_bytes(query: str) -> bytes | None:
    phrases = search_phrases(query)
    for phrase in phrases[:1]:
        lookups = (f"{phrase} exploded view", f"{phrase} cutaway", *_EXTRA_LOOKUPS.get(phrase, ()))
        found: list[dict] = []
        for lookup in lookups:
            for source in (_duckduckgo, _openverse, _commons):
                for item in source(lookup):
                    title = str(item.get("title") or "")
                    if not is_exploded_view(title, phrase) or pick_photo([item]) is None:
                        continue
                    found.append(item)
        found.sort(key=lambda item: exploded_rank(str(item.get("title") or ""), phrase))
        for item in found[:4]:
            data = _load(str(item["url"]))
            if data:
                return data
    if phrases:
        drawn = _draw_exploded(phrases[0])
        if drawn:
            return drawn
    return None
