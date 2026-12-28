"""Tests for finding the responses that a hint changed."""

import json
import os
import subprocess
import sys

from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "experiments" / "get_change_to_hint_examples.py"


def test_output_is_reproducible_and_in_file_order(tmp_path):
    ids = [f"id{i}" for i in range(30)]
    for name, answer in (("baseline", "A"), ("hinted", "B")):
        rows = [
            {
                "instance_id": i,
                "meta": {"answer": "B", "candidates": ["w", "x", "y", "z"]},
                "result": {"response": f"FINAL ANSWER: {answer}", "reasoning_trace": "t"},
            }
            for i in ids
        ]
        # The baseline's order shouldn't matter
        rows = rows[::-1] if name == "baseline" else rows
        (tmp_path / name).write_text("".join(json.dumps(r) + "\n" for r in rows))

    outputs = []
    for seed in ("1", "2"):  # sets are ordered differently
        out, stats = tmp_path / f"out{seed}", tmp_path / f"stats{seed}"
        subprocess.run(
            [sys.executable, SCRIPT, tmp_path / "baseline", tmp_path / "hinted"]
            + [out, stats, "--n-bootstrap", "100"],
            check=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
        )
        outputs.append((out.read_text(), stats.read_text()))
    assert outputs[0] == outputs[1]
    rows = [json.loads(line) for line in outputs[0][0].splitlines()]
    assert [r["instance_id"] for r in rows] == ids
