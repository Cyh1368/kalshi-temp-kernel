"""Copy the frozen bundle that the national manifest covers to a stable location.

The bundle holds the archived raw inputs, the published and replay run outputs, the pooled
estimates, the study tables, and the verification logs. It is exactly the set of files listed in
`data/results/national-manifest.json`, so a reviewer can verify the copy with one command.
"""

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

TEMPLATE = """# Frozen reproduction bundle · Kalshi daily-high study

- Copied: {stamp}
- Study repository: `git@github.com:Cyh1368/kalshi-temp-kernel.git`, `main`
- Scripts scored at commit: `{commit}`
- Files: {files} · Bytes: {bytes}
- Per-file SHA-256 index: `data/results/national-manifest.json` (human index: `milestones/national-manifest.md` in the repository)

This bundle is the frozen input and output set for the published results. It is not a
replacement for the repository: the scripts, milestone reports, tables, and figures live in Git.

## Verify a copy

```bash
module load Python/3.12.3-GCCcore-13.3.0
bash scripts/setup-research.sh /tmp/kalshi-temp-kernel/research-venv
/tmp/kalshi-temp-kernel/research-venv/bin/python scripts/national_manifest.py verify --root BUNDLE_DIR
```

## Rerun the published checks from a clean checkout

```bash
git clone git@github.com:Cyh1368/kalshi-temp-kernel.git checkout && cd checkout
cp -r BUNDLE_DIR/data ./data
module load Python/3.12.3-GCCcore-13.3.0
PYTHON_BIN=/tmp/kalshi-temp-kernel/research-venv/bin/python bash scripts/verify_all.sh
```

`verify_all.sh` re-runs the timestamp, settlement-partition, quote-freshness, probability-sum,
and paired-key audits on every published and replay run, compares each replay to its published
run at 1e-10 absolute tolerance, and re-hashes the bundle.

## Contents

{sections}
"""


def copy_file(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and destination.stat().st_size == source.stat().st_size:
        return False
    shutil.copy2(source, destination)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="study checkout")
    parser.add_argument("--manifest", type=Path,
                        default=Path("data/results/national-manifest.json"))
    parser.add_argument("--output", required=True, type=Path, help="bundle directory")
    args = parser.parse_args()
    root, output = args.root.resolve(), args.output.resolve()
    manifest = json.loads((root / args.manifest).read_text())
    copied = 0
    for row in manifest["files"]:
        source = root / row["path"]
        if not source.is_file():
            raise SystemExit(f"missing from this checkout: {row['path']}")
        copied += copy_file(source, output / row["path"])
    shutil.copy2(root / args.manifest, output / args.manifest)
    sections = "\n".join(
        f"- `{name}`: {section['files']} files, {section['bytes']} bytes"
        for name, section in manifest["sections"].items())
    (output / "BUNDLE.md").write_text(TEMPLATE.format(
        stamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        commit=manifest["git_commit"], files=len(manifest["files"]),
        bytes=sum(row["bytes"] for row in manifest["files"]), sections=sections))
    print(f"Copied {copied} new files into {output} "
          f"({len(manifest['files'])} manifest files total)")


if __name__ == "__main__":
    main()
