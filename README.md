# Shorts Studio

An app that manages 3D YouTube Shorts from idea to publication:

market study → universe (once per concept) → idea → fact check → script → voice → shot list → storyboard → texts on screen → soundtrack → preview → 3D render → edit → publishing details → approval → publish → analytics

The first concept is **Last 60 Seconds**: the final minute before a famous historical event, from any time and place. The second one is **Tiny Stories**: invented cartoon stories of 8 to 10 seconds.

## Status

Early development. The app finds and scores real story ideas with Claude, checks their facts and writes the script. The steps after that work only with pretend videos and fake tools. The [technical plan](docs/technical-plan.md) lists what comes next.

## Install on Windows

Run these commands in PowerShell. You need [Git](https://git-scm.com), Python 3.15 and Node.js, which checks the universe of a concept and draws animated texts. If Python or Node.js is missing, install it, then open a new PowerShell window:

```powershell
winget install --id Python.Python.3.15 --exact
winget install --id OpenJS.NodeJS.LTS --exact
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

## See what Claude used

Open **Usage** in the dashboard. It shows the work of Claude by period, series, video, step and model. The value in dollars is what the same work would cost at the prices of Claude's API. You use your Claude plan, so you did not pay it.

## Choose your folder

Everything the app makes is in one folder, outside the project: videos, pictures, sound, lessons, concepts and universes. At first it is `F:\Videos\Shorts-Studio`, or `Videos\Shorts-Studio` in your user folder if the computer has no drive F:.

To choose another one, open **Settings** in the dashboard, click **Choose…**, then **Move here**. Stop the app with `Ctrl+C` and start it again. It copies the files, checks every copy, then deletes them from the old folder. If something goes wrong before the end, the old folder stays in use and nothing is deleted.

Git keeps no copy of this folder, so include it in your backups. Close the app before you copy it.

If its drive has another letter one day, the app stops and says so. Show it the new place:

```powershell
.\.venv\Scripts\shorts-studio.exe folder "G:\Videos\Shorts-Studio"
```

## Connect Claude

The app uses your own Claude plan, never a paid key. It has its own sign-in, separate from VS Code and the desktop app.

1. Turn **usage credits** off in your [Claude usage settings](https://claude.ai/settings/usage). The app cannot control this setting, and with credits on, use beyond your plan's limits can be charged.
2. If `claude --version` does not work in PowerShell, install Claude Code, then open a new window:

   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```

3. Sign in, then run the check. The check asks Claude one short question:

   ```powershell
   .\.venv\Scripts\shorts-studio.exe claude login
   .\.venv\Scripts\shorts-studio.exe claude check
   ```

## Find stories

```powershell
.\start.ps1
```

This opens the dashboard, and installs the app first if needed. After an update, it also installs the libraries that changed. The first start also installs [Remotion](https://www.remotion.dev), which draws the animated texts: about 550 MB, once. `.\.venv\Scripts\shorts-studio.exe texts check` tests it with a short video. If Windows refuses to run the script, use `powershell -ExecutionPolicy Bypass -File .\start.ps1`.

Type a theme, such as "great inventions", and click **Find stories**. In the first video of a concept, Claude first proposes its universe: the look and the rules that all its videos will share. Approve it once, or say what to change. After you choose a story, its facts are checked on the web: open **Fact check** in the list of steps to see each claim with its sources. The app then writes a script from the proven facts and waits for your approval. Each of these steps uses some of your Claude plan; the fact check uses the most. Videos are kept in [your folder](#choose-your-folder).

## Follow Claude's chat

On a video's page, click **Claude's chat**. A panel opens at the side and shows the conversation between the app and Claude while it happens: the question, what Claude says and does, and its answer. Click a line such as "The app asks" to read it whole, and choose an older conversation in the menu. **Hide** closes the panel, and the app remembers your choice.

## Listen to the voice

After you approve the script, Claude chooses the voices and the app reads it aloud. Open **Voice** in the list of steps to listen. To change a voice, use **Change the voices** on the storyboard.

If a name sounds wrong, open `pronunciations/en.toml`, write the name as it should sound, and click **Run again** in the Voice step. Captions keep the normal spelling.

## Give each person a voice

TTSForFree has many voices, so a narrator and characters can each have their own. You need a free account, and no key:

```powershell
.\.venv\Scripts\shorts-studio.exe voice login             # opens your browser to sign in
.\.venv\Scripts\shorts-studio.exe voice check ttsforfree  # plays one short sentence, shows your credits
.\.venv\Scripts\shorts-studio.exe voice use auto          # Claude chooses: TTSForFree first, then Azure
```

Claude chooses the voices, and the narrator keeps the same one in every video of a concept. The free account has 2,000 credits and allows about 10 requests a day. A script of 35 seconds takes about 235 credits. `voice logout` signs you out.

## Connect Azure's voices, for when TTSForFree cannot speak

You need an Azure Speech resource on the free F0 tier. In the Azure portal, open it, click **Manage keys** and copy **KEY 1**. Never send this key to anyone, and never put it in a file.

```powershell
.\.venv\Scripts\shorts-studio.exe voice key      # asks for the location and the key
.\.venv\Scripts\shorts-studio.exe voice check    # plays one short sentence
.\.venv\Scripts\shorts-studio.exe voice compare  # reads your newest script with every voice
```

Claude then uses these voices when TTSForFree cannot speak. `voice use azure` uses only them, and `voice use draft` a free voice for tests by ear. The app stops before 500,000 characters a month. `voice forget-key` deletes the key from your computer.

## Approve the storyboard

After the shot list, the app draws one quick picture of every shot. Claude first builds simple versions of the places, clothes and things of this story, because the shared 3D parts are plain on purpose. This uses your Claude plan and takes a while. The art director looks at them and Claude corrects the shots, twice at most. Then the app waits for you: nothing long starts before you approve. The pictures show the story, the places, the light and the camera; people and materials are still simple.

- Under each shot, you see what Claude corrected and why, with the picture before.
- To change something, click **Ask Claude to change it** under a shot, or write under the pictures for the whole video. Then click **Send to Claude**.

Videos that you started before this version do not have this step.

## Watch the preview

The storyboard and the preview need **Blender 5.2** on your computer, from [blender.org](https://www.blender.org/download/lts/), installed in its usual folder.

When you approve the storyboard, Claude first designs the texts on the screen: captions, countdown and source note. If you do not like them in the preview, write what you want and choose **Only the texts**: the 3D scenes stay as they are.

Claude also chooses the music of each series and a few sound effects, and every video gets its own piece. An AI model makes it on your computer, for free. Install it once, with the app closed (13 GB, for an NVIDIA card with 6 GB or more):

```powershell
.\.venv\Scripts\shorts-studio.exe music install
.\.venv\Scripts\shorts-studio.exe music check
```

Without it, a simpler program composes the music. The **Soundtrack** tab of a video plays two versions: you can take the other one, or want no music in the series. For anything else, refuse the preview, choose **Only the sound** and say what you want, such as "something happier".

Then the Preview step starts. Claude improves the 3D scenes, and an art director, also Claude, looks at a few pictures and may ask for corrections, twice at most. The page then shows its scores. This has no time limit: it can take several hours and uses a lot of your Claude plan. If the scenes cannot be finished, the step stops and says why, and "Run again" goes on from the saved work. Under "Skills at work", the page shows which skill does what, and what it delivered. It uses your graphics card, so close games and other heavy programs. When it is done, watch the video and approve it, or refuse it, say what to change, and choose what Claude does again: the plan of the shots, or only the 3D work.

## Keep 3D parts for later videos

Before the final approval, Claude takes a few good 3D parts out of the finished video, such as a desk, a street or a coat. You see their pictures under the video. When you approve it, the app saves them in the `universes` folder of your folder, with a country and years. Only later stories of the same country and time get them. To forget a part, delete its folder in `universes`, under `parts`.

## Post the video

The app does not upload anything yet. When you approve a video, it saves the files to post in the `publish` folder of that video, in `videos` of [your folder](#choose-your-folder), and the page shows **Ready to post**:

1. Download the video there, and post it in YouTube Studio with the title and description beside it.
2. Paste its address and click **I posted it**. This is only a note on your computer, and the app will never upload that video a second time.

Flight-Studio and Sim-Pilot use the same kind of folder. Videos that you approved before this version get theirs when the app starts.

## Licence

All rights reserved: not to be copied or reused without permission. See [LICENSE](LICENSE).
