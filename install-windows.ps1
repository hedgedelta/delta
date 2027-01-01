# Installs delta (HedgeDelta) on Windows into the folder this file is in, in a Python environment of its own.
# Run it in PowerShell:   powershell -ExecutionPolicy Bypass -File install-windows.ps1
# It changes nothing outside this folder, except a "delta" shortcut on your desktop.
# Everything is installed, the AI lab's libraries too (about 1 GB). For delta without the lab:  install-windows.ps1 -Light
param([switch]$Light)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

$py = $null
foreach ($c in @(@("py", "-3.12"), @("py", "-3.13"), @("py", "-3.11"), (,"python"))) {
    $exe = $c[0]; $pre = @($c | Select-Object -Skip 1)
    try {
        $ok = & $exe @pre -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
        if ($ok -eq "True") { $py = $c; break }
    } catch {}
}
if (-not $py) {
    Write-Host "Python 3.11 or newer is needed. Get it from https://www.python.org/downloads/ and tick 'Add python.exe to PATH', then run this again."
    exit 1
}
$exe = $py[0]; $pre = @($py | Select-Object -Skip 1)
if (-not (Test-Path ".venv\Scripts\python.exe")) { & $exe @pre -m venv .venv }
$vpy = Join-Path $here ".venv\Scripts\python.exe"
& $vpy -m pip install --upgrade pip
$what = if ($Light) { "" } else { "[all]" }
if (Test-Path (Join-Path $here "pyproject.toml")) { & $vpy -m pip install "$here$what" } else { & $vpy -m pip install "hedgedelta$what" }
if ($LASTEXITCODE -ne 0) { Write-Host "The install stopped; see the lines above."; exit 1 }

# delta keeps its data here unless HEDGEDELTA_HOME says otherwise
$home_ = if ($env:HEDGEDELTA_HOME) { $env:HEDGEDELTA_HOME } else { Join-Path $env:USERPROFILE "HedgeDelta" }
if (-not (Test-Path (Join-Path $home_ "data\users.duckdb"))) {
    Write-Host "`nMake the first account, root:"
    & (Join-Path $here ".venv\Scripts\delta-admin.exe") setup
}

$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "delta.lnk"
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = Join-Path $here ".venv\Scripts\delta.exe"
$s.WorkingDirectory = $home_
$s.Save()
Write-Host "`nDone. Open 'delta' on the desktop, or type: $here\.venv\Scripts\delta"
Write-Host "Your data: $home_  (type 'delta paths' for every folder and website)"
