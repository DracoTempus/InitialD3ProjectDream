"""Check the pitch/format guards without encoding a song or executing a game."""

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from add_songs import check_audio, check_requirements
from spsd_audio import pitch_word


class AudioTests(unittest.TestCase):
    def fixture(self, rate=18000):
        audio = bytearray(64 + 32768)
        audio[:8] = b"SPSD\x01\x01\x00\x04"
        audio[8:12] = b"\x03\x81\xff\x00"
        struct.pack_into("<I", audio, 12, 32768)
        struct.pack_into("<H", audio, 34, pitch_word(rate))
        struct.pack_into("<H", audio, 42, rate)
        return audio

    def test_supported_rates(self):
        for rate in (18000, 22050):
            self.assertEqual(check_audio(self.fixture(rate))["sample_rate"], rate)

    def test_pitch_metadata_mismatch_is_rejected(self):
        audio = self.fixture()
        struct.pack_into("<H", audio, 34, pitch_word(22050))
        with self.assertRaisesRegex(ValueError, "pitch"):
            check_audio(audio)

    def test_truncated_audio_is_rejected(self):
        with self.assertRaises(ValueError):
            check_audio(self.fixture()[:-1])

    def test_missing_dependency_fails_without_installing(self):
        from unittest.mock import patch

        with patch("add_songs.importlib.util.find_spec", return_value=None):
            with self.assertRaisesRegex(ValueError, "Pillow"):
                check_requirements()


if __name__ == "__main__":
    unittest.main()
