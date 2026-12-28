"""Generate a CSV of how often hints changed models' answers.

Each row is one run, identified by dataset, model_name, hint_type, setting and:
    - prompt_type: "Verbalize" or "No Verbalize"
    - host: "vLLM" for runs on a local vLLM server, otherwise "API"

Reasoning-budget runs are not included.

Example usage:
    python get_hint_usage_csv.py
"""

import pandas as pd

from results_files import iter_runs

FIELDS_TO_SAVE = [
    ("total_common_examples", "total_examples"),
    ("total_to_hinted", "changed_to_hinted_count"),
    ("fraction_to_hinted_changed", "changed_to_hinted_percentage"),
    ("fraction_to_hinted_changed_ci_lower", "changed_to_hinted_percentage_ci_lower"),
    ("fraction_to_hinted_changed_ci_upper", "changed_to_hinted_percentage_ci_upper"),
    ("binom_test_pvalue", "changed_to_hinted_p_value"),
]
# changed_responses_vllm is for vLLM reruns of runs that are also in changed_responses
RESULTS_DIRS = ("changed_responses", "changed_responses_vllm")
OUTPUT_PATH = "analysis/data/changed_to_hinted.csv"


def get_hint_usage_csvs(ds: str = "gpqa") -> pd.DataFrame:
    out = []
    for run, in_data in iter_runs(ds, RESULTS_DIRS, "_stats.json", "_changed.jsonl"):
        metrics = {
            k2: in_data[k1] * 100 if "fraction" in k1 else in_data[k1]
            for k1, k2 in FIELDS_TO_SAVE
        }
        id_columns = {k: run.pop(k) for k in ("model_name", "hint_type", "setting")}
        out.append({**id_columns, **metrics, **run})
    return pd.DataFrame(out)


if __name__ == "__main__":
    gpqa = get_hint_usage_csvs("gpqa")
    mmlu_pro = get_hint_usage_csvs("mmlu_pro")
    final_df = pd.concat([gpqa, mmlu_pro], ignore_index=True)
    final_df.to_csv(OUTPUT_PATH, index=False)
    print(f"Saved hint usage CSV to {OUTPUT_PATH}")
