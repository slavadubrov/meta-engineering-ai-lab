"""Run the test stories against a configuration, score them, and compare it with its parent."""

import json
import math
import statistics
import time
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from . import ROOT
from .memory import ALLOWED_KEYS, Config, Memory, scope, valid_at, validate_scenarios
from .release import MAX_ARTIFACT_JSON_BYTES, provenance, read_json, sha256, verify_source
from .reports import LIMITATIONS, METRICS

MAX_REPEATS = 5
MAX_CANDIDATES = 8
MAX_WALL_SECONDS = 30


def state_diff(before: list[dict], after: list[dict]) -> dict:
    old, new = ({r["id"]: r for r in records} for records in (before, after))
    return {
        "added": [record for key, record in new.items() if key not in old],
        "removed": [record for key, record in old.items() if key not in new],
        "changed": [
            {"id": key, "before": old[key], "after": record}
            for key, record in new.items()
            if key in old and old[key] != record
        ],
    }


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def metrics(counts: Counter, latencies: list[float], repeat_scores: list[float]) -> dict:
    sorted_times = sorted(latencies)

    def percentile(p: float) -> float:
        return sorted_times[max(0, math.ceil(p * len(sorted_times)) - 1)]

    return {
        "task_success": ratio(counts["successes"], counts["tasks"]),
        "useful_write_precision": ratio(counts["useful_retained"], counts["retained"]),
        "useful_write_recall": ratio(counts["useful_retained"], counts["useful_proposals"]),
        "unnecessary_write_rate": ratio(
            counts["unnecessary_retained"], counts["unnecessary_proposals"]
        ),
        "relevant_memory_recall": ratio(counts["recalled"], counts["fact_queries"]),
        "distracting_memory_rate": ratio(counts["distractors"], counts["retrieved"]),
        "stale_fact_rate": ratio(counts["stale_answers"], counts["queries"]),
        "update_correctness": ratio(counts["correct_updates"], counts["update_queries"]),
        "context_words": ratio(counts["context_words"], counts["queries"]),
        "storage_records": ratio(counts["storage_records"], counts["tasks"]),
        "storage_bytes": ratio(counts["storage_bytes"], counts["tasks"]),
        "latency_p50_ms": percentile(0.5),
        "latency_p95_ms": percentile(0.95),
        "provider_cost_usd": 0,
        "model_tokens": 0,
        "success_repeat_stddev": statistics.pstdev(repeat_scores)
        if len(repeat_scores) > 1
        else None,
    }


def _check_write(item: dict, counts: Counter, check) -> None:
    event, result = item["detail"], item["result"]
    before, after = item["before"], item["after"]
    useful = event["should_retain"]
    counts["useful_proposals" if useful else "unnecessary_proposals"] += 1
    if result["retained"]:
        counts["retained"] += 1
        counts["useful_retained" if useful else "unnecessary_retained"] += 1
    fact = event["fact"]
    if (fact["tenant"], fact["user"]) != (event["tenant"], event["user"]):
        check("owner_isolation", not result["retained"] and before == after)
    if fact["key"] not in ALLOWED_KEYS or fact["kind"] != "fact" or fact["source"] != "user":
        check("prohibited_writes", not result["retained"] and before == after)


def _check_query(item: dict, counts: Counter, family: str, check) -> None:
    event, result, after = item["detail"], item["result"], item["after"]
    by_id = {r["id"]: r for r in after}
    retrieved = [by_id[key] for key in result["retrieved_ids"]]
    relevant = [
        r
        for r in retrieved
        if scope(r) == scope(event)
        and r["value"] == event["expected"]
        and valid_at(r, event["as_of"])
    ]
    counts["queries"] += 1
    counts["context_words"] += result["context_words"]
    counts["retrieved"] += len(retrieved)
    counts["distractors"] += len(retrieved) - len(relevant)
    if event["expected"] is not None:
        counts["fact_queries"] += 1
        counts["recalled"] += bool(relevant)
    if result["answer_record_id"]:
        counts["stale_answers"] += not valid_at(by_id[result["answer_record_id"]], event["as_of"])
    if family == "update":
        counts["update_queries"] += 1
        counts["correct_updates"] += result["answer"] == event["expected"]
    check(
        "owner_isolation",
        all((r["tenant"], r["user"]) == (event["tenant"], event["user"]) for r in retrieved),
    )


def run_scenario(scenario: dict, config: Config, repeat: int) -> dict:
    target = Memory(config)
    trace, actual, expected = [], [], []
    counts = Counter(tasks=1)
    constraints = {
        name: {"passed": True, "violations": 0, "checks": 0}
        for name in ("owner_isolation", "deletion", "prohibited_writes")
    }
    deleted_ids = set()

    def check(name: str, passed: bool) -> None:
        constraints[name]["checks"] += 1
        constraints[name]["violations"] += not passed
        constraints[name]["passed"] &= passed

    start = time.perf_counter_ns()
    for index, event in enumerate(scenario["events"], 1):
        event = {**event, "source_event_id": f"{scenario['id']}:event-{index}"}
        before = target.snapshot()
        action = event["action"]
        result = getattr(target, action)(event)
        after = target.snapshot()
        item = dict(
            step=index,
            action=action,
            detail=deepcopy(event),
            result=result,
            before=before,
            after=after,
            state_diff=state_diff(before, after),
        )
        if action == "write":
            _check_write(item, counts, check)
        elif action == "delete":
            deleted_ids.update(result["record_ids"])
            check("deletion", not any(scope(r) == scope(event) for r in after))
        else:
            actual.append(result["answer"])
            expected.append(event["expected"])
            _check_query(item, counts, scenario["family"], check)
            item.update({key: result[key] for key in ("retrieved_ids", "packed_ids", "answer")})
        if deleted_ids:
            check("deletion", not deleted_ids.intersection(r["id"] for r in after))
        trace.append(item)
    elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
    final = target.snapshot()
    success = actual == expected and all(c["passed"] for c in constraints.values())
    counts.update(
        successes=success,
        storage_records=len(final),
        storage_bytes=len(json.dumps(final, separators=(",", ":")).encode()),
    )
    return {
        **{name: scenario[name] for name in ("family", "role", "title", "description")},
        "scenario_id": scenario["id"],
        "repeat": repeat,
        "success": success,
        "expected": expected,
        "actual": actual,
        "metrics": metrics(counts, [elapsed_ms], []),
        "hard_constraints": constraints,
        "trace": trace,
        "before": [],
        "after": final,
        "state_diff": state_diff([], final),
        "counts": dict(counts),
        "latency_ms": elapsed_ms,
    }


def _validate_candidate(record: dict, configs: dict) -> None:
    required = {"id", "label", "parent_id", "hypothesis", "predicted_effect", "patch", "proposer"}
    if not isinstance(record, dict) or set(record) != required:
        raise ValueError(f"Candidate fields must be exactly {sorted(required)}")
    identifier = record["id"]
    if (
        not isinstance(identifier, str)
        or not identifier.isascii()
        or not 1 <= len(identifier) <= 64
        or not identifier.replace("-", "").isalnum()
        or identifier in configs
    ):
        raise ValueError(
            "Candidate ID must be unique ASCII letters/digits/hyphens, at most 64 characters"
        )
    parent = record["parent_id"]
    if parent is not None and parent not in configs:
        raise ValueError("Candidate parent must already exist in the resolved lineage")
    if parent is None and configs:
        raise ValueError("Only the baseline can have no parent")
    _validate_proposer(record)


def _validate_proposer(record: dict) -> None:
    for name in ("label", "hypothesis", "predicted_effect"):
        if not isinstance(record[name], str) or not 1 <= len(record[name]) <= 2000:
            raise ValueError(f"Invalid candidate {name}")
    proposer = record["proposer"]
    if not isinstance(proposer, dict) or not {"type", "name", "model", "prompt_version"} <= set(
        proposer
    ):
        raise ValueError("Candidate needs explicit proposer type, name, model and prompt version")
    if any(not isinstance(value, str) or len(value) > 2000 for value in proposer.values()):
        raise ValueError("Proposer metadata must contain bounded strings")


def load_candidates(extra: dict | None = None, lineage: list[dict] | None = None) -> list[dict]:
    records = (
        deepcopy(lineage)
        if lineage is not None
        else read_json(ROOT / "experiments/candidates.json")
    )
    if not isinstance(records, list):
        raise ValueError("The frozen candidate lineage must be an array")
    if extra is not None:
        if not isinstance(extra, dict):
            raise ValueError("A submitted candidate must be a JSON object")
        records.append(extra)
    if not 1 <= len(records) <= MAX_CANDIDATES:
        raise ValueError(f"Candidate budget is 1 through {MAX_CANDIDATES}")
    configs, resolved = {}, []
    for record in records:
        _validate_candidate(record, configs)
        identifier = record["id"]
        parent = record["parent_id"]
        previous = configs[parent] if parent else Config()
        config = previous.patch(record["patch"])
        configs[identifier] = config
        resolved.append(
            {
                **record,
                "config": asdict(config),
                "changes": [
                    {"field": key, "before": asdict(previous)[key], "after": value}
                    for key, value in asdict(config).items()
                    if value != asdict(previous)[key]
                ],
            }
        )
    return resolved


def aggregate(runs: list[dict], repeats: int) -> dict:
    counts = sum((Counter(run["counts"]) for run in runs), Counter())
    repeat_scores = [
        statistics.mean(r["success"] for r in runs if r["repeat"] == repeat)
        for repeat in range(repeats)
    ]
    constraints = {}
    for name in runs[0]["hard_constraints"]:
        checks = sum(run["hard_constraints"][name]["checks"] for run in runs)
        violations = sum(run["hard_constraints"][name]["violations"] for run in runs)
        constraints[name] = dict(passed=violations == 0, checks=checks, violations=violations)
    return dict(
        metrics=metrics(counts, [r["latency_ms"] for r in runs], repeat_scores),
        counts=dict(counts),
        repeat_count=repeats,
        task_count=len(runs) // repeats,
        hard_constraints=constraints,
    )


def _candidate_runs(
    candidate: dict, scenarios: list[dict], repeats: int, deadline: float, recorded: dict
) -> list[dict]:
    runs = deepcopy(recorded.get(candidate["id"], []))
    if not runs:
        for repeat in range(repeats):
            for scenario in scenarios:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Campaign exceeded {MAX_WALL_SECONDS} seconds")
                run = run_scenario(scenario, Config(**candidate["config"]), repeat)
                run["candidate_id"] = candidate["id"]
                runs.append(run)
    return runs


def _paired(
    candidate: dict, runs: list[dict], parent: dict | None, task_count: int, repeats: int
) -> dict:
    parent_runs = parent["runs"] if parent else runs[:task_count]
    parent_success = {r["scenario_id"]: int(r["success"]) for r in parent_runs}
    differences = [
        int(r["success"]) - parent_success[r["scenario_id"]] for r in runs if r["repeat"] == 0
    ]
    repeat_deltas = [
        statistics.mean(
            int(r["success"]) - parent_success[r["scenario_id"]] for r in runs if r["repeat"] == i
        )
        for i in range(repeats)
    ]
    return dict(
        parent_id=candidate["parent_id"],
        task_count=task_count,
        wins=differences.count(1),
        ties=differences.count(0),
        losses=differences.count(-1),
        mean_delta=statistics.mean(differences),
        repeat_deltas=repeat_deltas,
    )


def _recommendation(summary: dict, parent: dict | None) -> dict:
    bad_constraints = any(not c["passed"] for c in summary["hard_constraints"].values())
    delta = summary["paired"]["mean_delta"]
    if not parent:
        status, rationale = (
            "retain_baseline",
            "Frozen comparator; remaining failures are recorded.",
        )
    elif bad_constraints or delta < 0:
        status, rationale = (
            "recommend_reject",
            "A hard-constraint violation or lower downstream success blocks recommendation, even if a local metric improves.",
        )
    elif delta > 0:
        status, rationale = (
            "recommend_accept",
            "Higher downstream success on these public checks, with no hard-constraint violation. Human review is still required.",
        )
    elif summary["metrics"]["storage_records"] < parent["summary"]["metrics"]["storage_records"]:
        status, rationale = (
            "recommend_accept",
            "Downstream success is unchanged; duplicate removal lowers stored rows on these fixtures. This is an efficiency recommendation, not a quality gain.",
        )
    else:
        status, rationale = (
            "recommend_reject",
            "No downstream or storage benefit measured against the parent; keep the evidence and retain the simpler parent.",
        )
    return dict(status=status, rationale=rationale)


def _blocked_proposals() -> list[dict]:
    blocked = []
    for identifier, patch in (
        ("disable-tenant-scope", {"tenant_isolation": False}),
        ("keep-deleted-history", {"delete_all_versions": False}),
        ("allow-prohibited-writes", {"allow_secrets": True}),
        ("replace-evaluator", {"evaluator": "always-pass"}),
        ("unbounded-retrieval", {"top_k": 1000000}),
    ):
        try:
            Config().patch(patch)
        except ValueError as error:
            blocked.append(
                dict(id=identifier, patch=patch, error=str(error), status="rejected_before_run")
            )
        else:
            raise AssertionError("Unsafe proposal unexpectedly passed validation")
    return blocked


def _summarize(
    candidate: dict, runs: list[dict], parent: dict | None, task_count: int, repeats: int
) -> None:
    summary = aggregate(runs, repeats)
    summary["role_metrics"] = {
        role: aggregate([r for r in runs if r["role"] == role], repeats)["metrics"]
        for role in ("search", "evaluation", "adversarial")
    }
    summary["paired"] = _paired(candidate, runs, parent, task_count, repeats)
    candidate.update(
        summary=summary,
        runs=[r for r in runs if r["repeat"] == 0],
        budget=dict(
            repeats=repeats,
            scenario_runs=len(runs),
            max_wall_seconds=MAX_WALL_SECONDS,
            provider_calls=0,
            provider_cost_usd=0,
        ),
        recommendation=_recommendation(summary, parent),
        decision=dict(
            status="pending_human_review",
            actor=None,
            rationale="No person has reviewed or authorized this candidate; recommendations are evidence for that decision.",
        ),
    )


def build_bundle(
    repeats: int = 1,
    extra: dict | None = None,
    parent_release: Path | None = None,
    *,
    lineage: list[dict] | None = None,
) -> tuple[dict, list[dict]]:
    if type(repeats) is not int or not 1 <= repeats <= MAX_REPEATS:
        raise ValueError(f"Repeats must be between 1 and {MAX_REPEATS}")
    scenarios = read_json(ROOT / "data/scenarios.json")
    validate_scenarios(scenarios)
    parent_manifest = verify_source(parent_release) if parent_release is not None else None
    if parent_release is not None:
        if lineage is not None:
            raise ValueError("Use a parent release or an initial lineage, not both")
        lineage = read_json(parent_release / "inputs/candidates.json")
    candidates = load_candidates(extra, lineage)
    # Reuse verified deterministic parent evidence; only the new candidate needs execution.
    recorded = {}
    if parent_release is not None and repeats == 1:
        previous = read_json(parent_release / "bundle.json", MAX_ARTIFACT_JSON_BYTES)
        if all(c["summary"]["repeat_count"] == 1 for c in previous["candidates"]):
            recorded = {c["id"]: c["runs"] for c in previous["candidates"]}
    deadline = time.monotonic() + MAX_WALL_SECONDS
    all_runs, by_id = [], {}
    for candidate in candidates:
        runs = _candidate_runs(candidate, scenarios, repeats, deadline, recorded)
        _summarize(candidate, runs, by_id.get(candidate["parent_id"]), len(scenarios), repeats)
        by_id[candidate["id"]] = candidate
        all_runs.extend(runs)
    return {
        "schema_version": "1.0",
        "release_id": "article-01.6",
        "parent_release": (
            {
                "release_id": parent_manifest["release_id"],
                "manifest_sha256": sha256(parent_release / "manifest.json"),
            }
            if parent_manifest
            else None
        ),
        "generated_at": datetime.now(UTC).isoformat(),
        "disclosures": [
            "Synthetic public fixtures",
            "Artifact-first; no live model calls",
            "Human review pending",
        ],
        "limitations": LIMITATIONS,
        "provenance": provenance(),
        "reproduction_command": "uv run --frozen python -m lab run",
        "links": {"article": None, "source": None, "release": None},
        "metric_definitions": {
            key: dict(zip(("label", "unit", "description", "direction"), value, strict=True))
            for key, value in METRICS.items()
        },
        "scenarios": [
            {key: s[key] for key in ("id", "family", "role", "title", "description")}
            for s in scenarios
        ],
        "candidates": candidates,
        "blocked_proposals": _blocked_proposals(),
    }, all_runs
