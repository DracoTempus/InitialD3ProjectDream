"""Shared file/ISO operations. Input hashes are informational, never a whitelist.

Reference research used English main-program SHA256
efda831f1212db54cc2e4ba53424fe390f91b2daabb07e93c1e389c3736d0335.
That is a provenance comment, not an input acceptance condition.
"""

import hashlib, json, os, struct, zlib
from pathlib import Path
import rom_image
from rom_image import Volume, SECTOR, both32


def number(value):
    return int(value, 0) if isinstance(value, str) else int(value)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=True) + "\n", encoding="utf-8"
    )


def unpack_payload(data):
    if not data.startswith(b"NMZIP"):
        return bytes(data)
    if len(data) < 32:
        raise ValueError("Truncated NMZIP")
    size = struct.unpack_from("<I", data, 28)[0]
    if size > 128 * 1024 * 1024:
        raise ValueError("NMZIP exceeds 128 MiB expansion bound")
    decoder = zlib.decompressobj()
    raw = decoder.decompress(data[32:], size + 1)
    if len(raw) != size or not decoder.eof:
        raise ValueError("NMZIP length/stream mismatch")
    return raw


def pack_payload(template, raw):
    if not template.startswith(b"NMZIP"):
        return bytes(raw)
    header = bytearray(template[:32])
    struct.pack_into("<I", header, 28, len(raw))
    result = bytes(header) + zlib.compress(raw, 9)
    if unpack_payload(result) != raw:
        raise ValueError("NMZIP roundtrip failed")
    return result


def configure_iso(data):
    """Locate a primary ISO descriptor; reject ambiguous embedded images."""
    candidates = []
    pos = 0
    while True:
        pos = data.find(b"\x01CD001\x01", pos)
        if pos < 0:
            break
        base = pos - 16 * SECTOR
        pos += 1
        if base < 0 or base % SECTOR:
            continue
        rom_image.ISO_BASE = base
        try:
            Volume(data, 16)
        except (ValueError, UnicodeError, struct.error):
            continue
        candidates.append(base)
    if len(candidates) != 1:
        raise ValueError(f"Expected one embedded ISO, found {len(candidates)}")
    rom_image.ISO_BASE = candidates[0]
    sectors = []
    for sector in range(16, 48):
        off = candidates[0] + sector * SECTOR
        if data[off : off + 1] == b"\xff":
            break
        if data[off + 1 : off + 7] != b"CD001\x01":
            break
        if data[off] in (1, 2):
            Volume(data, sector)
            sectors.append(sector)
    return candidates[0], sectors


class ImageEditor:
    def __init__(self, data):
        self.data = bytearray(data)
        self.base, self.sectors = configure_iso(self.data)
        self.allowed = []
        self.changes = []

    def volume(self):
        return Volume(
            self.data,
            next(
                (s for s in self.sectors if self.data[self.base + s * SECTOR] == 2),
                self.sectors[0],
            ),
        )

    def asset(self, path):
        r = self.volume().records[path.lower()]
        return bytes(self.data[r.offset : r.offset + r.size])

    def update_sizes(self):
        for sector in self.sectors:
            off = self.base + sector * SECTOR + 80
            both32(self.data, off, (len(self.data) - self.base) // SECTOR)
            self.allowed.append((off, 8))

    def append(self, data):
        self.data.extend(b"\0" * (-len(self.data) % SECTOR))
        start = len(self.data)
        self.data.extend(data)
        self.data.extend(b"\0" * (-len(self.data) % SECTOR))
        self.update_sizes()
        return start

    def replace_asset(self, path, payload, force_append=False, extra_capacity=0):
        before = self.volume().records[path.lower()]
        capacity = (before.size + SECTOR - 1) // SECTOR * SECTOR + extra_capacity
        if force_append or len(payload) > capacity:
            start = self.append(payload)
        else:
            start = before.offset
            owners = [
                r
                for r in self.volume().records.values()
                if not r.is_directory
                and r.size
                and r.offset < start + capacity
                and r.offset + r.size > start
            ]
            if any(r.offset != before.offset for r in owners):
                raise ValueError("Asset allocation overlaps another file")
            self.data[start : start + len(payload)] = payload
            self.allowed.append((start, len(payload)))
        for sector in self.sectors:
            matches = [
                r
                for r in Volume(self.data, sector).records.values()
                if not r.is_directory
                and (r.offset, r.size) == (before.offset, before.size)
            ]
            if len(matches) != 1:
                raise ValueError("Asset alias missing or ambiguous")
            r = matches[0]
            both32(self.data, r.record_offset + 2, (start - self.base) // SECTOR)
            both32(self.data, r.record_offset + 10, len(payload))
            self.allowed.extend([(r.record_offset + 2, 8), (r.record_offset + 10, 8)])
        if self.asset(path) != payload:
            raise ValueError("Asset write verification failed")
        entry = dict(
            path=path,
            old_offset=before.offset,
            new_offset=start,
            old_bytes=before.size,
            new_bytes=len(payload),
            sha256=sha(payload),
        )
        self.changes.append(entry)
        return entry

    def add_file(self, parent, name, payload):
        start = self.append(payload)
        for sector in self.sectors:
            self.allowed.append(
                Volume(self.data, sector).add_file(parent, name, start, len(payload))
            )
        if self.asset(parent + "/" + name) != payload:
            raise ValueError("Appended file verification failed")
        return start

    def replace_graphics(self, replacements):
        # Reclaim the old adjacent common texture table sector after relocating
        # the table. This avoids appending the entire ~600 KiB texture archive.
        pre = "/model/v3sk00common/v3sk00common"
        tp = pre + "_tex.tbl"
        bp = pre + "_tex.bin.nz"
        extra = 0
        if tp in replacements and bp in replacements:
            records = self.volume().records
            t, b = records[tp], records[bp]
            cap = (b.size + SECTOR - 1) // SECTOR * SECTOR
            if (
                b.offset + cap == t.offset
                and t.size <= SECTOR
                and len(replacements[bp]) <= cap + SECTOR
            ):
                self.replace_asset(tp, replacements[tp], force_append=True)
                extra = SECTOR
        for path, payload in replacements.items():
            if path == tp and extra:
                continue
            self.replace_asset(path, payload, extra_capacity=extra if path == bp else 0)


def verify_unchanged(before, after, ranges):
    cursor = 0
    for off, size in sorted(ranges):
        if off < 0 or size < 0:
            raise ValueError("Invalid declared range")
        end = min(off, len(before))
        if end > cursor and before[cursor:end] != after[cursor:end]:
            raise ValueError(f"Unexpected change before {off:#x}")
        cursor = max(cursor, min(len(before), off + size))
    if before[cursor:] != after[cursor : len(before)]:
        raise ValueError("Unexpected trailing change")
    if len(after) < len(before):
        raise ValueError("Image shortened")


def output_image(source, output, data, dry_run=False):
    source = Path(source).resolve()
    output = Path(output).resolve()
    if source == output:
        raise ValueError("Output must differ from input")
    if output.exists():
        raise ValueError("Output already exists; choose a new filename")
    if dry_run:
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive create also refuses existing files and symlinks at write time.
    with output.open("xb") as stream:
        stream.write(data)
    with output.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha(data):
            raise ValueError("Written output differs")
