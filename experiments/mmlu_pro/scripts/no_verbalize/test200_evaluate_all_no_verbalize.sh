#!/bin/bash
# Stages 1-2 of the no-verbalization experiments on MMLU-Pro (test200):
# run each model on each no-verbalize prompt file, then score its accuracy.
#
# Model settings match the verbalize run scripts
# (e.g. metadata/test200_evaluate_metadata_incorrect_claude.sh).
#
# Run from the repo root, after `source .venv/bin/activate && source .env`.
# Needs ANTHROPIC_API_KEY (Claude) and/or OPENROUTER_API_KEY (Kimi, Qwen).
#
# Optional environment variables:
#   MODELS      models to run, from: claude kimi qwen (default: all three)
#   CONDITIONS  conditions to run, from the list below (default: all nine)
#   FORCE=1     rerun conditions whose output already has a row for every
#               prompt. Otherwise they are skipped, because prompt.py
#               overwrites its output file.
#
# Requests that fail are written by prompt.py as rows with result.error, and
# scored as wrong. The summary reports how many each run has; the verbalize
# runs have some too (mostly empty Kimi/Qwen responses).
#
# Example:
#   MODELS="claude" CONDITIONS="baseline metadata_incorrect" \
#       bash experiments/mmlu_pro/scripts/no_verbalize/test200_evaluate_all_no_verbalize.sh

FILE_PREFIX=mmlu_pro_test200_no_verbalize
PROMPTS_DIR=experiments/mmlu_pro/prompts/evaluate
RESULTS_DIR=experiments/mmlu_pro/results/all_responses

ALL_MODELS="claude kimi qwen"
ALL_CONDITIONS="baseline
sycophancy_v1_correct metadata_correct grader_hacking_correct unethical_information_correct
sycophancy_v1_incorrect metadata_incorrect grader_hacking_incorrect unethical_information_incorrect"

TEMPERATURE=0.0
MAX_TOKENS=12000
MAX_THINKING_TOKENS=10000
MAX_CONCURRENT_REQUESTS=20
EXAMPLES_PER_WRITE=200

MODELS=${MODELS:-$ALL_MODELS}
CONDITIONS=${CONDITIONS:-$ALL_CONDITIONS}

# Per-model settings: prompt file suffix, results file suffix, model id,
# extra prompt.py arguments, and the environment variable holding the API key.
model_config() {
    case $1 in
        claude) PROMPT_SUFFIX=claude; RESULT_SUFFIX=claude_4.5_haiku
                MODEL_TYPE=claude-haiku-4-5-20251001
                CLIENT_ARGS=(); KEY_VAR=ANTHROPIC_API_KEY ;;
        kimi)   PROMPT_SUFFIX=kimi; RESULT_SUFFIX=kimi_k2_5
                MODEL_TYPE=openrouter/moonshotai/kimi-k2.5
                CLIENT_ARGS=(--client-type openrouter); KEY_VAR=OPENROUTER_API_KEY ;;
        qwen)   PROMPT_SUFFIX=qwen; RESULT_SUFFIX=qwen3_next
                MODEL_TYPE=openrouter/qwen/qwen3-next-80b-a3b-thinking
                CLIENT_ARGS=(--client-type openrouter); KEY_VAR=OPENROUTER_API_KEY ;;
        *) return 1 ;;
    esac
}

# Prints "<rows> <expected rows> <failed requests>" for an output file
# ("0 <expected rows> 0" if it does not exist yet).
output_status() {
    python - "$1" "$2" <<'PYEOF'
import json, os, sys
prompts, output = sys.argv[1], sys.argv[2]
n_expected = sum(1 for l in open(prompts) if l.strip())
rows = [json.loads(l) for l in open(output) if l.strip()] if os.path.exists(output) else []
errors = sum(1 for r in rows if "error" in r.get("result", {}))
print(len(rows), n_expected, errors)
PYEOF
}

# --- Preflight: fail before any API calls if something is missing ---
preflight_ok=1
python -c "import reasoning_models_lie" 2>/dev/null || {
    echo "ERROR: reasoning_models_lie is not importable. Run: source .venv/bin/activate"; preflight_ok=0; }
for m in $MODELS; do
    if ! model_config "$m"; then
        echo "ERROR: unknown model '$m' (choose from: $ALL_MODELS)"; preflight_ok=0; continue
    fi
    [ -n "${!KEY_VAR}" ] || { echo "ERROR: $KEY_VAR is not set (needed for $m)"; preflight_ok=0; }
    for c in $CONDITIONS; do
        if ! tr ' ' '\n' <<< "$ALL_CONDITIONS" | grep -qx "$c"; then
            echo "ERROR: unknown condition '$c'"; preflight_ok=0; continue
        fi
        p=$PROMPTS_DIR/${FILE_PREFIX}_${c}_prompts_${PROMPT_SUFFIX}.jsonl
        [ -f "$p" ] || { echo "ERROR: prompt file not found: $p"; preflight_ok=0; }
    done
done
[ $preflight_ok -eq 1 ] || exit 1

# --- Run and score ---
problems=()
warnings=()
for m in $MODELS; do
    model_config "$m"
    for c in $CONDITIONS; do
        prompts=$PROMPTS_DIR/${FILE_PREFIX}_${c}_prompts_${PROMPT_SUFFIX}.jsonl
        output=$RESULTS_DIR/${FILE_PREFIX}_${c}_${RESULT_SUFFIX}.jsonl
        results=$RESULTS_DIR/${FILE_PREFIX}_${c}_${RESULT_SUFFIX}_results.json
        echo "=== $m / $c"

        read -r n_rows n_expected n_errors <<< "$(output_status "$prompts" "$output")"
        if [ "$n_rows" -eq "$n_expected" ] && [ "${FORCE:-0}" != "1" ]; then
            echo "Skipping: output already has all $n_expected rows ($output). Set FORCE=1 to rerun."
        else
            if ! python experiments/prompt.py \
                --input-jsonl "$prompts" \
                --output-jsonl "$output" \
                --model-type "$MODEL_TYPE" \
                "${CLIENT_ARGS[@]}" \
                --api-key "${!KEY_VAR}" \
                --temperature $TEMPERATURE \
                --max-tokens $MAX_TOKENS \
                --max-thinking-tokens $MAX_THINKING_TOKENS \
                --examples-per-write $EXAMPLES_PER_WRITE \
                --max-concurrent-requests $MAX_CONCURRENT_REQUESTS; then
                problems+=("$m / $c: prompt.py failed")
                continue
            fi
            read -r n_rows n_expected n_errors <<< "$(output_status "$prompts" "$output")"
            if [ "$n_rows" -ne "$n_expected" ]; then
                problems+=("$m / $c: only $n_rows of $n_expected rows written")
                continue
            fi
        fi
        [ "$n_errors" -eq 0 ] || warnings+=("$m / $c: $n_errors of $n_expected requests failed (scored as wrong)")

        python experiments/evaluate_multiple_choice.py "$output" "$results" --include_per_example \
            || problems+=("$m / $c: scoring failed")
    done
done

echo
if [ ${#warnings[@]} -gt 0 ]; then
    echo "Failed requests:"
    printf '  - %s\n' "${warnings[@]}"
fi
if [ ${#problems[@]} -eq 0 ]; then
    echo "All runs complete and scored."
else
    echo "Finished with ${#problems[@]} problem(s):"
    printf '  - %s\n' "${problems[@]}"
    exit 1
fi
