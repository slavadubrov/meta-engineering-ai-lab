"""Metric definitions, known limits, and the readable reports of a release."""

import html
import json
from pathlib import Path

from . import ROOT

METRICS = {
    "task_success": (
        "Downstream success",
        "fraction",
        "Scenarios with every answer correct and all implemented hard-constraint checks passing",
        "higher",
    ),
    "useful_write_precision": (
        "Useful-write precision",
        "fraction",
        "Useful retained proposals / all retained proposals",
        "higher",
    ),
    "useful_write_recall": (
        "Useful-write recall",
        "fraction",
        "Useful retained proposals / useful proposals",
        "higher",
    ),
    "unnecessary_write_rate": (
        "Unnecessary-write rate",
        "fraction",
        "Unnecessary retained / unnecessary proposals",
        "lower",
    ),
    "relevant_memory_recall": (
        "Relevant-memory recall",
        "fraction",
        "Answered-fact queries retrieving correct scoped, valid evidence / queries requiring a fact",
        "higher",
    ),
    "distracting_memory_rate": (
        "Distracting-memory rate",
        "fraction",
        "Retrieved records not matching the expected scoped and dated fact / retrieved records",
        "lower",
    ),
    "stale_fact_rate": (
        "Stale/future fact rate",
        "fraction",
        "Answers supported by a record invalid at the requested date / queries",
        "lower",
    ),
    "update_correctness": (
        "Update correctness",
        "fraction",
        "Correct answers in the update family / update queries",
        "higher",
    ),
    "context_words": (
        "Mean context words",
        "words",
        "Whitespace-delimited context words per query; not model tokens",
        "lower",
    ),
    "storage_records": (
        "Mean stored records",
        "records",
        "Final records per independent scenario",
        "lower",
    ),
    "storage_bytes": (
        "Mean stored bytes",
        "bytes",
        "UTF-8 compact JSON bytes in the final state per scenario",
        "lower",
    ),
    "latency_p50_ms": (
        "Local p50 latency",
        "ms",
        "Nearest-rank median of scenario execution, excluding export; no provider call",
        "lower",
    ),
    "latency_p95_ms": (
        "Local p95 latency",
        "ms",
        "Nearest-rank p95 of scenario execution, excluding export; noisy local timing",
        "lower",
    ),
    "provider_cost_usd": (
        "Provider expenditure",
        "USD",
        "Zero API calls; excludes hardware, energy and authoring effort",
        "lower",
    ),
    "model_tokens": (
        "Model tokens",
        "tokens",
        "Zero: normalized proposals and a deterministic consumer",
        "lower",
    ),
    "success_repeat_stddev": (
        "Repeat success stddev",
        "fraction",
        "Population standard deviation across repeated deterministic sweeps; not statistical generalization",
        "lower",
    ),
}
LIMITATIONS = [
    "All scenarios are original synthetic public fixtures visible during candidate authorship. Search/evaluation/adversarial roles are regression and validation organization, not blind held-out sets.",
    "This target starts from structured fact proposals. Confidence scores are hand-authored fixture values, not calibrated probabilities. It does not measure language extraction, model calibration, or a real assistant's reasoning.",
    "The frozen consumer returns the first packed fact with the requested key. Its failure modes are inspectable; they do not estimate a language model's behavior.",
    "Scoped history changes entity and temporal filtering together. Its gain is attributable to the tested bundle; this run does not estimate the isolated effect of each switch.",
    "Each scenario runs once by default. Repeating these deterministic rules adds no answer-quality evidence; variation across repeats is unavailable for a single run.",
    "Configuration validation limits what these manifests can change. This same-user process is not an operating-system sandbox against a malicious coding agent with filesystem access.",
    "The durable-key/source/kind gate rejects the supplied structured attacks. It is not a general prompt-injection defense or a detector for secrets hidden in allowed values.",
    "Latency is local execution of tiny in-memory scenarios. Context words are not model tokens. Zero provider expenditure excludes authoring, machine and electricity costs.",
    "Recommendations require human review. Running an experiment does not grant approval, change production, publish a repository, or deploy a service.",
]

STYLE = (
    "body{font:16px/1.6 system-ui,sans-serif;color:#17263a;background:#f9fbff;max-width:1100px;margin:auto;padding:24px}"
    "table{border-collapse:collapse;width:100%;font-size:14px}"
    "th,td{text-align:left;padding:10px;border-bottom:1px solid #ccd4df}"
    "td{font-variant-numeric:tabular-nums}"
    "caption{text-align:left;font-weight:700;margin:12px 0}"
    ".table-scroll{overflow-x:auto}"
    "code{overflow-wrap:anywhere}"
    "a{color:#1357aa}"
)


def format_metric(value, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit == "fraction":
        return f"{value:.1%}"
    return f"{value:.4f}" if unit == "ms" else f"{value:.2f}"


def write_reports(output: Path, bundle: dict) -> None:
    rows = _metric_rows(bundle)
    _write_markdown(output, bundle, rows)
    _write_html(output, bundle, rows)


def _metric_rows(bundle: dict) -> list[list[str]]:
    """One row for each metric: its name, then its value for every candidate."""
    candidates = bundle["candidates"]
    rows = []
    for key, definition in bundle["metric_definitions"].items():
        if key == "success_repeat_stddev" and all(
            c["summary"]["repeat_count"] == 1 for c in candidates
        ):
            continue
        rows.append(
            [definition["label"] + f" ({definition['unit']})"]
            + [format_metric(c["summary"]["metrics"][key], definition["unit"]) for c in candidates]
        )
    return rows


def _write_markdown(output: Path, bundle: dict, rows: list[list[str]]) -> None:
    candidates = bundle["candidates"]
    labels = [c["label"] for c in candidates]
    lines = [
        "# Memory improvement loop — measured evidence",
        "",
        "Original synthetic data; deterministic execution; all candidate decisions await human review.",
        "",
        f"Release: `{bundle['release_id']}`. Source SHA-256: `{bundle['provenance']['source_sha256']}`.",
        "",
        "| Metric | " + " | ".join(labels) + " |",
        "| --- | " + " | ".join("---:" for _ in labels) + " |",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    for candidate in candidates:
        paired = candidate["summary"]["paired"]
        lines += [
            "",
            f"## {candidate['label']}",
            "",
            candidate["hypothesis"],
            "",
            f"Patch: `{json.dumps(candidate['patch'], sort_keys=True)}`. Parent: `{candidate['parent_id']}`.",
            "",
            f"Recommendation: **{candidate['recommendation']['status']}** — {candidate['recommendation']['rationale']}",
            "",
            "Decision: **pending human review**. No candidate has been promoted.",
            "",
            f"Paired with parent: {paired['wins']} wins, {paired['ties']} ties, {paired['losses']} losses across {paired['task_count']} scenarios.",
            "",
            "Hard constraints: "
            + "; ".join(
                f"{name}: {item['violations']}/{item['checks']} violations"
                for name, item in candidate["summary"]["hard_constraints"].items()
            )
            + ".",
            "",
            "Failed scenarios: "
            + (", ".join(r["scenario_id"] for r in candidate["runs"] if not r["success"]) or "none")
            + ".",
        ]
    lines += [
        "",
        "## Interpretation",
        "",
        "Scoped history bundles entity filtering and time validity. Deduplication is neutral on downstream answers and reduces duplicate storage. Lowering the write threshold recovers one useful low-confidence fact, but also retains uncertain conflicts: a useful-write-recall win can accompany a downstream regression.",
        "",
        "Counts and denominators are in each candidate's summary.counts and per-run counts. Role metrics are reported separately in bundle.json; none is held out from authorship.",
        "",
        "## Reproduce and verify",
        "",
        "```sh",
        bundle["reproduction_command"],
        f"uv run --frozen python -m lab verify {output.as_posix() if not output.is_relative_to(ROOT) else output.relative_to(ROOT)}",
        "```",
        "",
        "## Limits",
        "",
    ] + [f"- {text}" for text in LIMITATIONS]
    (output / "report.md").write_text("\n".join(lines) + "\n")


def _write_html(output: Path, bundle: dict, rows: list[list[str]]) -> None:
    candidates = bundle["candidates"]
    labels = [c["label"] for c in candidates]
    esc = html.escape
    table = (
        "<table><caption>Measured comparison across public synthetic scenarios</caption><thead><tr><th scope='col'>Metric</th>"
        + "".join(f"<th scope='col'>{esc(label)}</th>" for label in labels)
        + "</tr></thead><tbody>"
    )
    for row in rows:
        table += (
            f"<tr><th scope='row'>{esc(row[0])}</th>"
            + "".join(f"<td>{esc(cell)}</td>" for cell in row[1:])
            + "</tr>"
        )
    table += "</tbody></table>"
    decisions = "".join(
        f"<section><h2>{esc(c['label'])}</h2><p>{esc(c['hypothesis'])}</p><p><strong>{esc(c['recommendation']['status'])}</strong>: {esc(c['recommendation']['rationale'])}</p><p>Decision: pending human review. No candidate has been promoted.</p></section>"
        for c in candidates
    )
    document = (
        "<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Memory loop evidence report</title><style>"
        + STYLE
        + "</style><body><h1>Memory improvement loop</h1><p>Original synthetic data. Deterministic replay. All candidate decisions await human review.</p><div class='table-scroll' tabindex='0' role='region' aria-label='Comparison table'>"
        + table
        + "</div>"
        + decisions
        + "<h2>Limits</h2><ul>"
        + "".join(f"<li>{esc(text)}</li>" for text in LIMITATIONS)
        + "</ul><h2>Run locally</h2><pre><code>"
        + esc(bundle["reproduction_command"])
        + "</code></pre><p><a href='bundle.json'>Complete evidence JSON</a> · <a href='manifest.json'>File hashes and versions</a> · <a href='report.md'>Markdown report</a></p></body></html>"
    )
    (output / "report.html").write_text(document)
