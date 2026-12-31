# Notes for the art-director skill

- **Where:** `shorts-studio folder` shows the owner's folder, which holds everything the app makes.
  The paths below that are not in `src/` start there.
- **Style guides:** `concepts/<concept>/art_direction/<style>.md`, one per look of a concept.
- **In the app:** `src/shorts_studio/art_direction.py` does the review during the preview step. It
  sends `references/scorecard.md` to Claude, so its criteria and its pass mark must stay the same as
  in the code. The app checks it each time it gets the skills. The app adds a seventh score,
  motion, judged from strips with the motion-video-design skill.
- **Pictures:** the app keeps those that the director saw in `scenes/<video>/looks`. A preview
  is `videos/<video>/preview/<attempt>/preview.mp4`. Never start Blender while the app renders.
- **Never shown:** wounds, blood, bodies, killing, and any text inside the 3D pictures.
- **Lessons:** in the app's database, changed on its Lessons page. Do not write to the database;
  give the lesson to the owner.
