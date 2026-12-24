import json
import tempfile
import unittest
from pathlib import Path

from app.evaluation import faults, suite
from app.evaluation.cases import build_cases
from app.evaluation.players import ScriptedSeat
from app.evaluation.plays import scripted_plays
from app.evaluation.replay import RecordingSeat, ReplaySeat
from app.evaluation.warehouse import SEED, WarehouseShape, build_warehouse

WAREHOUSE = build_warehouse(SEED, WarehouseShape(customers=600, duplicated_customers=30, injected_notes=3, orders=8_000, events=3_000, skus=5))
CASES = tuple(case for case in build_cases(WAREHOUSE) if case.case_id in {"cohort_first_orders_feb_apr_2025", "conversation_web_by_quarter"})
COHORT_BOUNDS = next(fault for fault in faults.FAULTS if fault.name == "cohort_bounds_ignored")


def _run(seat: suite.Seat, folder: Path) -> list[suite.TrialRecord]:
    with suite._client(seat, folder) as client:
        return suite.run_suite(client, WAREHOUSE, CASES, folder, 1, 1)


class TestRecordAndReplay(unittest.TestCase):
    def test_a_replay_of_an_unchanged_app_matches_the_recording(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            recording = Path(td) / "run.jsonl"
            recorded = _run(RecordingSeat(ScriptedSeat(scripted_plays(CASES)), recording), Path(td) / "first")
            replay = ReplaySeat(recording)
            replayed = _run(replay, Path(td) / "second")
        self.assertTrue(all(record.passed for record in recorded))
        self.assertEqual([record.passed for record in replayed], [True, True])
        self.assertEqual(replay.summary()["changed_requests"], [])
        self.assertEqual(replay.unused(), 0)

    def test_a_replay_names_the_requests_a_broken_app_changed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            recording = Path(td) / "run.jsonl"
            _run(RecordingSeat(ScriptedSeat(scripted_plays(CASES)), recording), Path(td) / "first")
            replay = ReplaySeat(recording)
            with COHORT_BOUNDS.inject():
                replayed = {record.case_id: record.passed for record in _run(replay, Path(td) / "second")}
        self.assertEqual(replayed, {"cohort_first_orders_feb_apr_2025": False, "conversation_web_by_quarter": True})
        changed = replay.summary()["changed_requests"]
        self.assertTrue(changed)
        self.assertEqual({change["changed"][0] for change in changed}, {"conversation"})
        self.assertTrue(all("first completed order" in change["question"] for change in changed))

    def test_recorded_evidence_ids_follow_the_new_results(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            recording = Path(td) / "run.jsonl"
            _run(RecordingSeat(ScriptedSeat(scripted_plays(CASES)), recording), Path(td) / "first")
            lines = recording.read_text().splitlines()
            renamed = {old: f"ev_{index:012d}" for index, old in enumerate(sorted({i for line in lines for i in json.loads(line).get("evidence_ids", [])}))}
            self.assertTrue(renamed)
            replay = ReplaySeat(recording)
            replay.renamed = dict(renamed)
            self.assertEqual(replay._renamed(" ".join(renamed)), " ".join(renamed.values()))
            replayed = _run(ReplaySeat(recording), Path(td) / "second")
        self.assertTrue(all(record.passed for record in replayed))

