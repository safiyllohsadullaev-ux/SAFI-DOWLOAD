from utils.photos import exploded_rank, is_exploded_view, pick_photo, search_phrases


def test_tajik_words_search_real_subjects():
    assert search_phrases("мошин")[0] == "car"
    assert search_phrases("акси парранда")[0] == "bird"
    assert search_phrases("хона")[0] == "house"
    assert search_phrases("пистолет")[0] == "pistol"
    assert search_phrases("sag")[0] == "dog"
    assert search_phrases("moshini bmw m5")[0] == "car bmw m5"
    assert search_phrases("Ferrari") == ["ferrari"]


def test_only_separated_parts_count_as_a_match():
    assert is_exploded_view("File:Exploded F1 car, Mercedes World.jpg", "car")
    assert is_exploded_view("File:Woods Electric Automobile Electric Motor exploded view.png", "car")
    assert is_exploded_view("File:AR-15 parts laid out in exploded view on a mat.jpg", "rifle")
    assert is_exploded_view("BMW M5 F10 EXPLODED Engine", "car bmw m5")
    assert not is_exploded_view("File:Jordanian Embassy after an exploded car bomb.JPEG", "car")
    assert not is_exploded_view("File:Lion in the grass.jpg", "person")


def test_whole_object_comes_before_one_part():
    whole = exploded_rank("File:Exploded F1 car, Mercedes World.jpg", "car")
    part = exploded_rank("File:Woods Electric Automobile Electric Motor exploded view.png", "car")
    assert whole < part


def test_pick_photo_keeps_real_jpeg_only():
    assert pick_photo([{"url": "https://cdn.example/a.svg", "mime": "image/svg+xml", "width": 800}]) is None
    assert pick_photo([{"url": "https://cdn.example/logo.jpg", "title": "Brand logo", "width": 900}]) is None
    chosen = pick_photo([{"url": "https://cdn.example/car.jpg", "mime": "image/jpeg", "width": 1024, "title": "Car"}])
    assert chosen is not None
    assert chosen["url"].endswith("car.jpg")
