"""WAV audio hiding: LSB of 16-bit PCM samples (sequential or key-randomized).

Uses the same STGL packet as the image methods, so the CRC32 check and the
friendly failure states work in exactly the same way.
"""
from __future__ import annotations

import io
import math
import struct
import wave
import zlib

import numpy as np

from .metrics import HEADER_BYTES, sha256
from .steganography import (MAGIC, METHODS, TYPE_FILE, TYPE_TEXT, ExtractResult,
                            StegoError, _Positions)

AUDIO_METHODS = ("sequential", "prng")
HEADER_BITS = HEADER_BYTES * 8


def read_wav(data: bytes) -> tuple[np.ndarray, dict]:
    """Return int16 samples (flat) and WAV parameters. Only 16-bit PCM is supported."""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            params = {"channels": w.getnchannels(), "rate": w.getframerate(),
                      "width": w.getsampwidth(), "frames": w.getnframes()}
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as exc:
        raise StegoError("Not a valid WAV file") from exc
    if params["width"] != 2:
        raise StegoError("Only 16-bit PCM WAV files are supported")
    return np.frombuffer(raw, dtype="<i2").copy(), params


def write_wav(samples: np.ndarray, params: dict) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(params["channels"])
        w.setsampwidth(2)
        w.setframerate(params["rate"])
        w.writeframes(samples.astype("<i2").tobytes())
    return buf.getvalue()


def capacity_bytes(n_samples: int) -> int:
    return max(n_samples // 8 - HEADER_BYTES, 0)


def make_test_wav(seconds: float = 3.0, rate: int = 44100, channels: int = 1) -> bytes:
    """Synthetic test tone with mild noise (so the LSBs look natural)."""
    t = np.arange(int(seconds * rate)) / rate
    rng = np.random.default_rng(1)
    s = 9000 * np.sin(2 * np.pi * 440 * t) + 4000 * np.sin(2 * np.pi * 660 * t) + rng.normal(0, 30, t.size)
    s = np.repeat(s[:, None], channels, axis=1).ravel()
    return write_wav(np.clip(s, -32768, 32767).astype(np.int16), {"channels": channels, "rate": rate})


def embed(wav_bytes: bytes, packet: bytes, method: str, key: str = "") -> bytes:
    if method not in AUDIO_METHODS:
        raise StegoError("Unknown hiding scheme for audio")
    if method == "prng" and not key:
        raise StegoError("A passkey is required for Key-Randomized PRNG LSB")
    samples, params = read_wav(wav_bytes)
    if len(packet) > capacity_bytes(samples.size) + HEADER_BYTES:
        raise StegoError("Payload exceeds capacity")
    bits = np.unpackbits(np.frombuffer(packet, dtype=np.uint8)).astype(np.int16)
    pos = _Positions(samples.size, method, key).take(len(bits))
    samples[pos] = (samples[pos] & ~1) | bits
    return write_wav(samples, params)


def _read_bits(samples: np.ndarray, pos: _Positions, n: int) -> np.ndarray:
    return (samples[pos.take(n)] & 1).astype(np.uint8)


def extract(wav_bytes: bytes, method: str, key: str = "") -> ExtractResult:
    try:
        if method == "prng" and not key:
            return ExtractResult(False, "key_required", "This scheme needs a passkey.", method=method)
        samples, _ = read_wav(wav_bytes)
        if samples.size < HEADER_BITS:
            return ExtractResult(False, "no_payload", "Audio is too short to hold a payload.", method=method)
        pos = _Positions(samples.size, method, key)
        head = np.packbits(_read_bits(samples, pos, HEADER_BITS)).tobytes()
        if head[:4] != MAGIC:
            return ExtractResult(False, "no_payload", "No hidden payload found with this method and key.", method=method)
        kind, length, crc = struct.unpack(">BII", head[4:13])
        if kind not in (TYPE_TEXT, TYPE_FILE) or length * 8 > samples.size - HEADER_BITS:
            return ExtractResult(False, "bad_length", "A payload header was found but it is damaged.", method=method)
        body = np.packbits(_read_bits(samples, pos, length * 8)).tobytes()
        if zlib.crc32(body) & 0xFFFFFFFF != crc:
            return ExtractResult(False, "crc_mismatch",
                                 "Payload found but its checksum does not match. The audio was probably modified.",
                                 method=method)
        if kind == TYPE_FILE:
            n = body[0]
            return ExtractResult(True, kind="file", data=body[1 + n:],
                                 filename=body[1:1 + n].decode("utf-8", "replace"), method=method)
        return ExtractResult(True, kind="text", data=body, method=method)
    except StegoError as exc:
        return ExtractResult(False, "no_payload", str(exc), method=method)
    except Exception:  # noqa: BLE001
        return ExtractResult(False, "no_payload", "Could not read a payload from this audio.", method=method)


def mse(a: bytes, b: bytes) -> float:
    x, _ = read_wav(a)
    y, _ = read_wav(b)
    return float(np.mean((x.astype(np.float64) - y.astype(np.float64)) ** 2))


def snr_db(original: bytes, stego: bytes) -> float | None:
    """Signal-to-noise ratio in dB (the audio counterpart of PSNR). None if identical."""
    x, _ = read_wav(original)
    y, _ = read_wav(stego)
    noise = float(np.sum((x.astype(np.float64) - y.astype(np.float64)) ** 2))
    if noise == 0:
        return None
    return 10 * math.log10(float(np.sum(x.astype(np.float64) ** 2)) / noise)
