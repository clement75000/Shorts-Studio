# Shorts Studio

App that manages 3D YouTube Shorts end to end: market study → idea → fact check → script → shot list → 3D render → edit → approval → publish → analytics → back to ideas.

First concept: **Last 60 Seconds**, the final minute before a famous historical event. It starts with ancient Rome and a Pompeii episode. Videos are 15 to 35 seconds, 9:16, in a stylized miniature 3D look.

Read `docs/technical-plan.md` before designing or building anything. It holds the design, the build order and the open questions. If a change departs from it, update it in the same pull request.

## Status

Planning. There is no app code yet, so there are no install, run or test commands. Add them here in the pull request that creates them.

## Architecture rules

- Python app, Blender for 3D, small web dashboard.
- One shared pipeline. A concept is a plug-in with its own prompts, 3D kit, video template and scoring rules. The pipeline never contains concept-specific code.
- Claude, voice, 3D engine and YouTube each sit behind a replaceable module. Only that module's adapter may call the outside tool.
- Claude runs through `claude -p` on the owner's plan. Never use a paid API key, and never pass `--bare`, which ignores the plan login.
- Every step saves its result and can be retried on its own.
- Rendering runs on the owner's computer or a rented GPU, never in a cloud thread.

## Content rules

- At least two reliable, independent sources per factual claim.
- Label legends and disputed facts. Never invent quotes or dates.
- Imply violence, don't show it.
- Each video needs a distinct story, not a reworded copy.

## Working rules

- Work in small steps. Run the tests before saying something is done, and say plainly what was not tested.
- One branch and one pull request per feature. Never push straight to `master`.
- Never commit passwords, tokens or keys.
- Ask the owner before publishing a video, spending money or deleting data.
- Tests never call Claude, YouTube or a paid service. They use the fake version of each module.
- The owner is new to development: explain choices in plain words and give exact commands.
