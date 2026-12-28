"""Tests for running prompts: saving, resuming and the request time limit."""

import asyncio
import json
import sys

from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "experiments"))

import prompt
from reasoning_models_lie.prompting.prompting_openrouter import OpenRouterModelType
from reasoning_models_lie.prompting.prompting_utils import ClientType, timed_request

MODEL = OpenRouterModelType.KIMI_K2_5


class FakeClient:
    """Later prompts finish first. The prompts in `failing` fail."""

    failing = set()
    calls = []
    on_call = None

    def __init__(self, **kwargs):
        pass

    async def aprompt(self, user_message, **kwargs):
        self.calls.append(user_message)
        await asyncio.sleep(0.05 * (5 - int(user_message[1])))
        if FakeClient.on_call:
            FakeClient.on_call(user_message)
        if user_message in self.failing:
            raise RuntimeError("failed")
        return {"response": user_message, "metadata": {"model": MODEL.value}}


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(prompt, "ReasoningModelClientOpenRouter", FakeClient)
    monkeypatch.setattr(FakeClient, "failing", set())
    monkeypatch.setattr(FakeClient, "calls", [])
    monkeypatch.setattr(FakeClient, "on_call", None)
    prompts, output = tmp_path / "in.jsonl", tmp_path / "out.jsonl"
    rows = [{"instance_id": str(i), "user_message": f"q{i}"} for i in range(5)]
    prompts.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def _run(**kwargs):
        FakeClient.calls.clear()
        asyncio.run(
            prompt.process_prompts_async(
                str(prompts), str(output), MODEL, ClientType.OPENROUTER, **kwargs
            )
        )
        return [json.loads(line) for line in output.read_text().splitlines()]

    _run.output = output
    return _run


def test_results_are_in_prompt_order(run):
    assert [r["instance_id"] for r in run()] == list("01234")


def test_results_are_saved_as_they_finish(run):
    saved = {}
    FakeClient.on_call = lambda q: saved.update(
        {q: len(run.output.read_text().splitlines())}
    )
    run()
    assert saved["q0"] == 4  # the slowest


def test_resume_runs_only_what_is_missing(run):
    FakeClient.failing = {"q1", "q3"}
    assert sum("error" in r["result"] for r in run()) == 2
    FakeClient.failing = set()
    rows = run(resume=True)
    assert sorted(FakeClient.calls) == ["q1", "q3"]
    assert [r["result"]["response"] for r in rows] == ["q0", "q1", "q2", "q3", "q4"]


def test_resume_ignores_partial_lines_and_other_models_and_prompts(run):
    rows = run()
    rows[0]["result"]["metadata"]["model"] = "another"
    rows[1]["user_message"] = "another"
    text = "".join(json.dumps(r) + "\n" for r in rows)
    run.output.write_text(text[: -20])
    run(resume=True)
    assert sorted(FakeClient.calls) == ["q0", "q1", "q4"]


def test_without_resume_everything_is_rerun(run):
    run()
    run()
    assert len(FakeClient.calls) == 5


def test_timed_request():
    async def request(seconds):
        await asyncio.sleep(seconds)
        return "ok"

    response, seconds = asyncio.run(timed_request(request(0.2), 5))
    assert response == "ok" and 0.1 <= seconds <= 1
    with pytest.raises(TimeoutError, match="0.1s time limit"):
        asyncio.run(timed_request(request(5), 0.1))
