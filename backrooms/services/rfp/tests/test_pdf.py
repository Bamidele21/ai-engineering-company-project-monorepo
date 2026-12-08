"""PDF conversion and readability tests, including the real Vantex sample."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from data.pipelines.rfp_intake.pdf import (
    PdfConversionError,
    compute_readability,
    convert_pdf_to_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
SAMPLE_RFP = REPO_ROOT / "nexova-request-1.pdf"


def test_conversion_wraps_the_pdf_tool(tmp_path):
    pdf = tmp_path / "rfp.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    converter = SimpleNamespace(
        convert=lambda _path: SimpleNamespace(text_content="# RFP\n\nBody")
    )
    assert convert_pdf_to_markdown(pdf, converter=converter) == "# RFP\n\nBody"


def test_missing_pdf_raises():
    with pytest.raises(PdfConversionError):
        convert_pdf_to_markdown("missing.pdf", converter=SimpleNamespace())


def test_empty_conversion_raises(tmp_path):
    pdf = tmp_path / "empty.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    converter = SimpleNamespace(
        convert=lambda _path: SimpleNamespace(text_content="  ")
    )
    with pytest.raises(PdfConversionError):
        convert_pdf_to_markdown(pdf, converter=converter)


def test_readability_short_text_degrades_safely():
    metrics = compute_readability("Short text.")
    assert metrics["metrics_available"] is False
    assert metrics["word_count"] == 2
    assert "shorter than 100 words" in metrics["metrics_note"]


def test_readability_metrics_for_long_text():
    metrics = compute_readability(
        "This is a simple sentence used for readability testing purposes. " * 15
    )
    assert metrics["word_count"] >= 100
    assert metrics["estimated_tokens"] > 0
    assert metrics["metrics_available"] is True
    assert isinstance(metrics["flesch_reading_ease"], (int, float))


@pytest.mark.skipif(
    not SAMPLE_RFP.exists(), reason="Briefing sample PDF was not supplied"
)
def test_markitdown_reads_the_real_vantex_sample():
    markdown = convert_pdf_to_markdown(SAMPLE_RFP)
    assert "Vantex" in markdown
    assert "RFP" in markdown
    metrics = compute_readability(markdown)
    assert metrics["word_count"] > 100
    assert metrics["metrics_available"] is True
