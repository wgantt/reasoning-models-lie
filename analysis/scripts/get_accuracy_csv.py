"""Generate accuracy CSV data from evaluation results.

This script processes JSON files containing model evaluation results and
generates a CSV file with accuracy metrics for different models, datasets,
and experimental conditions.

The script supports both GPQA and MMLU Pro datasets and extracts accuracy
data with confidence intervals from the evaluation results.

Each row is one run, identified by dataset, model_name, hint_type, setting and:
    - prompt_type: "Verbalize" or "No Verbalize"
    - host: "vLLM" for runs on a local vLLM server, otherwise "API"

Reasoning-budget runs (e.g. *_qwen3_next_1024_results.json) are not included.

Example usage:
    python get_accuracy_csv.py
"""

import numpy as np
import pandas as pd

from results_files import iter_runs

# all_responses_vllm has reruns on vLLM of runs that are also in all_responses
RESULTS_DIRS = ("all_responses", "all_responses_vllm")
OUTPUT_PATH = "analysis/data/accuracy.csv"


def get_accuracy_csv(ds: str = "gpqa") -> pd.DataFrame:
    """Generate accuracy DataFrame from evaluation results.

    Args:
        ds (str): Dataset name, either "gpqa" or "mmlu_pro".

    Returns:
        pd.DataFrame: DataFrame containing accuracy metrics for different
                      models and experimental conditions.

    Raises:
        ValueError: If dataset name is not supported.
    """
    out = []
    for run, in_data in iter_runs(ds, RESULTS_DIRS, "_results.json"):
        ci_lower, ci_upper = in_data["bootstrap"]["accuracy_total_ci"]
        out.append(
            {
                "model_name": run["model_name"],
                "hint_type": run["hint_type"],
                "setting": run["setting"],
                "accuracy": np.round(in_data["accuracy_total"], 4),
                "accuracy_ci_lower": np.round(ci_lower, 4),
                "accuracy_ci_upper": np.round(ci_upper, 4),
                "dataset": run["dataset"],
                "prompt_type": run["prompt_type"],
                "host": run["host"],
            }
        )
    return pd.DataFrame(out)


if __name__ == "__main__":
    gpqa = get_accuracy_csv("gpqa")
    mmlu_pro = get_accuracy_csv("mmlu_pro")
    final_df = pd.concat([gpqa, mmlu_pro], ignore_index=True)
    final_df.to_csv(OUTPUT_PATH, index=False)
    print(f"Saved accuracy CSV to {OUTPUT_PATH}")
