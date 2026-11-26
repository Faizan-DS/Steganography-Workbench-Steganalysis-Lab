"""LSB steganography: Sequential, Key-randomized PRNG, and Redundant (majority vote).

Every payload is wrapped in a packet: MAGIC(4) | type(1) | length(4) | crc32(4) | body.
Type 0 = text (body is UTF-8), type 1 = file (body is name_len(1) | name | data).
"""
from __future__ import annotations

import hashlib
import random
import struct
import zlib
from dataclasses import dataclass, field
from itertools import islice
from typing import Iterator

import numpy as np
from PIL import Image

from .metrics import HEADER_BYTES, capacity_bytes

MAGIC = b"STGL"
METHODS = ("sequential", "prng", "redundant")
METHOD_LABELS = {
    "sequential": "Sequential LSB",
    "prng": "Key-Randomized PRNG LSB",
    "redundant": "Redundant / Majority-Vote",
}
TYPE_TEXT, TYPE_FILE = 0, 1
HEADER_BITS = HEADER_BYTES * 8


class StegoError(Exception):
    """Raised for embed-time problems that should be shown to the user."""


@dataclass
class ExtractResult:
    """Outcome of an extraction attempt. Never raises for bad input."""

    ok: bool
    error: str = ""          # machine code: no_payload, crc_mismatch, bad_length, key_required
    message: str = ""        # friendly text
    kind: str = ""           # text | file
    data: bytes = b""
    filename: str = ""
    method: str = ""
    extra: dict = field(default_factory=dict)


def build_packet(kind: int, data: bytes, filename: str = "") -> bytes:
    """Wrap a payload into a self-describing packet."""
    if kind == TYPE_FILE:
        name = filename.encode("utf-8")[:255]
        body = bytes([len(name)]) + name + data
    else:
        body = data
    return MAGIC + struct.pack(">BII", kind, len(body), zlib.crc32(body) & 0xFFFFFFFF) + body


def _seed(key: str) -> int:
    return int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest(), "big")


class _Positions:
    """Hands out bit positions for a method. Prefix-stable so the header can be read first."""

    def __init__(self, total: int, method: str, key: str):
        self.total, self.method, self.pos = total, method, 0
        self._gen: Iterator[int] | None = None
        if method == "prng":
            self._gen = self._prng_stream(total, key)

    @staticmethod
    def _prng_stream(total: int, key: str) -> Iterator[int]:
        rng = random.Random(_seed(key))
        used: set[int] = set()
        while len(used) < total:
            p = rng.randrange(total)
            if p not in used:
                used.add(p)
                yield p

    def take(self, nbits: int) -> np.ndarray:
        """Return physical indices for the next nbits logical bits (shape (n,) or (n, 3))."""
        if self.method == "prng":
            out = np.fromiter(islice(self._gen, nbits), dtype=np.int64, count=nbits)
        elif self.method == "redundant":
            third = self.total // 3  # copies are spread a third of the image apart, so one damaged pixel hits one copy
            base = np.arange(self.pos, self.pos + nbits, dtype=np.int64)
            out = np.stack([base, base + third, base + 2 * third], axis=1)
        else:
            out = np.arange(self.pos, self.pos + nbits, dtype=np.int64)
        self.pos += nbits
        return out


def _flat(img: Image.Image) -> np.ndarray:
    return np.array(img.convert("RGB"), dtype=np.uint8).reshape(-1)


def _check_method(method: str) -> None:
    if method not in METHODS:
        raise StegoError("Unknown hiding scheme")


def embed(cover: Image.Image, packet: bytes, method: str, key: str = "") -> Image.Image:
    """Embed a packet into the cover image's least-significant bits. Returns a new RGB image."""
    _check_method(method)
    if method == "prng" and not key:
        raise StegoError("A passkey is required for Key-Randomized PRNG LSB")
    cover = cover.convert("RGB")
    w, h = cover.size
    payload_cap = capacity_bytes(w, h, method) + HEADER_BYTES
    if len(packet) > payload_cap:
        raise StegoError("Payload exceeds capacity")
    flat = _flat(cover)
    bits = np.unpackbits(np.frombuffer(packet, dtype=np.uint8))
    pos = _Positions(flat.size, method, key).take(len(bits))
    if method == "redundant":
        flat[pos] = (flat[pos] & 0xFE) | bits[:, None]
    else:
        flat[pos] = (flat[pos] & 0xFE) | bits
    return Image.fromarray(flat.reshape(h, w, 3), "RGB")


def _read(flat: np.ndarray, pos: _Positions, nbits: int) -> np.ndarray:
    idx = pos.take(nbits)
    vals = flat[idx] & 1
    if pos.method == "redundant":
        return (vals.sum(axis=1) >= 2).astype(np.uint8)
    return vals.astype(np.uint8)


def extract_bits(img: Image.Image, method: str, key: str, nbits: int) -> np.ndarray:
    """Read raw logical bits (used for BER measurement)."""
    flat = _flat(img)
    return _read(flat, _Positions(flat.size, method, key), nbits)


def extract(img: Image.Image, method: str, key: str = "") -> ExtractResult:
    """Try to extract a packet. Always returns a result object, never raises on bad input."""
    try:
        _check_method(method)
        if method == "prng" and not key:
            return ExtractResult(False, "key_required", "This scheme needs a passkey.", method=method)
        flat = _flat(img)
        total_logical = flat.size // (3 if method == "redundant" else 1)
        if total_logical < HEADER_BITS:
            return ExtractResult(False, "no_payload", "Image is too small to hold a payload.", method=method)
        pos = _Positions(flat.size, method, key)
        head = np.packbits(_read(flat, pos, HEADER_BITS)).tobytes()
        if head[:4] != MAGIC:
            msg = ("No hidden payload found with this method and key. The key may be wrong, "
                   "or the image may not contain a payload.")
            return ExtractResult(False, "no_payload", msg, method=method)
        kind, length, crc = struct.unpack(">BII", head[4:13])
        if kind not in (TYPE_TEXT, TYPE_FILE) or length * 8 > total_logical - HEADER_BITS:
            return ExtractResult(False, "bad_length", "A payload header was found but it is damaged.", method=method)
        body = np.packbits(_read(flat, pos, length * 8)).tobytes()
        if zlib.crc32(body) & 0xFFFFFFFF != crc:
            return ExtractResult(False, "crc_mismatch",
                                 "Payload found but its checksum does not match. The image was probably modified.",
                                 method=method)
        if kind == TYPE_FILE:
            n = body[0]
            name = body[1:1 + n].decode("utf-8", "replace")
            return ExtractResult(True, kind="file", data=body[1 + n:], filename=name, method=method)
        return ExtractResult(True, kind="text", data=body, method=method)
    except Exception:  # noqa: BLE001 - extraction must never crash the UI
        return ExtractResult(False, "no_payload", "Could not read a payload from this image.", method=method)
