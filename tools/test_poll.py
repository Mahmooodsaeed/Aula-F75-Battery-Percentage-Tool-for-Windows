"""Check the battery polling schedule and the 0x4A reply handling with a fake device and clock."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import aula_battery_tray as app

tmp = tempfile.mkdtemp()
app.STATE_FILE, app.HISTORY_FILE = os.path.join(tmp, "s.json"), os.path.join(tmp, "h.csv")
clock = [1000.0]
app.time.monotonic = lambda: clock[0]

class Dev:
    def __init__(self): self.sent = []
    def write(self, p): self.sent.append(p[1])

st = app.State(); st.dongle = True
r = app.Reader(st, lambda kw: None); d = Dev()

def reply(cmd, *data):
    p = [0x13, cmd, 1, 0, len(data), *data] + [0] * (14 - len(data)); p.append(sum(p) & 0xFF); r.handle(p)

r.poll(d); assert d.sent == [0x07], d.sent                   # offline: only the online check
reply(0x07, 1); assert st.online                               # comes online -> battery asked in 1 s
clock[0] += 1.1; r.poll(d); assert d.sent == [0x07, 0x4A], d.sent
reply(0x4A, 0x61, 0x01); assert (st.percent, st.charging) == (97, False)
clock[0] += 60; r.poll(d); assert d.sent[-1] == 0x07           # online check each minute, no battery yet
clock[0] += 240; r.poll(d); assert d.sent[-1] == 0x4A          # battery again after 5 min
clock[0] += 4; r.poll(d)                                       # unanswered -> retry after 30 s
n = len(d.sent); clock[0] += 31; r.poll(d); assert d.sent[n:] == [0x4A], d.sent[n:]
reply(0x4A, 0x60, 0x11); assert (st.percent, st.charging) == (96, True)
reply(0x0A, 0x02, 0x00); assert not st.online                  # asleep -> no battery queries
n = len(d.sent); clock[0] += 400; r.poll(d); assert 0x4A not in d.sent[n:], d.sent[n:]
reply(0x0A, 0x02, 0x01); clock[0] += 1.1; r.poll(d); assert d.sent[-1] == 0x4A   # woke -> ask right away
print("history:", [(p, c) for _, p, c in st.history])
print("OK")
