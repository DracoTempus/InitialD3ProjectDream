"""Synthetic binary checks only; no ROM or CPU execution."""

import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delocalize import NamePatcher, fullwidth_codes


class NameTests(unittest.TestCase):
    def fixture(self):
        patcher = NamePatcher.__new__(NamePatcher)
        data = bytearray(b"\xff" * 256)
        data[20:30] = b"*HI IGGY!\x00"
        struct.pack_into("<I", data, 80, 0x1014)
        patcher.editor = SimpleNamespace(data=data, allowed=[])
        patcher.program_base = 0x1000
        patcher.program_offset = 0
        patcher.program_size = 256
        patcher.profile = {"allocation_start": 0x1080, "allocation_end": 0x1100}
        patcher.allocations = []
        return patcher

    def entry(self):
        return dict(
            id="name-reference",
            kind="dialogue",
            expected_address=0x1014,
            expected_hex=b"*HI IGGY!".hex(),
            replacement="*HI ITSUKI!",
            pointers=[0x1050],
        )

    def test_relocation_and_idempotence(self):
        patcher = self.fixture()
        result = patcher.patch_string(self.entry())
        target = struct.unpack_from("<I", patcher.editor.data, 80)[0]
        self.assertEqual(patcher.read_string(target), b"*HI ITSUKI!")
        self.assertEqual(patcher.read_string(0x1014), b"*HI IGGY!")
        self.assertEqual(result["status"], "applied")
        before = bytes(patcher.editor.data)
        self.assertEqual(
            patcher.patch_string(self.entry())["status"], "already_applied"
        )
        self.assertEqual(patcher.editor.data, before)

    def test_second_pointer_conflict_changes_nothing(self):
        patcher = self.fixture()
        entry = self.entry()
        entry["pointers"].append(0x1054)
        before = bytes(patcher.editor.data)
        with self.assertRaises(ValueError):
            patcher.patch_string(entry)
        self.assertEqual(patcher.editor.data, before)
        self.assertEqual(patcher.editor.allowed, [])

    def test_occupied_allocation_changes_nothing(self):
        patcher = self.fixture()
        patcher.editor.data[128:] = b"X" * 128
        before = bytes(patcher.editor.data)
        with self.assertRaisesRegex(ValueError, "No space"):
            patcher.patch_string(self.entry())
        self.assertEqual(patcher.editor.data, before)

    def test_control_bytes_and_script_marker(self):
        for replacement in ("HI ITSUKI!", "*HI ITSUKI!\n", "*HI\0ITSUKI!"):
            patcher = self.fixture()
            entry = self.entry()
            entry["replacement"] = replacement
            with self.assertRaises(ValueError):
                patcher.patch_string(entry)

    def test_alternate_limit_reserves_speaker_and_separator(self):
        entry = self.entry()
        entry.update(kind="alternate_dialogue", replacement="A" * 48)
        with self.assertRaisesRegex(ValueError, "budget"):
            self.fixture().patch_string(entry)
        entry["replacement"] = "A" * 47
        self.assertEqual(self.fixture().patch_string(entry)["status"], "applied")

    def test_mixed_ascii_and_encoded_punctuation(self):
        patcher = self.fixture()
        patcher.editor.data[20:26] = b"TAK\xa1\xc4\0"
        entry = self.entry()
        entry.update(
            kind="alternate_dialogue",
            expected_hex=b"TAK\xa1\xc4".hex(),
            replacement="TAKUMI",
            replacement_hex=b"TAKUMI\xa1\xc4".hex(),
        )
        result = patcher.patch_string(entry)
        self.assertEqual(patcher.read_string(result["address"]), b"TAKUMI\xa1\xc4")

    def test_font_encoding(self):
        self.assertEqual(
            fullwidth_codes("ITSUKI"), "ＩＴＳＵＫＩ".encode("euc_jp")
        )

    def test_preferred_allocation_conflict(self):
        patcher = self.fixture()
        patcher.editor.data[128:132] = b"KEEP"
        entry = self.entry()
        entry["preferred_address"] = 0x1080
        with self.assertRaisesRegex(ValueError, "occupied"):
            patcher.patch_string(entry)

    def test_missing_references_are_not_reported_as_already_patched(self):
        entry = self.entry()
        entry["pointers"] = []
        with self.assertRaisesRegex(ValueError, "pointer sites"):
            self.fixture().patch_string(entry)


if __name__ == "__main__":
    unittest.main()
