"""Scales a finished small drawing to a 256x256 image, such as a mod's package icon, and writes a review sheet.

upscale.py DRAWING_PNG OUT_PNG [--review REVIEW_PNG]
    Trims DRAWING_PNG to its opaque box, scales it by the largest whole factor that fits 240 px (15/16 of 256),
    nearest-neighbor, and centers it on a transparent 256x256 canvas saved as OUT_PNG. Prints the drawing's size,
    opaque box, alpha values, color count, factor and OUT_PNG.
    REVIEW_PNG gets two rows, on a dark and a light backdrop. Each shows the 256 image, the image smoothed down to
    64 and 32 px as a mod manager shows it, and the drawing at real size.

Exits 1 when the drawing has no opaque pixel or its opaque box is over 240 px on a side.
"""
import argparse
import sys

SIZE = 256
FIT = 240


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="upscale.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("drawing")
    p.add_argument("out")
    p.add_argument("--review", metavar="REVIEW_PNG")
    a = p.parse_args(argv)
    from PIL import Image

    try:
        im = Image.open(a.drawing).convert("RGBA")
    except OSError as exc:
        print(f"upscale.py: {exc}", file=sys.stderr)
        return 1
    alpha = im.getchannel("A")
    box = alpha.getbbox()
    if box is None:
        print(f"upscale.py: {a.drawing} has no opaque pixel", file=sys.stderr)
        return 1
    small = im.crop(box)
    factor = FIT // max(small.size)
    if factor == 0:
        print(f"upscale.py: the opaque box of {a.drawing} is {small.width}x{small.height}, over {FIT} px on a side",
              file=sys.stderr)
        return 1
    big = small.resize((small.width * factor, small.height * factor), Image.NEAREST)
    icon = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    icon.alpha_composite(big, ((SIZE - big.width) // 2, (SIZE - big.height) // 2))
    icon.save(a.out)
    alphas = [v for v, n in enumerate(alpha.histogram()) if n]
    data = im.tobytes()
    colors = {data[i:i + 3] for i in range(0, len(data), 4) if data[i + 3]}
    print(f"{a.drawing}: {im.width}x{im.height}, opaque box {small.width}x{small.height}, alpha values {alphas}, "
          f"{len(colors)} colors, scale {factor}x -> {a.out}")
    if a.review:
        rows = []
        for backdrop in ((40, 40, 40, 255), (235, 235, 235, 255)):
            row = Image.new("RGBA", (SIZE + 64 + 32 + small.width + 50, SIZE), backdrop)
            row.alpha_composite(icon, (0, 0))
            row.alpha_composite(icon.resize((64, 64), Image.LANCZOS), (266, 96))
            row.alpha_composite(icon.resize((32, 32), Image.LANCZOS), (340, 112))
            row.alpha_composite(small, (382, 120))
            rows.append(row)
        sheet = Image.new("RGBA", (rows[0].width, 2 * SIZE + 8), (128, 128, 128, 255))
        sheet.alpha_composite(rows[0], (0, 0))
        sheet.alpha_composite(rows[1], (0, SIZE + 8))
        sheet.save(a.review)
    return 0


if __name__ == "__main__":
    sys.exit(main())
