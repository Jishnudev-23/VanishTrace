"""Draw the app icon (packaging/vanishtrace.ico) with Pillow: a sober shield with a fading trace."""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).with_name("vanishtrace.ico")


def draw(size: int = 256) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 256
    shield = [(128, 18), (222, 52), (214, 150), (128, 238), (42, 150), (34, 52)]
    d.polygon([(x * s, y * s) for x, y in shield], fill=(23, 32, 42, 255))
    # A path of dots that fades out: the "trace" that vanishes.
    for i, (x, y) in enumerate([(84, 170), (104, 148), (124, 128), (144, 108), (164, 88)]):
        alpha = 255 - i * 45
        r = (15 - i * 1.5) * s
        d.ellipse([x * s - r, y * s - r, x * s + r, y * s + r], fill=(235, 240, 245, alpha))
    return img


if __name__ == "__main__":
    draw().save(
        OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    )
    print(f"wrote {OUT}")  # noqa: T201
