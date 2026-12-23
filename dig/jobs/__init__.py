"""Small read-only jobs on one task framework (milestone M7).

  framework.py   Job, the read-only context, the audit log (append-only, hash-chained) and the review queue
  tasks.py       monitor_releases, provenance_review, contradiction_check, benchmark_summary, report_draft

A job reads, compares and reports. Its findings wait in a queue for a person. No job and no function here changes the
graph, the store, a prediction or a report, contacts anyone, or makes a clinical decision.
"""
