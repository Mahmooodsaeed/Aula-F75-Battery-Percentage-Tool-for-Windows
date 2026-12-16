"""Poll battery (cmd 0x4A) every N seconds and log whether the keyboard answers, to see sleep behaviour."""
import hid, sys, time
secs, every = float(sys.argv[1]), float(sys.argv[2])
log = open(sys.argv[3], "a", encoding="utf-8")
dev = next(d for d in hid.enumerate(0x3554, 0xFA09) if d["usage_page"] == 0xFF02)
h = hid.device(); h.open_path(dev["path"])

def ask(cmd, wait=1.5):
    p = [0] * 20; p[0], p[1], p[2] = 0x13, cmd, 1; p[19] = sum(p[:19]) & 0xFF
    h.write(p); t0 = time.time()
    while time.time() - t0 < wait:
        r = h.read(64, 100)
        if r and r[1] & 0x7F == cmd:
            return bytes(r), time.time() - t0
        if r and r[1] == 0x0A:
            out(f"push {bytes(r).hex(' ')}")
    return None, wait

def out(s):
    line = f"{time.strftime('%X')} {s}"; print(line, flush=True); log.write(line + "\n"); log.flush()

end = time.time() + secs
while time.time() < end:
    on, _ = ask(0x07)
    r, dt = ask(0x4A)
    online = on[5] if on else "?"
    out(f"online={online} battery=" + (f"{r[5]}% flags={r[6]:#04x} ({dt*1000:.0f} ms)" if r else "no answer"))
    time.sleep(every)
