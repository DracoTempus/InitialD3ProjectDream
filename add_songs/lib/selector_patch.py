"""Version-specific SH4 selector hooks, built without running the game.

Keep IDs 0-10 (race tracks), 11 (selector's NO BGM sentinel), and 11-17
(attract/results stream IDs outside the selector) unchanged. Added tracks
use stream IDs 18 onward and are inserted before the NO BGM selector choice.
"""

import struct
from rom_image import program_offset

CYCLE = 0x0C390800
DRAW = 0x0C390900
TITLES = 0x0C391000


class Code:
    """Small SH4 emitter with checked PC-relative relocations and literal pools."""

    def __init__(self, base):
        self.base = base
        self.data = bytearray()
        self.labels = {}
        self.fixups = []
        self.pool = {}

    def word(self, value):
        self.data.extend(struct.pack("<H", value))

    def label(self, name):
        if name in self.labels:
            raise ValueError("Duplicate code label")
        self.labels[name] = self.base + len(self.data)

    def branch(self, kind, label):
        self.fixups.append((len(self.data), kind, label))
        self.word(0)

    def literal(self, reg, value):
        name = "lit_" + str(value)
        self.pool[name] = value
        self.fixups.append((len(self.data), "literal", name, reg))
        self.word(0)

    def jump(self, address):
        self.literal(1, address)
        self.word(0x412B)  # jmp @r1
        self.word(0x0009)  # delay: nop

    def finish(self):
        while (self.base + len(self.data)) % 4:
            self.word(0x0009)
        code_end = self.base + len(self.data)
        for name, value in self.pool.items():
            self.label(name)
            self.data.extend(struct.pack("<I", value))
        for at, kind, name, *extra in self.fixups:
            pc = self.base + at
            target = self.labels[name]
            if kind == "literal":
                delta = target - ((pc + 4) & ~3)
                if delta % 4 or not 0 <= delta // 4 <= 255:
                    raise ValueError("Literal out of range")
                op = 0xD000 | (extra[0] << 8) | (delta // 4)
            else:
                delta = target - (pc + 4)
                if kind == "bra":
                    if delta % 2 or not -2048 <= delta // 2 <= 2047:
                        raise ValueError("Branch out of range")
                    op = 0xA000 | ((delta // 2) & 4095)
                elif delta % 2 or not -128 <= delta // 2 <= 127:
                    raise ValueError("Conditional branch out of range")
                else:
                    op = {"bt": 0x8900, "bf": 0x8B00}[kind] | ((delta // 2) & 255)
            struct.pack_into("<H", self.data, at, op)
        return bytes(self.data), code_end


def build_cycle(count):
    c = Code(CYCLE)
    c.literal(1, 0x0C92ED00)  # checked against stock input pointer by caller
    c.word(0x6010)  # mov.b @r1,r0
    c.word(0xC810)  # tst #0x10,r0
    c.branch("bt", "return")
    c.word(0x6143)  # mov r4,r1
    c.word(0x7110)  # add #0x10,r1
    c.word(0xE201)  # mov #1,r2
    c.word(0x2120)  # mov.b r2,@r1 (user has changed selection)
    c.word(0x5042)  # mov.l @(8,r4),r0
    c.word(0x7001)  # add #1,r0
    c.word(0x880B)  # old song 10 -> new stream 18
    c.branch("bt", "first_added")
    c.word(0x880C)  # NO BGM (11) -> first song (0)
    c.branch("bt", "first_stock")
    c.word(0x8800 | (18 + count))
    c.branch("bf", "store")
    c.word(0xE00B)  # after last added stream -> NO BGM
    c.branch("bt", "store")  # mov does not change T, still equal
    c.label("first_added")
    c.word(0xE012)
    c.branch("bt", "store")
    c.label("first_stock")
    c.word(0xE000)
    c.label("store")
    c.word(0x1402)  # mov.l r0,@(8,r4)
    c.literal(1, 0x0C31CE3D)
    c.word(0x2100)  # mov.b r0,@r1
    c.label("return")
    c.word(0x000B)
    c.word(0x0009)
    return c.finish()


def build_draw(
    count, title_x=224, title_y=430, native_first_chunk=None, show_ascii=True
):
    c = Code(DRAW)
    c.literal(0, 0x19C)
    c.word(0x00CE)  # mov.l @(r0,r12),r0: currently displayed stream ID
    c.word(0xE10A)
    c.word(0x3016)  # cmp/hi r1,r0
    c.branch("bf", "stock")
    c.word(0x70EE)  # subtract first added stream ID, 18
    c.word(0xE100 | count)
    c.word(0x3012)  # cmp/hs r1,r0: unsigned bounds check
    c.branch("bt", "silent")
    if native_first_chunk is not None:
        # Draw the added letter quads through the same loaded bank and calls
        # as stock song titles. Keep the index across both original calls.
        c.word(0x2F06)  # mov.l r0,@-r15
        c.literal(5, 0x20000 + native_first_chunk)
        c.word(0x350C)  # add r0,r5
        c.word(0x6483)  # mov r8,r4: original bank-2 model object
        c.word(0x4A0B)
        c.word(0x0009)  # jsr @r10: model lookup
        c.word(0x6403)  # mov r0,r4
        c.word(0x4B0B)
        c.word(0x0009)  # jsr @r11: original model draw
        c.word(0x60F6)  # mov.l @r15+,r0
        if not show_ascii:
            c.jump(0x0C19A2EA)  # shared cleanup; bypass ASCII renderer entirely
    c.word(0x4008)  # shll2 r0
    c.literal(1, TITLES)
    c.word(0x081E)  # mov.l @(r0,r1),r8: title string
    # Use the game's existing ASCII renderer. Position in screen pixels, not
    # font cells. Preserve both cursor coordinates for all other game text.
    c.literal(9, 0x0C986188)
    c.literal(10, 0x0C986180)
    c.word(0x6192)  # mov.l @r9,r1
    c.word(0x2F16)  # save old X
    c.word(0x61A2)
    c.word(0x2F16)  # save old Y
    c.literal(1, title_x)
    c.word(0x2912)  # mov.l r1,@r9
    c.literal(1, title_y)
    c.word(0x2A12)  # mov.l r1,@r10
    c.literal(1, 0x0C1FA880)
    c.word(0x6483)  # mov r8,r4
    c.word(0x410B)  # jsr @r1
    c.word(0x0009)
    c.word(0x61F6)
    c.word(0x2A12)  # restore Y
    c.word(0x61F6)
    c.word(0x2912)  # restore X
    c.jump(0x0C19A2EA)  # shared draw cleanup; original PR/frame restore
    c.label("stock")
    c.jump(0x0C19A2B4)  # original shift, table lookup and title sprite draw
    c.label("silent")
    c.jump(0x0C19A2E0)  # original NO BGM sprite path
    return c.finish()


def patch_selector(
    original,
    modified,
    tracks,
    cycle_target=CYCLE,
    title_x=224,
    title_y=430,
    native_first_chunk=None,
    show_ascii=True,
):
    count = len(tracks)
    if not (
        isinstance(title_x, int)
        and isinstance(title_y, int)
        and 0 <= title_x < 640
        and 0 <= title_y < 480
    ):
        raise ValueError("Title position must lie inside the 640x480 screen")
    if not 1 <= count <= 8:
        raise ValueError("Selector supports 1-8 added streams")
    if struct.unpack_from("<I", original, program_offset(0x0C114084))[0] != 0x0C92ED00:
        raise ValueError("Unexpected selector input pointer")
    allowed = []
    patches = []

    def put(address, data, expected=None):
        pos = program_offset(address)
        before = original[pos : pos + len(data)]
        if expected is None:
            expected = b"\xff" * len(data)
        if before != expected:
            raise ValueError(f"Unexpected original bytes at {address:08x}")
        modified[pos : pos + len(data)] = data
        allowed.append((pos, len(data)))
        patches.append(
            {
                "address": hex(address),
                "bytes": len(data),
                "old_hex": before.hex(),
                "new_hex": data.hex(),
            }
        )

    cycle, cycle_end = build_cycle(count)
    draw, draw_end = build_draw(count, title_x, title_y, native_first_chunk, show_ascii)
    if CYCLE + len(cycle) > DRAW or DRAW + len(draw) > TITLES:
        raise ValueError("Selector code regions overlap")
    put(CYCLE, cycle)
    put(DRAW, draw)
    title_data = bytearray(count * 4)
    for i, track in enumerate(tracks):
        title = track["title"].strip().upper()
        if not 1 <= len(title) <= 28 or any(not 32 <= ord(ch) <= 126 for ch in title):
            raise ValueError("Song titles must be 1-28 printable ASCII characters")
        struct.pack_into("<I", title_data, i * 4, TITLES + len(title_data))
        title_data.extend(title.encode("ascii") + b"\0")
    put(TITLES, title_data)
    # Jump stubs replace complete original instructions, with aligned pools.
    for address, target, expected in [
        (0x0C114040, cycle_target, bytes.fromhex("862f10d1e62f224f10604368")),
        (0x0C19A2AA, DRAW, bytes.fromhex("2b90ce000ae11630158d")),
    ]:
        stub = Code(address)
        stub.jump(target)
        data, _ = stub.finish()
        if len(data) != len(expected):
            raise ValueError("Hook length mismatch")
        put(address, data, expected)
    return allowed, {
        "enabled": True,
        "selection_order": list(range(11)) + list(range(18, 18 + count)) + ["NO BGM"],
        "no_bgm_id": 11,
        "title_renderer": f"existing ASCII font at x={title_x},y={title_y}",
        "code_ranges": [[hex(CYCLE), hex(cycle_end)], [hex(DRAW), hex(draw_end)]],
        "patches": patches,
        "verification": "static only; awaits user cabinet test",
    }
