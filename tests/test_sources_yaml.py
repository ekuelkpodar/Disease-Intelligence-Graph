"""sources.yaml must parse and every source entry must carry the licence-gate fields (no project data needed)."""
from dig.config import sources

REQUIRED = ("name", "license", "status")


def test_sources_yaml_parses_and_entries_are_complete():
    s = sources()
    entries = {k: v for k, v in s.items() if isinstance(v, dict) and "status" in v}
    assert len(entries) > 20
    for k, v in entries.items():
        missing = [f for f in REQUIRED if not v.get(f)]
        assert not missing, f"{k} lacks {missing}"
