import unittest
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.json_patch import PatchFailed, apply_patch, diff, guarded, pointer_of, pointer_tokens

DOC: dict[str, Any] = {"foo": "bar", "list": [1, 2, 3], "a/b": {"m~n": 7}}

json_values = st.recursive(
    st.none() | st.booleans() | st.integers(-5, 5) | st.text(max_size=3),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=3), inner, max_size=4),
    max_leaves=12,
)


class TestPointers(unittest.TestCase):
    def test_escapes_follow_rfc_6901(self) -> None:
        self.assertEqual(pointer_tokens(""), [])
        self.assertEqual(pointer_tokens("/a~1b/m~0n"), ["a/b", "m~n"])
        self.assertEqual(pointer_tokens("/~01"), ["~1"])
        self.assertEqual(pointer_of(["a/b", "m~n"]), "/a~1b/m~0n")
        for wrong in ("a", "/~2", "/~"):
            with self.subTest(wrong), self.assertRaises(ValueError):
                pointer_tokens(wrong)


class TestApplying(unittest.TestCase):
    def test_the_rfc_6902_operations(self) -> None:
        cases: list[tuple[list[dict[str, Any]], Any]] = [
            ([{"op": "add", "path": "/baz", "value": "qux"}], {**DOC, "baz": "qux"}),
            ([{"op": "add", "path": "/list/1", "value": 9}], {**DOC, "list": [1, 9, 2, 3]}),
            ([{"op": "add", "path": "/list/-", "value": 9}], {**DOC, "list": [1, 2, 3, 9]}),
            ([{"op": "remove", "path": "/list/0"}], {**DOC, "list": [2, 3]}),
            ([{"op": "replace", "path": "/a~1b/m~0n", "value": 8}], {**DOC, "a/b": {"m~n": 8}}),
            ([{"op": "move", "from": "/foo", "path": "/moved"}], {"moved": "bar", "list": [1, 2, 3], "a/b": {"m~n": 7}}),
            ([{"op": "move", "from": "/list/0", "path": "/list/2"}], {**DOC, "list": [2, 3, 1]}),
            ([{"op": "copy", "from": "/list", "path": "/again"}], {**DOC, "again": [1, 2, 3]}),
            ([{"op": "test", "path": "/list", "value": [1, 2, 3]}, {"op": "remove", "path": "/foo"}], {"list": [1, 2, 3], "a/b": {"m~n": 7}}),
            ([{"op": "replace", "path": "", "value": [1]}], [1]),
        ]
        for operations, wanted in cases:
            with self.subTest(operations):
                self.assertEqual(apply_patch(DOC, operations), wanted)
        self.assertEqual(DOC["list"], [1, 2, 3])

    def test_a_failing_change_names_itself_and_changes_nothing(self) -> None:
        cases = [
            {"op": "remove", "path": "/missing"},
            {"op": "replace", "path": "/missing", "value": 1},
            {"op": "add", "path": "/list/9", "value": 1},
            {"op": "add", "path": "/list/01", "value": 1},
            {"op": "remove", "path": "/list/-"},
            {"op": "add", "path": "/foo/x", "value": 1},
            {"op": "test", "path": "/foo", "value": "baz"},
            {"op": "move", "from": "/a~1b", "path": "/a~1b/inside"},
            {"op": "remove", "path": ""},
        ]
        for operation in cases:
            with self.subTest(operation), self.assertRaises(PatchFailed) as caught:
                apply_patch(DOC, [{"op": "add", "path": "/first", "value": 1}, operation])
            self.assertTrue(str(caught.exception).startswith("Change 2: "))
        self.assertNotIn("first", DOC)


class TestDiffs(unittest.TestCase):
    def test_a_diff_touches_only_what_changed(self) -> None:
        before = {"cards": {"a": {"title": "A", "chart": "auto"}, "b": {"title": "B", "chart": "auto"}}, "layout": None}
        after = {"cards": {"a": {"title": "A", "chart": "bar"}, "b": {"title": "B", "chart": "auto"}}, "layout": None}
        self.assertEqual(diff(before, after), [{"op": "replace", "path": "/cards/a/chart", "value": "bar"}])
        self.assertEqual(diff(1, 1.0), [{"op": "replace", "path": "", "value": 1.0}])

    def test_guards_make_an_inverse_refuse_a_place_changed_since(self) -> None:
        before, after = {"t": "A"}, {"t": "B"}
        back = guarded(diff(after, before), after)
        self.assertEqual(apply_patch(after, back), before)
        with self.assertRaises(PatchFailed):
            apply_patch({"t": "C"}, back)

    @settings(max_examples=300, deadline=None)
    @given(json_values, json_values)
    def test_a_diff_and_its_inverse_lead_each_way(self, before: Any, after: Any) -> None:
        self.assertEqual(apply_patch(before, guarded(diff(before, after), before)), after)
        self.assertEqual(apply_patch(after, guarded(diff(after, before), after)), before)


if __name__ == "__main__":
    unittest.main()
