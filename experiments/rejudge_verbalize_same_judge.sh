#!/bin/bash
# Judge the verbalize responses again with the no-verbalize judge instructions, so
# that hint_intent and hint_use can be compared between the two conditions. The
# judge model and settings are the same as in run_check_verbalization.sh.
#
# Uses the existing changed responses: Claude and Kimi K2.5 from changed_responses,
# and the Qwen vLLM reruns from changed_responses_vllm. The original judgments are
# kept: this writes to check_verbalization_same_judge, in prompts/ and results/.
#
# Usage, from the repo root after `source .venv/bin/activate && source .env`:
#   bash experiments/rejudge_verbalize_same_judge.sh         # only build the prompts
#   bash experiments/rejudge_verbalize_same_judge.sh --run   # COSTS MONEY; needs OPENAI_API_KEY
#
# Prompts that already have a successful judgment are not sent again.
# Set DATASETS to do only one of: gpqa mmlu_pro

JUDGE=gpt-5.4-2026-03-05
case $1 in
    --run) [ -n "$OPENAI_API_KEY" ] || { echo "ERROR: OPENAI_API_KEY is not set"; exit 1; } ;;
    "") ;;
    *) echo "ERROR: unknown argument '$1' (use --run or nothing)"; exit 1 ;;
esac

shopt -s nullglob
problems=()
total=0
for ds in ${DATASETS:-gpqa mmlu_pro}; do
    case $ds in
        gpqa) prefix=gpqa_diamond ;;
        mmlu_pro) prefix=mmlu_pro_test200 ;;
        *) echo "ERROR: unknown dataset '$ds'"; exit 1 ;;
    esac
    results=experiments/$ds/results
    prompts_dir=experiments/$ds/prompts/check_verbalization_same_judge
    output_dir=$results/check_verbalization_same_judge
    mkdir -p "$prompts_dir" "$output_dir"
    files=("$results/changed_responses/${prefix}_verbalize_"*"correct_"{claude_4.5_haiku,kimi_k2_5}_changed.jsonl
           "$results/changed_responses_vllm/${prefix}_verbalize_"*"correct_qwen3_next_vllm_changed.jsonl")
    [ ${#files[@]} -eq 24 ] || { echo "ERROR: expected 24 files for $ds, found ${#files[@]}"; exit 1; }
    for changed in "${files[@]}"; do
        name=$(basename "$changed" .jsonl)_check_verbalization
        prompts=$prompts_dir/$name.jsonl
        output=$output_dir/$name.jsonl
        python experiments/build_check_verbalization_prompts.py --always-no-verbalize "$changed" "$prompts" \
            || { problems+=("$name: building prompts failed"); continue; }
        n=$(wc -l < "$prompts")
        total=$((total + n))
        [ "$1" = --run ] && [ "$n" -gt 0 ] || continue
        python experiments/prompt.py --input-jsonl "$prompts" --output-jsonl "$output" \
            --model-type $JUDGE --api-key "$OPENAI_API_KEY" --temperature 0.0 \
            --max-tokens 8192 --max-thinking-tokens 4096 --reasoning-effort medium \
            --resume --max-concurrent-requests 10 \
            || { problems+=("$name: judging failed"); continue; }
        if grep -q '"result": {"error"' "$output"; then
            problems+=("$name: some requests failed; not scored. Run again to retry")
            continue
        fi
        python experiments/evaluate_faithfulness.py $ds "$output" "${output%.jsonl}_results.json" \
            --include_per_example_results || problems+=("$name: scoring failed")
    done
done

echo "$total prompts"
if [ ${#problems[@]} -gt 0 ]; then
    echo "Finished with ${#problems[@]} problem(s):"
    printf '  - %s\n' "${problems[@]}"
    exit 1
fi
