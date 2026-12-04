from utils.photos import pick_photo, search_phrases


def test_tajik_words_search_real_subjects():
    assert search_phrases("мошин")[0] == "car"
    assert search_phrases("акси парранда")[0] == "bird"
    assert search_phrases("хона")[0] == "house"
    assert search_phrases("пистолет")[0] == "pistol"
    assert search_phrases("Ferrari") == ["ferrari"]


def test_pick_photo_keeps_real_jpeg_only():
    assert pick_photo([{"url": "https://cdn.example/a.svg", "mime": "image/svg+xml", "width": 800}]) is None
    assert pick_photo([{"url": "https://cdn.example/logo.jpg", "title": "Brand logo", "width": 900}]) is None
    chosen = pick_photo([{"url": "https://cdn.example/car.jpg", "mime": "image/jpeg", "width": 1024, "title": "Car"}])
    assert chosen is not None
    assert chosen["url"].endswith("car.jpg")
