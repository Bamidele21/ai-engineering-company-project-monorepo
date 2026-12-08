"""PDF -> Markdown conversion and readability metrics.

MarkItDown and py-readability-metrics are imported lazily so importing this
module never requires the heavy PDF stack (useful for root-env tests).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from data.pipelines.rfp_intake.text_utils import normalize_markdown, word_count


class PdfConversionError(RuntimeError):
    """The PDF could not be converted into usable Markdown."""


def convert_pdf_to_markdown(
    pdf_path: Path | str, *, converter: Any | None = None
) -> str:
    """Convert one PDF to Markdown. Empty/scanned documents raise."""

    path = Path(pdf_path)
    if not path.is_file():
        raise PdfConversionError(f"PDF not found: {path}")

    if converter is None:
        from markitdown import MarkItDown

        converter = MarkItDown()

    try:
        result = converter.convert(str(path))
    except Exception as error:  # noqa: BLE001 - translated to a typed error
        raise PdfConversionError(
            f"PDF conversion failed for {path.name}: {type(error).__name__}"
        ) from error

    text = normalize_markdown(getattr(result, "text_content", "") or "")
    if not text:
        raise PdfConversionError(
            f"No extractable text in {path.name}; scanned PDFs are not supported"
        )
    return text


def _metric_value(metric: Any, *, grade: bool = False) -> float | None:
    value = getattr(metric, "grade_level", None) if grade else None
    if value is None:
        value = getattr(metric, "score", metric)
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def compute_readability(markdown: str) -> dict[str, Any]:
    """Return processing-cost and readability metrics; never raises."""

    text = normalize_markdown(markdown)
    words = word_count(text)
    chars = len(text)
    metrics: dict[str, Any] = {
        "word_count": words,
        "char_count": chars,
        "estimated_tokens": max(1, chars // 4) if chars else 0,
        "estimated_reading_minutes": round(words / 200, 1) if words else 0.0,
        "metrics_available": False,
    }
    if words < 100:
        metrics["metrics_note"] = (
            "Text is shorter than 100 words; advanced readability scores unavailable."
        )
        return metrics

    try:
        from readability import Readability

        readability = Readability(text)
        calls = (
            ("flesch_reading_ease", lambda: _metric_value(readability.flesch())),
            (
                "flesch_kincaid_grade",
                lambda: _metric_value(readability.flesch_kincaid(), grade=True),
            ),
            ("gunning_fog", lambda: _metric_value(readability.gunning_fog())),
            ("smog_index", lambda: _metric_value(readability.smog())),
            ("coleman_liau_index", lambda: _metric_value(readability.coleman_liau())),
            (
                "automated_readability_index",
                lambda: _metric_value(readability.automated_readability_index()),
            ),
            ("dale_chall", lambda: _metric_value(readability.dale_chall())),
            ("linsear_write", lambda: _metric_value(readability.linsear_write())),
        )
        scores = 0
        for name, call in calls:
            try:
                value = call()
            except Exception:  # noqa: BLE001 - individual metrics may require longer text
                continue
            if value is not None:
                metrics[name] = value
                scores += 1
        if scores:
            metrics["metrics_available"] = True
        else:
            metrics["metrics_note"] = "No readability metric could be computed."
    except Exception as error:  # noqa: BLE001 - readability is best-effort
        metrics["metrics_note"] = (
            f"Readability library unavailable: {type(error).__name__}"
        )
    return metrics
