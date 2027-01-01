# Technical plan

Status: approved on 29 December 2026. Outside facts were checked on 29 December 2026; links are at the end. Anything not confirmed is marked as such.

## 1. What we are building

One app that takes a video from idea to published Short, then uses the results to choose better ideas. The owner approves the important moments in a web dashboard; the app does the rest.

**The app is as autonomous as possible** (owner's decision, 29 December 2026). A step that needs the owner's hands, and not only their approval, is a gap to close.

Videos are in English first. Text is kept separate from the 3D scenes so translations can be added later.

Not in scope for now: several users, a hosted version, translations, other platforms than YouTube.

## 2. How it fits together

```mermaid
flowchart LR
    D[Web dashboard] --> P[Pipeline]
    P --> DB[(SQLite database)]
    P --> F[Files on disk]
    C[Concept plug-in] --> P
    P --> M1[Claude module]
    P --> M2[Voice module]
    P --> M3[3D module]
    P --> M4[YouTube module]
```

| Part | Choice | Why |
|---|---|---|
| Language | Python 3.15 | The latest version. Scripts that run inside Blender must work with its own Python, 3.13 |
| Database | SQLite | One file, no server to install |
| Dashboard | FastAPI with server-rendered pages | Small, all Python, no separate front-end project |
| 3D | Blender 5.2 LTS with EEVEE, run without its window | Supported until July 2028; EEVEE is Blender's fast renderer |
| Editing | FFmpeg | Free, scriptable, handles captions and audio |
| Animated texts | Remotion 4.0.553 with Node.js | Turns code into transparent pictures. Free for an individual |
| Tests | pytest, run on Windows | Same system as the owner's computer |

### The owner's computer

The app runs directly on Windows, without WSL or Docker. All commands are given for PowerShell.

| Part | Value | What it means |
|---|---|---|
| System | Windows 11 Pro 64-bit, build 26200 | |
| Processor | Intel Core i7-7700, 4 cores / 8 threads | Meets Blender's minimum of 4 cores; 8 are recommended |
| Graphics card | NVIDIA GeForce GTX 1660 Ti, 6 GB VRAM, driver 621.47 | VRAM is the limit; Blender recommends 8 GB |
| Memory | 64 GB | Plenty |
| Free disk | At least 800 GB | Enough to bake simulations and keep scene files |

VRAM is the graphics card's own memory. A scene that does not fit renders very slowly or fails.

**Does Blender 5.2 LTS support this card?** Yes. The one-shot test in section 9 ran on the real machine with Blender 5.2.6, in both EEVEE and Cycles.

### The look of the dashboard

The owner judges pictures here, so the pages look like a grading room: neutral grey walls that do not change how colours are seen, in light and dark.

- Colour is a pencil mark with one meaning. Yellow is the owner: what waits for them, and what they said. Blue is Claude: what it does, and what it corrected. Red is a problem. Green is only for the dots in the bar, when something is connected. Nothing else has a colour.
- The bar at the top stays in view, and on the page of a video so does the timeline of its steps, under it. The timeline is a row of tabs: each step has one, with what it made and its earlier attempts, and Skills is the last. The step where the video is now opens by itself, holds the decision, and the page goes on to the next step with the video. On a small screen the row slides sideways, and the tab of that step never leaves the screen. On the first page, tabs separate the videos by who has to act.
- The bar has one button for Claude, with a dot: green if Claude is signed in, red if not. On the page of a video it opens the chat, which gives the reason of a problem; on the other pages a click shows it. Beside it, a server icon without text has the same dot, for the app itself. `connection.py` asks Claude Code once a minute, in the background, which costs nothing.
- The bar has a full screen button. A browser leaves the full screen when it opens another page, so `fullscreen.js` opens the next ones in a frame that fills the first.
- `tabs.js` runs all the tabs, and the address remembers the choice, such as `#step-voice`. An address without a choice shows what happens now.
- Long lists fold: the earlier attempts of a step, the lessons, what Claude did. A decision or a warning never does.
- `icons.html` holds the icons, drawn for this app. Every step has one under its own name, and a word always goes with an icon, on the screen or for screen readers.
- The videos are posters. A poster shows the first shot in its newest version, or only the title until there is a picture.
- On a video's page, the result is on the left and the decision stays in view beside it: one text field, then "Ask Claude to change it" or "Approve".
- Words that the viewer hears are in a serif typeface (Sitka); everything else is not. All typefaces come with Windows 11, so nothing is downloaded.
- `video.html` puts the page together: `approve.html` is the decision, `now.html` every other state, `steps.html` the tabs of the steps, and `result.html` picks how the result of each step is shown.

## 3. The pipeline

These are all the steps the app knows. A concept declares which ones it uses (section 5).

| # | Step | Result saved | Owner approval |
|---|---|---|---|
| 0 | Concept, only to create a new one | The new series: what it is about, its look, prompts and scoring | Approve it, once |
| 1 | Market study | Topics and competitor notes | |
| 2 | Universe, only until the concept has one | The world of the series, checked, with its packages | Approve it, once per concept |
| 3 | Idea | Scored story ideas | Pick the idea |
| 4 | Fact check | Claims with their sources | |
| 5 | Script | Narration, what characters say, and on-screen text, line by line | Approve the script, with its facts and sources |
| 6 | Voice | Who has which voice, the audio, and the time of each word | |
| 7 | Shot list | Shots, camera, objects, and lengths taken from the voice | |
| 8 | Storyboard | One quick picture per shot, with simple versions of the places, clothes and things, joined with the voice as a video | Approve the pictures, or ask Claude for changes |
| 9 | Texts on screen | Claude's design of the captions, countdown, source note and extra words | |
| 10 | Soundtrack | Music and sound effects under the voice | Nothing. The owner can change it afterwards |
| 11 | Preview | Low-resolution video with voice and captions | Approve the preview |
| 12 | Full render | Image frames per shot, at full size | |
| 13 | Edit | Final video with voice and captions | |
| 14 | Publishing details | Title, description, altered-content answer, audience setting | |
| 15 | Final approval | Decision and notes | Approve the video and its publishing details together |
| 16 | Publish | YouTube ID and schedule | Confirm the upload |
| 17 | Analytics | Daily results and retention | |

Until phase 5, step 1 is replaced by a theme the owner types in, such as "ancient Rome".

The idea step asks Claude for five stories, with a mark and a reason for each scoring question. The app calculates the scores from the concept's weights. Claude also receives the titles of the videos already chosen and the ideas already suggested, so that it proposes something else. Ideas are suggestions from what Claude knows, without a web search; the fact check comes after the owner's choice.

The voice comes before the shot list because the narration decides how long each shot lasts. Without a voice step, the lengths come from the concept.

### Saving and retrying

- A step is `waiting`, `running`, `needs_approval`, `done`, `failed` or, for publishing only, `unknown`.
- Each try is a new **attempt** with its input, output, error and timing. Old attempts are kept.
- `waiting` means that the worker will run the step as soon as the earlier ones are finished. A step that failed stays `failed` until the owner asks for a retry. When the owner refuses a result in the dashboard, that retry is part of the refusal: the step that makes the result runs again at once with their note.
- Retrying a step marks the later steps as out of date. They are not deleted, and the worker runs them again in order, stopping at each approval.
- A worker runs one job at a time, and a lock stops a second copy of the app from working on the same videos, so there is never more than one job on the graphics card.
- If the app stops mid-step, that attempt becomes `failed` at the next start and can be retried. There are two exceptions: the storyboard, the preview, the full render and the edit go on by themselves, and publishing becomes `unknown`.

### Publishing never happens twice

1. Before uploading, the app saves the attempt and puts a short unique code in the video's description.
2. If the upload is interrupted, or its result was never received, the attempt becomes `unknown`, not `failed`. So does any unexpected error while publishing; only an error that is certain to come before the upload counts as `failed`.
3. An `unknown` attempt has no retry button. The app first looks for the code among the channel's uploads, private ones included.
4. If the video is found, its ID is saved and the step is `done`. If it is not found, the owner sees what was checked, looks at the channel in YouTube Studio and confirms before a retry is allowed. A new upload can take time to appear.
5. If the check itself fails, the attempt stays `unknown`.

A video that the owner posted by hand is never uploaded either: the app reads `posted.json`, described below, before each confirmation.

Publishing is never retried automatically. Each try needs a new confirmation from the owner. Once a video is published, the steps before publishing are locked: a new version is a new video.

### Rendering on this computer

- Default: EEVEE, 1080 × 1920, 24 frames per second. A 35-second video is 840 frames. Cycles, the slower and more realistic renderer, is an optional setting.
- Scene budget: 5 GB of VRAM at the peak, including what Windows uses. This leaves a margin under 6 GB. The one-shot test peaked at 2.9 GB.
- To stay within it: repeated objects are instances of one model, textures are 1K to 2K, and smoke is stylized rather than a heavy simulation.
- Simulations are short, baked to disk once and reused by the preview and the full render.
- Each frame is saved under a temporary name, then renamed when complete. After a stop, a new attempt keeps the finished frames if the scene and settings are unchanged, and renders only the missing ones.
- Long renders can run overnight. The app keeps Windows awake while rendering, and shows how many pictures are made and about how much time is left.
- `Ctrl+C` stops a render at once, and closing the window stops Blender too. The preview, the full render and the edit go on by themselves at the next start; other steps wait for the owner. A picture cut off by a power failure is made again.
- The full render starts only if the video has the official voice, the disk has enough space, and the 3D parts are still those of the approved preview. Otherwise the step says what to do.
- Each shot renders separately, so one bad shot does not mean rendering the whole video again.

### The files to post

Since 1 January 2027, Shorts Studio, Flight-Studio and Sim-Pilot hand over their finished videos in the same way. The media studio skill owns the format, `publish/1`, and describes it in `references/publish-layout.md`.

- When the owner approves a video, the app copies it to `videos/<id>/publish/videos`, with `short-<name>.json`, which holds the title, the description, YouTube's answers and the credits. The skill's script checks this file and writes the same as a text to read. If anything fails, the video is not approved yet, and the page says why.
- The name comes from the story and stays when the title changes. Approved again, the files are replaced. What another app added stays only if the video is the same.
- `posted.json` says where and when a video was posted, and which render it was. Only the owner's click changes it until the app uploads by itself. The upload step must then write its mark there too.
- It names only YouTube, because the app writes words for no other site.
- The attempts of the publish step are in `upload`, and not in `publish`.

### Cleaning up

After a video is published, the dashboard offers to delete its temporary frames and shows how much space that frees. Nothing is deleted without the owner's click. The final video, scene files, voice audio and database records are kept. Simulation bakes are kept too, unless the owner chooses to delete them.

### Text and translations

- Narration, captions, on-screen text, title and description live in one text file per language, such as `text/en.json`. Shots refer to a line by its identifier.
- Words are added during the edit, never modeled into a Blender scene.

### The edit

- FFmpeg joins the full-size pictures, the voice and the texts. The preview uses the same code, so both have the same captions at the same moments.
- The sound is brought to -14 LUFS, about the level YouTube plays at, and the colors are marked as BT.709 so that every player shows the same ones.
- The app then measures the finished file: a wrong size or length stops the step, and a black moment or a voice that is too quiet or too loud is shown to the owner.
- The voice comes with the soundtrack of its own step (section 5). A video made before that step has only the voice.
- A translation will need its own voice, and its length will differ. The scenes are reused, but some shots may need new lengths and a new render.

## 4. Data

| Table | Holds |
|---|---|
| `projects` | One row per video: concept, theme, title, language |
| `steps` | State of each step of each video |
| `attempts` | Every try of every step, including the voice service or render settings used |
| `checks_by_hand` | Unproven claims that the owner confirmed, and where they checked |
| `approvals` | What was approved, when, which attempts, which item if there were several, and which step a refusal is for |
| `lessons` | What the owner's notes and the art director teach for later videos, with where each one comes from |
| `voice_usage` | Characters sent per service, voice and month |
| `claude_talks` | Every conversation with Claude: its video, step, attempt and task, when it started, how long it took and how it ended |
| `claude_models` | What each model used in a conversation, in tokens, and its value at the prices of the API |
| `claude_waits` | When the limit of the Claude plan stopped a step, and until when |
| `publications` | Unique code, YouTube ID, schedule, publishing details, status |
| `metrics` | Results per video per day |
| `retention` | Audience retention along each video, with the date read |

The current step is not stored: it is the first step that is not finished. Tables are added by the pull request that first uses them. Story ideas, claims, sources and script lines have no table of their own: they are the results of their steps, and the approval records which idea was chosen.

**Everything the app makes is in one folder outside the project** (owner's decision, 31 December 2026): the database, the large files, the downloaded skills, and the concepts and universes with their 3D parts. The owner chooses it on the Settings page. At first it is `F:\Videos\Shorts-Studio`. In this plan, `data/`, `concepts/` and `universes/` are in that folder; `data/` means the folder itself. Git keeps no copy, so the owner backs it up. The copies of two concepts in `tests/` are only for the tests, and a change to the real ones does not reach them.

- The choice is in `%LOCALAPPDATA%\ShortsStudio\settings.json`. If the folder is missing, the app stops and names it. It never starts an empty one in its place.
- Another choice moves the files at the next start, before the database is opened (`moving.py`). The app copies them, compares every copy, corrects the saved paths in the copy, and only then uses the new folder. After that, it deletes exactly the files that it checked. A move that was cut goes on at the next start.
- Tested on 31 December 2026 on a copy of the real files: 1.1 GB took 9 seconds.
- `kits/`, `remotion/`, `pronunciations/` and `assets/` stay in the project, because the app does not make them.

The database stores the paths of the large files. An approval belongs to exact attempts: if the script, video or publishing details change, they must be approved again.

## 5. Concept plug-ins

```
concepts/last_60_seconds/      in the owner's folder
  concept.toml     name, summary, look, steps, length limits, format
  prompts/         one file per Claude step
  art_direction/   the style guide of the look, such as stylized.md
  scoring.toml     scoring criteria and weights
  template/        caption style, intro, ending, music rules
kits/neutral/      shared by all concepts and universes
  kit.toml         what the shots may show: places, models, actions, lights
  places.py ...    the same in 3D: places, people and things, and moves.py for the actions
```

A concept that needs parts of its own, such as a marble race, may have its own `kit.toml` and `kit/` instead.

Each part is added by the pull request that first uses it: the prompts with the Claude steps, the kit and template in phase 2.

**The look** is a setting of each concept, `style`: `stylized` (toys with big heads) or `realistic`. The owner chose realistic people for Last 60 Seconds on 29 December 2026, then a cartoon look (`stylized`) on 30 December 2026. Its universe says so since version 2.0.0. Only the drawing is a cartoon: places, clothes and things stay true to the facts. Each look has its own file in the kit, `stylized.py` or `realistic.py`, with the same models and actions, so a shot list works with both. A saved style of the universe, below, replaces it.

**Saved styles** (owner's request, 31 December 2026: better pictures, without a fixed list of styles). A style that is only words is made up again for every video, so a universe can keep one as code, in `universes/<id>/styles/<version>`:

- `style.json` has its name in free words, one sentence, the style guide, the kit's people that it starts from, whether a viewer could take it for real (`lifelike`), and a few settings of the picture: how light becomes color, contrast, exposure, reflections, and `hold`, how many pictures in a row stay the same, as in stop motion.
- `style.py` is optional. Blender runs it after Claude's 3D work, in every shot and every try, so it finishes the materials and the light of all videos in the same way. Held pictures are copied, not rendered again.
- A version is never changed or deleted. `current.json` names the one that new videos get, so going back is only another choice.
- **A video keeps the version that its shot list was made with**, also when its shots are planned again. A video from before the first saved style keeps the look that it had.
- 3D parts are offered only to the style that they were made for, by its `id`. An improved version keeps the `id`, so it keeps the parts.
- `styles.py` checks everything, also that no word belongs to one time or story. Without a saved style, nothing changes.
- The Universes page makes and changes them: see "New looks" below, and phase 2c.

**Where the people come from**

- The man and the woman are built on MakeHuman bodies, which are free of rights (CC0). They are the average of MakeHuman's shapes, so they come from nowhere in particular. `tools/people/make_body.py` made the small files in the kit. Their skin, hair and plain gray clothes are code.
- `actors.py` moves them with the poses of `moves.py`.
- No downloaded model is used today. If a kit uses one, its author must be in the description of every video that shows it; the publishing details step adds it from `kit.toml`. The file stays in `assets/`, which Git ignores.

**The kit is neutral** (owner's decision, 30 December 2026). The first kit was made for a story about ancient Rome, but every story of the concept got it, so a story about London was planned and drawn with a toga and a palace. The Roman parts were deleted; Git's history has them.

- `kits/neutral` shows no time and no country: a plain man and woman, two gray blocks, open ground, an empty room and four lights. They give positions, movements, sizes and light. A test refuses any word of a time or a place in what all stories share.
- The shot list says in `sets` what each real place is, and in `who` what each person and thing is. The code refuses a shot whose set is not described.
- Claude builds these before the storyboard (`rough_scenes.py`), then finishes them for the preview.
- A shot list that was planned with an older kit is not drawn: the app asks to run the Shot list step again.

**Parts of earlier videos** (owner's decision, 30 December 2026). The neutral kit alone would make Claude build London in 1923 again for each story. So the universe keeps good parts, in `universes/<id>/parts/<part>`: the code, a picture and a label.

- The label has a country, a town (empty if the part was common in the whole country) and the first and last year, at most 100 years apart. The shot list gives the same for the story, as its `setting`. `parts.py` compares the two, not Claude. A part that does not match is never named in a prompt, so the Roman mistake cannot come back.
- Before the final approval, `part_work.py` lets Claude take at most six parts out of the finished code, with the same permissions as the 3D work. The country and the town come from the shot list, never from Claude. Blender builds each part alone and makes a picture; what does not work after two repairs is left out.
- The owner sees the pictures with the finished video. Approving the video saves the parts; one that exists is never replaced. If this work fails, the video goes on without it and the page says why.
- Claude copies the code of a matching part into its own `scene.py`, for the storyboard and for the preview. So an old video never changes when a part does.
- To forget a part, delete its folder. A concept without a universe keeps none.
- **Not measured yet:** how good the parts are, and how much of the Claude plan this uses.

**The kit** is mostly code, not Blender files: places and things are built from simple shapes when a shot is rendered, so they stay small and can be reviewed in a pull request. `moves.py` holds the movements as plain numbers and is tested without Blender. `src/shorts_studio/blender/shapes.py` has the modelling tools that all kits share, and `stage.py` builds one shot: it places the cast, then tries camera positions from the front to the back and keeps the best view that nothing hides. Someone who is hidden from the front turns a little toward the camera. Movements carry on from shot to shot: who knelt stays down.

**Claude's 3D work** (owner's decision, 29 December 2026: Claude runs Blender with no restriction). If a concept says `claude_builds = true`, Claude improves the scenes before the preview:

- Claude gets the shot list, the facts, the look, the lessons and the Blender skills of `.claude/skills`. It works in `data/scenes/<video>`, writes `scene.py`, renders tries, looks at them and corrects them, without asking. `stage.py` runs that file in every shot, for the preview and the full render.
- **The risk, accepted by the owner:** this code can do on the computer whatever the owner's account can: change or delete files, read saved keys, use the internet. The app does not prevent it.
- What stays: the plan login is checked as before, and paid keys are not passed on. This work gets no web pages, and the steps that read web pages cannot run commands, so a page cannot give orders to Claude's commands directly.
- The app builds every shot with the new code before using it. Claude gets three tries to correct code that does not run, and one to correct what the automatic check measures, such as two people in the same place. If the code still does not run, or stops during the preview twice, the step fails and says why. **The app's own plain scenes never replace it** (owner's decision, 30 December 2026): they cost half an hour and nobody wants them. The work stays in its folder, and the next try goes on from it.
- The kit is only the start. Claude gives each person an own face, hair and clothes, and builds the movements that the shot list describes, first what is under "missing".
- Each preview keeps its own copy of `scene.py`, and the full render uses the copy of the approved preview. The same question is not asked twice, so a retry costs nothing.
- A session has **no time limit** (owner's decision, 30 December 2026, after a limit of 90 minutes threw away good work). Only closing the app stops it, and it goes on at the next start. The app cannot notice a session that is stuck. The art director can ask for two more sessions. This uses more of the Claude plan than any other step. `claude_builds = false` turns it off.

**The art director** (added on 30 December 2026) looks at Claude's 3D work before the preview is rendered, so that a weak picture costs minutes and not hours:

- Blender makes 5 to 13 small pictures of every shot, at equal distances in time. The art director opens the first, the middle and the last, and a strip with all of them to see the movement. A separate Claude conversation, which can only read files, does this. It does not see what the artist says about the work.
- It gets the concept's style guide, `art_direction/<style>.md`, and the scorecard of the owner's `art-director` skill. The shot list and the 3D work get the style guide too.
- It scores seven things from 1 to 5: hook, composition, light, look, readability, continuity and motion. The app decides: every score must be at least 4. Otherwise the artist gets the fixes.
- It looks at most three times, so there are at most two corrections. Then the version with the best scores is used, and the preview page shows the scores and what is not solved.
- If it cannot answer, the 3D work is used anyway and the page says so. Each round is saved, so a pause at the plan's limit loses nothing.
- What a fix teaches for other videos becomes a lesson for the 3D work, but only when the owner approves that preview. The Lessons page shows where it comes from.
- It cannot judge rhythm, small shaking or sound, and it does not check facts. The owner still watches the preview.
- **Not tested yet:** how good its judgement is on real videos. Compare its scores with the owner's opinion on the first ones, then correct the scorecard.

**The owner's skills** come from the Claude-Skills repository, and this project keeps no copy of them (since 30 December 2026):

- `.claude/settings.json` subscribes to it. Claude Code follows that file by itself when someone works on the project.
- The app's own Claude loads no plugins and no settings files, for safety. So the app downloads the repository named in that file into `data/skills` each time it starts, or with `shorts-studio skills`, and sends the pages that a step needs.
- A new version is used only if every page that the app needs is there and the scorecard still asks for the same scores. Otherwise, or without internet, the version before is used and the window says so. Without any version, the steps that need them stop and explain why.
- The skills change only when the app starts, never during a step. If a video's 3D work was paused and the skills changed since, Claude looks at that work again.
- The tests use short pretend pages. GitHub also checks the real ones, so a change that the app cannot use is seen early.
- The third-party `blender-*` skills stay copied at a fixed version, because they contain scripts that run on the owner's computer.

**Storytelling** (added on 30 December 2026) comes from the owner's `screenwriting-storytelling` skill:

- the story finder gets its page about drama, the script its pages about short videos and drama, and the shot list its page about pictures that tell a story;
- a **script editor**, a separate question to Claude, reads each proven script once and gives at most three notes on the story. The writer answers them, and the new version passes the same rules and the same fact review. If it does not, the proven version before it is used;
- our rules win over the skill. It refuses any violence, even as backstory, and asks to replace it by another event. That would be false history, so real events are named and only suggested, as before.

This adds one question to Claude for a script that needs no change, and usually three for one that does. Not tested yet: whether the scripts are really better with the real Claude.

**The art director also reads the shot list** (added on 30 December 2026), before any 3D work, because a plan where nobody moves costs hours once it is built. It is a separate question to Claude, with the scorecard and the pages about pictures and camera. It gives at most five notes, and Claude corrects the plan once. If the new plan breaks a rule, the plan before it is used. The app itself refuses a plan with two people at spots that are too close; `too_close` in `kit.toml` lists them.

**Skills at work** (added on 30 December 2026): each video's page lists every task that a skill does, from the ideas to the title: which skill, its state, and what it delivered. `skill_log.py` holds the list of tasks. Each attempt writes `skills.json` in its folder while it works. Two kinds of proof are different: the pages of the owner's skills are part of the question, so Claude always gets them; for the 3D work, the page also names the skills that Claude opened itself, read from the events of Claude Code. Opening a skill does not prove that it was followed: the art director judges that from the pictures.

What the owner types to start a video, such as "15 seconds, 3 shots", also reaches the script and the shot list. Not tested yet: how much better the videos become with the real Claude.

**Motion design** (added on 30 December 2026) comes from the owner's `motion-video-design` skill. It is used in three places:

- the shot list gets its pages about the camera and about cuts, below our own rules, the kit and the style guide;
- the 3D work always gets its pages about animation and timing, and can open the whole skill;
- the art director gets its pages about the camera and about animation, for the motion score.

The design of the texts gets its pages about animation and timing too.

**Animated texts** (owner's decision, 31 December 2026): Claude designs the captions, the countdown, the source note and the on-screen words of each video, with Remotion and its skills. Small graphics come from checked facts.

- A design is one file of code. Claude writes it and runs nothing; the app runs it. The project in `remotion/` holds the app's own design, `Standard.tsx`, which is used when a design by Claude fails.
- **The `texts` step** comes after the storyboard is approved. Claude sees the pictures, the texts with their times, the look of the series, the kit, and pages of the skills. It has three tries to pass the automatic checks. Then the art director judges the texts over the storyboard, in a separate conversation, and asks for at most two rounds of corrections. The best version is used. It is not a new stop for the owner: they see it in the preview.
- **The texts know where the faces are.** Blender notes the place of each face and thing on the screen for every picture (`places.jsonl`, beside the pictures). Claude's own 3D code marks a head or a thing with `face_of` or `seen_as`. The design is made with the places of the storyboard, one per shot. The preview checks it again with the real ones: if a text covers more than a fifth of a face, Claude moves it, and the page says so. The edit uses exactly the design and the places of the approved preview. A face is a square around the middle of the face, also when the person turns away. Tested with the real Blender on 31 December 2026, in both looks.
- **Graphics from checked facts** (`graphics.py`): a date, a timeline, a comparison of sizes or a map. `graphics` in `concept.toml` lists the kinds that a series may use; a series without a fact check may have none. Before the design, Claude may choose one or two, each linked to confirmed facts. The app refuses any name or figure that is not word for word in the fact, converts the units, and computes the lengths, the distances and the map. A graphic that is refused twice is left out, and the page says why. The design only gives it a place, colors and a font, because the drawing belongs to the app (`Graphic.tsx`). The page shows each graphic with its facts and sources.
- **The map** draws the land from Natural Earth (public domain, package `world-atlas`), without borders, because those of today would be wrong for old stories. Claude gives the coordinates. The app only checks that they are in the right country of today, so a place can be a little wrong inside it: the owner must look at the map.
- On a timeline, two moments that are very close are drawn a little further apart, so that their words do not touch.
- If no design passes, the video gets the app's own one, and the page says why. If Remotion itself fails, the step stops.
- **A note on the texts never restarts the 3D work.** When the owner refuses a preview, "Only the texts" sends the note to this step alone, and the next preview uses the same 3D scenes. The preview saves which shot list and storyboard its scenes were made from (`made_from`), to know that they still fit.
- **The series keeps its look** (`series.py`): approving a video saves its design in `data/designs/<concept>`. A design is code (`Design.tsx`) and its settings beside it (`Design.json`): every color, font, size, place and time. The checker also measures a design with the texts of another, pretend video: long words, two characters who speak, no note, a graphic. If it passes, the next video uses the same design with no new code, and the art director still judges it. If the check or the art director finds a mistake, or the owner leaves a note, Claude changes the code.
- **A video may try one other setting** (`trial`): every second video, Claude may change one setting with a reason, and the page says which. The series keeps its usual look, also when that video is approved. `videos.jsonl` notes the settings and the try of each approved video. **Not built:** comparing the results of these videos, because the app does not read any results before phase 4.
- A concept uses this step by naming it, and needs a voice. Videos made before it keep the captions of FFmpeg.
- **Not tested yet**: a design written by the real Claude, so neither how good it looks nor how much of the plan it uses. A question holds about 70,000 characters, and a video needs two if all goes well.
- **Before the code runs**, `guard.mjs` reads it. It accepts a short list of imports, names and drawing elements, and refuses files, addresses, words written in the code, and anything that gives another picture each time.
- **While it runs**, the security policy of the page blocks every other address, the dashboard included, and turning text into code. Tested on 31 December 2026 without the first protection: internet, local addresses, pictures, sockets and `eval` were all blocked. This is still not a perfect wall: the browser runs with the owner's account.
- `Checker.tsx` measures every picture: each text is the right one at the right time, readable, large enough, inside the safe area, and never on another text.
- The pictures are transparent PNG files in `data/texts`, in a folder named after everything that can change them. FFmpeg lays them over the video. Measured on the owner's computer for a video of 30 seconds: 18 seconds for the check, 26 for the preview's size, 37 for the full size.
- Versions are exact, and packages may not run their own scripts. The app installs them at its start when the list changed: about 250 MB, and 305 MB for the browser.
- **Licence**: free for an individual, also for monetized videos made by an automated app. A local render without a licence key reports nothing. Version 5 will change the licence a little: read it before upgrading. A company with more than three employees must pay.

**The soundtrack** (owner's decision, 31 December 2026: music and effects are no longer left out). The `soundtrack` step comes after the texts and before the preview.

- **Claude chooses the music** (owner's decisions, 1 January 2027: no sample to approve first, a music that sounds real, any kind of it). The first video of a series decides in one or two sentences how the music of the series sounds, and gets the directions of the other series so that it differs. This is in `music/<concept>/direction.json`, and only a note of the owner changes it. Each video gets its own piece, described by Claude. The prompt forbids names of artists, songs and films.
- **ACE-Step 1.5** makes the piece on the owner's computer (`music_model.py`, the only file that starts it). Its code and weights have the MIT licence, and its authors allow commercial use of the music. It is always instrumental. It is free, and needs no account.
  - `music install` downloads 13 GB into `music-model/` of the owner's folder: the code at one commit, the weights at one revision, each file checked with its SHA-256, and a private Python 3.12, because ACE-Step does not work with 3.15. The owner accepted this copy, which is never installed in Windows. The app does not start this download by itself.
  - The plan was a local server with a key. A process for each piece is simpler, opens no port and frees the card by itself. It starts the private Python directly, not the launcher of its environment, which would break when the owner moves the folder.
  - Measured on the GTX 1660 Ti (6 GB): half a minute for a piece of 35 seconds, 5.0 GB at the peak, which the script also sets as a limit. Its usual half precision gives a broken sound on this card, so `ace_step/generate.py` uses bfloat16 and full precision for the last stage. A second piece in the same process runs out of memory.
  - It cannot follow the shots or put an accent on a cut. The app changes the volume along Claude's energies, and Claude gives a cut an effect if it needs one. Its shortest piece is 10 seconds, so a shorter video gets a piece that is cut and fades out.
  - The app makes two versions and measures them (`music_check.py`): silence, holes, distortion, an end that comes too early, and how much they fight with the voice. The better one is used. **Nobody heard it**: the page says so, and plays both.
- **The music skill is the backup**, if ACE-Step is not installed or fails. `composer.py` offers all its 22 styles, with another lead instrument or a texture. The skill wants a sample that its user approved; in this app the owner gave this decision to Claude, so the app approves a sample of 4 seconds by itself. The page says which one made the music and why.
- **The owner changes it afterwards**: a button for the other version, a button for no music in the series, and words for the rest. A note on the effects keeps the piece, because Claude must say whether the owner asked for another one. Finished pieces are in `music/pieces`, so nothing is made twice.
- **After the mix, the app measures** how far the voice is above the music, and lowers the music if it is less than 10 dB. An effect more than 26 dB under the rest, or as loud as the voice, goes back to Claude, twice at most, and is then left out. The page shows each change.
- **Series from before this step** get it once, at the start of the app (`soundtrack_upgrade.py`), with a copy of their file in `backups/concepts`. Their videos get it too, unless the owner already approved the preview.
- **YouTube** (its help pages, read on 1 January 2027): AI music must be declared when it is "the main focus of the video", and background music is not named. Declaring does not limit the audience or the income. The publishing details remind the owner that the music is AI-made.
- **Effects** come from `effects.py`: eleven sounds made from numbers, none of which belongs to one time or country. Claude places at most eight, each with a reason. The code checks the plan, and a plan that stays wrong gives a simple sound instead of a stop.
- **The voice wins.** The times of the words are known, so the music goes down 17 dB under the voice before each word, and up to 9 dB under it in the silences. A test measures it.
- A note on the sound goes to this step alone and never restarts the 3D work, like a note on the texts (`OVER_THE_PICTURES` in `steps.py`).
- The app cannot hear, and neither can Claude. The owner listened to six test pieces on 1 January 2027 and accepted them. **Not tested yet**: a whole video with Claude's own choice of music.

**The storyboard** (added on 30 December 2026): the owner must see the pictures before the long work. Two previews took more than two hours each, and about 100 minutes of that was Claude's 3D work, which the owner only saw at the end.

- After the shot list, Blender makes one picture from the middle of each shot, from simple scenes. The owner approves them before Claude starts on the 3D. They show the story, the places, the light and the camera, never the finished look, and the page says so. These scenes still never replace Claude's work.
- **Claude first builds the story** (owner's decision, 30 December 2026): the kit is neutral, so its own pictures would tell the owner nothing. `rough_scenes.py` lets Claude write simple versions of the places, clothes and things in `data/scenes/<video>/rough`, with the same permissions as the 3D work, before the pictures and again after each correction of the shots. Code that stops Blender is repaired, three tries in all; then the step fails and says why, because pictures of gray blocks help nobody. The preview starts from this code. **Not measured yet:** how long this takes and how much of the Claude plan it uses.
- The words under a picture always come from the shot list that it was drawn from, also while Claude corrects the shots.
- Each shot says why Claude chose it, and the page lists what the pictures do not show yet.
- **Claude finds and corrects the mistakes first.** The art director looks at the pictures, in a separate conversation that can only read files, and gets what Blender measured, such as two people in the same place. It gives at most six notes. Claude corrects the shot list under the same rules, and only the changed shots are drawn again. There are at most two corrections; the version with the fewest notes is used, and what is not solved is shown.
- A corrected shot list becomes a new attempt of its own step, marked `corrected_during`, so that everything after it uses it (`Corrected` in `worker.py`).
- The page shows each change: the picture before, who asked for it and why. The owner approves, or says in words what to change, for one shot or the whole video. Claude does it, and the art director looks again. There are no menus to edit a shot (owner's decision, 30 December 2026).
- **The moving storyboard** (added on 31 December 2026): the pictures are joined with the voice and plain captions, each for the exact length of its shot. The owner hears the rhythm before the long 3D work. The art director also gets the times of the shots and a page about editing from the `motion-video-design` skill, and may ask for other lengths. It still cannot feel a rhythm: the owner judges it. If the video cannot be made, the page says so and the pictures can be approved without it.
- Pictures are kept in `data/storyboards`, so only the shots that look different are made again. Drawing takes about 26 seconds per shot, measured on 30 December 2026 on four shots: 103 seconds in all, and 225 without `--quick`. That option of `stage.py` works out only the poses that one picture needs, and gives practically the same picture.
- A refusal goes back to the shot list. When the owner refuses a preview, they choose who gets the note: the shot list, only the 3D work, only the texts, only the sound, or the voices. `REDONE_BY` in `steps.py` holds these choices.
- Videos made before this step do not have it.
- Next: a look test of one finished shot before all the others, which the art director approves by itself and which waits for the owner only if it is not satisfied, a sheet for the project's direction, and a page for the skills.

**The preview** is the whole video at 40% of the size, with the voice, captions, a countdown and the source note. Pictures are kept in `data/frames`, in a folder named after everything that can change them: the shot, the kit's files, the look and the size. So a retry continues where it stopped, and a new shot list renders only the shots that changed. When the owner refuses a preview, their note goes to the step that they choose, which runs again by itself. FFmpeg comes with the `imageio-ffmpeg` package.

**The shot list** uses only the names in `kit.toml`, so the 3D module never receives something it cannot build. Each place has named spots, and each model has a list of actions. The camera choices are the same for all concepts. Things tied to a spot, such as a door, must be in every shot of their place, or they would disappear. Claude also lists what it missed, which shows what to model next. The code takes the lengths from the voice: cuts fall in the silence before a word, each shot lasts 1 to 6 seconds, and lengths are counted in whole frames so that the pictures and the voice stay together. The last picture stays one second after the voice if the concept has room. Shots for a concept without a voice are not built yet.

The pipeline reads this folder and knows nothing about its stories. Each concept lists its steps:

```toml
# Last 60 Seconds
steps = ["market_study", "universe", "idea", "fact_check", "script", "voice", "shot_list", "storyboard",
         "texts", "preview", "render", "edit", "details", "final_approval", "publish", "analytics"]
```

When a concept loads, the app checks its settings and names the file and the mistake. A video keeps the steps it was created with, even if the concept changes later. The rules for steps:

- Steps run in the order of section 3. A concept can leave steps out, not reorder them.
- `idea`, `shot_list`, `preview`, `render`, `edit`, `details`, `final_approval` and `publish` are always required, so no concept can skip an approval of the video.
- `voice` needs `script`.
- Without `fact_check`, no script line and no publishing detail may state a fact about the real world. The stories are then invented: `Concept.real_events` is false, Claude writes and reviews with other rules, and no line can point to a proof.

### New concepts

Built on 31 December 2026, at the owner's request: before, a concept had to be written by hand, so nothing on the screen led to a new series or a new universe.

- The list of concepts on the first page ends with "New concept". The text is then optional: **without a wish, Claude chooses the series by itself**.
- It starts a video that has only the step `concept` and no concept yet. Claude gets the series that exist, the 3D parts of the neutral kit and the pages of the screenwriting skill. It compares three directions and gives the best one, as texts only.
- `concept_step.py` writes the files. The code decides what Claude may not: the steps, the size, the cartoon look, the neutral kit and the start of each prompt, which holds the `$names`. A series about the real world always has the fact check.
- The proposal is checked like every other concept, and may not name a time, a country or a story (`neutral.py`). Such a wish goes in the theme of the first video. Mistakes go back to Claude, for at most three drafts.
- The owner approves, or says what to change. The approval gives the video its concept, its theme and the rest of its steps in one go (`NewConcept` in `store.py`). The worker then copies the files to `concepts/`, and the universe step follows.
- One proposal at a time. An approved concept is never made again or replaced, because other videos may use it.
- A note on a concept never becomes a lesson, like a note on a universe.
- Not tested yet: how good the proposals of the real Claude are. They rest on what it knows, without a look at YouTube, until the market study of phase 5.
- Not built: changing or deleting a concept in the dashboard, and a series without a voice.

### Universes

A **universe** is a world with its own rules: shapes, light, movement, sound and story. Several concepts can share one, and a concept can have none.

- **The app creates it** (since 30 December 2026). If a concept has the `universe` step and no universe, its first video proposes one, before the ideas. Later videos leave the step out. While a proposal waits for the owner, the concept accepts no other new video, so two proposals never compete.
- Claude gets the guides of the owner's `universe-architect` skill, the look, the style guide and the 3D parts. It compares three directions, builds the best one and answers with text only. The app writes the files and runs the skill's own script with Node.js: it checks the universe, gives it version 1.0.0 and makes the packages. Mistakes go back to Claude, for at most three drafts.
- For real events, the app refuses characters, places and objects in a proposal.
- The owner approves it, or says what to change. **The owner's note wins over the look and the style guide of the concept.** If it asks for another style, such as cartoon instead of realistic, Claude also writes a new look and style guide and chooses the kit's people. The app keeps them in `look.json` beside the universe, and from the approval on every step uses them instead of `style`, `look` and `art_direction` of the concept. To go back to the concept's settings, delete that file.
- A refusal's note counts until there is a new result. It is kept when a try fails or waits for the plan, in every step.
- After the approval, the worker copies it to `universes/<concept id with dashes>` before the next step. The app never replaces a universe that is there. Only its visual rules follow a new saved style, as described next.
- **Rules for a saved style** (since 31 December 2026): before the first pictures in a new style, Claude rewrites the visual rules that contradict it, and nothing else: the app refuses a change to the anchors, the prohibitions or the story. The skill's script checks the result and gives the new version. The old one is kept in `backups/universes`, and the Universes page shows each change, why, and the rule before. A video in an older style is told that its own style wins over these rules.
- Later changes go through the skill in Claude Code, which also gives the new version. Changing an approved universe in the dashboard is not built.
- Several concepts can share one with `universe = "<id>"` in `concept.toml`. The `concepts` command and the dashboard show it.
- The app reads three packages that the skill makes: `screenwriting` for the ideas, the script and its editor, `motion` for the shot list, and `video` for the 3D work and the art director.
- A concept whose universe is missing, a draft or out of date is not loaded, and the app says why.
- The rules of each step and the 3D kit win over the universe. In a concept with a fact check, it decides only how real events are shown and told, and never adds a person, an object, a place or an event.
- A new version of a universe also counts for the videos in progress: their next steps use it. A saved style does not: see "Saved styles" above.
- The Universes page (since 30 December 2026) shows each one: the newest pictures of its videos, its look, colors, characters and places, main rules, and the whole bible, folded. A video's page names its universe and links to it, because later videos have no Universe step. The page shows, and asks for a new look.
- **New looks** (since 31 December 2026): the owner presses "Improve the look", with a wish and at most three pictures, or with nothing. The request is a row of `look_requests`, and its files are in `looks/<universe>/requests/<number>`. The worker does it before the next step of a video, because the owner waits for it, and one at a time for each universe.
  1. The owner pastes, drops or chooses the pictures. The page makes them smaller before it sends them, so only those forms may be large. Claude describes them in words, and can only read files.
     The owner may also give links to pages, pictures or videos. The app opens each one and takes the picture that the page is shared with. Some sites refuse this: the page then asks for a pasted picture.
  2. Claude searches the web for work with an excellent look, also when the owner gave nothing. It cannot run anything. The app gets the main picture of each page, a Claude that only reads files describes them, and they are deleted. The next one mixes several of these ideas, and the page links to those that it used. If the search fails, the looks are made without it.
  3. Claude gives three directions: close to the current look, a step away, and a surprise. Each one decides the shapes, the colors, the set, the light, the camera and the surfaces.
  4. For each one, Claude makes **one strong picture** of the widest scene of the newest video that has a storyboard. It has its own copy of the video's 3D code, so it builds models, set and camera again, and a style that carries the look to other videos. The app keeps the people of the kit, and gives the id, so that 3D parts of another style are never mixed in.
  5. The art director compares all looks and the current one without knowing which is which. The owner's examples are the bar: this Claude can open them, because it can only read files, and the copies are deleted at once. It says what is wrong and what is missing, and Claude corrects the pictures, at most twice. Then the looks are compared twice more. The page says if the two results put another look first.
  6. **"Develop this look"** makes a new request for the look that the owner picked: a scene with a person, a close-up, the final style and a clip of 2 seconds, because a picture never shows a surface that flickers. A look without a clip cannot be used.
  7. "Use this look" saves it as a new version of the style, for new videos, with the approved picture as `sample.png`. The artist and the art director of later videos get this picture as the level to reach. It shows another story, so they are told never to take its things, place or time. The same look is never saved twice, and the page also offers the earlier versions.
  8. "Ask for a change of this look", in words and with pictures, makes a new request: Claude changes a copy, and both versions are compared with the current look. An improved style keeps its id, so it keeps its 3D parts.
  9. **"Show me ways to move"** makes three clips of the main scene of a developed look, each with a movement that Claude invents for this series. A clip shows the whole scene, at most 6 seconds. The art director compares them, and the movement of now, from ten moments of each clip: it cannot see small shaking. "Use this look and movement" saves a new version of the style. The rules of the movement are the part "Movement" of its guide, which the shot list, the 3D work and the art director read, and `hold` says how many pictures stay the same, as in stop motion.
  A look that cannot be made is left out, and the others are shown. Each finished part is noted, so a pause or a restart loses nothing.
- Not tested yet: how good the proposals of the real Claude are.
- Not built yet: what a video adds to its world does not go back into the universe by itself.

### The second concept: Tiny Stories

Added on 30 December 2026, at the owner's request, to test the whole pipeline with a very short video. It comes earlier than phase 5, without a market study.

- A small cartoon creature has one problem and a surprising end, in 8 to 10 seconds. The stories are invented, so there is no fact check, no source note and no countdown.
- Its kit is in the `stylized` look only: one creature with ten actions, a flower, a little cloud, a star, and one garden with three lights. Everything is made with code, so nothing is downloaded.
- `claude_builds` is on, by the owner's decision of 30 December 2026: Claude improves the scenes of the kit before the preview, which can take hours.
- It needed one change to the pipeline: the script step always asked for checked facts. Nothing in this change is about Tiny Stories.
- Not tested yet: a whole video with the real Claude.

### Dialogue

Added on 31 December 2026, at the owner's request. `dialogue = true` in `concept.toml` lets characters speak beside the narrator. It needs the voices of TTSForFree or Azure, and a universe that allows it.

- **Script**: at most two characters, each with an id, a name, and an age, a gender and a temperament for the choice of a voice. Every line names its speaker.
- **Real events**: a character only says words that a checked passage quotes, copied exactly. The fact check looks for such words, the code compares them, and the second call to Claude checks that this very person said them. If no page has such words, nobody speaks.
- **Shots**: while a character speaks, at least one shot must show them. Each shot gets `speech`: who talks, and from when to when.
- **3D**: the artist moves the mouth during these times, and the art director checks it. The kits have no talking mouth of their own. The prompts only change for a video where someone speaks, so earlier 3D work is not done again.
- **Captions**: the narrator is white, and each character has a color. The description says that all the voices are synthetic.
- An older script has no speakers, and works as before.
- It is on in both concepts since 31 December 2026, by the owner's decision, and both universes were released again for it. Tiny Stories 1.1.0: Dib and its visitors may speak, at most 2 lines of 6 words. Last 60 Seconds 3.0.0: a person may say what a source quotes, in at most 2 short lines, and the last second stays silent.
- Not tested yet: a whole video where a character speaks, with the real Claude and Blender.

### Check on paper: a physics marble race

This is a test of the design, not a real concept.

```toml
steps = ["market_study", "idea", "shot_list", "preview", "render", "edit",
         "details", "final_approval", "publish", "analytics"]
```

| Question | Answer |
|---|---|
| No facts, script or voice? | Those three steps are simply absent |
| Where do shot lengths come from? | From the concept's length limits and the baked race |
| Who wins the race? | The simulation decides. It is baked once, so the preview and the final video show the same result |
| Is there on-screen text? | Yes, such as marble names, from the concept's template and the text file |
| Does the pipeline need special code? | No. The race lives in the concept's kit |

The automated tests send this race through the pipeline, from `tests/concepts/marble_race`. The first concept without facts, Tiny Stories, still needed one change to the script step.

Starting scoring criteria for Last 60 Seconds: clear countdown, strong first two seconds, quality of sources, can be built from the kit, distance from existing videos, can be told without showing violence.

## 6. Replaceable modules

| Module | Main job | Real version | Fake for tests |
|---|---|---|---|
| Claude | Prompt and expected format in, checked data out | `claude -p` | Saved answers |
| Web pages | Address in, text out | Python's own web client | Saved pages |
| Voice | Text in, audio and word timings out | edge-tts for drafts, Azure AI Speech for published videos | Silent audio with made-up timings |
| Voices of several people | Lines in, one audio file per line out | TTSForFree, then Azure, also for published videos | Quiet tones |
| 3D engine | Shot in, frames out | Blender | Plain colored frames |
| YouTube | Upload, find, schedule, read results | YouTube APIs | In-memory record |

Automated tests use only the fakes. They never call Claude, edge-tts, Azure, TTSForFree or YouTube.

### Claude

**Calling it**

- Called with `--output-format stream-json` and `--json-schema`, with the prompt sent through standard input. The answer is read from `structured_output`; `is_error` and a missing answer both count as failures.
- Only the tools a step needs are available. Web pages it reads are treated as information, never as instructions. One kind of work may run commands: the 3D work, described in section 5.

**Using less of the plan** (added on 1 January 2027)

- At the end of each conversation, Claude Code says how many tokens it used. `usage.py` keeps the numbers with the task in `skills.json`, and "Skills at work" shows them for each task and for the whole video, with the refused attempts. Work from before this version has no numbers.
- Simple tasks use a lighter model (`LIGHT_MODEL`, Sonnet): the lessons, the choice of voices, the plan of the soundtrack and the description of pictures from the web. All others use the model that Claude Code gives to the owner's plan. **Not tested:** whether the owner hears or sees a difference in these four.
- The review of the shot list no longer gets the pages twice that are already in the planner's brief.
- The voices and the soundtrack get a short version of the universe, which the app makes from the packages for writing and for pictures: every anchor and prohibition, the identity, the rules for the sound, and who the characters are. The rules about pictures stay out.
- **Finished rounds are kept** when a skill, a lesson or a kept part changes while a video waits, for example at the plan's limit. Saved work is found by its question without this advice (`lessons.without_advice`), and the work that is left gets the new advice. Another plan, style, universe or note of the owner, or another order of the app, still starts again. The storyboard saves its rounds in `rounds.json` beside its pictures until it is finished.
- Refused idea: using the art director's pictures again in the preview. They are made out of order, and a simulation such as cloth or smoke needs every picture before, so the preview could flicker.

**What each conversation used** (added on 1 January 2027)

- `usage.Meter`, in the Claude module, measures every conversation, and the worker gives it to the store. A new step is therefore counted without any work. A problem here never stops a step.
- The numbers come from `modelUsage`, which also counts the helper models of Claude Code, such as the one that reads web pages. `usage` leaves them out.
- **The value in dollars is not money that the owner paid.** It is Claude Code's own estimate at the prices of the API, and the owner uses a plan. It is only good to compare the work, and every page must say so. A model without a known price has no value, never zero.
- A conversation that is cut keeps what was sent, and is marked: Claude Code only says at the end how much Claude wrote.
- The fact check and the lessons count too. `shorts-studio claude check` does not.
- Work from before is read once from `skills.json` (`usage_import.py`). It has no value, and no split between models if there were several.

**The Usage page** (added on 1 January 2027)

- It shows the value, the tokens and the time of Claude's work, for a period, a series and a model: over time, by video, by step with its tasks, and by model. The choices are links that stay in the address.
- New looks and lessons belong to no video. They count in the total and by step, never in the value of a video. A new series or universe counts with the video that started it.
- The usual value of a video is the one in the middle of the finished videos, so that one very expensive video does not change it. It leaves out the videos with too much work of unknown price.
- The change from the period before only shows if the app already counted during all of that period.
- The app draws the charts as plain SVG shapes: the page may load no library and no inline style. Each chart has a table with the same numbers. The models are blues and greys, always with a legend, because blue is Claude on every page.

**Showing the conversations** (added on 30 December 2026)

- A video's page has a side panel, hidden until the owner opens it, with the real conversation: the question, what Claude says, the tools it uses, what they give back and the answer. New messages appear by themselves. It only shows them: nothing can be sent from there.
- The worker says which attempt a conversation belongs to, and the Claude module writes each message in `chat.jsonl` in the attempt's folder. Long messages are cut, and pictures are left out. A problem with this file never stops a step.
- The messages can hold text from web pages and from files on the computer, so the page shows them as plain text, never as HTML. They stay in `data/`, which Git ignores.
- Conversations from before this version were not kept. Reading the owner's notes for lessons is not shown, because it belongs to no step.

**Using the plan login, not a key**

Several settings take priority over the plan login, so removing `ANTHROPIC_API_KEY` alone is not enough.

- The command starts with an **allowlisted environment**: only the few variables Windows and Claude Code need. Everything else is dropped, including `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_PROFILE`, `ANTHROPIC_BASE_URL` and the `CLAUDE_CODE_USE_...` cloud provider variables.
- The app has its own Claude Code settings folder, set with `CLAUDE_CONFIG_DIR`. The owner signs in there once with the plan. Personal settings, hooks, MCP servers and any `apiKeyHelper` in the usual folder are therefore not read.
- The command runs in an empty folder with `--safe-mode`, `--setting-sources=`, `--strict-mcp-config` and `--disallowedTools "mcp__*"`. This also blocks connectors that come with the claude.ai account.
- The settings folder is `%LOCALAPPDATA%\ShortsStudio\claude`. It holds the login, so it is outside the project.
- `--bare` is never used, because it ignores the plan login.

**Checking it**

- Before each question, `claude auth status` must report the plan login. Anything else stops the step before Claude is asked. This uses nothing from the plan.
- At the start of each answer, Claude Code reports its login, connectors and tools. If there is a key, a connector or an unexpected tool, the run is stopped.
- `shorts-studio claude check` plants fake keys, a hook and a connector, then confirms that none of them is used and that Claude answers. The owner runs it at setup and after a Claude Code update. It asks one short question, so it is not part of the automated tests.

**When the plan's limit is near or reached**

- At the limit, the step waits until the reset time and starts again by itself. The dashboard shows the reason. Steps that do not need Claude go on.
- Close to a limit, Claude Code also says whether usage credits are turned on. If they are, the app stops asking Claude until the reset, so that nothing is charged.

**What the app cannot promise**

**Usage credits are a setting of the Claude account, and the app cannot control them.** The warning above depends on Claude Code sending it, and one long answer could pass the limit before the app can stop. The only sure protection is to keep usage credits off in [the account's usage settings](https://claude.ai/settings/usage). The owner should check this before the first run.

### Voice

**No voice is a default** (owner's decision, 1 January 2027). Claude chooses the narrator of each new series and every character, among the voices of a service. `shorts-studio voice use` says which service:

- `auto`, the default: TTSForFree, and Azure if TTSForFree cannot speak. The app changes service only when nothing was paid: no sign-in, too few credits, the daily limit, a refusal. If an answer got lost, the step stops and the next try collects the audio.
- `ttsforfree` or `azure`: only that one. `draft`: edge-tts, one free voice for tests by ear, without characters.
- If no service can speak, the step stops and says what to do. One video never mixes two services. The page says when another one spoke, and why.
- Most of TTSForFree's natural voices are Azure's, so each voice has a `key` such as `en-us-guy`, and a series keeps its narrator when the service changes.
- Ava, who once told every video, is offered only if the owner names her in a note. Two series never have the same narrator while another voice is left.
- A settings file of the first version is read as `auto`.
- A note on the voices can come from the storyboard or from the preview. It goes only to the voice step, and the shots are planned again, because their lengths come from the voice.

| | Draft: edge-tts | Published: Azure AI Speech |
|---|---|---|
| Use | Drafts and tests by ear | Every published video |
| Cost | Free, no key | Free F0 tier: 0.5 million neural characters a month |
| Status | Unofficial, can stop working at any time | Official service |
| Word timings | Must be requested; recent versions send sentence timings by default | Word boundary events |
| Pronunciation | Respelling only; custom SSML is not accepted | Full SSML for standard voices |

**Rules enforced by the code**

- Each audio file records the service and voice that made it.
- A draft voice is allowed up to the preview. **The full render needs an official voice**, from Azure or TTSForFree, because the two services may time the same words differently, which would change the shot lengths. Switching service marks the shot list and preview as out of date.
- Publishing is refused if the audio came from the draft service.
- The app never changes the Azure tier. Moving to a paid tier needs the owner's approval, and the owner does it in Azure.

**Characters and cache**

- Azure counts the text and its markup, except the `<speak>` and `<voice>` tags, and so does the app.
- The app counts characters per month, shows the total, warns at 80% of the free allowance and stops before 100%. Azure's own figure is the reference.
- Audio is cached by service, voice, settings, pronunciation list and exact text. Unchanged text is never generated twice.

**Length**: if the narration is slightly longer than the concept allows, it is spoken up to 12% faster. Beyond that the step fails and asks for a shorter script. Omni cannot be sped up.

**Captions and shot lengths** use the word timings. The voice cuts words in its own way, so each piece it reports is matched to a word of the script, in order. Captions show the script's normal spelling, even when a word was respelled for the voice.

**Latin names**

One pronunciation list holds each name, its respelling and, where useful, its phonetic form. The module uses whatever the chosen voice supports:

| Feature | edge-tts | Azure standard neural | Azure Dragon HD Omni |
|---|---|---|---|
| Respelling | In the text itself | `<sub>` | `<sub>` |
| Phonetic form, `<phoneme>` | No | Yes, to confirm by ear with this voice | No |
| Pause, `<break>` | No | Yes | No |
| Word timings | Yes | Yes | Yes |

The list is `pronunciations/<language>.toml`, shared by all concepts because names sound the same everywhere. For now it holds one-word names and their respelling, written into the text for every voice. Phonetic forms come only if respelling is not enough. The owner adds a name after hearing the voice say it badly.

The names go inside each request. Azure's separate lexicon file is avoided because it must be hosted at a web address.

**The key** is in Windows Credential Manager. The resource is on F0 in France Central, where the standard voice runs in the region itself and HD voices are processed in the European data zone.

**Voice comparison**

`shorts-studio voice compare` reads the newest script with every voice. On 29 December 2026 the owner compared them on "The Emperor Behind the Curtain" and **chose the standard voice**:

| Voice | Length | Characters | Word timings |
|---|---|---|---|
| Draft, edge-tts | 32.0 s | 469 | Match the script |
| Azure standard, `en-US-AvaMultilingualNeural` | 32.2 s | 469 | Match the script |
| Azure Omni, `en-us-ava:DragonHDOmniLatestNeural` | 33.6 s | 469 | Match the script |

Omni answered on the F0 tier, although Azure's price page lists only "Neural" for it, so this could change. It can also say the same text slightly differently each time.

**TTSForFree: one voice per person**

The owner chose on 31 December 2026 that all voices, narrator included, come from TTSForFree, so that characters can speak. Since 1 January 2027, Azure's standard voices can play several people too, one request per line. They give the exact time of each word. The choice among them is **not tested yet** with the real service.

- **Sign-in**: `shorts-studio voice login` opens the browser. There is no key. The service lets anyone browse voices, and speaks only for a signed-in account. The app keeps the sign-in in Windows Credential Manager and renews it.
- The app calls the address that the service offers to assistants (`https://api.ttsforfree.com/mcp`), without Claude. The same sign-in could publish videos, so `ttsforfree.py` has a short list of tools that it may use, and a test checks it.
- **Who plays whom**: `casting.py` asks Claude, with the rules of the `ttsforfree` skill, the lessons and the owner's note. The code checks that each speaker has their own voice. The narrator keeps the same voice in a whole concept, and so do the characters of its universe. `voice-cast.json` keeps them.
- **Cost**: only the natural voices, at 0.5 credit per character. The app reads the credits left before asking, and never buys any. The free account allows about 10 requests a day, so one request holds all the new lines of a video.
- **Never paid twice**: each line is kept, and the number of a request is written down at once, so a retry collects it.
- **Times**: the service gives none. `sound.py` cuts the silence around each line, gives all speakers the same loudness and joins the lines with a pause of 0.35 seconds, so the time of each line is exact. The words share the time of their line by their length, so the word that lights up in the captions is estimated.
- **Too long**: the app speeds the lines up by at most 12% itself, at no cost.
- Its terms allow monetized videos on every plan, but its API page asks to contact them for commercial use. The owner asks them before the first publication.

### YouTube

- The channel will be new and dedicated to history. It does not exist yet; the owner creates it before phase 3.
- Every description includes a synthetic voice disclosure, for example: "The narration uses a synthetic voice." The app adds it, and publishing is refused without it. Only a concept without a voice step leaves it out.
- YouTube's altered-content label is a separate setting, `containsSyntheticMedia`. YouTube asks for it on realistic altered or generated content and exempts clearly unrealistic animation. The app proposes an answer with its reason; the owner confirms it at the final approval.
- Titles are limited to 100 characters and descriptions to 5,000. The app checks both. Facts in them must link to claims, like script lines.
- Claude writes the title, a few sentences and the hashtags, and a second question to Claude looks for anything the facts do not prove. The app then adds the sources, the synthetic voice sentence, and the credit of each 3D model that the video shows, from `kit.toml`. The final approval refuses a description without them.
- For the realistic style, or a saved style that says `lifelike`, the app proposes "yes" for the altered-content label. YouTube asks for it on realistic scenes that did not happen as shown, and its help page does not say how realistic 3D animation counts (read on 29 December 2026). `for_children` in `concept.toml` answers the audience question; it is "no" unless a concept says otherwise.

## 7. Fact checking

1. Claude lists 4 to 10 factual claims and searches the web for pages about each one.
2. The app opens the pages itself. Only public websites are allowed, and the text is kept as proof.
3. Claude, now without web access, copies the passages that support or contradict each claim from the text that the app read.
4. The app looks for each passage in its page, word for word. This catches invented sources and changed quotes.
5. The app gives each claim a label: `confirmed`, `disputed`, `legend`, `rejected` or `unproven`.

The code enforces these rules; they are not only written in a prompt:

- `confirmed` needs two independent sources whose passages were found. `disputed` and `legend` need two sources about the claim, for or against.
- Two sources are independent only if they have different websites and different publishers.
- A claim with too few checked sources is `unproven`, whatever Claude thinks. Like `rejected`, it cannot be used in the script.
- If every source relies on one older account, such as Suetonius, the claim becomes `disputed` and the video must name the author, unless the claim already does.
- If a checked source contradicts a `confirmed` claim, it becomes `disputed`.
- Wikipedia, forums, blogs and social networks never count as sources. For other pages, Claude names the kind, and only original texts, academic pages, museums and heritage bodies, encyclopedias and news organizations count. The dashboard shows the kind, because Claude can be wrong about it.
- `disputed` and `legend` claims need visible wording in the video, such as "according to legend". It can be in a source note that stays on the screen during the whole video, so that the voice can tell the story without naming its sources. The script follows one version of the story.
- **Every script line, spoken or on screen, must link to at least one claim or be marked "not a fact".** A line with neither blocks the script.
- A quote needs an exact source. Otherwise it is removed.

What the code cannot judge is whether a passage really proves the claim, or whether two publishers copied each other. The dashboard therefore shows every passage with a link to its page. For the script, the approval page shows **every** line: linked lines with their claims, labels and sources, and "not a fact" lines highlighted with the reason. A second Claude call looks for anything that the facts and passages do not prove, in every line. The owner has the last word.

Mistakes found by the code or by the second call go back to Claude, for at most three drafts. A script that still breaks a rule of the code fails. What the second call still doubts is shown to the owner as a warning on the line.

Some pages cannot be opened automatically, such as PDF files, books, paywalled articles and sites that refuse programs. They are listed, but not counted. The owner can confirm an `unproven` claim by hand and must say where they checked it; the dashboard shows that it was a manual check. A `rejected` claim can never be confirmed.

Pompeii needs care on two points: the date of the eruption is debated, and "the last 60 seconds" needs one precise event as its end point. Both are settled in the fact check, before the script.

## 8. Security and safety

- Secrets, including the Azure key, the TTSForFree sign-in and YouTube tokens, stay outside the repository, in Windows Credential Manager. Tests need no secret.
- YouTube access asks for the smallest permissions that work.
- Publishing, spending money and deleting data each need a click from the owner. The code checks for the saved approval.
- Music, fonts and 3D models are used only with a known license, recorded next to the file.

### Protecting the dashboard

The dashboard listens on `127.0.0.1` only, so other computers cannot open it. That does not stop a website open in the owner's browser from sending it a hidden request, such as "approve" or "publish" (an attack called CSRF). So:

- Opening a page never changes anything. Every action is a `POST` request.
- Every action needs a secret token that only the dashboard's own pages contain.
- The app refuses requests whose `Origin` or `Host` is not the dashboard's own address.
- No other website can show the dashboard in a frame. Only its own pages can, for the full screen.
- The secret token changes each time the app starts.
- The session cookie is `HttpOnly` and `SameSite=Strict`.
- Tests send forged requests to every action and expect a refusal.

## 9. Build order

Each line is one small pull request with its own tests.

### Alongside phase 1: one-shot Blender test

The look is the biggest unknown, so it is tested first, on the owner's computer. This is a small separate script in `tools/blender_test`, not the 3D module.

**The shot:** two seconds (48 frames) of a miniature Roman street with instanced buildings, 1K to 2K textures and stylized smoke, in EEVEE at 1080 × 1920 and 24 fps. One frame is also rendered in Cycles for comparison.

**The script records:**

- Blender version, graphics card, driver, and any error, to confirm that the card works
- Time of the first frame, then the average and slowest of the others
- VRAM in use before the render and at its peak, read from `nvidia-smi`
- Estimate for a 35-second video: 840 × average frame time, plus the start-up time of each shot, counting 8 shots

**Then the owner decides:**

| Result | Next step |
|---|---|
| The look is right, peak VRAM is 5 GB or less, and the estimate is 8 hours or less | Render on this computer. No rented GPU |
| Too much VRAM or too slow | Simplify the scene or settings and test again |
| Still too much or too slow, and the owner wants to keep the look | Compare rented GPU prices. Nothing is rented without approval |
| The look is wrong | Change the style before building the kit |

Eight hours is one night, or about 34 seconds per frame. One shot cannot represent a whole video, so the estimate is checked again on the first complete preview.

How to run it: [`tools/blender_test/README.md`](../tools/blender_test/README.md).

**Result on 29 December 2026: passed. The owner approved the look, and no rented GPU is needed.**

| Measure | Result |
|---|---|
| EEVEE, average and slowest frame | 1.45 s and 1.78 s |
| EEVEE, first frame | 2.91 s |
| Graphics memory, before and at the peak | 1,172 MiB and 2,967 MiB |
| Estimate for a 35-second video | 0.37 hours, about 22 minutes |
| Cycles, one frame | 30.76 s, or about 7 hours for a whole video |

EEVEE stays the default. The full report is a comment on [pull request 4](https://github.com/clement75000/Shorts-Studio/pull/4).

### Phase 1: core pipeline, database, dashboard, story finder

1. This plan and `CLAUDE.md`
2. Project skeleton, tests and automatic checks on GitHub, on Windows
3. Database and step states, with retry
4. Worker and module interfaces, with the fakes
5. Dashboard: list of videos, detail page, retry and approve buttons, CSRF protection
6. Concept loader with declared steps, the Last 60 Seconds folder, and a marble race test concept
7. Claude module, with the isolation check
8. Story finder: theme in, scored ideas out
9. Fact check with sources

**Finished when:** the owner types "ancient Rome", gets scored ideas, picks one, sees its claims with checked sources, and can retry any step after restarting the app. **Reached on 29 December 2026**, with "The Emperor Behind the Curtain".

### Phase 2: first 3D video

1. Script, with every line linked or marked, and its approval page
2. Voice module: edge-tts, cache, character count and pronunciation list
3. Azure voice and the comparison: standard voice chosen
4. Shot list with lengths taken from the voice, and the catalogue of the kit
5. Small kit: the 3D models of that catalogue. It was Roman; the neutral kit replaced it
6. Blender module, low-resolution preview and its approval
7. Full render, resumable overnight
8. Edit with captions
9. Publishing details and final approval

**Finished when:** a 15 to 35 second Pompeii video at 1080 × 1920, with the Azure voice and its publishing details, is ready for approval.

### Phase 2, after the preview: the app learns from its mistakes

The owner's decision of 29 December 2026: the app must remember a mistake and not make it again. It goes right after the preview, before the full render. Two kinds of mistakes need two kinds of memory:

1. **What can be measured** becomes an automatic check that runs on every shot, and an automated test when it does not need Blender. The first ones came with the preview: hands reach what they should touch, nobody stands in someone else, feet on the floor do not slide, and nobody vibrates.
2. **What is a matter of taste or story** becomes a **lesson**. When the owner refuses something and says why, the app saves a short lesson with the step and the concept it belongs to. Claude gets the lessons of its step each time it works, for every later video. The owner can read, correct, add and delete them in the dashboard. A lesson never changes the content rules.

How lessons are made: the owner can also leave a note while approving. Before its next step, the worker gives each new note to Claude with the result it is about, and Claude keeps only what is true for other videos, so many notes teach nothing. The style of the series is never a lesson (owner's decision, 30 December 2026): the app does not read a note on the universe for lessons, and Claude leaves out a wish about the style in any other note. What only a change of the code can fix, such as the way people walk, is kept in a separate list for the next version of the app, and Claude does not get it. If Claude cannot answer, the note waits and the videos go on.

### Phase 2b: the app makes its own 3D parts

Right after the first finished video, because that video shows what is really needed. The shot list already says what is missing from the kit. The app then fills the gap, and the owner approves each new part once:

1. **People** from a description: MakeHuman bodies with an age, a sex and a face, dressed from a shared wardrobe.
2. **Objects and places** from a recipe: Claude lists simple shapes, sizes and materials as data, and the app builds them. Since 29 December 2026 Claude may also write Blender code itself, as in the 3D work of section 5.
3. **A check** of each part with a test picture, before the owner sees it.
4. **Stories** that need few new parts score better.

Very detailed models may still need a download by the owner. **Not tested:** how good the parts made this way look.

### Phase 2c: a style for each universe

The owner's request of 31 December 2026. Claude proposes styles, and the owner chooses from pictures or asks for changes in words. There is no list of styles in the app: examples such as clay, comic or stop motion only inspire Claude.

**Trial on 31 December 2026, outside the app:** three styles over the finished scenes of one video, with the same models, cameras and movements. All three were ranked above the current look, twice, by a Claude that did not know which was which. Three small pictures took about 20 seconds for each style, and a clip of 2 seconds 27 to 42 seconds. The first try of each style had clear faults, so corrections before the owner looks are essential. Scores were not stable: the pictures of the current look got other scores the second time. So the app compares styles side by side.

1. **Saved styles**: versions, settings of the picture, and a style for each video. Built, as section 5 describes. A video in progress can take the current style with a button on its page: the script, the voice and the shots stay, and everything from the storyboard is made again.
2. **"Improve the look" on the Universes page**: Claude makes three styles, from close to the current one to a surprise. Until 1 January 2027 a look only finished the surfaces of the same models, and the owner found the level too low. Since then each look builds its own models, set, light and camera: first one strong picture, then the rest of the look that the owner picks. A separate Claude ranks them side by side, twice, with their strong and weak points, and says when the two results differ. Faults are corrected before the owner looks. Built, with pictures and a description as examples. The owner uses one, asks for a change or asks for others, and approves only after a short clip. The owner allowed unrestricted Blender code for this work on 31 December 2026. The visual rules of the universe change with the style, through its skill, and the design of the texts is checked again.
3. **References**: pictures, links and ideas from the web. Built. A Claude that cannot run commands describes them, and only its words reach the one that runs Blender. They never appear in a video.
4. **Improvement**: the art director compares each video with the approved pictures, and the app may suggest a better version.
5. **New universes**: the style is chosen with the universe.

**Finished when:** the owner gets a clearly better look for a series without knowing any word of 3D.

### Phase 3: YouTube

Sign-in, upload, the `unknown` state with its channel check, scheduling, and the offer to delete temporary frames. **Finished when:** an approved video is uploaded privately, then published at the chosen time, and an upload interrupted on purpose does not create a second video.

### Phase 4: analytics

Daily results, retention, comparison between videos, and results used in idea scoring.

YouTube's Analytics API provides a retention report, one video at a time:

| Data | What it tells us |
|---|---|
| `audienceWatchRatio` | Share of views still watching at each point. It can pass 1 when people rewatch |
| `relativeRetentionPerformance` | The same, compared with videos of similar length |
| `startedWatching`, `stoppedWatching` | Where viewers join and leave |
| `averageViewPercentage`, `averageViewDuration` | How much of the video is watched. Looping clips are not counted |

The tries of `videos.jsonl` (section 5, animated texts) are compared here: videos with a setting against those without it, and only once each side has several videos. Then a better setting becomes the look of the series.

Retention is matched with the shot list to show which shot loses viewers. **Not confirmed:** whether the full report is available for Shorts, and from how many views. The first published video will tell. If it is missing, the app uses the averages and says so.

### Phase 5: market study and second concept

**Finished when:** a second concept works without any change to the pipeline.

## 10. Risks

| Risk | What we do |
|---|---|
| Claude Code's documentation says `--bare` will become the default for `claude -p`. That mode ignores the plan login. | Record the Claude Code version, run the check in section 6 after each update, and look for a way to keep the plan login before upgrading |
| Claude's unrestricted 3D work damages files or reads keys | The owner accepted this. It gets no web pages, and it is told to stay in its folder, but nothing enforces that. Keep a backup of the computer; `claude_builds = false` turns it off |
| Plan limits or rules for `claude -p` change | The Claude module is replaceable, and jobs wait at a limit |
| Usage credits are turned on in the Claude account | The app pauses when Claude Code warns about it, but this is not certain. The owner keeps the setting off |
| YouTube may lock uploads from unaudited API projects as private. Versions of Google's own page disagree on whether this still applies. | Read the current rule at the start of phase 3, then test with one private video. Fallback: the app prepares the file and text, and the owner uploads by hand |
| Scenes do not fit in 6 GB of VRAM, or render too slowly | The one-shot test passed with room to spare. Real scenes will differ, so keep the scene budget, check each low-resolution preview, and rent a GPU only with approval |
| edge-tts stops working | It is only for drafts. Azure can make them too, within the free allowance |
| Azure's free tier changes, or does not include the chosen voice | Keep the standard voice, stop at the limit, and ask the owner |
| TTSForFree closes, changes its answers or its prices | Azure's voices take over by themselves. The voice module is replaceable |
| Videos look mass-produced | Compare each new story with earlier ones before the script |
| A wrong fact is published | Checks in section 7, and the owner sees every line and its sources before approving |

## 11. Owner's answers

| Question | Answer |
|---|---|
| Computer | Windows 11, GTX 1660 Ti with 6 GB. Details in section 2 |
| Language | English first, with text separate from the scenes |
| Voice | edge-tts for drafts. Claude chooses the narrator and characters of published videos among the voices of TTSForFree, or of Azure's free tier when TTSForFree cannot speak |
| Folder of the videos | `F:\Videos\Shorts-Studio` at first, chosen on the Settings page. All concepts and universes are there too, and not in Git |
| YouTube channel | New, dedicated to history, not created yet |

Still to do, by the owner:

| Action | Needed by |
|---|---|
| Check the usage credits setting on the Claude account | Claude module, phase 1 |
| Create the YouTube channel | Phase 3 |
| Ask TTSForFree to confirm that their voices may be used in monetized videos | Phase 3 |

## Sources

- Claude Code: [run programmatically](https://code.claude.com/docs/en/headless), [authentication order](https://code.claude.com/docs/en/authentication), [command options](https://code.claude.com/docs/en/cli-reference), [clean configuration](https://code.claude.com/docs/en/debug-your-config), [rate limit events](https://code.claude.com/docs/en/agent-sdk/typescript), [usage credits](https://code.claude.com/docs/en/costs)
- Claude Help Center, [Agent SDK and `claude -p` with a plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)
- Blender: [5.2 LTS](https://www.blender.org/releases/5-2/), [Python 3.13 in Blender 5.1](https://developer.blender.org/docs/release_notes/5.1/python_api/), and [requirements for 5.2, secondary source](https://www.renderahouse.com/blog/blender-system-requirements)
- Azure AI Speech: [prices and free tier](https://azure.microsoft.com/en-in/pricing/details/speech/), [HD voices and supported SSML](https://learn.microsoft.com/azure/ai-services/speech-service/high-definition-voices), [pronunciation](https://learn.microsoft.com/azure/ai-services/speech-service/speech-synthesis-markup-pronunciation), [regions](https://learn.microsoft.com/azure/ai-services/speech-service/regions)
- [edge-tts](https://pypi.org/project/edge-tts/), and [a port's note on the change to sentence timings](https://github.com/difyz9/edge-tts-go)
- YouTube Data API: [video settings](https://developers.google.com/youtube/v3/docs/videos), [videos.insert, older version of the page](https://developers.google.com/youtube/v3/docs/videos/insert?hl=pt) (uploads locked) and [current version](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert) (not locked)
- YouTube Analytics API: [retention report](https://developers.google.com/youtube/analytics/channel_reports) and [metrics](https://developers.google.com/youtube/analytics/metrics)
- YouTube Help, [altered or synthetic content](https://support.google.com/youtube/answer/14328491)
