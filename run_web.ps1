# Start the web UI server
$ProjectRoot = $PSScriptRoot
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Host "Virtual environment not found. Run install.ps1 first." -ForegroundColor Red
    exit 1
}

Write-Host "Starting web UI at http://127.0.0.1:8765" -ForegroundColor Cyan
& $PythonExe (Join-Path $ProjectRoot "src\web_app.py")
