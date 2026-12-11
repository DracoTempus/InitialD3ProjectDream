"""Direct twiddled ARGB4444 texture conversion; no image generation service."""

import struct
from PIL import Image
import texture_bank


def image_from(raw, table, index):
    w, h, fmt, flags, _, off, _ = struct.unpack_from("<HHBBHII", table, index * 16)
    if fmt != 2 or flags != 1:
        raise ValueError("Only direct twiddled ARGB4444 supported here")
    return (
        Image.frombytes(
            "RGBA",
            (w, h),
            texture_bank.decode(raw[off : off + w * h * 2], w, h, fmt, "twiddled"),
        ).transpose(Image.Transpose.FLIP_TOP_BOTTOM),
        off,
    )


def encode_image(im):
    raw = bytearray(im.width * im.height * 2)
    for y in range(im.height):
        for x in range(im.width):
            p = (
                texture_bank.texel_index(
                    x, im.height - 1 - y, im.width, im.height, "twiddled"
                )
                * 2
            )
            struct.pack_into(
                "<H", raw, p, texture_bank.pack_pixel(im.getpixel((x, y)), 2)
            )
    return bytes(raw)
