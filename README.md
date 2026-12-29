# Shorts Studio

An app that manages 3D YouTube Shorts from idea to publication:

market study → idea → fact check → script → voice → shot list → preview → 3D render → edit → publishing details → approval → publish → analytics

The first concept is **Last 60 Seconds**: the final minute before a famous historical event, starting with ancient Rome.

## Status

Early development. The dashboard and the pipeline work with pretend videos and fake tools, but the app cannot make a real video yet. The [technical plan](docs/technical-plan.md) lists what comes next.

## Install on Windows

Run these commands in PowerShell. You need [Git](https://git-scm.com) and Python 3.15. If Python 3.15 is missing, install it, then open a new PowerShell window:

```powershell
winget install --id Python.Python.3.15 --exact
```

Download the project and install it in its own folder, `.venv`:

```powershell
git clone https://github.com/clement75000/Shorts-Studio.git
cd Shorts-Studio
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Check that it works:

```powershell
.\.venv\Scripts\shorts-studio.exe --version
.\.venv\Scripts\python.exe -m pytest
```

Try the dashboard with pretend videos. It opens in your browser; press `Ctrl+C` in PowerShell to stop it:

```powershell
.\.venv\Scripts\shorts-studio.exe dashboard --demo
```

## Licence

All rights reserved: not to be copied or reused without permission. See [LICENSE](LICENSE).
