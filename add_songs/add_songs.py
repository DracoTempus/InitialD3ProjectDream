"""Add prepared music and reusable-font titles to an Initial D 3 image.

Usage: python add_songs.py game.bin songs.json --output game-music.bin

Requires Python 3.11+ and Pillow 10+. Nothing is installed or downloaded.
The input must have the supported English music code layout, but unrelated
modifications are allowed. There is no whole-ROM SHA requirement.
"""

import argparse
import importlib.util
import json
import re
import struct
import sys
from pathlib import Path

TOOL_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIRECTORY / "lib"))

# Dependencies below are bundled Python modules using the standard library.
# Pillow is checked before importing the image-producing modules.
from common import (
    ImageEditor,
    number,
    output_image,
    read_json,
    sha,
    verify_unchanged,
    write_json,
)
from rom_image import Volume, program_offset
from spsd_audio import encode, pitch_rate, read_wav
from selector_patch import patch_selector
from preview_patch import WRAPPER as PREVIEW_SELECTOR_WRAPPER_ADDRESS, patch_preview
from menu_sfx_patch import patch_menu_sfx

# Sample rates already verified with the game's stereo AICA ADPCM playback.
# 18 kHz uses less space; 22.05 kHz retains more high-frequency content.
DEFAULT_SAMPLE_RATE_HZ = 18_000
SUPPORTED_SAMPLE_RATES_HZ = (18_000, 22_050)
MAXIMUM_PITCH_ERROR_RATIO = 0.0005  # Hardware pitch must agree within 0.05%.

# SPSD is the game's stream container. Offsets below are inside its header.
SPSD_HEADER_BYTES = 64
SPSD_SIGNATURE = b"SPSD\x01\x01\x00\x04"
SPSD_FRAME_COUNT_OFFSET = 12
SPSD_PITCH_OFFSET = 34
SPSD_SAMPLE_RATE_OFFSET = 42
SPSD_LOOP_OFFSET = 44
AICA_ADPCM_CODEC = 3
LOOPING_STEREO_FLAGS = 0x81
PLANAR_CHANNEL_LAYOUT = b"\xff\x00"
ADPCM_FRAME_ALIGNMENT = 128
LOOP_FRAME_BIAS = 16_384  # Stored loop value = actual loop frame - this bias.

# RAM addresses, not BIN offsets. program_offset() performs that conversion.
# The game initially has 18 streams, including attract/results music. Only
# 11 are selectable race songs. New streams therefore begin at stream ID 18.
ORIGINAL_STREAM_TABLE_ADDRESS = 0x0C31F250
EXPANDED_STREAM_TABLE_ADDRESS = 0x0C390000  # Verified initialized FF padding.
ORIGINAL_STREAM_COUNT = 18
STREAM_RECORD_BYTES = 72
STREAM_FILENAME_BYTES = 64
STREAM_VOLUME_OFFSET = 70  # Signed 16-bit AICA volume within each record.

# Each address holds a pointer used by a stream loader or volume lookup.
# The value is its byte displacement from the start of the stream table.
STREAM_TABLE_POINTER_SITES = {
    0x0C14DBC0: 0,
    0x0C1525B4: 0,
    0x0C15228C: STREAM_VOLUME_OFFSET,
}

MAXIMUM_ADDED_SONGS = 8
MAXIMUM_TITLE_CHARACTERS = 28  # Pixel-width checks also apply.
MAXIMUM_STREAM_VOLUME = 127
DEFAULT_STREAM_VOLUME = 100
DEFAULT_IMAGE_CAPACITY_BYTES = 256 * 1024 * 1024
EMBEDDED_ISO_OFFSET = 0x800000
SUPPORTED_VOLUME_DESCRIPTORS = [16, 17]  # Primary ISO and Joliet views.
FIRST_ADDED_TITLE_MODEL = 84
STREAM_DIRECTORY = "/sound/stream"


def check_requirements():
    """Explain missing dependencies/assets without installing anything."""
    if sys.version_info < (3, 11):
        raise ValueError("Python 3.11 or newer is required.")
    if importlib.util.find_spec("PIL") is None:
        raise ValueError(
            "Pillow 10+ is required. Install it separately before running this tool."
        )
    from PIL import __version__ as pillow_version

    if int(pillow_version.split(".")[0]) < 10:
        raise ValueError("Pillow 10 or newer is required.")
    required_files = [
        "profiles/english-code.json",
        "assets/song-font/font.json",
        "assets/song-font/atlas.png",
    ]
    for filename in required_files:
        if not (TOOL_DIRECTORY / filename).is_file():
            raise ValueError(
                f"Missing bundled file: {filename}. Copy the complete tool folder."
            )


def validate_base_image(source, editor):
    """Check relevant code and pointers, without rejecting unrelated mods."""
    if (
        editor.base != EMBEDDED_ISO_OFFSET
        or editor.sectors != SUPPORTED_VOLUME_DESCRIPTORS
    ):
        raise ValueError(
            "This music backend requires the researched English embedded ISO layout."
        )

    profile = read_json(TOOL_DIRECTORY / "profiles/english-code.json")
    for guard in profile["guards"]:
        offset = program_offset(number(guard["address"]))
        expected = bytes.fromhex(guard["expected_hex"])
        if source[offset : offset + len(expected)] != expected:
            raise ValueError(
                f"Unsupported or already-patched music code at {guard['address']}. "
                "Rebuild the complete song list from a base with unmodified music hooks."
            )

    for pointer_address, table_displacement in STREAM_TABLE_POINTER_SITES.items():
        actual = struct.unpack_from("<I", source, program_offset(pointer_address))[0]
        if actual != ORIGINAL_STREAM_TABLE_ADDRESS + table_displacement:
            raise ValueError(
                f"Stream-table pointer at {pointer_address:#x} is already changed or unsupported."
            )


def read_original_stream_table(source, editor):
    """Keep every original record, including non-race streams."""
    table_offset = program_offset(ORIGINAL_STREAM_TABLE_ADDRESS)
    table_bytes = ORIGINAL_STREAM_COUNT * STREAM_RECORD_BYTES
    stream_table = bytearray(source[table_offset : table_offset + table_bytes])
    records = editor.volume().records

    for stream_index in range(ORIGINAL_STREAM_COUNT):
        record_start = stream_index * STREAM_RECORD_BYTES
        filename = stream_table[record_start : record_start + STREAM_FILENAME_BYTES]
        filename = filename.split(b"\0", 1)[0].decode("ascii").lower()
        if f"{STREAM_DIRECTORY}/{filename}" not in records:
            raise ValueError(
                f"Original stream {stream_index} has no matching ISO file: {filename}"
            )

    first_filename = (
        stream_table[:STREAM_FILENAME_BYTES].split(b"\0", 1)[0].decode("ascii").lower()
    )
    header_template = editor.asset(f"{STREAM_DIRECTORY}/{first_filename}")[
        :SPSD_HEADER_BYTES
    ]
    return stream_table, header_template


def check_audio(audio):
    """Validate both SPSD metadata and the pitch word that AICA actually uses."""
    if len(audio) < SPSD_HEADER_BYTES or audio[:8] != SPSD_SIGNATURE:
        raise ValueError("Expected an SPSD stream with a complete header.")
    if (
        audio[8] != AICA_ADPCM_CODEC
        or audio[9] != LOOPING_STEREO_FLAGS
        or audio[10:12] != PLANAR_CHANNEL_LAYOUT
    ):
        raise ValueError(
            "Expected looping stereo AICA ADPCM with planar channel layout."
        )

    frame_count = struct.unpack_from("<I", audio, SPSD_FRAME_COUNT_OFFSET)[0]
    sample_rate = struct.unpack_from("<H", audio, SPSD_SAMPLE_RATE_OFFSET)[0]
    loop_start = struct.unpack_from("<I", audio, SPSD_LOOP_OFFSET)[0] + LOOP_FRAME_BIAS
    hardware_pitch = struct.unpack_from("<H", audio, SPSD_PITCH_OFFSET)[0]

    if (
        frame_count % ADPCM_FRAME_ALIGNMENT
        or len(audio) != SPSD_HEADER_BYTES + frame_count
        or not LOOP_FRAME_BIAS <= loop_start < frame_count
    ):
        raise ValueError(
            "SPSD frame count, payload length or loop position is inconsistent."
        )
    if sample_rate not in SUPPORTED_SAMPLE_RATES_HZ:
        raise ValueError(
            f"Unsupported sample rate: {sample_rate} Hz; use {SUPPORTED_SAMPLE_RATES_HZ}."
        )
    if (
        abs(pitch_rate(hardware_pitch) - sample_rate) / sample_rate
        > MAXIMUM_PITCH_ERROR_RATIO
    ):
        raise ValueError("SPSD hardware pitch and declared sample rate disagree.")

    return {
        "frames": frame_count,
        "sample_rate": sample_rate,
        "loop_start": loop_start,
        "hardware_pitch": hex(hardware_pitch),
    }


def prepare_track(track, manifest_directory, header_template, used_filenames):
    """Read already-mastered WAV/SPSD data; never resample or change loudness."""
    filename = track["filename"]
    title = track["title"].strip().upper()
    volume = track.get("volume", DEFAULT_STREAM_VOLUME)
    if not re.fullmatch(r"[a-z0-9_]{1,8}\.bin", filename) or filename in used_filenames:
        raise ValueError("Use unique lowercase 8.3 filenames, such as number1.bin.")
    if not 1 <= len(title) <= MAXIMUM_TITLE_CHARACTERS or not title.isascii():
        raise ValueError(
            f"Title must contain 1–{MAXIMUM_TITLE_CHARACTERS} ASCII characters."
        )
    if type(volume) is not int or not 0 <= volume <= MAXIMUM_STREAM_VOLUME:
        raise ValueError(
            f"Stream volume must be an integer from 0 to {MAXIMUM_STREAM_VOLUME}."
        )
    if any(track.get(key) for key in ("pcm_gain_db", "pcm_peak_limit")):
        raise ValueError(
            "Prepare gain/limiting externally; audio must already be mastered."
        )
    if ("wav" in track) == ("spsd" in track):
        raise ValueError("Each song needs exactly one wav or spsd path.")

    if "spsd" in track:
        audio = (manifest_directory / track["spsd"]).read_bytes()
    else:
        sample_rate = track.get("sample_rate", DEFAULT_SAMPLE_RATE_HZ)
        if sample_rate not in SUPPORTED_SAMPLE_RATES_HZ:
            raise ValueError(f"Use a prepared WAV at {SUPPORTED_SAMPLE_RATES_HZ} Hz.")
        pcm = read_wav(manifest_directory / track["wav"], sample_rate)
        loop_start = track.get("loop_start", LOOP_FRAME_BIAS)
        audio, _ = encode(pcm, header_template, loop_start, sample_rate)

    audio_details = check_audio(audio)
    used_filenames.add(filename)
    return filename, title, volume, audio, audio_details


def append_songs(editor, tracks, stream_table, header_template, manifest_directory):
    """Append ISO files and copy the original record format for each new stream."""
    prepared_tracks = []
    used_filenames = set()
    for added_index, track in enumerate(tracks):
        filename, title, volume, audio, details = prepare_track(
            track, manifest_directory, header_template, used_filenames
        )
        file_offset = editor.add_file(STREAM_DIRECTORY, filename, audio)
        stream_record = bytearray(stream_table[:STREAM_RECORD_BYTES])
        stream_record[:STREAM_FILENAME_BYTES] = filename.encode().ljust(
            STREAM_FILENAME_BYTES, b"\0"
        )
        struct.pack_into("<h", stream_record, STREAM_VOLUME_OFFSET, volume)
        stream_table.extend(stream_record)
        prepared_tracks.append(
            {
                "stream_id": ORIGINAL_STREAM_COUNT + added_index,
                "title": title,
                "filename": filename,
                "volume": volume,
                "offset": file_offset,
                "bytes": len(audio),
                "sha256": sha(audio),
                "audio": details,
            }
        )
    return prepared_tracks


def install_stream_table(source, editor, stream_table):
    """Relocate the extended table into initialized padding and redirect its users."""
    destination = program_offset(EXPANDED_STREAM_TABLE_ADDRESS)
    if source[destination : destination + len(stream_table)] != b"\xff" * len(
        stream_table
    ):
        raise ValueError("Expanded stream-table allocation is occupied.")
    editor.data[destination : destination + len(stream_table)] = stream_table
    editor.allowed.append((destination, len(stream_table)))
    for pointer_address, table_displacement in STREAM_TABLE_POINTER_SITES.items():
        pointer_offset = program_offset(pointer_address)
        struct.pack_into(
            "<I",
            editor.data,
            pointer_offset,
            EXPANDED_STREAM_TABLE_ADDRESS + table_displacement,
        )
        editor.allowed.append((pointer_offset, 4))


def install_titles(
    source, editor, prepared_tracks, config, manifest_directory, work_directory
):
    """Build glyph geometry using the included permanent atlas, never baked rows."""
    from song_font import DEFAULT_FONT, build as build_title_models

    if config.get("title_font", "stock") != "stock" or config.get("glyph_sources"):
        raise ValueError(
            "This standalone tool uses the saved stock-style font. Use font_manifest for custom assets."
        )
    font_manifest = DEFAULT_FONT
    if config.get("font_manifest"):
        font_manifest = manifest_directory / config["font_manifest"]
    replacements, lettering = build_title_models(
        source,
        [track["title"] for track in prepared_tracks],
        work_directory,
        font_manifest,
    )
    editor.replace_graphics(replacements)
    return lettering


def install_music_hooks(source, editor, prepared_tracks, config):
    """Enable selection and optional previews/menu SFX using guarded SH-4 patches."""
    selector_options = {
        "native_first_chunk": FIRST_ADDED_TITLE_MODEL,
        "show_ascii": False,
        "title_x": 66,
        "title_y": 400,
    }
    # Coordinates above only belong to the disabled ASCII debug path; the saved
    # title model supplies the actual position. Retain them for byte compatibility.
    if config.get("preview"):
        selector_options["cycle_target"] = PREVIEW_SELECTOR_WRAPPER_ADDRESS
    changed_ranges, selector = patch_selector(
        source, editor.data, prepared_tracks, **selector_options
    )
    editor.allowed.extend(changed_ranges)
    selector["title_renderer"] = (
        "Shared stock-style glyph atlas; numbered titles; ASCII disabled"
    )

    audio_patches = {}
    if config.get("preview"):
        changed_ranges, audio_patches["preview"] = patch_preview(
            source, editor.data, len(prepared_tracks), config["preview"]
        )
        editor.allowed.extend(changed_ranges)
    if config.get("menu_sfx"):
        changed_ranges, audio_patches["menu_sfx"] = patch_menu_sfx(
            source, editor.data, config["menu_sfx"]
        )
        editor.allowed.extend(changed_ranges)
    return selector, audio_patches


def verify_output(source, editor, prepared_tracks, capacity_bytes):
    """Check permitted byte changes, preserved files, and songs in both ISO views."""
    if len(editor.data) > capacity_bytes:
        raise ValueError(
            f"Output needs {len(editor.data)} bytes; configured capacity is {capacity_bytes}."
        )
    verify_unchanged(source, editor.data, editor.allowed)
    changed_offsets = {asset["old_offset"] for asset in editor.changes}
    for descriptor in editor.sectors:
        original_volume = Volume(source, descriptor)
        modified_volume = Volume(editor.data, descriptor)
        for path, original_record in original_volume.records.items():
            if (
                original_record.is_directory
                or original_record.offset in changed_offsets
            ):
                continue
            modified_record = modified_volume.records[path]
            original_bytes = source[
                original_record.offset : original_record.offset + original_record.size
            ]
            modified_bytes = editor.data[
                modified_record.offset : modified_record.offset + modified_record.size
            ]
            if original_bytes != modified_bytes:
                raise ValueError(f"Unintended asset change: {path}")
        for track in prepared_tracks:
            record = modified_volume.records[f"{STREAM_DIRECTORY}/{track['filename']}"]
            if (
                sha(editor.data[record.offset : record.offset + record.size])
                != track["sha256"]
            ):
                raise ValueError(f"Song readback failed: {track['filename']}")


def build(source, config, manifest_dir, work):
    """Build in memory; callers decide whether to write the resulting BIN."""
    check_requirements()
    editor = ImageEditor(source)
    validate_base_image(source, editor)
    tracks = config.get("tracks", [])
    if not 1 <= len(tracks) <= MAXIMUM_ADDED_SONGS:
        raise ValueError(f"Provide 1–{MAXIMUM_ADDED_SONGS} added songs.")
    if "pcm_gain_db" in config:
        raise ValueError("Prepare gain externally; this tool does not master audio.")

    stream_table, header_template = read_original_stream_table(source, editor)
    prepared_tracks = append_songs(
        editor, tracks, stream_table, header_template, Path(manifest_dir)
    )
    install_stream_table(source, editor, stream_table)
    lettering = install_titles(
        source, editor, prepared_tracks, config, Path(manifest_dir), Path(work)
    )
    selector, audio_patches = install_music_hooks(
        source, editor, prepared_tracks, config
    )
    verify_output(
        source,
        editor,
        prepared_tracks,
        number(config.get("max_bytes", DEFAULT_IMAGE_CAPACITY_BYTES)),
    )
    return editor.data, {
        "tracks": prepared_tracks,
        "lettering": lettering,
        "selector": selector,
        "audio_patches": audio_patches,
        "assets": editor.changes,
        "validation": "Local guards, audio/pitch, model geometry, both ISO views and unchanged ranges passed. No game execution.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    parser.add_argument("songs", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    arguments = parser.parse_args()
    report_path = arguments.output.with_suffix(".report.json")
    try:
        check_requirements()
        if (
            arguments.output.exists()
            or arguments.output.resolve() == arguments.rom.resolve()
        ):
            raise ValueError(
                "Choose a new output path; input and existing files are never overwritten."
            )
        config = read_json(arguments.songs)
        modified, report = build(
            arguments.rom.read_bytes(),
            config,
            arguments.songs.resolve().parent,
            arguments.work or arguments.output.with_suffix(".work"),
        )
        output_image(arguments.rom, arguments.output, modified, arguments.dry_run)
        report.update(
            input=str(arguments.rom),
            output=str(arguments.output),
            dry_run=arguments.dry_run,
            bytes=len(modified),
            sha256=sha(modified),
        )
        write_json(report_path, report)
        print(
            json.dumps(
                {
                    "output": str(arguments.output),
                    "written": not arguments.dry_run,
                    "bytes": len(modified),
                    "report": str(report_path),
                }
            )
        )
    except (ValueError, KeyError, OSError, struct.error, AssertionError) as error:
        parser.exit(2, f"Build stopped: {error}\n")


if __name__ == "__main__":
    main()
