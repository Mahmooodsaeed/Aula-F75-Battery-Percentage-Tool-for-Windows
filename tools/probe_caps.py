"""Print HID report sizes/ids for the dongle's vendor collections and sniff input reports."""
import ctypes, ctypes.wintypes as wt, sys, time
import hid

VID, PID = 0x3554, 0xFA09
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
hidd = ctypes.WinDLL("hid")
k32.CreateFileW.restype = wt.HANDLE

class CAPS(ctypes.Structure):
    _fields_ = [("Usage", wt.USHORT), ("UsagePage", wt.USHORT),
                ("InputReportByteLength", wt.USHORT), ("OutputReportByteLength", wt.USHORT),
                ("FeatureReportByteLength", wt.USHORT), ("Reserved", wt.USHORT * 17),
                ("NumberLinkCollectionNodes", wt.USHORT),
                ("NumberInputButtonCaps", wt.USHORT), ("NumberInputValueCaps", wt.USHORT),
                ("NumberInputDataIndices", wt.USHORT),
                ("NumberOutputButtonCaps", wt.USHORT), ("NumberOutputValueCaps", wt.USHORT),
                ("NumberOutputDataIndices", wt.USHORT),
                ("NumberFeatureButtonCaps", wt.USHORT), ("NumberFeatureValueCaps", wt.USHORT),
                ("NumberFeatureDataIndices", wt.USHORT)]

class VALUE_CAPS(ctypes.Structure):
    _fields_ = [("UsagePage", wt.USHORT), ("ReportID", ctypes.c_ubyte), ("IsAlias", ctypes.c_ubyte),
                ("BitField", wt.USHORT), ("LinkCollection", wt.USHORT), ("LinkUsage", wt.USHORT),
                ("LinkUsagePage", wt.USHORT), ("IsRange", ctypes.c_ubyte), ("IsStringRange", ctypes.c_ubyte),
                ("IsDesignatorRange", ctypes.c_ubyte), ("IsAbsolute", ctypes.c_ubyte),
                ("HasNull", ctypes.c_ubyte), ("Reserved", ctypes.c_ubyte), ("BitSize", wt.USHORT),
                ("ReportCount", wt.USHORT), ("Reserved2", wt.USHORT * 5), ("UnitsExp", wt.ULONG),
                ("Units", wt.ULONG), ("LogicalMin", ctypes.c_long), ("LogicalMax", ctypes.c_long),
                ("PhysicalMin", ctypes.c_long), ("PhysicalMax", ctypes.c_long),
                ("UsageMin", wt.USHORT), ("UsageMax", wt.USHORT), ("x", wt.USHORT * 6)]

def caps(path):
    h = k32.CreateFileW(path, 0, 3, None, 3, 0, None)
    pp = ctypes.c_void_p()
    hidd.HidD_GetPreparsedData(h, ctypes.byref(pp))
    c = CAPS(); hidd.HidP_GetCaps(pp, ctypes.byref(c))
    out = [f"in={c.InputReportByteLength} out={c.OutputReportByteLength} feat={c.FeatureReportByteLength}"]
    for kind, n in ((0, c.NumberInputValueCaps), (1, c.NumberOutputValueCaps), (2, c.NumberFeatureValueCaps)):
        if not n: continue
        arr = (VALUE_CAPS * n)(); cnt = wt.USHORT(n)
        hidd.HidP_GetValueCaps(kind, arr, ctypes.byref(cnt), pp)
        for v in arr[:cnt.value]:
            out.append(f"  {'IN OUT FEAT'.split()[kind]} id=0x{v.ReportID:02x} bits={v.BitSize}x{v.ReportCount}")
    hidd.HidD_FreePreparsedData(pp); k32.CloseHandle(h)
    return "\n".join(out)

devs = [d for d in hid.enumerate(VID, PID) if d["usage_page"] >= 0xFF00]
for d in devs:
    print(hex(d["usage_page"]), caps(d["path"].decode()))

secs = float(sys.argv[1]) if len(sys.argv) > 1 else 0
if secs:
    hs = []
    for d in devs:
        h = hid.device(); h.open_path(d["path"]); h.set_nonblocking(True); hs.append((d, h))
    print(f"listening {secs}s ...")
    end = time.time() + secs
    while time.time() < end:
        for d, h in hs:
            r = h.read(64)
            if r: print(hex(d["usage_page"]), bytes(r).hex(" "))
        time.sleep(0.01)
