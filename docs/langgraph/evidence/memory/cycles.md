# Nexova support agent — memory evidence cycles

Deterministic capture of the approved and rejected memory cycles (plus an
ambiguous discard). Each turn is a real graph run against the real memory
store; classifiers and RAG are stubbed only to make the capture repeatable
without network access. Raw traces and audit logs sit beside this file.

## Conversation `cycle-approved`

**Turn 1 — user:** Actually payroll resolution for retail clients now takes 24 hours, not 48.

- Outcome: `no_information`
- Proposed (corrected_escalation_procedure / support_outsourcing): Payroll tickets for retail clients now resolve in 24 hours.
- Assistant: I don't have enough information in the Nexova knowledge base to answer that. I can only answer questions covered by our company documentation, so please confirm the details with a senior account manager.

Want me to remember that for next time?

**Turn 2 — user:** Yes, remember that. Also, what is the minimum support contract?

- Outcome: `answered`
- Memory decision: `approved` (applied=True)
- Assistant: The minimum support outsourcing contract is 6 months.

**Turn 3 — user:** How long does payroll resolution take for retail clients now?

- Outcome: `answered`
- Assistant: Retail payroll tickets now resolve in 24 hours.

Audit decisions: ['approved', 'proposed']

## Conversation `cycle-rejected`

**Turn 1 — user:** The finance client always wants email confirmation before closing.

- Outcome: `no_information`
- Proposed (client_preference / support_outsourcing): Finance-sector clients always want email confirmation before a ticket is closed.
- Assistant: I don't have enough information in the Nexova knowledge base to answer that. I can only answer questions covered by our company documentation, so please confirm the details with a senior account manager.

Want me to remember that for next time?

**Turn 2 — user:** No, don't remember that.

- Outcome: `memory_ack`
- Memory decision: `rejected` (applied=False)
- Assistant: Understood — I won't save that.

**Turn 3 — user:** What does the finance client prefer when wrapping up?

- Outcome: `no_information`
- Assistant: I don't have enough information in the Nexova knowledge base to answer that. I can only answer questions covered by our company documentation, so please confirm the details with a senior account manager.

Audit decisions: ['rejected', 'proposed']

## Conversation `cycle-ambiguous`

**Turn 1 — user:** The finance client always wants email confirmation before closing.

- Outcome: `no_information`
- Proposed (client_preference / support_outsourcing): Finance-sector clients always want email confirmation before a ticket is closed.
- Assistant: I don't have enough information in the Nexova knowledge base to answer that. I can only answer questions covered by our company documentation, so please confirm the details with a senior account manager.

Want me to remember that for next time?

**Turn 2 — user:** Hmm, not sure right now.

- Outcome: `memory_ack`
- Memory decision: `discarded` (applied=False)
- Assistant: I wasn't sure you wanted me to save that, so I've discarded it.

Audit decisions: ['discarded', 'proposed']

## What this proves

1. A correction is proposed in-conversation and is not written yet.
2. An explicit approval writes and audits it; a later turn answers from it.
3. A rejection leaves approved memory unchanged and is still audited.
4. An ambiguous reply is discarded by default, never treated as approval.
