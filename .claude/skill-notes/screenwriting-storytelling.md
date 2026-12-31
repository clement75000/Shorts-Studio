# Notes for the screenwriting-storytelling skill

- **Format:** vertical videos of 15 to 35 seconds, told by one calm voice in the present tense, in
  English first. Captions repeat the voice, so an extra text on the screen says something else.
- **Series:** Last 60 Seconds, the final minute before a famous historical event. Its voice and its
  rules are in `concepts/last_60_seconds/prompts/script.md` of the owner's folder, which
  `shorts-studio folder` shows.
- **Facts win over the story.** Every line rests on a checked fact or is marked "not a fact". Never
  add a detail, a motive, a feeling or a line of dialogue because the story needs it. Real people
  say nothing that a source does not quote.
- **Violence:** real events such as a murder may be named, and are never shown or described. Do not
  replace a real event by a gentler one: that would be false. This wins over the skill's own rule.
- **In the app:** `src/shorts_studio/storytelling.py` sends pages of the skill to the story finder,
  the script, the script editor and the shot list. Keep the names of these pages.
- **Where scripts are kept:** in the app's database, and only the owner approves them. Do not write
  to the database.
