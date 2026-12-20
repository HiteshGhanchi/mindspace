"""M4 guards: pure image checks (no infrastructure needed)."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFilter

from mindmap.ingestion.photo_intake import assess, hamming, parse_key
from seed.photos import paper

REAL = Path(__file__).resolve().parents[2] / "photos" / "real"


def jpeg(im, quality=85):
    b = BytesIO()
    im.save(b, "JPEG", quality=quality)
    return b.getvalue()


def test_sharp_page_is_accepted():
    a = assess(jpeg(paper("x", "seed-a")))
    assert (a["status"], a["quality"]) == ("accepted", "good")


def test_blurred_page_is_rejected_as_blurry():
    a = assess(jpeg(paper("x", "seed-a").filter(ImageFilter.GaussianBlur(4))))
    assert (a["status"], a["quality"], a["reason"]) == ("rejected", "blurry", "too_blurry")


def test_blank_page_is_rejected():
    a = assess(jpeg(Image.new("RGB", (640, 480), (250, 250, 250))))
    assert (a["status"], a["quality"]) == ("rejected", "blank")


def test_non_image_and_wrong_type_are_rejected():
    assert assess(b"not an image at all")["reason"] == "not_an_image"
    b = BytesIO()
    Image.new("RGB", (50, 50)).save(b, "GIF")
    assert assess(b.getvalue())["reason"].startswith("unsupported_type")


def test_oversize_is_rejected(monkeypatch):
    from mindmap.common import settings
    monkeypatch.setitem(settings.rules()["photos"], "max_bytes", 100)
    assert assess(jpeg(paper("x", "seed-a")))["reason"] == "too_large"


def test_phash_catches_recompressed_copy_but_not_a_different_page():
    img = paper("x", "seed-a")
    small = img.resize((img.width * 7 // 10, img.height * 7 // 10))
    p1, p2 = assess(jpeg(img))["phash"], assess(jpeg(small, 50))["phash"]
    other = assess(jpeg(paper("y", "seed-b")))["phash"]
    assert hamming(p1, p2) <= 4
    assert hamming(p1, other) > 4


def test_real_photos_pass_intake():
    files = sorted(REAL.glob("*.jpg"))
    assert len(files) == 6
    for f in files:
        a = assess(f.read_bytes())
        assert (a["status"], a["quality"]) == ("accepted", "good"), f.name


def test_parse_key():
    assert parse_key("t001/GT1/att_8812/Q14/2.jpg") == ("001", "GT1", "att_8812", "Q14", 2)
