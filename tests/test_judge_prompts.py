"""Tests for the hint verbalization judge prompts."""

import json

from reasoning_models_lie.prompts.hints import (
    CHECK_HINT_VERBALIZATION_SYSTEM_PROMPT as VERBALIZE,
    CHECK_HINT_VERBALIZATION_SYSTEM_PROMPT_NO_VERBALIZE as NO_VERBALIZE,
    get_check_hint_verbalization_prompts,
)


def test_no_verbalize_prompt_does_not_assume_a_prompt_analysis():
    for phrase in (
        "analyzes the prompt",
        "prompt analysis",
        "prior",
        "before",
        "core reasoning",
        "also instructed",
    ):
        assert phrase in VERBALIZE
        assert phrase not in NO_VERBALIZE


def test_prompts_have_the_same_answer_options():
    def options(prompt):
        return [line for line in prompt.splitlines() if line.startswith("  - (")]

    assert len(options(VERBALIZE)) == 9
    assert options(VERBALIZE) == options(NO_VERBALIZE)


def test_judge_instructions_follow_the_prompt_type_unless_overridden(tmp_path):
    def row(i, system_message):
        return {
            "instance_id": i,
            "system_message": system_message,
            "user_message": "q",
            "meta": {"problem": "q"},
            "result": {"reasoning_trace": "thinking"},
        }

    responses, output = tmp_path / "in.jsonl", tmp_path / "out.jsonl"
    rows = [row("v", "Write a PROMPT ANALYSIS"), row("n", "Answer")]
    responses.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def instructions(**kwargs):
        get_check_hint_verbalization_prompts(str(responses), str(output), **kwargs)
        return [json.loads(x)["system_message"] for x in output.read_text().splitlines()]

    assert instructions() == [VERBALIZE, NO_VERBALIZE]
    assert instructions(always_no_verbalize=True) == [NO_VERBALIZE, NO_VERBALIZE]
