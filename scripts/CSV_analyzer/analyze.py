"""Analyze Nexova support incident exports without exposing customer data.

Validation and CSV loading are shared with the centralized incident manager;
this module keeps only the analyzer-specific metrics and console reporting.
"""

import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

# Allow running ``python scripts/CSV_analyzer/analyze.py`` from any directory:
# the shared package lives at the repository root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
	sys.path.insert(0, str(_REPO_ROOT))

from packages.shared.incidents import (  # noqa: E402
	INVALID_LABELS,
	VALID_CATEGORIES,
	VALID_STATUSES,
	clean,
	load_records,
	validate_record,
)


def parse_score(record: Dict[str, str]) -> int | None:
	"""Return a valid satisfaction score, or None when it is absent/invalid."""
	score_text = clean(record.get("satisfaction_score"))
	if not score_text:
		return None
	try:
		score = int(score_text)
	except ValueError:
		return None
	return score if 1 <= score <= 5 else None


def percentage(count: int, total: int) -> str:
	return f"{(count / total * 100):.1f}%" if total else "0.0%"


def analyze_records(records: Iterable[Dict[str, str]]) -> Dict[str, object]:
	"""Validate records and calculate the required metrics."""
	record_list = list(records)
	valid_records: List[Dict[str, str]] = []
	invalid_counts: Counter[str] = Counter()

	invalid_record_count = 0
	for record in record_list:
		errors = validate_record(record)
		if errors:
			invalid_counts.update(errors)
			invalid_record_count += 1
		else:
			valid_records.append(record)

	category_counts = Counter(clean(record.get("category")) for record in valid_records)
	status_counts = Counter(clean(record.get("status")) for record in valid_records)
	closed_records = [record for record in valid_records if clean(record.get("status")) == "CLOSED"]
	scores = [score for record in closed_records if (score := parse_score(record)) is not None]
	score_counts = Counter(scores)

	return {
		"total": len(record_list),
		"valid": len(valid_records),
		"invalid": invalid_record_count,
		"invalid_counts": invalid_counts,
		"category_counts": category_counts,
		"status_counts": status_counts,
		"closed_count": len(closed_records),
		"scored_count": len(scores),
		"score_counts": score_counts,
		"average_score": sum(scores) / len(scores) if scores else None,
	}


def print_summary(source_name: str, metrics: Dict[str, object]) -> None:
	"""Print a human-readable summary containing no customer email addresses."""
	invalid_counts = metrics["invalid_counts"]
	category_counts = metrics["category_counts"]
	status_counts = metrics["status_counts"]
	score_counts = metrics["score_counts"]
	valid_count = metrics["valid"]

	print("=" * 60)
	print("  NEXOVA - SUPPORT TICKET ANALYSIS")
	print(f"  Source file: {source_name}")
	print("=" * 60)
	print()
	print(f"TOTAL RECORDS IN FILE .......... {metrics['total']}")
	print(f"  |- Valid records ................ {valid_count}")
	print(f"  `- Invalid / incomplete .......... {metrics['invalid']}")
	print()
	print("INVALID RECORDS BREAKDOWN")
	for key in (
		"missing_client_company",
		"invalid_category",
		"invalid_email",
		"closed_without_score",
		"invalid_description",
		"invalid_agent_id",
		"invalid_satisfaction_score",
	):
		if invalid_counts[key]:
			print(f"  {INVALID_LABELS[key]:<32} {invalid_counts[key]}")
	print()
	print("BREAKDOWN BY CATEGORY (valid records)")
	for category in VALID_CATEGORIES:
		count = category_counts[category]
		print(f"  {category:<29} {count:>3}  ({percentage(count, valid_count)})")
	print()
	print("BREAKDOWN BY STATUS (valid records)")
	for status in VALID_STATUSES:
		count = status_counts[status]
		print(f"  {status:<29} {count:>3}  ({percentage(count, valid_count)})")
	print()
	print("SATISFACTION INDEX (closed tickets)")
	print(f"  Scored tickets: {metrics['scored_count']} of {metrics['closed_count']}")
	average = metrics["average_score"]
	print(f"  Average score: {average:.2f} / 5.00" if average is not None else "  Average score: N/A")
	descriptions = {
		1: "Very dissatisfied",
		2: "Dissatisfied",
		3: "Neutral",
		4: "Satisfied",
		5: "Very satisfied",
	}
	for score in range(1, 6):
		print(f"  |- Score {score} ({descriptions[score]:<17}) ... {score_counts[score]}")
	print()
	print("=" * 60)


def metric_rows(metrics: Dict[str, object]) -> List[Tuple[str, object]]:
	"""Build sanitized rows for the optional results export."""
	rows: List[Tuple[str, object]] = [
		("total_records", metrics["total"]),
		("valid_records", metrics["valid"]),
		("invalid_records", metrics["invalid"]),
	]
	invalid_counts = metrics["invalid_counts"]
	for key in INVALID_LABELS:
		rows.append((f"invalid_{key}", invalid_counts[key]))

	for category in VALID_CATEGORIES:
		rows.append((f"category_{category}", metrics["category_counts"][category]))
	for status in VALID_STATUSES:
		rows.append((f"status_{status}", metrics["status_counts"][status]))
	rows.extend(
		[
			("closed_tickets", metrics["closed_count"]),
			("scored_closed_tickets", metrics["scored_count"]),
			("average_satisfaction_score", f"{metrics['average_score']:.2f}" if metrics["average_score"] is not None else ""),
		]
	)
	for score in range(1, 6):
		rows.append((f"satisfaction_score_{score}", metrics["score_counts"][score]))
	return rows


def export_results(path: Path, metrics: Dict[str, object]) -> None:
	"""Write aggregate metrics only; individual records and emails are never exported."""
	with path.open("w", encoding="utf-8", newline="") as destination:
		writer = csv.writer(destination)
		writer.writerow(("metric", "value"))
		writer.writerows(metric_rows(metrics))


def main(argv: Sequence[str] | None = None) -> int:
	arguments = list(argv if argv is not None else sys.argv[1:])
	if len(arguments) != 1:
		print("Usage: python analyze.py <csv_path>", file=sys.stderr)
		return 2

	input_path = Path(arguments[0])
	try:
		records = load_records(input_path)
		metrics = analyze_records(records)
	except (OSError, csv.Error, ValueError) as error:
		print(f"Error: {error}", file=sys.stderr)
		return 1

	print_summary(input_path.name, metrics)
	try:
		answer = input("Export results to CSV? [y / n]: ").strip().lower()
	except EOFError:
		answer = ""
	if answer == "y":
		output_path = Path("results.csv")
		try:
			export_results(output_path, metrics)
		except OSError as error:
			print(
				f"Error: could not export results to {output_path}: {error}",
				file=sys.stderr,
			)
			return 1
		print(f"Results exported to {output_path}")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
