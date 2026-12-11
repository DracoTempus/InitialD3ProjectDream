# Source notes

The ROM, music and generated builds are not part of this tool distribution. Users supply their own inputs. The small reusable lettering atlas in `assets/song-font` is included; its per-glyph provenance is recorded alongside it. Hashes in comments or reports document provenance/output; they are not a ROM whitelist.

`lib/model_parser.py` is the original model-parser research helper obtained from [Initial-D-Arcade-Stage-3-Reimagined](https://github.com/distilledorion-sketch/Initial-D-Arcade-Stage-3-Reimagined), `Native/tools/extract_original_models.py`. The texture decoder and patch emitters are the local research helpers bundled here so the kit has no dependency on the project's private `research/` or `original/` directories. Preserve upstream notices and review upstream licensing before choosing a repository-wide distribution license. This notice does not grant rights to game assets or upstream code.

Stock-derived song and menu letters are deterministic copies/compositions of source pixels. The saved song atlas also includes authored missing-letter/punctuation strokes. No AI image generation, system-font substitution or runtime emulator is used.
