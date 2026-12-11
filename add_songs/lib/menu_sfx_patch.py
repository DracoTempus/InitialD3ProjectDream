"""Reduce PACK21 menu effects only, using guarded SH-4 pointer hooks."""

import math
import struct
from preview_patch import Asm
from rom_image import program_offset, u32

WRAPPER = 0x0C392000
LEVEL_MAP = 0x0C392100
SETTER = 0x0C143400
MENU_CUES = 0x0C31EB68
POINTERS = (0x0C141970, 0x0C14211C, 0x0C1423D8)
# Original ARM sound-driver gain table, also recorded in original_stream_gain.cpp.
LEVELS = (
    0,
    7,
    14,
    21,
    28,
    36,
    43,
    50,
    57,
    64,
    71,
    75,
    79,
    82,
    86,
    90,
    94,
    97,
    101,
    105,
    109,
    112,
    116,
    120,
    122,
    125,
    127,
    130,
    132,
    135,
    137,
    140,
    142,
    145,
    147,
    150,
    152,
    155,
    157,
    159,
    162,
    164,
    167,
    169,
    173,
    174,
    176,
    177,
    179,
    180,
    181,
    183,
    184,
    186,
    187,
    189,
    190,
    191,
    193,
    194,
    196,
    197,
    198,
    200,
    201,
    203,
    204,
    205,
    207,
    209,
    210,
    211,
    212,
    213,
    214,
    216,
    217,
    218,
    219,
    220,
    221,
    222,
    223,
    224,
    225,
    227,
    228,
    229,
    230,
    231,
    232,
    233,
    234,
    235,
    237,
    238,
    238,
    239,
    239,
    240,
    240,
    241,
    241,
    242,
    243,
    243,
    244,
    244,
    245,
    245,
    246,
    247,
    247,
    248,
    248,
    249,
    249,
    250,
    251,
    251,
    252,
    252,
    253,
    253,
    254,
    254,
    254,
    254,
)


def volume_map(ratio):
    result = [0]
    for old in range(1, 128):
        # Nearest available attenuation step. Preserve silence and never boost.
        target = LEVELS[old] + 16 * math.log2(ratio)
        result.append(min(range(old + 1), key=lambda new: abs(LEVELS[new] - target)))
    return bytes(result)


def build_wrapper():
    c = Asm(WRAPPER)
    c.ld(0, 4, 0x28)  # SFX object cue-table pointer, initialized by 0x0C143440.
    c.literal(1, MENU_CUES)
    c.eq(0, 1)
    c.branch("bf", "forward")
    c.mov(0, 5)
    c.word(0x600F)  # exts.w r0,r0, like the original short argument.
    c.imm(1, 127)
    c.word(0x3016)  # cmp/hi r1,r0: excludes negative/out-of-range.
    c.branch("bt", "forward")
    c.literal(1, LEVEL_MAP)
    c.word(0x051C)  # mov.b @(r0,r1),r5
    c.word(0x655C)  # extu.b r5,r5
    c.label("forward")
    c.tail(SETTER, 1)
    return c.finish()


def patch_menu_sfx(original, modified, options):
    ratio = options.get("gain_ratio", 0.6)
    if (
        not isinstance(ratio, (float, int))
        or not math.isfinite(ratio)
        or not 0 < ratio <= 1
    ):
        raise ValueError(
            "Menu SFX gain ratio must be greater than zero and at most one"
        )
    # Verify menu bank identity, constructor field and race bank separation.
    bank = program_offset(0x0C31ED30 + 12)
    filename, table, count = struct.unpack_from("<III", original, bank)
    if original[
        program_offset(filename) : program_offset(filename) + 11
    ] != b"PACK21.bin\0" or (table, count) != (MENU_CUES, 15):
        raise ValueError("Unexpected menu SFX bank")
    if u32(original, program_offset(0x0C143580)) != 0x0C31ED30:
        raise ValueError("Unexpected SFX loader bank table")
    race = struct.unpack_from("<IIII", original, program_offset(0x0C31DE94 + 4 * 16))
    if race[1] != 5 or struct.unpack_from(
        "<IIIII", original, program_offset(race[0])
    ) != (2, 3, 3, 4, 5):
        raise ValueError("Race SFX bank separation no longer matches")
    for seq in (1, 2):
        ptr, num = struct.unpack_from(
            "<II", original, program_offset(0x0C31DE94 + seq * 16)
        )
        if num != 1 or u32(original, program_offset(ptr)) != 1:
            raise ValueError("Menu SFX bank selection no longer matches")
    patches = []
    ranges = []

    def put(address, data, expected):
        pos = program_offset(address)
        if (
            original[pos : pos + len(data)] != expected
            or modified[pos : pos + len(data)] != expected
        ):
            raise ValueError(
                f"Unexpected or overlapping menu SFX patch at {address:08x}"
            )
        modified[pos : pos + len(data)] = data
        ranges.append((pos, len(data)))
        patches.append(
            {
                "address": hex(address),
                "bytes": len(data),
                "old_hex": expected.hex(),
                "new_hex": data.hex(),
            }
        )

    code, end = build_wrapper()
    mapping = volume_map(ratio)
    if WRAPPER + len(code) > LEVEL_MAP or LEVEL_MAP + len(mapping) >= 0x0C400000:
        raise ValueError("Menu SFX injected data exceeds allocated padding")
    put(WRAPPER, code, b"\xff" * len(code))
    put(LEVEL_MAP, mapping, b"\xff" * len(mapping))
    for pointer in POINTERS:
        put(pointer, struct.pack("<I", WRAPPER), struct.pack("<I", SETTER))
    return ranges, {
        "enabled": True,
        "bank": "PACK21.bin",
        "bank_id": 1,
        "requested_gain_ratio": ratio,
        "default_control_before": 127,
        "default_control_after": mapping[127],
        "estimated_default_gain_ratio": 2
        ** ((LEVELS[mapping[127]] - LEVELS[127]) / 16),
        "race_banks_unchanged": [2, 3, 3, 4, 5],
        "code_range": [hex(WRAPPER), hex(end)],
        "volume_map": list(mapping),
        "patches": patches,
        "verification": "Static analysis and guarded patching; cabinet SFX attenuation untested",
    }
