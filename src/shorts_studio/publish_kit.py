"""The files to post of an approved video, in the format that the owner's three apps share.

`videos/<video>/publish` holds the finished video, `short-<name>.json` with everything that YouTube
asks, the same as a text to read, and `posted.json`, which says where and when it was posted. The
media studio skill owns this format: its script checks the file and writes the text. Nothing here
uploads anything.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shorts_studio.claude_code import ALLOWED_VARIABLES
from shorts_studio.folders import write_whole
from shorts_studio.node import ToolError, check_node
from shorts_studio.skills import Skill, SkillError
from shorts_studio.store import Project, Store
from shorts_studio.video import VideoError, measure

SKILL = Skill("media", "studio")
SCRIPT = "scripts/publish-json.mjs"
EXAMPLES = "references/publish-schema/examples/good"
FOLDER = "publish"  # in the folder of the video
APPROVAL = "final_approval"
VIDEO, POSTED = "publish/1", "posted/1"
POSTED_FILE = "posted.json"
SITE = "youtube"  # the only one that the app writes words for
LONGEST_NAME = 60
LONGEST_LINK = 500
SECONDS = 60  # for the script
AI_MUSIC = (
    "An AI model made the music. YouTube asks to declare AI music only when it is the main focus"
    " of a video."
)
# One posted.json and one kit at a time, as each page that the browser asks for has its own thread.
ONE_AT_A_TIME = threading.Lock()

CODE = """
const { checkVideo, copyFile, madeFrom } = await import(process.argv[1]);
let text = '';
for await (const part of process.stdin.setEncoding('utf8')) text += part;
const video = JSON.parse(text);
const { faults } = checkVideo(video, video.id);
const made = faults.length ? {} : { text: copyFile(video), mark: madeFrom(video.id) };
process.stdout.write(JSON.stringify({ faults, ...made }));
"""


class KitError(Exception):
    """The files to post could not be saved. The message is written for the owner."""


@dataclass(frozen=True)
class Posted:
    at: str
    url: str
    is_this_one: bool  # False if the video was approved again after it was posted


@dataclass(frozen=True)
class Kit:
    """What the page of a video shows."""

    folder: Path
    video: Path
    title: str
    description: str
    posted: Posted | None
    problem: str = ""  # why posted.json cannot be used


def folder_of(data: Path, video: int) -> Path:
    return data / "videos" / str(video) / FOLDER


def make(folder: Path, project: Project, approved: Mapping[str, Any], real_events: bool) -> Path:
    """Saves the video that the owner approves, and all that is needed to post it.

    Approved again, it replaces the files of before. What another app or a person added to them
    stays only if the video is the same: words about an older one could be wrong.
    """
    with ONE_AT_A_TIME:
        try:
            return _make(folder, project, approved, real_events)
        except (OSError, VideoError, ToolError, SkillError) as error:
            raise KitError(str(error)) from error


def _make(folder: Path, project: Project, approved: Mapping[str, Any], real_events: bool) -> Path:
    finished, details = Path(approved["video"]), approved["details"]
    before = _ours(folder, project)
    name = before["id"] if before else _name(project)
    found = measure(finished)
    ours = {
        "schema": VIDEO,
        "id": name,
        "source": {"app": "shorts-studio", "project": str(project.id)},
        "kind": "short",
        "language": project.language,
        "video": {
            "file": f"videos/{name}.mp4",
            "sha256": _digest(finished),
            "seconds": round(found.seconds, 2),
            "width": found.size[0],
            "height": found.size[1],
        },
        "pictures": {"pick": None, "all": []},
        "youtube": {
            "title": details["title"],
            "titles": [details["title"]],
            "description": details["description"],
            "tags": [],  # the hashtags are in the description
            "category": "EDUCATION" if real_events else "ENTERTAINMENT",
            "madeForKids": details["for_children"]["answer"],
            "isAiGeneratedContent": details["altered"]["answer"],
        },
        "rights": {"platforms": [SITE], "credits": approved.get("credits", [])},
    }
    if details.get("ai_music"):
        ours["notes"] = AI_MUSIC
    if before and before["video"]["sha256"] == ours["video"]["sha256"]:
        kept = {key: before[key] for key in ("pictures", "rights", "notes") if key in before}
        ours = before | ours | kept
        ours["rights"] = kept["rights"] | {"credits": ours["rights"]["credits"]}
    text, mark = _check(ours)
    for part in ("videos", "miniatures", "screenshots"):
        (folder / part).mkdir(parents=True, exist_ok=True)
    _copy(finished, folder / ours["video"]["file"], ours["video"]["sha256"])
    write_whole(folder / f"{name}.json", _json(ours))
    words = folder / f"{name}.md"
    if not words.is_file() or mark in words.read_text(encoding="utf-8", errors="replace"):
        write_whole(words, text)  # a text that somebody wrote by hand is never replaced
    write_whole(folder / "README.md", _readme(ours))
    return folder / f"{name}.json"


def make_missing(store: Store, data: Path) -> list[str]:
    """The files of the videos that were approved before the app made them. Returns problems."""
    problems = []
    for project in store.projects():
        steps = {step.name: step for step in store.steps(project.id)}
        approval = steps.get(APPROVAL)
        if approval is None or not approval.finished or approval.out_of_date:
            continue
        folder = folder_of(data, project.id)
        try:
            if _ours(folder, project) is None:
                approved = store.attempts(project.id, APPROVAL)[-1].output
                make(folder, project, approved, "fact_check" in steps)
        except (KitError, KeyError, TypeError) as error:
            problems.append(f"The files to post of “{project.title}” are not ready: {error}")
    return problems


def read(folder: Path, project: Project) -> Kit | None:
    """The files to post, or None when they are not there."""
    try:
        made = _ours(folder, project)
        video = folder / made["video"]["file"] if made else None
        if made is None or video is None or not video.is_file():
            return None
        title, description = made["youtube"]["title"], made["youtube"]["description"]
        sha256 = made["video"]["sha256"]
    except KitError, KeyError, TypeError:
        return None
    try:
        mark = _posted(folder)["posted"].get(made["id"], {}).get(SITE)
    except KitError as error:
        return Kit(folder, video, title, description, None, str(error))
    posted = None
    if mark:
        posted = Posted(mark["at"], mark.get("url", ""), mark.get("sha256", sha256) == sha256)
    return Kit(folder, video, title, description, posted)


def mark_posted(folder: Path, project: Project, link: str) -> None:
    """Notes that the owner posted the video, for this app and the others."""
    link = link.strip()[:LONGEST_LINK]
    if re.match(r"[\w-]+(\.[\w-]+)+([/?#]|$)", link):
        link = f"https://{link}"
    if link and not re.match(r"https?://[^\s/]\S*$", link):
        raise KitError("This is not a web address. Copy it from YouTube, or leave it empty")
    with ONE_AT_A_TIME:
        made = _ours(folder, project)
        if made is None:
            raise KitError("The files to post are missing. Start the app again")
        whole = _posted(folder)
        sites = whole["posted"].setdefault(made["id"], {})
        mark = {key: value for key, value in sites.get(SITE, {}).items() if key != "url"}
        sha256 = made["video"]["sha256"]
        if "at" not in mark or mark.get("sha256", sha256) != sha256:  # else only its link changes
            mark["at"] = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        sites[SITE] = mark | {"sha256": sha256} | ({"url": link} if link else {})
        write_whole(folder / POSTED_FILE, _json(whole))


def unmark_posted(folder: Path, project: Project) -> None:
    with ONE_AT_A_TIME:
        made, whole = _ours(folder, project), _posted(folder)
        if made and whole["posted"].get(made["id"], {}).pop(SITE, None):
            if not whole["posted"][made["id"]]:
                del whole["posted"][made["id"]]
            write_whole(folder / POSTED_FILE, _json(whole))


def check_skill() -> None:
    """Sends the skill's own example through the same work, to see that the app can use it."""
    for path in sorted((SKILL.path(SCRIPT).parents[1] / EXAMPLES).glob("short-*.json")):
        _check(json.loads(path.read_text(encoding="utf-8")))


# --- Small parts -----------------------------------------------------------------------------


def _ours(folder: Path, project: Project) -> dict[str, Any] | None:
    """The file that the app made for this video. Its name stays when the title changes."""
    for path in sorted(folder.glob("short-*.json")):
        try:
            made = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise KitError(f"This file cannot be read, so it was left as it is: {path}") from error
        source = made.get("source") if isinstance(made, dict) else None
        wanted = {"app": "shorts-studio", "project": str(project.id)}
        if not isinstance(source, dict) or not wanted.items() <= source.items():
            continue  # another app's
        known = made.get("schema") == VIDEO and made.get("id") == path.stem
        if not known or not isinstance(made.get("video"), dict) or "sha256" not in made["video"]:
            raise KitError(f"This file is not in the format that the app knows: {path}")
        return made
    return None


def _name(project: Project) -> str:
    plain = unicodedata.normalize("NFKD", project.title).encode("ascii", "ignore").decode()
    words = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:LONGEST_NAME].strip("-")
    return f"short-{words or project.id}"


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _copy(finished: Path, target: Path, sha256: str) -> None:
    """A copy, so that a later render never changes a file that may be posted already."""
    if target.is_file() and _digest(target) == sha256:
        return
    new = target.parents[2] / f"{target.name}.new"  # never half a video among the files to post
    shutil.copyfile(finished, new)
    new.replace(target)


def _posted(folder: Path) -> dict[str, Any]:
    path = folder / POSTED_FILE
    if not path.exists():
        return {"schema": POSTED, "posted": {}}
    try:
        whole = json.loads(path.read_text(encoding="utf-8-sig"))
        good = whole["schema"] == POSTED and all(
            isinstance(mark["at"], str) and datetime.fromisoformat(mark["at"])
            for sites in whole["posted"].values()
            for mark in sites.values()
        )
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        good = False
    if not good:
        raise KitError(
            f"{path} cannot be read, so nothing in it was changed. Another app may have written a"
            " newer version: update Shorts Studio, or move this file away"
        )
    return whole


def _json(data: Mapping[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _readme(made: Mapping[str, Any]) -> str:
    video, name = made["video"], made["id"]
    size = f"{video['seconds']:.0f} s, {video['width']} × {video['height']}"
    return f"""# Publish: {made["youtube"]["title"]}

| Media | Video | Miniatures | Copy |
|---|---|---|---|
| Short | `{video["file"]}` ({size}) | none | `{name}.md`, made from `{name}.json` |

`miniatures/` and `screenshots/` are empty: this Short has no cover of its own, and no store page.

## Before posting

Read the title and the description once. `posted.json`, if it is here, says what is posted already.
"""


def _check(video: Mapping[str, Any]) -> tuple[str, str]:
    """The text to read, and the sentence that says the app made it, both by the skill."""
    script = SKILL.path(SCRIPT)
    kept = {name: value for name, value in os.environ.items() if name.upper() in ALLOWED_VARIABLES}
    try:
        done = subprocess.run(  # noqa: S603 - a fixed command, without a shell
            [check_node(), "--input-type=module", "--eval", CODE, script.resolve().as_uri()],
            cwd=script.parent,
            env=kept,
            input=json.dumps(video),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        answer = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise ToolError(f"The studio skill's script did not work: {error}") from error
    if answer["faults"]:
        raise ToolError(f"The file for the other apps has a mistake: {answer['faults'][0]}")
    return answer["text"], answer["mark"]
