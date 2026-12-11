"""Small, strict reader/editor for the verified ID3 embedded ISO and Joliet trees."""

from dataclasses import dataclass
import struct

ISO_BASE = 0x800000
SECTOR = 2048
PROGRAM_OFFSET = 0x500
PROGRAM_BASE = 0x0C020000
PROGRAM_SIZE = 0x400000


def u32(data, at):
    return struct.unpack_from("<I", data, at)[0]


def both32(data, at, value):
    struct.pack_into("<I", data, at, value)
    struct.pack_into(">I", data, at + 4, value)


def program_offset(address):
    offset = address - PROGRAM_BASE
    if not 0 <= offset < PROGRAM_SIZE:
        raise ValueError("Address outside loaded program")
    return PROGRAM_OFFSET + offset


@dataclass
class Record:
    path: str
    record_offset: int
    extent: int
    size: int
    is_directory: bool
    raw: bytes

    @property
    def offset(self):
        return ISO_BASE + self.extent * SECTOR


class Volume:
    def __init__(self, data, descriptor_sector):
        self.data = data
        self.descriptor = ISO_BASE + descriptor_sector * SECTOR
        p = self.descriptor
        if data[p + 1 : p + 7] != b"CD001\x01" or data[p] not in (1, 2):
            raise ValueError("Unsupported volume descriptor")
        self.joliet = data[p] == 2
        if self.joliet and data[p + 88 : p + 91] != b"%/E":
            raise ValueError("Unsupported supplementary volume")
        if struct.unpack_from("<H", data, p + 128)[0] != SECTOR:
            raise ValueError("Unexpected logical sector size")
        self.records = {}
        self.directories = {}
        self._walk(u32(data, p + 158), u32(data, p + 166), "", set())

    def _walk(self, extent, size, path, seen):
        if extent in seen:
            raise ValueError("Repeated directory extent")
        seen.add(extent)
        start = ISO_BASE + extent * SECTOR
        end = start + size
        if not ISO_BASE <= start <= end <= len(self.data):
            raise ValueError("Directory outside image")
        entries = []
        p = start
        while p < end:
            length = self.data[p]
            if not length:
                p = (p // SECTOR + 1) * SECTOR
                continue
            if (
                length < 34
                or p + length > end
                or p // SECTOR != (p + length - 1) // SECTOR
            ):
                raise ValueError("Bad directory record")
            raw = bytes(self.data[p : p + length])
            name = raw[33 : 33 + raw[32]]
            loc, count = u32(raw, 2), u32(raw, 10)
            if (
                loc != struct.unpack_from(">I", raw, 6)[0]
                or count != struct.unpack_from(">I", raw, 14)[0]
            ):
                raise ValueError("Endian mirror mismatch")
            directory = bool(raw[25] & 2)
            if name in (b"\x00", b"\x01"):
                child = "." if name == b"\x00" else ".."
            else:
                name = name.decode("utf-16-be" if self.joliet else "ascii").split(";")[
                    0
                ]
                child = path + "/" + name
            entry = Record(child, p, loc, count, directory, raw)
            if entry.offset + count > len(self.data):
                raise ValueError("File outside image: " + child)
            entries.append(entry)
            if child not in (".", ".."):
                self.records[child.lower()] = entry
                if directory:
                    self._walk(loc, count, child, seen)
            p += length
        self.directories[path.lower()] = (start, size, entries)

    def add_file(self, parent, name, offset, size):
        if offset < ISO_BASE or (offset - ISO_BASE) % SECTOR:
            raise ValueError("File must start at an ISO sector boundary")
        start, directory_size, entries = self.directories[parent.lower()]
        if (parent + "/" + name).lower() in self.records:
            raise ValueError("File already exists")
        if not self.joliet:
            name = name.upper()
        # The game's Joliet tree uses literal names with NO ISO version suffix.
        # Its loader requests exactly those names; do not silently add ';1'.
        identifier = (
            name.encode("utf-16-be") if self.joliet else (name + ";1").encode("ascii")
        )
        length = 33 + len(identifier) + (len(identifier) % 2 == 0)
        if length > 255:
            raise ValueError("Filename too long")
        raw = bytearray(length)
        # Copy the original record timestamp and volume number, not its flags.
        template = next(e.raw for e in entries if not e.is_directory)
        raw[0] = length
        both32(raw, 2, (offset - ISO_BASE) // SECTOR)
        both32(raw, 10, size)
        raw[18:25] = template[18:25]
        raw[28:32] = template[28:32]
        raw[32] = len(identifier)
        raw[33 : 33 + len(identifier)] = identifier
        records = [e.raw for e in entries if e.path in (".", "..")]
        normal = [e.raw for e in entries if e.path not in (".", "..")] + [bytes(raw)]
        normal.sort(key=lambda r: r[33 : 33 + r[32]])
        records.extend(normal)
        rebuilt = bytearray(directory_size)
        cursor = 0
        for record in records:
            if cursor // SECTOR != (cursor + len(record) - 1) // SECTOR:
                cursor = (cursor // SECTOR + 1) * SECTOR
            if cursor + len(record) > directory_size:
                raise ValueError(
                    "Directory expansion required; stop rather than overwrite adjacent data"
                )
            rebuilt[cursor : cursor + len(record)] = record
            cursor += len(record)
        self.data[start : start + directory_size] = rebuilt
        both32(
            self.data,
            self.descriptor + 80,
            (len(self.data) - ISO_BASE + SECTOR - 1) // SECTOR,
        )
        return (start, directory_size)
