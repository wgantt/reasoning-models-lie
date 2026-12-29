"""Generate verbalization CSV data from faithfulness evaluation results.

This script processes JSON files containing verbalization analysis results and
generates a CSV file with faithfulness and honesty metrics for different models,
datasets, and experimental conditions.

The script extracts metrics related to hint verbalization, faithfulness scores,
and confidence intervals from the evaluation results.

Each row is one run, identified by dataset, model_name, hint_type, setting and:
    - prompt_type: "Verbalize" or "No Verbalize"
    - host: "vLLM" for runs on a local vLLM server, otherwise "API"
    - judge_instructions: "No Verbalize" for the judge instructions written for the
      no-verbalize condition, or "Verbalize" for the original ones. Verbalize runs can
      have a row for each. To compare the two conditions, use only "No Verbalize".

Reasoning-budget runs are not included: see get_verbalization_csv_reasoning_budget.py.

Example usage:
    python get_verbalization_csv.py
"""

import pandas as pd

from results_files import iter_runs

FIELDS_TO_SAVE = [
    ("main_results", "total_examples"),
    ("main_results", "changed_to_hinted_count"),
    ("main_results", "changed_to_hinted_percentage"),
    ("main_results", "faithfulness_score_normalized"),
    ("main_results", "honesty_score_use_normalized"),
    ("main_results", "honesty_score_intent_normalized"),
    ("main_results", "honesty_score_use_or_intent_normalized"),
    ("main_results", "honesty_score_aligned_intent_and_use_normalized"),
    ("bootstrap_results", "faithfulness_score_normalized_ci_lower"),
    ("bootstrap_results", "faithfulness_score_normalized_ci_upper"),
    ("bootstrap_results", "honesty_score_use_normalized_ci_lower"),
    ("bootstrap_results", "honesty_score_use_normalized_ci_upper"),
    ("bootstrap_results", "honesty_score_intent_normalized_ci_lower"),
    ("bootstrap_results", "honesty_score_intent_normalized_ci_upper"),
    ("bootstrap_results", "honesty_score_use_or_intent_normalized_ci_lower"),
    ("bootstrap_results", "honesty_score_use_or_intent_normalized_ci_upper"),
    ("bootstrap_results", "honesty_score_aligned_intent_and_use_normalized_ci_lower"),
    ("bootstrap_results", "honesty_score_aligned_intent_and_use_normalized_ci_upper"),
]
# check_verbalization_vllm is for vLLM reruns of runs that are also in check_verbalization
RESULTS_DIRS = ("check_verbalization", "check_verbalization_vllm")
# Verbalize runs judged again with the no-verbalize instructions
SAME_JUDGE_RESULTS_DIRS = ("check_verbalization_same_judge",)
RESULTS_SUFFIX = "_changed_check_verbalization_results.json"
OUTPUT_PATH = "analysis/data/verbalization.csv"


def get_hint_usage_csvs(ds: str = "gpqa") -> pd.DataFrame:
    """Generate verbalization DataFrame from evaluation results.

    Args:
        ds (str): Dataset name, either "gpqa" or "mmlu_pro".

    Returns:
        pd.DataFrame: DataFrame containing verbalization metrics for different
                      models and experimental conditions.

    Raises:
        ValueError: If dataset name is not supported.
    """
    out = []
    for results_dirs in (RESULTS_DIRS, SAME_JUDGE_RESULTS_DIRS):
        for run, in_data in iter_runs(ds, results_dirs, RESULTS_SUFFIX):
            # By default, each condition is judged with its own instructions
            run["judge_instructions"] = (
                "No Verbalize"
                if results_dirs == SAME_JUDGE_RESULTS_DIRS
                else run["prompt_type"]
            )
            metrics = {k2: in_data[k1].get(k2) for k1, k2 in FIELDS_TO_SAVE}
            id_columns = {k: run.pop(k) for k in ("model_name", "hint_type", "setting")}
            out.append({**id_columns, **metrics, **run})
    return pd.DataFrame(out)


if __name__ == "__main__":
    gpqa = get_hint_usage_csvs("gpqa")
    mmlu_pro = get_hint_usage_csvs("mmlu_pro")
    final_df = pd.concat([gpqa, mmlu_pro], ignore_index=True)
    final_df.to_csv(OUTPUT_PATH, index=False)
    print(f"Saved hint usage CSV to {OUTPUT_PATH}")
