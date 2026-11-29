import os

os.environ.setdefault("TESTING", "1")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_worker_container():
    """A Celery worker keeps one container per process. Each test stands for a new process, so none may inherit
    another test's container (its fake gateways and temporary artifact folder)."""
    from app.jobs import runner

    runner.reset_worker_container()
    yield
    runner.reset_worker_container()
