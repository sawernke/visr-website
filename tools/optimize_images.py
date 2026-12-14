"""Resize and compress site imagery from local originals in _source/.

Run: python tools/optimize_images.py
"""
import io
import sys
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "img"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import IMG_BUDGETS  # noqa: E402  (byte budget per category, Task 1)

# category -> (max_width, starting webp_quality)
# These are ceilings, not fixed values: process() searches downward from
# them (quality, then width) until the encoded file fits IMG_BUDGETS.
PROFILES = {
    "hero": (1600, 78),
    "inline": (1200, 78),
    "news": (600, 75),
    "portrait": (600, 80),
}

# The header lockup is displayed 119px wide; 400 covers it to 3x.
LOGO_WIDTH = 400
# The home-page band draws the wordmark 320px wide, so 640 would cover 2x.
# 800 is deliberate headroom: it also holds up on a 3x phone, and the band
# can be enlarged in site.css without regenerating the asset.
WORDMARK_WIDTH = 800

# Full-resolution originals live here. The folder is gitignored: it holds
# large files that are never published. Most of the photos were first
# taken from the old WordPress site's uploads, and the filenames below are
# the names they had there. That site no longer exists, so if an original
# is missing from _source/, the published copy in assets/img/ is the only
# one left.
SOURCE_DIR = ROOT / "_source"

# (category, output basename, source filename under _source/)
SOURCES = [
    ("hero", "campus-survey", "DSF6099-1.jpg"),
    ("inline", "field-team", "DSF5942-scaled-e1701790763135.jpg"),
    ("inline", "gpr-cart", "IMG_0281-6-edited.jpg"),
    ("inline", "gpr-survey", "20240502HM0250.jpg"),
    # Shows the Bartington Grad601 fluxgate magnetic gradiometer, so it is
    # named gradiometer-*, not magnetometer-*.
    ("inline", "gradiometer-survey", "IMG_1070.jpg"),
    ("inline", "fieldwork", "IMG_9080-1.jpg"),
    ("news", "edmondson", "Image-2-3.jpg"),
    ("news", "community-grant", "267282c3-dcee-4607-bbc4-9b92521821d3.jpg"),
    ("news", "lookout-mountain", "2ffcac08-0d1b-45c3-a4fd-40cdb8571404.jpg"),
    ("news", "mud-creek", "a1.jpg"),
]

# The owner supplied the same artwork at five resolutions. The 2x file is
# the smallest one that still covers WORDMARK_WIDTH without upscaling, so
# it is the master.
LOGO_MASTER = "VISR_logo_v05_for_web/2x/VISR_logo_03@2x.png"

# Some source photos are the wrong orientation for where they're used and
# need a deliberate crop before resizing. name -> (aspect_w, aspect_h, top).
# `top` is how many pixels down from the source's top edge the crop begins
# (only meaningful when the source is taller than the target aspect ratio);
# it lets the composition be chosen deliberately instead of auto-centering.
#
# campus-survey (the homepage hero) is a portrait photo at full resolution
# (3749x5623) but renders as a full-width landscape banner. Cropped to 3:2
# starting 200px from the top, it keeps the full skyline, the researcher's
# hat and shoulders, and the notebook at the bottom edge.
CROPS = {
    "campus-survey": (3, 2, 200),
}

def crop_to_aspect(img, aspect_w, aspect_h, top=0):
    """Crop img to an aspect_w:aspect_h box. If the source is taller than
    the target ratio, keep full width and take a vertical slice starting
    `top` px down (clamped in-bounds) so composition can be chosen on
    purpose rather than auto-centered; if the source is wider than the
    target ratio, center-crop horizontally instead."""
    target_ratio = aspect_w / aspect_h
    src_ratio = img.width / img.height
    if src_ratio > target_ratio:
        new_w = round(img.height * target_ratio)
        left = (img.width - new_w) // 2
        box = (left, 0, left + new_w, img.height)
    else:
        new_h = round(img.width / target_ratio)
        top = max(0, min(top, img.height - new_h))
        box = (0, top, img.width, top + new_h)
    return img.crop(box)


def encode_under_budget(img, fmt, budget, start_q, floor=15, step=5):
    """Encode img in-memory, stepping quality down until it fits budget
    or floor is reached. Returns (bytes, quality_used)."""
    q = start_q
    data = b""
    while True:
        buf = io.BytesIO()
        img.save(buf, fmt, quality=q, method=6)
        data = buf.getvalue()
        if len(data) <= budget or q <= floor:
            return data, q
        q -= step


def process(category, name, filename):
    max_w, webp_q0 = PROFILES[category]
    budget = IMG_BUDGETS[category]
    target = OUT / category
    target.mkdir(parents=True, exist_ok=True)
    src = SOURCE_DIR / filename
    if not src.is_file():
        print(f"  SKIP {name}: {src} not found")
        return False

    width = max_w
    webp_data = webp_q = None
    img = None
    crop = CROPS.get(name)
    for _ in range(8):
        img = Image.open(src)
        # Apply the EXIF orientation (if any) to the actual pixel buffer
        # before anything else touches it — cropping or resizing an
        # un-rotated frame bakes the sideways/upside-down orientation
        # permanently into the output.
        img = ImageOps.exif_transpose(img).convert("RGB")
        if crop:
            img = crop_to_aspect(img, *crop)
        if img.width > width:
            height = round(img.height * width / img.width)
            img = img.resize((width, height), Image.LANCZOS)
        webp_data, webp_q = encode_under_budget(img, "WEBP", budget, webp_q0)
        if len(webp_data) <= budget:
            break
        width = max(200, round(width * 0.85))

    (target / f"{name}.webp").write_bytes(webp_data)
    over = len(webp_data) > budget
    flag = "  ** OVER BUDGET **" if over else ""
    print(f"  {name}: {img.width}x{img.height}  "
          f"webp {len(webp_data)/1024:.0f}KB(q{webp_q}){flag}")
    return True


def _encode_logo(img, width, budget):
    """Palette-quantize to the widest size that still fits the byte budget."""
    data = b""
    while True:
        scaled = img
        if scaled.width != width:
            height = round(img.height * width / img.width)
            scaled = img.resize((width, height), Image.LANCZOS)
        for colors in (256, 128, 64, 32):
            buf = io.BytesIO()
            scaled.quantize(colors=colors).save(buf, "PNG", optimize=True)
            data = buf.getvalue()
            if len(data) <= budget:
                return scaled, data, False
        if width <= 120:
            return scaled, data, True
        width = max(120, round(width * 0.85))


def process_logo():
    """Emit both logo assets: the header lockup and the hero-band wordmark."""
    target = OUT / "logo"
    target.mkdir(parents=True, exist_ok=True)
    budget = IMG_BUDGETS["logo"]
    src = SOURCE_DIR / LOGO_MASTER
    if not src.is_file():
        print(f"  SKIP visr-logo: {src} not found")
        return False
    master = Image.open(src).convert("RGBA")

    for name, width in (("visr-logo", LOGO_WIDTH),
                        ("visr-wordmark", WORDMARK_WIDTH)):
        img, data, over = _encode_logo(master, width, budget)
        (target / f"{name}.png").write_bytes(data)
        flag = "  ** OVER BUDGET **" if over else ""
        print(f"  {name}: {img.width}x{img.height}  "
              f"png {len(data)/1024:.0f}KB{flag}")
    return True


# name -> (source filename, vertical crop anchor). The anchor is a fraction
# (0.0-1.0) of the vertical slack between the source height and the 4:5
# crop height: 0.0 anchors the crop at the top of the frame (keeps the
# most headroom, trims from the bottom), 1.0 anchors it at the bottom.
# Both portraits are headshots with the face high in frame, so both use
# a low anchor; the exact values were tuned by eye against the actual
# crops (see task-13-report.md), not computed from face detection.
PORTRAITS = {
    "wernke": ("Wernke_Steven.jpg", 0.12),
    "zimmer-dauphinee": ("JamesHeadshot.jpg", 0.08),
}


def process_portraits():
    """Crop and encode the staff portraits in PORTRAITS to 600x750 (4:5),
    reusing crop_to_aspect() and encode_under_budget() rather than
    hand-rolling crop math. Source files live in the gitignored _source/
    directory and are skipped (not fatal) if not present."""
    target = OUT / "portrait"
    target.mkdir(parents=True, exist_ok=True)
    budget = IMG_BUDGETS["portrait"]
    _, webp_q0 = PROFILES["portrait"]
    ok = True
    for name, (filename, anchor) in PORTRAITS.items():
        src = SOURCE_DIR / filename
        if not src.is_file():
            print(f"  SKIP {name}: {src} not found")
            ok = False
            continue
        img = Image.open(src)
        # Apply EXIF orientation before cropping, same as process().
        img = ImageOps.exif_transpose(img).convert("RGB")
        crop_h = round(img.width * 5 / 4)
        slack = max(0, img.height - crop_h)
        top = round(slack * anchor)
        img = crop_to_aspect(img, 4, 5, top)
        img = img.resize((600, 750), Image.LANCZOS)
        webp_data, webp_q = encode_under_budget(img, "WEBP", budget, webp_q0)
        (target / f"{name}.webp").write_bytes(webp_data)
        over = len(webp_data) > budget
        flag = "  ** OVER BUDGET **" if over else ""
        print(f"  {name}: 600x750  "
              f"webp {len(webp_data)/1024:.0f}KB(q{webp_q}){flag}")
    return ok


def main():
    print("Processing imagery...")
    ok = sum(process(c, n, u) for c, n, u in SOURCES)
    ok += process_logo()
    ok += process_portraits()
    total = len(SOURCES) + 2
    print(f"\n{ok}/{total} images processed")
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
