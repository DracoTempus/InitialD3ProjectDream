"""Append saved name-art tiles without replacing shared stock font glyphs."""

import struct
from pathlib import Path

from PIL import Image

from common import pack_payload, unpack_payload
from texture_image import encode_image, image_from

FONT_MAP_ENTRIES = 96 * 96
TEXTURE_RECORD_BYTES = 16


def mapping_offset(code):
    first, second = bytes.fromhex(code)
    if not 0xA0 <= first <= 0xFF or not 0xA0 <= second <= 0xFF:
        raise ValueError('Font key is outside the 96-column lookup grid.')
    return ((first - 0xA0) * 96 + second - 0xA0) * 2


def prepare_extension(editor, entry, asset_root):
    """Validate the complete extension before returning any file replacements."""
    font = entry['font']
    prefix = f'/font/{font}/{font}'
    paths = {suffix: prefix + suffix for suffix in ('_spr.bin.nz', '_spr.tbl', '_font.bin.nz')}
    sources = {suffix: editor.asset(path) for suffix, path in paths.items()}
    original_count = entry['original_tile_count']
    size = entry['tile_size']
    tile_bytes = size * size * 2
    pixels = unpack_payload(sources['_spr.bin.nz'])
    table = sources['_spr.tbl']
    mapping = unpack_payload(sources['_font.bin.nz'])
    if len(mapping) != FONT_MAP_ENTRIES * 2:
        raise ValueError('Unexpected font-map length.')
    added_pixels = bytearray()
    added_table = bytearray()
    updates = []
    for name in entry['names']:
        image = Image.open(Path(asset_root) / name['image']).convert('RGBA')
        codes = name['codes']
        if image.size != (len(codes) * size, size):
            raise ValueError('Saved name image does not match its tile-code count.')
        for index, code in enumerate(codes):
            texture_id = original_count + len(added_table) // TEXTURE_RECORD_BYTES
            tile = image.crop((index * size, 0, (index + 1) * size, size))
            encoded = encode_image(tile)
            record = struct.pack('<HHBBHII', size, size, 2, 1, 0, texture_id * tile_bytes, 0)
            # ARGB4444 quantization must not alter the supplied saved pixels.
            check_record = struct.pack('<HHBBHII', size, size, 2, 1, 0, 0, 0)
            decoded, _ = image_from(encoded, check_record, 0)
            if decoded.tobytes() != tile.tobytes():
                raise ValueError('Name image must already use ARGB4444 channel values.')
            added_pixels.extend(encoded)
            added_table.extend(record)
            updates.append((mapping_offset(code), texture_id))
    if len({offset for offset, _ in updates}) != len(updates):
        raise ValueError('Duplicate new font-map key.')
    expected_table = b''.join(struct.pack('<HHBBHII', size, size, 2, 1, 0, index * tile_bytes, 0)
                              for index in range(original_count))
    if table[:len(expected_table)] != expected_table:
        raise ValueError('Original font texture layout differs from the profile.')
    if len(table) == len(expected_table) + len(added_table):
        if (table[len(expected_table):] != added_table
                or len(pixels) != original_count * tile_bytes + len(added_pixels)
                or pixels[original_count * tile_bytes:] != added_pixels
                or any(struct.unpack_from('<H', mapping, offset)[0] != texture for offset, texture in updates)):
            raise ValueError('Existing font extension differs from the saved name assets.')
        return {}, {'id': entry['id'], 'kind': 'font_extension', 'status': 'already_applied'}
    if len(table) != len(expected_table) or len(pixels) != original_count * tile_bytes:
        raise ValueError('Font bank is already extended or has an unsupported size.')
    if any(struct.unpack_from('<H', mapping, offset)[0] != 0xFFFF for offset, _ in updates):
        raise ValueError('A requested new font key is already occupied.')
    new_mapping = bytearray(mapping)
    for offset, texture in updates:
        struct.pack_into('<H', new_mapping, offset, texture)
    replacements = {
        paths['_spr.bin.nz']: pack_payload(sources['_spr.bin.nz'], pixels + added_pixels),
        paths['_spr.tbl']: table + added_table,
        paths['_font.bin.nz']: pack_payload(sources['_font.bin.nz'], new_mapping),
    }
    return replacements, dict(id=entry['id'], kind='font_extension', status='applied',
                             font=font, added_tiles=len(updates), original_tiles_preserved=original_count)
