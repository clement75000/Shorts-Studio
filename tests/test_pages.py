import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from shorts_studio.pages import PageError, WebPages, html_to_text, is_public

LONG = "Claudius was found behind a curtain by a soldier of the guard. " * 6
PAGES = {
    "/page": (200, {"Content-Type": "text/html; charset=utf-8"}, f"<p>{LONG} Été</p>".encode()),
    "/latin": (
        200,
        {"Content-Type": "text/html"},
        f'<meta charset="latin-1">{LONG} Été'.encode("latin-1"),
    ),
    "/plain": (200, {"Content-Type": "text/plain"}, LONG.encode()),
    "/moved": (302, {"Location": "/page"}, b""),
    "/loop": (302, {"Location": "/loop"}, b""),
    "/inside": (302, {"Location": "http://127.0.0.1:1/admin"}, b""),
    "/file": (302, {"Location": "file:///C:/Windows/win.ini"}, b""),
    "/pdf": (200, {"Content-Type": "application/pdf"}, b"%PDF"),
    "/empty": (200, {"Content-Type": "text/html"}, b"<p>Please enable JavaScript</p>"),
    "/large": (200, {"Content-Type": "text/html"}, b"word " * 1_100_000),
    "/shared": (200, {"Content-Type": "text/html"}, b'<meta property="og:image" content="/dot">'),
    "/lost": (200, {"Content-Type": "text/html"}, b'<meta property="og:image" content="/plain">'),
    "/trap": (
        200,
        {"Content-Type": "text/html"},
        b'<meta property="og:image" content="http://127.0.0.1:1/admin.png">',
    ),
    "/dot": (200, {"Content-Type": "image/png"}, b"\x89PNG\r\n\x1a\n and so on"),
    "/drawing": (200, {"Content-Type": "image/svg+xml"}, b"<svg/>"),
    "/a%20b?q=%C3%A9": (200, {"Content-Type": "text/plain"}, LONG.encode()),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        status, headers, body = PAGES.get(self.path, (404, {}, b""))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass  # the reader stopped early, as it should with a large page

    def log_message(self, *_) -> None:
        pass


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def web(site: str) -> WebPages:
    """Allows the test's own website, and nothing else that is private."""
    port = int(site.rsplit(":", 1)[1])
    return WebPages(lambda address, p: (address, p) == ("127.0.0.1", port) or is_public(address, p))


@pytest.mark.parametrize("path", ["/page", "/latin", "/moved"])
def test_text_is_read_with_its_accents(site, web, path) -> None:
    text = web.read(site + path)
    assert "behind a curtain" in text
    assert text.endswith("Été")


def test_unusual_addresses_are_escaped(site, web) -> None:
    assert web.read(f"{site}/a b?q=é")
    assert web.read(f"{site}/a%20b?q=%C3%A9")
    assert web.read(f"{site}/plain#part")


@pytest.mark.parametrize(
    ("path", "problem"),
    [
        ("/nothing", "error 404"),
        ("/loop", "too many times"),
        ("/inside", "not a public website"),
        ("/file", "not a normal web address"),
        ("/pdf", "application/pdf"),
        ("/empty", "almost no text"),
        ("/large", "too large"),
    ],
)
def test_problems_are_explained(site, web, path, problem) -> None:
    with pytest.raises(PageError, match=problem):
        web.read(site + path)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost/",
        "http://[::1]/",
        "http://192.168.1.1/",
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0/",
        "file:///C:/secret.txt",
        "ftp://example.com/",
        "https://user:pass@example.com/",
        "https:///nothing",
        "http://[broken/",
    ],
)
def test_private_addresses_are_never_opened(monkeypatch, url: str) -> None:
    def no_connection(*_, **__):
        pytest.fail("A connection was opened")

    monkeypatch.setattr("socket.create_connection", no_connection)
    monkeypatch.setattr(
        "socket.getaddrinfo", lambda host, port, **_: [(None, None, None, "", (host, port))]
    )
    monkeypatch.setattr(
        "shorts_studio.pages.is_public",
        lambda address, port: is_public("127.0.0.1" if address == "localhost" else address, port),
    )
    with pytest.raises(PageError):
        WebPages().read(url)


def test_public_addresses() -> None:
    assert is_public("93.184.215.14", 443)
    assert not is_public("93.184.215.14", 22)
    assert not is_public("::ffff:127.0.0.1", 80)
    assert not is_public("224.0.0.1", 80)


def test_html_becomes_readable_text() -> None:
    html = """<html><head><title>No</title><style>p {}</style></head><body>
    <script>var hidden = "<p>no</p>";</script><h1>Clau<b>dius</b></h1>
    <p>He hid&nbsp;behind a <i>curtain</i>.<sup>[1]</sup></p><p>Then<br>came the guard
    &amp; more</p>
    <noscript>no</noscript></body></html>"""
    assert html_to_text(html).splitlines() == [
        "Claudius",
        "He hid behind a curtain.[1]",
        "Then",
        "came the guard & more",
    ]


def test_page_with_an_unfinished_head_is_still_read() -> None:
    assert html_to_text("<head><title>x</title><body><p>Visible</p>") == "Visible"
    assert html_to_text("<head><title>x</title></head><p>Visible") == "Visible"


@pytest.mark.parametrize("path", ["/dot", "/shared"])
def test_the_picture_of_a_page(site: str, web: WebPages, path: str) -> None:
    assert web.picture(site + path).startswith(b"\x89PNG")


@pytest.mark.parametrize(
    ("path", "said"),
    [
        ("/page", "names no main picture"),
        ("/lost", "not a JPEG"),
        ("/drawing", "not a JPEG"),
        ("/trap", "not a public website"),
        ("/inside", "not a public website"),
    ],
)
def test_what_is_not_a_public_picture_is_refused(site, web: WebPages, path: str, said: str) -> None:
    with pytest.raises(PageError, match=said):
        web.picture(site + path)
