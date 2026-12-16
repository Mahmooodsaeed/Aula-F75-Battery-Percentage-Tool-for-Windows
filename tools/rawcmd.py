"""Send one 0x13 packet [0x13, cmd, 1, 0, b4, ...] and print every FF02 report for N seconds (except cmd-7 polls)."""
import hid, sys, time
cmd = int(sys.argv[1], 0); b4 = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0
secs = float(sys.argv[3]) if len(sys.argv) > 3 else 3
dev = next(d for d in hid.enumerate(0x3554, 0xFA09) if d["usage_page"] == 0xFF02)
h = hid.device(); h.open_path(dev["path"])
p = [0] * 20; p[0], p[1], p[2], p[4] = 0x13, cmd, 1, b4; p[19] = sum(p[:19]) & 0xFF
t0 = time.time(); h.write(p); print(f"tx {bytes(p).hex(' ')}")
while time.time() - t0 < secs:
    r = h.read(64, 100)
    if r and not (r[1] == 0x07 and r[4] == 1):
        print(f"+{time.time() - t0:5.2f}s rx {bytes(r).hex(' ')}")
