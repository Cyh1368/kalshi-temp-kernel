"""Check a rerun's research outputs and build a reproducible file manifest."""

import argparse
import hashlib
import json
import math
from pathlib import Path


def equal(left, right, label="root", atol=1e-10):
    if isinstance(left, float) and isinstance(right, (int, float)):
        if math.isclose(left, right, rel_tol=0, abs_tol=atol):
            return
    elif isinstance(left, dict) and isinstance(right, dict):
        if left.keys() == right.keys():
            for key in left:
                equal(left[key], right[key], f"{label}.{key}", atol)
            return
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) == len(right):
            for i, (a, b) in enumerate(zip(left, right)):
                equal(a, b, f"{label}[{i}]", atol)
            return
    elif left == right:
        return
    raise ValueError(f"Output mismatch at {label}: {left!r} != {right!r}")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest(paths):
    yield "| File | Bytes | SHA-256 |"
    yield "| --- | ---: | --- |"
    for path in paths:
        yield f"| `{path}` | {path.stat().st_size} | `{digest(path)}` |"


def compare(left, right, tolerance):
    for file in sorted(left.rglob("*")):
        if file.suffix not in (".json", ".jsonl"):
            continue
        relative = file.relative_to(left)
        other = right / relative
        if file.suffix == ".json":
            equal(json.loads(file.read_text()), json.loads(other.read_text()),
                  str(relative), tolerance)
        else:
            with file.open() as a, other.open() as b:
                for i, (x, y) in enumerate(zip(a, b, strict=True), 1):
                    equal(json.loads(x), json.loads(y), f"{relative}:{i}", tolerance)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    files = modes.add_parser("manifest")
    files.add_argument("file", nargs="+", type=Path)
    rerun = modes.add_parser("compare")
    rerun.add_argument("original", type=Path)
    rerun.add_argument("rerun", type=Path)
    rerun.add_argument("--atol", type=float, default=1e-10)
    args = parser.parse_args()
    if args.mode == "manifest":
        print("\n".join(manifest(args.file)))
    else:
        compare(args.original, args.rerun, args.atol)
        print(f"Reproduced JSON and JSONL outputs within {args.atol:g} absolute tolerance")


if __name__ == "__main__":
    main()
