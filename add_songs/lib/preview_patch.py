"""Experimental, statically assembled selector previews for the verified BIN.

Uses the game's managed stream object and its existing stop/release path.
Never executes SH-4. See research/preview-*.txt for original disassembly.
"""

import struct
from selector_patch import Code, CYCLE
from rom_image import program_offset, u32

WRAPPER = 0x0C391400
TICK = 0x0C391500
STOP = 0x0C391900
FINISH = 0x0C391A00
MUTE = 0x0C391B00
CONFIRM = 0x0C391C00
DESTROY = 0x0C391D00
STATE = 0x0C391F00
# State words: selector, selected ID, delay, owned stream, muted sequence,
# saved sequence volume, sound-bank ID, saved sequence track ID.
STREAM_GLOBAL = 0x0C31DE0C
SEQUENCE_GLOBAL = 0x0C31DE08
BANK_GLOBAL = 0x0C31DE58


class Asm(Code):
    def mov(self, dst, src):
        self.word(0x6003 | (dst << 8) | (src << 4))

    def imm(self, reg, value):
        if not -128 <= value <= 127:
            raise ValueError("Immediate outside signed byte")
        self.word(0xE000 | (reg << 8) | (value & 255))

    def add(self, reg, value):
        self.word(0x7000 | (reg << 8) | (value & 255))

    def ld(self, dst, base, offset=0):
        assert offset % 4 == 0 and 0 <= offset <= 60
        self.word(0x5000 | (dst << 8) | (base << 4) | (offset // 4))

    def st(self, src, base, offset=0):
        assert offset % 4 == 0 and 0 <= offset <= 60
        self.word(0x1000 | (base << 8) | (src << 4) | (offset // 4))

    def push(self, reg):
        self.word(0x2F06 | (reg << 4))

    def pop(self, reg):
        self.word(0x60F6 | (reg << 8))

    def eq(self, a, b):
        self.word(0x3000 | (a << 8) | (b << 4))

    def zero(self, reg):
        self.word(0x2008 | (reg << 8) | (reg << 4))

    def call(self, addr):
        self.literal(1, addr)
        self.word(0x410B)
        self.word(0x0009)

    def go(self, label):
        self.branch("bra", label)
        self.word(0x0009)

    def when(self, kind, label):
        # A short inverted branch over an unconditional 12-bit branch.
        skip = "skip_" + str(len(self.data))
        self.branch("bf" if kind == "bt" else "bt", skip)
        self.go(label)
        self.label(skip)

    def enter(self, *regs):
        self.word(0x4F22)  # sts.l PR,@-r15
        for reg in regs:
            self.push(reg)

    def leave(self, *regs):
        for reg in reversed(regs):
            self.pop(reg)
        self.word(0x4F26)
        self.word(0x000B)
        self.word(0x0009)

    def global_(self, dst, address):
        self.literal(dst, address)
        self.ld(dst, dst)

    def tail(self, address, reg=0):
        self.literal(reg, address)
        self.word(0x402B | (reg << 8))
        self.word(0x0009)


def wrapper():
    c = Asm(WRAPPER)
    c.enter(8)
    c.mov(8, 4)
    c.call(CYCLE)
    c.mov(4, 8)
    c.call(TICK)
    c.leave(8)
    return c.finish()


def stop():
    c = Asm(STOP)
    c.enter(8)
    c.literal(8, STATE)
    c.ld(4, 8, 12)
    c.zero(4)
    c.branch("bt", "done")
    c.global_(0, STREAM_GLOBAL)
    c.eq(0, 4)
    c.branch("bf", "done")
    c.global_(0, BANK_GLOBAL)
    c.ld(2, 8, 24)
    c.eq(0, 2)
    c.branch("bf", "done")
    c.call(0x0C14DC40)  # stop + release port, mark handle -1
    c.label("done")
    c.imm(0, 0)
    c.st(0, 8, 12)
    c.leave(8)
    return c.finish()


def finish():
    c = Asm(FINISH)
    c.enter(8)
    c.literal(8, STATE)
    c.call(STOP)
    c.ld(4, 8, 16)
    c.zero(4)
    c.branch("bt", "reset")
    c.global_(0, SEQUENCE_GLOBAL)
    c.eq(0, 4)
    c.branch("bf", "reset")
    c.global_(0, BANK_GLOBAL)
    c.ld(2, 8, 24)
    c.eq(0, 2)
    c.branch("bf", "reset")
    c.ld(0, 4, 28)
    c.ld(2, 8, 28)
    c.eq(0, 2)
    c.branch("bf", "reset")
    c.ld(5, 8, 20)
    c.mov(2, 4)
    c.add(2, 24)
    c.word(0x2251)  # mov.w r5,@r2
    c.call(0x0C143100)  # apply restored sequence volume (also handles saved zero)
    c.label("reset")
    c.imm(0, 0)
    for off in (0, 12, 16, 20, 24, 28):
        c.st(0, 8, off)
    c.imm(0, -1)
    c.st(0, 8, 4)
    c.st(0, 8, 8)
    c.leave(8)
    return c.finish()


def mute():
    c = Asm(MUTE)
    c.enter(8)
    c.literal(8, STATE)
    c.ld(0, 8, 16)
    c.zero(0)
    c.branch("bf", "done")
    c.global_(4, SEQUENCE_GLOBAL)
    c.zero(4)
    c.branch("bt", "done")
    c.st(4, 8, 16)
    c.mov(2, 4)
    c.add(2, 24)
    c.word(0x6021)  # mov.w @r2,r0
    c.st(0, 8, 20)
    c.ld(0, 4, 28)
    c.st(0, 8, 28)
    # The stock setter treats argument zero as "reapply saved volume".
    # Set the saved field to zero first; merely passing zero would NOT mute.
    c.imm(5, 0)
    c.word(0x2251)
    c.call(0x0C143100)
    c.label("done")
    c.leave(8)
    return c.finish()


def tick(count, delay, volume, added_volume=None):
    c = Asm(TICK)
    c.enter(8, 9, 10, 11)
    c.mov(9, 4)
    c.literal(8, STATE)
    c.global_(11, BANK_GLOBAL)
    c.imm(0, 1)
    c.eq(11, 0)
    c.branch("bt", "bank_ok")
    c.imm(0, 2)
    c.eq(11, 0)
    c.when("bf", "inactive")
    c.label("bank_ok")
    c.ld(0, 9, 12)
    c.imm(2, 1)
    c.eq(0, 2)
    c.when("bt", "inactive")  # BGM OFF
    c.ld(0, 8)
    c.eq(0, 9)
    c.branch("bf", "new_owner")
    c.ld(0, 8, 24)
    c.eq(0, 11)
    c.branch("bt", "selected")
    c.label("new_owner")
    c.call(FINISH)
    c.st(9, 8)
    c.st(11, 8, 24)
    c.call(MUTE)
    c.label("selected")
    c.ld(10, 9, 8)
    c.ld(0, 8, 4)
    c.eq(10, 0)
    c.branch("bt", "same")
    c.call(STOP)
    c.st(10, 8, 4)
    c.imm(0, delay)
    c.st(0, 8, 8)
    c.go("done")
    c.label("same")
    c.ld(0, 8, 8)
    c.word(0x4011)  # cmp/pz r0
    c.when("bf", "done")  # -1 = attempted; never load every frame
    c.zero(0)
    c.branch("bt", "start")
    c.add(0, -1)
    c.st(0, 8, 8)
    c.go("done")
    c.label("start")
    c.imm(0, -1)
    c.st(0, 8, 8)
    c.imm(0, 10)
    c.word(0x3A06)  # cmp/hi r0,r10 (unsigned)
    c.branch("bf", "valid")
    c.imm(0, 18)
    c.word(0x3A02)  # cmp/hs r0,r10
    c.when("bf", "done")  # NO BGM and non-race IDs
    c.imm(0, 18 + count)
    c.word(0x3A02)
    c.when("bt", "done")
    c.label("valid")
    c.global_(4, STREAM_GLOBAL)
    c.zero(4)
    c.when("bt", "done")
    c.st(4, 8, 12)
    c.mov(5, 10)
    c.call(0x0C14D9E0)  # replace/load WITHOUT starting at stock volume
    c.ld(4, 8, 12)
    c.imm(5, volume)
    if added_volume is not None and added_volume != volume:
        # r10 is the selected stream ID, preserved across the loader call.
        # Only stock race IDs 0..10 and added IDs 18..18+count-1 reach here.
        c.imm(0, 18)
        c.word(0x3A02)  # cmp/hs r0,r10
        c.branch("bf", "preview_level_ready")
        c.imm(5, added_volume)
        c.label("preview_level_ready")
    c.call(0x0C14DD80)
    c.ld(4, 8, 12)
    c.call(0x0C14DCE0)
    c.go("done")
    c.label("inactive")
    c.call(FINISH)
    c.label("done")
    c.leave(8, 9, 10, 11)
    return c.finish()


def exit_wrapper(address, original_bytes, resume):
    c = Asm(address)
    # Preserve incoming arguments and volatile registers before replaying the
    # displaced original prologue. The original code then restores its own PR.
    c.enter(*range(8))
    c.literal(1, STATE)
    c.ld(0, 1)
    c.eq(0, 4)
    c.branch("bf", "resume")
    c.call(FINISH)
    c.label("resume")
    for reg in reversed(range(8)):
        c.pop(reg)
    c.word(0x4F26)
    c.data.extend(original_bytes)
    # r1 and T are live after both displaced prologues. r0 is scratch here.
    c.tail(resume, 0)
    return c.finish()


def patch_preview(original, modified, count, options):
    delay = options.get("delay_frames", 30)
    volume = options.get("volume", 64)
    added_volume = options.get("added_volume", volume)
    if not isinstance(delay, int) or not 1 <= delay <= 120:
        raise ValueError("Preview delay must be 1-120 frames")
    if not isinstance(volume, int) or not 0 <= volume <= 127:
        raise ValueError("Preview volume must be 0-127")
    if not isinstance(added_volume, int) or not 0 <= added_volume <= 127:
        raise ValueError("Added preview volume must be 0-127")
    if not 1 <= count <= 8:
        raise ValueError("Unsupported preview track count")
    ranges = []
    patches = []
    code_ranges = []

    def put(address, data, expected=None):
        pos = program_offset(address)
        before = original[pos : pos + len(data)]
        if expected is None:
            expected = b"\xff" * len(data)
        if before != expected:
            raise ValueError(f"Unexpected original preview bytes at {address:08x}")
        if modified[pos : pos + len(data)] != before:
            raise ValueError("Preview overlaps another patch")
        modified[pos : pos + len(data)] = data
        ranges.append((pos, len(data)))
        patches.append(
            {
                "address": hex(address),
                "bytes": len(data),
                "old_hex": before.hex(),
                "new_hex": data.hex(),
            }
        )

    # These pointers and the two prologues are guards against a different ROM.
    for addr, value in [
        (0x0C141CE8, STREAM_GLOBAL),
        (0x0C141EA0, SEQUENCE_GLOBAL),
        (0x0C141B30, BANK_GLOBAL),
        (0x0C141CEC, 0x0C14D9E0),
        (0x0C141CF0, 0x0C14DCE0),
        (0x0C141E64, 0x0C14DD80),
        (0x0C1525FC, 0x0C143100),
    ]:
        if u32(original, program_offset(addr)) != value:
            raise ValueError("Unexpected audio function/global pointer")
    confirm_bytes = bytes.fromhex("862f4368e62f8361224f1071")
    destroy_bytes = bytes.fromhex("01e1e62f1925224f5825")
    # Destructor prologue is ten bytes; include no branch in a trampoline.
    # A 12-byte absolute jump would consume its branch. Use a short entry BRA
    # to a nearby verified padding island, which then jumps to DESTROY.
    # The island at 0x0C114108 is 24 bytes of stock NOPs, after literal pools.
    island = 0x0C114108
    if (
        original[program_offset(0x0C113FE0) : program_offset(0x0C113FE0) + 10]
        != destroy_bytes
    ):
        raise ValueError("Unexpected destructor prologue")
    routines = [
        (WRAPPER, TICK, wrapper()),
        (TICK, STOP, tick(count, delay, volume, added_volume)),
        (STOP, FINISH, stop()),
        (FINISH, MUTE, finish()),
        (MUTE, CONFIRM, mute()),
        (CONFIRM, DESTROY, exit_wrapper(CONFIRM, confirm_bytes, 0x0C1140AC)),
        (DESTROY, STATE, exit_wrapper(DESTROY, destroy_bytes, 0x0C113FEA)),
    ]
    for addr, limit, (data, end) in routines:
        if addr + len(data) > limit:
            raise ValueError("Preview routine overlaps next allocation")
        put(addr, data)
        code_ranges.append([hex(addr), hex(end)])
    put(STATE, struct.pack("<IiIIIIII", 0, -1, 0, 0, 0, 0, 0, 0))
    stub = Code(0x0C1140A0)
    stub.jump(CONFIRM)
    data, _ = stub.finish()
    if len(data) != len(confirm_bytes):
        raise ValueError("Confirm hook length mismatch")
    put(0x0C1140A0, data, confirm_bytes)
    # Entry branch covers only mov #1,r1 and push r14; both replayed later.
    displacement = (island - (0x0C113FE0 + 4)) // 2
    if not -2048 <= displacement <= 2047:
        raise ValueError("Destructor island out of range")
    put(
        0x0C113FE0,
        struct.pack("<HH", 0xA000 | (displacement & 4095), 9),
        destroy_bytes[:4],
    )
    stub = Code(island)
    stub.jump(DESTROY)
    data, _ = stub.finish()
    put(island, data, bytes.fromhex("0900") * (len(data) // 2))
    # Selection sequence 2 originally omits the managed stream object.
    # Enable its normal allocation/destruction, as already used by sequence 1.
    put(0x0C31DEC0, struct.pack("<I", 1), struct.pack("<I", 0))
    return ranges, {
        "enabled": True,
        "experimental": True,
        "delay_frames": delay,
        "volume": volume,
        "added_volume": added_volume,
        "sound_sequences": [1, 2],
        "menu_music": "saved volume muted; restored at confirmation/destruction",
        "cleanup": "release owned stream on change, confirmation and destruction",
        "state_address": hex(STATE),
        "code_ranges": code_ranges,
        "patches": patches,
        "verification": "static assembly and file checks only; cabinet test pending",
    }
