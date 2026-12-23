import os
import subprocess
import sys
import unittest
import uuid
from pathlib import Path

from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import sessionmaker

from app.adapters.persistence.repositories.ops import PgOpsMetrics
from app.api.routes.system import MIGRATIONS_DIR, _migration_head

PG_URL = os.environ.get("TEST_POSTGRES_URL", "")


class TestMigrationHead(unittest.TestCase):
    def test_the_head_is_the_newest_migration_file(self) -> None:
        newest = max(p.stem for p in MIGRATIONS_DIR.joinpath("versions").glob("0*.py"))
        self.assertEqual(_migration_head(), newest)


@unittest.skipUnless(PG_URL, "set TEST_POSTGRES_URL to run against a real PostgreSQL")
class TestSchemaRevision(unittest.TestCase):
    def setUp(self) -> None:
        self.name = f"stitch_ready_{uuid.uuid4().hex[:8]}"
        self.admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        with self.admin.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {self.name}"))
        self.url = make_url(PG_URL).set(database=self.name)
        self.engine = create_engine(self.url)

    def tearDown(self) -> None:
        self.engine.dispose()
        with self.admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {self.name} WITH (FORCE)"))
        self.admin.dispose()

    def test_a_database_one_migration_behind_reports_its_revision(self) -> None:
        metrics = PgOpsMetrics(sessionmaker(self.engine))
        self.assertIsNone(metrics.schema_revision())
        env = {**os.environ, "DATABASE_URL": self.url.render_as_string(hide_password=False)}
        run = [sys.executable, "-m", "alembic", "upgrade", "head"]
        subprocess.run(run, cwd=Path(__file__).parents[1], env=env, check=True, capture_output=True)
        self.assertEqual(metrics.schema_revision(), _migration_head())
        subprocess.run([sys.executable, "-m", "alembic", "downgrade", "-1"], cwd=Path(__file__).parents[1], env=env, check=True, capture_output=True)
        self.assertNotEqual(metrics.schema_revision(), _migration_head())


if __name__ == "__main__":
    unittest.main()
