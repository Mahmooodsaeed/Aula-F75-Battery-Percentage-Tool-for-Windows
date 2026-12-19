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
The keyboard pushes its battery only when it links up (switch on, wired -> 2.4G), not on wake or as it
drains, so the app asks with 0x4A every 5 minutes while the keyboard is awake, and right after it wakes.
The last reading is kept in state.json.
Every change is logged to history.csv; the drain rate from it gives the "time left" estimate.
"""
import csv, json, os, sys, threading, time, winreg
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
    fg = (20, 20, 20, 255) if light else (245, 245, 245, 255)

    if st.percent is None:
        text, color = "?", (150, 150, 150, 255)
    else:
        p = st.percent
        text = str(p)
        if not st.online or not st.dongle:
            color = (140, 140, 140, 255)          # stale: keyboard off / asleep
        elif st.charging:
            color = (60, 200, 90, 255)
        elif p <= CRITICAL:
            color = (235, 50, 50, 255)
        elif p <= LOW:
            color = (245, 170, 30, 255)
        else:
            color = fg

    size = 50 if len(text) <= 2 else 36
    font = load_font(size)
    box = d.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    y_off = 4 if st.charging and st.percent is not None else 0
    d.text(((S - w) / 2 - box[0], (S - h) / 2 - box[1] + y_off), text, font=font, fill=color)

    if st.charging and st.percent is not None:   # small charging bar on top
        d.rounded_rectangle((14, 0, 50, 7), radius=3, fill=(60, 200, 90, 255))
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
        self.next_online = self.next_battery = 0.0
        self.battery_asked = self.last_sent = None
        self.ever_answered = bool(st.history)      # an F75 that answered in earlier runs is never backed off
        self.misses, self.first_miss, self.backoffs = 0, 0.0, 0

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

    def poll(self, dev):
        """The keyboard only pushes its battery when it links up, so ask for it while it's awake."""
        now = time.monotonic()
        if self.battery_asked:
            if now - self.battery_asked >= ANSWER_DEADLINE:
                self.missed(now)
            elif now - self.last_sent >= RESEND_AFTER:                 # not answered yet: ask again
                dev.write(packet(0x4A))
                self.last_sent = now
        if now >= self.next_online:                                    # answered by the dongle itself
            dev.write(packet(0x07))
            self.next_online = now + ONLINE_EVERY
        if self.st.online and now >= self.next_battery and not self.battery_asked:
            dev.write(packet(0x4A))                                    # goes to the keyboard over the radio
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
        if len(r) < 8 or r[0] != 0x13:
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
                self.battery(data[1], data[2])

    def battery(self, level, flags):
        """A reading: level 1..100 (0 is not a real reading), flags bit 0x10 = charging cable in."""
        if not 1 <= level <= 100:
            return
        charging = bool(flags & 0x10)
        percent = level
        if charging and level < 100 and self.st.percent is not None:
            # While charging, the keyboard's level can stay frozen where charging began (seen on an AULA
            # F84 by BatteryHub), so keep the last on-battery level with the charging mark; show 100 when full.
            percent = self.st.percent
        self.update(online=True, percent=percent, charging=charging, updated=datetime.now())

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
            self.on_change(kw)


# ---------------------------------------------------------------- tray app
def main():
    st = State()
    if not st.autostart_init:                      # turn on "Start with Windows" once, on first run
        try:
            set_autostart(True)
        except OSError:
            pass
        st.autostart_init = True
        st.save()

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
