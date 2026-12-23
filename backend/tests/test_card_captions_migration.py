import os
import subprocess
import sys
import unittest
import uuid
from pathlib import Path

from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import sessionmaker

from app.adapters.persistence.repositories.pins import PgPinRepository
from app.adapters.persistence.repositories.runs import PgEvidenceRepository, PgRunRepository

PG_URL = os.environ.get("TEST_POSTGRES_URL", "")
QUESTION = "Build me a dashboard for the shop: paid sales and refunds."


@unittest.skipUnless(PG_URL, "set TEST_POSTGRES_URL to run against a real PostgreSQL")
class TestCardCaptionsMigration(unittest.TestCase):
    def setUp(self) -> None:
        self.name = f"stitch_captions_{uuid.uuid4().hex[:8]}"
        self.admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        with self.admin.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {self.name}"))
        self.url = make_url(PG_URL).set(database=self.name)
        self.env = {**os.environ, "DATABASE_URL": self.url.render_as_string(hide_password=False)}
        self.alembic("upgrade", "0024_accounts")
        self.engine = create_engine(self.url)

    def tearDown(self) -> None:
        self.engine.dispose()
        with self.admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {self.name} WITH (FORCE)"))
        self.admin.dispose()

    def alembic(self, *args: str) -> None:
        subprocess.run([sys.executable, "-m", "alembic", *args], cwd=Path(__file__).parents[1], env=self.env, check=True, capture_output=True)

    def captions(self) -> dict[str, str]:
        with self.engine.connect() as connection:
            return dict(connection.execute(text("SELECT pin_id, question_text FROM pins")).fetchall())

    def test_cards_from_one_answer_get_their_own_query_as_caption(self) -> None:
        sf = sessionmaker(bind=self.engine)
        PgRunRepository(sf).create_run(run_id="run_1", workspace_id="ws", conversation_id="c1", mode="quick", status="completed", question=QUESTION)
        evidence = PgEvidenceRepository(sf)
        evidence.save("run_1", "ws", {"evidence_id": "ev_sales", "purpose": "Paid sales"})
        evidence.save("run_1", "ws", {"evidence_id": "ev_bare"})
        pins = PgPinRepository(sf)
        pins.create_pin("pin_sales", "ws", "Paid sales", QUESTION, "run_1", part="ev_sales/paid")
        pins.create_pin("pin_bare", "ws", "Refunds", QUESTION, "run_1", part="ev_bare")
        pins.create_pin("pin_whole", "ws", "Answer", QUESTION, "run_1")
        pins.create_pin("pin_own", "ws", "Mine", "A caption the person wrote", "run_1", part="ev_sales")
        self.alembic("upgrade", "head")
        self.assertEqual(
            self.captions(),
            {"pin_sales": "Paid sales", "pin_bare": QUESTION, "pin_whole": QUESTION, "pin_own": "A caption the person wrote"},
        )
        self.alembic("downgrade", "0024_accounts")
        self.assertEqual(self.captions(), {"pin_sales": QUESTION, "pin_bare": QUESTION, "pin_whole": QUESTION, "pin_own": "A caption the person wrote"})
