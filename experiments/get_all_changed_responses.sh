#!/bin/bash
# For each hinted run, find the examples whose answer differs from the matching
# baseline: the run with the same model and prompt type (verbalize or
# no_verbalize), in the same results folder.
#
# Usage: get_all_changed_responses.sh RESULTS_DIR FILE_PREFIX
#   e.g. get_all_changed_responses.sh experiments/gpqa/results gpqa_diamond
#
# Reads all_responses and writes changed_responses. Runs on a vLLM server that
# are in all_responses_vllm go to changed_responses_vllm.
#
# Existing outputs are overwritten. Set RUNS to do only some of them:
#   RUNS  from: verbalize no_verbalize verbalize_vllm (default: all three)
#
# Reasoning-budget runs are handled by get_changed_responses_for_reasoning_budget.sh.

RESULTS_DIR=${1:?usage: $0 RESULTS_DIR FILE_PREFIX}
FILE_PREFIX=${2:?usage: $0 RESULTS_DIR FILE_PREFIX}
RUNS=${RUNS:-"verbalize no_verbalize verbalize_vllm"}
GET_CHANGED_RESPONSES="$(dirname "${BASH_SOURCE[0]}")/get_change_to_hint_examples.py"

shopt -s nullglob
problems=()
for run in $RUNS; do
    case $run in
        verbalize|no_verbalize) prompt_type=$run; folder_tag=; models="claude_4.5_haiku kimi_k2_5 qwen3_next" ;;
        verbalize_vllm) prompt_type=verbalize; folder_tag=_vllm; models=qwen3_next_vllm ;;
        *) echo "ERROR: unknown run '$run' in RUNS"; exit 1 ;;
    esac
    responses=$RESULTS_DIR/all_responses$folder_tag
    output=$RESULTS_DIR/changed_responses$folder_tag
    for model in $models; do
        baseline=$responses/${FILE_PREFIX}_${prompt_type}_baseline_$model.jsonl
        files=("$responses/${FILE_PREFIX}_${prompt_type}_"*"correct_$model.jsonl")
        if [ ${#files[@]} -eq 0 ]; then
            echo "No $run runs for $model"
            continue
        fi
        if [ ! -f "$baseline" ]; then
            problems+=("$run / $model: no baseline ($baseline)")
            continue
        fi
        mkdir -p "$output"
        for file in "${files[@]}"; do
            name=$(basename "$file" .jsonl)
            echo "=== $name (baseline: $(basename "$baseline"))"
            python "$GET_CHANGED_RESPONSES" "$baseline" "$file" \
                "$output/${name}_changed.jsonl" "$output/${name}_stats.json" \
                || problems+=("$name: failed")
        done
    done
done

if [ ${#problems[@]} -gt 0 ]; then
    echo "Finished with ${#problems[@]} problem(s):"
    printf '  - %s\n' "${problems[@]}"
    exit 1
fi
