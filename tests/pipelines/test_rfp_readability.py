"""Unit tests for PDF conversion and readability fallbacks."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from data.pipelines.rfp_intake.pdf import (
    PdfConversionError,
    compute_readability,
    convert_pdf_to_markdown,
)

LONG_TEXT = "This is a simple sentence used for readability testing purposes. " * 15


def test_conversion_returns_normalized_markdown(tmp_path):
    pdf = tmp_path / "rfp.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    converter = SimpleNamespace(
        convert=lambda _path: SimpleNamespace(text_content="# RFP\n\nBody text.")
    )
    assert convert_pdf_to_markdown(pdf, converter=converter) == "# RFP\n\nBody text."


def test_missing_pdf_raises():
    with pytest.raises(PdfConversionError):
        convert_pdf_to_markdown("does-not-exist.pdf", converter=SimpleNamespace())


def test_empty_conversion_raises(tmp_path):
    pdf = tmp_path / "scanned.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    converter = SimpleNamespace(
        convert=lambda _path: SimpleNamespace(text_content="   ")
    )
    with pytest.raises(PdfConversionError):
        convert_pdf_to_markdown(pdf, converter=converter)


def test_readability_always_reports_processing_counts():
    metrics = compute_readability(LONG_TEXT)
    assert metrics["word_count"] >= 100
    assert metrics["estimated_tokens"] > 0
    assert isinstance(metrics["metrics_available"], bool)
    if not metrics["metrics_available"]:
        # The root environment intentionally does not install the optional
        # readability package; degradation must still be explicit and safe.
        assert metrics.get("metrics_note")


def test_short_text_degrades_safely():
    metrics = compute_readability("Too short.")
    assert metrics["metrics_available"] is False
    assert metrics["word_count"] == 2
    assert "shorter than 100 words" in metrics["metrics_note"]
