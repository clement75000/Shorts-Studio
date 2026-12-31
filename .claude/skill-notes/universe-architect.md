# Notes for the universe-architect skill

- **Where:** `universes/<id>/` of the owner's folder, which `shorts-studio folder` shows. It is not in
  this repository, so keep a copy before a change. A concept finds the one with its own id, with dashes, by itself.
  To share another one, write `universe = "<id>"` in its `concept.toml`,
  and several concepts can share one.
- **Packages:** the app reads three files, for the whole series. Make them after the first release,
  and save them, so that each later release makes them again:

  ```sh
  U extract <id> --for screenwriting --characters all --locations all --objects all --save series-screenwriting
  U extract <id> --for motion --characters all --locations all --objects all --save series-motion
  U extract <id> --for video --characters all --locations all --objects all --save series-video
  ```

- **Who approves:** the owner. The app refuses a universe that was never released.
- **Tools:** everything is built with code in Blender (EEVEE, 6 GB graphics card), from the kit of
  the concept. No image or video model is used, so a rule must be possible to model, light or move.
- **Real history:** in a concept with a fact check, such as Last 60 Seconds, a universe only decides
  how things are shown and told: light, colors, camera, tone, motifs. It never adds people, objects,
  places or events, because viewers would believe them.
- **Look:** a concept with a universe still has `art_direction/<style>.md`. Keep in it only what the
  universe does not say.
  If `universes/<id>/look.json` exists, the owner asked for another style in the app. It replaces
  the style, the look and the style guide of the concept. Keep it in line with the universe.
