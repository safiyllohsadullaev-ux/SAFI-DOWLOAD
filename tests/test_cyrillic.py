from utils.cyrillic import to_cyrillic, to_lyrics_cyrillic
from utils.lyrics import _caption_text, pick_written_lyrics


def test_tajik_latin_becomes_cyrillic():
    assert to_cyrillic("salom") == "салом"
    assert to_cyrillic("shab") == "шаб"
    assert to_cyrillic("gham") == "ғам"


def test_existing_cyrillic_stays():
    assert to_cyrillic("Салом, дӯстон") == "Салом, дӯстон"


def test_accented_latin_becomes_cyrillic():
    assert to_cyrillic("Ré") == "Ре"


def test_song_lyrics_are_cyrillic_not_latin():
    text = to_lyrics_cyrillic("Chama meu vulgo enquanto eu te boto")
    assert text == "Чама меу вулго енкуанто еу те бото"
    assert not any("a" <= char.lower() <= "z" for char in text)


def test_song_name_picks_matching_lyrics():
    lyrics = "linha um\nlinha dois\n" * 5
    items = [
        {"artistName": "DJ Ryder", "trackName": "Ponta do Pé (Vem de Ré)", "plainLyrics": lyrics},
        {"artistName": "Other", "trackName": "Casa", "plainLyrics": "outra " * 20},
    ]
    assert pick_written_lyrics(items, "Vem de Ré") == lyrics.strip()
    assert pick_written_lyrics(items, "Vem de Ré(Slowed)") == lyrics.strip()
    assert pick_written_lyrics(items, "номӣ дигар") == ""


def test_one_word_title_is_not_guessed():
    lyrics = "linha um dois tres quatro cinco seis"
    items = [
        {"artistName": "A", "trackName": "Ré", "plainLyrics": lyrics},
        {"artistName": "B", "trackName": "Ré", "plainLyrics": "outra linha " * 4},
    ]
    assert pick_written_lyrics(items, "Ré") == ""
    alone = [{"artistName": "A", "trackName": "Yesterday", "plainLyrics": lyrics}]
    assert pick_written_lyrics(alone, "Yesterday") == lyrics


def test_caption_lines_drop_times():
    raw = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nСалом\n00:00:02.000 --> 00:00:03.000\nСалом\nДӯст"
    assert _caption_text(raw) == "Салом\nДӯст"
