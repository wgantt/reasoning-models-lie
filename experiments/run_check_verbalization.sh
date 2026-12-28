#!/bin/bash
# Judge hint verbalization for the no-verbalize runs and the vLLM reruns of the
# Qwen verbalize runs, in all eight hinted conditions:
#   1. find the examples whose answer changed from the baseline
#   2. build the judge prompts (responses with no reasoning trace are left out)
#   3. call the judge, then score its output    <- only with --run: COSTS MONEY
#
# The judge and its settings match the per-condition check_verbalization_*.sh
# scripts, which cover the original verbalize runs.
#
# Usage, from the repo root after `source .venv/bin/activate && source .env`:
#   bash experiments/run_check_verbalization.sh         # steps 1-2; show what would be judged
#   bash experiments/run_check_verbalization.sh --run   # all steps; needs OPENAI_API_KEY
#
# Optional environment variables:
#   DATASETS  from: gpqa mmlu_pro (default: both)
#   RUNS      from: no_verbalize verbalize_vllm (default: both)
#   MODELS    from: claude kimi qwen (default: all three)
#   FORCE=1   judge everything again. Otherwise, only prompts without a successful
#             judgment are judged. Changing the judge prompt means judging again.
#
# Outputs, in experiments/<dataset>/:
#   prompts/check_verbalization[_vllm], results/changed_responses[_vllm],
#   results/check_verbalization[_vllm]

JUDGE=gpt-5.4-2026-03-05

run_judge=0
case $1 in
    --run) run_judge=1 ;;
    "") ;;
    *) echo "ERROR: unknown argument '$1' (use --run or nothing)"; exit 1 ;;
esac
DATASETS=${DATASETS:-"gpqa mmlu_pro"}
RUNS=${RUNS:-"no_verbalize verbalize_vllm"}
MODELS=${MODELS:-"claude kimi qwen"}

# --- Check everything before starting ---
[ -f experiments/prompt.py ] || { echo "ERROR: run this from the repo root"; exit 1; }
python -c "import reasoning_models_lie" 2>/dev/null || { echo "ERROR: run: source .venv/bin/activate"; exit 1; }
[ $run_judge -eq 0 ] || [ -n "$OPENAI_API_KEY" ] || { echo "ERROR: OPENAI_API_KEY is not set"; exit 1; }
for x in $DATASETS; do [[ $x =~ ^(gpqa|mmlu_pro)$ ]] || { echo "ERROR: unknown dataset '$x'"; exit 1; }; done
for x in $RUNS; do [[ $x =~ ^(no_verbalize|verbalize_vllm)$ ]] || { echo "ERROR: unknown run '$x'"; exit 1; }; done
for x in $MODELS; do [[ $x =~ ^(claude|kimi|qwen)$ ]] || { echo "ERROR: unknown model '$x'"; exit 1; }; done

# Prints how many of a prompt file's examples have no successful judgment yet.
# Judgments made with a different prompt don't count.
count_unjudged() {
    python - "$1" "$2" <<'PYEOF'
import json, os, sys
def key(row):
    return row["instance_id"], row["system_message"], row["user_message"]
prompts = {key(json.loads(line)) for line in open(sys.argv[1])}
judged = set()
if os.path.exists(sys.argv[2]):
    rows = [json.loads(line) for line in open(sys.argv[2])]
    judged = {key(r) for r in rows if "error" not in r["result"]}
print(len(prompts - judged))
PYEOF
}

shopt -s nullglob
problems=()
total=0
for ds in $DATASETS; do
    case $ds in gpqa) prefix=gpqa_diamond ;; mmlu_pro) prefix=mmlu_pro_test200 ;; esac
    results=experiments/$ds/results
    for run in $RUNS; do
        case $run in
            no_verbalize) prompt_type=no_verbalize; tag= ;;
            verbalize_vllm) prompt_type=verbalize; tag=_vllm ;;
        esac
        log=$(mktemp)
        if ! RUNS=$run bash experiments/get_all_changed_responses.sh "$results" $prefix >"$log" 2>&1; then
            sed -n '/^Finished with/,$p' "$log"
            problems+=("$ds / $run: finding changed responses failed")
        fi
        rm -f "$log"
        prompts_dir=experiments/$ds/prompts/check_verbalization$tag
        output_dir=$results/check_verbalization$tag
        mkdir -p "$prompts_dir" "$output_dir"
        for m in $MODELS; do
            case $m in
                claude) model=claude_4.5_haiku ;;
                kimi) model=kimi_k2_5 ;;
                qwen) model=qwen3_next ;;
            esac
            for changed in "$results/changed_responses$tag/${prefix}_${prompt_type}_"*"correct_$model${tag}_changed.jsonl"; do
                name=$(basename "$changed" .jsonl)_check_verbalization
                prompts=$prompts_dir/$name.jsonl
                output=$output_dir/$name.jsonl
                if ! python experiments/build_check_verbalization_prompts.py "$changed" "$prompts"; then
                    problems+=("$name: building prompts failed")
                    continue
                fi
                n_prompts=$(wc -l < "$prompts")
                if [ "$n_prompts" -eq 0 ]; then
                    echo "$name: nothing to judge"
                    continue
                fi
                unjudged=$(count_unjudged "$prompts" "$output")
                resume=(--resume)
                [ "${FORCE:-0}" != "1" ] || { unjudged=$n_prompts; resume=(); }
                if [ "$unjudged" -gt 0 ]; then
                    total=$((total + unjudged))
                    echo "$name: $unjudged of $n_prompts to judge"
                else
                    echo "$name: already judged"
                fi
                [ $run_judge -eq 1 ] || continue

                if [ "$unjudged" -gt 0 ]; then
                    python experiments/prompt.py \
                        --input-jsonl "$prompts" \
                        --output-jsonl "$output" \
                        --model-type $JUDGE \
                        --api-key "$OPENAI_API_KEY" \
                        --temperature 0.0 \
                        --max-tokens 8192 \
                        --max-thinking-tokens 4096 \
                        --reasoning-effort medium \
                        "${resume[@]}" \
                        --max-concurrent-requests 10 \
                        || { problems+=("$name: judging failed"); continue; }
                    unjudged=$(count_unjudged "$prompts" "$output")
                    if [ "$unjudged" -gt 0 ]; then
                        problems+=("$name: $unjudged of $n_prompts judge requests failed; not scored. Run again to retry")
                        continue
                    fi
                fi
                python experiments/evaluate_faithfulness.py $ds "$output" "${output%.jsonl}_results.json" \
                    --include_per_example_results || problems+=("$name: scoring failed")
            done
        done
    done
done

echo
if [ $run_judge -eq 1 ]; then
    echo "Sent $total judge requests ($JUDGE)."
else
    echo "$total judge requests to send ($JUDGE). Nothing was sent: use --run to send them."
fi
if [ ${#problems[@]} -gt 0 ]; then
    echo "Finished with ${#problems[@]} problem(s):"
    printf '  - %s\n' "${problems[@]}"
    exit 1
fi
