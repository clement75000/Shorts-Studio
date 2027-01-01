"""The `shorts-studio voice` commands: signing in, a check, the choice and a comparison."""

import getpass
import os
import re
import shutil
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from shorts_studio import azure_voice, sound, ttsforfree
from shorts_studio.azure_voice import FREE_CHARACTERS, OMNI, STANDARD, AzureVoice
from shorts_studio.database import open_database
from shorts_studio.modules import Part, VoiceError
from shorts_studio.narration import NarrationError, load_names, prepare, time_words
from shorts_studio.paths import PRONUNCIATIONS
from shorts_studio.store import Store
from shorts_studio.video import VideoError
from shorts_studio.voices import (
    CHOICES,
    EdgeVoice,
    SavedVoice,
    VoiceSettings,
    load_settings,
    save_settings,
)

CHECK_TEXT = "It is a quiet evening."


def use_voice(action: str, choice: str | None = None, *, data: Path) -> int:
    try:
        if action == "key":
            save_key(data)
        elif action == "forget-key":
            print("Key deleted." if azure_voice.forget_key() else "No key was saved.")
        elif action == "login":
            ttsforfree.sign_in()
            print("Signed in. Now run: shorts-studio voice check ttsforfree")
        elif action == "logout":
            print("Signed out." if ttsforfree.sign_out() else "You were not signed in.")
        elif action == "check" and choice == ttsforfree.SERVICE:
            check_actors(data)
        elif action == "check":
            check(data)
        elif action == "use":
            choose(data, choice)
        else:
            return compare(data)
    except (VoiceError, NarrationError, VideoError) as error:
        print(error)
        return 1
    return 0


def save_key(data: Path, ask: Callable = input, ask_key: Callable = getpass.getpass) -> None:
    settings = load_settings(data)
    region = ask(f"Location of the Speech resource (Enter for {settings.region}): ")
    region = re.sub(r"\s", "", region).lower() or settings.region
    if not re.fullmatch(r"[a-z0-9]{3,30}", region):
        raise VoiceError("Write the location with letters only, such as francecentral")
    key = ask_key("Paste the key, then press Enter (it stays hidden): ").strip()
    azure_voice.save_key(key)
    save_settings(data, VoiceSettings(settings.use, region))
    print("Key saved in Windows Credential Manager. Now run: shorts-studio voice check")


def check(data: Path) -> None:
    data.mkdir(parents=True, exist_ok=True)
    audio = data / "voice-check.wav"
    # Not the saved copy: the check must really ask Azure, so its characters count too.
    voice = AzureVoice(load_settings(data).region)
    speech = SavedVoice(voice, data, reuse=False).speak(CHECK_TEXT, audio)
    print(f"Azure answered: {speech.seconds:.1f} seconds, {len(speech.words)} words timed.")
    play(audio)
    print(_used(data))
    print("Everything works.")


def check_actors(data: Path) -> None:
    """Asks again each time, so it uses one of the few daily requests of a free account."""
    service = ttsforfree.TTSForFree()
    actors = service.actors("en")
    print(f"Signed in. {len(actors)} natural voices in English. Asking one to speak...")
    job = service.start([Part(CHECK_TEXT, actors[0].name)], "en")
    with closing(open_database(data / "studio.db")) as connection:
        Store(connection).add_voice_use(service.service, actors[0].name, len(CHECK_TEXT))
    received = data / "voice-check.mp3"
    received.write_bytes(service.collect(job, 1)[0])
    audio = data / "voice-check.wav"
    _, seconds = sound.join([sound.read_line(received)], audio)
    received.unlink()
    print(f"{actors[0].name} answered: {seconds:.1f} seconds.")
    play(audio)
    left = service.credits()
    print("Credits left: " + (f"{left:,.0f}" if left is not None else "the service did not say"))
    print("Everything works.")


def play(audio: Path) -> None:
    """The owner must hear the voice: bytes that arrived do not prove that it sounds right."""
    print(f'You should now hear: "{CHECK_TEXT}"')
    try:
        import winsound

        winsound.PlaySound(str(audio), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
    except ImportError, RuntimeError:
        print("This computer could not play it.")
    print(f"To hear it again, open {audio}")


def choose(data: Path, choice: str | None) -> None:
    settings = load_settings(data)
    if choice is None:
        print(f"In use: {settings.use}. Choices: {', '.join(CHOICES)}")
        return
    if choice == ttsforfree.SERVICE:
        ttsforfree.check_signed_in()
    elif choice == AzureVoice.service:
        azure_voice.load_key()  # says what to do if there is none
    save_settings(data, VoiceSettings(choice, settings.region))
    print(f"In use: {choice}. Run the Voice step of a video again to hear it.")


def compare(data: Path) -> int:
    """Reads the newest script with each voice, into files with the same text."""
    language, lines = _newest_script(data)
    text, places = prepare(lines, load_names(PRONUNCIATIONS / f"{language}.toml"))
    region = load_settings(data).region
    voices = {
        "1 draft.mp3": EdgeVoice(),
        "2 azure standard.wav": AzureVoice(region, STANDARD),
        "3 azure omni.wav": AzureVoice(region, OMNI),
    }
    folder = data / "voice-comparison"
    shutil.rmtree(folder, ignore_errors=True)  # only copies: the originals are in data/voice
    folder.mkdir(parents=True)
    made = 0
    for name, voice in voices.items():
        try:
            speech = SavedVoice(voice, data).speak(text, folder / name)
        except VoiceError as error:
            print(f"{name}: failed. {error}")
            continue
        made += 1
        try:
            time_words(text, places, speech.words)
            timings = "word timings match the script"
        except NarrationError:
            timings = "word timings do NOT match the script"
        cost = voice.billed(text)
        print(f"{name}: {speech.seconds:.1f} seconds, {cost} characters, {timings}.")
    print(_used(data))
    print(f"Listen to the files in {folder}")
    if made and hasattr(os, "startfile"):
        os.startfile(folder)  # noqa: S606 - opens our own folder in the Explorer
    return 0 if made == len(voices) else 1


def _newest_script(data: Path) -> tuple[str, list]:
    with closing(open_database(data / "studio.db")) as connection:
        store = Store(connection)
        for project in sorted(store.projects(), key=lambda project: -project.id):
            script = store.latest_results(project.id, before="voice").get("script")
            if script:
                print(f"Script: {project.title}")
                return project.language, [x for x in script.output["lines"] if x["spoken"]]
    raise VoiceError("There is no script to read yet. Approve a script in the dashboard first")


def _used(data: Path) -> str:
    with closing(open_database(data / "studio.db")) as connection:
        used = Store(connection).voice_use().get(AzureVoice.service, 0)
    return f"Azure characters this month: {used:,} of {FREE_CHARACTERS:,} free."
