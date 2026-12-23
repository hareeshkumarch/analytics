import io
import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from docx import Document
from fpdf import FPDF

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.application.services import export_service
from app.application.services.export_service import ExportService, neutralize_csv_cell, plain_markdown
from app.domain.models import Answer, ChartSpec, Claim


def _answer(summary: str, rows: tuple[tuple[str | float | None, ...], ...] = ()) -> Answer:
    chart = ChartSpec("ch1", "bar", "Sales by region", "region", ("sales",), "ev_1", rows)
    return Answer(
        answer_id="ans_1",
        run_id="run_1",
        summary_markdown=summary,
        claims=(),
        charts=(chart,) if rows else (),
        limitations=(),
        snapshot_id="snap_1",
        semantic_version_id="sem_1",
        created_at=datetime.now(timezone.utc),
    )


def _pdf_lines(answer: Answer) -> list[str]:
    written: list[str] = []
    original = FPDF.multi_cell

    def record(pdf: FPDF, w: float, h: float, text: str = "", *args: object, **kwargs: object) -> object:
        written.append(text)
        return original(pdf, w, h, text, *args, **kwargs)

    with patch.object(FPDF, "multi_cell", record):
        ExportService().export_pdf(answer)
    return written


class TestExportsAndSecurity(unittest.TestCase):
    def test_csv_formula_injection_neutralized(self) -> None:
        self.assertEqual(neutralize_csv_cell("=CMD('calc')"), "'=CMD('calc')")
        self.assertEqual(neutralize_csv_cell("+1+1"), "'+1+1")
        self.assertEqual(neutralize_csv_cell("-2+3"), "'-2+3")
        self.assertEqual(neutralize_csv_cell("@SUM(A1:A2)"), "'@SUM(A1:A2)")
        self.assertEqual(neutralize_csv_cell("normal_text"), "normal_text")

        svc = ExportService()
        csv_bytes = svc.export_csv(("order_id", "note"), (("00101", "=HYPERLINK(\"http://evil\")"),))
        decoded = csv_bytes.decode("utf-8")
        self.assertIn("'=HYPERLINK", decoded)

    def test_html_pdf_docx_exports_preserve_evidence_and_escape_html(self) -> None:
        ans = Answer(
            answer_id="ans_1",
            run_id="run_1",
            summary_markdown="## Summary\n\nNet sales **3,000.00 INR** [ev_1] <script>alert(1)</script>\n\n- Settlement: 2,900.00\n\n| Metric | Value |\n| --- | --- |\n| Net | 3,000 |",
            claims=(
                Claim(
                    claim_id="c1",
                    label="observation",
                    statement="Eligible settlement is 2,900.00 INR with 300.00 INR in transit.",
                    value=Decimal("2900.00"),
                    unit="INR",
                    currency="INR",
                    evidence_ids=("ev_1",),
                ),
            ),
            charts=(),
            limitations=("Missing cost column prevents profit calculation.",),
            snapshot_id="snap_1",
            semantic_version_id="sem_1",
            created_at=datetime.now(timezone.utc),
        )
        svc = ExportService()
        html_out = svc.export_html(ans).decode("utf-8")
        self.assertNotIn("<script>alert(1)</script>", html_out)
        self.assertNotIn("#3E3144", html_out)
        self.assertNotIn("#FAF7F5", html_out)
        self.assertNotIn("#C6613F", html_out)
        self.assertIn("background:#F7F6F2;color:#111111", html_out)
        self.assertIn("<h3>Summary</h3>", html_out)
        self.assertIn("<strong>3,000.00 INR</strong>", html_out)
        self.assertIn("<span class='cite'>ev_1</span>", html_out)
        self.assertIn("<ul><li>Settlement: 2,900.00</li></ul>", html_out)
        self.assertIn("<table><thead><tr><th>Metric</th><th>Value</th></tr></thead>", html_out)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_out)
        self.assertIn("ev_1", html_out)

        pdf_bytes = svc.export_pdf(ans)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))

        docx_bytes = svc.export_docx(ans)
        self.assertTrue(docx_bytes.startswith(b"PK"))


    def test_csv_keeps_negative_numbers_as_numbers(self) -> None:
        for value, expected in ((-5.0, "-5.0"), ("-5.0", "-5.0"), (Decimal("-12.50"), "-12.50"), (-3, "-3"), ("+7", "+7")):
            self.assertEqual(neutralize_csv_cell(value), expected)
        self.assertEqual(neutralize_csv_cell("-cmd|' /C calc'!A0"), "'-cmd|' /C calc'!A0")
        rows = ExportService().export_csv(("region", "change"), (("South", -5.0),)).decode("utf-8")
        self.assertIn("South,-5.0", rows)

    def test_docx_drops_characters_xml_cannot_hold(self) -> None:
        answer = _answer("Net sales\x0b rose\x00 4%", rows=(("North\x0bEast", 12.5),))
        document = Document(io.BytesIO(ExportService().export_docx(answer)))
        self.assertIn("Net sales rose 4%", [p.text for p in document.paragraphs])
        self.assertEqual(document.tables[0].rows[1].cells[0].text, "NorthEast")

    def test_pdf_says_which_characters_no_font_can_draw(self) -> None:
        with patch.object(export_service, "_fallback_font_paths", return_value=[]):
            lines = _pdf_lines(_answer("बिक्री 12% बढ़ी"))
        self.assertTrue(any("U+092C" in line and "DOCX and HTML" in line for line in lines))

    @unittest.skipUnless(
        all(p.is_file() for p in export_service._FALLBACK_FONT_CANDIDATES[:2]), "fallback fonts are not installed"
    )
    def test_pdf_draws_devanagari_and_cjk_with_fallback_fonts(self) -> None:
        answer = _answer("बिक्री 12% बढ़ी, 销售额增长", rows=(("उत्तर", 12.5),))
        self.assertFalse(any("can't be drawn" in line for line in _pdf_lines(answer)))
        pdf = ExportService().export_pdf(answer)
        self.assertIn(b"FreeSans", pdf)
        self.assertIn(b"WenQuanYi", pdf)


class TestPdfText(unittest.TestCase):
    def test_the_pdf_summary_reads_as_text_not_markdown(self) -> None:
        markdown = "## Revenue\n\nNet sales were **₹3,000** [ev_0123456789ab] in *March*.\n\n- North: `₹1,200`\n\n| Region | Sales |\n|---|---|\n| North | ₹1,200 |"
        self.assertEqual(plain_markdown(markdown), "Revenue\n\nNet sales were ₹3,000 in March.\n\n• North: ₹1,200\n\nRegion | Sales\nNorth | ₹1,200")


if __name__ == "__main__":
    unittest.main()
