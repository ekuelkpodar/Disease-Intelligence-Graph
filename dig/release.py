"""Release manifest for the static web data bundle: what a release is, how it is checked, how two are compared.

    python -m dig.release manifest [--bundle DIR] [--out FILE]     build, validate and write the manifest
    python -m dig.release validate [--bundle DIR]                  exit 0 = valid, 1 = problems (printed), 2 = no bundle

A release is one directory of files (default web/public/data) plus `release.json` in its root. The manifest names
every file with its size and SHA-256, so a release is identified by its content: `release_id` is the first 16 hex
characters of the SHA-256 over the sorted "path sha256" lines. Two bundles with the same files have the same id,
whenever and wherever they were built; one changed byte gives another id.

What the manifest ties together:

  artifacts          every file: POSIX path, bytes, SHA-256 (the manifest itself is left out)
  entity_ordering    the digest of the disease id list in v4/diseases.json.gz (dig/digest.py). Every v4 file indexes
                     diseases by row, so two files built on different lists must never be combined
  compatible         the id of the files under v4/ taken together, and for each v4 file that carries `ids_digest`
                     whether it equals the digest of the disease list
  sources, models    copied from sources.yaml and from the model registry (dig/embeddings/registry.py)
  licensing          the result of dig.web_audit.audit on this bundle. An audit that parsed no JSON file is
                     "unverified", never clean
  benchmarks         the SHA-256 of the committed benchmark JSON files, so a number can be traced to its file
  coverage           copied from v4/registry.json.gz. Nothing here is recomputed or typed

`write_manifest` validates before it writes and raises `ReleaseError` when the bundle is not a valid release, so a
`release.json` only exists beside a bundle that passed. There is no switch to write one for a bundle whose licence
audit failed or could not be done: publishing is the step the audit protects. `build_manifest` builds the same
dictionary without writing, for looking at a bundle that is not a release (use `--out` for a preview file).

Rollback
--------
A release is identified by `release_id`. To be able to go back:

  1. Keep the previous release directory (or bucket prefix) intact when a new one is published. Never copy single
     files from a new bundle over an old one: `stale()` shows why, the files of two releases are only safe together
     when their entity-ordering digests agree.
  2. To roll back, point the data host back at the intact previous release and check it with
     `python -m dig.release validate --bundle <that directory>`: every file must still match its manifest.
  3. The app and the data must match too. An app build that expects files the older bundle lacks shows its
     "not part of this build" message for them; publish the app commit recorded in that release's `build_commit`
     if that matters.

This repository keeps no archive of old bundles. `web/public/data` is gitignored and each `make web` overwrites it.
A rollback is possible only if someone stored the earlier bundle somewhere (a dated copy of the bucket, for
example). The manifest of a lost bundle can prove what it was, and cannot bring it back.

Limits (also written into every manifest under `limits`): a hash proves that a file is the same file, and says
nothing about whether its content is scientifically right; `created` and the commit come from the machine that ran
the build and can be wrong; the licence audit has the blind spots listed in dig/web_audit.py.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from .digest import file_sha256, ordering_digest

SCHEMA_VERSION = "dig-release/1"
MANIFEST_NAME = "release.json"
DISEASES = "v4/diseases.json.gz"
REGISTRY = "v4/registry.json.gz"
BENCHMARKS = {"v3": "reports/v3/benchmark.json", "v4": "reports/v4/benchmark.json"}
SOURCE_FIELDS = ("name", "version", "license", "status", "redistribute", "commercial", "bundle", "approved")
EXAMPLES = 5
LIMITS = [
    ("A hash proves that a file is byte-for-byte the file that was released. It does not show that the content is "
    "scientifically valid."),
    ("`created`, `build_commit` and `dirty` come from the machine that built the manifest. A local clock can be wrong "
    "and a working tree can differ from the commit named."),
    ("A clean licence audit means no local-only source name, identifier, field or flag was found in the JSON files. "
    "Binary files are not inspected, and rows that carry no source name cannot be seen (see dig/web_audit.py)."),
    ("`sources` and `models` are copied from sources.yaml and the model registry as they were when the manifest was "
    "built. They are not proof that the bundle was built from those versions."),
    ("`benchmarks` identifies the committed benchmark files by hash. It does not say the bundle was built from the "
    "same data as those runs."),
    ("Only v4 files that carry `ids_digest` are checked against the disease list. A v4 file without one is listed as "
    "unchecked, not as compatible."),
    "The repository keeps no archive of earlier bundles: a manifest can identify an old release, not restore it.",
]


ROW_INDEXED = ("v4/registry.json", "v4/diseases.json", "v4/layers/", "v4/pairs/", "v4/atlas_", "v4/concordance.json")


class ReleaseError(RuntimeError):
    """The bundle is not a valid release. `problems` lists why; nothing was written."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("not a valid release:\n  - " + "\n  - ".join(self.problems))


def default_bundle() -> Path:
    return Path(__file__).resolve().parent.parent / "web" / "public" / "data"


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _load(path: Path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.name.endswith(".gz") else raw)


def _lines_digest(artifacts: list[dict]) -> str:
    lines = sorted(f"{a['path']} {a['sha256']}" for a in artifacts)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def artifacts(bundle: Path) -> list[dict]:
    """Every file under `bundle` except the manifest, sorted by path."""
    out = []
    if not bundle.is_dir():
        return out
    for p in sorted(q for q in bundle.rglob("*") if q.is_file()):
        rel = p.relative_to(bundle).as_posix()
        if rel != MANIFEST_NAME:
            out.append({"path": rel, "bytes": p.stat().st_size, "sha256": file_sha256(p)})
    return sorted(out, key=lambda a: a["path"])


def _git(repo: Path) -> dict:
    def run(*args: str) -> str | None:
        try:
            r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=10, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None
    head = run("rev-parse", "HEAD")
    if not head or not head.strip():
        return {"build_commit": "unknown", "dirty": None}
    status = run("status", "--porcelain")
    return {"build_commit": head.strip(), "dirty": None if status is None else bool(status.strip())}


def ordering(bundle: Path) -> dict:
    """The disease ordering of the bundle and what each v4 file says about it.

    Returns `entity_ordering` (or None with a reason), the v4 files that carry `ids_digest` with whether it matches,
    the JSON files under v4/ that carry none, and the files that could not be read.
    """
    v4 = bundle / "v4"
    out = {"entity_ordering": None, "reason": None, "ids_digest_files": {}, "without_ids_digest": [], "unreadable": []}
    if not v4.is_dir():
        out["reason"] = "the bundle has no v4 directory, so no file is indexed by the v4 disease order"
        return out
    digest = None
    f = bundle / DISEASES
    if not f.is_file():
        out["reason"] = f"{DISEASES} is missing, so the row order of the other v4 files cannot be identified"
    else:
        try:
            ids = _load(f)["ids"]
            if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                raise ValueError("ids is not a list of strings")
            digest = ordering_digest(ids)
            out["entity_ordering"] = {"file": DISEASES, "diseases": len(ids), "digest": digest}
        except (OSError, ValueError, EOFError, KeyError, TypeError) as e:
            out["reason"] = f"{DISEASES} could not be read as a list of ids ({type(e).__name__})"
    for p in sorted(q for q in v4.rglob("*") if q.is_file() and q.name.endswith((".json", ".json.gz"))):
        rel = p.relative_to(bundle).as_posix()
        try:
            doc = _load(p)
        except (OSError, ValueError, EOFError):
            out["unreadable"].append(rel)
            continue
        own = doc.get("ids_digest") if isinstance(doc, dict) else None
        if isinstance(own, str):
            out["ids_digest_files"][rel] = digest is not None and own == digest
        else:
            out["without_ids_digest"].append(rel)
    return out


def _sources(repo: Path) -> list[dict]:
    path = repo / "sources.yaml"
    if path.is_file():
        import yaml
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    else:
        from .config import sources
        raw = sources()
    rows = []
    for key, v in sorted(raw.items()):
        if isinstance(v, dict) and "status" in v:
            row = {"key": key}
            for f in SOURCE_FIELDS:
                x = v.get(f)
                row[f] = x if x is None or isinstance(x, (bool, int, float)) else str(x)
            rows.append(row)
    return rows


def _models() -> list[dict]:
    from .embeddings.registry import SPECS
    return [{"key": s.key, "model_id": s.model_id, "revision": s.revision, "license": s.license, "gated": s.gated,
             "outputs_shippable": s.outputs_shippable} for s in SPECS.values() if not s.synthetic]


def _licensing(bundle: Path) -> dict:
    from .web_audit import audit
    r = audit(bundle)
    if r["files_scanned"] == 0:
        status = "unverified"          # nothing was parsed: "no findings" would only mean "nothing was looked at"
    else:
        status = "clean" if r["clean"] else "not_clean"
    return {"status": status, "audit": "dig.web_audit.audit", "files_scanned": r["files_scanned"],
            "files_not_inspected": r["files_not_inspected"], "files_unreadable": r["files_unreadable"],
            "sources_checked": r["sources_checked"], "failing_findings": r["failing_findings"],
            "files_with_failing_findings": r["files_with_failing_findings"],
            # file names and kinds of finding only: the values found are never copied into the manifest
            "failing_files": r["failing_files"], "findings": r["findings"]}


def _benchmarks(repo: Path) -> dict:
    out = {}
    for key, rel in BENCHMARKS.items():
        p = repo / rel
        if not p.is_file():
            out[key] = None
            continue
        generated = None
        try:
            doc = json.loads(p.read_bytes())
            generated = doc.get("generated") if isinstance(doc, dict) else None
        except (OSError, ValueError):
            pass
        out[key] = {"file": rel, "id": file_sha256(p), "generated": generated}
    return out


def _coverage(bundle: Path) -> dict | None:
    p = bundle / REGISTRY
    if not p.is_file():
        return None
    try:
        reg = _load(p)
    except (OSError, ValueError, EOFError):
        return {"file": REGISTRY, "error": "could not be read"}
    layers = reg.get("layers") if isinstance(reg, dict) else None
    return {"file": REGISTRY, "generated": reg.get("generated"), "synthetic": reg.get("synthetic"),
            "diseases": reg.get("diseases"), "coverage": reg.get("coverage"), "participation": reg.get("participation"),
            "layers_with_data": {x["key"]: x.get("withData") for x in layers if isinstance(x, dict) and "key" in x}
            if isinstance(layers, list) else None}


def build_manifest(bundle: Path, repo: Path | None = None, now: str | None = None) -> dict:
    """Describe `bundle` as it is. Never raises for a bad bundle: `validate` says whether it is a release."""
    bundle = Path(bundle)
    repo = Path(repo) if repo is not None else _repo_root()
    arts = artifacts(bundle)
    o = ordering(bundle)
    v4 = [a for a in arts if a["path"].startswith("v4/")]
    meta = None
    if (bundle / "meta.json").is_file():
        try:
            m = json.loads((bundle / "meta.json").read_bytes())
            meta = {"built": m.get("built"), "sources": m.get("sources")} if isinstance(m, dict) else None
        except (OSError, ValueError):
            meta = None
    notes = []
    if arts and meta is None:
        notes.append("meta.json is absent or unreadable: this directory is not a complete `make web` bundle (or only "
                     "a part of one, such as the v4 files). The manifest covers the files that are here and cannot "
                     "say which files are missing.")
    if o["without_ids_digest"] and o["entity_ordering"]:
        notes.append(f"{len(o['without_ids_digest'])} JSON file(s) under v4/ carry no ids_digest, so their row order "
                     f"is not checked against {DISEASES}.")
    return {
        "schema_version": SCHEMA_VERSION,
        "release_id": _lines_digest(arts)[:16] if arts else None,
        "created": now or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        **_git(repo),
        "files": len(arts),
        "bytes": sum(a["bytes"] for a in arts),
        "artifacts": arts,
        "entity_ordering": o["entity_ordering"],
        "entity_ordering_reason": o["reason"],
        "compatible": {"intelligence_bundle_id": _lines_digest(v4)[:16] if v4 else None, "v4_files": len(v4),
                       "ids_digest_files": o["ids_digest_files"], "without_ids_digest": o["without_ids_digest"],
                       "unreadable": o["unreadable"]},
        "bundle_meta": meta,
        "notes": notes,
        "sources": _sources(repo),
        "models": _models(),
        "licensing": _licensing(bundle) if arts else
        {"status": "unverified", "audit": "dig.web_audit.audit", "files_scanned": 0, "sources_checked": []},
        "benchmarks": _benchmarks(repo),
        "coverage": _coverage(bundle),
        "limits": list(LIMITS),
    }


def validate(manifest: dict, bundle: Path, partial: bool = False) -> list[str]:
    """Problems that stop `bundle` from being the release `manifest` describes. An empty list means valid.

    A directory without meta.json is only part of a bundle (the v4 files alone, for example). It is not a release
    unless the caller says it is checking a part on purpose (`partial=True`), and then the result must be reported as
    valid for the files present, not as a release."""
    bundle = Path(bundle)
    problems: list[str] = []
    if not partial and manifest.get("bundle_meta") is None and manifest.get("artifacts"):
        problems.append("not a complete bundle: meta.json is missing, so this is a part of a build and not a release "
                        "(check a part on purpose with --partial)")
    schema = manifest.get("schema_version")
    if schema != SCHEMA_VERSION:
        problems.append(f"unknown schema version {schema!r} (this code reads {SCHEMA_VERSION!r})")
    now = artifacts(bundle)
    if not now:
        problems.append(f"an empty bundle is not a release: no files under {bundle}")
    listed = {a["path"]: a for a in manifest.get("artifacts") or [] if isinstance(a, dict) and "path" in a}
    if not listed:
        problems.append("the manifest lists no artifacts")
    have = {a["path"]: a for a in now}
    for path in sorted(set(listed) - set(have)):
        problems.append(f"missing file: {path} is in the manifest and not in the bundle")
    for path in sorted(set(have) - set(listed)):
        problems.append(f"extra file: {path} is in the bundle and not in the manifest")
    for path in sorted(set(have) & set(listed)):
        if have[path]["sha256"] != listed[path].get("sha256"):
            problems.append(f"changed file: {path} does not match the manifest's SHA-256")
    if listed and manifest.get("release_id") != _lines_digest(list(listed.values()))[:16]:
        problems.append("release_id does not match the manifest's own artifact list")

    lic = (manifest.get("licensing") or {}).get("status")
    if lic == "unverified":
        problems.append("licensing is unverified: the audit parsed no JSON file, so nothing shows the bundle is free "
                        "of local-only sources")
    elif lic != "clean":
        n = (manifest.get("licensing") or {}).get("failing_findings")
        problems.append(f"licensing is not clean ({n} failing finding(s) in the web audit): do not publish this bundle")

    o = ordering(bundle)
    recorded = (manifest.get("entity_ordering") or {}).get("digest")
    actual = (o["entity_ordering"] or {}).get("digest")
    if (bundle / "v4").is_dir() and o["entity_ordering"] is None:
        problems.append(f"v4 directory without a usable disease list: {o['reason']}")
    if recorded != actual:
        problems.append(f"entity-ordering digest mismatch: the manifest records {recorded}, {DISEASES} gives {actual}")
    for path, same in sorted(o["ids_digest_files"].items()):
        if not same:
            problems.append(f"entity-ordering digest mismatch: {path} carries an ids_digest that is not the digest "
                            f"of {DISEASES}")
    for path in o["unreadable"]:
        problems.append(f"unreadable v4 file: {path}")
    # From registry schema dig-v4/2 on, every file indexed by disease row carries the digest; one without it in such
    # a build was written by other code and its row order is unchecked. Older builds carry none: a note, not a problem.
    try:
        modern = str(_load(bundle / "v4" / "registry.json.gz").get("schema", "")).startswith("dig-v4/")
    except (OSError, ValueError, EOFError, AttributeError):
        modern = False
    if modern:
        for path in o["without_ids_digest"]:
            if path.startswith(ROW_INDEXED):
                problems.append(f"unchecked row order: {path} is indexed by disease row and carries no ids_digest")
    return problems


def write_manifest(bundle: Path, repo: Path | None = None, now: str | None = None, out: Path | None = None,
                   partial: bool = False) -> dict:
    """Build the manifest, validate it against the bundle, then write it (default `<bundle>/release.json`).

    Raises `ReleaseError` and writes nothing when validation fails. There is deliberately no way to force a
    manifest for a bundle whose licence audit failed or could not be done.
    """
    bundle = Path(bundle)
    manifest = build_manifest(bundle, repo, now)
    manifest["partial"] = bool(partial and manifest.get("bundle_meta") is None)
    problems = validate(manifest, bundle, partial)
    if problems:
        raise ReleaseError(problems)
    target = Path(out) if out is not None else bundle / MANIFEST_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    tmp.replace(target)
    return manifest


def stale(manifest_a: dict, manifest_b: dict) -> dict:
    """Can files of release A and release B be used together? This is what a client checks before it combines a
    cached file with a newly fetched one.

    `compatible` is true only when both manifests have the same schema major version and the same entity-ordering
    digest (or neither has a v4 ordering at all). `differing` lists the artifact paths that are not the same file.
    """
    def major(m: dict) -> str | None:
        s = m.get("schema_version")
        return s.split("/")[0] + "/" + s.split("/")[-1].split(".")[0] if isinstance(s, str) and "/" in s else None

    da = (manifest_a.get("entity_ordering") or {}).get("digest")
    db = (manifest_b.get("entity_ordering") or {}).get("digest")
    reasons = []
    if major(manifest_a) is None or major(manifest_a) != major(manifest_b):
        reasons.append(f"schema versions differ or are unknown: {manifest_a.get('schema_version')!r} and "
                       f"{manifest_b.get('schema_version')!r}")
    if da != db:
        reasons.append("the entity-ordering digests differ: the same row number means different diseases, so no "
                       "row-indexed file of one release may be combined with a file of the other" if da and db else
                       "one release has no entity ordering, so its row-indexed files cannot be matched to the other")
    a = {x["path"]: x["sha256"] for x in manifest_a.get("artifacts") or []}
    b = {x["path"]: x["sha256"] for x in manifest_b.get("artifacts") or []}
    changed = sorted(p for p in set(a) & set(b) if a[p] != b[p])
    ia = (manifest_a.get("compatible") or {}).get("intelligence_bundle_id")
    ib = (manifest_b.get("compatible") or {}).get("intelligence_bundle_id")
    return {"compatible": not reasons, "reasons": reasons,
            "same_release": manifest_a.get("release_id") is not None
            and manifest_a.get("release_id") == manifest_b.get("release_id"),
            "release_ids": [manifest_a.get("release_id"), manifest_b.get("release_id")],
            "ordering_digests": [da, db], "same_intelligence_bundle": ia is not None and ia == ib,
            "differing": {"changed": changed, "only_in_a": sorted(set(a) - set(b)), "only_in_b": sorted(set(b) - set(a))},
            "note": "Compatible means the row order agrees. Files listed under `differing` still hold different "
                    "content, so a client should refetch them rather than mix versions of one file."}


def _claims(edges) -> dict[tuple[str, str, str], tuple[tuple[str, ...], tuple[str, ...]]]:
    has_version = "source_version" in edges.columns
    acc: dict[tuple[str, str, str], tuple[set, set]] = {}
    for row in edges.iter_rows(named=True):
        srcs, vers = acc.setdefault((row["subject"], row["predicate"], row["object"]), (set(), set()))
        srcs.update(row.get("sources") or [])
        if has_version and row["source_version"] is not None:
            vers.add(str(row["source_version"]))
    return {k: (tuple(sorted(s)), tuple(sorted(v))) for k, (s, v) in acc.items()}


def compare_releases(old_edges, new_edges, mapping: dict[str, str] | None = None, examples: int = EXAMPLES) -> dict:
    """Classify the claims of two releases. A claim is one (subject, predicate, object); rows with the same key are
    merged (union of sources and of source versions).

      unchanged   same key, same sources and versions
      revised     same key, different sources or versions
      remapped    the old key is gone, and replacing its identifiers through `mapping` (old id -> new id) gives a
                  key the new release has. Counted once, never also as withdrawn and added. `remapped_revised`
                  counts those whose sources or versions changed too
      withdrawn   in the old release only, and not reachable through `mapping`
      added       in the new release only, and not the target of a remap

    So `unchanged + revised + remapped + withdrawn` is the number of old claims.
    """
    mapping = mapping or {}
    old, new = _claims(old_edges), _claims(new_edges)
    groups: dict[str, list] = {k: [] for k in ("added", "withdrawn", "revised", "remapped", "unchanged")}
    targets: set[tuple[str, str, str]] = set()
    remapped_revised = 0
    for key in sorted(old):
        if key in new:
            groups["unchanged" if old[key] == new[key] else "revised"].append(list(key))
            continue
        moved = (mapping.get(key[0], key[0]), key[1], mapping.get(key[2], key[2]))
        if moved != key and moved in new:
            targets.add(moved)
            changed = old[key] != new[moved]
            remapped_revised += changed
            groups["remapped"].append({"old": list(key), "new": list(moved), "revised": changed})
        else:
            groups["withdrawn"].append(list(key))
    groups["added"] = [list(k) for k in sorted(new) if k not in old and k not in targets]
    return {"old_claims": len(old), "new_claims": len(new),
            "counts": {k: len(v) for k, v in groups.items()}, "remapped_revised": remapped_revised,
            "examples": {k: v[:examples] for k, v in groups.items()},
            "note": "A difference between two releases is a change in the sources that were ingested (a new source "
                    "version, a changed filter, a renamed identifier). It is not by itself a new finding, and a "
                    "withdrawn claim is not evidence against the claim."}


def rollback_note() -> str:
    """The rollback procedure, as written in the module docstring."""
    doc = __doc__ or ""
    start = doc.index("Rollback")
    return doc[start:doc.index("Limits (also", start)].strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dig.release", description="Release manifest for the web data bundle.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("manifest", "validate"):
        p = sub.add_parser(name)
        p.add_argument("--bundle", type=Path, default=default_bundle())
        p.add_argument("--partial", action="store_true",
                       help="the directory is a part of a bundle on purpose (no meta.json): check the files present")
        if name == "manifest":
            p.add_argument("--out", type=Path, default=None,
                           help="write a preview here instead of release.json in the bundle (written even when the "
                                "bundle is not a valid release; exit code 1 then)")
    args = ap.parse_args(argv)
    bundle: Path = args.bundle
    if not bundle.is_dir() or not any(bundle.iterdir()):
        print(f"No data bundle at {bundle}. An empty bundle is not a release. Run `make web` first.", file=sys.stderr)
        return 2
    if args.cmd == "manifest":
        if args.out is None:
            try:
                m = write_manifest(bundle, partial=args.partial)
            except ReleaseError as e:
                print(f"NOT WRITTEN: {bundle} is not a valid release.")
                for line in e.problems:
                    print(f"  - {line}")
                return 1
            print(f"Wrote {bundle / MANIFEST_NAME}: release {m['release_id']}, {m['files']:,} files, "
                  f"licensing {m['licensing']['status']}")
            return 0
        m = build_manifest(bundle)
        problems = validate(m, bundle, args.partial)
        m["preview"] = {"note": "Preview written with --out. It is not a release manifest unless `problems` is empty.",
                        "problems": problems}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
        print(f"Wrote preview {args.out}: release id {m['release_id']}, {m['files']:,} files, "
              f"licensing {m['licensing']['status']}")
    else:
        mf = bundle / MANIFEST_NAME
        if mf.is_file():
            try:
                m = json.loads(mf.read_bytes())
            except ValueError:
                print(f"NOT VALID: {mf} is not JSON.")
                return 1
            print(f"Checking {bundle} against {mf} (release {m.get('release_id')})")
        else:
            print(f"No {MANIFEST_NAME} in {bundle}: checking whether the bundle as it is could be released.")
            m = build_manifest(bundle)
        problems = validate(m, bundle, args.partial)
    for line in m.get("notes") or []:
        print(f"  note: {line}")
    if problems:
        print(f"NOT VALID: {len(problems)} problem(s)")
        for line in problems:
            print(f"  - {line}")
        return 1
    if m.get("bundle_meta") is None:
        print("VALID FOR THE FILES PRESENT (a part of a bundle, not a release): every file matches, the licence audit "
              "is clean and the entity ordering agrees. Read the limits in dig/release.py.")
        return 0
    print("VALID: every file matches, the licence audit is clean and the entity ordering agrees. "
          "Read the limits in dig/release.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
