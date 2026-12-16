import os, sys, tempfile
from datetime import datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import aula_battery_tray as app

tmp = tempfile.mkdtemp()
app.STATE_FILE = os.path.join(tmp, "state.json")
app.HISTORY_FILE = os.path.join(tmp, "history.csv")

t0 = datetime(2026, 12, 1, 9, 0)
st = app.State()
assert st.history == [] and st.rate is None

# charging up, then unplugged at 100%
st.record(80, True, t0)
st.record(100, True, t0 + timedelta(hours=2))
st.record(100, False, t0 + timedelta(hours=3))
st.record(100, False, t0 + timedelta(hours=4))          # duplicate (wake) -> ignored
assert len(st.history) == 3, st.history

# drain 1% every 5 h (0.2 %/h); not enough data until >= 3% and >= 6 h
for i in range(1, 3):
    st.record(100 - i, False, t0 + timedelta(hours=3 + 5 * i))
st.percent, st.charging, st.online, st.dongle, st.updated = 98, False, True, True, st.history[-1][0]
print("after 2%:", app.status_lines(st))
assert st.rate is None

for i in range(3, 13):
    st.record(100 - i, False, t0 + timedelta(hours=3 + 5 * i))
st.percent = 88
print(f"rate={st.rate:.3f} %/h ->", app.status_lines(st))
assert abs(st.rate - 0.2) < 0.01
assert app.status_lines(st)[1] == "~18 days left"        # 88 / 0.2 = 440 h

# history file round-trips, header skipped
again = app.load_history()
assert again == st.history, (len(again), len(st.history))

# new short unplugged run after a recharge -> falls back to the previous run's rate
st.record(95, True, t0 + timedelta(days=4))
st.record(100, False, t0 + timedelta(days=4, hours=1))
st.record(99, False, t0 + timedelta(days=4, hours=3))
assert abs(st.rate - 0.2) < 0.01, st.rate

# charging -> no estimate line
st.charging = True
assert len(app.status_lines(st)) == 2, app.status_lines(st)
print("formats:", app.format_left(0.5), "|", app.format_left(30), "|", app.format_left(300))
print("tooltip length:", len(app.tooltip(st)))
print("OK")
