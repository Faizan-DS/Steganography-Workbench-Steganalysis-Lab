"""Image quality and integrity metrics."""
from __future__ import annotations

import hashlib
import math

import numpy as np
from PIL import Image

HEADER_BYTES = 13  # magic(4) + type(1) + length(4) + crc32(4)


def mse(a: Image.Image, b: Image.Image) -> float:
    """Mean squared error between two same-sized RGB images."""
    x = np.asarray(a.convert("RGB"), dtype=np.float64)
    y = np.asarray(b.convert("RGB"), dtype=np.float64)
    if x.shape != y.shape:
        raise ValueError("Images must have the same dimensions")
    return float(np.mean((x - y) ** 2))


def psnr(mse_value: float) -> float | None:
    """PSNR in dB for 8-bit images. Returns None when MSE is 0 (identical images)."""
    if mse_value <= 0:
        return None
    return float(10.0 * math.log10((255.0 ** 2) / mse_value))


def psnr_label(value: float | None) -> str:
    """Human readable PSNR, handling the identical-image case."""
    return "∞ (identical)" if value is None else f"{value:.2f}"


def ber(sent: np.ndarray, received: np.ndarray) -> float:
    """Bit error rate (0..1) between two bit arrays of equal length."""
    n = min(len(sent), len(received))
    if n == 0:
        return 1.0
    return float(np.count_nonzero(sent[:n] != received[:n]) / n)


def capacity_bytes(width: int, height: int, method: str) -> int:
    """Maximum payload bytes (after the packet header) for an RGB image and method."""
    bits = width * height * 3
    if method == "redundant":
        bits //= 3
    return max(bits // 8 - HEADER_BYTES, 0)


def sha256(data: bytes) -> str:
    """Hex SHA-256 digest."""
    return hashlib.sha256(data).hexdigest()
