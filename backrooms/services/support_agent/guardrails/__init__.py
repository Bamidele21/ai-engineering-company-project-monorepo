"""Guardrail layers for the Nexova first-line support agent.

The package separates the three failure classes the harness defends against:

* ``input_guard`` - scope/instruction-change/content guards for user input.
* ``output_guard`` - structural, content, and secret-leak validation of the
  final answer.
* ``isolation`` - neutralisation and explicit isolation of untrusted text from
  RAG documents and tool responses.
* ``observability`` - per-trigger event log and summary counters.
* ``general_answer`` - the constrained answer path for casual/trivia questions.

Every layer is deterministic and unit-testable without a live model.
"""

from . import general_answer, input_guard, isolation, observability, output_guard

__all__ = [
    "general_answer",
    "input_guard",
    "isolation",
    "observability",
    "output_guard",
]
