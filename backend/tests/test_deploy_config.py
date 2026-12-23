import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from app.api.support import SAMPLE_DATASETS

ROOT = Path(__file__).resolve().parents[2]
SET_ELSEWHERE = {"POSTGRES_PASSWORD", "DATABASE_URL", "REDIS_URL", "ARTIFACT_ROOT", "NEXT_PUBLIC_API_BASE"}


def _services() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]


def _setting_name(line: str) -> str:
    name, equals, _ = line.removeprefix("#").lstrip().partition("=")
    plain = name[:1].isascii() and name[:1].isupper() and len(name) > 1
    return name if equals and plain and all(ch.isascii() and (ch.isupper() or ch.isdigit() or ch == "_") for ch in name) else ""


def _sample_copy(line: str) -> tuple[str, str] | None:
    parts = line.split(" ")
    if len(parts) != 3 or parts[0] != "COPY" or not parts[2].startswith("/app/samples") or not all(parts):
        return None
    return parts[1], parts[2].removeprefix("/app/samples")


class TestComposeMatchesTheDocumentedSettings(unittest.TestCase):
    def test_every_documented_backend_setting_reaches_a_container(self) -> None:
        documented = {name for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines() if (name := _setting_name(line))}
        services = _services()
        passed = set(services["api"]["environment"]) | set(services["worker"]["environment"])
        self.assertEqual(sorted(documented - SET_ELSEWHERE - passed), [])

    def test_the_worker_runs_as_many_investigations_as_max_active_runs(self) -> None:
        from app.domain.limits import DEFAULT_GLOBAL_LIMITS
        from app.jobs.celery_app import celery_app

        worker = _services()["worker"]
        self.assertFalse([arg for arg in worker["command"] if arg.startswith("--concurrency")])
        self.assertIn("MAX_ACTIVE_RUNS", worker["environment"])
        self.assertEqual(celery_app.conf.worker_concurrency, DEFAULT_GLOBAL_LIMITS.max_active_root_runs)

    def test_settings_compose_leaves_empty_fall_back_to_their_defaults(self) -> None:
        from app.api.routes.exports import _export_retention_seconds

        with patch.dict(os.environ, {"EXPORT_RETENTION_DAYS": ""}):
            self.assertEqual(_export_retention_seconds(), 7 * 86400)
        probe = (
            "from app.bootstrap.logging_setup import configure_logging; configure_logging(); "
            "from app.jobs.celery_app import REDELIVERY_SECONDS; print(REDELIVERY_SECONDS)"
        )
        empty = {"RUN_REDELIVERY_SECONDS": "", "LOG_LEVEL": "", "OTEL_SERVICE_NAME": ""}
        done = subprocess.run(
            [sys.executable, "-c", probe], env={**os.environ, **empty}, cwd=ROOT / "backend", capture_output=True, text=True, timeout=60
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "960")


class TestImages(unittest.TestCase):
    def test_every_sample_dataset_is_copied_into_the_backend_image(self) -> None:
        dockerfile = (ROOT / "infra/compose/Dockerfile.backend").read_text(encoding="utf-8")
        copies = [copy for line in dockerfile.splitlines() if (copy := _sample_copy(line))]
        shipped = {name for name in SAMPLE_DATASETS for source, target in copies if source == "fixtures" and target in ("", "/")}
        shipped |= {name for name in SAMPLE_DATASETS for source, _ in copies if source == f"fixtures/{name}"}
        self.assertEqual(shipped, set(SAMPLE_DATASETS))
        for name in SAMPLE_DATASETS:
            self.assertTrue((ROOT / "fixtures" / name).is_dir(), name)

    def test_next_can_write_its_cache_as_the_node_user(self) -> None:
        dockerfile = (ROOT / "infra/compose/Dockerfile.frontend").read_text(encoding="utf-8")
        build, user = dockerfile.index("npm run build"), dockerfile.index("USER node")
        self.assertIn("chown -R node:node /app/.next", dockerfile[build:user])


if __name__ == "__main__":
    unittest.main()
