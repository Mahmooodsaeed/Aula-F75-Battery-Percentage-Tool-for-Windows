# AULA F75 Battery Percentage Tool

Shows the AULA F75's battery percentage in the Windows taskbar tray when the keyboard is connected through its 2.4 GHz dongle (USB `3554:FA09`, "2.4G Wireless Receiver"). AULA's own software doesn't show it, and Windows only does over Bluetooth.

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

## Support

If this saved you time, you can [buy me a coffee](https://www.patreon.com/Moodisaeed/posts/buy-me-coffee-177606544). It's a one-time tip on Patreon, no subscription.

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-Patreon-6B4F3A?style=for-the-badge&logo=patreon&logoColor=white)](https://www.patreon.com/Moodisaeed/posts/buy-me-coffee-177606544)

## License

[MIT](LICENSE). Free to use, change and share.

*This is an independent project. It is not affiliated with, endorsed by or sponsored by AULA. "AULA" is a trademark of its respective owner.*
