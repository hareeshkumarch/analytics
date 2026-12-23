import unittest

from app.application.services.text_scan import (
    bold_spans,
    collapse_line_breaks,
    evidence_ids_in,
    has_word,
    line_body_start,
    segments,
    sentences,
    tighten_spaces,
    tokens,
    without_citations,
)

A, B = "ev_0123456789ab", "ev_abcdef012345"


class TestScanningAnswers(unittest.TestCase):
    def test_tokens_are_read_in_the_order_they_stand(self) -> None:
        text = f"On 2026-11-30 sales were 1 234 567,5 and ₹12,34,567 [{A}, {B}] with {{{{{A}.r3.net sales}}}} left."
        found = [(t.kind, t.text, t.ids, t.row, t.column) for t in tokens(text)]
        self.assertEqual(
            found,
            [
                ("day", "2026-11-30", (), 0, ""),
                ("number", "1 234 567,5", (), 0, ""),
                ("number", "12,34,567", (), 0, ""),
                ("citation", f"[{A}, {B}]", (A, B), 0, ""),
                ("sealed", f"{{{{{A}.r3.net sales}}}}", (A,), 3, "net sales"),
            ],
        )

    def test_broken_references_are_not_read_as_references(self) -> None:
        for text in (f"[{A},]", f"[{A} {B}]", "[ev_0123]", f"{{{{{A}.r12345.x}}}}", f"{{{{{A}.r1.}}}}", f"{{{{{A}.r1.a}}b}}}}"):
            with self.subTest(text=text):
                self.assertEqual([t.kind for t in tokens(text) if t.kind in ("citation", "sealed")], [])

    def test_ids_citations_and_bold(self) -> None:
        self.assertEqual(evidence_ids_in(f"x{A}y ev_0123 {B}c"), [A, B])
        self.assertEqual(without_citations(f"Sales [{A}] rose."), "Sales  rose.")
        self.assertEqual(bold_spans("**a** b ** c**"), [(2, 3), (10, 12)])

    def test_markdown_structure(self) -> None:
        self.assertEqual(line_body_start("  - **2.** ### Heading"), 15)
        self.assertEqual(line_body_start("2026 sales"), 0)
        self.assertEqual(sentences("Sales rose. Costs fell. it continued 。Next"), ["Sales rose.", "Costs fell. it continued 。", "Next"])
        self.assertEqual(segments("One: two. Three\n\nfour"), ["One:", "two.", "Three", "four"])
        self.assertEqual(tighten_spaces("a  , b   c "), "a, b c ")
        self.assertEqual(collapse_line_breaks("a\r\n\tb\nc"), "a b c")
        self.assertTrue(has_word("North-East sold", "east"))
        self.assertFalse(has_word("Eastern", "east"))
