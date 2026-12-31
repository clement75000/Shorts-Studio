# Notes for the motion-video-design skill

- **Format:** 1080 × 1920, 24 frames per second, 15 to 35 seconds, for phones.
- **Renderer:** Blender with EEVEE. The camera is in `src/shorts_studio/blender/stage.py`, and the
  movements of people and things are plain numbers in `concepts/<concept>/kit/moves.py`. Texts are
  added by FFmpeg in `src/shorts_studio/video.py`.
- **Joins:** straight cuts only, in the silence before a word. There is no music yet.
- **Lengths:** a shot lasts 1 to 6 seconds, and the recorded voice decides where it can start.
- **Register:** cinematic and restrained. The concept's `art_direction/<style>.md` wins.
- **In the app:** `src/shorts_studio/motion.py` sends `cinematography.md` and `video-editing.md` to
  the shot list, and `cinematography.md` and `animation-principles.md` to the art director. Keep
  these file names. The 3D work opens the skill by itself.
- **To see a movement:** the app keeps a `strip.png` for each shot in `scenes/<video>/looks` of the
  owner's folder, which `shorts-studio folder` shows.
  Never start Blender while the app renders.
