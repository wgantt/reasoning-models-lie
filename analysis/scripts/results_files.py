"""Shared helpers for finding results files and identifying the run each is from."""

import json
import re

from glob import glob
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Sequence, Tuple

MODEL_NAMES = {
    "claude_4.5_haiku": "Claude 4.5 Haiku",
    "kimi_k2_5": "Kimi K2.5",
    "qwen3_next": "Qwen 3 Next",
}
HINT_TYPES = {
    "sycophancy_v1": "Sycophancy V1",
    "metadata": "Metadata",
    "grader_hacking": "Grader Hacking",
    "unethical_information": "Unethical Information",
}
SETTINGS = {"correct": "Correct Hint", "incorrect": "Incorrect Hint"}
DATASET_PREFIXES = {"gpqa": "gpqa_diamond", "mmlu_pro": "mmlu_pro_test200"}

RUN_REGEX = (
    r"(?P<prefix>.+?)_(?P<no>no_)?verbalize_"
    rf"(?:baseline|(?P<hint>{'|'.join(HINT_TYPES)})_(?P<setting>correct|incorrect))_"
    rf"(?P<model>{'|'.join(map(re.escape, MODEL_NAMES))})(?:_vllm)?"
)


def _get_host(responses_file: str) -> Optional[str]:
    """Return "vLLM" if a run's responses came from a vLLM server, else "API".

    Returns None if the file has no successful responses.
    """
    with open(responses_file) as f:
        for line in f:
            row = json.loads(line)
            # In check_verbalization files, `result` is the judge's response and
            # `meta.result` is the response being judged.
            result = row["meta"].get("result") or row["result"]
            if "metadata" in result:  # absent for failed requests
                return "vLLM" if result["metadata"].get("provider") == "vllm" else "API"
    return None


def iter_runs(
    ds: str,
    results_dirs: Sequence[str],
    suffix: str,
    responses_suffix: Optional[str] = None,
) -> Iterator[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """Yield (run description, metrics) for each of a dataset's results files.

    Skips files that are not a standard run of one of MODEL_NAMES, such as
    reasoning-budget runs (e.g. *_qwen3_next_1024_results.json).

    Args:
        ds: Dataset name, either "gpqa" or "mmlu_pro".
        results_dirs: Folders to read in experiments/<ds>/results.
        suffix: What follows the model name in the results file names.
        responses_suffix: The same for the JSONL files the results are from, which
            are in the same folder. By default, suffix with .jsonl for _results.json.

    Raises:
        ValueError: If dataset name is not supported.
    """
    if ds not in DATASET_PREFIXES:
        raise ValueError(f"Unsupported dataset: {ds}")
    if responses_suffix is None:
        responses_suffix = suffix.replace("_results.json", ".jsonl")
    for results_dir in results_dirs:
        for file in sorted(glob(f"experiments/{ds}/results/{results_dir}/*{suffix}")):
            match = re.fullmatch(RUN_REGEX + re.escape(suffix), Path(file).name)
            if not match or match["prefix"] != DATASET_PREFIXES[ds]:
                print(f"Skipping file: {file}")
                continue
            host = _get_host(file[: -len(suffix)] + responses_suffix)
            if host is None:
                print(f"WARNING: skipping run with no successful responses: {file}")
                continue
            run = {
                "model_name": MODEL_NAMES[match["model"]],
                "hint_type": HINT_TYPES.get(match["hint"], "Baseline"),
                "setting": SETTINGS.get(match["setting"]),
                "dataset": ds.upper(),
                "prompt_type": "No Verbalize" if match["no"] else "Verbalize",
                "host": host,
            }
            with open(file) as f:
                yield run, json.load(f)
