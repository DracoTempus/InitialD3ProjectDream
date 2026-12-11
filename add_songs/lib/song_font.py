"""Compile letter quads using a saved atlas. No title-image generation required."""

import json, math, struct
from pathlib import Path
from PIL import Image
from common import unpack_payload, pack_payload, sha
from texture_image import encode_image, image_from
from model_parser import parse_model
from rom_image import Volume

DEFAULT_FONT = Path(__file__).resolve().parents[1] / "assets/song-font/font.json"


def load_font(path=DEFAULT_FONT):
    path = Path(path)
    font = json.loads(path.read_text())
    image_path = path.parent / font["image"]
    atlas = Image.open(image_path).convert("RGBA")
    if (
        font.get("image_sha256")
        and sha(image_path.read_bytes()) != font["image_sha256"]
    ):
        raise ValueError("Font atlas differs from its metrics manifest")
    if any(v < 8 or v > 1024 or v & (v - 1) for v in atlas.size):
        raise ValueError("Atlas dimensions must be powers of two from 8 to 1024")
    for char, g in font["glyphs"].items():
        if not isinstance(g["advance"], int) or g["advance"] <= 0:
            raise ValueError("Invalid glyph advance")
        if "box" in g:
            x, y, r, b = g["box"]
            if not 0 <= x < r <= atlas.width or not 0 <= y < b <= atlas.height:
                raise ValueError("Glyph outside atlas: " + char)
            if b - y != 16:
                raise ValueError("This menu layout requires 16-pixel glyph rectangles")
    return font, atlas


def layout_title(title, number, font):
    glyphs = font["glyphs"]
    placed = []
    # Keep the previous full-row image's pixel origins, baseline and advances.
    placed.append(dict(character="note", x=49, y=426, **glyphs["note"]))
    cursor = 61
    for c in f"{number}. " + title.upper():
        if c not in glyphs:
            raise ValueError("Missing song-font glyph: " + c)
        g = glyphs[c]
        if "box" in g:
            if cursor + g["box"][2] - g["box"][0] > 296:
                raise ValueError("Title extends beyond the stock 256-pixel slot")
            placed.append(dict(character=c, x=cursor, y=426, **g))
        cursor += g["advance"]
    if cursor > 293:
        raise ValueError("Title too wide for the stock slot")
    return placed


def build(original, titles, work, font_path=DEFAULT_FONT):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    font, atlas = load_font(font_path)
    volume = Volume(original, 17)
    prefix = "/model/v3sk00common/v3sk00common"
    sources = {}
    folder = work / "v3sk00common"
    folder.mkdir(exist_ok=True)
    for suffix in ("_pol.tbl", "_pol.bin.nz", "_tex.tbl", "_tex.bin.nz"):
        r = volume.records[prefix + suffix]
        sources[suffix] = original[r.offset : r.offset + r.size]
        (folder / ("v3sk00common" + suffix)).write_bytes(sources[suffix])
    _, chunks, _, poly = parse_model(folder)
    if len(chunks) != 84:
        raise ValueError("Expected 84 original common-bank chunks")
    template = chunks[44]
    if len(template["batches"]) != 1 or template["batches"][0]["words"][6:] != (10, 4):
        raise ValueError("Unexpected stock title model format")
    batch = template["batches"][0]
    textbl = bytearray(sources["_tex.tbl"])
    texraw = bytearray(unpack_payload(sources["_tex.bin.nz"]))
    stock, _ = image_from(texraw, textbl, 18)
    texid = len(textbl) // 16
    encoded = encode_image(atlas)
    textbl.extend(
        struct.pack("<HHBBHII", atlas.width, atlas.height, 2, 1, 0, len(texraw), 0)
    )
    texraw.extend(encoded)
    polygon = bytearray(poly)
    offsets = list(struct.unpack("<84I", sources["_pol.tbl"]))
    layout = []
    proof = Image.new("RGBA", (256, (len(titles) + 3) * 16), (25, 32, 47, 255))
    proof.alpha_composite(stock.crop((0, 16, 256, 48)), (0, 0))
    for i, title in enumerate(titles):
        placed = layout_title(title, 12 + i, font)
        vertices = []
        for g in placed:
            gx, gy, gr, gb = g["box"]
            x, y = g["x"], g["y"]
            w, h = gr - gx, gb - gy
            xyuv = [
                (x + w, y, gr, gy),
                (x + w, y + h, gr, gb),
                (x, y, gx, gy),
                (x, y + h, gx, gb),
            ]
            for old, (px, py, u, v) in zip(batch["vertices"], xyuv):
                vertices.append(
                    struct.pack(
                        "<I5f",
                        old[0],
                        px / 100,
                        -py / 100,
                        old[3],
                        u / atlas.width,
                        -v / atlas.height,
                    )
                )
            # CPU illustration of separate alpha-blended quads, not a screenshot.
            proof.alpha_composite(atlas.crop(g["box"]), (x - 40, (i + 3) * 16))
        count = len(vertices)
        header = list(template["header"])
        material = list(batch["material"])
        words = list(batch["words"])
        material[9] = material[13] = texid
        words[7] = count
        header[6] = 96 + 64 + 32 + 24 * count
        header[8] = count // 2
        header[9] = count
        header[19] = header[6] - 96
        left = min(g["x"] for g in placed)
        right = max(g["x"] + g["box"][2] - g["box"][0] for g in placed)
        for slot, val in [
            (2, (left + right) / 200),
            (3, -4.34),
            (5, math.hypot((right - left) / 200, 0.08)),
        ]:
            header[slot] = struct.unpack("<I", struct.pack("<f", val))[0]
        offsets.append(len(polygon))
        polygon.extend(
            struct.pack("<24I", *header)
            + struct.pack("<16I", *material)
            + struct.pack("<8I", *words)
            + b"".join(vertices)
        )
        layout.append(
            dict(
                title=f"{12+i}. " + title, chunk=84 + i, glyphs=placed, quads=count // 4
            )
        )
    replacements = {
        prefix + "_pol.tbl": struct.pack("<" + str(len(offsets)) + "I", *offsets),
        prefix + "_pol.bin.nz": pack_payload(sources["_pol.bin.nz"], polygon),
        prefix + "_tex.tbl": bytes(textbl),
        prefix + "_tex.bin.nz": pack_payload(sources["_tex.bin.nz"], texraw),
    }
    for path, data in replacements.items():
        (folder / Path(path).name).write_bytes(data)
    _, rebuilt, _, _ = parse_model(folder)
    if len(rebuilt) != 84 + len(titles) or polygon[: len(poly)] != poly:
        raise ValueError("Original model geometry changed")
    for chunk, row in zip(rebuilt[84:], layout):
        if (
            len(chunk["batches"]) != 1
            or len(chunk["batches"][0]["indices"]) != 6 * row["quads"]
        ):
            raise ValueError("Glyph triangle count mismatch")
    proof.resize((1024, proof.height * 4), Image.Resampling.NEAREST).save(
        work / "song-comparison.png"
    )
    info = dict(
        font="Reusable stock-style glyph atlas",
        font_manifest=str(Path(font_path).resolve()),
        atlas_sha256=sha(Path(font_path).parent.joinpath(font["image"]).read_bytes()),
        first_chunk=84,
        texture_id=texid,
        titles=layout,
        original_chunks_preserved=84,
        original_texture_bytes_preserved=True,
        extra_texture_memory_bytes=len(encoded),
        rendering="One textured quad per non-space glyph, sharing one atlas",
    )
    (work / "lettering-source-map.json").write_text(json.dumps(info, indent=2) + "\n")
    return replacements, info
