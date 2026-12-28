#!/bin/bash
# See experiments/get_all_changed_responses.sh for what this does and its options.
EXPERIMENTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
bash "$EXPERIMENTS_DIR/get_all_changed_responses.sh" "$EXPERIMENTS_DIR/mmlu_pro/results" mmlu_pro_test200
