from PIL import Image, ImageDraw, ImageFilter

im = Image.new("RGBA", (512, 512))
mask = Image.new("L", im.size)
ImageDraw.Draw(mask).rounded_rectangle((14, 12, 498, 496), 115, 255)
d = ImageDraw.Draw(im)
for y in range(512):
    t = y / 512
    d.line((0, y, 512, y), (int(48 - 45 * t), int(192 - 77 * t), int(255 - 22 * t)))
im.putalpha(mask)
shadow = Image.new("RGBA", im.size)
d = ImageDraw.Draw(shadow)
d.rounded_rectangle((112, 100, 402, 441), 39, (0, 56, 130, 128))
im = Image.alpha_composite(im, shadow.filter(ImageFilter.GaussianBlur(15)))
d = ImageDraw.Draw(im)
d.rounded_rectangle((110, 88, 402, 430), 38, "#b6ddff")
d.rounded_rectangle((110, 77, 402, 417), 38, "white")
d.rounded_rectangle((154, 78, 165, 416), 6, "#d1eaff")
d.polygon([(296, 77), (353, 77), (353, 214), (324, 191), (296, 214)], "#128cec")
for y, w in [(279, 139), (320, 99)]:
    d.rounded_rectangle((208, y, 208 + w, y + 15), 8, "#239ef4")
light = Image.new("RGBA", im.size)
glow = ImageDraw.Draw(light)
glow.rounded_rectangle((19, 17, 493, 491), 110, outline=(255, 255, 255, 90), width=5)
glow.ellipse((-20, -135, 440, 160), fill=(255, 255, 255, 38))
light = light.filter(ImageFilter.GaussianBlur(12))
im = Image.alpha_composite(im, light)
im.putalpha(mask)
from pathlib import Path

assets = Path(__file__).resolve().parents[1] / "src"
im.save(assets / "DayCopy.icns")
im.save(assets.parent / "docs/images/icon.png")
im.save(assets / "DayCopy.ico", sizes=[(n, n) for n in [16, 24, 32, 48, 64, 128, 256]])
