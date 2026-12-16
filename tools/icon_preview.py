"""Render the tray icon in every state, large and shrunk to tray sizes, on dark and light taskbars."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import aula_battery_tray as app
from PIL import Image, ImageDraw

cases = [("100 charging", 100, True, True), ("80", 80, False, True), ("50", 50, False, True),
         ("18", 18, False, True), ("7", 7, False, True), ("60 asleep", 60, False, False),
         ("no reading", None, False, True)]
st = app.State.__new__(app.State)
st.dongle = True

SIZES = (16, 20, 32)
col_w, row_h = 110, 64 + 20 + sum(s * 2 + 6 for s in SIZES) + 10
sheet = Image.new("RGB", (col_w * len(cases), row_h * 2), (0, 0, 0))
d = ImageDraw.Draw(sheet)
for r, (light, bg) in enumerate([(False, (32, 32, 32)), (True, (243, 243, 243))]):
    d.rectangle((0, r * row_h, sheet.width, (r + 1) * row_h), fill=bg)
    for c, (label, p, chg, on) in enumerate(cases):
        st.percent, st.charging, st.online = p, chg, on
        icon = app.make_icon(st, light=light)
        x, y = c * col_w + 10, r * row_h + 5
        sheet.paste(icon, (x, y), icon)
        d.text((x, y + 66), label, fill=(128, 128, 128))
        yy = y + 84
        for s in SIZES:                               # shrunk like the tray does, enlarged x2 to inspect
            ic = icon.resize((s, s), Image.LANCZOS).resize((s * 2, s * 2), Image.NEAREST)
            sheet.paste(ic, (x, yy), ic)
            d.text((x + 70, yy + s - 6), f"{s}px", fill=(128, 128, 128))
            yy += s * 2 + 6
out = os.path.join(os.path.dirname(__file__), "icon_preview.png")
sheet.save(out)
print(out)
