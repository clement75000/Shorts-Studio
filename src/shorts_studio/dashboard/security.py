"""Refuses requests that do not come from the dashboard's own pages.

A website open in the owner's browser can send requests to this computer. Without these checks
it could approve or publish a video. See section 8 of the technical plan.
"""

import re
import secrets
from urllib.parse import parse_qs

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import cookie_parser
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

COOKIE = "shorts_studio_session"
LARGEST_FORM = 100_000  # bytes
LARGEST_WITH_PICTURES = 6_000_000  # the page makes the owner's examples smaller first
WITH_PICTURES = re.compile(r"/universes/[^/]+/looks(/\d+/\w+/change)?")
HEADERS = {
    # Only the dashboard's own files may load, and no other site may show it in a frame. Its own
    # pages may: fullscreen.js needs it.
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; "
        "img-src 'self'; media-src 'self'; form-action 'self'; "
        "frame-src 'self'; frame-ancestors 'self'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}


class OnlyFromDashboard:
    def __init__(self, app: ASGIApp, address: str):
        self.app = app
        self.address = address  # such as 127.0.0.1:8420
        # Both change each time the app starts.
        self.session = secrets.token_urlsafe(32)
        self.token = secrets.token_urlsafe(32)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # the dashboard has no websockets

        async def send_protected(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(HEADERS)
                if scope["method"] in ("GET", "HEAD"):  # a refused request gets no cookie
                    headers.append(
                        "Set-Cookie", f"{COOKIE}={self.session}; Path=/; HttpOnly; SameSite=Strict"
                    )
            await send(message)

        headers = Headers(scope=scope)
        if headers.get("host") != self.address:
            # Another name that leads to this computer, possibly made by an attacker.
            answer = PlainTextResponse(f"Open http://{self.address} instead", 403)
            await answer(scope, receive, send)
            return
        if scope["method"] in ("GET", "HEAD"):
            scope["state"]["form_token"] = self.token
            await self.app(scope, receive, send_protected)
            return

        with_pictures = WITH_PICTURES.fullmatch(scope["path"])
        body = await _read(receive, LARGEST_WITH_PICTURES if with_pictures else LARGEST_FORM)
        if scope["method"] != "POST" or body is None or not self._is_ours(headers, body):
            answer = PlainTextResponse(
                "This request was refused. Go back, reload the page and try again.", 403
            )
            await answer(scope, receive, send_protected)
            return
        await self.app(scope, _replay(body), send_protected)

    def _is_ours(self, headers: Headers, body: bytes) -> bool:
        if headers.get("origin") != f"http://{self.address}":
            return False
        if headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
            return False
        session = cookie_parser(headers.get("cookie", "")).get(COOKIE, "")
        tokens = parse_qs(body.decode("latin-1")).get("form_token", [""])
        return secrets.compare_digest(session.encode(), self.session.encode()) and (
            secrets.compare_digest(tokens[0].encode(), self.token.encode())
        )


async def _read(receive: Receive, largest: int) -> bytes | None:
    """Reads the whole form, or returns None if it is too large or was cut."""
    body = b""
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return None
        body += message.get("body", b"")
        if len(body) > largest:
            return None
        if not message.get("more_body"):
            return body


def _replay(body: bytes) -> Receive:
    """Gives the form, already read here, to the page that needs it."""
    messages: list[Message] = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive() -> Message:
        return messages.pop() if messages else {"type": "http.disconnect"}

    return receive
