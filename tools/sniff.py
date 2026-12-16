import hid, time, sys
devs = {d["usage_page"]: d for d in hid.enumerate(0x3554, 0xFA09)}
f = hid.device(); f.open_path(devs[0xFF04]["path"])
try:
    print("feat6:", bytes(f.get_feature_report(6, 8)).hex(" "))
except Exception as e:
    print("feat6 err", e)
v = hid.device(); v.open_path(devs[0xFF02]["path"]); v.set_nonblocking(True)
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 20
end = time.time() + secs
while time.time() < end:
    r = v.read(64)
    if r:
        print(f"{time.strftime('%X')} ff02:", bytes(r).hex(" "))
    time.sleep(0.01)
print("done")
