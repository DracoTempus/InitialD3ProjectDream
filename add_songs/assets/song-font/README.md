# Reusable song lettering

`atlas.png` and `font.json` are the permanent runtime asset source. Include this directory when sharing the modkit. Normal builds read these files; they do not regenerate the font, call an image service, require a desktop font, or bake complete song-title images. `proof.png` is an enlarged inspection sheet only.

Coverage: A–Z, 0–9, all printable ASCII punctuation, space, and the musical note. Lowercase titles are converted to uppercase. Each glyph has a source rectangle and pixel advance. Spaces advance without drawing. Titles still must fit the existing menu slot; character coverage does not imply unlimited title length.

The stock letters/digits, musical note and period retain extracted game pixels. The apostrophe repositions period pixels. J/Q/X/Z and the remaining punctuation are deterministic, authored stroke extensions with matching height/slant, antialiasing and a shadow. Their appearance is approximate; the current six songs use only the previously tested stock-derived glyphs. Per-glyph provenance and extraction coordinates are in `font.json`. These are source-derived game assets and extensions, not a newly licensed independent typeface; the repository's source notices still apply.

The atlas is 128×128 RGBA PNG. The compiler converts it losslessly to 32 KiB of twiddled ARGB4444. All channels use 17-step quantization. The stored PNG checksum checks that the image matches its metrics, not that an input ROM matches a whitelist. If deliberately editing the font, update both metrics and checksum.

To supply a different saved font, set `font_manifest` in the songs JSON to a manifest path relative to that JSON. Schema: `image`, optional `image_sha256`, and `glyphs` mapping characters to `{ "box": [left, top, right, bottom], "advance": pixels }`; spaces omit `box`. The special `note` glyph supplies the numbered-line musical note. Dimensions must be powers of two; current menu placement assumes 16-pixel glyph height.
