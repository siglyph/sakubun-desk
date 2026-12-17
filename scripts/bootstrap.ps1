# Windows starter for Sakubun Desk: makes sure Python 3.10+ is installed (offering to install it),
# then hands over to launcher.py, which sets up and starts everything else.
# Run by "Start Sakubun Desk.bat" and "Update Sakubun Desk.bat". Keep this file plain ASCII:
# Windows PowerShell 5.1 reads scripts without a byte-order mark in the system code page.
param([string]$Mode = "start")

# Native programs writing to stderr must not stop the script; exit codes are checked instead.
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

function Test-Python([string]$Exe, [string[]]$Pre) {
    & $Exe @Pre -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Find-Python {
    # The py launcher that comes with python.org installs.
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in @("-3.13", "-3.12", "-3.11", "-3.10", "-3")) {
            if (Test-Python "py" @($v)) { return [pscustomobject]@{ Exe = "py"; Pre = @($v) } }
        }
    }
    # python on PATH, but not the Microsoft Store placeholder that only opens the Store.
    foreach ($name in @("python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd -and $cmd.Source -notlike "*\WindowsApps\*" -and (Test-Python $cmd.Source @())) {
            return [pscustomobject]@{ Exe = $cmd.Source; Pre = @() }
        }
    }
    # The usual install folders, in case PATH has not caught up yet.
    $found = @(Get-ChildItem -Path "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "$env:ProgramFiles\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending)
    foreach ($p in $found) {
        if (Test-Python $p.FullName @()) { return [pscustomobject]@{ Exe = $p.FullName; Pre = @() } }
    }
    return $null
}

function Ask([string]$Question) {
    $answer = Read-Host "$Question [Y/n]"
    return ($answer -eq "" -or $answer -match "^\s*[yY]")
}

function Stop-WithMessage([string]$Message) {
    Write-Host ""
    Write-Host "Problem: $Message"
    Read-Host "Press Enter to close this window" | Out-Null
    exit 1
}

$python = Find-Python
if (-not $python) {
    Write-Host ""
    Write-Host "Sakubun Desk needs Python (version 3.10 or newer), and it isn't installed on this PC."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        if (Ask "Install Python 3.12 now? (about 30 MB, no administrator rights needed)") {
            winget install --exact --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
            if ($LASTEXITCODE -ne 0) {
                winget install --exact --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
            }
            # Pick up the PATH the installer just changed, without opening a new window.
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
            $python = Find-Python
        }
    } else {
        Write-Host "Opening the Python download page. Install Python, tick 'Add python.exe to PATH',"
        Write-Host "then start Sakubun Desk again."
        Start-Process "https://www.python.org/downloads/windows/"
    }
    if (-not $python) { Stop-WithMessage "Python still isn't available. Install it from python.org, then start Sakubun Desk again." }
}

$argList = @()
$argList += $python.Pre
$argList += "$PSScriptRoot\launcher.py"
if ($Mode -eq "update") { $argList += "--update" }
& $python.Exe @argList
exit $LASTEXITCODE
