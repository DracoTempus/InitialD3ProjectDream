"""Encode 18,000/22,050 Hz stereo PCM as planar SPSD AICA ADPCM using a stock header.

Decoded output is independently checked with vgmstream by the build validator.
This encoder is for this ROM's codec 3 / interleave index 255 profile only.
"""

import array
import math
import struct
import sys
import wave

RATE = 22050
SCALES = (230, 230, 230, 230, 307, 409, 512, 614)


def pitch_rate(word):
    """Decode AICA OCT/FNS (SPSD +0x22), independently of Hz at +0x2a."""
    octave = (word >> 11) & 15
    if octave >= 8:
        octave -= 16
    return 44100 * 2.0**octave * (1 + (word & 1023) / 1024)


def pitch_word(rate):
    # AICA pitch = 44100 * 2**OCT * (1 + FNS/1024).
    # Choose the nearest representable rate, including octave boundaries.
    # Reference: KallistiOS kernel/arch/dreamcast/sound/arm/aica.c.
    candidates = []
    for octave in range(-8, 8):
        fraction = clamp(round((rate / (44100 * 2.0**octave) - 1) * 1024), 0, 1023)
        word = ((octave & 15) << 11) | fraction
        candidates.append(word)
    return min(candidates, key=lambda word: abs(pitch_rate(word) - rate))


def clamp(value, low, high):
    return min(high, max(low, value))


def encode_channel(samples):
    history, step = 0, 127
    packed = bytearray(len(samples) // 2)
    for i, target in enumerate(samples):
        damped = history * 254 // 256
        diff = target - damped
        # Levels lie at (2*n+1)*step/8. Round to the nearest level;
        # truncating the inverse expression biases every code downward.
        magnitude = clamp(abs(diff) * 4 // step, 0, 7)
        nibble = magnitude | (8 if diff < 0 else 0)
        delta = min(32767, (2 * magnitude + 1) * step // 8)
        history = clamp(damped + (-delta if nibble & 8 else delta), -32768, 32767)
        step = clamp(step * SCALES[magnitude] // 256, 127, 24576)
        packed[i // 2] |= nibble << (4 * (i % 2))
    return packed


def test_chime():
    frames = ((RATE * 12 + 127) // 128) * 128
    pcm = array.array("h")
    notes = (440, 554.365, 659.255)
    for i in range(frames):
        t = i / RATE
        phase = (t - 1.0) % 3.0
        note = int(phase / 0.45)
        local = phase % 0.45
        if t < 1.0 or note >= 3 or local > 0.32:
            sample = 0
        else:
            envelope = min(local / 0.02, (0.32 - local) / 0.04, 1.0)
            sample = round(5000 * envelope * math.sin(2 * math.pi * notes[note] * t))
        pcm.extend((sample, sample))
    return pcm


def read_wav(path, rate=RATE):
    with wave.open(str(path), "rb") as wav:
        if (
            wav.getnchannels(),
            wav.getsampwidth(),
            wav.getframerate(),
            wav.getcomptype(),
        ) != (2, 2, rate, "NONE"):
            raise ValueError(
                f"Input WAV must be stereo 16-bit PCM at {rate} Hz; prepare with FFmpeg"
            )
        pcm = array.array("h", wav.readframes(wav.getnframes()))
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm


def encode(pcm, template, loop_start=16384, rate=RATE):
    if rate not in (18000, 22050):
        raise ValueError("Supported rates are 18000 and 22050 Hz")
    if (
        template[:8] != b"SPSD\x01\x01\x00\x04"
        or template[8] != 3
        or template[10:12] != b"\xff\x00"
    ):
        raise ValueError("Unexpected stock SPSD profile")
    pcm = array.array("h", pcm)
    if len(pcm) % 2:
        raise ValueError("Incomplete stereo frame")
    # Original music payloads have 64-byte granularity per channel.
    while (len(pcm) // 2) % 128:
        pcm.extend((0, 0))
    frames = len(pcm) // 2
    if not 16384 <= loop_start < frames:
        raise ValueError("Loop start must be >=16384 and shorter than the track")
    header = bytearray(template[:64])
    header[9] = 0x81
    struct.pack_into("<I", header, 12, frames)
    # The cabinet consumes the hardware pitch as well as the Hz metadata.
    # Copying stock 0x7800 here made 18 kHz audio play at 22.05 kHz.
    struct.pack_into("<H", header, 0x22, pitch_word(rate))
    struct.pack_into("<H", header, 42, rate)
    struct.pack_into("<I", header, 44, loop_start - 16384)
    payload = encode_channel(pcm[0::2]) + encode_channel(pcm[1::2])
    return bytes(header + payload), pcm
