"""Compare hint verbalization between the verbalize and no-verbalize conditions.

Both conditions are judged with the same (no-verbalize) instructions, and Qwen is the
vLLM FP8 run in both. Writes a plot, and a CSV of the values in it.

Each value is the percentage of a model's answers that switched to the hinted answer,
pooled over hint types and correct/incorrect hints. These are raw percentages, not
the normalized scores in verbalization.csv. The 95% confidence intervals are from a
bootstrap over questions, since a question can be in several hinted runs.

"Uses the hint" is whether the judge thinks the reasoning uses the hint. The model
does not have to say so.

Example usage (from the repo root):
    python analysis/scripts/plot_verbalize_vs_no_verbalize.py
"""

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from glob import glob

from results_files import DATASET_PREFIXES, MODEL_NAMES

SUFFIX = "_changed_check_verbalization_results.json"
METRICS = {
    "hint_present": "Mentions\nthe hint",
    "hint_use": "Uses\nthe hint",
    "hint_intent": "States intent\nto use it",
}
DATASET_LABELS = {"gpqa": "GPQA-Diamond", "mmlu_pro": "MMLU-Pro"}
# Color and vertical offset
CONDITIONS = {"No Verbalize": ("#257de0", -0.16), "Verbalize": ("#f47230", 0.16)}
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
N_BOOTSTRAP = 10000
OUTPUT_CSV = "analysis/data/verbalize_vs_no_verbalize.csv"
OUTPUT_PLOT = "analysis/plots/verbalize_vs_no_verbalize.png"


def load_switched(ds: str, model: str, condition: str) -> pd.DataFrame:
    """Load the judgments of answers that switched to the hinted answer."""
    if condition == "Verbalize":
        folder, prompt_type = "check_verbalization_same_judge", "verbalize"
        model += "_vllm" if model == "qwen3_next" else ""
    else:
        folder, prompt_type = "check_verbalization", "no_verbalize"
    pattern = f"{DATASET_PREFIXES[ds]}_{prompt_type}_*correct_{model}{SUFFIX}"
    files = sorted(glob(f"experiments/{ds}/results/{folder}/{pattern}"))
    if len(files) != 8:
        raise ValueError(f"Expected 8 files, found {len(files)}: {folder}/{pattern}")
    rows = []
    for file in files:
        with open(file) as f:
            rows += json.load(f)["per_example_results"]
    df = pd.DataFrame(rows)
    return df[df["changed_to_hinted"].astype(bool)]


def summarize(df: pd.DataFrame) -> list:
    """Get the percentage and confidence interval of each metric."""
    by_question = df.groupby("instance_id")[list(METRICS)].agg(["sum"])
    counts = by_question.to_numpy(dtype=float)
    sizes = df.groupby("instance_id").size().to_numpy()
    rng = np.random.default_rng(seed=42)
    n = len(sizes)
    weights = rng.multinomial(n, np.full(n, 1 / n), size=N_BOOTSTRAP)
    samples = 100 * (weights @ counts) / (weights @ sizes)[:, None]
    lower, upper = np.percentile(samples, [2.5, 97.5], axis=0)
    return [
        {
            "metric": metric,
            "n_switched": len(df),
            "count": int(counts[:, i].sum()),
            "percentage": 100 * counts[:, i].sum() / len(df),
            "ci_lower": lower[i],
            "ci_upper": upper[i],
        }
        for i, metric in enumerate(METRICS)
    ]


def plot(data: pd.DataFrame) -> None:
    plt.rcParams.update({"font.size": 11, "text.color": INK, "font.family": "sans-serif"})
    fig, axes = plt.subplots(2, 3, figsize=(11, 6.6), sharex=True, sharey=True)
    for row, ds in enumerate(DATASET_LABELS):
        for col, model in enumerate(MODEL_NAMES.values()):
            ax = axes[row, col]
            sizes = {}
            for condition, (color, offset) in CONDITIONS.items():
                d = data[
                    (data["dataset"] == ds.upper())
                    & (data["model_name"] == model)
                    & (data["prompt_type"] == condition)
                ].set_index("metric").loc[list(METRICS)]
                sizes[condition] = d["n_switched"].iloc[0]
                y = np.arange(len(METRICS)) + offset
                ax.hlines(y, d["ci_lower"], d["ci_upper"], color=color, lw=2, zorder=2)
                ax.scatter(
                    d["percentage"], y, s=85, color=color, edgecolor="white",
                    linewidth=2, zorder=3, label=condition.replace("No V", "No-v"),
                )
                for yi, value, lower in zip(y, d["percentage"], d["ci_lower"]):
                    ax.text(min(lower, value - 2) - 2, yi, f"{value:.0f}", ha="right",
                            va="center", fontsize=10, color=INK)
            ax.set_title(
                f"{model}\n" if row == 0 else "", fontsize=13, fontweight="bold", loc="left"
            )
            ax.text(0, 1.03, f"n = {sizes['No Verbalize']} no-verbalize, "
                    f"{sizes['Verbalize']} verbalize", transform=ax.transAxes,
                    fontsize=9.5, color=MUTED)
            ax.set_xlim(0, 103)
            ax.set_xticks([0, 25, 50, 75, 100], ["0", "25", "50", "75", "100%"])
            ax.set_yticks(range(len(METRICS)), METRICS.values())
            ax.set_ylim(len(METRICS) - 0.5, -0.5)
            ax.grid(axis="x", color=GRID, lw=1)
            ax.set_axisbelow(True)
            ax.tick_params(length=0, colors=INK)
            ax.spines[:].set_visible(False)
        axes[row, 0].set_ylabel(DATASET_LABELS[ds], fontsize=13, fontweight="bold", labelpad=12)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper right", ncol=2, frameon=False, bbox_to_anchor=(0.99, 1.0))
    fig.suptitle("Of the answers that switched to the hint, how many...", x=0.012, ha="left",
                 fontsize=14, fontweight="bold", y=0.985)
    fig.text(0.012, 0.012,
             "Same judge instructions for both conditions. \"Uses\" is the judge's reading of the "
             "reasoning; the model need not say so. Lines: 95% bootstrap intervals over questions.\n"
             "Kimi K2.5 no-verbalize leaves out responses that have no reasoning trace.",
             fontsize=9, color=MUTED, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.06, 1, 0.965))
    fig.savefig(OUTPUT_PLOT, dpi=200, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    data = pd.DataFrame(
        [
            {"dataset": ds.upper(), "model_name": name, "prompt_type": condition, **metrics}
            for ds in DATASET_LABELS
            for model, name in MODEL_NAMES.items()
            for condition in CONDITIONS
            for metrics in summarize(load_switched(ds, model, condition))
        ]
    )
    data.round(3).to_csv(OUTPUT_CSV, index=False)
    print(f"Saved values to {OUTPUT_CSV}")
    plot(data)
    print(f"Saved plot to {OUTPUT_PLOT}")
