"""Starts the dashboard, with the worker behind it."""

import logging
import tempfile
import threading
import time
import webbrowser
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path

import uvicorn

from shorts_studio import demo
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.modules import Modules
from shorts_studio.store import Store
from shorts_studio.worker import AlreadyRunning, Job, StepFunction, Worker, only_worker

log = logging.getLogger(__name__)

HOST = "127.0.0.1"  # this computer only
PORT = 8420
DATA = Path(__file__).resolve().parents[3] / "data"
DEMO_SECONDS_PER_STEP = 1.5


@contextmanager
def worker_thread(
    data: Path, functions: Mapping[str, StepFunction], modules: Modules
) -> Iterator[threading.Thread]:
    """Runs the worker beside the dashboard, and lets it finish its step at the end."""
    stop = threading.Event()

    def work() -> None:
        try:
            with closing(open_database(data / "studio.db")) as connection:
                Worker(Store(connection), functions, modules, data).run(stop)
        except Exception:
            log.exception("The worker stopped. Restart the app")

    thread = threading.Thread(target=work, name="worker", daemon=True)
    thread.start()
    try:
        yield thread
    finally:
        stop.set()
        if thread.is_alive():
            print("Finishing the current step. Press Ctrl+C again to stop at once.")
            thread.join()


def _slowly(function: StepFunction) -> StepFunction:
    """Makes a demo step last long enough to be seen."""

    def step(job: Job):
        time.sleep(DEMO_SECONDS_PER_STEP)
        return function(job)

    return step


def _serve(data: Path, port: int, worker: threading.Thread | None, open_browser: bool) -> None:
    address = f"{HOST}:{port}"
    app = create_app(
        data / "studio.db",
        address,
        worker_is_on=lambda: worker is not None and worker.is_alive(),
        demo=worker is not None,
    )
    print(f"Dashboard: http://{address}\nPress Ctrl+C to stop.")
    if open_browser:
        threading.Timer(1, webbrowser.open, [f"http://{address}"]).start()
    uvicorn.run(app, host=HOST, port=port, log_level="warning")


def run_dashboard(use_demo: bool, port: int = PORT, open_browser: bool = True) -> int:
    try:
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
                    _serve(data, port, worker, open_browser)
        else:
            # No real step is built yet, so there is nothing for the worker to run.
            with only_worker(DATA):
                _serve(DATA, port, None, open_browser)
    except AlreadyRunning as error:
        print(error)
        return 1
    except KeyboardInterrupt:
        pass
    return 0
