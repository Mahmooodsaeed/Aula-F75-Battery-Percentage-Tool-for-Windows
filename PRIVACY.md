# Privacy

AULA F75 Battery Percentage Tool runs entirely on your PC.

**It never connects to the internet.** There is no telemetry, no analytics, no crash reporting, no update check and no account. The app contains no networking code.

**What it reads**
- From the keyboard's 2.4 GHz USB receiver (`3554:FA09`): whether the keyboard is connected, its battery level, and whether the charging cable is plugged in. Nothing else is requested from the receiver or the keyboard, and nothing is ever written to them.
- From Windows: whether the taskbar uses the light or dark theme, so the icon stays readable.

**What it writes**
- `state.json` in the app's own folder: the last battery reading and its time.
- `history.csv` in the app's own folder: one line for every change in battery level or charging state (time, percent, charging). It stays on your PC; delete it any time.
- One registry value, `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\AulaF75Battery`, only while *Start with Windows* is ticked. Unticking it removes the value.

**Removing it:** untick *Start with Windows* in the tray menu, choose *Quit*, and delete the app's folder. Nothing else is left behind.

The source is all in [`aula_battery_tray.py`](aula_battery_tray.py) if you want to check.
