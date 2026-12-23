import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
FOLDERS = ("app", "tests", "eval", "migrations")
PATTERN_MODULES = frozenset({"re", "regex", "fnmatch"})
PATTERN_CALLS = frozenset(
    {
        "match_substring_regex",
        "split_pattern_regex",
        "replace_substring_regex",
        "extract_regex",
        "count_substring_regex",
        "assertRegex",
        "assertNotRegex",
        "assertRaisesRegex",
        "assertWarnsRegex",
    }
)
PATTERN_KEYWORDS = frozenset({"pattern", "regex"})


def _problems(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names if alias.name.split(".")[0] in PATTERN_MODULES]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in PATTERN_MODULES:
            found.append(str(node.module))
        elif isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in PATTERN_CALLS:
                found.append(name)
            found += [f"{name}({keyword.arg}=)" for keyword in node.keywords if keyword.arg in PATTERN_KEYWORDS and name == "Field"]
            found += [f"{name}(match=)" for keyword in node.keywords if keyword.arg == "match" and name in ("raises", "warns")]
    return [f"{path.relative_to(BACKEND)}: {problem}" for problem in found]


class TestNoPatterns(unittest.TestCase):
    def test_the_backend_reads_text_with_typed_readers_not_patterns(self) -> None:
        paths = sorted(path for folder in FOLDERS for path in (BACKEND / folder).rglob("*.py"))
        problems = [problem for path in paths for problem in _problems(path)]
        self.assertEqual(problems, [])
