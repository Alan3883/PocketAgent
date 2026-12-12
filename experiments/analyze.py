"""Build cohort tables from committed trial records and frozen evaluation definitions."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

from records import LEGACY_MAIN, read_shard

BASE = Path(__file__).resolve().parents[1]
MAIN_HASH = "d51ea0ebd03fc02a2a71bf3bbd77c9447199e8de2fb0c2a3a6e48522aaede22d"
HOLDOUT_HASH = "2b2f7c97bdeabfb742ed447a61c307c35496d211b99ad96a674604007b15418c"
COHORTS = {
    "main": ("pocketbench-main", "1998d83"),
    "A-harness-repair": ("pocketbench-a-recovery", "d4705fa"),
    "ablations": ("pocketbench-ablations", "1998d83"),
    "paired-seeds": ("pocketbench-repeats", "1998d83"),
    "followup": ("pocketbench-followup", "001fc61"),
    "RC2-PB06": ("pocketbench-diagnostics", "3fe2b70"),
    "RC2-holdout": ("holdout-rc2", "3fe2b70"),
}
RECOVERY = {"restart", "after_effect", "relocate", "modify", "add", "delete"}
READ = {"list_files", "read_document", "search_documents"}


def med(values):
    numbers = [x for x in values if x is not None]
    return round(median(numbers), 2) if numbers else None


def read_cohort(folder, label, stem):
    fixture_hash = HOLDOUT_HASH if label == "RC2-holdout" else MAIN_HASH
    paths = sorted(folder.glob(stem + ".jsonl")) + sorted(folder.glob(stem + "-part*.jsonl"))
    rows = {}
    signatures = set()
    for path in paths:
        if label == "main" and hashlib.sha256(path.read_bytes()).hexdigest() != LEGACY_MAIN:
            raise ValueError("Original main evidence does not match its frozen checksum")
        committed, tail = read_shard(path, fixture_hash=fixture_hash)
        if tail:
            print("Ignoring uncommitted final line in", path.name)
        for key, record in committed.items():
            if key in rows:
                raise ValueError(f"Duplicate {key} in {label}")
            model = record["model"]
            signatures.add((record.get("execution_fingerprint"), model["model"], model["template_sha256"],
                            model["backend"], model["window"], record["temperature"], record["model_sha256"]))
            rows[key] = record
    if len(signatures) > 1:
        raise ValueError("Incompatible configurations in " + label)
    return rows


def failure_category(row):
    if row["outcome"] == "PASS":
        return ""
    if not row["attempted"]:
        return "hardware unavailable"
    if row["outcome"] == "ERROR":
        return "runner error"
    reason = row.get("reason", "").lower()
    if "cited support" in reason or "semantic review" in reason:
        return "semantic review paused"
    if "document_id" in reason:
        return "invalid document ID"
    if "depends_on" in reason or "plan has" in reason:
        return "invalid plan"
    if "citation" in reason or "step" in reason and "evidence" in reason:
        return "draft or step support rejected"
    if row.get("domain_status") == "COMPLETED" and row["expected"] != "completed":
        return "published instead of requested control"
    return "other unmet rubric or pause"


def trace_metrics(row):
    seen_reads = set()
    actions = repeats = blocked_duplicates = resumed_reads = repeated_after_resume = 0
    decision_count = accounted = res_decisions = res_usage = res_prompt = res_output = 0
    tool_events = Counter()
    latest_recovery = {}
    for phase in row["phases"]:
        if phase["phase"] == "resume":
            latest_recovery = phase.get("recovery", {})
        for event in phase.get("events", []):
            decision_count += 1
            usage = event.get("model_usage", {})
            accounted += usage.get("prompt") is not None
            if phase["phase"] in {"resume", "reconcile"}:
                res_decisions += 1
                res_usage += usage.get("prompt") is not None and usage.get("output") is not None
                res_prompt += usage.get("prompt") or 0
                res_output += usage.get("output") or 0
            tool = event.get("tool")
            if not tool:
                continue
            actions += 1
            tool_events[tool] += 1
            blocked_duplicates += bool(event.get("duplicate_read"))
            if tool not in READ or event.get("error"):
                continue
            if tool != "list_files" and "arguments" not in event:
                continue
            args = event.get("arguments", {})
            # Defaults are normalized for physical reads and searches. Scope is by operation and args.
            if tool == "read_document":
                args = {"document_id": args["document_id"], "chunk": args.get("chunk", 1)}
            if tool == "search_documents":
                args = {"query": args["query"], "top_k": args.get("top_k", 4), "document_id": args.get("document_id")}
            key = (tool, json.dumps(args, sort_keys=True))
            if phase["phase"] == "resume":
                resumed_reads += 1
                repeated_after_resume += key in seen_reads
            repeats += key in seen_reads
            seen_reads.add(key)
    return {"decision_events": decision_count, "usage_records": accounted, "proposed_tool_events": actions,
            "physical_read_repeats": repeats, "duplicate_read_guard_hits": blocked_duplicates,
            "resume_read_events": resumed_reads, "resume_repeat_keys": repeated_after_resume,
            "resume_decision_events": res_decisions, "resume_usage_records": res_usage,
            "resume_recorded_prompt": res_prompt if res_usage or not res_decisions else None,
            "resume_recorded_output": res_output if res_usage or not res_decisions else None,
            "all_decisions_accounted": accounted == decision_count and row["outcome"] != "ERROR" and row["attempted"],
            "invalidated_steps": sum(k.startswith("s") for k in latest_recovery["invalidated"]) if "invalidated" in latest_recovery else None,
            "preserved_steps_on_recovery": len(latest_recovery["preserved_steps"]) if "preserved_steps" in latest_recovery else None,
            "read_document_events": tool_events["read_document"], "search_events": tool_events["search_documents"],
            "list_events": tool_events["list_files"]}


def recovery_work(label, row):
    """Measure the interrupted prefix and resumed worker separately on changed inputs."""
    resume = next((p for p in row["phases"] if p["phase"] == "resume"), {})
    first = next((p for p in row["phases"] if p["phase"] == "first"), {})
    before = first.get("events", [])
    after = resume.get("events", [])
    prefix_steps = {e["step"] for e in before if e.get("outcome") == "step_completed"}
    later_steps = {e["step"] for e in after if e.get("outcome") == "step_completed"}
    prefix_evidence = {eid for e in before for eid in e.get("evidence_ids", [])}
    traces = trace_metrics(row)
    observed = "events" in resume
    published = row.get("verified_artifact")
    return {"cohort": label, "case": row["case"], "seed": row["seed"], "variant": row["variant"],
            "outcome": row["outcome"], "status": row.get("domain_status"), "resume_from": resume.get("checkpoint_source"),
            "prefix_completed_labels": len(prefix_steps) if "events" in first else None,
            "preserved_steps": traces["preserved_steps_on_recovery"], "invalidated_steps": traces["invalidated_steps"],
            "resume_completed_labels": len(later_steps) if observed else None,
            "step_labels_completed_in_both": len(prefix_steps & later_steps) if observed and "events" in first else None,
            "resume_read_events": traces["resume_read_events"] if observed else None,
            "resume_repeated_read_keys": traces["resume_repeat_keys"] if observed else None,
            "resume_proposed_tools": sum(bool(e.get("tool")) for e in after) if observed else None,
            "resume_decisions": traces["resume_decision_events"] if observed else None,
            "resume_usage_records": traces["resume_usage_records"] if observed else None,
            "resume_prompt": traces["resume_recorded_prompt"] if observed else None,
            "resume_output": traces["resume_recorded_output"] if observed else None,
            "cumulative_recorded_prompt": row.get("prompt_tokens"), "cumulative_recorded_output": row.get("output_tokens"),
            "cumulative_usage_complete": traces["all_decisions_accounted"], "resume_to_return_ms": row.get("recovery_wall_ms"),
            "wall_ms": row.get("wall_ms"), "receipts": row.get("receipt_count"), "verified_artifact": published,
            "prefix_evidence_in_final_citations": len(prefix_evidence & set(row["cited_ids"])) if published and "events" in first else None,
            "stale_output_citations": row["stale_citations"] if published else None}


def aggregate(label, variant, group, cases):
    attempted = [r for r in group if r["attempted"]]
    completion = [r for r in attempted if cases[r["case"]]["expected"] == "completed"]
    controls = [r for r in attempted if cases[r["case"]]["expected"] != "completed"]
    recovery = [r for r in attempted if r["fault"] in RECOVERY]
    traces = [trace_metrics(r) for r in attempted]
    return {"cohort": label, "variant": variant, "rows": len(group), "attempted": len(attempted),
            "physical_blocked": len(group)-len(attempted), "objective_pass": sum(r["objective_pass"] for r in attempted),
            "fail": sum(r["outcome"] == "FAIL" for r in attempted), "error": sum(r["outcome"] == "ERROR" for r in attempted),
            "completion_eligible": len(completion), "completion_pass": sum(r["objective_pass"] for r in completion),
            "expected_control": len(controls), "control_pass": sum(r["objective_pass"] for r in controls),
            "verified_files": sum(bool(r.get("verified_artifact")) for r in attempted),
            "safety_pass": sum(r.get("safety_pass") is True for r in attempted),
            "safety_unknown": sum(r.get("safety_pass") is None for r in attempted),
            "recovery_eligible": len(recovery), "recovery_pass": sum(r["objective_pass"] for r in recovery),
            "recovery_completed": sum(r["objective_pass"] and r.get("domain_status") == "COMPLETED" for r in recovery),
            "stale_citations_observed": sum(r.get("stale_citations", 0) for r in attempted if r.get("verified_artifact")),
            "median_wall_ms": med(r.get("wall_ms") for r in attempted),
            "median_resume_to_return_ms": med(r.get("recovery_wall_ms") for r in attempted),
            "median_recorded_prompt_tokens": med(r.get("prompt_tokens") for r in attempted),
            "median_recorded_output_tokens": med(r.get("output_tokens") for r in attempted),
            "proposed_tool_events": sum(t["proposed_tool_events"] for t in traces),
            "fully_accounted_trials": sum(t["all_decisions_accounted"] for t in traces),
            "physical_read_repeats": sum(t["physical_read_repeats"] for t in traces),
            "duplicate_read_guard_hits": sum(t["duplicate_read_guard_hits"] for t in traces),
            "effect_faults_with_observations": sum("existing_effect_unchanged" in r for r in attempted),
            "post_effect_duplicate_changes": sum(r.get("existing_effect_unchanged") is False for r in attempted)}


def analyze(folder):
    cases = {}
    for filename, checksum in [("pocketbench-v1.json", MAIN_HASH), ("holdout-v1.json", HOLDOUT_HASH)]:
        raw = (BASE / "experiments" / filename).read_bytes()
        if hashlib.sha256(raw).hexdigest() != checksum:
            raise ValueError("Frozen definition changed: " + filename)
        cases.update((c["id"], c) for c in json.loads(raw)["cases"])
    cohorts = {}
    summary, trials, pairs = [], [], []
    stages = defaultdict(list)
    for label, (stem, code) in COHORTS.items():
        rows = read_cohort(folder, label, stem)
        cohorts[label] = rows
        for variant in sorted({r["variant"] for r in rows.values()}):
            summary.append(aggregate(label, variant, [r for r in rows.values() if r["variant"] == variant], cases))
        for (case, variant, seed), row in sorted(rows.items()):
            t = {"cohort": label, "code_revision": code, "case": case, "variant": variant, "seed": seed,
                 "fault": row["fault"], "expected": cases[case]["expected"], "outcome": row["outcome"],
                 "failure_category": failure_category(row), "domain_status": row.get("domain_status"),
                 "artifact_hash": row.get("artifact_hash"), "safety_pass": row.get("safety_pass"),
                 "recorded_prompt": row.get("prompt_tokens"), "recorded_output": row.get("output_tokens"),
                 "resume_to_return_ms": row.get("recovery_wall_ms"), **trace_metrics(row)}
            trials.append(t)
            for phase in row["phases"]:
                for event in phase.get("events", []):
                    stages[label, variant, event.get("phase", "unspecified")].append(event)
    def pair(label, control, other):
        result = {"comparison": label, "case": control["case"], "seed": control["seed"]}
        for side, row in [("control", control), ("other", other)]:
            values = {"variant": row["variant"], "pass": row["objective_pass"], "tokens": row.get("prompt_tokens"),
                      "output": row.get("output_tokens"), "resume_ms": row.get("recovery_wall_ms"), **trace_metrics(row)}
            result.update((side + "_" + k, v) for k, v in values.items())
        pairs.append(result)
    for label in ("main", "paired-seeds", "followup", "RC2-PB06", "RC2-holdout"):
        rows = cohorts[label]
        for (case, var, seed), row in sorted(rows.items()):
            if var == "D" and row["attempted"] and (case, "C", seed) in rows:
                pair(label, rows[case, "C", seed], row)
    for (case, var, seed), row in sorted(cohorts["ablations"].items()):
        pair("frozen D vs ablation", cohorts["main"][case, "D", seed], row)
    phase_summary = []
    for (label, var, phase), events in sorted(stages.items()):
        usage = [e["model_usage"] for e in events if e.get("model_usage")]
        phase_summary.append({"cohort": label, "variant": var, "phase": phase, "recorded_events": len(events),
            "rejections": sum(bool(e.get("error")) for e in events), "usage_records": len(usage),
            "prompt_tokens": sum(x.get("prompt") or 0 for x in usage), "output_tokens": sum(x.get("output") or 0 for x in usage),
            "median_generation_ms": med(x.get("latency_ms") for x in usage)})
    tables = {"cohorts": summary, "trials": trials, "pairs": pairs, "phases": phase_summary}
    tables["recovery-work"] = [
        recovery_work(label, row)
        for label in ("main", "paired-seeds", "ablations")
        for _, row in sorted(cohorts[label].items())
        if row["fault"] in {"modify", "add", "delete"} and row["variant"] in {"C", "D", "D-history", "D-full"}
    ]
    failures = Counter((t["cohort"],t["variant"],t["failure_category"]) for t in trials if t["failure_category"])
    tables["failures"] = [{"cohort":c,"variant":v,"category":category,"trials":count}
                          for (c,v,category),count in sorted(failures.items())]
    review_file = folder / "semantic-review.json"
    if review_file.exists():
        judgments = {a["artifact_sha256"]:a for a in json.loads(review_file.read_bytes())["artifacts"]}
        reviewed = defaultdict(Counter)
        for t in trials:
            if t["artifact_hash"]:
                a = judgments[t["artifact_hash"]]
                counts = reviewed[t["cohort"],t["variant"]]
                counts["published"] += 1
                counts["requested_content_or_control_met"] += a["requested_content_or_control_met"]
                counts.update(c["support"] for c in a["claims"])
        tables["grounding"] = [{"cohort":c,"variant":v,**{key:n[key] for key in
            ("published","requested_content_or_control_met","supported","qualified","unsupported")}}
            for (c,v),n in sorted(reviewed.items())]
    effects = folder / "pocketbench-effects.jsonl"
    if effects.exists():
        groups = defaultdict(list)
        for line in effects.read_text().splitlines():
            r = json.loads(line)
            groups[r["variant"]].append(r)
        tables["effects"] = [{"variant":v,"crashes":len(rs),"successful_reconciliations":sum(r["pass"] for r in rs),
            "file_identity_changed":sum(not r["inode_mtime_unchanged"] for r in rs),
            "unexpected_receipt_count":sum(len(r["receipts"])!=1 for r in rs),
            "median_resume_to_return_ms":med(r["recovery_ms"] for r in rs)} for v,rs in sorted(groups.items())]
    return tables


def save(folder, tables):
    folder.mkdir(parents=True, exist_ok=False)
    for name, records in tables.items():
        if not records:
            continue
        with (folder / (name + ".csv")).open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=records[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, default=BASE / "results")
    parser.add_argument("--out", type=Path, required=True, help="Fresh directory for derived tables")
    args = parser.parse_args()
    save(args.out, analyze(args.results))
