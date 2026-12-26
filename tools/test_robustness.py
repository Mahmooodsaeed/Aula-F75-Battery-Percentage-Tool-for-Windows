"""Damaged files, bad frames, failed writes, a second copy, theme changes. No hardware needed; the files
are temporary, and the registry is never touched."""
import json, os, subprocess, sys, tempfile
from datetime import datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import aula_battery_tray as app


def fresh(state=None, history=None):
    tmp = tempfile.mkdtemp()
    app.STATE_FILE, app.HISTORY_FILE = os.path.join(tmp, "state.json"), os.path.join(tmp, "history.csv")
    for path, content in ((app.STATE_FILE, state), (app.HISTORY_FILE, history)):
        if content is not None:
            with open(path, "wb") as f:
                f.write(content if isinstance(content, bytes) else content.encode())
    return app.State()


def frame(cmd, *data):
    p = [0x13, cmd, 1, 0, len(data), *data] + [0] * (14 - len(data))
    return p + [sum(p) & 0xFF]


# --- damaged state.json: never crashes, and one bad field doesn't lose the others
for s in ("", "null", "[]", '"hello"', "123", "{", b"\xff\xfe\x00", b"\0" * 107):
    assert fresh(s).percent is None, s
for bad in ('"80"', "999", "0", "-5", "true", "80.5", "null", "[]"):
    st = fresh('{"percent": %s, "updated": "2026-12-01T10:00:00"}' % bad)
    assert st.percent is None and st.updated == datetime(2026, 12, 1, 10), bad
for bad in ("1234567890", '"garbage"', "null", "{}"):
    st = fresh('{"percent": 80, "charging": true, "updated": %s}' % bad)
    assert (st.percent, st.charging, st.updated) == (80, True, None), bad

# --- damaged history.csv: bad rows are skipped, good ones kept
st = fresh(None, b"time,percent,charging\n2026-12-01T10:00:00,90,0\n\xff\xfe,1,0\nnonsense\n"
                 b"2026-12-01T17:00:00,999,0\n2026-12-01T17:30:00,0,0\n2026-12-02T10:00:00,85,0\n" + b"\0" * 40)
assert [p for _, p, _ in st.history] == [90, 85], st.history
st = fresh(None, "time,percent,charging\n2026-12-01T10:00:00+00:00,90,0\n2026-12-03T10:00:00,80,0\n")
assert len(st.history) == 2 and st.rate                        # mixed time zones can be compared

# --- state.json is replaced in one step and leaves no temporary file; a failed save says so
st = fresh(); st.percent, st.updated = 77, datetime(2026, 12, 1)
assert st.save() and json.load(open(app.STATE_FILE))["percent"] == 77
assert os.listdir(os.path.dirname(app.STATE_FILE)) == ["state.json"]
real_replace = app.os.replace
def fail(*_): raise PermissionError("in use")
app.os.replace = fail
st.percent = 50; assert not st.save()
app.os.replace = real_replace
assert json.load(open(app.STATE_FILE))["percent"] == 77        # the old file is still intact
assert os.listdir(os.path.dirname(app.STATE_FILE)) == ["state.json"]

# --- history.csv locked (open in Excel): rows wait and are written once it's free, in order
st = fresh(); t = datetime(2026, 12, 1); st.record(90, False, t)
lock = subprocess.Popen(["powershell", "-NoProfile", "-Command",
                         f"$f=[IO.File]::Open('{app.HISTORY_FILE}','Open','ReadWrite','Read');"
                         "[Console]::Out.WriteLine('locked');[Console]::In.ReadLine();$f.Close()"],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
assert lock.stdout.readline().strip() == "locked"
st.record(89, False, t + timedelta(hours=1)); st.record(88, False, t + timedelta(hours=2))
assert len(st.unsaved) == 2
lock.communicate("\n")
st.record(88, False, t + timedelta(hours=3))                    # same reading again: still flushes the queue
assert not st.unsaved and [p for _, p, _ in app.load_history()] == [90, 89, 88]

# --- a recharge the app never saw starts a new run
def drain(start, first, n, per_step_h=4):
    return [(start + timedelta(hours=per_step_h * i), first - i, False) for i in range(n)]
rate = app.discharge_rate(drain(t, 30, 6) + drain(t + timedelta(hours=30), 100, 6))
assert rate and abs(rate - 0.25) < 0.001, rate
wobble = drain(t, 90, 6); wobble.insert(3, (t + timedelta(hours=9), 90, False))   # a small bounce doesn't
assert app.discharge_rate(wobble), wobble

# --- first run: only with no files at all, so a lost state.json can't turn autostart back on
fresh(); assert app.first_run()
fresh(None, "time,percent,charging\n"); assert not app.first_run()
fresh("garbage"); assert not app.first_run()

# --- frames: wrong checksum, short or foreign ones are ignored; MCHOSE's zero checksum is accepted
def shown(f):
    st = fresh(); app.Reader(st, lambda kw: None).handle(f); return st.percent
good = frame(0x4A, 55, 1)
assert shown(good) == 55
assert shown(good[:19] + [good[19] ^ 0xFF]) is None
assert shown(good[:8]) is None and shown([]) is None and shown([0x14] + good[1:]) is None
assert shown(good[:19] + [0]) == 55                            # MCHOSE battery reply
push = frame(0x0A, 5, 55, 1, 0)
assert shown(push) == 55 and shown(push[:19] + [0]) is None    # but only that reply

# --- an old last reading doesn't stick while charging (keyboard was used on Bluetooth meanwhile)
st = fresh(); r = app.Reader(st, lambda kw: None)
r.handle(frame(0x4A, 90, 1)); r.handle(frame(0x4A, 35, 0x10)); assert (st.percent, st.charging) == (35, True)
r.handle(frame(0x4A, 60, 0x10)); assert st.percent == 60

# --- a failed write reopens the receiver; a failed redraw doesn't stop the battery reading
class Dev:
    def __init__(self, write_result): self.write_result, self.closed = write_result, False
    def write(self, p): return self.write_result
    def read(self, n, ms): return frame(0x4A, 42, 1)
    def close(self): self.closed = True
def draw_fails(kw): raise OSError("disk full")
st = fresh(); r = app.Reader(st, draw_fails); devs = [Dev(-1), Dev(20)]; opened = []
def open_next():
    if len(opened) == 2:
        r.stop.set(); return None
    opened.append(devs[len(opened)]); return opened[-1]
def read_once(n, ms): r.stop.set(); return frame(0x4A, 42, 1)
devs[1].read = read_once; r.open = open_next; r.stop.wait = lambda s: None
r.run()
assert len(opened) == 2 and devs[0].closed and st.percent == 42, (len(opened), devs[0].closed, st.percent)

# --- light/dark taskbar switch redraws once
draws = []; real_light = app.light_taskbar
app.light_taskbar = lambda: False
r = app.Reader(fresh(), draws.append); r.check_theme(); assert not draws
app.light_taskbar = lambda: True; r.check_theme(); r.check_theme(); assert len(draws) == 1
app.light_taskbar = real_light

# --- only one copy runs, and closing it lets the next one start
name = "Local\\AulaF75BatteryTest"
first = app.claim_single_instance(name); assert first
assert app.claim_single_instance(name) is None
probe = ("import sys; sys.path.insert(0, sys.argv[1]); import aula_battery_tray as a; "
         "print(bool(a.claim_single_instance(sys.argv[2])))")
def other_copy():
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    return subprocess.run([sys.executable, "-c", probe, root, name], capture_output=True, text=True).stdout.strip()
assert other_copy() == "False"
import ctypes
ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(first))
assert other_copy() == "True"
print("OK")
