"""Verify or generate the release inventory from immutable raw records; no inference."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
MAIN = "pocketbench-v1"
HOLD = "holdout-v1"
# (group, runtime/source attribution, harness/first preserved source, model setting, data, scoring, seeds)
ENTRIES = {
    "pocketbench-main.jsonl": ("original", "1998d83", "1998d83", "generation", MAIN, "pocketbench.score at 1998d83", [7]),
    "pocketbench-a-recovery.jsonl": ("runner correction", "1998d83 plus A-only interrupted scratch handoff recorded in d4705fa", "d4705fa", "generation", MAIN, "original mechanical rubric; four original ERROR keys", [7]),
    "pocketbench-ablations.jsonl": ("paired model ablations", "1998d83", "1998d83", "generation", MAIN, "original mechanical rubric; controls in main", [7]),
    "pocketbench-repeats.jsonl": ("paired model seeds", "1998d83", "1998d83", "generation", MAIN, "original mechanical rubric", [19,43]),
    "pocketbench-effects.jsonl": ("paired file effects", "1998d83", "d4705fa", "one real preparation, then six no-generation crash arms", MAIN, "PB11 bytes/inode/mtime/exit/receipt", [7]),
    "step-pair-rc2.jsonl": ("paired recovery mechanism", "3fe2b70", "42a3c81", None, MAIN, "archive two-step copied prefix; current content, identical hashes, zero stale refs and one receipt", []),
    "pocketbench-followup-part1.jsonl": ("known-case grammar regression", "001fc61", "001fc61", "generation", MAIN, "pocketbench.score; PB04 initial shard", [7]),
    "pocketbench-followup.jsonl": ("known-case grammar regression", "001fc61", "001fc61", "generation", MAIN, "pocketbench.score; reuse part1, ten additional keys", [7]),
    "pocketbench-diagnostics.jsonl": ("known-case scope regression", "3fe2b70", "3fe2b70", "generation", MAIN, "pocketbench.score; PB06 only", [7]),
    "holdout-rc2.jsonl": ("independent first-pass holdout", "3fe2b70", "3fe2b70", "generation", HOLD, "pocketbench.score; f8ec8ab preregistration", [7]),
    "capabilities-b13023.jsonl": ("single-turn development probes", "original working tree captured in bbbfddc", "bbbfddc", "generation", "30 development probes", "cases(): tool, step_id and expected arguments", [7]),
    "capabilities-repaired.jsonl": ("single-turn development probes", "intermediate prompt before d79bc0a; exact working-tree revision unavailable", "d79bc0a", "generation", "30 development probes", "same capability rubric; initial guidance repair", [7]),
    "capabilities-guided.jsonl": ("single-turn development probes", "d79bc0a guided prompt", "d79bc0a", "generation", "30 development probes", "same capability rubric; guided repair", [7]),
    "retrieval-v1.jsonl": ("retrieval", "1998d83 retrieval path", "5ae507c", None, MAIN, "macro precision/recall on positive gold chunk locators", []),
    "citations-rc1.jsonl": ("semantic controls", "4ed3e0a", "4ed3e0a", "generation", "citation_probe.CASES, frozen at 4ed3e0a", "supported versus predefined expected boolean", [7]),
    "citations-rc2-replay.jsonl": ("semantic controls", "3fe2b70", "3fe2b70", None, "citations-rc1.jsonl", "guard applied to identical saved model verdicts", []),
    "reformulation-rc1.jsonl": ("tool regression", "4ed3e0a", "4ed3e0a", "generation", "risk", "empty search, new query with hits, read a returned ID", [7]),
    "offline-mac-a.json": ("offline development demo", "pre-commit runtime captured in bbbfddc", "bbbfddc", "generation", "risk", "CLI terminal state, exact receipt if published", [7]),
    "offline-mac-b.json": ("offline development demo", "pre-commit runtime captured in bbbfddc", "bbbfddc", "generation", "risk", "two requirements, CLI terminal state and receipt", [7]),
    "offline-mac-rc2.json": ("offline RC rehearsal", "3fe2b70", "3fe2b70", "generation", "risk", "two requirements, max two declared repairs, exact end state", [7]),
    "presentation-mac-rc2.json": ("offline presentation", "3fe2b70", "42a3c81", "generation", MAIN, "PB06 garden via public CLI, paused/moved/resumed, simulated approval", [7]),
    "live-citation-v1.json": ("owner task history", "historic live task, captured by d79bc0a", "d79bc0a", "generation", "risk", "preserved original local citation failure", [7]),
    "live-citation-v3-review.json": ("owner task history", "review revisions d79bc0a through 0032629", "0032629", "generation", "risk", "two isolated findings and contract coverage after restricted grant", [7]),
    "owner-publication-v3.json": ("owner publication", "1998d83 evidence snapshot", "1998d83", None, "risk", "exact authorized v3 bytes/intent/receipt/source identity; no new inference", []),
    "launcher-mac-rc2.json": ("lifecycle", "launcher 5ae507c on RC2", "42a3c81", "model loaded, no generation", "launcher", "real owned PID, readiness, graceful exit and port release", []),
    "semantic-review.json": ("independent engineering adjudication", "artifact-by-artifact; see occurrences", "42a3c81", None, "published artifact hashes from measured cohorts", "unblinded Codex reading of frozen sources; not Qwen/human grading", []),
    "verification-rc2.json": ("final candidate verification", "bfaa2d8; unchanged production 3fe2b70", "bfaa2d8", None, "temporary pytest fixtures", "test assertions, exact exit and warning counts", []),
    "offline-setup-rc2.json": ("final candidate verification", "bfaa2d8; unchanged production 3fe2b70", "bfaa2d8", None, "fresh temporary venv and staged local GGUF", "offline locked install, doctor, GGUF hash, FTS5 and exclusive creation", []),
    "windows-assets-rc2.json": ("portable deployment preparation", "scripts/local_server.py at bfaa2d8", "bfaa2d8", None, "pinned b13023 Windows x64 CPU archive", "Mac static ZIP CRC, extracted PE machine and digest; no Windows execution", []),
}


def sha(content):
    return hashlib.sha256(content).hexdigest()


def build():
    files = []
    found = {p.name for p in RESULTS.iterdir() if p.suffix in {".json", ".jsonl"} and p.name != "experiment-manifest.json"}
    if found != set(ENTRIES):
        raise ValueError(f"Update the raw evidence inventory: {sorted(found.symmetric_difference(ENTRIES))}")
    for name, (group, code, harness, model, data, rubric, seeds) in ENTRIES.items():
        raw = (RESULTS / name).read_bytes()
        rows = [json.loads(line) for line in raw.splitlines()] if name.endswith(".jsonl") else [json.loads(raw)]
        item = {"file": "results/" + name, "group": group, "sha256": sha(raw), "records": len(rows),
                "runtime_or_best_available_attribution": code, "harness_or_snapshot_revision": harness,
                "model_profile": "qwen" if model else None, "model_activity": model,
                "execution_environment": "mac-apfs", "seeds": seeds, "dataset": data, "scoring": rubric}
        fingerprints = sorted({r["execution_fingerprint"] for r in rows if r.get("execution_fingerprint")})
        if fingerprints:
            item["recorded_fingerprints"] = fingerprints
        files.append(item)
    setup = json.loads((RESULTS / "offline-setup-rc2.json").read_bytes())["doctor"]
    return {"schema": 1, "candidate": "1.1.0rc2", "frozen_production": "3fe2b70",
            "environment": {"mac-apfs": {"system": setup["platform"], "version": setup["platform_release"],
                "arch": setup["architecture"], "cpu": "Apple M4 Pro, 12 cores", "ram_gib": 48,
                "filesystem": "internal APFS", "python": setup["python"], "sqlite": setup["sqlite"],
                "packages": setup["packages"]}},
            "model": {"qwen": {"file": setup["model_file"], "quantization": "Q4_K_M", "runtime": "llama.cpp b13023-7258196bf; Metal",
                "template_sha256": "a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715",
                "temperature": 0, "context": 8192, "output_reserve": 1536, "margin": 256, "slots": 1,
                "thinking": False, "serving": "local numeric loopback. Benchmark timings use a warm model."}},
            "datasets": {k:sha((ROOT / "experiments" / (k+".json")).read_bytes()) for k in (MAIN,HOLD)},
            "risk_sources": {p.name:sha(p.read_bytes()) for p in sorted((ROOT/"data/fixtures/risk").iterdir()) if p.is_file()},
            "notes": "Recorded provenance distinguishes exact code/fingerprints from first retained snapshots. Before the first commit the precise transient source tree was not captured. Seeds are sampling seeds only for generation. Checksums certify archived bytes, not semantic truth.",
            "files": files}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--out",type=Path)
    target.add_argument("--check",type=Path)
    args = p.parse_args()
    record = build()
    if args.check:
        if json.loads(args.check.read_bytes()) != record:
            raise SystemExit("Evidence differs from its saved manifest")
        print(f"Verified {len(record['files'])} evidence files")
    else:
        with args.out.open("x",encoding="utf-8") as stream:
            json.dump(record,stream,indent=2)
            stream.write("\n")
