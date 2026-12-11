# Add songs

Copy this entire folder to distribute the tool. It includes the Python modules, code profile, and permanent song font in `assets/song-font/atlas.png` with its spacing data. No private research files are needed.

## Requirements

- A supplied Initial D 3 BIN with compatible music code and embedded ISO filesystem. The ROM and music are not included.
- Python 3.11 or newer and Pillow 10 or newer, installed beforehand.
- Prepared stereo PCM16 WAV at 18,000 or 22,050 Hz, or compatible looping SPSD audio. FFmpeg is useful for preparing WAV files separately; this tool never invokes it.

Startup checks dependencies and bundled assets. Nothing is installed or downloaded. There is no ROM checksum whitelist. Local code, table and allocation checks reject incompatible music layouts or conflicting modifications. Other revisions require porting the code backend, not just changing a checksum.

## Run

```sh
python add_songs.py game.bin songs.json --output game-music.bin
```

Start from `examples/songs.json`. Audio paths resolve relative to that JSON. `--dry-run` writes the report and small working assets but no full BIN. `--work directory` selects the working directory. The input and existing outputs are never overwritten; this standalone tool never deletes old builds.

The JSON describes the complete list of added songs. Use a base with unmodified music hooks, add entries to the JSON, and rebuild. Running it on its own music-patched output is rejected. Unrelated changes in a compatible base are preserved. The current backend supports 1–8 additions, numbered 12–19, plus the original songs and NO BGM. The default capacity is 256 MiB.

Each track has a unique lowercase 8.3 `filename`, a `title`, integer `volume` from 0–127, and either `wav` or `spsd`. WAV inputs also accept `sample_rate` and `loop_start`, measured in stereo frames. Loop start must be at least 16,384 and before the end. The tool encodes WAV as planar AICA ADPCM; SPSD bytes are copied unchanged. It does not normalize, resample or apply hidden gain. Master loudness before building.

Optional `preview` settings are `delay_frames`, `volume` and `added_volume`. Optional `menu_sfx: {"gain_ratio": 0.6}` applies the researched menu-only reduction. Omitting either leaves that hook uninstalled. These volume values are driver controls, not linear percentages.

## Font and code

Titles use the saved glyph atlas, one quad per visible character, with automatic numbering and the original-style note. No complete title images or AI-generated assets are produced. Lowercase input becomes uppercase. Unsupported characters or titles wider than the slot are rejected. `title_font` is `stock`; an optional `font_manifest` selects another compatible saved atlas. See the font README for glyph provenance.

`add_songs.py` separates input checks, audio preparation, ISO additions, stream-table relocation, lettering, code hooks and output verification. Constants explain sample rates, record lengths and pointer sites. The 18 original stream records include non-race audio; they are not 18 selectable songs. The three table pointer sites reference either the table start or its volume field.

`lib/song_font.py` handles glyph geometry; `spsd_audio.py` handles encoding and AICA pitch; `selector_patch.py`, `preview_patch.py` and `menu_sfx_patch.py` emit the guarded machine-code patches. Binary helper checks can be run with `python -m unittest discover -s tests -v`; they never execute a game.
