# Starts Shorts Studio and opens the dashboard in your browser. Press Ctrl+C to stop it.
#
#   .\start.ps1         the real dashboard, which uses your Claude plan
#   .\start.ps1 -Demo   pretend videos and fake tools
param(
    [switch]$Demo,
    [int]$Port
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$app = Join-Path $PSScriptRoot '.venv\Scripts\shorts-studio.exe'

$options = @('dashboard')
if ($Demo) { $options += '--demo' }
if ($Port) { $options += '--port', $Port }

# The app runs from the project folder, wherever this script is called from
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path $app)) {
        Write-Host 'First start: installing Shorts Studio. This can take a few minutes.'
        if (-not (Test-Path $python)) {
            if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
                throw 'Python is missing. Run: winget install --id Python.Python.3.15 --exact'
            }
            py -3.15 -m venv .venv
            if ($LASTEXITCODE) {
                throw 'Python 3.15 did not start. Run: winget install --id Python.Python.3.15 --exact'
            }
        }
        & $python -m pip install -e '.[dev]'
        if ($LASTEXITCODE) { throw 'The installation failed. The lines above say why.' }
    }

    & $app @options
    $code = $LASTEXITCODE
}
finally {
    Pop-Location
}
exit $code
