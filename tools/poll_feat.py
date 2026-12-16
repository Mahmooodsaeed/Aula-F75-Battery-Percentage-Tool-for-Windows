import hid, time
devs = {d["usage_page"]: d for d in hid.enumerate(0x3554, 0xFA09)}
f = hid.device(); f.open_path(devs[0xFF04]["path"])
for rid in range(0, 8):
    try:
        print(f"feat{rid}:", bytes(f.get_feature_report(rid, 8)).hex(" "))
    except Exception as e:
        print(f"feat{rid} err", e)
for i in range(5):
    print(time.strftime("%X"), bytes(f.get_feature_report(6, 8)).hex(" "))
    time.sleep(1)
