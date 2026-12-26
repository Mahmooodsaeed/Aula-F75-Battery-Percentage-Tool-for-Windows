"""
AULA F75 battery tray icon (2.4 GHz dongle, USB 3554:FA09).

How it works (reverse-engineered from AULA's OemDrv.exe and the dongle's traffic):
  * The dongle's vendor HID collection (usage page 0xFF02) carries 20-byte reports, id 0x13:
        [0x13, cmd, packets, index, len, data[0..13], checksum]   checksum = sum(bytes 0..18) & 0xFF
  * The dongle pushes cmd 0x0A status messages; data[0] is the kind:
        02 xx      -> keyboard link: 01 connected, 00 disconnected/asleep
        05 pp ff   -> battery: pp = percent (0-100), ff bit 0x10 = charging cable plugged in
  * Request cmd 0x07 returns data[0] = 1 if the keyboard is online (answered by the dongle).
  * Request cmd 0x4A (AULA's driver calls it "GetOnBoard") is relayed to the keyboard and returns
        pp ff  -> battery percent and the same flag byte; no answer while the keyboard is off or asleep.
  * Frames with a wrong checksum are ignored, except MCHOSE's battery replies, which carry 0 there.
The keyboard pushes its battery only when it links up (switch on, wired -> 2.4G), not on wake or as it
drains, so the app asks with 0x4A every 5 minutes while the keyboard is awake, and right after it wakes.
The last reading is kept in state.json.
Every change is logged to history.csv; the drain rate from it gives the "time left" estimate.
"""
import csv, ctypes, json, os, subprocess, sys, threading, time, winreg
from datetime import datetime

import hid
import pystray
from PIL import Image, ImageDraw, ImageFont

APP_NAME = "AulaF75Battery"
VID, PID, USAGE_PAGE = 0x3554, 0xFA09, 0xFF02
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
LOW, CRITICAL = 20, 10   # icon turns amber / red, and notifications, at these levels

BASE_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "state.json")
HISTORY_FILE = os.path.join(BASE_DIR, "history.csv")
MIN_DROP, MIN_HOURS = 3, 6   # need this much discharge data before estimating time left
RECHARGE_JUMP = 5            # a rise this big off the charger = recharged where the app couldn't see it
ONLINE_EVERY = 60            # s between "is the keyboard connected?" checks (answered by the dongle)
BATTERY_EVERY = 300          # s between battery queries while the keyboard is awake
BATTERY_RETRY = 30           # s before re-asking when a battery query went unanswered
RESEND_AFTER = 1.3           # s: a dozing keyboard often ignores the first request, so resend...
ANSWER_DEADLINE = 4.0        # ...until this many s after the first one, then count it as missed
# A keyboard that has never answered (another model on this receiver, e.g. Redragon K673) is asked less
# and less often, so the requests don't keep waking it: after 3 misses spanning 5 minutes, wait
# 5, 10, 20, 40 minutes, then hourly. Any answer, or a battery history from earlier runs, cancels this.
BACKOFF_MISSES, BACKOFF_AFTER, BACKOFF_FIRST, BACKOFF_MAX = 3, 300, 300, 3600


# ---------------------------------------------------------------- battery history
def valid_percent(p):
    return isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= 100


def parse_time(text):
    """ISO time -> local time without a zone, so every time in the app can be compared with every other."""
    t = datetime.fromisoformat(text)
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def load_history():
    rows = []
    try:
        with open(HISTORY_FILE, newline="", encoding="utf-8", errors="replace") as f:
            for r in csv.reader(f):
                try:
                    row = (parse_time(r[0]), int(r[1]), r[2] == "1")
                except (ValueError, IndexError, OverflowError, OSError):
                    continue   # header or damaged line
                if valid_percent(row[1]):
                    rows.append(row)
    except (OSError, csv.Error):
        pass
    return rows


def append_history(rows):
    new = not os.path.exists(HISTORY_FILE)
    with open(HISTORY_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "percent", "charging"])
        w.writerows([t.isoformat(timespec="seconds"), p, int(charging)] for t, p, charging in rows)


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
            if cur and p - cur[-1][1] >= RECHARGE_JUMP:   # charged while off, wired or on Bluetooth
                runs.append(cur)
                cur = []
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
        self.unsaved = []         # history rows not written yet (the file is locked, e.g. open in Excel)
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = None
        if isinstance(d, dict):   # check each field on its own, so one bad value doesn't lose the others
            if valid_percent(d.get("percent")):
                self.percent = d["percent"]
            self.charging = d.get("charging") is True
            try:
                self.updated = parse_time(d["updated"])
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                pass
        self.history = load_history()
        if not self.history and self.percent is not None and self.updated:
            self.record(self.percent, self.charging, self.updated)   # seed with the last saved reading
        self.rate = discharge_rate(self.history)

    def record(self, percent, charging, when):
        """Log a battery reading if it differs from the previous one (the keyboard repeats it on every wake)."""
        last = self.history[-1] if self.history else None
        if not last or (last[1], last[2]) != (percent, charging):
            row = (when, percent, charging)
            self.history.append(row)
            self.unsaved.append(row)
            self.rate = discharge_rate(self.history)
        if self.unsaved:          # if the file is locked they stay queued for the next battery reading
            try:
                append_history(self.unsaved)
                self.unsaved = []
            except OSError:
                pass

    def save(self):
        """Write state.json through a temporary file, so a crash or power cut can't leave it half-written.
        Returns whether it was saved."""
        tmp = STATE_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"percent": self.percent, "charging": self.charging,
                           "updated": self.updated.isoformat(timespec="seconds") if self.updated else None,
                           "autostart_init": True}, f, indent=2)   # v1.1.0 and older need this
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, STATE_FILE)
            return True
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return False


# ---------------------------------------------------------------- icon drawing
def light_taskbar():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False


def load_font(size):
    for name in ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name), size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_icon(st: State, light=None):
    S = 64
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    light = light_taskbar() if light is None else light
    if light:   # darker shades: the dark-taskbar colours are too faint on a light one
        fg, grey, green, amber, red = (20, 20, 20), (105, 105, 105), (20, 130, 55), (176, 100, 0), (205, 30, 30)
    else:
        fg, grey, green, amber, red = (245, 245, 245), (145, 145, 145), (60, 200, 90), (245, 170, 30), (235, 50, 50)

    if st.percent is None:
        text, color = "?", grey
    else:
        p = st.percent
        text = str(p)
        if not st.online or not st.dongle:
            color = grey          # stale: keyboard off / asleep
        elif st.charging:
            color = green
        elif p <= CRITICAL:
            color = red
        elif p <= LOW:
            color = amber
        else:
            color = fg

    size = 50 if len(text) <= 2 else 36
    font = load_font(size)
    box = d.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    y_off = 4 if st.charging and st.percent is not None else 0
    d.text(((S - w) / 2 - box[0], (S - h) / 2 - box[1] + y_off), text, font=font, fill=color)

    if st.charging and st.percent is not None:   # small charging bar on top
        d.rounded_rectangle((14, 0, 50, 7), radius=3, fill=green)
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


def first_run():
    """No files from an earlier run. (Going by state.json alone would turn "Start with Windows" back on
    for someone who had unticked it, if that one file was deleted or damaged.)"""
    return not os.path.exists(STATE_FILE) and not os.path.exists(HISTORY_FILE)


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


def valid_frame(r):
    """A complete 0x13 frame with the right checksum. MCHOSE keyboards on this receiver leave the checksum
    of their single-packet battery reply at 0 (documented by BatteryHub), so that one is accepted too."""
    if len(r) < 20 or r[0] != 0x13 or (r[4] & 0x0F) > 14:
        return False
    return r[19] == sum(r[:19]) & 0xFF or (r[19] == 0 and r[1] & 0x7F == 0x4A and r[2] == 1 and r[3] == 0)


class Reader(threading.Thread):
    def __init__(self, st: State, on_change):
        super().__init__(daemon=True)
        self.st, self.on_change = st, on_change
        self.stop = threading.Event()
        self.next_online = self.next_battery = 0.0
        self.battery_asked = self.last_sent = None
        self.ever_answered = bool(st.history)      # an F75 that answered in earlier runs is never backed off
        self.misses, self.first_miss, self.backoffs = 0, 0.0, 0
        self.light = light_taskbar()

    def request_refresh(self):
        """"Refresh now" in the menu: check the connection and ask for the battery straight away."""
        self.next_online = self.next_battery = 0.0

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
            self.check_theme()
            try:
                dev = self.open()
                if not dev:
                    self.update(dongle=False, online=False)
                    self.stop.wait(5)
                    continue
                self.update(dongle=True)
                self.next_online = self.next_battery = 0.0   # ask both straight away
                self.battery_asked = None
                self.misses, self.backoffs = 0, 0              # a replugged receiver starts over
                while not self.stop.is_set():
                    self.poll(dev)
                    self.check_theme()
                    r = dev.read(20, 500)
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

    def check_theme(self):
        """Redraw straight away when Windows switches between a light and a dark taskbar."""
        light = light_taskbar()
        if light != self.light:
            self.light = light
            self.redraw()

    def redraw(self, kw=None):
        try:
            self.on_change(kw)
        except OSError:
            pass   # couldn't draw the icon (e.g. disk full): keep reading the battery, draw next time

    @staticmethod
    def send(dev, cmd):
        if dev.write(packet(cmd)) <= 0:            # hidapi reports a failed write by returning -1
            raise OSError(f"HID write failed (cmd 0x{cmd:02X})")   # run() reopens the receiver

    def poll(self, dev):
        """The keyboard only pushes its battery when it links up, so ask for it while it's awake."""
        now = time.monotonic()
        if self.battery_asked:
            if now - self.battery_asked >= ANSWER_DEADLINE:
                self.missed(now)
            elif now - self.last_sent >= RESEND_AFTER:                 # not answered yet: ask again
                self.send(dev, 0x4A)
                self.last_sent = now
        if now >= self.next_online:                                    # answered by the dongle itself
            self.send(dev, 0x07)
            self.next_online = now + ONLINE_EVERY
        if self.st.online and now >= self.next_battery and not self.battery_asked:
            self.send(dev, 0x4A)                                       # goes to the keyboard over the radio
            self.battery_asked = self.last_sent = now
            self.next_battery = now + BATTERY_EVERY

    def missed(self, now):
        self.battery_asked = None
        wait = BATTERY_RETRY
        if not self.ever_answered:
            if not self.misses:
                self.first_miss = now
            self.misses += 1
            if self.misses >= BACKOFF_MISSES and now - self.first_miss >= BACKOFF_AFTER:
                wait = min(BACKOFF_FIRST << min(self.backoffs, 4), BACKOFF_MAX)
                self.backoffs += 1
        self.next_battery = now + wait

    def handle(self, r):
        if not valid_frame(r):
            return
        cmd, n, data = r[1] & 0x7F, r[4] & 0x0F, r[5:5 + (r[4] & 0x0F)]
        if cmd == 0x07 and n >= 1:
            self.set_online(data[0] == 1)
        elif cmd == 0x4A and n >= 2:                                   # battery query reply
            self.battery_asked = None
            self.ever_answered, self.misses, self.backoffs = True, 0, 0
            self.battery(data[0], data[1])
        elif cmd == 0x0A and n >= 2:
            kind = data[0]
            if kind == 0x02:
                self.set_online(data[1] == 1)
            elif kind == 0x05 and n >= 3:
                # The reading we were waiting for, so don't resend. This doesn't count as an answer
                # (ever_answered): a keyboard can push its battery and still ignore, or be woken by, requests.
                self.battery_asked = None
                self.battery(data[1], data[2])

    def battery(self, level, flags):
        """A reading: level 1..100 (0 is not a real reading), flags bit 0x10 = charging cable in."""
        if not 1 <= level <= 100:
            return
        # Shown as reported while charging too. The F75's level does move on the cable (98 -> 100 when it was
        # plugged in), and a keyboard that freezes it (an AULA F84, per BatteryHub) freezes it at the level it
        # had anyway. Holding on to our own last level instead goes wrong when that level is old.
        self.update(online=True, percent=level, charging=bool(flags & 0x10), updated=datetime.now())

    def set_online(self, online):
        if online and not self.st.online and (self.ever_answered or not self.backoffs):
            self.next_battery = time.monotonic() + 1                   # just woke / reconnected
        self.update(online=online)

    def update(self, **kw):
        with self.st.lock:
            changed = any(getattr(self.st, k) != v for k, v in kw.items() if k != "updated")
            for k, v in kw.items():
                setattr(self.st, k, v)
            if "percent" in kw:
                self.st.record(kw["percent"], kw["charging"], kw["updated"])
                self.st.save()
        if changed or "percent" in kw:
            self.redraw(kw)


# ---------------------------------------------------------------- tray app
def claim_single_instance(name="Local\\" + APP_NAME):
    """Returns a handle to keep for as long as the app runs, or None if another copy is already running."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, name)
    if ctypes.get_last_error() == 183:             # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return handle or True                          # couldn't create one at all: better to run than not


def main():
    instance = claim_single_instance()
    if not instance:
        ctypes.windll.user32.MessageBoxW(
            None, "AULA F75 Battery is already running.\n\nLook for the battery number in the taskbar tray, "
                  "next to the clock. It may be behind the ^ arrow.", "AULA F75 Battery", 0x40)
        return
    first = first_run()                            # check before anything creates the files
    st = State()
    if st.save() and first:                        # only if we can remember that we did it
        try:
            set_autostart(True)
        except OSError:
            pass

    warned = {"low": False, "critical": False}
    icon = pystray.Icon(APP_NAME, make_icon(st), tooltip(st))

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
        try:
            set_autostart(not autostart_enabled())
        except OSError:
            icon.notify("Windows didn't allow changing this setting.", "Start with Windows")
        icon.update_menu()

    def quit_app(_icon, _item):
        reader.stop.set()
        icon.stop()

    def status_item(i):
        return pystray.MenuItem(lambda _: (status_lines(st) + [""] * 3)[i], None, enabled=False,
                                visible=lambda _: len(status_lines(st)) > i)

    def open_history(_icon, _item):
        if os.path.exists(HISTORY_FILE):
            try:
                os.startfile(HISTORY_FILE)
            except OSError:                        # no app is set to open .csv files
                subprocess.Popen(["notepad.exe", HISTORY_FILE])

    icon.menu = pystray.Menu(
        status_item(0), status_item(1), status_item(2),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Refresh now", lambda _icon, _item: reader.request_refresh()),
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
