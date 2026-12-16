# Starts the AERIS dashboard with the project's own Python. The server runs in this window:
# keep it open while you use the dashboard. Closing it (or Ctrl+C) stops the server, and the
# browser then shows Streamlit's "Connection error" box.
#
#   .\run_dashboard.ps1              # http://localhost:8501
#   .\run_dashboard.ps1 -Port 8600
param([int]$Port = 8501)

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "No virtual environment at .venv. See Installation in README.md."
    exit 1
}

$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    Write-Host "Port $Port is already in use (process $(@($listener)[0].OwningProcess))."
    Write-Host "If that is AERIS, open http://localhost:$Port. Otherwise use -Port with another number."
    exit 1
}

# A plain "streamlit" command can be a different, older installation that cannot run this app.
Set-Location $PSScriptRoot
& $python -m streamlit run dashboard/app.py --server.port $Port
exit $LASTEXITCODE
