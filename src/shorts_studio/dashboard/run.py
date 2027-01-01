"""Starts the dashboard, with the worker behind it."""

import asyncio
import logging
import tempfile
import threading
import time
import webbrowser
from collections.abc import Callable, Iterator, Mapping, MutableMapping, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

import uvicorn

from shorts_studio import (
    demo,
    folders,
    moving,
    publish_kit,
    remotion_engine,
    skills,
    soundtrack_upgrade,
    usage_import,
)
from shorts_studio.concepts import Concept, load_concepts
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.folders import FolderError, Folders
from shorts_studio.modules import Modules
from shorts_studio.real_steps import look_function, real_functions, real_modules, update_skills
from shorts_studio.store import Store
from shorts_studio.worker import AlreadyRunning, Job, StepFunction, Worker, only_worker

log = logging.getLogger(__name__)

HOST = "127.0.0.1"  # this computer only
PORT = 8420
CLOSING_SECONDS = 1
DEMO_SECONDS_PER_STEP = 1.5


def hide_closed_connections(record: logging.LogRecord) -> bool:
    """Hides one harmless message of Python on Windows.

    It appears when the browser closes a connection first, for example while it loads audio.
    Every other error is still shown.
    """
    error = record.exc_info[1] if record.exc_info else None
    closed = isinstance(error, ConnectionResetError | ConnectionAbortedError)
    return not (closed and "_call_connection_lost" in record.getMessage())


def hide_cut_downloads(record: logging.LogRecord) -> bool:
    """Hides what the server says when Ctrl+C cuts a video that a browser was loading."""
    error = record.exc_info[1] if record.exc_info else None
    cut = "timeout graceful shutdown exceeded" in record.getMessage()
    return not (cut or isinstance(error, asyncio.CancelledError))


@contextmanager
def worker_thread(
    data: Path,
    functions: Mapping[str, StepFunction],
    modules: Modules,
    learns: bool = False,
    looks: StepFunction | None = None,
) -> Iterator[threading.Thread]:
    """Runs the worker beside the dashboard, and lets it finish its step at the end."""
    stop = threading.Event()

    def work() -> None:
        try:
            with closing(open_database(data / "studio.db")) as connection:
                Worker(Store(connection), functions, modules, data, learns, looks).run(stop)
        except Exception:
            log.exception("The worker stopped. Restart the app")

    thread = threading.Thread(target=work, name="worker", daemon=True)
    thread.start()
    try:
        yield thread
    finally:
        stop.set()
        # A render or Claude's 3D work can take hours. It stops now, and goes on at the next start.
        for tool in (modules.engine, modules.claude, modules.texts, *modules.music):
            if close := getattr(tool, "stop", None):
                close()
        if thread.is_alive():
            print("Finishing the current step. Press Ctrl+C again to stop at once.")
            while thread.is_alive():
                thread.join(0.3)  # on Windows, a wait without an end would ignore Ctrl+C


def _slowly(function: StepFunction) -> StepFunction:
    """Makes a demo step last long enough to be seen."""

    def step(job: Job):
        time.sleep(DEMO_SECONDS_PER_STEP)
        return function(job)

    return step


def _serve(
    data: Path,
    port: int,
    worker: threading.Thread,
    open_browser: bool,
    use_demo: bool,
    built,
    concepts: MutableMapping[str, Concept],
    problems: Sequence[str],
    check_login: Callable[[], None] | None = None,
) -> None:
    address = f"{HOST}:{port}"
    app = create_app(
        data / "studio.db",
        address,
        concepts,
        worker_is_on=worker.is_alive,
        demo=use_demo,
        problems=problems,
        built=built,
        check_login=check_login,
    )
    print(f"Dashboard: http://{address}\nPress Ctrl+C to stop.")
    if open_browser:
        threading.Timer(1, webbrowser.open, [f"http://{address}"]).start()
    logging.getLogger("asyncio").addFilter(hide_closed_connections)
    logging.getLogger("uvicorn.error").addFilter(hide_cut_downloads)
    # A browser with a paused video never finishes loading it, so Ctrl+C does not wait for it.
    uvicorn.run(
        app, host=HOST, port=port, log_level="warning", timeout_graceful_shutdown=CLOSING_SECONDS
    )


def _folder_of_the_demo() -> Folders | None:
    """The demo shows the owner's concepts, if the app was started before."""
    try:
        return folders.current()
    except FolderError:
        return None


def run_dashboard(use_demo: bool, port: int = PORT, open_browser: bool = True) -> int:
    try:
        # Before anything opens the database. The demo moves nothing and needs no folder.
        home = _folder_of_the_demo() if use_demo else moving.ready()
        if not use_demo:
            with only_worker(home.data):
                soundtrack_upgrade.run(home)  # before the concepts are read
        # The worker and the pages share these: a concept changes when it gets its universe.
        concepts, problems = load_concepts(home.concepts, home.universes) if home else ({}, [])
        if use_demo:
            with tempfile.TemporaryDirectory(prefix="shorts-studio-demo-") as name:
                data = Path(name)
                with closing(open_database(data / "studio.db")) as connection:
                    demo.add_demo_video(Store(connection), "Demo video 1")
                functions = {step: _slowly(work) for step, work in demo.FUNCTIONS.items()}
                with (
                    only_worker(data),
                    worker_thread(data, functions, demo.demo_modules()) as worker,
                ):
                    _serve(
                        data, port, worker, open_browser, use_demo, functions, concepts, problems
                    )
        else:
            functions = real_functions(concepts)
            with only_worker(home.data):
                skills.use(home.data)
                update_skills()  # before any step reads them
                with closing(open_database(home.database)) as connection:
                    store = Store(connection)
                    for problem in publish_kit.make_missing(store, home.data):
                        print(problem)
                    usage_import.run(store, home.data)
                remotion_engine.prepare()
                modules = real_modules(home.data)
                if missing := modules.music[0].missing():
                    print(f"Music: the music skill composes it. {missing} (13 GB, once)")
                looks = look_function(concepts)
                with worker_thread(home.data, functions, modules, True, looks) as worker:
                    _serve(
                        home.data,
                        port,
                        worker,
                        open_browser,
                        use_demo,
                        functions,
                        concepts,
                        problems,
                        modules.claude.check_login,
                    )
    except (AlreadyRunning, FolderError) as error:
        print(error)
        return 1
    except KeyboardInterrupt:
        pass
    return 0
