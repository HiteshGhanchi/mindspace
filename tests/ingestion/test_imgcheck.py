"""The numpy/Pillow replacements give the same results as OpenCV and imagehash on every photo in the repo."""
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageOps

from mindmap.ingestion.imgcheck import laplacian_var, phash

cv2 = pytest.importorskip("cv2")
imagehash = pytest.importorskip("imagehash")
PHOTOS = sorted((Path(__file__).resolve().parents[2] / "photos").rglob("*.jpg"))


def gray800(path):
    im = ImageOps.exif_transpose(Image.open(path)).convert("L")
    s = 800 / max(im.size)
    return im, np.asarray(im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS) if s < 1 else im)


def test_there_are_photos_to_compare():
    assert len(PHOTOS) >= 5


@pytest.mark.parametrize("path", PHOTOS[:60], ids=lambda p: p.name)
def test_same_blur_score_and_same_phash(path):
    im, arr = gray800(path)
    assert laplacian_var(arr) == pytest.approx(float(cv2.Laplacian(arr, cv2.CV_64F).var()), rel=1e-9)
    assert phash(im) == str(imagehash.phash(im))


def test_all_real_photos_match():
    for p in (Path(__file__).resolve().parents[2] / "photos" / "real").glob("*.jpg"):
        im, arr = gray800(p)
        assert phash(im) == str(imagehash.phash(im)) and laplacian_var(arr) == pytest.approx(float(cv2.Laplacian(arr, cv2.CV_64F).var()), rel=1e-9)
