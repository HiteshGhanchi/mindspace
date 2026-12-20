"""Image quality and duplicate hashing with Pillow + numpy only (no OpenCV, scipy or imagehash).

Small enough for a normal Lambda zip. laplacian_var() equals cv2.Laplacian(gray, CV_64F).var() (ksize 1, reflect-101
border); phash() equals imagehash.phash(image) (8x8 hash of a 32x32 DCT). tests/ingestion/test_imgcheck.py proves it
against the original libraries on every photo in the repo.
"""
from __future__ import annotations

import numpy as np
from PIL import Image


def laplacian_var(gray: np.ndarray) -> float:
    a = np.pad(gray.astype(np.float64), 1, mode="reflect")          # numpy 'reflect' == OpenCV BORDER_REFLECT_101
    lap = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    return float(lap.var())


_N = 32
_C = 2 * np.cos(np.pi * np.arange(_N)[:, None] * (2 * np.arange(_N)[None, :] + 1) / (2 * _N))   # DCT-II, unnormalised


def phash(im: Image.Image) -> str:
    px = np.asarray(im.convert("L").resize((_N, _N), Image.Resampling.LANCZOS), dtype=np.float64)
    low = np.round((_C @ px @ _C.T)[:8, :8], 6)          # round away float noise (a flat page is exactly zero off the DC term)
    bits = (low > np.median(low)).flatten()
    return "{:0>16x}".format(int("".join("1" if b else "0" for b in bits), 2))
