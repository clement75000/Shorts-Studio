"""The voices of TTSForFree: a narrator and characters, each with their own voice.

The app talks to the address that the service offers to assistants, without Claude. The owner signs
in with their browser, so there is no key. The sign-in lives in Windows Credential Manager. It
could also publish videos through the service, so only the tools in `TOOLS` can ever be used.
"""

import base64
import hashlib
import http.client
import json
import re
import secrets
import ssl
import time
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import keyring
import truststore
from keyring.errors import KeyringError, PasswordDeleteError

from shorts_studio.modules import Actor, Part, VoiceError

SERVICE = "ttsforfree"
HOST = "api.ttsforfree.com"
SITE = f"https://{HOST}"
SIGN_IN_PLACE = ("Shorts Studio", "ttsforfree-sign-in")
SCOPES = "tts offline_access"
TOOLS = frozenset(
    {
        "list_voices",
        "get_account_status",
        "multi_voice_to_speech",
        "get_job_status",
        "get_job_detail",
        "list_recent_jobs",
    }
)
CREDITS_PER_CHARACTER = 0.5  # the natural voices; the others cost up to 16 times more
SECONDS = 80  # for one answer; the service itself waits up to 50
LONGEST_JOB = 600  # seconds
LONGEST_SIGN_IN = 300
MOST_BYTES = 30_000_000  # of one answer or one audio file
SIGN_IN_AGAIN = "Run: shorts-studio voice login"


class ServiceError(VoiceError):
    """TTSForFree did not speak. The message says why, and never holds the sign-in."""


class LostAnswer(ServiceError):
    """The request left, and no answer came. It may have been done, and paid."""


class JobFailed(ServiceError):
    """This request will never give its audio, so its number is of no use."""


@dataclass(frozen=True)
class Reply:
    status: int
    body: bytes


def ask_service(method: str, url: str, body: bytes | None, headers: Mapping[str, str]) -> Reply:
    """The only function that calls the service. Tests always replace it."""
    parts = urlsplit(url)
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    connection = http.client.HTTPSConnection(parts.hostname, 443, timeout=SECONDS, context=context)
    try:
        try:
            connection.connect()
        except OSError as error:
            raise ServiceError(f"TTSForFree cannot be reached ({error})") from error
        try:
            path = parts.path + (f"?{parts.query}" if parts.query else "")
            connection.request(method, path, body, dict(headers))
            answer = connection.getresponse()
            content = answer.read(MOST_BYTES + 1)
        except (OSError, http.client.HTTPException) as error:
            raise LostAnswer(f"TTSForFree did not answer ({type(error).__name__})") from error
    finally:
        connection.close()
    if len(content) > MOST_BYTES:
        raise ServiceError("TTSForFree sent a file that is far too big")
    return Reply(answer.status, content)


# --- The sign-in ------------------------------------------------------------------------------


def sign_in(open_browser: Callable[[str], Any] = webbrowser.open) -> None:
    """The owner approves in their browser, and the answer comes back to this computer."""
    code, state = _random(), _random()
    came: dict[str, str] = {}

    class Page(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            given = {name: values[0] for name, values in parse_qs(parts.query).items()}
            # Another page of the browser could call this address, but does not know the state.
            if parts.path != "/callback" or not secrets.compare_digest(
                given.get("state", "").encode(), state.encode()
            ):
                self.send_error(404)
                return
            came.update(given)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"You can close this page and go back to the app.")

        def log_message(self, *_args: Any) -> None:
            pass  # the address holds the code

    with HTTPServer(("127.0.0.1", 0), Page) as server:
        server.timeout = 1
        back = f"http://127.0.0.1:{server.server_port}/callback"
        client = _register(back)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(code.encode()).digest())
        question = {
            "response_type": "code",
            "client_id": client,
            "redirect_uri": back,
            "scope": SCOPES,
            "state": state,
            "code_challenge": challenge.rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            "resource": f"{SITE}/mcp",
        }
        open_browser(f"{SITE}/oauth/authorize?{urlencode(question)}")
        end = time.monotonic() + LONGEST_SIGN_IN
        while not came and time.monotonic() < end:
            server.handle_request()
    if not came:
        raise ServiceError("Nobody approved in the browser within five minutes. Try again")
    if came.get("iss", SITE) != SITE or "code" not in came:
        raise ServiceError("The sign-in was refused. Try again")
    found = _tokens(
        {
            "grant_type": "authorization_code",
            "code": came["code"],
            "redirect_uri": back,
            "client_id": client,
            "code_verifier": code,
            "resource": f"{SITE}/mcp",
        }
    )
    if not found.get("refresh_token"):
        raise ServiceError("The service gave no lasting sign-in. Try again")
    _keep(client, found["refresh_token"])


def sign_out() -> bool:
    """Forgets the sign-in on this computer and at the service."""
    try:
        saved = _saved()
    except ServiceError:
        return False
    try:
        form = {"token": saved["refresh"], "client_id": saved["client"]}
        ask_service("POST", f"{SITE}/oauth/revoke", urlencode(form).encode(), FORM)
    except ServiceError:
        pass  # what matters is that this computer forgets it
    try:
        keyring.delete_password(*SIGN_IN_PLACE)
    except PasswordDeleteError:
        return False
    except KeyringError as error:
        raise ServiceError(f"Windows Credential Manager cannot be changed: {error}") from error
    return True


def check_signed_in() -> None:
    """Says what to do if the owner never signed in. It does not ask the service."""
    _saved()


FORM = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}


def _random() -> str:
    return secrets.token_urlsafe(48)


def _register(back: str) -> str:
    """Tells the service which program will ask. It has no secret of its own."""
    about = {
        "client_name": "Local video app",
        "redirect_uris": [back],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": SCOPES,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    reply = ask_service("POST", f"{SITE}/oauth/register", json.dumps(about).encode(), headers)
    client = _json(reply).get("client_id")
    if reply.status not in (200, 201) or not client:
        raise ServiceError(f"The service refused to start the sign-in (HTTP {reply.status})")
    return str(client)


def _tokens(form: Mapping[str, str]) -> dict[str, Any]:
    reply = ask_service("POST", f"{SITE}/oauth/token", urlencode(form).encode(), FORM)
    found = _json(reply)
    if reply.status in (400, 401, 403):
        raise ServiceError(f"The TTSForFree sign-in has ended. {SIGN_IN_AGAIN}")
    if reply.status != 200 or not found.get("access_token"):
        raise ServiceError(f"The sign-in could not be renewed (HTTP {reply.status}). Try later")
    return found


def _keep(client: str, refresh: str) -> None:
    try:
        text = json.dumps({"client": client, "refresh": refresh}, separators=(",", ":"))
        keyring.set_password(*SIGN_IN_PLACE, text)
    except KeyringError as error:
        raise ServiceError(f"Windows Credential Manager refused the sign-in: {error}") from error


def _saved() -> dict[str, str]:
    try:
        saved = json.loads(keyring.get_password(*SIGN_IN_PLACE) or "{}")
    except KeyringError as error:
        raise ServiceError(f"Windows Credential Manager cannot be read: {error}") from error
    except ValueError:
        saved = {}
    if not saved.get("client") or not saved.get("refresh"):
        raise ServiceError(f"You are not signed in to TTSForFree. {SIGN_IN_AGAIN}")
    return saved


def _json(reply: Reply) -> dict[str, Any]:
    try:
        found = json.loads(reply.body)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


# --- The voices -------------------------------------------------------------------------------


class TTSForFree:
    service = SERVICE
    is_draft = False

    def __init__(self) -> None:
        self._access = ""
        self._codes: dict[str, str] = {}  # by voice name; the service changes them all the time

    def actors(self, language: str) -> list[Actor]:
        """The natural voices of a language that the plan can use."""
        found = []
        for gender in ("female", "male"):
            asked = {"language": language, "provider": "Azure", "gender": gender, "limit": 100}
            for voice in self._ask("list_voices", asked).get("voices", []):
                if voice.get("can_use") is False:
                    continue
                if voice.get("credits_per_character", 99) > CREDITS_PER_CHARACTER:
                    continue
                self._codes[voice["name"]] = voice["voice"]
                about = [voice.get("locale"), voice.get("personality")]
                about = ", ".join(str(text) for text in about if text)
                found.append(Actor(voice["name"], gender, about, _key(voice)))
        if not found:
            raise ServiceError(f"TTSForFree offers no natural voice for this language: {language}")
        return found

    def credits(self) -> float | None:
        """What is left on the account. None if the service does not say it clearly."""
        return _credits(self._ask("get_account_status", {}))

    def cost(self, parts: Sequence[Part]) -> float:
        return sum(len(part.text) for part in parts) * CREDITS_PER_CHARACTER

    def start(self, parts: Sequence[Part], language: str) -> int:
        """Asks for all the lines in one request, because the free account allows few a day."""
        self.actors(language)  # new codes
        unknown = [part.actor for part in parts if part.actor not in self._codes]
        if unknown:
            raise ServiceError(f"TTSForFree no longer offers the voice {unknown[0]}")
        segments = [{"text": part.text, "voice": self._codes[part.actor]} for part in parts]
        asked = {"segments": segments, "language": language, "natural_dub": False}
        job = self._ask("multi_voice_to_speech", asked | {"wait_seconds": 0}).get("job_id")
        if not isinstance(job, int):
            raise LostAnswer("TTSForFree gave no number for the audio. Try again")
        return job

    def find(self, parts: Sequence[Part]) -> int | None:
        """The number of a recent request for exactly these lines, if its answer was lost."""
        recent = self._ask("list_recent_jobs", {"job_type": "multi", "limit": 5}).get("jobs", [])
        for job in recent:
            number = job.get("job_id")
            if number and [text for text, _ in self._lines(number)] == [p.text for p in parts]:
                return number
        return None

    def collect(self, job: int, count: int) -> list[bytes]:
        """Waits for the audio, and gives one MP3 per line."""
        end = time.monotonic() + LONGEST_JOB
        while True:
            asked = {"job_id": job, "job_type": "multi", "wait_seconds": 40}
            answer = self._ask("get_job_status", asked)
            state = str(answer.get("status", "")).upper()
            if state == "SUCCESS":
                break
            if state == "ERROR":
                raise JobFailed(f"TTSForFree could not make the audio: {_said(answer)}")
            if time.monotonic() > end:
                raise ServiceError("TTSForFree is slow. Run this step again: it is not paid twice")
            time.sleep(2)
        addresses = [address for _, address in self._lines(job)]
        if len(addresses) != count or not all(addresses):
            raise JobFailed("TTSForFree did not give one audio file per line. Try again")
        return [_download(address) for address in addresses]

    def _lines(self, job: int) -> list[tuple[str, str]]:
        """The text and the address of each line of a request."""
        detail = self._ask("get_job_detail", {"job_id": job})
        segments = detail.get("segments") or detail.get("blocks") or []
        return [(str(x.get("text", "")), str(x.get("audio_url") or "")) for x in segments]

    def _ask(self, tool: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        if tool not in TOOLS:
            raise ServiceError(f"The app may not use this tool of TTSForFree: {tool}")
        call = {"name": tool, "arguments": arguments}
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call})
        for again in (False, True):
            if again or not self._access:
                self._renew()
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-06-18",
                "Authorization": f"Bearer {self._access}",
            }
            reply = ask_service("POST", f"{SITE}/mcp", body.encode(), headers)
            if reply.status != 401:
                break  # refused before any work, so asking again costs nothing
        return _result(reply)

    def _renew(self) -> None:
        saved = _saved()
        form = {"grant_type": "refresh_token", "refresh_token": saved["refresh"]}
        form |= {"client_id": saved["client"], "resource": f"{SITE}/mcp"}
        found = _tokens(form)
        self._access = found["access_token"]
        if found.get("refresh_token", saved["refresh"]) != saved["refresh"]:
            _keep(saved["client"], found["refresh_token"])


def _key(voice: Mapping[str, Any]) -> str:
    """The natural voices are Azure's: "Guy (Natural)" in en-US is en-us-guy there."""
    first = re.sub(r"\W", "", voice["name"].split("(")[0])
    return f"{voice.get('locale') or ''}-{first}".lower()


def _result(reply: Reply) -> dict[str, Any]:
    if reply.status == 401:
        raise ServiceError(f"TTSForFree refused the sign-in. {SIGN_IN_AGAIN}")
    if reply.status == 429:
        raise ServiceError(
            "TTSForFree receives too many requests from this account. The free one allows 10 a"
            " day. Try again later"
        )
    answer = _json(reply)
    if reply.status >= 500:
        raise LostAnswer(f"TTSForFree has a problem (HTTP {reply.status}). Try again later")
    if reply.status != 200 or "error" in answer or "result" not in answer:
        raise ServiceError(f"TTSForFree refused (HTTP {reply.status}): {_said(answer)}")
    result = answer["result"]
    text = "".join(str(part.get("text", "")) for part in result.get("content", []))
    if result.get("isError"):
        raise ServiceError(f"TTSForFree refused: {text[:400]}")
    found = result.get("structuredContent")
    if not isinstance(found, dict):
        found = _json(Reply(200, text.encode()))
    return found


def _said(answer: Mapping[str, Any]) -> str:
    error = answer.get("error")
    said = error.get("message") if isinstance(error, dict) else error or answer.get("message")
    return str(said or "no reason given")[:400]


def _credits(account: Mapping[str, Any]) -> float | None:
    for name, value in account.items():
        if isinstance(value, dict) and (inside := _credits(value)) is not None:
            return inside
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        if is_number and "remaining" in name.lower() and "voice" not in name.lower():
            return float(value)
    return None


def _download(address: str) -> bytes:
    """The sign-in is never sent here."""
    parts = urlsplit(address)
    host = parts.hostname or ""
    if parts.scheme != "https" or not host.endswith(".ttsforfree.com") or parts.port:
        raise ServiceError("TTSForFree gave the audio at an address that the app does not trust")
    reply = ask_service("GET", address, None, {})
    if reply.status in (403, 404, 410):
        raise JobFailed("The audio is no longer at TTSForFree. Try again")
    if reply.status != 200 or not reply.body:
        raise ServiceError(f"The audio could not be downloaded (HTTP {reply.status}). Try again")
    return reply.body
