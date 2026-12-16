"""Log dongle state changes: feature report 6 (FF04), online cmd 7 (FF02), and unsolicited FF02 input."""
import hid, sys, time, builtins
_log = open(sys.argv[2], "a", encoding="utf-8") if len(sys.argv) > 2 else None
def print(*a, **k):
    builtins.print(*a, flush=True)
    if _log: _log.write(" ".join(map(str, a)) + "\n"); _log.flush()
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 120
devs = {d["usage_page"]: d for d in hid.enumerate(0x3554, 0xFA09)}
f = hid.device(); f.open_path(devs[0xFF04]["path"])
v = hid.device(); v.open_path(devs[0xFF02]["path"])

def cmd(c):
    p = [0] * 20; p[0], p[1], p[2] = 0x13, c, 1; p[19] = sum(p[:19]) & 0xFF
    v.write(p)
    end = time.time() + 1
    while time.time() < end:
        r = v.read(20, 100)
        if not r: continue
        if r[1] & 0x7F == c: return bytes(r)
        print(time.strftime("%X"), "unsolicited:", bytes(r).hex(" "), flush=True)

last = None
end = time.time() + secs
while time.time() < end:
    try:
        feat = bytes(f.get_feature_report(6, 8)).hex(" ")
    except Exception as e:
        feat = f"err {e}"
    on = cmd(7)
    state = (feat, on.hex(" ") if on else None)
    if state != last:
        print(time.strftime("%X"), "feat6:", state[0], "| online:", state[1], flush=True)
        last = state
    r = v.read(20, 400)
    while r:
        print(time.strftime("%X"), "unsolicited:", bytes(r).hex(" "), flush=True)
        r = v.read(20, 10)
print("done", flush=True)
