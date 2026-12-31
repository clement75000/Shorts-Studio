"""Opens web pages and gives their text, or their main picture.

The addresses come from Claude, which read them on the web, so they are not trusted: only public
websites are opened, never this computer or the home network.
"""

import http.client
import ipaddress
import re
import socket
import ssl
import time
from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import truststore

SECONDS = 20
LARGEST_PAGE = 5_000_000  # bytes
LARGEST_PICTURE = 15_000_000
# How each kind of file starts. SVG is left out: it is code, not a picture.
PICTURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF")
PAGE_KINDS = ("text/html", "application/xhtml+xml", "text/plain")
MOST_REDIRECTS = 5
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ShortsStudio/0.1; personal fact checking)",
    "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
    "Accept-Language": "en",
    "Accept-Encoding": "identity",
}


class PageError(Exception):
    """The page could not be read. The message says why."""


def is_public(address: str, port: int) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not ip.is_multicast and port in (80, 443)


class WebPages:
    def __init__(self, is_allowed: Callable[[str, int], bool] = is_public):
        self._is_allowed = is_allowed

    def read(self, url: str) -> str:
        return self._get(url, _text)[0]

    def picture(self, url: str) -> bytes:
        """The picture at an address, or the main one of a web page: the one that it is shared with.

        It comes from the web, so only a file that starts like a JPEG, PNG or WebP is accepted.
        """
        found, url = self._get(url, _picture_or_page)
        if isinstance(found, str):
            shared = _Shared()
            shared.feed(found)
            if not shared.address:
                raise PageError("the page names no main picture")
            found, _ = self._get(urljoin(url, shared.address), _picture_or_page)
        if not isinstance(found, bytes) or not found.startswith(PICTURES):
            raise PageError("this is not a JPEG, PNG or WebP picture")
        return found

    def _get[Found](
        self, url: str, read: Callable[[http.client.HTTPResponse, float], Found]
    ) -> tuple[Found, str]:
        """What `read` finds in the answer, and the address after all redirects."""
        deadline = time.monotonic() + 3 * SECONDS
        for _ in range(MOST_REDIRECTS + 1):
            try:
                answer, connection = self._open(url)
                try:
                    if answer.status in (301, 302, 303, 307, 308) and answer.getheader("Location"):
                        url = urljoin(url, answer.getheader("Location"))
                        continue
                    if answer.status != 200:
                        raise PageError(f"the website answered with error {answer.status}")
                    return read(answer, deadline), url
                finally:
                    connection.close()
            except (OSError, http.client.HTTPException, ValueError) as error:
                raise PageError(f"the page could not be opened ({error})") from error
        raise PageError("the page redirects too many times")

    def _open(self, url: str) -> tuple[http.client.HTTPResponse, http.client.HTTPConnection]:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            raise PageError("the address is not a normal web address")
        secure = parts.scheme == "https"
        host = parts.hostname.encode("idna").decode("ascii")
        port = parts.port or (443 if secure else 80)
        # The connection goes to the address that was checked, not to a second lookup.
        plug = self._connect(host, port)
        connection = http.client.HTTPConnection(host, port, timeout=SECONDS)
        connection.default_port = 443 if secure else 80  # some sites refuse "name:443"
        try:
            if secure:
                # Asks Windows itself whether a certificate is trusted. Python's own list misses
                # the authorities that Windows only fetches when they are first needed.
                context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                plug = context.wrap_socket(plug, server_hostname=host)
            connection.sock = plug
            path = _ascii(parts.path or "/") + (f"?{_ascii(parts.query)}" if parts.query else "")
            connection.request("GET", path, headers=HEADERS)
            return connection.getresponse(), connection
        except BaseException:
            plug.close()
            raise

    def _connect(self, host: str, port: int) -> socket.socket:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = [item[4][0] for item in found]
        if not addresses or not all(self._is_allowed(a, port) for a in addresses):
            raise PageError("the address is not a public website")
        problem: OSError | None = None
        for address in addresses[:4]:
            try:
                return socket.create_connection((address, port), timeout=SECONDS)
            except OSError as error:
                problem = error
        raise problem


def _ascii(text: str) -> str:
    """Escapes accents and spaces, and keeps what is already escaped."""
    return "".join(c if "!" <= c <= "~" else "".join(f"%{b:02X}" for b in c.encode()) for c in text)


def _body(answer: http.client.HTTPResponse, deadline: float, largest: int) -> bytes:
    body = b""
    while piece := answer.read1(65_536):
        body += piece
        if len(body) > largest:
            raise PageError("the page is too large")
        if time.monotonic() > deadline:
            raise PageError("the page took too long to load")
    return body


def _text(answer: http.client.HTTPResponse, deadline: float) -> str:
    kind = answer.headers.get_content_type()
    if kind not in PAGE_KINDS:
        raise PageError(f"this is not a web page but a file ({kind})")
    text = _decoded(answer, _body(answer, deadline, LARGEST_PAGE))
    text = text if kind == "text/plain" else html_to_text(text)
    if len(text.split()) < 30:
        raise PageError("the page has almost no text; it may need a real browser")
    return text


def _picture_or_page(answer: http.client.HTTPResponse, deadline: float) -> bytes | str:
    if answer.headers.get_content_type() in PAGE_KINDS:
        return _decoded(answer, _body(answer, deadline, LARGEST_PAGE))
    return _body(answer, deadline, LARGEST_PICTURE)


def _decoded(answer: http.client.HTTPResponse, body: bytes) -> str:
    declared = answer.headers.get_content_charset()
    if not declared:
        found = re.search(rb"charset=[\"']?([\w-]+)", body[:2048])
        declared = found[1].decode("ascii") if found else "utf-8"
    try:
        return body.decode(declared, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


class _Shared(HTMLParser):
    """Finds the picture that a page asks other sites to show."""

    NAMES = ("og:image:secure_url", "og:image", "og:image:url", "twitter:image")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs) -> None:
        given = {name: value or "" for name, value in attrs}
        name = (given.get("property") or given.get("name") or "").lower()
        if tag == "meta" and name in self.NAMES and given.get("content", "").strip():
            self.found.setdefault(name, given["content"].strip())

    @property
    def address(self) -> str:
        return next((self.found[name] for name in self.NAMES if name in self.found), "")


class _Reader(HTMLParser):
    """Keeps the visible text. Words cut by inline tags such as <b> stay in one piece."""

    HIDDEN = frozenset({"script", "style", "noscript", "template", "svg", "head"})
    INLINE = frozenset(
        "a abbr acronym b bdi bdo big cite code del dfn em font i ins kbd mark q s samp small"
        " span strong sub sup time tt u var wbr".split()
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.HIDDEN:
            self.hidden.append(tag)
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs) -> None:
        if tag not in self.INLINE:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.hidden:
            while self.hidden.pop() != tag:
                pass
        elif tag == "body":
            self.hidden.clear()
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))  # as a browser shows it


def html_to_text(html: str) -> str:
    # A page without </head> would otherwise stay hidden from its first line to its last.
    html = re.sub(r"(?i)<body\b", "</head><body", html, count=1)
    reader = _Reader()
    reader.feed(html)
    reader.close()
    lines = (" ".join(line.split()) for line in "".join(reader.parts).splitlines())
    return "\n".join(line for line in lines if line)
