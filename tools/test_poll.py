"""Check battery polling (resends, retries, back-off), the charging rule and reply handling, with a fake
device and clock. No hardware needed."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import aula_battery_tray as app

clock = [1000.0]
app.time.monotonic = lambda: clock[0]


class Dev:
    def __init__(self): self.sent = []
    def write(self, p): self.sent.append(p[1]); return len(p)


def fresh(history=()):
    tmp = tempfile.mkdtemp()
    app.STATE_FILE, app.HISTORY_FILE = os.path.join(tmp, "s.json"), os.path.join(tmp, "h.csv")
    st = app.State(); st.dongle = True
    for row in history:
        st.record(*row)
    return st, app.Reader(st, lambda kw: None), Dev()


def reply(r, cmd, *data):
    p = [0x13, cmd, 1, 0, len(data), *data] + [0] * (14 - len(data)); p.append(sum(p) & 0xFF); r.handle(p)


def tick(r, d, secs, step=0.5):
    """Advance the fake clock, polling every `step` seconds like the read loop does."""
    end = clock[0] + secs
    while clock[0] < end:
        clock[0] = min(clock[0] + step, end); r.poll(d)


# --- normal schedule
st, r, d = fresh()
r.poll(d); assert d.sent == [0x07], d.sent                    # offline: only the online check
reply(r, 0x07, 1); assert st.online                            # comes online -> battery asked within ~1 s
tick(r, d, 1.1); assert d.sent == [0x07, 0x4A], d.sent
reply(r, 0x4A, 0x61, 0x01); assert (st.percent, st.charging) == (97, False)
assert r.ever_answered
n = len(d.sent); tick(r, d, 60); assert d.sent[n:] == [0x07], d.sent[n:]    # online check each minute
tick(r, d, 240); assert d.sent[-1] == 0x4A                     # battery again after 5 minutes

# --- quick resends while unanswered: every 1.3 s until 4 s, then a retry 30 s later
n = len(d.sent); tick(r, d, 4.5)
assert d.sent[n:].count(0x4A) == 2, d.sent[n:]                 # first sent above; resent at ~1.5 and ~3.0 s
n = len(d.sent); tick(r, d, 29); assert 0x4A not in d.sent[n:]
tick(r, d, 2); assert d.sent[-1] == 0x4A

# --- charging: the level is shown as the keyboard reports it, with the charging mark
reply(r, 0x4A, 0x62, 0x10); assert (st.percent, st.charging) == (98, True), (st.percent, st.charging)
reply(r, 0x0A, 0x05, 0x64, 0x10); assert (st.percent, st.charging) == (100, True)
reply(r, 0x0A, 0x05, 0x63, 0x01); assert (st.percent, st.charging) == (99, False)   # unplugged: real level
reply(r, 0x4A, 0x00, 0x01); assert st.percent == 99            # 0 is not a real reading
print("history:", [(p, c) for _, p, c in st.history])

# --- asleep: no battery requests; wake -> asked again right away
reply(r, 0x0A, 0x02, 0x00); assert not st.online
n = len(d.sent); tick(r, d, 400); assert 0x4A not in d.sent[n:], d.sent[n:]
reply(r, 0x0A, 0x02, 0x01); tick(r, d, 1.1); assert d.sent[-1] == 0x4A

# --- "Refresh now" asks at once
reply(r, 0x4A, 0x63, 0x01); n = len(d.sent)
r.request_refresh(); r.poll(d); assert d.sent[n:] == [0x07, 0x4A], d.sent[n:]

# --- a pushed reading settles a pending request (no resend), but doesn't count as answering requests
st, r, d = fresh(); reply(r, 0x07, 1); tick(r, d, 1.1); assert d.sent[-1] == 0x4A
n = len(d.sent); reply(r, 0x0A, 0x05, 80, 0x01); tick(r, d, 5)
assert st.percent == 80 and 0x4A not in d.sent[n:] and not r.ever_answered, (d.sent[n:], r.ever_answered)

# --- a keyboard that never answers is backed off: 5, 10, 20, 40, 60, 60 minutes
st, r, d = fresh(); reply(r, 0x07, 1)
def gaps_between_requests(minutes):
    times, last = [], None
    end = clock[0] + minutes * 60
    while clock[0] < end:
        n = len(d.sent); tick(r, d, 5, step=0.5)
        if 0x4A in d.sent[n:]:
            if last is None or clock[0] - last > 10:          # a new request (not a 1.3 s resend)
                times.append(clock[0])
            last = clock[0]
    return [round((b - a) / 60) for a, b in zip(times, times[1:])]
gaps = gaps_between_requests(260)
print("never-answering keyboard, minutes between requests:", gaps)
big = [g for g in gaps if g >= 5]
assert big[:6] == [5, 10, 20, 40, 60, 60], gaps
reply(r, 0x4A, 0x50, 0x01); assert (r.misses, r.backoffs, r.ever_answered) == (0, 0, True)  # an answer resets

# --- an F75 with readings from earlier runs is never backed off
from datetime import datetime
st, r, d = fresh([(90, False, datetime(2026, 12, 1))]); reply(r, 0x07, 1)
assert r.ever_answered
gaps = gaps_between_requests(30)
assert max(gaps) <= 1, gaps                                    # keeps retrying every ~30 s
print("OK")
