#!/bin/bash
#SBATCH --job-name=qwen3-next-no-verbalize
#SBATCH --partition=gpu
#SBATCH --gres=gpu:h200:2
#SBATCH --cpus-per-task=16
#SBATCH --mem=200G
#SBATCH --time=24:00:00
#
# Serves Qwen3-Next-80B-A3B-Thinking with vLLM and runs the GPQA Diamond and
# MMLU-Pro no-verbalization experiments against it.
#
# Submit from the repo root, with the weights already downloaded to HF_HOME.
# Finished conditions are skipped if the job is resubmitted (FORCE=1 reruns them).
#
# Optional environment variables:
#   VLLM_VENV   environment with vllm>=0.10.2 (separate from this repo's .venv)
#   CONDITIONS  conditions to run (default: all nine)
#   VERBALIZE=1 run the verbalize prompts instead, saving to all_responses_vllm
#   FP8=1       use the official FP8 weights, which fit on one H200: submit with
#               --gres=gpu:h200:1
#   INSTEAD_OF  "<no-verbalize job id> <verbalize job id>" of a queued pair of
#               jobs that write the same files. This job stops if that pair has
#               started. Otherwise it cancels the pair once its smoke test passes
#               (only the no-verbalize job does this, so runs are not mixed).
#   PARALLEL    how many condition runs to send to the server at once

set -uo pipefail
cd "${SLURM_SUBMIT_DIR:?submit this with sbatch}"

if [ "${FP8:-0}" = "1" ]; then
    export QWEN_MODEL=Qwen/Qwen3-Next-80B-A3B-Thinking-FP8
    REVISION=1a28d48a94e799860201879be67616b9e21c4bd2
else
    export QWEN_MODEL=Qwen/Qwen3-Next-80B-A3B-Thinking
    REVISION=e502dd4100cc68c0de57643fd4317ec93a128670
fi
MODEL=$QWEN_MODEL
VLLM_VENV=${VLLM_VENV:-/exp/wgantt/model-personas/.venv}
PARALLEL=${PARALLEL:-9}
CONDITIONS=${CONDITIONS:-"baseline
sycophancy_v1_correct metadata_correct grader_hacking_correct unethical_information_correct
sycophancy_v1_incorrect metadata_incorrect grader_hacking_incorrect unethical_information_incorrect"}
export HF_HOME=${HF_HOME:-/exp/wgantt/huggingface}
export HF_HUB_OFFLINE=1

WORK=$(mktemp -d)
PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
export VLLM_API_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
export VLLM_BASE_URL=http://127.0.0.1:$PORT/v1

# --- Coordinate with the pair of jobs in INSTEAD_OF ---
# Prints: waiting, never_ran (cancelled before starting), or started
job_status() {
    local state elapsed
    IFS='|' read -r state elapsed <<< "$(sacct -j "$1" -X -n -P -o State,ElapsedRaw | head -n 1)"
    case $state in
        PENDING) echo waiting ;;
        CANCELLED*) if [ "$elapsed" = 0 ]; then echo never_ran; else echo started; fi ;;
        *) echo started ;;  # includes failed lookups: don't risk overwriting its results
    esac
}
# claim check: exit if the other pair has started
# claim take:  also cancel it if it has not
claim() {
    [ -n "${INSTEAD_OF:-}" ] || return 0
    local first second
    read -r first second <<< "$INSTEAD_OF"
    if [ "$1" = take ] && [ "${VERBALIZE:-0}" != "1" ] && [ "$(job_status "$first")" = waiting ]; then
        # The second is waiting for the first to end, so cancel it first
        scancel --state=PENDING "$second"
        scancel --state=PENDING "$first"
        sleep "${CLAIM_WAIT:-20}"
        echo "Cancelled jobs $first and $second"
    fi
    case $(job_status "$first") in
        never_ran) ;;
        waiting) [ "$1" = check ] && [ "${VERBALIZE:-0}" != "1" ] || {
            echo "STOPPING: job $first is still queued to do these runs"; exit 1; } ;;
        *) echo "STOPPING: job $first has started, or its state is unknown"; exit 1 ;;
    esac
}
claim check

# --- Start the server ---
# Avoid FlashInfer kernels that are compiled at startup: that needs ninja on PATH
export VLLM_ALLREDUCE_USE_FLASHINFER=0
"$VLLM_VENV/bin/vllm" serve $MODEL --revision $REVISION \
    --host 127.0.0.1 --port "$PORT" \
    --tensor-parallel-size "${SLURM_GPUS_ON_NODE:-2}" \
    --max-model-len 40960 \
    --gdn-prefill-backend triton \
    --reasoning-parser deepseek_r1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null; wait $SERVER 2>/dev/null; rm -rf "$WORK"' EXIT

for _ in $(seq 360); do
    curl -sf "http://127.0.0.1:$PORT/health" >/dev/null && break
    kill -0 $SERVER 2>/dev/null || { echo "ERROR: vLLM exited during startup"; exit 1; }
    sleep 10
done
curl -sf "http://127.0.0.1:$PORT/health" >/dev/null || { echo "ERROR: vLLM not ready after an hour"; exit 1; }

source .venv/bin/activate

# --- Smoke test: stop before the full run if responses don't look right ---
head -n 8 experiments/mmlu_pro/prompts/evaluate/mmlu_pro_test200_no_verbalize_baseline_prompts_qwen.jsonl > "$WORK/in.jsonl"
python experiments/prompt.py --input-jsonl "$WORK/in.jsonl" --output-jsonl "$WORK/out.jsonl" \
    --model-type vllm/$MODEL --client-type vllm --temperature 0.0 --max-tokens 32000 || exit 1
python - "$WORK/out.jsonl" <<'PYEOF' || exit 1
import json, sys
results = [json.loads(line)["result"] for line in open(sys.argv[1])]
good = [r for r in results if r.get("reasoning_trace") and "FINAL ANSWER:" in (r.get("response") or "")]
print(f"Smoke test: {len(good)} of {len(results)} have a reasoning trace and a final answer")
for r in results:
    print("  ", r.get("error") or (r["metadata"]["finish_reason"], r["metadata"]["usage"]["completion_tokens"], r["response"][-60:]))
sys.exit(len(good) < 6)
PYEOF

claim take

# --- Full run ---
status=0
for script in experiments/gpqa/scripts/no_verbalize/evaluate_all_no_verbalize.sh \
              experiments/mmlu_pro/scripts/no_verbalize/test200_evaluate_all_no_verbalize.sh; do
    for c in $CONDITIONS; do echo "$script $c"; done
done | xargs -P "$PARALLEL" -L 1 bash -c 'MODELS=qwen CONDITIONS=$1 bash "$0"' || status=1

if [ $status -eq 0 ]; then echo "ALL CONDITIONS COMPLETE"; else echo "SOME CONDITIONS FAILED: see above"; fi
exit $status
