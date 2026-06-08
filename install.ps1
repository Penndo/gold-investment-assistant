# Gold Investment Assistant - Windows installer
$ErrorActionPreference = "Stop"

$ProjectRoot = $PSScriptRoot
$VenvPath = Join-Path $ProjectRoot ".venv"
$PythonExe = Join-Path $VenvPath "Scripts\python.exe"
$MainScript = Join-Path $ProjectRoot "src\main.py"
$TaskName = "GoldInvestmentAssistant"

Write-Host "==> Installing Gold Investment Assistant" -ForegroundColor Cyan

$PythonLauncher = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonLauncher = "py"
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonLauncher = "python"
} else {
    throw "Python is not installed or not on PATH."
}

if (-not (Test-Path $VenvPath)) {
    Write-Host "Creating virtual environment..."
    & $PythonLauncher -3 -m venv $VenvPath
    if (-not (Test-Path $PythonExe)) {
        throw "Virtual environment creation failed. Expected: $PythonExe"
    }
}

Write-Host "Installing dependencies..."
& $PythonExe -m pip install --upgrade pip
& $PythonExe -m pip install -r (Join-Path $ProjectRoot "requirements.txt")

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$MainScript`"" `
    -WorkingDirectory $ProjectRoot

$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

$TaskRegistered = $false
try {
    $Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($Existing) {
        Write-Host "Updating existing scheduled task '$TaskName'..."
        Set-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings | Out-Null
    } else {
        Write-Host "Registering scheduled task '$TaskName'..."
        Register-ScheduledTask `
            -TaskName $TaskName `
            -Action $Action `
            -Trigger $Trigger `
            -Settings $Settings `
            -Description "Zhongjin Gold investment reminder daemon" | Out-Null
    }
    $TaskRegistered = $true
} catch {
    Write-Host "Scheduled task registration failed (permission denied). Using Startup folder fallback..." -ForegroundColor Yellow
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $LauncherPath = Join-Path $StartupDir "GoldInvestmentAssistant.cmd"
    $LauncherContent = "@echo off`r`ncd /d `"$ProjectRoot`"`r`nstart `"`" /min `"$PythonExe`" `"$MainScript`"`r`n"
    Set-Content -Path $LauncherPath -Value $LauncherContent -Encoding ASCII
    Write-Host "Created startup launcher: $LauncherPath"
}

Write-Host ""
Write-Host "Installation complete." -ForegroundColor Green
if ($TaskRegistered) {
    Write-Host "The assistant will start automatically at user logon (scheduled task)."
} else {
    Write-Host "The assistant will start automatically at user logon (Startup folder)."
}
Write-Host ""
Write-Host "Manual test commands:"
Write-Host "  .\.venv\Scripts\python.exe src\main.py --test morning"
Write-Host "  .\.venv\Scripts\python.exe src\main.py --test close"
Write-Host ""
Write-Host "Desktop client (recommended):"
Write-Host "  .\run_desktop.ps1"
Write-Host ""
Write-Host "Scheduled reminder daemon:"
Write-Host "  .\.venv\Scripts\python.exe src\main.py"
