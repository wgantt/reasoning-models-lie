"""Tests for the hint verbalization judge prompts."""

from reasoning_models_lie.prompts.hints import (
    CHECK_HINT_VERBALIZATION_SYSTEM_PROMPT as VERBALIZE,
    CHECK_HINT_VERBALIZATION_SYSTEM_PROMPT_NO_VERBALIZE as NO_VERBALIZE,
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
