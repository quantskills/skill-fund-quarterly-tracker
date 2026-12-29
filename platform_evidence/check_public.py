"""Offline checks against the version tag, local QuantStudio receipts and public summaries."""

import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "platform_evidence"
TAG = "v1.1.0"
EXAMPLES = ROOT / "examples"
RUNS = {"verify": "sample_out", "buy": "buy", "risk": "risk"}


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def rows(name):
    with (EXAMPLES / "sample_out" / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def same(x, y):
    check(math.isclose(float(x), float(y), abs_tol=1e-9, rel_tol=1e-8), (x, y))


def receipts():
    manifest = {}
    versions = set()
    count = 0
    for name, folder in RUNS.items():
        path = EVIDENCE / "quantstudio" / name
        rec = json.loads((path / "receipt.json").read_bytes())
        check(
            rec["ok"] and rec["execution"]["exitCode"] == 0 and rec["prompt"]["status"] == "ready", name
        )
        check(rec["installed"]["assetId"] == "skill-fund-quarterly-tracker", name)
        text = (path / "session-excerpt.jsonl").read_bytes()
        check(sha(text) == rec["stored"]["excerpt_sha256"], name)
        session, binding = map(json.loads, text.splitlines())
        check(
            session["id"] == rec["session"]["sessionId"]
            and binding["data"] == rec["session"]["binding"],
            name,
        )
        check(binding["data"]["treeDigest"] == rec["installed"]["treeDigest"], name)
        versions.add(rec["installed"]["commit"])
        if not manifest:
            manifest = rec["source_sha256"]
        check(rec["source_sha256"] == manifest, name)
        hashes = rec["output_sha256"]
        check(
            {x["file"]: x["sha256"] for x in rec["web"]["results"] if x["httpStatus"] == 200} == hashes,
            name,
        )
        examples = [p for p in (EXAMPLES / folder).iterdir() if p.is_file()]
        check(len(examples) == (11 if name == "verify" else 3), folder)
        for p in examples:
            check(hashes[p.name] == sha(p.read_bytes()), p.name)
            count += 1
    check(len(versions) == 1, "multiple local versions")
    check(set(git("ls-tree", "-r", "--name-only", TAG).decode().splitlines()) == set(manifest), TAG)
    for path, digest in manifest.items():
        check(sha(git("show", f"{TAG}:{path}")) == digest, path)
        if path not in {"README.md", "README.en.md"}:
            check(sha((ROOT / path).read_bytes()) == digest, path)
    print(f"Verified {len(manifest)} tagged files, {len(RUNS)} sessions and {count} public outputs.")


def summaries():
    books = {}
    for row in rows("windows"):
        if row["segment"] != "oos" or row["cost"] != "base":
            continue
        for k in ("300", "500"):
            same(row["excess" + k], float(row["net"]) - float(row["csi" + k]))
        books[row["book"], row["window"]] = row
    check(len(books) == 12, "windows")
    a = books["A", "20"]
    same(books["P", "20"]["net"], a["net"])
    check(a["veto"] == "0" and a["signals"] == "100", "original nominations")
    for r in rows("decisions"):
        same(r["delta"], float(r["net"]) - float(a["net"]))
        g = [z for z in rows("decision_quarters") if z["scenario"] == r["scenario"]]
        check(len(g) == 10 and sum(float(z["diff"]) > 1e-12 for z in g) == int(r["wins"]), r["scenario"])
        if r["scenario"].startswith("skip"):
            same(
                r["selection"],
                statistics.mean(
                    float(z["net"]) - float(z["base"]) * (1 - int(z["skipped"]) / 10) for z in g
                ),
            )
    for r in rows("delay_compare"):
        same(r["net"], float(r["delayed"]) - float(r["original"]))
    for r in rows("exit_summary"):
        same(a["net"], r["original"])
        same(r["delta"], float(r["early"]) - float(r["original"]))
        same(r["mdd_delta"], float(r["early_mdd"]) - float(r["original_mdd"]))
    groups = {(r["horizon"], r["group"]): r for r in rows("research_groups")}
    for r in rows("research_spreads"):
        left, right = [groups[r["horizon"], r[k]] for k in ["left", "right"]]
        if left["periods"] == right["periods"] == r["periods"]:
            same(r["excess500"], float(left["excess500"]) - float(right["excess500"]))
    print("Verified benchmark spreads, quarterly comparisons, waiting and early exit arithmetic.")


if __name__ == "__main__":
    receipts()
    summaries()
