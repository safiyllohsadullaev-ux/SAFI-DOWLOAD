from __future__ import annotations

_DIGRAPHS = (
    ("shch", "щ"),
    ("yo", "ё"),
    ("yu", "ю"),
    ("ya", "я"),
    ("kh", "х"),
    ("gh", "ғ"),
    ("zh", "ж"),
    ("ch", "ч"),
    ("sh", "ш"),
    ("ts", "ц"),
)
_LATIN = {
    "a": "а",
    "b": "б",
    "c": "к",
    "d": "д",
    "e": "е",
    "f": "ф",
    "g": "г",
    "h": "ҳ",
    "i": "и",
    "j": "ҷ",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "q": "қ",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "v": "в",
    "w": "в",
    "x": "кс",
    "y": "й",
    "z": "з",
    "ī": "ӣ",
    "ū": "ӯ",
    "'": "ъ",
    "’": "ъ",
    "`": "ъ",
}
_FOLD = str.maketrans({
    "á": "a", "à": "a", "â": "a", "ã": "a", "ä": "a", "å": "a",
    "é": "e", "è": "e", "ê": "e", "ë": "e",
    "í": "i", "ì": "i", "î": "i", "ï": "i",
    "ó": "o", "ò": "o", "ô": "o", "õ": "o", "ö": "o",
    "ú": "u", "ù": "u", "û": "u", "ü": "u",
    "ý": "y", "ÿ": "y", "ñ": "n", "ç": "s",
    "Á": "A", "À": "A", "Â": "A", "Ã": "A", "Ä": "A", "Å": "A",
    "É": "E", "È": "E", "Ê": "E", "Ë": "E",
    "Í": "I", "Ì": "I", "Î": "I", "Ï": "I",
    "Ó": "O", "Ò": "O", "Ô": "O", "Õ": "O", "Ö": "O",
    "Ú": "U", "Ù": "U", "Û": "U", "Ü": "U",
    "Ý": "Y", "Ÿ": "Y", "Ñ": "N", "Ç": "S",
})
_ARABIC = {
    "ا": "",
    "آ": "о",
    "أ": "а",
    "إ": "",
    "ب": "б",
    "پ": "п",
    "ت": "т",
    "ث": "с",
    "ج": "ҷ",
    "چ": "ч",
    "ح": "ҳ",
    "خ": "х",
    "د": "д",
    "ذ": "з",
    "ر": "р",
    "ز": "з",
    "ژ": "ж",
    "س": "с",
    "ش": "ш",
    "ص": "с",
    "ض": "з",
    "ط": "т",
    "ظ": "з",
    "ع": "ъ",
    "غ": "ғ",
    "ف": "ф",
    "ق": "қ",
    "ک": "к",
    "ك": "к",
    "گ": "г",
    "ل": "л",
    "م": "м",
    "ن": "н",
    "و": "в",
    "ه": "ҳ",
    "ة": "ҳ",
    "ی": "ӣ",
    "ي": "ӣ",
    "ئ": "",
    "ء": "",
    "؟": "?",
    "،": ",",
}


def _is_cyrillic(char: str) -> bool:
    return "\u0400" <= char <= "\u04ff"


def _match_case(source: str, converted: str) -> str:
    if source[:1].isupper() and converted:
        return converted[:1].upper() + converted[1:]
    return converted


def _convert(text: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if _is_cyrillic(char):
            out.append(char)
            index += 1
            continue
        if char in _ARABIC:
            out.append(_ARABIC[char])
            index += 1
            continue
        chunk = text[index:].lower()
        matched = False
        for latin, cyrillic in _DIGRAPHS:
            if chunk.startswith(latin):
                out.append(_match_case(text[index : index + len(latin)], cyrillic))
                index += len(latin)
                matched = True
                break
        if matched:
            continue
        lower = char.lower()
        if lower in _LATIN:
            out.append(_match_case(char, _LATIN[lower]))
        else:
            out.append(char)
        index += 1
    return "".join(out)


_LYRIC_DIGRAPHS = (
    ("shch", "щ"),
    ("yo", "ё"),
    ("yu", "ю"),
    ("ya", "я"),
    ("kh", "х"),
    ("zh", "ж"),
    ("ch", "ч"),
    ("sh", "ш"),
    ("ph", "ф"),
    ("ts", "ц"),
)
_LYRIC_LATIN = {
    "a": "а",
    "b": "б",
    "c": "к",
    "d": "д",
    "e": "е",
    "f": "ф",
    "g": "г",
    "h": "х",
    "i": "и",
    "j": "дж",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "q": "к",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "v": "в",
    "w": "в",
    "x": "кс",
    "y": "й",
    "z": "з",
}


def _convert_lyrics(text: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if _is_cyrillic(char):
            out.append(char)
            index += 1
            continue
        if char in _ARABIC:
            out.append(_ARABIC[char])
            index += 1
            continue
        chunk = text[index:].lower()
        matched = False
        for latin, cyrillic in _LYRIC_DIGRAPHS:
            if chunk.startswith(latin):
                out.append(_match_case(text[index : index + len(latin)], cyrillic))
                index += len(latin)
                matched = True
                break
        if matched:
            continue
        lower = char.lower()
        if lower == "c" and chunk[1:2] in {"e", "i", "y"}:
            out.append(_match_case(char, "с"))
        elif lower in _LYRIC_LATIN:
            out.append(_match_case(char, _LYRIC_LATIN[lower]))
        else:
            out.append(char)
        index += 1
    return "".join(out)


def to_lyrics_cyrillic(text: str) -> str:
    stripped = text.strip()
    letters = [char for char in stripped if char.isalpha() or char in _ARABIC]
    if letters:
        cyrillic = sum(1 for char in letters if _is_cyrillic(char))
        if cyrillic / len(letters) >= 0.6:
            return stripped
        arabic = sum(1 for char in letters if char in _ARABIC)
        if arabic / len(letters) >= 0.3:
            return to_cyrillic(stripped)
    converted = _convert_lyrics(stripped.translate(_FOLD)).strip()
    return converted


def to_cyrillic(text: str) -> str:
    letters = [char for char in text if char.isalpha() or char in _ARABIC]
    if letters:
        cyrillic = sum(1 for char in letters if _is_cyrillic(char))
        if cyrillic / len(letters) >= 0.6:
            return text.strip()
    return _convert(text.translate(_FOLD)).strip()
