# Restore character names

Copy this entire folder to distribute it. `delocalize.py`, `lib`, `profiles` and the saved name images in `assets` are sufficient; no private research directory is used.

Requires a supplied Initial D 3 BIN, Python 3.11+ and Pillow 10+. Startup checks requirements and files; it never installs or downloads anything. The ROM is not included.

```sh
python delocalize.py game.bin --output game-names.bin
```

`--dry-run` produces a JSON report without a BIN. `--strict` prevents output when any included patch is skipped. `--profile path.json` selects another reviewed layout. Strict mode does not mean complete localization coverage: deferred candidates are separate from included patches. Existing outputs and the input are never overwritten. Old builds are never deleted automatically.

## Coverage

The supplied English profile restores TAKUMI and ITSUKI in reviewed dialogue, speaker/font tables, factory-name records and two menu/opponent name textures. Both `IGGY` and `Iggy` references selected by the research scan become uppercase `ITSUKI`. The current profile has 162 string/reference groups and four image rectangles. A group may update several pointers to the same literal.

Ten candidates are explicitly deferred: three tutorial TAK lines, five long/dynamic TAK lines in the alternate dialogue system, and its TAK/IGGY speaker-list entries. Those speakers are also prepended to dialogue bodies in fixed buffers; fitting the name slot alone is insufficient. The report includes their addresses and reasons. This is a reviewed patch set, not a claim to replace every visible name in the game.

There is no ROM hash whitelist. Each entry checks its pointer targets and expected text or exact name-slot pixels. Unrelated modifications can coexist; incompatible entries are reported as skipped. A different revision needs a new profile with independently located pointers, initialized free space, font tables and asset rectangles. Changing addresses without auditing their consumers is unsafe. The tool does not discover new references automatically; the separate `modkit/find_text.py` can inventory candidates.

## Implementation

`NamePatcher.patch_string()` validates all references before writing that entry. Longer names and dialogue move into declared FF-filled initialized program padding; only reviewed pointers change. Original literals remain in the ROM, so a raw search may still find old names after successful patching. Reapplying the profile recognizes already-patched pointers and pixels without allocating another copy.

Normal dialogue keeps its `*` marker and control bytes. Font labels use fullwidth EUC-JP codes checked against the ROM's actual glyph maps. The alternate text field is 60 bytes; the profile only includes isolated literals within a 47-byte budget, reserving nine bytes for a speaker, three for ` : ` and one for NUL. Car-name fragments and longer lines need separate reflow work.

`patch_image()` changes only four reviewed rectangles in two twiddled ARGB4444 atlases, then recompresses their NMZIP files and updates ISO records. ITSUKI uses letters extracted from existing name artwork. TAKUMI reuses the previous saved replacement. No AI generation or font substitution occurs during a build.

Reports distinguish `applied`, `already_applied`, `skipped`, and `deferred_candidates`. File validation does not establish that every scene renders correctly; gameplay testing remains separate. Synthetic patch checks: `python -m unittest discover -s tests -v`.

## Actual before/after bytes

The ROM stores bytes; hexadecimal is how a hex editor displays them. Dialogue uses ASCII, some name labels use two-byte fullwidth EUC-JP characters, and references are four-byte little-endian RAM addresses. These examples come from the supplied English profile and the V4 build. Addresses are revision-specific; dialogue allocation addresses can change with the patch list or available space.

### ASCII dialogue: IGGY → ITSUKI

The original string at RAM `0x0C2B35D4` (BIN offset `0x293AD4`) contains:

```text
Before text: *IGGY,\n
Before hex:  2A 49 47 47 59 2C 0A 00

After text:  *ITSUKI,\n
After hex:   2A 49 54 53 55 4B 49 2C 0A 00
```

`2A` is the script's `*` marker, `2C` is the comma, `0A` is a line feed, and `00` terminates the string. `\n` The visible name changes from `IGGY,` to `ITSUKI,`; the marker and line ending retain their script roles.

The longer string is written at RAM `0x0C394E8C` (BIN `0x37538C`). Its reference at RAM `0x0C345FCC` (BIN `0x3264CC`) changes as follows:

```text
Pointer before: D4 35 2B 0C  → RAM 0x0C2B35D4
Pointer after:  8C 4E 39 0C  → RAM 0x0C394E8C
```

The original `*IGGY,` bytes stay in place. Changing the pointer makes the script read the new string. In the JSON profile, `expected_hex` records the original bytes without the terminating `00`, while `replacement` is readable text: `"*ITSUKI,\n"`. The tool encodes it and adds the terminator.

### Font label: fullwidth IGGY → ITSUKI

The dialogue-name font entry at RAM `0x0C264420` (BIN `0x244920`) uses fullwidth EUC-JP codes rather than ASCII:

```text
Before characters: Ｉ    Ｇ    Ｇ    Ｙ
Before hex:        A3 C9 A3 C7 A3 C7 A3 D9 00

After characters:  Ｉ    Ｔ    Ｓ    Ｕ    Ｋ    Ｉ
After hex:         A3 C9 A3 D4 A3 D3 A3 D5 A3 CB A3 C9 00
```

Each two-byte code selects a glyph through the game's `alphabet` font map. The new label is stored at RAM `0x0C393020` (BIN `0x373520`). Both reference slots change:

| Pointer slot in RAM | BIN offset | Before bytes | After bytes |
|---|---|---|---|
| `0x0C31B908` | `0x2FBE08` | `20 44 26 0C` | `20 30 39 0C` |
| `0x0C31B914` | `0x2FBE14` | `20 44 26 0C` | `20 30 39 0C` |

The profile supplies `replacement: "ITSUKI"` with `kind: "name"`; the tool converts it to fullwidth EUC-JP and verifies those glyphs exist. Writing ASCII bytes `49 54 53 55 4B 49` into this entry would use the wrong encoding.

The menu artwork is a third case: those names are pixels in compressed texture banks, so there is no literal `IGGY` string to replace there. Their before/after PNG rectangles are saved in `assets`, decoded into pixels, and encoded back into the texture format.
