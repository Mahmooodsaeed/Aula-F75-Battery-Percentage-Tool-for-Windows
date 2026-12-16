"""Isolate when cmd 0x4A answers: alone, right after cmd 0x07, and with a pause after 0x07."""
import hid, time
dev = next(d for d in hid.enumerate(0x3554, 0xFA09) if d["usage_page"] == 0xFF02)
h = hid.device(); h.open_path(dev["path"])

def ask(cmd, wait=2.0):
    p = [0] * 20; p[0], p[1], p[2] = 0x13, cmd, 1; p[19] = sum(p[:19]) & 0xFF
    h.write(p); t0 = time.time()
    while time.time() - t0 < wait:
        r = h.read(64, 50)
        if r and r[1] & 0x7F == cmd:
            return f"{bytes(r[:8]).hex(' ')} ({(time.time()-t0)*1000:.0f} ms)"
    return "no answer"

for i in range(4):
    print("4A alone        :", ask(0x4A)); time.sleep(1.5)
for i in range(3):
    print("07 then 4A      :", ask(0x07), "|", ask(0x4A)); time.sleep(1.5)
for i in range(3):
    a = ask(0x07); time.sleep(0.3)
    print("07, 300ms, 4A   :", a, "|", ask(0x4A)); time.sleep(1.5)
