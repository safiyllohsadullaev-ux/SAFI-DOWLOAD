from utils.cyrillic import to_cyrillic
from utils.lyrics import _caption_text


def test_tajik_latin_becomes_cyrillic():
    assert to_cyrillic("salom") == "салом"
    assert to_cyrillic("shab") == "шаб"
    assert to_cyrillic("gham") == "ғам"


def test_existing_cyrillic_stays():
    assert to_cyrillic("Салом, дӯстон") == "Салом, дӯстон"


def test_caption_lines_drop_times():
    raw = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nСалом\n00:00:02.000 --> 00:00:03.000\nСалом\nДӯст"
    assert _caption_text(raw) == "Салом\nДӯст"
