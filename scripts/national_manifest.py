"""Build or verify the national input, receipt, and output manifest.

The manifest is one JSON document with a per-file SHA-256 for every raw input,
retrieval receipt, run output, and study table used by the published national
results, grouped into named sections. The Markdown index summarises each section
with a count, byte total, and aggregate digest so a reviewer can confirm that a
local copy matches the published run before re-running anything.
"""

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

BOSTON_RUN = "data/results/boston-published"
DOMESTIC_RUN = "data/results/expansion-replay"

# (section, kind, path or glob) where kind is "tree" (all files under a path),
# "files" (explicit list), or "git" (git-tracked files matching a prefix).
SECTIONS = (
    ("code", "git", "scripts/"),
    ("raw_weather", "tree", "data/weather"),
    ("raw_market", "tree", "data/market"),
    ("raw_twc", "tree", "data/twc"),
    ("retrieval_manifests", "glob", "data/weather/stations/*/manifest.json"),
    ("retrieval_manifests", "glob", "data/weather/*.manifest.json"),
    ("retrieval_manifests", "glob", "data/weather/stations/*/cli_manifest.json"),
    ("retrieval_manifests", "tree", f"{BOSTON_RUN}/input"),
    ("retrieval_manifests", "file", "data/market/cutoff_quote_acquisition_log.jsonl"),
    ("retrieval_manifests", "file", "data/market/domestic_series_retrieval_summary.json"),
    ("boston_run_outputs", "tree", BOSTON_RUN),
    ("boston_replay_outputs", "tree", f"{BOSTON_RUN}-replay"),
    ("domestic_run_outputs", "tree", DOMESTIC_RUN),
    ("domestic_published_outputs", "tree", "data/results/expansion"),
    ("study_tables", "tree", "data/results/study-tables"),
    ("study_tables", "file", "data/results/pooled-final.json"),
    ("study_tables", "file", "data/results/contract-source-split.json"),
    ("verification_logs", "tree", "data/results/final-verification"),
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def record_count(path):
    """Return a lightweight record count for JSON and JSONL payloads."""
    if path.suffix == ".jsonl":
        with path.open() as stream:
            return sum(1 for line in stream if line.strip())
    if path.suffix == ".json":
        try:
            payload = json.loads(path.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
        if isinstance(payload, (list, dict)):
            return len(payload)
    return None


def git(root, *args):
    return subprocess.run(("git", "-C", str(root), *args), capture_output=True,
                          text=True, check=True).stdout.strip()


def section_paths(root, kind, target):
    if kind == "git":
        return [root / line for line in git(root, "ls-files", target).splitlines() if line]
    if kind == "tree":
        base = root / target
        return sorted(p for p in base.rglob("*") if p.is_file())
    if kind == "glob":
        return sorted(root.glob(target))
    if kind == "file":
        return [root / target]
    raise ValueError(f"unknown section kind {kind}")


def build(root):
    root = Path(root).resolve()
    sections = {}
    for name, kind, target in SECTIONS:
        entries = sections.setdefault(name, [])
        for path in section_paths(root, kind, target):
            if not path.is_file():
                continue
            entry = {
                "path": str(path.relative_to(root)),
                "bytes": path.stat().st_size,
                "sha256": digest(path),
            }
            records = record_count(path)
            if records is not None:
                entry["records"] = records
            if entry not in entries:
                entries.append(entry)
        entries.sort(key=lambda row: row["path"])
    try:
        commit, dirty = git(root, "rev-parse", "HEAD"), bool(git(root, "status", "--porcelain"))
    except subprocess.CalledProcessError:
        commit, dirty = None, None
    return {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": commit,
        "git_worktree_dirty": dirty,
        "sections": {name: {"files": rows, "bytes": sum(r["bytes"] for r in rows),
                            "aggregate_sha256": aggregate(rows)}
                     for name, rows in sections.items()},
        "files": [row for rows in sections.values() for row in rows],
    }


def aggregate(rows):
    hasher = hashlib.sha256()
    for row in rows:
        hasher.update(f"{row['path']}  {row['sha256']}\n".encode())
    return hasher.hexdigest()


def verify(root, manifest):
    root = Path(root).resolve()
    expected = {row["path"]: row for row in manifest["files"]}
    problems = []
    for relative, row in sorted(expected.items()):
        path = root / relative
        if not path.is_file():
            problems.append(f"missing: {relative}")
        elif path.stat().st_size != row["bytes"]:
            problems.append(f"size: {relative} {path.stat().st_size} != {row['bytes']}")
        elif digest(path) != row["sha256"]:
            problems.append(f"sha256: {relative}")
    extra = sorted(p for p in (root / "data/results/study-tables").rglob("*")
                   if p.is_file() and str(p.relative_to(root)) not in expected)
    problems.extend(f"unexpected: {p.relative_to(root)}" for p in extra)
    return problems


def write_markdown(path, manifest):
    lines = [
        "# National reproduction manifest",
        "",
        f"- Generated: {manifest['generated_utc']}",
        f"- Git commit: `{manifest['git_commit']}`"
        + (" (worktree dirty)" if manifest["git_worktree_dirty"] else " (clean worktree)"),
        f"- Per-file SHA-256 records: {len(manifest['files'])} in "
        "`data/results/national-manifest.json` (kept outside Git with the raw inputs)",
        "",
        "| Section | Files | Bytes | Aggregate SHA-256 |",
        "| --- | ---: | ---: | --- |",
    ]
    for name, section in manifest["sections"].items():
        lines.append(f"| `{name}` | {len(section['files'])} | {section['bytes']} | "
                     f"`{section['aggregate_sha256']}` |")
    lines += ["", "## Retrieval receipts", ""]
    lines += ["| File | Bytes | Records | SHA-256 |", "| --- | ---: | ---: | --- |"]
    for row in manifest["sections"]["retrieval_manifests"]["files"]:
        lines.append(f"| `{row['path']}` | {row['bytes']} | "
                     f"{row.get('records', '')} | `{row['sha256']}` |")
    lines += ["", "## Study tables and pooled estimates", ""]
    lines += ["| File | Bytes | SHA-256 |", "| --- | ---: | --- |"]
    for row in manifest["sections"]["study_tables"]["files"]:
        lines.append(f"| `{row['path']}` | {row['bytes']} | `{row['sha256']}` |")
    lines += ["", "Regenerate with `scripts/national_manifest.py build` and check a local copy",
              "with `scripts/national_manifest.py verify`.", ""]
    path.write_text("\n".join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", type=Path, default=Path.cwd())
    common.add_argument("--json", type=Path, default=Path("data/results/national-manifest.json"))
    common.add_argument("--markdown", type=Path, default=Path("milestones/national-manifest.md"))
    modes.add_parser("build", parents=[common])
    modes.add_parser("verify", parents=[common])
    args = parser.parse_args()
    json_path = args.root / args.json
    if args.mode == "build":
        manifest = build(args.root)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
        write_markdown(args.root / args.markdown, manifest)
        counts = ", ".join(f"{name}={len(row['files'])}"
                           for name, row in manifest["sections"].items())
        print(f"Wrote {json_path} ({len(manifest['files'])} files: {counts})")
    else:
        manifest = json.loads(json_path.read_text())
        problems = verify(args.root, manifest)
        if problems:
            print("\n".join(problems[:40]))
            raise SystemExit(f"Manifest verification failed: {len(problems)} problems")
        print(f"Verified {len(manifest['files'])} manifest files against {json_path}")


if __name__ == "__main__":
    main()
