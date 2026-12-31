"""Validate the SSSOM files in reports/mappings with sssom-py, the reference tool, and record the outcome.

sssom-py is not a project dependency (it pulls in LinkML). Run this in any environment that has it:

    pip install sssom && python scripts/validate_sssom.py

It writes reports/mappings/sssom_py.json: the tool's version, and per file a digest of its content, the checks that
ran and their outcome. `dig/sssom.py` quotes the record in the mappings README only while the digest still matches
the file, so a file changed after validation is reported as not validated. The digest leaves out the
`#mapping_date` line, which changes on every run of `make sssom`.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "reports" / "mappings"


def content_digest(path: Path) -> str:
    """SHA-256 of the file without its `#mapping_date` line. Kept in step with `dig.sssom.content_digest` by a test."""
    h = hashlib.sha256()
    for line in path.read_bytes().splitlines(keepends=True):
        if not line.startswith(b"#mapping_date"):
            h.update(line)
    return h.hexdigest()


def main(out: Path = OUT) -> int:
    from importlib.metadata import version

    from sssom.constants import SchemaValidationType
    from sssom.parsers import parse_sssom_table
    from sssom.validators import validate

    record = {"tool": "sssom-py", "version": version("sssom"), "files": {}}
    failed = False
    for path in sorted(out.glob("*.sssom.tsv")):
        msdf = parse_sssom_table(str(path))
        checks = {}
        for t in SchemaValidationType:
            try:
                report = validate(msdf, [t])[t]
                problems = len(getattr(report, "results", []) or [])
                checks[t.name] = "passed" if problems == 0 else f"{problems} problems"
                failed |= problems > 0
            except NotImplementedError:
                checks[t.name] = "not implemented in this version of the tool"
            except Exception as e:                                            # a validation failure raised by the tool
                checks[t.name] = f"failed: {type(e).__name__}"
                failed = True
        record["files"][path.name] = {"digest": content_digest(path), "rows_parsed": int(len(msdf.df)), "checks": checks}
        print(path.name, checks)
    (out / "sssom_py.json").write_text(json.dumps(record, indent=2) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
