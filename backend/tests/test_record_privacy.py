import json
import os
import random
import tempfile
import unittest
from typing import Any

import pyarrow as pa
from fastapi.testclient import TestClient

from app.adapters.persistence.database import create_db_engine, create_session_factory
from app.adapters.query.snapshot_engine import SHARED_COUNTS_CACHE, SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.api.main import create_app
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.analytics_tools import AnalyticsToolbox, ToolBudget
from app.application.services.answer_check import AnswerCheck, Draft
from app.application.services.answer_stream import AnswerStream
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.application.services.sealed_values import NOT_AVAILABLE, fill_sealed, open_placeholder_at, shown_value
from app.bootstrap.container import build_container
from app.domain.events import EventType
from app.domain.models import Answer, RunMode
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from tests.support import check_report, played_check, publish_tables

DIAGNOSES = ["flu", "asthma", "diabetes", "HIV", "migraine", "fracture"]
REGIONS = ["North", "South", "East", "West"]
MONTHS = [f"2026-{m:02d}" for m in range(1, 13)]


def _tables() -> dict[str, pa.Table]:
    rnd = random.Random(7)
    people = 300
    patients = pa.table(
        {
            "patient_id": list(range(9000, 9000 + people)),
            "name": [f"Person {i}" for i in range(people)],
            "birth_year": [rnd.randint(1940, 2005) for _ in range(people)],
            "postcode": [f"P{rnd.randint(1, 60):02d}" for _ in range(people)],
            "gender": [rnd.choice("FM") for _ in range(people)],
            "diagnosis": [rnd.choice(DIAGNOSES) for _ in range(people)],
            "seen_on": pa.array([f"2026-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}" for _ in range(people)]).cast(pa.date32()),
            "bill": [float(1000 + i) for i in range(people)],
        }
    )
    sheet = pa.table({"month": [m for m in MONTHS for _ in REGIONS], "region": REGIONS * 12, "sales": [float(i * 10) for i in range(48)]})
    orders = pa.table(
        {
            "order_id": list(range(60)),
            "region": [rnd.choice(REGIONS) for _ in range(60)],
            "month": [rnd.choice(MONTHS) for _ in range(60)],
            "amount": [float(rnd.randint(100, 20000)) for _ in range(60)],
        }
    )
    return {"patients": patients, "sheet": sheet, "orders": orders}


def _box(td: str) -> AnalyticsToolbox:
    c = build_container(artifact_root=td)
    snapshot = publish_tables(c, _tables())
    return AnalyticsToolbox(engine=SnapshotQueryEngine(c.artifacts, SqlGlotQueryCompiler()), snapshot=snapshot, semantics=None, budget=ToolBudget(500, 500))


def _run(box: AnalyticsToolbox, **query: Any) -> dict[str, Any]:
    return json.loads(box.execute(ToolCallResult("c", "run_query_ir", {"purpose": "p", **query})).content)


def _bill(func: str = "sum") -> dict[str, str]:
    return {"alias": "b", "func": func, "field_id": "bill"}


def _named(value: str = "Person 5") -> list[dict[str, Any]]:
    return [{"field_id": "name", "op": "eq", "value": value}]


PATIENT_COUNT = {"alias": "n", "func": "count", "field_id": "*"}
SINGLE_RECORDS = {
    "four everyday columns together": {"operation": "aggregate", "table_id": "patients", "metrics": [_bill()], "group_by": ["birth_year", "postcode", "gender", "diagnosis"]},
    "three columns counted": {"operation": "aggregate", "table_id": "patients", "metrics": [PATIENT_COUNT], "group_by": ["birth_year", "postcode", "diagnosis"]},
    "a name and a grouping": {"operation": "aggregate", "table_id": "patients", "metrics": [_bill()], "group_by": ["diagnosis"], "filters": _named()},
    "a count that tells a diagnosis": {
        "operation": "aggregate", "table_id": "patients", "metrics": [PATIENT_COUNT],
        "filters": [*_named(), {"field_id": "diagnosis", "op": "eq", "value": "HIV"}],
    },
    "the largest bill of one id": {"operation": "aggregate", "table_id": "patients", "metrics": [_bill("max")], "filters": [{"field_id": "patient_id", "op": "eq", "value": 9007}]},
    "a range that leaves one id": {
        "operation": "aggregate", "table_id": "patients", "metrics": [_bill()], "group_by": ["diagnosis"],
        "filters": [{"field_id": "patient_id", "op": "gte", "value": 9007}, {"field_id": "patient_id", "op": "lte", "value": 9007}],
    },
    "names in a list": {"operation": "aggregate", "table_id": "patients", "metrics": [_bill()], "group_by": ["gender"], "filters": [{"field_id": "name", "op": "in", "value": ["Person 1", "Person 2", "Person 3"]}]},
    "percentiles of one person": {"operation": "percentiles", "table_id": "patients", "field_id": "bill", "group_by": ["diagnosis"], "filters": _named()},
    "a distribution of one person": {"operation": "distribution", "table_id": "patients", "field_id": "bill", "buckets": 2, "filters": _named()},
    "outliers of one person": {"operation": "outliers", "table_id": "patients", "field_id": "bill", "filters": _named()},
    "a breakdown of one person": {"operation": "contribution_breakdown", "table_id": "patients", "metric": _bill(), "dimension_field": "diagnosis", "filters": _named()},
    "a trend of one person": {"operation": "trend", "table_id": "patients", "metric": _bill(), "date_field": "seen_on", "grain": "month", "filters": _named()},
    "a comparison of one person": {
        "operation": "compare_periods", "table_id": "patients", "metric": _bill(), "date_field": "seen_on", "filters": _named(),
        "current_start": "2026-07-01", "current_end": "2026-12-31", "previous_start": "2026-01-01", "previous_end": "2026-06-30",
    },
    "a name nobody has": {"operation": "aggregate", "table_id": "patients", "metrics": [PATIENT_COUNT], "filters": _named("Nobody")},
    "a reconciliation narrowed to one person": {
        "operation": "reconciliation_lookup", "left_table_id": "patients", "right_table_id": "patients", "left_key": "diagnosis", "right_key": "diagnosis",
        "left_amount_field": "bill", "right_amount_field": "bill", "filters": _named(),
    },
}
FIGURES = {
    "one month of a sheet": {"operation": "aggregate", "table_id": "sheet", "metrics": [{"alias": "s", "func": "sum", "field_id": "sales"}], "group_by": ["region"], "filters": [{"field_id": "month", "op": "eq", "value": "2026-11"}]},
    "a sheet by month and region": {"operation": "aggregate", "table_id": "sheet", "metrics": [{"alias": "s", "func": "sum", "field_id": "sales"}], "group_by": ["month", "region"]},
    "orders by region in a month": {"operation": "aggregate", "table_id": "orders", "metrics": [{"alias": "s", "func": "sum", "field_id": "amount"}], "group_by": ["region"], "filters": [{"field_id": "month", "op": "eq", "value": "2026-11"}]},
    "large orders counted": {"operation": "aggregate", "table_id": "orders", "metrics": [{"alias": "n", "func": "count", "field_id": "*"}], "group_by": ["region"], "filters": [{"field_id": "amount", "op": "gte", "value": 10000}]},
    "bills by diagnosis": {"operation": "aggregate", "table_id": "patients", "metrics": [_bill()], "group_by": ["diagnosis"]},
    "bills by gender and diagnosis": {"operation": "aggregate", "table_id": "patients", "metrics": [_bill("avg")], "group_by": ["gender", "diagnosis"]},
    "bills over a year": {"operation": "trend", "table_id": "patients", "metric": _bill(), "date_field": "seen_on", "grain": "month"},
    "the spread of bills": {"operation": "percentiles", "table_id": "patients", "field_id": "bill", "group_by": ["diagnosis"]},
}


class TestSingleRecordsStayWithheld(unittest.TestCase):
    def test_summaries_that_rest_on_one_record_are_withheld(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            for label, query in SINGLE_RECORDS.items():
                with self.subTest(label):
                    out = _run(box, **query)
                    self.assertTrue(out.get("rows_withheld"), out)
                    self.assertEqual(out["rows"], [])
                    self.assertNotIn("Person 5", json.dumps(out))

    def test_ordinary_figures_still_reach_the_model(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            for label, query in FIGURES.items():
                with self.subTest(label):
                    out = _run(box, **query)
                    self.assertNotIn("rows_withheld", out)
                    self.assertTrue(out["rows"], out)

    def test_a_withheld_result_tells_the_model_how_to_place_its_values(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            out = box.execute(ToolCallResult("c", "run_query_ir", {"purpose": "p", **SINGLE_RECORDS["a name and a grouping"]}))
            payload = json.loads(out.content)
            self.assertIn("{{" + payload["evidence_id"] + ".r0.b}}", payload["note"])
            self.assertIn("filter on 'name'", payload["note"])
            self.assertEqual(out.evidence["rows"], [["migraine", 1005.0]])
            self.assertTrue(out.evidence["rows_withheld"])

    def test_a_filter_value_of_the_wrong_kind_is_a_free_error_that_quotes_no_data(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            used = box.budget.used_analytical
            for value, wanted in ((5, "text such as"), ("abc", "a number such as")):
                field = "name" if value == 5 else "patient_id"
                out = _run(box, operation="aggregate", table_id="patients", metrics=[_bill()], filters=[{"field_id": field, "op": "eq", "value": value}])
                self.assertIn(wanted, out["safe_message"])
                self.assertIn("not counted", out["safe_message"])
                self.assertNotIn("Person", out["safe_message"])
            self.assertEqual(box.budget.used_analytical, used)

    def test_an_engine_failure_keeps_its_message_in_the_server_log(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)

            def broken(*_: Any, **__: Any) -> Any:
                raise RuntimeError("Conversion Error: Could not convert string 'Person 0'")

            box.engine.run = broken  # type: ignore[method-assign]
            with self.assertLogs("app.application.services.analytics_tools", "WARNING"):
                out = _run(box, operation="aggregate", table_id="patients", metrics=[_bill()], group_by=["diagnosis"])
            self.assertIn("server log", out["safe_message"])
            self.assertNotIn("Person 0", json.dumps(out))

    def test_a_check_that_cannot_run_withholds_the_rows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)

            def broken(*_: Any) -> Any:
                raise OSError("disk gone")

            box.engine.record_counts = broken  # type: ignore[method-assign]
            with self.assertLogs("app.application.services.analytics_tools", "WARNING"):
                out = _run(box, **FIGURES["bills by diagnosis"])
            self.assertTrue(out["rows_withheld"])

    def test_whole_table_counts_are_kept_per_snapshot_until_it_is_forgotten(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            snapshot_id = str(box.snapshot["snapshot_id"])  # type: ignore[index]
            counts = box.engine.record_counts(box.snapshot, "patients", ("gender", "diagnosis"))  # type: ignore[arg-type]
            self.assertEqual((counts.rows, counts.combinations, counts.distinct["gender"]), (300, 12, 2))
            self.assertIs(box.engine.record_counts(box.snapshot, "patients", ("diagnosis", "gender")), counts)  # type: ignore[arg-type]
            box.engine.forget_snapshot(snapshot_id)  # type: ignore[attr-defined]
            self.assertFalse(any(key[0] == snapshot_id for key in SHARED_COUNTS_CACHE._entries))
            self.assertIsNot(box.engine.record_counts(box.snapshot, "patients", ("gender", "diagnosis")), counts)  # type: ignore[arg-type]

    def test_calculations_on_withheld_values_stay_withheld(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = _box(td)
            sealed = box.execute(ToolCallResult("c", "run_query_ir", {"purpose": "p", **SINGLE_RECORDS["the largest bill of one id"]})).evidence
            shown = box.execute(ToolCallResult("c", "run_query_ir", {"purpose": "p", **FIGURES["bills by diagnosis"]})).evidence
            values = [{"evidence_id": sealed["evidence_id"], "row": 0, "column": "b"}, {"evidence_id": shown["evidence_id"], "row": 0, "column": "b"}]
            out = box.execute(ToolCallResult("c", "calculate", {"operation": "ratio", "purpose": "share", "values": values}))
            payload = json.loads(out.content)
            self.assertTrue(out.evidence["rows_withheld"])
            self.assertNotIn("result", payload)
            self.assertNotIn(out.evidence["rows"][0][0], out.content)
            fresh = AnalyticsToolbox(engine=box.engine, snapshot=box.snapshot, semantics=None, budget=ToolBudget(5, 5))
            fresh.restore([sealed, shown])
            again = fresh.execute(ToolCallResult("c", "calculate", {"operation": "ratio", "purpose": "share", "values": values}))
            self.assertTrue(again.evidence["rows_withheld"])


EVIDENCE = {"evidence_id": "ev_0123456789ab", "columns": ["name", "bill", "share"], "rows": [["Person 5", 1234567.0, 0.125]], "rows_withheld": True, "row_count": 1}


class TestSealedValues(unittest.TestCase):
    def test_placeholders_become_the_values_the_person_reads(self) -> None:
        text = "{{ev_0123456789ab.r0.name}} owes {{ev_0123456789ab.r0.bill}} ({{ev_0123456789ab.r0.share}}) [ev_0123456789ab]; {{ev_0123456789ab.r3.bill}}."
        self.assertEqual(fill_sealed(text, [EVIDENCE]), f"Person 5 owes 1,234,567 (0.125) [ev_0123456789ab]; {NOT_AVAILABLE}.")
        self.assertEqual((shown_value(None), shown_value(1143.3333), shown_value("9007"), shown_value(True)), ("(no value)", "1,143.33", "9007", "True"))

    def test_an_unfinished_placeholder_is_held_back(self) -> None:
        self.assertEqual(open_placeholder_at("Total is {{ev_0123"), len("Total is "))
        self.assertEqual(open_placeholder_at("Total is {"), len("Total is "))
        self.assertEqual(open_placeholder_at("done {{ev_0123456789ab.r0.bill}}"), len("done {{ev_0123456789ab.r0.bill}}"))

    def test_the_stream_never_shows_a_placeholder(self) -> None:
        events: list[tuple[EventType, dict[str, Any]]] = []
        stream = AnswerStream(lambda kind, payload: events.append((kind, payload)), lambda text: fill_sealed(text, [EVIDENCE]))
        text = "The bill of {{ev_0123456789ab.r0.name}} is {{ev_0123456789ab.r0.bill}} [ev_0123456789ab]." * 8
        for start in range(0, len(text), 7):
            stream.write(text[start : start + 7])
        stream.finish(text)
        shown = "".join(p["text"] for kind, p in events if kind == EventType.ANSWER_DELTA)
        self.assertNotIn("{{", shown)
        self.assertEqual(shown, fill_sealed(text, [EVIDENCE]))

    def test_the_check_reads_a_placeholder_as_a_value_and_flags_one_that_names_nothing(self) -> None:
        draft = Draft("The patient owes {{ev_0123456789ab.r0.bill}} [ev_0123456789ab]. Also {{ev_0123456789ab.r9.bill}}.", [EVIDENCE])
        self.assertEqual(draft.figures, [])
        self.assertIn("[value of E1.r0.bill]", draft.passages[0].shown)
        check = AnswerCheck(dataset="", question="What does Person 5 owe?", turns=(), today=__import__("datetime").date(2026, 12, 23))
        checked = check.read(check_report(check.message(draft)), draft, final=True)
        self.assertEqual(len(checked.problems), 1)
        self.assertIn("names no row and column", checked.problems[0].finding)


class _LookupGateway:
    provider_id = ProviderId.OPENAI

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        self.requests.append(request)
        if check := played_check(request, model_profile):
            return check
        results = [json.loads(m["content"]) for m in request.messages if m.get("role") == "tool"]
        if request.tools and not results:
            query = {"purpose": "One patient's bill", **SINGLE_RECORDS["a name and a grouping"]}
            return ModelResponse(self.provider_id, model_profile.model_id, text="", tool_calls=(ToolCallResult("c1", "run_query_ir", query),))
        evidence_id = results[-1]["evidence_id"]
        text = f"Person 5 was seen for {{{{{evidence_id}.r0.diagnosis}}}} and billed {{{{{evidence_id}.r0.b}}}} [{evidence_id}]."
        return ModelResponse(self.provider_id, model_profile.model_id, text=text)


class TestWithheldValuesInAnswers(unittest.TestCase):
    def setUp(self) -> None:
        self._runtime = os.environ.get("AGENT_RUNTIME")
        os.environ["AGENT_RUNTIME"] = "legacy"

    def tearDown(self) -> None:
        if self._runtime is None:
            os.environ.pop("AGENT_RUNTIME", None)
        else:
            os.environ["AGENT_RUNTIME"] = self._runtime

    def test_the_person_reads_the_figure_the_model_never_saw(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            gateway = _LookupGateway()
            c.providers.register(gateway)
            c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            events: list[Any] = []
            answer = InvestigationOrchestrator(c).execute_local(
                run_id="run_sealed", workspace_id="ws1", question="What was Person 5 billed?", mode=RunMode.QUICK,
                snapshot_id="snap1", snapshot=publish_tables(c, _tables()), emit_event=events.append,
            )
        self.assertIn("migraine and billed 1,005", answer.summary_markdown)
        self.assertIn(".r0.b}}", answer.sealed_markdown)
        seen = [m["content"] for r in gateway.requests for m in r.messages if m.get("role") == "tool"]
        seen += [r.messages[-1]["content"].partition("<results>")[2] for r in gateway.requests if "<results>" in str(r.messages[-1]["content"])]
        self.assertEqual(len(seen), 2)
        self.assertFalse([text for text in seen if "1005" in text or "migraine" in text])
        shown = "".join(e.payload.get("text", "") for e in events if e.type.value == "answer.delta")
        self.assertNotIn("{{", shown)
        self.assertIn("1,005", shown)

    def test_later_turns_read_the_answer_as_the_model_wrote_it(self) -> None:
        engine = create_db_engine("sqlite:///:memory:")
        with tempfile.TemporaryDirectory() as td:
            app = create_app(build_container(artifact_root=td), session_factory=create_session_factory(engine))
            TestClient(app)
            runs = app.state.repo_runs
            for run_id in ("run_a", "run_b"):
                runs.create_run(run_id, "ws1", "conv1", "quick", "running", "What was Person 5 billed?")
            runs.save_answer(
                Answer(
                    answer_id="ans_a", run_id="run_a", summary_markdown="Billed 1,005.", claims=(), charts=(), limitations=(),
                    snapshot_id="snap1", semantic_version_id="", created_at=None, sealed_markdown="Billed {{ev_0123456789ab.r0.b}}.",  # type: ignore[arg-type]
                )
            )
            (turn,) = runs.conversation_turns("ws1", "conv1", "run_b", 3)
            self.assertEqual(turn["answer"], "Billed {{ev_0123456789ab.r0.b}}.")


if __name__ == "__main__":
    unittest.main()
