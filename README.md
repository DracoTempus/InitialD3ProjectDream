# InitialD3ProjectDream
This is for modding the rom for Initial D Stage 3 arcade.  Though it may work for emulators too, this is untested.  This is my first project working heavily with AI doing a lot of the grunt work.  So, it is a mix between human written and AI written code.  Use at your own discretion since AI can do weird stuff and is not perfect...far from it.

Much of the scripts I have touched up or fixed or caught issues and had it fix.  Testing between ChatGTP and Claude with this project.  Both did fairly well, both had issues, both gave me headaches, both hallucinated.


# Initial D Arcade Stage 3 Mod Project

Reproducible modifications for Initial D Arcade Stage 3 arcade, built for use on a NAOMI 2 cabinet through NetDIMM. The aim is to make future game updates manageable through source code, assets and configuration, with each output rebuilt from a verified original.

The first implemented feature is **adding music without replacing an original song**. The current build adds a full-length song, includes it in the song selector, and gives it a visible title. Other kinds of game modifications can become part of this project later; a general-purpose mod loader or automatic patch-combining system has not been implemented yet.

**You must supply the game ROM yourself.** This project does not supply the ROM, a disc image, or commercial music. You also supply the audio you want to add.

## Current release and cabinet status
Documentation snapshot: **December 10, 2026**.

## What changed, and why
### 1. A complete new audio file was appended

I succeeded in adding the Ichigo Theme from bleach `number_one.mp3`. It was converted to a stereo, 16-bit PCM WAV at 22,050 Hz, then encoded as the game's Sega SPSD container with Yamaha/AICA 4-bit ADPCM audio.

The generated asset is `number1.spsd`. Inside the game filesystem it is named `/sound/stream/number1.bin`. The different extensions describe the same generated SPSD content in different contexts. I initially overwrote a song, by limiting the bytes to the same size then overwriting it.  That worked, but wasn't the mod that I wanted in the end.

The encoder borrows the original song's 64-byte SPSD header profile and updates the length, sample rate and loop fields. It does not copy over the original song's audio. Audio is padded only to the required 128-frame granularity, and the enclosing image is aligned to 2,048-byte sectors. In this build, sector padding accounts for the remaining 1,984 bytes of image growth after the SPSD file.

The final encoder selects the nearest ADPCM magnitude level rather than using a downward-biased quantization calculation. This matters for full music, where errors are more apparent than with a simple test chime. Independent decoding measured approximately 22.05 dB signal-to-error ratio against the prepared PCM, exceeding the builder's 20 dB check. This is lossy audio conversion, not a guarantee of inaudible differences or a bit-for-bit copy of the MP3.

The current encoder requires a loop start of at least 16,384 frames; that is a limitation of this implementation/profile, not a claim about every possible SPSD encoding.

### 2. Both game filesystem views were extended

The BIN contains an embedded ISO starting at offset `0x800000`, with ISO9660 and Joliet directory trees. A record for the added stream was inserted into both trees, and both volume-size fields were updated to include the appended sectors. The ISO name is `NUMBER1.BIN;1`; the Joliet name is `number1.bin`, without `;1`. Matching the game's filename lookup matters: a file can exist in an image yet fail to load if its recorded name is wrong.

The existing stream directory has enough unused record space for this addition. The writer uses that space and refuses a directory overflow instead of silently moving existing files. All **2,194 original files** retain their original locations, lengths and contents in both directory views.

### 3. The stream descriptor table was copied and extended

The original game has 18 stream descriptors, although only 13 are normal selectable race songs. The remaining streams serve other audio purposes.

The table was copied from RAM address `0x0C31F250` into verified unused space at `0x0C390000`, then extended with a nineteenth descriptor for `number1.bin`. All 18 original descriptors remain byte-for-byte intact. The new descriptor retains the existing row format and flags, with a new filename and volume.

Three known table references were redirected: the normal stream loader, the debug sound player, and the initial-volume lookup. Redirecting all three keeps filename and volume access pointed at the same expanded table.

The new table sits inside the loaded program image and below the startup memory-clear boundary at `0x0C400000`. Simply putting it in memory that startup clears would lose it before use. Patches check expected original pointer values and unused bytes before writing.


### 4. The song selector now reaches the added stream
The selection sequence is:

```text
Original song IDs 0–10 → NUMBER ONE (18) → NO BGM (11) → first original song (0)
```

The selector's input handler was hooked to implement this sequence while retaining the existing input control and saved-selection byte.

The menu cannot safely be expanded just by changing “11” to “19.” **ID 11 means NO BGM in the selector**, while stream IDs 11–17 have other uses outside that selector. A simple contiguous range would expose unrelated streams or change the meaning of the silence option. The new handler deliberately skips those IDs, and the existing count/sentinel behavior remains intact.

I actually did a test early on for just getting a new song in without replacement. The new song could play even though the display showed NO BGM. The original title lookup did not recognize stream 18 and fell back to its NO BGM graphic. The real NO BGM selection had not been replaced. I tested that it hadn't been replaced by playing a few times and if I ever changed the song and went back to NO BGM it would actually be silent, but as long as I didn't change off of my new "default song" it played my replacement song.

The latest change the added song is reached through the selector. One day I hope to add playback song preview.No new song-preview playback behavior was added to the selection screen. 

### 5. Added songs receive a readable title

The title-drawing hook keeps original song IDs on their original sprite-rendering path and keeps NO BGM on its original path. For the added ID, it reads an uppercase title string and calls the game's existing ASCII text renderer at screen position `x=224, y=430`.

## Why added's text looks different

The original song titles are drawn through **preauthored graphical/sprite resources** selected by a table. 

The hook saves and restores the text renderer's cursor coordinates so this label does not leave later text at a different position. The title string and its pointer table occupy verified unused program space. The current title limit is 1–28 printable ASCII characters. The added title uses the game's available ASCII font because that provides an editable label immediately, without first decoding, extending and repacking the original graphics bank. This will be changed to be more sleek.  Temporary Proof of Concept. 

### 6. Builds are reproducible from sources

The changes are expressed in Python patch code, a JSON manifest and prepared audio, rather than a series of undocumented manual hex edits. Each build starts from the verified original and produces a separate BIN plus a report of its changes.
This release intentionally changes the stream table, two selector routines, added-title data and filesystem metadata, and appends audio. Original audio files and original title graphics remain intact.

## What you need from scratch
### Required inputs and tools

| Requirement | Purpose and current setup |
| --- | --- |
| Your own compatible ROM BIN | The original game data is required to build anything. See the exact compatibility check below. |
| Your own source audio | MP3, WAV or another FFmpeg-readable source; prepare a WAV before building. |
| Python | Python 3.13 was used.|
| This Project | I mean you could do it yourself, but why start from scratch |
| FFmpeg | Converts source audio to stereo 16-bit PCM, 22,050 Hz. The current local build is 9.1 essentials. Needed for audio preparation, not for re-encoding an already prepared WAV. |
| vgmstream CLI | Independently decodes the generated SPSD during every build. Current recorded release: r2168. |
| pycdlib | Independently checks exact-name file lookup and extraction in both filesystem trees. Current version: 1.14.0. |
| A way to play Working NAOMI 2 / NetDIMM setup or maybe flycast? or some other way | Needed to run the result on real hardware, with a reachable cabinet IP and the owner's already working boot configuration. |

### Useful optional tools

| Tool | When it helps |
| --- | --- |
| Git | Tracks patch code, manifests, documentation and release changes. |
| Ghidra and a compatible JDK | Static disassembly and investigation of new game routines. Current local versions are Ghidra 12.2 and Temurin JDK 25.0.5.1+2. They are not required just to build the existing music patch. |
| Hex editor / binary comparison viewer | Inspect headers, offsets and small patch differences. Routine music additions should go through the builder. |
| Graphics editor and future asset converters | Recreate matching title artwork once the game's texture and sprite formats are understood. |

For static research, the program is little-endian SH-4; the current Ghidra language selection is `SuperH4:LE:32:default`. The existing `tools/ghidra_headless.ps1` wrapper keeps Java/cache/project state local. Using Ghidra to inspect code is useful.


## How the patch addresses were found

### Establish the image layout first

A CHD is a disc container; offsets inside it are not addresses in the game's executable. Obtain the usable game payload, identify its filesystem and boot/load records, then map its executable into a little-endian SH-4 disassembler. For another region or revision, repeat this identification rather than transplanting English offsets.

In the analyzed BIN, the normal NAOMI load descriptor at file offset `0x360` contains three little-endian 32-bit values: source offset `0x500`, destination RAM `0x0C020000`, length `0x400000`. This establishes:

```text
file_offset = section_file_offset + (RAM_address - section_RAM_base)
```

The extracted executable's SHA-256 matched the English layout recorded by the reference project. That made its research relevant; disassembly and data references still had to establish each patch site. For a different executable, locate equivalent behavior independently. Different functions and tables can move by different amounts; there is no reliable universal region-offset adjustment.

The ISO9660 primary descriptor was identified by `01 43 44 30 30 31 01` (`01 CD001 01`) at `0x808000`. With its 2,048-byte logical sectors and primary descriptor at sector 16, the filesystem base is `0x800000`. Following directory records reaches `sound/stream`; file data is at `ISO_base + extent * 2048`. The adjacent Joliet descriptor supplies a second filename tree that must also be updated.

### Use recognizable data to find the code that consumes it

Searching the executable for music filenames such as `02_speedy_speed_boy.bin` revealed regularly spaced records. A string match alone does not prove a table's purpose. Cross-references supplied the evidence:

| Finding | Evidence in the original program | Consequence for the patch |
| --- | --- | --- |
| Stream table at `0x0C31F250` | Loader `0x0C14DA20` constructs a `sound/stream` path. At `0x0C14DA8E` it loads `0x48`, multiplies by the requested stream ID, then adds the table pointer loaded through literal `0x0C14DBC0`. | Records are **72 bytes**, indexed by stream ID; appending audio alone cannot make a new ID resolve to it. |
| Record fields | The loader uses the record start as a filename, reads additional fields at `+0x40`/`+0x44`, and loads a signed 16-bit volume at `+0x46`. Repeated records contain 64-byte filename fields. | Preserve the original record format and flags; supply a new filename and volume. |
| More than one table reference | `0x0C1525B4` also holds `0x0C31F250`; `0x0C15228C` holds `0x0C31F296`, which is `table + 0x46`. The latter is dereferenced with `mov.w` during sound-test initialization. | Relocation requires references to both the table base **and fields inside it**, not just a search for the base address. |
| Eighteen original streams | The records contain the 11 race filenames followed by attract/results/other audio. The debug selector clamps stream indices at `0x11` (17), corroborating 18 entries. | New IDs begin at 18; IDs 11–17 are already occupied. |
| Course defaults at `0x0C29F0BC` | Function `0x0C191D60` bounds course to 0–8 and direction to 0–1, then returns `table[(course * 2 + direction)]`. Its table pointer is the literal at `0x0C191D88`. | Changing these entries selects a new default, which isolated playback for the initial chime experiment. It does not expand the selector. |

SH-4 commonly loads addresses from nearby **literal pools**. Follow the `mov.l @(disp,PC),Rn` load to its 32-bit data word, then follow the loaded pointer. Do not mistake that data word for an instruction or patch every occurrence of a numerical value. For these loads, the literal address is `((instruction_address + 4) & ~3) + disp * 4`.

### Follow selection through confirmation and drawing

References and callers around the course chooser led to the selector state and its update/confirmation routines. Their behavior identifies what each address does:

- **Cycle routine `0x0C114040`:** reads input through literal `0x0C114084` → `0x0C92ED00`, tests bit `0x10`, increments the selection at object offset `+8`, wraps it, then saves it through `0x0C11408C` → `0x0C31CE3D`.
- **Count/sentinel function `0x0C191D40`:** returns `0x0B`. The cycle routine wraps at this result plus one. Crucially, confirmation routine `0x0C1140A0` compares the selection with the same result and converts equality to `-1` for playback. This proves that 11 is also **NO BGM**, so increasing this function's return value would change the silence convention.
- **Title branch `0x0C19A2AA`:** reads the displayed ID at object offset `+0x19C`, executes `mov #0xA,r1; cmp/hi r1,r0`, and branches to `0x0C19A2E0` for IDs above 10. Otherwise it multiplies the ID by four and indexes the table reached through literal `0x0C19A348` → `0x0C2A30A0`.

That title table contains resource IDs `0x0002002C` through `0x00020036`, not string pointers. The following calls resolve and draw the resource. This is why stream 18 originally displayed the NO BGM graphic despite playing successfully, and why adding an ASCII string to the original table would not produce a title.

The resulting changes are separate: extend playback's descriptor table; replace cycling with `0…10 → 18…last_added → 11 → 0`; and add a drawing branch for added IDs. Keep the confirmation sentinel intact. To reproduce the original title appearance, append matching sprite resources and map added IDs to them through the existing resource-drawing path.

The alternative text renderer at `0x0C1FA880` was identified by its actual operations: it walks a zero-terminated byte string, handles spaces/newlines, draws individual characters and advances cursor coordinates. Its literals at `0x0C1FA998`/`0x0C1FA99C` resolve to cursor globals `0x0C986188`/`0x0C986180`. That established both how to call it and which state to preserve.

### Derive the asset format and choose space for additions

Stream files begin with `SPSD`. Comparing their headers with the reference decoder and independently decoding an extracted stock file established this profile:

| SPSD offset | Field used here |
| --- | --- |
| `+0x08` | Codec 3: Yamaha/AICA 4-bit ADPCM. |
| `+0x09` | Channel/loop flags; the added stereo looping file uses `0x81`. |
| `+0x0A` | Little-endian 16-bit layout index, 255 for the planar channel layout used here. |
| `+0x0C` | Little-endian 32-bit encoded payload byte count; for stereo 4-bit ADPCM this numerically equals the stereo frame count. |
| `+0x2A` | Little-endian 16-bit sample rate. |
| `+0x2C` | Little-endian 32-bit loop word; this codec profile's decoded loop frame is `word + 16384`. |
| `+0x40` | Audio payload begins; encoded left channel followed by encoded right channel. |

These observations define what an encoder must produce. Decode its output with an independent implementation and compare sample count, channel order and waveform error before investigating game behavior.

The relocated table at `0x0C390000` and new routines/data at `0x0C390800`, `0x0C390900` and `0x0C391000` are **chosen allocation addresses**, not hidden original functions discovered there. They occupy verified `0xFF` padding inside the loaded program and below the startup clear beginning at `0x0C400000`. On another revision, inspect load ranges, startup clearing, references and possible runtime reuse before selecting space; a run of `FF` bytes alone does not establish availability.

For the filesystem writer, append sector-aligned audio and add directory records containing the new extent and byte length. ISO directory records store extent at `+0x02` and data length at `+0x0A`, each in both byte orders; volume length is at descriptor `+0x50`. Update both ISO9660 and Joliet and preserve their naming conventions. If a directory needs more space, its allocation and referring records must be handled explicitly rather than overwriting the next extent.

### Turn the findings into a patcher

Implement the discovered structures, not a blind byte replacement: verify the target executable; parse its load map and filesystem; encode/append assets; copy and extend descriptors; redirect every confirmed reference; and install selector/title hooks. SH-4 instructions are 16-bit, with delay slots and aligned PC-relative literals: replace whole instructions, preserve registers/stack/PR as required, and rejoin the original control flow correctly.

Record expected original bytes, allocated ranges and replacements for each supported revision. Reject mismatches. Verify that unrelated bytes and original file extents remain unchanged, then test added playback, selection and silence separately on hardware. The reusable method is **recognizable data → cross-references → indexing/control-flow proof → bounded patch**, with addresses re-derived for each executable.


## Setup and build walkthrough

### 1. Supply and verify the original

This patch targets the analyzed English GDS-0033 layout:

```text
Size:   235929600 bytes (225 MiB)
SHA256: e1270116a0373199ef340f9954db554f06b021fdc7cfa6e6be6b58199c0e16af
```

I haven't tested with others, but the same ideas apply and could easily be used for those if some changes were made. I would make a backup of your rom before making changes.  It sucks when you have to get it again sometimes.

### 2. Prepare a song

Use ffmpeg to change your song into a wav. Something like this.

```
ffmpeg.exe -hide_banner -loglevel error -n -i 'your_song.mp3' -map 0:a:0 -vn -ar 22050 -ac 2 -c:a pcm_s16le 'mods/my-music/your-song.wav'
```

I use a json for the mods for python.  Make a json like this. 

Create `mods/my-music/mod.json` as UTF-8 JSON:

```json
{
  "name": "my-music",
  "description": "Adds these song to the selector and retains original course defaults.",
  "selector": true,
  "tracks": [
    {
      "filename": "yoursong.bin",
      "title": "YOUR SONG",
      "wav": "your-song.wav",
      "loop_start": 16384,
      "volume": 100,
      "courses": []
    },
    {
      "filename": "anothersong2.bin",
      "title": "ANOTHER SONG2",
      "wav": "another-song2.wav",
      "loop_start": 16384,
      "volume": 100,
      "courses": []
    }
  ]
}
```
`selector: true` enables the new menu entries probably always yes, unless do a big custom. `courses: []` retains the game's course defaults some songs in this game you only hear on specific courses. Empty is the best unless you have tested. `loop_start` is measured in stereo sample frames, not bytes or milliseconds. Loop start 16384 is the largest it can be.  Generally safe to keep.

For more music, prepare another WAV and append another object to `tracks`, with a unique short filename and its own title. Track order determines added stream IDs and selector order. Keep all desired additions in the same manifest: separate manifests are not automatically merged, and the input is always the original ROM, not a previous modified BIN.

The older `tools/new_music_mod.py` convenience command creates course-default experiments and currently omits `selector: true` and explicit titles. It has not been updated to produce this selector configuration automatically. Use the explicit manifest workflow above. But look in the old ones for that.

### 4. Build

```powershell
python tools/build_music_mod.py mods/my-music/mod.json
```

To rebuild the documented configuration using its existing prepared WAV:

```powershell
python tools/build_music_mod.py mods/number-one/mod.json
```

The builder verifies both originals, encodes and decodes the audio, appends files, applies the table/menu patches, checks preserved data, and writes a separate timestamped BIN. It then records the written-file hash and updates `research/latest-build.json` with the output and report paths. Different preprocessing/tool versions can affect the generated audio and therefore the output hash; record those inputs when comparing builds.

The builder already calls `tools/manage_builds.py reserve LABEL` before writing the full output and `tools/manage_builds.py prune` afterwards. Do not make extra full copies or reserve a second slot for the same normal build. Run one build at a time; reservations are not concurrency locks.

The checks here operate on files and audio. They do not boot or execute the game. The historical `tools/test_music_mod.py` includes SH-4 execution tests for the earlier experiment and is not a required step for this workflow.

### 5. Send when ready for the owner's cabinet test

Use the cabinet's known working network/NetDIMM configuration. The current cabinet address is `192.168.137.75`; change it for another setup. Its exact DIMM capacity and firmware have not been documented here.

Verify the selected build against its report before sending:

```powershell
$latest = Get-Content -LiteralPath 'research/latest-build.json' -Raw | ConvertFrom-Json
$report = Get-Content -LiteralPath $latest.report -Raw | ConvertFrom-Json
if ((Get-FileHash -LiteralPath $latest.build -Algorithm SHA256).Hash -ne $report.sha256) {
    throw 'Build checksum mismatch; do not send.'
}
python tools/netboot-trunk/netdimm_send 192.168.137.75 $latest.build
```

If you used the isolated environment above, replace the last line with:

```powershell
& 'tools/vendor/netboot-venv/Scripts/python.exe' tools/netboot-trunk/netdimm_send 192.168.137.75 $latest.build
```

Sending requests a reboot into the uploaded image. Notify the owner whenever a new image is sent. A completed upload confirms transfer, not successful game operation.

For a future cabinet check, cycle past the last original song to NUMBER ONE and select it for the race. Check that the added song plays, that cycling continues to NO BGM and back to the first original song, and that the true NO BGM option is silent. Record the exact build hash and observations separately from automated file checks. A later, specific check can cover the full-song loop boundary and other game/card settings.

To return to the original game, send the untouched `InitialD3.bin` using the same working sender. There is no need to reverse patches in a modified image.

## Current limits and extension points

| Area | Current behavior or limit |
| --- | --- |
| Game compatibility | One exact original BIN hash and its analyzed program layout. |
| Added streams | Builder accepts 1–8, assigned IDs 18–25. One added full-length song has been reported successful on the cabinet; eight simultaneous additions have not been established by that test. |
| Image size | Capped at 256 MiB pending confirmation of hardware capacity and further analysis. The stream-count limit does not guarantee eight long songs will fit. |
| Directory space | New records must fit the existing directory allocation; the builder refuses overflow. |
| Filenames | Unique 1–8-character stems using letters, digits or underscores, followed by `.bin`; avoid all existing game filenames. |
| Titles | 1–28 printable ASCII characters, uppercased; fixed text position and existing ASCII font. No Unicode, automatic layout or matching title graphics yet. |
| Audio | Stereo 16-bit PCM WAV at 22,050 Hz as encoder input; the implemented SPSD codec/profile only. |
| Looping | Configured frame offset, at least 16,384 and before the end. No automatic beat matching or crossfade. |
| Volume | Integer 0–127; no automatic loudness matching across songs. |
| Course defaults | Optional per-track course list; a course can be assigned only once. Assignment changes both directions. The documented build leaves these lists empty. |
| Mod combination | One source manifest per build. There is no general mod dependency/conflict manager yet. |

Optional course IDs are `0 Myogi`, `1 Usui`, `2 Akagi`, `3 Akina`, `4 Happogahara`, `5 Irohazaka`, `6 Shomaru`, `7 Tsuchisaka`, `8 Akina Snow`. Only use these lists when changing defaults is intentional.

Useful next steps, when development resumes, are matching title graphics, a selector-aware import command, editable loop preparation, and a smaller core-tools installer. For broader game updates, add explicit game-version profiles and a registry of reserved code/data regions so different mods cannot silently reuse the same space. A future combined manifest should declare enabled mods, assets, dependencies and conflicting patches. These are plans, not existing features.

## Technical patch record for this build

Addresses below are **SH-4 RAM addresses**, unless identified as BIN offsets. The loaded program starts at RAM `0x0C020000`, comes from BIN offset `0x500`, and occupies a 4 MiB image. Within that image:

```text
BIN offset = RAM address - 0x0C020000 + 0x500
```

| Location | Modification and purpose |
| --- | --- |
| `0x0C390000`, 1,368 bytes | Relocated table: 18 preserved 72-byte descriptors plus the new descriptor. |
| `0x0C14DBC0`, 4 bytes | Stream-loader table pointer changed to `0x0C390000`. |
| `0x0C1525B4`, 4 bytes | Debug sound-player table pointer changed to `0x0C390000`. |
| `0x0C15228C`, 4 bytes | Volume pointer changed to `0x0C390000 + 70`, the volume field in a descriptor. |
| `0x0C114040`, 12 bytes | Selector-cycle entry hook. |
| `0x0C390800`, 60 bytes | New cycle routine, including literals. |
| `0x0C19A2AA`, 10 bytes | Title-drawing hook. |
| `0x0C390900`, 120 bytes | New title-routing routine, including literals. |
| `0x0C391000`, 15 bytes | One title pointer and the null-terminated `NUMBER ONE` string. |
| BIN offset 8,421,456, 8 bytes | ISO9660 volume length, stored in both byte orders. |
| BIN offset 8,423,504, 8 bytes | Joliet volume length, stored in both byte orders. |
| BIN offset 8,620,032, 2,048-byte allowed range | ISO9660 stream directory updated with the new record. |
| BIN offset 9,320,448, 2,048-byte allowed range | Joliet stream directory updated with the new record. |
| BIN offset 235,929,600 onward | Appended SPSD and sector padding. |

The directory sizes above describe the allowed patch ranges, not a claim that every byte in each range differs. The [JSON report](../research/InitialD3-mod-20261209T201903160483Z-number-one-selector.json) includes the corresponding BIN ranges and exact before/after bytes for the selector patches.

The cycle routine reads the existing input edge at `0x0C92ED00` with mask `0x10` and stores the chosen ID at `0x0C31CE3D`. The title routine calls the existing renderer at `0x0C1FA880` and preserves cursor locations `0x0C986188` and `0x0C986180`. Original song drawing resumes at `0x0C19A2B4`; NO BGM uses `0x0C19A2E0`; common cleanup is at `0x0C19A2EA`.

The small Python SH-4 emitter handles literal pools, branch ranges and instruction alignment, including jump delay slots. Hooks check the exact original bytes, and added code/data require the expected unused `0xFF` padding. These guards help prevent applying this layout to another executable; they are not a substitute for cabinet testing.

The course-default table at `0x0C29F0BC` is supported by the builder but **is not patched in this release** because all course lists are empty. No stock title sprite bank is repacked in this release.

## Validation already performed

| Evidence | What it establishes |
| --- | --- |
| Original hashes | The builder used the expected original and checked both preserved copies. |
| Byte-range comparison | Changes within the original-size region are confined to declared patch ranges. |
| Original file comparison | All 2,194 original files keep their locations, sizes and bytes in both filesystem trees. |
| Stream-table comparison | All 18 original descriptors remain intact in the expanded table. |
| Independent pycdlib extraction | Exact ISO/Joliet names resolve to the intended appended audio bytes. |
| Independent vgmstream decoding | SPSD decodes with the expected channel count, sample rate and duration; the measured audio error meets the build threshold. |
| Written output hash | The saved BIN matches the bytes assembled by the builder. |
| Owner's cabinet test | The owner reports successful use of the latest output. This is separate from the automated checks above. |

The vgmstream report says `looping: disabled` because validation requests a single decoded pass using `-i`; that does not mean the generated header lacks loop settings. Decoder checks do not establish real-hardware scheduling, every game mode, or a seamless musical transition. No full-machine emulator result is claimed for this release.

## Research references

The following projects were supplied as starting points for code and format research:  
- [Initial D Arcade Stage 3 Native SH-4 Recompilation WIP](https://github.com/distilledorion-sketch/Initial-D-Arcade-Stage-3-Native-SH-4-Recompilation-WIP-)
- [Initial D Arcade Stage 3 Reimagined](https://github.com/distilledorion-sketch/Initial-D-Arcade-Stage-3-Reimagined)

I personally read through both and they were very helpful in figuring some things out.

They are background references, not a requirement to run a recompiled or reimagined game on the cabinet. The patch addresses, image hashes and build results documented here come from the supplied BIN, local patch sources and build reports.

