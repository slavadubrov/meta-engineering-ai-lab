"""A release is one folder with the results of an experiment, its inputs and a hash of every file."""

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

from . import ROOT
from .reports import write_reports

MAX_ARTIFACT_JSON_BYTES = 64_000_000


def read_json(path: Path, max_bytes: int = 2_000_000):
    if path.stat().st_size > max_bytes:
        raise ValueError(f"JSON exceeds its {max_bytes:,}-byte input limit")
    return json.loads(path.read_text())


def dump(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_context() -> dict:
    try:

        def git(*args):
            return subprocess.check_output(
                ["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
            ).strip()

        return dict(
            commit=git("rev-parse", "HEAD"), dirty=bool(git("status", "--porcelain", "--", "."))
        )
    except (OSError, subprocess.CalledProcessError):
        return dict(commit=None, dirty=None)


def provenance() -> dict:
    paths = sorted(
        [
            *ROOT.glob("lab/*.py"),
            *ROOT.glob("tests/*.py"),
            ROOT / "data/scenarios.json",
            ROOT / "experiments/candidates.json",
            ROOT / "experiments/contract.json",
            ROOT / "pyproject.toml",
            ROOT / "uv.lock",
            ROOT / ".python-version",
        ]
    )
    files = {str(path.relative_to(ROOT)): sha256(path) for path in paths if path.exists()}
    return {
        "target_version": "structured-memory-v1",
        "evaluator_version": "exact-state-v1",
        "dataset_version": "original-synthetic-v1",
        "consumer_version": "first-key-match-v1",
        "source_sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
        "source_files": files,
        "python": sys.version,
        "platform": platform.platform(),
        "model": "none; deterministic structured target",
        "prompt": "none at runtime",
        "randomness": "none; seeds do not apply",
        "git": git_context(),
    }


def export(output: Path, bundle: dict, all_runs: list[dict]) -> None:
    if (
        len((json.dumps(bundle, indent=2, ensure_ascii=False) + "\n").encode())
        > MAX_ARTIFACT_JSON_BYTES
    ):
        raise ValueError("Bundle exceeds the 64 MB artifact JSON budget")
    # Exclusive creation preserves every frozen release; corrections use a new directory.
    output.mkdir(parents=True, exist_ok=False)
    dump(output / "bundle.json", bundle)
    for name, values in (
        ("candidates", [{k: v for k, v in c.items() if k != "runs"} for c in bundle["candidates"]]),
        ("runs", all_runs),
    ):
        (output / f"{name}.jsonl").write_text(
            "".join(
                json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n" for value in values
            )
        )
    dump(output / "metrics.json", {c["id"]: c["summary"] for c in bundle["candidates"]})
    dump(output / "inputs/scenarios.json", read_json(ROOT / "data/scenarios.json"))
    dump(
        output / "inputs/candidates.json",
        [
            {
                k: c[k]
                for k in (
                    "id",
                    "label",
                    "parent_id",
                    "hypothesis",
                    "predicted_effect",
                    "patch",
                    "proposer",
                )
            }
            for c in bundle["candidates"]
        ],
    )
    for candidate in bundle["candidates"]:
        for run in candidate["runs"]:
            name = f"{candidate['id']}/{run['scenario_id']}.json"
            dump(output / "traces" / name, run["trace"])
            dump(output / "state-diffs" / name, run["state_diff"])
    write_reports(output, bundle)
    manifest = {
        key: bundle[key]
        for key in ("schema_version", "release_id", "generated_at", "provenance", "limitations")
    }
    manifest.update(
        lab_id="memory-improvement",
        article=1,
        interaction_tier="artifact-first",
        synthetic=True,
        entrypoints=dict(explorer="bundle.json", report="report.html", runs="runs.jsonl"),
        files=[
            dict(path=str(path.relative_to(output)), sha256=sha256(path))
            for path in sorted(output.rglob("*"))
            if path.is_file()
        ],
    )
    dump(output / "manifest.json", manifest)


def verify(output: Path) -> int:
    if any(path.is_symlink() for path in output.rglob("*")):
        raise ValueError(
            "Artifact releases must contain ordinary files and directories, not symlinks"
        )
    if not (output / "manifest.json").is_file():
        raise ValueError(
            f"No release in {output}. `make baseline` creates one, `make evidence` downloads the recordings"
        )
    manifest = read_json(output / "manifest.json")
    expected = set()
    for item in manifest["files"]:
        path = output / item["path"]
        if not path.resolve().is_relative_to(output.resolve()):
            raise ValueError("Manifest file path escapes the artifact directory")
        if not path.is_file() or sha256(path) != item["sha256"]:
            raise ValueError(f"Artifact hash mismatch: {item['path']}")
        expected.add(item["path"])
    actual = {str(p.relative_to(output)) for p in output.rglob("*") if p.is_file()} - {
        "manifest.json"
    }
    if actual != expected:
        raise ValueError("Artifact inventory does not match the manifest")
    return len(expected)


def verify_source(output: Path) -> dict:
    """A descendant reuses the same engine, evaluator, fixtures and contract as its parent."""
    verify(output)
    manifest = read_json(output / "manifest.json")
    if manifest["provenance"]["source_files"] != provenance()["source_files"]:
        raise ValueError(
            f"Current source differs from the source of {output.name}. Create a new release with "
            "`make baseline BASELINE=artifacts/NAME` and pass it as --release"
        )
    return manifest


def read_bundle(output: Path, *, current_source: bool = False) -> dict:
    if current_source:
        verify_source(output)
    else:
        verify(output)
    return read_json(output / "bundle.json", max_bytes=MAX_ARTIFACT_JSON_BYTES)
