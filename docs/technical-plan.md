# Technical plan

Status: proposed. Merging this pull request approves it. Outside facts were checked on 29 December 2026; links are at the end.

## 1. What we are building

One app that takes a video from idea to published Short, then uses the results to choose better ideas. The owner approves the important moments in a web dashboard; the app does the rest.

Not in scope for now: several users, a hosted version, other platforms than YouTube.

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
| Language | Python 3.13 | Same version as recent Blender releases |
| Database | SQLite | One file, no server to install |
| Dashboard | FastAPI with server-rendered pages | Small, all Python, no separate front-end project |
| 3D | Blender 5.2 LTS, run without its window | Supported until July 2028; a newer non-LTS version would need upgrading sooner |
| Editing | FFmpeg | Free, scriptable, handles captions and audio |
| Tests | pytest | Standard |

The dashboard listens on `127.0.0.1` only, so nobody else on the network can open it.

## 3. The pipeline

| # | Step | Result saved | Owner approval |
|---|---|---|---|
| 1 | Market study | Topics and competitor notes | |
| 2 | Idea | Scored story ideas | Pick the idea |
| 3 | Fact check | Claims with their sources | |
| 4 | Script | Narration and on-screen text | Approve the script |
| 5 | Shot list | Shots, durations, camera, objects | |
| 6 | 3D render | Image frames per shot | |
| 7 | Edit | Final video with voice and captions | |
| 8 | Approval | Decision and notes | Approve the video |
| 9 | Publish | YouTube ID and schedule | Confirm the upload |
| 10 | Analytics | Daily results | |

Until phase 5, step 1 is replaced by a theme the owner types in, such as "ancient Rome".

### Saving and retrying

- A step is `waiting`, `running`, `needs_approval`, `done` or `failed`.
- Each try is a new **attempt** with its input, output, error and timing. Old attempts are kept.
- Retrying a step marks the later steps as out of date. They are not deleted.
- A worker runs one job at a time. If the app stops mid-step, that attempt becomes `failed` at the next start and can be retried.
- Publishing is never retried automatically: a repeat could upload the video twice.
- Each shot renders separately, so one bad shot does not mean rendering the whole video again.

## 4. Data

| Table | Holds |
|---|---|
| `projects` | One row per video: concept, title, current step |
| `steps` | State of each step of each video |
| `attempts` | Every try of every step |
| `ideas` | Story ideas, scores and reasons |
| `claims` | Each factual claim and its label |
| `sources` | Title, publisher, link, supporting passage, date read |
| `approvals` | What was approved, when, and which attempt |
| `publications` | YouTube ID, schedule, status |
| `metrics` | Results per video per day |

Large files go in a `data/` folder that Git ignores, and the database stores their paths. An approval belongs to one exact attempt: if the script changes, it must be approved again.

## 5. Concept plug-ins

```
concepts/last_60_seconds/
  concept.toml     name, length limits, format, look
  prompts/         one file per Claude step
  scoring.toml     scoring criteria and weights
  kit/             Blender models, materials, lights
  template/        caption style, intro, ending, music rules
```

The pipeline reads this folder and knows nothing about Rome. Adding the second concept in phase 5 without editing the pipeline is the test that this works.

Starting scoring criteria for Last 60 Seconds: clear countdown, strong first two seconds, quality of sources, can be built from the kit, distance from existing videos, can be told without showing violence.

## 6. Replaceable modules

| Module | Main job | First real version | Fake for tests |
|---|---|---|---|
| Claude | Prompt and expected format in, checked data out | `claude -p` | Saved answers |
| Voice | Text in, audio and word timings out | To choose in phase 2 | Silent audio |
| 3D engine | Shot in, frames out | Blender | Plain colored frames |
| YouTube | Upload, schedule, read results | YouTube APIs | In-memory record |

### Claude

- Called with `--output-format json` and `--json-schema`. The answer is read from `structured_output`; `is_error` and a missing answer both count as failures.
- When signed in with a plan, `claude -p` uses the plan's normal limits. When a limit is reached, the job waits and the dashboard says so. It never switches to paid usage.
- The app removes `ANTHROPIC_API_KEY` from the environment of the command, so a stray key cannot cause a bill.
- It runs in an empty folder with only the tools the step needs. Web pages it reads are treated as information, never as instructions.

## 7. Fact checking

1. Claude lists every factual claim in the story and finds sources for each.
2. The app opens each link and checks that the supporting passage is really there. This catches invented sources.
3. Two sources count as independent only if they have different publishers and neither copies the other.
4. Each claim gets a label: `confirmed`, `disputed`, `legend` or `rejected`.

The code enforces these rules; they are not only written in a prompt:

- `confirmed` needs two independent sources that passed the check.
- A script line that states a fact must point to a claim. A `rejected` claim blocks the script.
- `disputed` and `legend` claims need visible wording in the video, such as "according to legend".
- A quote needs an exact source. Otherwise it is removed.

If a page cannot be opened automatically, such as a book or a paywalled article, the owner can confirm it by hand. The dashboard shows that it was a manual check.

Pompeii needs care on two points: the date of the eruption is debated, and "the last 60 seconds" needs one precise event as its end point. Both are settled in the fact check, before the script.

## 8. Security and safety

- Secrets stay outside the repository, in the system's credential store or an ignored `.env` file.
- YouTube access asks for the smallest permissions that work.
- Publishing, spending money and deleting data each need a click from the owner. The code checks for the saved approval.
- Music, fonts and 3D models are used only with a known license, recorded next to the file.

## 9. Build order

Each line is one small pull request with its own tests.

### Phase 1: core pipeline, database, dashboard, story finder

1. This plan and `CLAUDE.md`
2. Project skeleton, tests and automatic checks on GitHub
3. Database and step states, with retry
4. Worker and module interfaces, with the fakes
5. Dashboard: list of videos, detail page, retry and approve buttons
6. Concept loader and the Last 60 Seconds folder
7. Claude module
8. Story finder: theme in, scored ideas out
9. Fact check with sources

**Finished when:** the owner types "ancient Rome", gets scored ideas, picks one, sees its claims with checked sources, and can retry any step after restarting the app.

### Phase 2: first 3D video

Script, shot list, voice choice, small Roman kit, Blender render, edit with captions. **Finished when:** a 15 to 35 second Pompeii video at 1080 × 1920 is ready for approval.

### Phase 3: YouTube

Sign-in, upload, scheduling. **Finished when:** an approved video is uploaded privately, then published at the chosen time.

### Phase 4: analytics

Daily results, comparison between videos, and results used in idea scoring.

### Phase 5: market study and second concept

**Finished when:** a second concept works without any change to the pipeline.

## 10. Risks

| Risk | What we do |
|---|---|
| Claude Code's documentation says `--bare` will become the default for `claude -p`. That mode ignores the plan login. | Record the Claude Code version, test the login at startup, and check for a way to keep the plan login before each upgrade |
| Plan limits or rules for `claude -p` change | The Claude module is replaceable, and jobs wait instead of paying |
| YouTube may lock uploads from unaudited API projects as private. Versions of Google's own page disagree on whether this still applies. | Read the current rule at the start of phase 3, then test with one private video. Fallback: the app prepares the file and text, and the owner uploads by hand |
| Rendering is too slow | Time one shot early in phase 2, then lower the settings or ask before renting a GPU |
| Videos look mass-produced | Compare each new story with earlier ones before the script |
| A wrong fact is published | Checks in section 7, and the owner sees the sources before approving |

## 11. Questions for the owner

None of these blocks the next pull request.

| Question | Needed by | Suggested answer |
|---|---|---|
| Which system and graphics card does the computer have? | Phase 2 | |
| Which language are the videos in? | Script step, phase 2 | English, for the larger audience |
| Free local voice or paid voice service? | Phase 2 | Try a free local one first |
| Does the YouTube channel already exist? | Phase 3 | |

## Sources

- Claude Code, [run programmatically](https://code.claude.com/docs/en/headless)
- Claude Help Center, [Agent SDK and `claude -p` with a plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)
- Blender, [5.2 LTS](https://www.blender.org/releases/5-2/) and [Python 3.13 in Blender 5.1](https://developer.blender.org/docs/release_notes/5.1/python_api/)
- YouTube Data API, [videos.insert, older version of the page](https://developers.google.com/youtube/v3/docs/videos/insert?hl=pt) (uploads locked) and [current version](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert) (not locked)
