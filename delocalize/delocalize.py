"""Restore TAKUMI and ITSUKI names in supported Initial D 3 text and artwork.

Usage: python delocalize.py game.bin --output game-names.bin

Requires Python 3.11+ and Pillow 10+. Nothing is installed or downloaded.
Local expected bytes and image rectangles protect unrelated modifications.
Unsupported entries are reported individually; --strict requires every entry.
"""

import argparse
import importlib.util
import json
import struct
import sys
from pathlib import Path

TOOL_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIRECTORY / "lib"))

from common import (
    ImageEditor,
    number,
    output_image,
    pack_payload,
    read_json,
    sha,
    unpack_payload,
    verify_unchanged,
    write_json,
)

DEFAULT_PROFILE = TOOL_DIRECTORY / "profiles/english-names.json"
DEFAULT_IMAGE_CAPACITY_BYTES = 256 * 1024 * 1024
POINTER_BYTES = 4
PROGRAM_ADDRESS_ALIGNMENT = 4
FONT_MAP_COLUMNS = 96
FONT_CODE_ORIGIN = 0xA0
MISSING_GLYPH = 0xFFFF
ALTERNATE_SPEAKER_BUFFER_BYTES = 10  # strcpy destination stride at 0x0C1CD378.
# 60-byte field at object +0x18, ending before +0x54. Reserve nine name
# bytes, three bytes for " : ", and the terminator. Dynamic @M fragments
# require a separate combined-length audit and are absent from this profile.
ALTERNATE_TEXT_BUDGET = 60 - 9 - 3 - 1


def check_requirements(profile_path):
    """Check local requirements only; no package manager or network access."""
    if sys.version_info < (3, 11):
        raise ValueError("Python 3.11 or newer is required.")
    if importlib.util.find_spec("PIL") is None:
        raise ValueError(
            "Pillow 10+ is required. Install it separately before running this tool."
        )
    from PIL import __version__ as pillow_version

    if int(pillow_version.split(".")[0]) < 10:
        raise ValueError("Pillow 10 or newer is required.")
    if not profile_path.is_file():
        raise ValueError(f"Missing name profile: {profile_path}")
    profile = read_json(profile_path)
    asset_root = profile_path.parent.parent
    for image in profile.get("images", []):
        for key in ("before", "after"):
            if not (asset_root / image[key]).is_file():
                raise ValueError(
                    f"Missing image: {image[key]}. Copy the complete tool folder."
                )
    for extension in profile.get("font_extensions", []):
        for name in extension["names"]:
            if not (asset_root / name["image"]).is_file():
                raise ValueError(f"Missing saved font image: {name['image']}")
    return profile


def fullwidth_codes(text):
    """The game's font tables use fullwidth EUC-JP codes for English names."""
    fullwidth = "".join(chr(ord(character) + 0xFEE0) for character in text)
    return fullwidth.encode("euc_jp")


class NamePatcher:
    """Keep allocations and permitted writes together for one input image."""

    def __init__(self, source, profile):
        self.source = source
        self.profile = profile
        self.editor = ImageEditor(source)
        self.program_base = number(profile["program_base"])
        self.program_offset = number(profile["program_offset"])
        self.program_size = number(profile["program_size"])
        self.allocations = []

    def file_offset(self, address, length=1):
        address = number(address)
        relative = address - self.program_base
        offset = self.program_offset + relative
        if (
            relative < 0
            or relative + length > self.program_size
            or offset + length > len(self.editor.data)
        ):
            raise ValueError(f"Address outside loaded program: {address:#x}")
        return offset

    def read_string(self, address):
        offset = self.file_offset(address)
        limit = min(offset + 4096, self.program_offset + self.program_size)
        terminator = self.editor.data.find(b"\0", offset, limit)
        if terminator < 0:
            raise ValueError(f"Missing string terminator at {number(address):#x}")
        return bytes(self.editor.data[offset:terminator])

    def choose_allocation(self, payload, preferred_address=None):
        """Use only declared initialized FF padding; never infer space from zeros."""
        if preferred_address is not None:
            address = number(preferred_address)
            offset = self.file_offset(address, len(payload))
            current = self.editor.data[offset : offset + len(payload)]
            if current == payload:
                return address, False
            if current != b"\xff" * len(payload):
                raise ValueError(f"Preferred name allocation is occupied: {address:#x}")
            return address, True

        start = number(self.profile["allocation_start"])
        end = number(self.profile["allocation_end"])
        self.file_offset(start, end - start)
        aligned_start = (
            (start + PROGRAM_ADDRESS_ALIGNMENT - 1)
            // PROGRAM_ADDRESS_ALIGNMENT
            * PROGRAM_ADDRESS_ALIGNMENT
        )
        for address in range(
            aligned_start, end - len(payload) + 1, PROGRAM_ADDRESS_ALIGNMENT
        ):
            offset = self.file_offset(address, len(payload))
            if self.editor.data[offset : offset + len(payload)] == b"\xff" * len(
                payload
            ):
                return address, True
        raise ValueError(
            "No space remains in the profile's initialized string allocation."
        )

    def check_font_codes(self, font_name, payload):
        if len(payload) % 2:
            raise ValueError("Font labels require complete two-byte character codes.")
        mapping = unpack_payload(
            self.editor.asset(f"/font/{font_name}/{font_name}_font.bin.nz")
        )
        for first, second in zip(payload[::2], payload[1::2]):
            glyph_index = (
                (first - FONT_CODE_ORIGIN) * FONT_MAP_COLUMNS
                + second
                - FONT_CODE_ORIGIN
            )
            offset = glyph_index * 2
            if (
                offset < 0
                or offset + 2 > len(mapping)
                or struct.unpack_from("<H", mapping, offset)[0] == MISSING_GLYPH
            ):
                raise ValueError(f"Name contains a missing glyph in {font_name}.")

    def patch_string(self, entry):
        """Validate all references before writing any byte of this entry."""
        if not entry.get("pointers"):
            raise ValueError("No reviewed pointer sites supplied for this string.")
        expected = bytes.fromhex(entry["expected_hex"])
        replacement = entry["replacement"]
        kind = entry["kind"]
        if kind not in ("name", "dialogue", "alternate_dialogue", "alternate_speaker"):
            raise ValueError(f"Unknown string category: {kind}")
        payload = (
            fullwidth_codes(replacement)
            if kind == "name"
            else replacement.encode("ascii")
        )
        if "replacement_hex" in entry:
            payload = bytes.fromhex(entry["replacement_hex"])
        if b"\0" in payload:
            raise ValueError("Replacement contains an embedded NUL.")
        if kind != "name":
            if bytes(value for value in expected if value < 32) != bytes(
                value for value in payload if value < 32
            ):
                raise ValueError("Replacement changes script control characters.")
            if kind == "dialogue" and (
                not expected.startswith(b"*") or not payload.startswith(b"*")
            ):
                raise ValueError("Scripted dialogue must retain its leading * command.")
            if kind == "alternate_dialogue" and len(payload) > ALTERNATE_TEXT_BUDGET:
                raise ValueError(
                    "Alternate dialogue exceeds the reviewed buffer budget."
                )
            if (
                kind == "alternate_speaker"
                and len(payload) >= ALTERNATE_SPEAKER_BUFFER_BYTES
            ):
                raise ValueError("Alternate speaker name exceeds its fixed buffer.")
        else:
            self.check_font_codes(entry["font"], payload)

        pending_pointers = []
        for pointer_address in entry["pointers"]:
            pointer_offset = self.file_offset(pointer_address, POINTER_BYTES)
            current_target = struct.unpack_from("<I", self.editor.data, pointer_offset)[
                0
            ]
            current_text = self.read_string(current_target)
            if current_text == payload:
                continue
            if (
                current_target != number(entry["expected_address"])
                or current_text != expected
            ):
                raise ValueError(
                    f"Pointer/text differs from the profile at {pointer_address}."
                )
            pending_pointers.append((pointer_address, pointer_offset))

        if not pending_pointers:
            return {"id": entry["id"], "kind": kind, "status": "already_applied"}

        terminated = payload + b"\0"
        destination, needs_write = self.choose_allocation(
            terminated, entry.get("preferred_address")
        )
        if needs_write:
            offset = self.file_offset(destination, len(terminated))
            self.editor.data[offset : offset + len(terminated)] = terminated
            self.editor.allowed.append((offset, len(terminated)))
            self.allocations.append(
                {"address": hex(destination), "bytes": len(terminated)}
            )
        for _, pointer_offset in pending_pointers:
            struct.pack_into("<I", self.editor.data, pointer_offset, destination)
            self.editor.allowed.append((pointer_offset, POINTER_BYTES))
        if self.read_string(destination) != payload:
            raise ValueError("Relocated string readback failed.")
        return {
            "id": entry["id"],
            "kind": kind,
            "status": "applied",
            "address": hex(destination),
            "pointers": [address for address, _ in pending_pointers],
            "text": replacement,
        }

    def patch_image(self, entry, asset_root):
        """Replace a reviewed name rectangle; keep every other texture pixel."""
        from PIL import Image
        from texture_image import encode_image, image_from

        compressed = self.editor.asset(entry["asset"])
        decoded = bytearray(unpack_payload(compressed))
        table = self.editor.asset(entry["table"])
        texture, texture_offset = image_from(decoded, table, entry["texture_index"])
        expected = Image.open(asset_root / entry["before"]).convert("RGBA")
        replacement = Image.open(asset_root / entry["after"]).convert("RGBA")
        left, top, right, bottom = entry["box"]
        if not (
            0 <= left < right <= texture.width and 0 <= top < bottom <= texture.height
        ):
            raise ValueError("Name rectangle is outside the texture.")
        if (
            expected.size != (right - left, bottom - top)
            or replacement.size != expected.size
        ):
            raise ValueError("Name image dimensions disagree with the rectangle.")
        current = texture.crop(entry["box"])
        if current.tobytes() == replacement.tobytes():
            return {"id": entry["id"], "kind": "image", "status": "already_applied"}
        if current.tobytes() != expected.tobytes():
            raise ValueError("Name pixels differ from the reviewed original rectangle.")
        encoded_original = encode_image(texture)
        if (
            decoded[texture_offset : texture_offset + len(encoded_original)]
            != encoded_original
        ):
            raise ValueError("Texture format does not round-trip without loss.")
        texture.paste(replacement, (left, top))
        encoded = encode_image(texture)
        decoded[texture_offset : texture_offset + len(encoded)] = encoded
        rebuilt = pack_payload(compressed, decoded)
        self.editor.replace_asset(entry["asset"], rebuilt)
        return {
            "id": entry["id"],
            "kind": "image",
            "status": "applied",
            "asset": entry["asset"],
        }


def build(source, profile_path=DEFAULT_PROFILE):
    """Apply independent supported entries and return an explicit coverage report."""
    profile_path = Path(profile_path)
    profile = check_requirements(profile_path)
    patcher = NamePatcher(source, profile)
    results = []
    # Install new tile mappings before validating names that reference them.
    # Original tiles and mappings remain intact, including card/player glyphs.
    from font_tiles import prepare_extension

    for extension in profile.get("font_extensions", []):
        try:
            replacements, result = prepare_extension(
                patcher.editor, extension, profile_path.parent.parent
            )
            for path, payload in replacements.items():
                patcher.editor.replace_asset(path, payload)
            results.append(result)
        except (ValueError, KeyError, OSError, struct.error) as error:
            results.append(dict(id=extension["id"], kind="font_extension",
                                status="skipped", reason=str(error)))
    for entry in profile["strings"]:
        try:
            results.append(patcher.patch_string(entry))
        except (ValueError, KeyError, UnicodeError, struct.error) as error:
            results.append(
                {
                    "id": entry["id"],
                    "kind": entry["kind"],
                    "status": "skipped",
                    "reason": str(error),
                }
            )
    for entry in profile["images"]:
        try:
            results.append(patcher.patch_image(entry, profile_path.parent.parent))
        except (ValueError, KeyError, OSError, struct.error) as error:
            results.append(
                {
                    "id": entry["id"],
                    "kind": "image",
                    "status": "skipped",
                    "reason": str(error),
                }
            )

    if len(patcher.editor.data) > DEFAULT_IMAGE_CAPACITY_BYTES:
        raise ValueError("Output exceeds the current 256 MiB capacity budget.")
    verify_unchanged(source, patcher.editor.data, patcher.editor.allowed)
    report = {
        "entries": results,
        "applied": sum(row["status"] == "applied" for row in results),
        "already_applied": sum(row["status"] == "already_applied" for row in results),
        "skipped": sum(row["status"] == "skipped" for row in results),
        "deferred_candidates": profile.get("deferred_candidates", []),
        "allocations": patcher.allocations,
        "assets": patcher.editor.changes,
        "allowed_ranges": patcher.editor.allowed,
        "validation": "Expected text/pointers/pixels, font maps, initialized allocations and unchanged byte ranges checked. No game execution.",
    }
    return patcher.editor.data, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--strict", action="store_true")
    arguments = parser.parse_args()
    try:
        check_requirements(arguments.profile)
        if (
            arguments.output.exists()
            or arguments.output.resolve() == arguments.rom.resolve()
        ):
            raise ValueError(
                "Choose a new output path; input and existing files are never overwritten."
            )
        modified, report = build(arguments.rom.read_bytes(), arguments.profile)
        blocked = arguments.strict and report["skipped"] > 0
        if not blocked:
            output_image(arguments.rom, arguments.output, modified, arguments.dry_run)
        report.update(
            input=str(arguments.rom),
            output=str(arguments.output),
            bytes=len(modified),
            sha256=sha(modified),
            written=not arguments.dry_run and not blocked,
        )
        write_json(arguments.output.with_suffix(".report.json"), report)
        print(
            json.dumps(
                {
                    key: report[key]
                    for key in ("applied", "already_applied", "skipped", "written")
                }
            )
        )
        return 2 if blocked else 0
    except (ValueError, KeyError, OSError, struct.error) as error:
        parser.exit(2, f"Delocalization stopped: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
