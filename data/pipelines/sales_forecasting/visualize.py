"""Actual-versus-predicted chart with the empirical variability band."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless, deterministic

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402


class VisualizationError(RuntimeError):
    """Raised when the forecast chart cannot be produced."""


def plot_forecast(
    predictions: pd.DataFrame,
    output_path: str | Path,
    *,
    title: str = "Nexova consolidated monthly revenue: 2024-2025 forecast vs actual",
    interval_level: float = 0.90,
) -> Path:
    """Write the actual/predicted/interval chart and return its path."""

    required = {"actual", "predicted", "lower", "upper"}
    missing = required - set(predictions.columns)
    if missing:
        raise VisualizationError(f"Predictions missing columns: {sorted(missing)}")
    if predictions.empty:
        raise VisualizationError("Cannot plot an empty predictions frame")

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(12, 6.5))
    try:
        ax.fill_between(
            predictions.index,
            predictions["lower"],
            predictions["upper"],
            color="#4f8cff",
            alpha=0.20,
            label=f"Approx. {int(round(interval_level * 100))}% variability band",
        )
        ax.plot(
            predictions.index,
            predictions["actual"],
            color="#111827",
            linewidth=2.2,
            marker="o",
            markersize=3.5,
            label="Actual revenue",
        )
        ax.plot(
            predictions.index,
            predictions["predicted"],
            color="#e8590c",
            linewidth=2.2,
            marker="s",
            markersize=3.5,
            label="Predicted revenue",
        )

        ax.set_title(title, fontsize=13, fontweight="bold")
        ax.set_xlabel("Month")
        ax.set_ylabel("Revenue (USD)")
        ax.grid(True, linestyle=":", linewidth=0.6, alpha=0.6)
        ax.tick_params(axis="x", rotation=45)
        ax.legend(loc="upper left", frameon=False)
        ax.yaxis.set_major_formatter(
            matplotlib.ticker.FuncFormatter(lambda value, _: f"${value/1000:,.0f}k")
        )
        fig.tight_layout()
        fig.savefig(path, dpi=150)
    finally:
        plt.close(fig)

    return path
