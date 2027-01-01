# Shorts Studio

App that manages 3D YouTube Shorts end to end: concept (only for a new series) → market study → universe (once per concept) → idea → fact check → script → voice → shot list → storyboard → texts on screen → soundtrack → preview → 3D render → edit → publishing details → approval → publish → analytics → back to ideas.

First concept: **Last 60 Seconds**, the final minute before a famous historical event. Its stories come from any time and place. Videos are 15 to 35 seconds, 9:16, with cinematic cartoon 3D people, in English first. The look is a setting of each concept.

Second concept: **Tiny Stories**, invented cartoon stories of 8 to 10 seconds. It has no fact check, so nothing in it may state a fact about the real world.

Read `docs/technical-plan.md` before designing or building anything. It holds the design, the build order and the open questions. If a change departs from it, update it in the same pull request.

## Status

Early development. The code is in `src/shorts_studio` and the tests are in `tests`. `shorts-studio dashboard` creates a new concept when the owner asks for one, creates the universe of a concept that has none, finds real stories with Claude, checks their facts, writes the script, reads it aloud, plans the shots, draws one quick picture of each and plays them with the voice for approval, designs the texts on the screen, adds music and sound effects, makes a small preview video with Blender, renders every picture at full size, joins them with the voice and captions, then writes the title and description for the final approval, and saves the files to post; publishing and analytics are not built yet, and `--demo` shows them with pretend ones. `real_steps.py` lists the steps that are really built, and `stories.py` is the story finder, `facts.py` the fact check, `pages.py` the web page reader, `script.py` the script and its editor, `dialogue.py` who speaks each line, `narration.py` the voice step with its word times, `voices.py` the draft voice, the saved audio and the choice of voice, `azure_voice.py` and `ttsforfree.py` the official voices, `casting.py` lets Claude choose one voice per speaker, `sound.py` joins their lines, `voice_tools.py` the `voice` commands, `shots.py` the shot list, `storyboard.py` its quick pictures, which the art director judges and Claude corrects, `rough_scenes.py` lets Claude build simple versions of the story's places, clothes and things for those pictures, `parts.py` the 3D parts of earlier videos that match the country and the time of a story, `part_work.py` lets Claude take them out of a finished video, `preview.py` the preview, `render.py` the full render and its progress, `edit.py` the finished video, `details.py` the publishing details and the final approval, `publish_kit.py` the files to post of an approved video, `processes.py` ties Blender to the app, `blender_engine.py` the module that runs Blender, and `video.py` the captions and FFmpeg. `remotion_engine.py` draws animated texts with Remotion, from the project in `remotion/`; `shorts-studio texts` installs and tests it. `texts.py` is the step where Claude designs the texts of a video and the art director judges them; the preview and the edit draw the same design. `soundtrack.py` is the step where Claude chooses the music and the effects, `effects.py` makes the effects, mixes everything and measures the mix, and `music_check.py` fits and measures a piece. `music_model.py` installs and starts ACE-Step, the AI model that makes the music, through `ace_step/generate.py`, which runs with its own Python 3.12; `shorts-studio music` installs and tests it. `composer.py` runs the music skill, which is the backup, and `soundtrack_upgrade.py` gives the step to older series once. `places.py` reads where Blender saw each face, so that no text covers it: the design is made on the storyboard and checked again in the preview. `graphics.py` lets Claude choose a date, a timeline, a size comparison or a map, and refuses what no confirmed fact says; `world_map.py` draws the land. `series.py` keeps the approved design of a series with its settings, uses it again without new code, and lets a video try one other setting. `node.py` finds Node.js. `scene_work.py` lets Claude write and run its own Blender code to improve the scenes of a video, before the preview, and `art_direction.py` is the art director, who looks at pictures of that work and asks for fixes. `motion.py` gives the pages of the motion-design skill to the shot list and the art director, and `storytelling.py` those of the screenwriting skill to the ideas, the script and the shot list. `shot_review.py` lets the art director judge the shot list before any 3D work, and `skill_log.py` notes which skill did what, for the "Skills at work" part of a video's page. `usage.py` measures what each conversation used of the Claude plan, and says which tasks a lighter model does; the store keeps every conversation, and `usage_import.py` brings in the sums of older work. `usage_report.py` adds them up for the Usage page, and `dashboard/usage_page.py` gives them words and bars. `styles.py` keeps the saved styles of a universe, in versions, and which one a video uses, and `style_rules.py` makes the visual rules of the universe agree with the current one. `looks.py` makes three new looks for a universe when the owner asks on the Universes page, over the scenes of a real video, changes one in the owner's words, and makes the chosen one the current style; `look_moves.py` makes three clips of a developed look, each with another movement, and saves the chosen one as rules in the style guide; `look_web.py` gets ideas from the web and the pictures of the owner's links; `look_review.py` lets the art director rank them beside the current one. `universe.py` reads the universe of a concept, a world that all its videos share, `universe_step.py` lets Claude propose it and installs it once the owner approves, `concept_step.py` does the same for a whole new concept, `neutral.py` finds words that belong to one time or story, and `universe_tool.py` runs the skill's script. `skills.py` gets the latest version of the owner's skills. `lessons.py` turns the owner's notes into lessons for later videos. `folders.py` knows the folder that holds everything the app makes, which the owner chooses on the Settings page, and `moving.py` moves the files there at the next start. `steps.py` lists the pipeline's steps, `database.py` holds the tables, and `store.py` enforces the rules for moving from step to step. `worker.py` runs the steps, `modules.py` describes the outside tools, and `fakes.py` holds their fake versions. `claude_code.py` is the real Claude module; YouTube is not connected yet. `concepts.py` reads and checks the concepts in the owner's folder, `kit.py` their catalogue of 3D parts, and `settings.py` explains mistakes in their files; `tests/concepts` and `tests/universes` hold copies for the tests, which the app never uses, and `marble_race` there proves that the pipeline is not tied to one. `dashboard/` holds the web pages (section 2 of the plan explains their look), and `dashboard/security.py` protects every button. `blender/` runs inside Blender: `shapes.py` has the modelling tools and `actors.py` the skeletons, and `stage.py` builds and renders one shot from a kit's folder, and `part.py` one kept part alone. `kits/neutral` is the kit of every concept that has none of its own. `assets/` holds downloaded models that Git ignores. `tools/blender_test` is a separate test of the 3D look and speed that the owner runs on their computer.

## Commands

For PowerShell, from the project folder:

```powershell
# Install (once)
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# Run the real dashboard (it uses the owner's Claude plan), or the pretend ones
.\.venv\Scripts\shorts-studio.exe dashboard
.\.venv\Scripts\shorts-studio.exe demo
.\.venv\Scripts\shorts-studio.exe dashboard --demo

# Show the folder of everything the app makes, or choose another one. The Settings page does it too
.\.venv\Scripts\shorts-studio.exe folder

# List the concepts and check their settings
.\.venv\Scripts\shorts-studio.exe concepts

# Get the latest skills by hand, with the app closed. It also does this at each start
.\.venv\Scripts\shorts-studio.exe skills

# Sign in to Claude with the plan, then check the protections. Only the owner runs these
.\.venv\Scripts\shorts-studio.exe claude login
.\.venv\Scripts\shorts-studio.exe claude check

# Save the Azure key, test it, compare the voices. Only the owner runs these
.\.venv\Scripts\shorts-studio.exe voice key
.\.venv\Scripts\shorts-studio.exe voice check
.\.venv\Scripts\shorts-studio.exe voice compare

# Sign in to TTSForFree, test it, then let Claude choose the voices (auto). Only the owner runs these
.\.venv\Scripts\shorts-studio.exe voice login
.\.venv\Scripts\shorts-studio.exe voice check ttsforfree
.\.venv\Scripts\shorts-studio.exe voice use auto

# Install Remotion, which draws the animated texts, or test it. The app also installs it at start
.\.venv\Scripts\shorts-studio.exe texts install
.\.venv\Scripts\shorts-studio.exe texts check

# Install ACE-Step, the AI model that makes the music (13 GB), or test it. Close the app first
.\.venv\Scripts\shorts-studio.exe music install
.\.venv\Scripts\shorts-studio.exe music check

# Check before every commit; GitHub runs the same checks on Windows
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pytest
```

`tests/conftest.py` blocks the internet, Azure, TTSForFree, the real key store and the owner's real folder in every test. Do not work around it.

## Architecture rules

- Python 3.15 app, Blender for 3D, small web dashboard. Scripts that run inside Blender must work with its own Python, 3.13.
- The app runs natively on Windows 11. Give commands for PowerShell.
- **Nothing that the app makes is saved in this repository**: videos, database, skills, concepts, universes and 3D parts are all in the folder that the owner chose, `F:\Videos\Shorts-Studio` at first. Get it from `folders.current()` or `moving.ready()`, and in a step from `job.folder.parents[3]`. Never write a default that points into the project. A move copies, checks, switches, then deletes only what was checked: never change that order.
- One shared pipeline. A concept is a plug-in with its own prompts, video template and scoring rules, and its `concept.toml` declares the steps it uses. The pipeline never contains concept-specific code.
- The owner can ask for a new concept in the dashboard, with a wish or without one. Claude only writes its texts: `concept_step.py` writes the files, always adds the fact check to a series about the real world, and never replaces a concept. The app installs it in `concepts/` of the owner's folder after the approval.
- The shared 3D kit is neutral. Nothing in it, in a concept's prompts or in its style guide may belong to one time, country or story: Claude builds those for each video. `tests/test_neutral_kit.py` checks it.
- Parts of approved videos live in `universes/<id>/parts` of the owner's folder, with a country, a town and years. Only `parts.py` decides which story gets them. Never name a part that does not match in a prompt, and never widen this rule: a story once got the parts of another time.
- A look is more than a surface: its models, colors, set, light and camera. The owner first gets one strong picture of each look, and only the one that they pick is developed. The approved picture is saved with the style as `sample.png`, the level that later videos must reach. It shows one story, so every prompt that names it says never to take its things, place or time.
- Ideas for a look also come from the web. The Claude that searches can run nothing, the app itself gets the picture of each page, and only words go on to the one that builds. Pictures from the web are deleted after they were described.
- Saved styles live in `universes/<id>/styles/<version>` of the owner's folder. Never change or delete a version: add one with `styles.save`. A video keeps the version of its shot list, so always take the style from the concept that the step gets. Never add a fixed list of styles to the app.
- A concept uses the universe that its `concept.toml` names, or `universes/<concept id with dashes>`. If it has none, its first video proposes one with the `universe-architect` skill. The app never replaces an installed universe: it changes only through the skill. The one exception is `style_rules.py`: for a new saved style, Claude rewrites only the visual rules, the skill's script checks and releases them, and the old version goes to `backups/universes`. Never let it touch the anchors, the prohibitions or the story. For real events, a universe decides how they are shown and never adds a fact.
- The owner's examples of a look are described by a Claude that can only read files. Only its words reach the one that runs commands, and an example never appears in a video.
- Looks are compared side by side, twice, and the judge never learns which one is the current look: scores alone change from one time to the next.
- Claude writes the universe as text and runs nothing. Only `universe_tool.py` runs the skill's script, with fixed commands.
- Claude, voice, 3D engine and YouTube each sit behind a replaceable module. Only that module's adapter may call the outside tool.
- Claude runs through `claude -p` on the owner's plan. Never use a paid API key, and never pass `--bare`, which ignores the plan login. Start it with an allowlisted environment and its own settings folder, as section 6 of the plan describes. Never claim the app prevents all paid usage: usage credits are an account setting it cannot control.
- Only the 3D work of `scene_work.py`, `rough_scenes.py`, `part_work.py` and `looks.py` may run commands, through `ClaudeCode.work`. By the owner's decision it is not restricted on their computer. Never give it a tool that reads web pages, and never give commands to a step that reads them.
- The 3D work has no time limit, and the app's plain scenes never replace it. If it fails, the step stops, keeps the work and says why.
- Every question to Claude that uses a skill runs inside `skill_log.at_work`, so the owner sees the skill, its task and what it delivered.
- Only simple tasks use the lighter model: `light=True` in `skill_log.TASKS`, or `usage.light()`. Never the facts, the script, the shots, the 3D work or the art director.
- What Claude used has a value in dollars, which is Claude Code's estimate at the prices of the API. The owner has a plan, so never write that they paid it, and never show an unknown value as zero.
- Never send Claude the same page twice in one question, and never more of the universe than the task needs: voices and sound get `universe.SOUND`.
- Saved work of Claude is found by its question without the skills and the lessons (`lessons.without_advice`): new advice never throws away finished rounds. Each round is saved as soon as it is done.
- The art director judges in its own conversation and can only read files. The one who builds a scene never scores it. Its criteria are in the `art-director` skill, plus a motion score with the `motion-video-design` skill, and the look is in the concept's `art_direction/<style>.md`.
- Every question to Claude shows in the side panel of the video's page: `chat.py` keeps the conversations. Show their text as plain text, never as HTML, because it can come from web pages.
- `videos/<id>/publish` is only for what gets posted, in the format that Flight-Studio and Sim-Pilot share. The media studio skill owns it: only its script checks `<id>.json` and writes the text beside it. Keep the fields that the app does not know, and never write over a `posted.json` that it cannot read. The attempts of the publish step are in `upload/`, from `attempt_folder`.
- Every step saves its result and can be retried on its own. An interrupted upload becomes `unknown`: check the channel for the video before allowing a retry. Every change to a step goes through `store.py`; never change the tables directly.
- The voice comes before the shot list, because it sets the shot lengths. A note on the texts or the sound must never start the 3D work again. The owner approves the storyboard before any long 3D work, and a low-resolution preview before the full render. Never make them wait for hours without a picture.
- No voice is a default: `casting.py` lets Claude choose the narrator of each series and every character. Never add a fixed or preferred voice. Another service speaks only after `VoiceUnavailable`, which means that nothing was paid.
- Voice: edge-tts for drafts only, Azure AI Speech on the free F0 tier or TTSForFree's natural voices for published videos. Never add a tool to the list in `ttsforfree.py` that publishes or uploads. The code refuses a full render or a publication with a draft voice. Cache audio and count characters per month.
- Claude writes a text design as code and runs nothing. Only `remotion_engine.py` runs Remotion. `guard.mjs` reads the code first, and the page that runs it reaches no other address: never weaken either. A design shows only the texts that the app gives it, and `Checker.tsx` measures every picture.
- Claude chooses the music, and no sample waits for the owner. The music of a series changes only through the owner's note, and "no music" is always respected. A prompt for music never names an artist, a song or a film. Never say that the app or Claude judged a sound by ear. The voice always stays above the music and the effects.
- Only `music_model.py` starts ACE-Step, one process for each piece and always offline. Its files keep a fixed version and a checksum. Its Python 3.12 stays in `music-model/` and is never installed in Windows.
- Keep all text in per-language files, never inside Blender scenes.
- Every dashboard action is a `POST` protected against requests from other websites (CSRF).
- Rendering runs on the owner's computer or a rented GPU, never in a cloud thread. Default to EEVEE, 1080 × 1920, 24 fps; Cycles is optional.
- The graphics card has 6 GB of VRAM. Keep scenes to 5 GB at the peak: instanced models, 1K to 2K textures, stylized smoke, short simulations baked once. Run one GPU job at a time, and make renders resumable.

## Content rules

- At least two reliable, independent sources per factual claim. The app opens them and finds each passage itself; never trust a source or a quote that only Claude has seen.
- A graphic shows only names and figures copied from a confirmed claim. The app computes every length and distance.
- Every script line links to a claim or is marked "not a fact". Show both, with sources, at script approval.
- Characters speak only in a concept with `dialogue = true`. A real person only says words copied exactly from a checked passage.
- A script tells one version of the story. A small source note names its author on the screen during the whole video, so the voice never talks about sources.
- Facts win over the story. A script that the editor improved passes the same checks again, or the proven version before it is kept.
- Label legends and disputed facts. Never invent quotes or dates.
- Imply violence, don't show it.
- Each video needs a distinct story, not a reworded copy.
- Every video description says that the voice is synthetic. Only a concept without a voice, such as a marble race, leaves it out.
- Every downloaded model is listed in `assets/README.md` with its licence, and has its credit in `kit.toml`.

## Working rules

- This is a Short AI factory, not a classical studio app: Claude and the skills produce, check and repair the videos, and the owner only steers and approves.
- The app must be as autonomous as possible. The owner approves; the app does the work.
- Claude or a skill finds and corrects a problem first. Then the page shows what changed, who asked for it, why, and the picture before. The owner may ask for something else in words, and that work also goes to Claude or a skill. Do not add menus or forms for editing by hand.
- A new stop for the owner is only allowed before something long, costly or impossible to undo. Elsewhere, show the result and go on; stop only if the reviewer is not satisfied.
- The app must learn from its mistakes. A mistake that can be measured gets an automatic check or a test in the same pull request; the others become lessons that Claude gets for later videos. A new prompt for Claude must include `lessons.for_prompt`. Look at the lessons marked `app` before changing the 3D kit.
- Work in small steps. Run the tests before saying something is done, and say plainly what was not tested.
- One branch and one pull request per feature. Never push straight to `master`.
- Never commit passwords, tokens or keys. They go in Windows Credential Manager.
- Ask the owner before publishing a video, spending money or deleting data. This includes moving Azure to a paid tier, buying TTSForFree credits, renting a GPU and deleting temporary frames.
- Automated tests never call Claude, edge-tts, Azure, TTSForFree, YouTube or any paid service. They use the fake version of each module.
- The owner is new to development: explain choices in plain words and give exact commands.

## Blender skills

`.claude/skills` holds copied skills. The `blender-*` ones are for writing and checking Blender scripts: you and the 3D work of the app both use them. `ttsforfree` is copied too: the app gives its rules to Claude to choose voices, and never runs its script. The `remotion-*` ones are for writing text designs, at the same version as `remotion/package.json`. The owner's own skills, `art-director`, `music`, `motion-video-design`, `screenwriting-storytelling` and `universe-architect`, are never copied here: `.claude/settings.json` subscribes to the Claude-Skills repository, and `skills.py` downloads it into the owner's folder when the app starts. Change them in that repository. Read `.claude/skills/README.md` before running their tools. This file and the technical plan win over them.
