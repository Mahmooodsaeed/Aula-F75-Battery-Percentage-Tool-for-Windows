# Stop the tray app, rebuild AulaF75Battery.exe from aula_battery_tray.py, and start it again.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .venv\Scripts\pyinstaller.exe)) {   # check before stopping the running app
    throw 'Build tools not found. First run: python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt'
}
Get-Process AulaF75Battery -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 500
New-Item -ItemType Directory -Force build | Out-Null
# run through cmd so PyInstaller's progress output (on stderr) goes to the log, not PowerShell's error stream
cmd /c ".venv\Scripts\pyinstaller.exe --noconfirm --onefile --noconsole --name AulaF75Battery --distpath . --workpath build --specpath build aula_battery_tray.py > build\pyinstaller.log 2>&1"
if ($LASTEXITCODE -ne 0) { Get-Content build\pyinstaller.log -Tail 20; throw 'Build failed' }
Start-Process .\AulaF75Battery.exe
Start-Sleep 3
if (Get-Process AulaF75Battery -ErrorAction SilentlyContinue) { 'Rebuilt and running.' } else { 'Built, but the app is not running.' }
