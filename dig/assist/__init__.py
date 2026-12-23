"""Evidence-grounded research assistance (milestone M7).

  answer.py       a deterministic answer view over retrieval (schema dig-answer/1). No model is called.
  citations.py    checks a drafted answer's references against the retrieved set. A reference that exists is not
                  thereby a reference that supports the claim.
  literature.py   an optional, inactive metadata ingester. No source is approved, so nothing can be fetched.
  generation.py   optional drafting by a language model, off unless DIG_ENABLE_GENERATION=1 and a provider is passed
                  in. No provider and no API client ship with the repository.
  rubric.py       the sheet a human reviewer fills in (entailment, omissions, overstatement).

Everything here is a research tool. Nothing in it gives treatment, diagnosis or dosing advice, nothing writes to the
graph, the store or predictions/, and text that comes from data is handled as data, never as an instruction.
"""
