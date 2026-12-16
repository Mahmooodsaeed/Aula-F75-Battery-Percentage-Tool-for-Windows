# REFERENCE ONLY - do not run this file.
# An older snapshot of the app that drew the tray icon as a battery pill (green/white/amber, red fill when
# low, terminal nub, rendered at the exact tray pixel size). It predates the battery polling fix, and
# running it would point "Start with Windows" at this copy. To bring the battery look back, port
# icon_style(), make_icon(), load_font(), tray_icon_size() and TrayIcon into ../aula_battery_tray.py.
"""
AULA F75 battery tray icon (2.4 GHz dongle, USB 3554:FA09).

How it works (reverse-engineered from AULA's OemDrv.exe and the dongle's traffic):
  * The dongle's vendor HID collection (usage page 0xFF02) carries 20-byte reports, id 0x13:
        [0x13, cmd, packets, index, len, data[0..13], checksum]   checksum = sum(bytes 0..18) & 0xFF
  * The dongle pushes cmd 0x0A status messages; data[0] is the kind:
        02 xx      -> keyboard link: 01 connected, 00 disconnected/asleep
        05 pp ff   -> battery: pp = percent (0-100), ff bit 0x10 = charging cable plugged in
  * Request cmd 0x07 returns data[0] = 1 if the keyboard is online.
The keyboard sends its battery when it (re)connects and when the level/charging state changes,
so the app listens continuously and remembers the last reading in state.json.
Every change is logged to history.csv; the drain rate from it gives the "time left" estimate.
"""
import csv, ctypes, json, os, sys, tempfile, threading, time, winreg
from datetime import datetime

import hid
import pystray
from PIL import Image, ImageDraw, ImageFont

APP_NAME = "AulaF75Battery"
VID, PID, USAGE_PAGE = 0x3554, 0xFA09, 0xFF02
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AMBER, LOW, CRITICAL = 50, 20, 10   # icon turns amber / red; notifications at LOW and CRITICAL

BASE_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "state.json")
HISTORY_FILE = os.path.join(BASE_DIR, "history.csv")
MIN_DROP, MIN_HOURS = 3, 6   # need this much discharge data before estimating time left


# ---------------------------------------------------------------- battery history
def load_history():
    rows = []
    try:
        with open(HISTORY_FILE, newline="", encoding="utf-8") as f:
            for r in csv.reader(f):
                try:
                    rows.append((datetime.fromisoformat(r[0]), int(r[1]), r[2] == "1"))
                except (ValueError, IndexError):
                    pass   # header or damaged line
    except OSError:
        pass
    return rows


def append_history(row):
    new = not os.path.exists(HISTORY_FILE)
    with open(HISTORY_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "percent", "charging"])
        w.writerow([row[0].isoformat(timespec="seconds"), row[1], int(row[2])])


def discharge_rate(history):
    """Drain in %/hour, from the most recent off-charger run with enough data; None if there isn't one yet.
    Uses a least-squares fit over wall-clock time, so sleep and switched-off periods count as they really do."""
    runs, cur = [], []
    for t, p, charging in history:
        if charging:
            if cur:
                runs.append(cur)
            cur = []
        else:
            cur.append((t, p))
    if cur:
        runs.append(cur)
    for run in reversed(runs):
        hours = (run[-1][0] - run[0][0]).total_seconds() / 3600
        drop = max(p for _, p in run) - run[-1][1]
        if len(run) < 2 or hours < MIN_HOURS or drop < MIN_DROP:
            continue
        xs = [(t - run[0][0]).total_seconds() / 3600 for t, _ in run]
        ys = [p for _, p in run]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        den = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else 0
        if slope < 0:
            return -slope
    return None


def format_left(hours):
    if hours >= 48:
        return f"~{round(hours / 24)} days left"
    if hours >= 1:
        return f"~{round(hours)} h left"
    return "under 1 h left"


# ---------------------------------------------------------------- state
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.percent = None       # last known battery %
        self.charging = False
        self.updated = None       # datetime of last battery message
        self.online = False       # keyboard currently linked to dongle
        self.dongle = False       # dongle plugged in
        self.autostart_init = False
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                d = json.load(f)
            self.percent = d.get("percent")
            self.charging = bool(d.get("charging"))
            self.updated = datetime.fromisoformat(d["updated"]) if d.get("updated") else None
            self.autostart_init = bool(d.get("autostart_init"))
        except (OSError, ValueError, KeyError):
            pass
        self.history = load_history()
        if not self.history and self.percent is not None and self.updated:
            self.record(self.percent, self.charging, self.updated)   # seed with the last saved reading
        self.rate = discharge_rate(self.history)

    def record(self, percent, charging, when):
        """Log a battery reading if it differs from the previous one (the keyboard repeats it on every wake)."""
        last = self.history[-1] if self.history else None
        if last and last[1] == percent and last[2] == charging:
            return
        row = (when, percent, charging)
        self.history.append(row)
        try:
            append_history(row)
        except OSError:
            pass
        self.rate = discharge_rate(self.history)

    def save(self):
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump({"percent": self.percent, "charging": self.charging,
                           "updated": self.updated.isoformat(timespec="seconds") if self.updated else None,
                           "autostart_init": self.autostart_init}, f, indent=2)
        except OSError:
            pass


# ---------------------------------------------------------------- icon drawing
def light_taskbar():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False


FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
FONT_WIDTHS = ("Bold", "Bold SemiCondensed", "Bold Condensed")   # Bahnschrift named instances


def load_font(size, width="Bold"):
    try:                                              # Bahnschrift (Windows 10+): clean digits, condensed widths
        f = ImageFont.truetype(os.path.join(FONT_DIR, "bahnschrift.ttf"), size)
        f.set_variation_by_name(width)
        return f
    except (OSError, ValueError):
        pass
    for name in ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(os.path.join(FONT_DIR, name), size)
        except OSError:
            continue
    return ImageFont.load_default()


GREEN, WHITE, YELLOW = (52, 199, 89), (255, 255, 255), (255, 204, 0)
RED, GRAY, INK = (255, 30, 30), (152, 152, 152), (51, 51, 51)
BOLT = [(0.66, 0.0), (0.06, 0.58), (0.44, 0.58), (0.34, 1.0), (0.94, 0.40), (0.56, 0.40)]


def icon_style(st: State, light: bool):
    """-> (body colour, text colour, red level fill fraction or None, show bolt)."""
    p = st.percent
    if p is None:
        return GRAY, WHITE, None, False
    if st.charging:
        return GREEN, WHITE, None, True
    if p <= LOW:
        return GRAY, WHITE, p / 100, False
    if p <= AMBER:
        return YELLOW, INK, None, False
    return ((70, 70, 70), WHITE, None, False) if light else (WHITE, INK, None, False)


def make_icon(st: State, light=None, size=64):
    """Battery pill: body + nub, percentage inside, bolt when charging, faded when the keyboard is off/asleep."""
    light = light_taskbar() if light is None else light
    body, ink, level, bolt = icon_style(st, light)

    # Layout in whole target pixels, so edges stay crisp at 16-24 px; then draw SS times larger and downscale.
    N = size
    nub_w, gap = max(2, round(N * 0.09)), max(1, round(N * 0.04))
    bh = round(N * 0.62)
    bh += (N - bh) % 2                                # keep the body vertically centred on the pixel grid
    nh = max(4, round(bh * 0.46))
    nh += (N - nh) % 2
    bw = N - nub_w - gap
    SS = 8 if N <= 32 else 4
    S = N * SS
    x0, y0 = 0, (N - bh) // 2 * SS
    bw, bh, nub_w, gap, nh = bw * SS, bh * SS, nub_w * SS, gap * SS, nh * SS
    radius = round(bh * 0.26)

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((x0, y0, x0 + bw - 1, y0 + bh - 1), radius=radius, fill=255)
    fill = Image.new("RGBA", (S, S), body + (255,))
    if level is not None:                             # low battery: red portion = remaining charge
        red_w = max(round(bw * level / SS) * SS, radius)
        ImageDraw.Draw(fill).rectangle((x0, y0, x0 + red_w - 1, y0 + bh), fill=RED + (255,))
    img.paste(fill, (0, 0), mask)

    d = ImageDraw.Draw(img)                           # terminal nub: separate, rounded on the outer side
    d.rounded_rectangle((bw + gap, (S - nh) // 2, S - 1, (S + nh) // 2 - 1), radius=round(nub_w * 0.6),
                        fill=body + (255,), corners=(False, True, True, False))

    text = "?" if st.percent is None else str(st.percent)
    pad = round(bh * 0.06)
    bolt_w = round(bh * 0.32) if bolt else 0
    avail_w, avail_h = bw - 2 * pad - bolt_w, bh * 0.80
    best = None
    for width in FONT_WIDTHS:                         # pick the width (normal..condensed) giving the biggest digits
        fs = int(bh * 1.3)
        while True:
            font = load_font(fs, width)
            bx = d.textbbox((0, 0), text, font=font)
            tw, th = bx[2] - bx[0], bx[3] - bx[1]
            if (tw <= avail_w and th <= avail_h) or fs < 8:
                break
            fs -= SS
        if best is None or th > best[3] + SS:
            best = (font, bx, tw, th)
    font, bx, tw, th = best
    total = tw + (bolt_w + pad // 2 if bolt else 0)
    tx = x0 + (bw - total) / 2
    ty = round((y0 + (bh - th) / 2) / SS) * SS        # snap the digits' top edge to a whole pixel
    d.text((tx - bx[0], ty - bx[1]), text, font=font, fill=ink)
    if bolt:
        bx0, by0, bh2 = tx + tw + pad // 2, y0 + (bh - th * 1.05) / 2, th * 1.05
        d.polygon([(bx0 + u * bolt_w, by0 + v * bh2) for u, v in BOLT], fill=ink)

    img = img.resize((size, size), Image.LANCZOS)
    if st.percent is not None and (not st.online or not st.dongle):
        img.putalpha(img.getchannel("A").point(lambda a: a * 45 // 100))   # stale reading: fade it
    return img


def status_lines(st: State):
    if not st.dongle:
        lines = ["AULA F75: dongle not found"]
    elif st.percent is None:
        lines = ["AULA F75: waiting for battery report" + ("" if st.online else " (keyboard off/asleep)")]
    else:
        head = f"AULA F75: {st.percent}%" + (" - charging" if st.charging else "")
        if not st.online:
            head += " (keyboard off/asleep)"
        lines = [head]
        if not st.charging:
            lines.append(format_left(st.percent / st.rate) if st.rate else "Time left: still learning your usage")
    if st.updated:
        lines.append(f"Updated {st.updated.strftime('%d %b %H:%M')}")
    return lines


def tooltip(st: State):
    return "\n".join(status_lines(st))[:127]


# ---------------------------------------------------------------- autostart
def launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw if os.path.exists(pyw) else sys.executable}" "{os.path.abspath(__file__)}"'


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass


# ---------------------------------------------------------------- dongle reader
def packet(cmd):
    p = [0] * 20
    p[0], p[1], p[2] = 0x13, cmd, 0x01
    p[19] = sum(p[:19]) & 0xFF
    return p


class Reader(threading.Thread):
    def __init__(self, st: State, on_change):
        super().__init__(daemon=True)
        self.st, self.on_change = st, on_change
        self.stop = threading.Event()

    def open(self):
        for d in hid.enumerate(VID, PID):
            if d["usage_page"] == USAGE_PAGE:
                h = hid.device()
                h.open_path(d["path"])
                return h
        return None

    def run(self):
        while not self.stop.is_set():
            dev = None
            try:
                dev = self.open()
                if not dev:
                    self.update(dongle=False, online=False)
                    self.stop.wait(5)
                    continue
                self.update(dongle=True)
                dev.write(packet(0x07))            # ask whether the keyboard is online
                while not self.stop.is_set():
                    r = dev.read(20, 1000)
                    if r:
                        self.handle(r)
            except (OSError, IOError, ValueError):
                self.update(dongle=False, online=False)
                self.stop.wait(3)
            finally:
                if dev:
                    try:
                        dev.close()
                    except Exception:
                        pass

    def handle(self, r):
        if len(r) < 8 or r[0] != 0x13:
            return
        cmd, n, data = r[1] & 0x7F, r[4] & 0x0F, r[5:5 + (r[4] & 0x0F)]
        if cmd == 0x07 and n >= 1:
            self.update(online=data[0] == 1)
        elif cmd == 0x0A and n >= 2:
            kind = data[0]
            if kind == 0x02:
                self.update(online=data[1] == 1)
            elif kind == 0x05 and n >= 3 and 0 <= data[1] <= 100:
                self.update(online=True, percent=data[1], charging=bool(data[2] & 0x10),
                            updated=datetime.now())

    def update(self, **kw):
        with self.st.lock:
            changed = any(getattr(self.st, k) != v for k, v in kw.items() if k != "updated")
            for k, v in kw.items():
                setattr(self.st, k, v)
            if "percent" in kw:
                self.st.record(kw["percent"], kw["charging"], kw["updated"])
                self.st.save()
        if changed or "percent" in kw:
            self.on_change(kw)


# ---------------------------------------------------------------- tray app
def tray_icon_size():
    """Pixel size Windows uses for tray icons right now (16 at 100% scaling, 20 at 125%, 24 at 150%...)."""
    try:
        u = ctypes.windll.user32
        return u.GetSystemMetricsForDpi(49, u.GetDpiForSystem())       # SM_CXSMICON
    except (AttributeError, OSError):
        return 16


class TrayIcon(pystray.Icon):
    """pystray hands Windows a 32 px icon that the shell then shrinks (blurry). Instead, draw the icon at
    the exact tray size and load it at that size, so the battery's edges and nub land on whole pixels."""

    def __init__(self, *args, render=None, **kwargs):
        self._render = render
        super().__init__(*args, **kwargs)

    def _assert_icon_handle(self):
        if self._icon_handle or self._render is None:
            return super()._assert_icon_handle()
        from pystray._util import win32
        size = tray_icon_size()
        fd, path = tempfile.mkstemp(suffix=".ico")
        os.close(fd)
        try:
            self._render(size).save(path, format="ICO", sizes=[(size, size)])
            self._icon_handle = win32.LoadImage(None, path, win32.IMAGE_ICON, size, size, win32.LR_LOADFROMFILE)
        finally:
            os.remove(path)


def main():
    try:                                              # per-monitor DPI aware: real tray size, crisp menu
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass
    st = State()
    if not st.autostart_init:                      # turn on "Start with Windows" once, on first run
        try:
            set_autostart(True)
        except OSError:
            pass
        st.autostart_init = True
        st.save()

    warned = {"low": False, "critical": False}
    icon = TrayIcon(APP_NAME, make_icon(st), tooltip(st), render=lambda size: make_icon(st, size=size))

    def refresh(kw=None):
        icon.icon = make_icon(st)
        icon.title = tooltip(st)
        icon.update_menu()
        p = st.percent
        if kw and "percent" in kw and p is not None and not st.charging:
            if p <= CRITICAL and not warned["critical"]:
                warned["critical"] = warned["low"] = True
                icon.notify(f"Keyboard battery is at {p}%. Plug it in soon.", "AULA F75 battery critical")
            elif p <= LOW and not warned["low"]:
                warned["low"] = True
                icon.notify(f"Keyboard battery is at {p}%.", "AULA F75 battery low")
        if p is not None and (st.charging or p > LOW + 5):
            warned["low"] = warned["critical"] = False

    def toggle_autostart(_icon, _item):
        set_autostart(not autostart_enabled())
        icon.update_menu()

    def quit_app(_icon, _item):
        reader.stop.set()
        icon.stop()

    def status_item(i):
        return pystray.MenuItem(lambda _: (status_lines(st) + [""] * 3)[i], None, enabled=False,
                                visible=lambda _: len(status_lines(st)) > i)

    def open_history(_icon, _item):
        if os.path.exists(HISTORY_FILE):
            os.startfile(HISTORY_FILE)

    icon.menu = pystray.Menu(
        status_item(0), status_item(1), status_item(2),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Open battery history", open_history,
                         enabled=lambda _: os.path.exists(HISTORY_FILE)),
        pystray.MenuItem("Start with Windows", toggle_autostart, checked=lambda _: autostart_enabled()),
        pystray.MenuItem("Quit", quit_app),
    )

    reader = Reader(st, refresh)

    def setup(ic):
        ic.visible = True
        reader.start()

    icon.run(setup=setup)


if __name__ == "__main__":
    main()
