# One-shot Blender test

Renders two seconds of a miniature Roman street on your computer, to answer three questions:

1. Do you like the look?
2. How long would a 35-second video take?
3. Does it fit in your graphics card's memory?

The scene is a test of style. It is not a fact-checked picture of Pompeii.

## Before you start

- Install **Blender 5.2 LTS** from [blender.org](https://www.blender.org/releases/5-2/), in the folder it suggests.
- Close games, video editors and other programs that use the graphics card.
- Stay signed in to Windows and leave the computer alone during the test.

## Run it

In PowerShell, from the project folder:

```powershell
# 1. Short trial, to check that everything works
py -3.15 tools\blender_test\run.py --quick

# 2. The real test
py -3.15 tools\blender_test\run.py
```

If Blender is installed somewhere else, add its path:

```powershell
py -3.15 tools\blender_test\run.py --blender "D:\Blender\blender.exe"
```

To stop the test, press `Ctrl+C`.

## Read the result

The results are in a new folder inside the `blender-test` folder of your Shorts Studio folder, which the Settings page of the app shows:

| File | What it is |
|---|---|
| `shot.mp4` | The two-second video. Watch this first |
| `report.txt` | Times, memory, the estimate and what to do next |
| `report.json` | The same, with every detail |
| `eevee`, `cycles` | The pictures. Compare frame 25 in both folders |
| `street.blend` | The scene, which you can open in Blender |

To delete everything afterward, delete that `blender-test` folder.

## How it measures

- **Memory** is the whole card's, read twice a second, so it includes Windows and other open programs.
- **The estimate** is 840 frames at the average time, plus the start-up time of 8 shots. The first frame is left out of the average because Blender prepares the scene during it.
- A real video will have different scenes, so treat the estimate as a first idea.
