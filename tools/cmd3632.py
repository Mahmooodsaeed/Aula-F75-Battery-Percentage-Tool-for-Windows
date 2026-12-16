"""Send read commands to the AULA 2.4G dongle (3554:FA09) using the OemDrv 'SendCMD_3632' framing."""
import hid, sys, time

def open_dev():
    for d in hid.enumerate(0x3554, 0xFA09):
        if d["usage_page"] == 0xFF02:
            h = hid.device(); h.open_path(d["path"]); return h
    raise SystemExit("dongle not found")

def send(h, cmd, timeout_ms=1000):
    pkt = [0] * 20
    pkt[0], pkt[1], pkt[2] = 0x13, cmd, 0x01
    pkt[19] = sum(pkt[:19]) & 0xFF
    h.write(pkt)
    end = time.time() + timeout_ms / 1000
    while time.time() < end:
        r = h.read(20, 100)
        if not r: continue
        print(f"   rx: {bytes(r).hex(' ')}")
        if r[0] == 0x13 and (r[1] & 0x7F) == cmd:
            return r
    return None

h = open_dev()
for c in [int(x, 0) for x in sys.argv[1:]] or [5, 7, 9]:
    print(f"cmd {c:#04x}:")
    r = send(h, c)
    if r:
        n = r[4] & 0x0F
        print(f"   err={bool(r[1] & 0x80)} pkgs={r[2] & 0x7F} idx={r[3]} len={n} data={list(r[5:5+n])}")
    else:
        print("   no reply")
