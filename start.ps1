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
# Remembers which pyproject.toml, the list of libraries, was installed last
$installed = Join-Path $PSScriptRoot '.venv\installed.txt'

$options = @('dashboard')
if ($Demo) { $options += '--demo' }
if ($Port) { $options += '--port', $Port }

# The app runs from the project folder, wherever this script is called from
Push-Location $PSScriptRoot
try {
    $wanted = (Get-FileHash 'pyproject.toml').Hash
    $current = if (Test-Path $installed) { Get-Content $installed -TotalCount 1 }
    if (-not (Test-Path $app) -or $current -ne $wanted) {
        if (Test-Path $app) {
            Write-Host 'Checking the libraries, because their list may have changed.'
        }
        else {
            Write-Host 'First start: installing Shorts Studio. This can take a few minutes.'
        }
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
        if ($LASTEXITCODE) {
            throw 'The installation failed. The lines above say why. If the app is open in another window, close it and try again.'
        }
        # Written only after a success, so that a failed installation is tried again
        Set-Content $installed $wanted
    }

    & $app @options
    $code = $LASTEXITCODE
}
finally {
    Pop-Location
}
exit $code
