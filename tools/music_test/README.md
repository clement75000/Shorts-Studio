# Music test

Makes six short pieces with ACE-Step 1.5 on your computer, to see whether your graphics card can do it and whether you like the sound.

ACE-Step is in the `music-model` folder of your Shorts Studio folder, with its own Python 3.12. Nothing is installed in Windows.

## Run it

Close games and other programs that use the graphics card. In PowerShell, from the project folder:

```powershell
$model = "F:\Videos\Shorts-Studio\music-model"
1..6 | ForEach-Object { & "$model\app\.venv\Scripts\python.exe" -I tools\music_test\make.py "$model\app" "$model\test\all" --only $_ }
```

It starts once for each piece, because the program keeps about 0.3 GB of the card's memory after the first one.

## Result on a GTX 1660 Ti (6 GB), 1 January 2027

| | |
|---|---|
| Version | ACE-Step commit `2e59c9d`, model `acestep-v15-turbo`, without its language model |
| 35 seconds of music | 31 seconds, with the start |
| Memory | at most 5.0 GB, which the script sets as a limit |
| 16-bit numbers, the program's own choice for this card | **broken**: every sample is an error |
| The same with `cudnn.benchmark`, a cure often given for this family of cards | still broken |
| `bf16` numbers, and full precision for the last stage | works, and it is the default here |

Pieces end before their full length, with up to 2 seconds of silence. So the app must ask for more than it needs, then cut.

The sound itself needs your ears: no program can judge it.
