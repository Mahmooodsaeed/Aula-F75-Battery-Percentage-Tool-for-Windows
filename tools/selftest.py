import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import aula_battery_tray as app
_tmp = tempfile.mkdtemp()
app.STATE_FILE = os.path.join(_tmp, "state.json")
app.HISTORY_FILE = os.path.join(_tmp, "history.csv")

log = """13 0a 01 00 04 02 00 00 00 00 00 00 00 00 00 00 00 00 00 24
13 0a 01 00 04 02 01 00 00 00 00 00 00 00 00 00 00 00 00 25
13 0a 01 00 04 07 00 00 00 00 00 00 00 00 00 00 00 00 00 29
13 0a 01 00 04 05 62 01 00 00 00 00 00 00 00 00 00 00 00 8a
13 0a 01 00 04 05 62 11 00 00 00 00 00 00 00 00 00 00 00 9a
13 0a 01 00 04 05 64 10 00 00 00 00 00 00 00 00 00 00 00 9b
13 0a 01 00 04 05 64 01 00 00 00 00 00 00 00 00 00 00 00 8c
13 07 01 00 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 1c"""
st = app.State(); st.dongle = True
r = app.Reader(st, lambda kw: None)
for line in log.splitlines():
    b = list(bytes.fromhex(line))
    assert sum(b[:19]) & 0xFF == b[19], line
    r.handle(b)
    print(f"{line[:26]} -> online={st.online} pct={st.percent} chg={st.charging}")
assert app.packet(0x07)[19] == 0x1B  # 0x13+0x07+0x01

out = os.path.join(os.path.dirname(__file__), "selftest_icons.png")
sheet = app.Image.new("RGBA", (64 * 6 + 50, 64), (40, 40, 40, 255))
cases = [(98, False, True), (100, True, True), (18, False, True), (7, False, True), (55, False, False), (None, False, True)]
for i, (p, c, on) in enumerate(cases):
    st.percent, st.charging, st.online = p, c, on
    sheet.alpha_composite(app.make_icon(st), (i * 74, 0))
    print(app.tooltip(st).replace("\n", " | "))
sheet.save(out); print("preview:", out)
