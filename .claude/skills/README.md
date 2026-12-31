# Copied skills

The `blender-*` folders teach Claude to write and check Blender scripts. They are exact copies from [EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills), version 2.1.3, commit `d26a1324ab74b5e1b952b1f7d5e776231d3aae8e`. Their license is MIT: see `LICENSE-blender-skills.txt`.

Claude Code can use them when it works on this project. The app uses them too: when Claude works on the 3D scenes of a video, `scene_work.py` lists them in the prompt, and Claude opens the ones it needs.

The owner's own skills are not here. The project subscribes to them in `.claude/settings.json`, and `skills.py` downloads them into `data/skills` for the app each time it starts.

`ttsforfree` teaches Claude to choose and use the voices of [TTSForFree](https://ttsforfree.com). The owner downloaded it from that service in December 2026. It names no version and no licence, so its licence is unknown. The app reads only its "Rules" when Claude chooses voices (`casting.py`). It never runs its script, which asks for a key that the app does not need.

## Rules

- `CLAUDE.md` and `docs/technical-plan.md` win over anything written in a skill.
- Do not edit these folders, so that they can be compared with the original.
- To update the Blender ones, read what changed since the commit above, then change the commit here in the same pull request. Never update them automatically: their scripts run on the owner's computer.
- Only 13 of the pack's 28 skills are here. A skill may name another one that is not.

## Using their tools

The skills write their commands as `python skills/...`. Here, from the project folder in PowerShell, it is:

```powershell
$env:BLENDER_EXE = "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
.\.venv\Scripts\python.exe .claude\skills\blender-core\scripts\run_in_blender.py --empty --tool env_report
```

- Set `BLENDER_EXE` as above. Without it, the tools may take another version of Blender, and the app uses 5.2.
- Work on copies: `--save` replaces a file that has the same name, and `--fix purge` removes unused parts of a scene.
- Run one Blender at a time, and never while the app is rendering.
