"""Render docs/social-preview.png (1280x640), the image GitHub shows when the repo link is shared."""
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.join(os.path.dirname(__file__), "..")
FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
font = lambda name, size: ImageFont.truetype(os.path.join(FONTS, name), size)

W, H = 1280, 640
img = Image.new("RGB", (W, H), (24, 24, 28))
d = ImageDraw.Draw(img)

# left: text
x = 72
d.text((x, 150), "AULA F75", font=font("segoeuib.ttf", 76), fill=(245, 245, 245))
d.text((x, 242), "Battery Percentage Tool", font=font("segoeuib.ttf", 50), fill=(245, 245, 245))
d.text((x, 330), "Battery % in the Windows taskbar tray", font=font("segoeui.ttf", 30), fill=(175, 175, 185))
d.text((x, 372), "over the 2.4GHz dongle. Charging status,", font=font("segoeui.ttf", 30), fill=(175, 175, 185))
d.text((x, 414), "time left and low-battery alerts.", font=font("segoeui.ttf", 30), fill=(175, 175, 185))
d.text((x, 500), "Free  ·  Open source  ·  Windows 10 & 11", font=font("segoeuisl.ttf" if os.path.exists(
    os.path.join(FONTS, "segoeuisl.ttf")) else "segoeui.ttf", 26), fill=(60, 200, 90))

# right: the real tooltip screenshot, enlarged, in a rounded frame
shot = Image.open(os.path.join(ROOT, "docs", "screenshots", "tooltip.png")).convert("RGB")
shot = shot.resize((shot.width * 5 // 4, shot.height * 5 // 4), Image.LANCZOS)
sx, sy = W - shot.width - 64, (H - shot.height) // 2
frame = Image.new("L", shot.size, 0)
ImageDraw.Draw(frame).rounded_rectangle((0, 0, shot.width - 1, shot.height - 1), radius=18, fill=255)
d.rounded_rectangle((sx - 3, sy - 3, sx + shot.width + 2, sy + shot.height + 2), radius=20, outline=(70, 70, 80), width=3)
img.paste(shot, (sx, sy), frame)

out = os.path.join(ROOT, "docs", "social-preview.png")
img.save(out)
print(out, img.size)
