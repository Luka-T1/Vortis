import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "config" / "vortis.ico"
S = 1024
C = S / 2
NAVY = (4, 10, 26, 255)
CYAN = (89, 225, 255)
ICE = (191, 244, 255)
CRIMSON = (224, 37, 75)


def spiral(draw, arm, width, color, turn=3.0, r0=0.43, r1=0.07):
    pts = []
    for q in range(121):
        u = q / 120
        r = (r0 * (1 - u) + r1) * S
        a = arm / 3 * math.tau + u * turn
        pts.append((C + math.cos(a) * r, C + math.sin(a) * r))
    draw.line(pts, fill=color, width=width, joint="curve")


def render() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((12, 12, S - 12, S - 12), fill=NAVY)

    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for arm in range(3):
        spiral(gd, arm, 70, CYAN + (150,))
    glow = glow.filter(ImageFilter.GaussianBlur(28))
    img.alpha_composite(glow)

    d = ImageDraw.Draw(img)
    for arm in range(3):
        spiral(d, arm, 46, CYAN + (255,))
        spiral(d, arm, 16, ICE + (255,))
    d.ellipse((C - 120, C - 120, C + 120, C + 120), fill=(0, 0, 0, 255))
    d.ellipse((C - 132, C - 132, C + 132, C + 132), outline=CRIMSON + (255,), width=18)
    d.ellipse((12, 12, S - 12, S - 12), outline=CYAN + (255,), width=34)

    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse((10, 10, S - 10, S - 10), fill=255)
    img.putalpha(Image.composite(img.getchannel("A"), mask, mask))
    return img


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    big = render().resize((256, 256), Image.LANCZOS)
    big.save(out, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(out.with_suffix(".png"))


if __name__ == "__main__":
    main()
