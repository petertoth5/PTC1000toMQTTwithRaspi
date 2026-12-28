import signal
import sys

import pytest

sys.dont_write_bytecode = True

from harness import Project, forget_program_modules  # noqa: E402


@pytest.fixture
def project(tmp_path, monkeypatch):
    # main() installs a SIGTERM handler; it must not outlive the test.
    handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        yield Project(tmp_path, monkeypatch)
    finally:
        for number, handler in handlers.items():
            if handler is not None:
                signal.signal(number, handler)
        forget_program_modules()


@pytest.fixture
def running(project):
    """The program after a short run: roof 20 C, tank 40 C, callbacks registered."""
    sim = project.simulation()
    sim.run(samples=30, roof=20, tank=40)
    return sim
