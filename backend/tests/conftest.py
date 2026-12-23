import os

os.environ.setdefault("TESTING", "1")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_worker_container():
    from app.jobs import runner

    runner.reset_worker_container()
    yield
    runner.reset_worker_container()
