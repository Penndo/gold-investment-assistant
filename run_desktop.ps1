# Start the native desktop client
$ProjectRoot = $PSScriptRoot
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Host "Virtual environment not found. Run install.ps1 first." -ForegroundColor Red
    exit 1
}

Write-Host "Launching desktop client..." -ForegroundColor Cyan
& $PythonExe (Join-Path $ProjectRoot "src\desktop_app.py")
