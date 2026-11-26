"""Image distortions used by the stress test."""
from __future__ import annotations

import io

import numpy as np
from PIL import Image

DISTORTIONS = {
    "jpeg": {"label": "JPEG Re-compression", "param": "Quality", "default": 75, "min": 10, "max": 100, "fmt": "Q = {v}"},
    "resize": {"label": "Resize Down & Up", "param": "Scale %", "default": 75, "min": 20, "max": 95, "fmt": "{v}%"},
    "gaussian": {"label": "Gaussian Noise", "param": "σ (gray levels)", "default": 0.3, "min": 0.1, "max": 10, "fmt": "σ = {v}"},
    "saltpepper": {"label": "Salt & Pepper Noise", "param": "Pixels %", "default": 0.5, "min": 0.05, "max": 10, "fmt": "{v}% of pixels"},
    "crop": {"label": "Crop (top rows removed)", "param": "Rows %", "default": 10, "min": 1, "max": 60, "fmt": "{v}% of rows"},
}


def jpeg(img: Image.Image, quality: int) -> Image.Image:
    """Round-trip through JPEG at the given quality."""
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=int(quality))
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def resize(img: Image.Image, percent: float) -> Image.Image:
    """Downscale to percent then upscale back to the original size."""
    w, h = img.size
    small = img.convert("RGB").resize((max(int(w * percent / 100), 1), max(int(h * percent / 100), 1)), Image.BILINEAR)
    return small.resize((w, h), Image.BILINEAR)


def gaussian(img: Image.Image, sigma: float, seed: int = 7) -> Image.Image:
    """Add Gaussian noise with the given standard deviation (in 0-255 gray levels)."""
    arr = np.asarray(img.convert("RGB"), dtype=np.float64)
    noise = np.random.default_rng(seed).normal(0, sigma, arr.shape)
    return Image.fromarray(np.clip(np.rint(arr + noise), 0, 255).astype(np.uint8), "RGB")


def salt_pepper(img: Image.Image, percent: float, seed: int = 7) -> Image.Image:
    """Set a percentage of pixels to pure black or white."""
    arr = np.array(img.convert("RGB"), dtype=np.uint8)
    rng = np.random.default_rng(seed)
    mask = rng.random(arr.shape[:2]) < percent / 100.0
    arr[mask] = (rng.random(int(mask.sum())) < 0.5)[:, None] * 255
    return Image.fromarray(arr, "RGB")


def crop(img: Image.Image, percent: float) -> Image.Image:
    """Remove the top percent of rows and pad them back with black."""
    arr = np.array(img.convert("RGB"), dtype=np.uint8)
    arr[: int(arr.shape[0] * percent / 100.0)] = 0
    return Image.fromarray(arr, "RGB")


def apply(img: Image.Image, kind: str, value: float) -> Image.Image:
    """Apply a named distortion."""
    fn = {"jpeg": jpeg, "resize": resize, "gaussian": gaussian, "saltpepper": salt_pepper, "crop": crop}[kind]
    return fn(img, value)


def describe(kind: str, value: float) -> str:
    """Short parameter label, e.g. 'Q = 75'."""
    v = int(value) if float(value).is_integer() else value
    return DISTORTIONS[kind]["fmt"].format(v=v)
