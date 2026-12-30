# Copied skills

The `blender-*` folders teach Claude to write and check Blender scripts. They are exact copies from [EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills), version 2.1.3, commit `d26a1324ab74b5e1b952b1f7d5e776231d3aae8e`. Their license is MIT: see `LICENSE-blender-skills.txt`.

Claude Code can use them when it works on this project. The app uses them too: when Claude works on the 3D scenes of a video, `scene_work.py` lists them in the prompt, and Claude opens the ones it needs.

`art-director` is the owner's own skill. It is an exact copy of `plugins/media/skills/art-director` in [Claude-Skills](https://github.com/clement75000/Claude-Skills), commit `5c8488a95ece50f32ba1d7e30fc78b6dbc6d69f0`. The app reads this copy because its Claude loads no plugins: `art_direction.py` sends the scorecard with the pictures of each preview. Change the skill there first, then copy it here with the new commit.

`motion-video-design` is also the owner's, from `plugins/motion/skills/motion-video-design` in the same repository, commit `b424a42131ecfcc56978b1ad7b17006db1cbe708`. `motion.py` sends some of its pages to the shot list and to the art director, and the 3D work opens it by itself.

`screenwriting-storytelling` is the owner's too, from `plugins/story/skills/screenwriting-storytelling` in the same repository, commit `e55be49c3af63527d882e01f944cf74b131a4a08`. `storytelling.py` sends some of its pages to the story finder, the script, the script editor and the shot list.

## Rules

- `CLAUDE.md` and `docs/technical-plan.md` win over anything written in a skill.
- Do not edit these folders, so that they can be compared with the original.
- To update them, read what changed since the commit above, then change the commit here in the same pull request. Never update them automatically: their scripts run on the owner's computer.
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
