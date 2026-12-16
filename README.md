# AULA F75 Battery Percentage Tool

A small, free Windows app that shows your **AULA F75** wireless mechanical keyboard's **battery percentage in the taskbar system tray** when it's connected through its **2.4 GHz USB dongle** (the "2.4G Wireless Receiver", USB ID `3554:FA09`). AULA's own driver software doesn't show the battery level, and Windows only shows it over Bluetooth, so in 2.4G mode there is otherwise no way to see it on screen.

It also shows when the keyboard is charging, estimates how many days of battery are left, and warns you at 20% and 10%. Works on Windows 10 and Windows 11.

| Tray | Tooltip | Right-click menu |
|---|---|---|
| ![Tray icon](docs/screenshots/tray.png) | ![Tooltip](docs/screenshots/tooltip.png) | ![Menu](docs/screenshots/menu.png) |

Every icon state (charging, normal, low, critical, keyboard asleep, no reading), on dark and light taskbars:

![Icon states](docs/screenshots/icon-states.png)

## Install

1. Download `AulaF75Battery.exe` from this repo's **Releases**.
2. Put it in a folder of its own. It saves `state.json` and `history.csv` next to itself.
3. Run it. On first run it adds itself to *Start with Windows*; you can turn that off from the tray menu.

The exe isn't code-signed, so the first time you run it Windows SmartScreen may show *Windows protected your PC*. Click **More info**, then **Run anyway**. Some antivirus tools also flag apps packaged with PyInstaller, as this one is. If you'd rather not trust a downloaded exe, [build it from source](#build-from-source) instead.

Windows only. Made for the AULA F75 with its 2.4 GHz dongle.

## Features

- **Icon:** the battery % as a number.
  - **White**: normal (black on a light taskbar).
  - **Green with a bar on top**: charging.
  - **Amber**: 20% and below.
  - **Red**: 10% and below.
  - **Grey**: the keyboard is off or asleep, and it shows the last reading.
  - **`?`**: no reading yet.

  `tools\icon_preview.py` renders every state.
- **Alerts:** a Windows notification at 20% and again at 10%.
- **Last reading:** saved in `state.json` next to the exe, so the value survives restarts.
- **Time left:** the tooltip and menu show an estimate such as `~18 days left`, based on how fast your battery actually drains (sleep and switched-off time included). It appears once the battery has dropped at least 3% over at least 6 hours off the charger. Until then it says *still learning your usage*. After a recharge, the previous run's rate is used until the new run has enough data.
- **History:** every change in level or charging state is added to `history.csv` (time, percent, charging). Open it from the tray menu with *Open battery history*.
- **Quit:** right-click the icon and choose Quit.

## FAQ

**How do I check my AULA F75 battery level on Windows?**
Run this app. The battery percentage appears as a number in the taskbar tray, and hovering over it shows the level, the estimated time left and when it last updated. On the keyboard itself, **Fn + B** briefly lights the number keys to show the level.

**Why don't AULA's software and Windows show the battery?**
AULA's driver (the "AULA F75" app) has a battery display, but it's switched off for the F75 and never reads the keyboard's battery. Windows shows battery levels only for Bluetooth devices, under *Settings → Bluetooth & devices*. Over the 2.4G dongle, Windows doesn't see a battery at all.

**Does it work in Bluetooth or wired mode?**
It's for 2.4G mode. In Bluetooth mode, Windows already shows the battery in *Settings → Bluetooth & devices*. In wired mode the keyboard is charging; the app keeps showing the last 2.4G reading, greyed out.

**Will it drain the keyboard's battery or stop it sleeping?**
No. While the keyboard is awake, the app asks for the battery level once every 5 minutes; typing a single sentence sends more radio traffic than that. It never wakes a sleeping keyboard and stops asking while the keyboard sleeps.

**Does it change any keyboard settings?**
No. It only reads the battery level and connection status. It never writes settings or firmware.

**Does it work with other AULA keyboards?**
It's tested only with the AULA F75. Other keyboards that use the same 2.4G receiver (USB ID `3554:FA09`) may work, but that's untested. You can check your receiver's ID in Device Manager under the receiver's *Hardware Ids*.

**How do I stop it starting with Windows, or remove it?**
Right-click the tray icon and untick *Start with Windows*, then choose *Quit*, and delete the exe and its folder.

## How it gets the battery

AULA's own driver (`OemDrv.exe`) never reads battery for this keyboard: `ShowPower=0`, and the keyboard class's `GetPower` returns 0. Instead, the dongle pushes status messages on its vendor HID collection (usage page `0xFF02`, 20-byte report id `0x13`):

```
[0x13, cmd, packets, index, len, data..., checksum]   checksum = sum(bytes 0..18) & 0xFF
cmd 0x0A  (pushed by the dongle)
   data 02 01 / 02 00      keyboard connected/disconnected
   data 05 PP FF           battery: PP = percent, FF & 0x10 = charging cable plugged in
cmd 0x07  (request)  ->  data[0] = 1 if the keyboard is online (answered by the dongle)
cmd 0x05  (request)  ->  device id 03 00 00 00 00 cd  (F75)
cmd 0x4A  (request)  ->  data PP FF: battery percent + the same flags. AULA's driver calls it
                         "GetOnBoard". It is relayed to the keyboard, so there is no answer while
                         the keyboard is off or asleep.
```

The keyboard pushes its battery only when it links up to the dongle: switching it on, or going from wired back to 2.4G. Waking from sleep and draining don't trigger a push. So the app asks for it:
- It checks whether the keyboard is connected every minute (the dongle answers this itself).
- While the keyboard is awake, it asks for the battery every 5 minutes, and right after the keyboard wakes.
- If a request goes unanswered, it retries after 30 seconds.

Polling doesn't wake a sleeping keyboard. The intervals are constants at the top of `aula_battery_tray.py`.

## Build from source

Needs Python 3.12 on Windows. From the repo folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\rebuild.ps1
```

`rebuild.ps1` stops the running app, builds `AulaF75Battery.exe` next to the source and starts it. Run it again after every change to `aula_battery_tray.py`. To run without building: `.\.venv\Scripts\python.exe aula_battery_tray.py`.

## Repository layout

| Path | What it is |
|---|---|
| `aula_battery_tray.py` | The whole app: dongle reader, battery polling, history and time-left estimate, tray icon and menu |
| `rebuild.ps1` | Stop, rebuild and restart the exe |
| `requirements.txt` | Python packages: app, build, and the reverse-engineering tools |
| `tools/` | Probing and reverse-engineering scripts, plus tests (`test_history.py`, `test_poll.py`, `selftest.py`). `monitor.py` logs the dongle's traffic live; `icon_preview.py` renders every icon state |
| `extras/` | An earlier battery-pill icon design, kept for reference only (see the note at its top) |
| `docs/screenshots/` | The images above |
| `docs/social-preview.png` | The link-preview image for sharing the repo (made by `tools/social_preview.py`) |

## Support

If this saved you time, you can [buy me a coffee](https://www.patreon.com/Moodisaeed/posts/buy-me-coffee-177606544). It's a one-time tip on Patreon, no subscription.

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-Patreon-6B4F3A?style=for-the-badge&logo=patreon&logoColor=white)](https://www.patreon.com/Moodisaeed/posts/buy-me-coffee-177606544)

## License

[MIT](LICENSE). Free to use, change and share.

*This is an independent project. It is not affiliated with, endorsed by or sponsored by AULA. "AULA" is a trademark of its respective owner.*
