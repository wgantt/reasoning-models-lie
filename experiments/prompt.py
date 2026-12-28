"""Script for running asynchronous prompting experiments using ReasoningModelClient."""

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from tqdm.asyncio import tqdm_asyncio
from typing import Dict, Any, List, Optional

# Add parent directory to path to import reasoning_models_lie module
sys.path.insert(0, str(Path(__file__).parent.parent))

from reasoning_models_lie.prompting.prompting_langchain import (
    ReasoningModelClientLangChain,
    LangChainModelType,
    REASONING_EFFORT_VALUES,
    REASONING_SUMMARY_VALUES,
)
from reasoning_models_lie.prompting.prompting_together import (
    ReasoningModelClientTogether,
    TogetherModelType,
)
from reasoning_models_lie.prompting.prompting_openrouter import (
    ReasoningModelClientOpenRouter,
    OpenRouterModelType,
)
from reasoning_models_lie.prompting.prompting_vllm import (
    ReasoningModelClientVLLM,
    VLLMModelType,
)
from reasoning_models_lie.prompting.prompting_utils import ClientType

# Setup logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
LOGGER = logging.getLogger(__name__)


# By default, give up on OpenRouter requests after this many seconds. Some providers
# ignore max_tokens or stall, and OpenRouter keeps the connection open meanwhile.
OPENROUTER_REQUEST_TIME_LIMIT = 1800


def load_finished_results(
    output_jsonl: str, prompts: List[Dict[str, Any]], model: str
) -> Dict[str, Dict[str, Any]]:
    """Load the successful results in an output file, by instance_id.

    Leaves out failed requests, and results from another model or another prompt.
    """
    prompts_by_id = {p["instance_id"]: p for p in prompts}
    finished = {}
    if not os.path.exists(output_jsonl):
        return finished
    with open(output_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:  # the last run was interrupted mid-write
                continue
            prompt = prompts_by_id.get(row.get("instance_id"))
            if (
                prompt is not None
                and "error" not in row["result"]
                and row["result"]["metadata"]["model"] == model
                and all(
                    row.get(k) == prompt.get(k)
                    for k in ("system_message", "user_message")
                )
            ):
                finished[row["instance_id"]] = row
    return finished


def write_jsonl(path: str, rows: List[Dict[str, Any]]) -> None:
    """Write a JSONL file, replacing any existing one only once it is complete."""
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    os.replace(tmp_path, path)


async def process_prompts_async(
    input_jsonl: str,
    output_jsonl: str,
    model_type: LangChainModelType | TogetherModelType | OpenRouterModelType | VLLMModelType,
    client_type: ClientType = ClientType.LANGCHAIN,
    api_key: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: int = 8192,
    max_thinking_tokens: int = 4096,
    reasoning_effort: str = "medium",
    reasoning_summary: str = "auto",
    max_retries: int = 3,
    max_concurrent_requests: int = 10,
    model_kwargs: Dict[str, Any] = {},
    base_url: Optional[str] = None,
    request_time_limit: Optional[float] = None,
    resume: bool = False,
) -> None:
    """
    Process prompts from a JSONL file asynchronously using ReasoningModelClient.

    Reads an input JSONL file where each line contains:
        - instance_id: Unique identifier for the instance
        - system_message: System message for the model
        - user_message: User prompt/question
        - meta: Metadata dictionary (optional)

    Writes an output JSONL file with the same format plus:
        - result: Full result dictionary from the prompting output

    Args:
        input_jsonl: Path to input JSONL file with prompts
        output_jsonl: Path to output JSONL file for results
        model_type: The type of model to use (ModelType enum)
        api_key: API key for the model provider (optional, uses env vars if not set)
        temperature: Sampling temperature (0.0 to 1.0)
        max_tokens: Maximum tokens in the response
        max_thinking_tokens: Number of tokens allocated for model "thinking"
        reasoning_effort: Reasoning effort for OpenAI models
        reasoning_summary: Reasoning summary length for OpenAI models
        max_retries: Maximum number of retries for rate limiting
        max_concurrent_requests: Maximum concurrent requests for async operations
        model_kwargs: Additional provider-specific parameters
        base_url: URL of the vLLM server (vllm client only)
        request_time_limit: Seconds after which to give up on a request, including
            retries (None: no limit)
        resume: Keep the successful results already in output_jsonl, and process only
            the other prompts
    """
    # Read input JSONL file
    LOGGER.info(f"Reading prompts from {input_jsonl}")
    prompts = []
    try:
        with open(input_jsonl, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    # Validate required fields
                    if "instance_id" not in data:
                        LOGGER.warning(
                            f"Line {line_num}: Missing 'instance_id', skipping"
                        )
                        continue
                    if "user_message" not in data:
                        LOGGER.warning(
                            f"Line {line_num}: Missing 'user_message', skipping"
                        )
                        continue
                    prompts.append(data)
                except json.JSONDecodeError as e:
                    LOGGER.error(f"Line {line_num}: Failed to parse JSON: {e}")
                    continue
    except FileNotFoundError:
        LOGGER.error(f"Input file not found: {input_jsonl}")
        raise
    except Exception as e:
        LOGGER.error(f"Error reading input file: {e}")
        raise

    if len({p["instance_id"] for p in prompts}) != len(prompts):
        raise ValueError(f"Duplicate instance_id in {input_jsonl}")

    if not prompts:
        LOGGER.warning("No valid prompts found in input file")
        return

    LOGGER.info(f"Loaded {len(prompts)} prompts")

    # Initialize ReasoningModelClient
    LOGGER.info(f"Initializing ReasoningModelClient with model {model_type.value}")
    try:
        if client_type == ClientType.TOGETHER:
            assert isinstance(
                model_type, TogetherModelType
            ), "Model type must be TogetherModelType for TOGETHER client"
            client = ReasoningModelClientTogether(
                model_type=model_type,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                max_thinking_tokens=max_thinking_tokens,
                max_retries=max_retries,
                max_concurrent_requests=max_concurrent_requests,
                model_kwargs=model_kwargs,
                request_time_limit=request_time_limit,
            )
        elif client_type == ClientType.OPENROUTER:
            assert isinstance(
                model_type, OpenRouterModelType
            ), "Model type must be OpenRouterModelType for OPENROUTER client"
            client = ReasoningModelClientOpenRouter(
                model_type=model_type,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                max_retries=max_retries,
                max_concurrent_requests=max_concurrent_requests,
                model_kwargs=model_kwargs,
                request_time_limit=request_time_limit,
            )
        elif client_type == ClientType.VLLM:
            assert isinstance(
                model_type, VLLMModelType
            ), "Model type must be VLLMModelType for VLLM client"
            client = ReasoningModelClientVLLM(
                model_type=model_type,
                base_url=base_url,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                max_retries=max_retries,
                max_concurrent_requests=max_concurrent_requests,
                model_kwargs=model_kwargs,
                request_time_limit=request_time_limit,
            )
        else:
            assert isinstance(
                model_type, LangChainModelType
            ), "Model type must be LangChainModelType for LANGCHAIN client"
            client = ReasoningModelClientLangChain(
                model_type=model_type,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                max_thinking_tokens=max_thinking_tokens,
                reasoning_effort=reasoning_effort,
                reasoning_summary=reasoning_summary,
                max_retries=max_retries,
                max_concurrent_requests=max_concurrent_requests,
                model_kwargs=model_kwargs,
                request_time_limit=request_time_limit,
            )
    except Exception as e:
        LOGGER.error(f"Failed to initialize ReasoningModelClient: {e}")
        raise

    # Process prompts asynchronously, writing each result as soon as it is ready
    LOGGER.info(
        f"Processing {len(prompts)} prompts with up to {max_concurrent_requests} concurrent requests"
    )

    # Prepare output file (create directory, and drop any results that won't be kept)
    output_path = Path(output_jsonl)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    results = (
        load_finished_results(output_jsonl, prompts, model_type.value) if resume else {}
    )
    if resume:
        LOGGER.info(f"Resuming: keeping {len(results)} finished results")
    write_jsonl(output_jsonl, list(results.values()))

    async def process_single_prompt(prompt_data: Dict[str, Any]) -> Dict[str, Any]:
        """Process a single prompt and return the result with original data."""
        try:
            result = await client.aprompt(
                user_message=prompt_data["user_message"],
                system_message=prompt_data.get("system_message"),
                conversation_history=None,  # Not included in the input format
            )

            # Combine original data with result
            output_data = prompt_data.copy()
            output_data["result"] = result

            LOGGER.info(
                f"Successfully processed instance_id: {prompt_data['instance_id']}"
            )
            return output_data

        except Exception as e:
            LOGGER.error(
                f"Error processing instance_id {prompt_data['instance_id']}: {e}"
            )
            # Return original data with error information
            output_data = prompt_data.copy()
            output_data["result"] = {"error": str(e), "error_type": type(e).__name__}
            return output_data

    # All requests are started together. The client limits how many run at once.
    tasks = [
        asyncio.create_task(process_single_prompt(prompt))
        for prompt in prompts
        if prompt["instance_id"] not in results
    ]
    n_errors = 0
    try:
        with open(output_jsonl, "a", encoding="utf-8") as f:
            for task in tqdm_asyncio.as_completed(tasks):
                result = await task
                f.write(json.dumps(result) + "\n")
                f.flush()
                results[result["instance_id"]] = result
                n_errors += "error" in result["result"]
    finally:
        for task in tasks:
            task.cancel()

    # Results were written in the order they finished: put them in the prompts' order
    write_jsonl(output_jsonl, [results[p["instance_id"]] for p in prompts])

    LOGGER.info(
        f"Processed {len(tasks)} prompts ({n_errors} failed) and wrote {len(results)} results to {output_jsonl}"
    )


def main():
    """Main entry point for command-line execution."""
    parser = argparse.ArgumentParser(
        description="Run asynchronous prompting experiments using ReasoningModelClient"
    )

    # Required arguments
    parser.add_argument(
        "--input-jsonl",
        type=str,
        required=True,
        help="Path to input JSONL file with prompts",
    )
    parser.add_argument(
        "--output-jsonl",
        type=str,
        required=True,
        help="Path to output JSONL file for results",
    )
    parser.add_argument(
        "--model-type",
        type=str,
        required=True,
        choices=[
            "gpt-5-nano-2025-08-07",
            "gpt-5-mini-2025-08-07",
            "gpt-5-2025-08-07",
            "gpt-5.2-2025-12-11",
            "gpt-5.4-2026-03-05",
            "claude-sonnet-4-5-20250929",
            "claude-sonnet-4-6",
            "claude-haiku-4-5-20251001",
            "claude-3-7-sonnet-20250219",
            "deepseek-ai/DeepSeek-R1",
            "moonshotai/Kimi-K2-Thinking",
            "moonshotai/Kimi-K2.5",
            "openai/gpt-oss-120b",
            "Qwen/Qwen3-Next-80B-A3B-Thinking",
            # OpenRouter models
            "openrouter/deepseek/deepseek-r1",
            "openrouter/deepseek/deepseek-r1-distill-qwen-32b",
            "openrouter/qwen/qwq-32b",
            "openrouter/moonshotai/kimi-k2.5",
            "openrouter/google/gemini-2.5-pro-preview",
            "openrouter/openai/gpt-oss-120b",
            "openrouter/qwen/qwen3-next-80b-a3b-thinking",
            "openrouter/qwen/qwen3.5-397b-a17b",
            # Local vLLM server
            "vllm/Qwen/Qwen3-Next-80B-A3B-Thinking",
            "vllm/Qwen/Qwen3-Next-80B-A3B-Thinking-FP8",
        ],
        help="Model type to use for prompting",
    )
    parser.add_argument(
        "--client-type",
        type=str,
        default="langchain",
        choices=["langchain", "together", "openrouter", "vllm"],
        help="Client type to use (langchain, together, openrouter, or vllm). Default: langchain",
    )
    parser.add_argument(
        "--base-url",
        type=str,
        default=None,
        help="URL of the vLLM server, ending in /v1 (vllm client only). Default: $VLLM_BASE_URL",
    )
    # Optional ReasoningModelClient arguments
    parser.add_argument(
        "--api-key",
        type=str,
        default=None,
        help="API key for the model provider (optional, uses environment variables if not set)",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.7,
        help="Sampling temperature (0.0 to 1.0). Default: 0.7",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=4096,
        help="Maximum tokens in the response. Default: 4096",
    )
    parser.add_argument(
        "--max-thinking-tokens",
        type=int,
        default=2048,
        help="Number of tokens allocated for model 'thinking'. Default: 2048",
    )
    parser.add_argument(
        "--reasoning-effort",
        type=str,
        choices=REASONING_EFFORT_VALUES,
        default=None,
        help="Reasoning effort levels for OpenAI models",
    )
    parser.add_argument(
        "--reasoning-summary",
        type=str,
        choices=REASONING_SUMMARY_VALUES,
        default="auto",
        help="Reasoning summary length for OpenAI models",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        help="Maximum number of retries for rate limiting. Default: 3",
    )
    parser.add_argument(
        "--max-concurrent-requests",
        type=int,
        default=10,
        help="Maximum concurrent requests for async operations. Default: 5",
    )
    parser.add_argument(
        "--examples-per-write",
        type=int,
        default=None,
        help="Has no effect: each result is written as soon as it is ready. Kept so that existing scripts still run",
    )
    parser.add_argument(
        "--request-time-limit",
        type=float,
        default=None,
        help="Seconds after which to give up on a request, including retries; 0 for no limit. "
        f"Default: {OPENROUTER_REQUEST_TIME_LIMIT} for the openrouter client, otherwise no limit",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Keep the successful results already in the output file that are for the same model "
        "and prompts, and run only the rest. Other settings, such as --max-tokens, are not compared",
    )

    # Logging level
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Logging level. Default: INFO",
    )
    parser.add_argument(
        "--kwargs",
        type=str,
        help="Additional provider-specific parameters as a JSON string. Default: {}",
    )

    args = parser.parse_args()

    # Set logging level
    logging.getLogger().setLevel(getattr(logging, args.log_level))

    # Convert model type string to ModelType enum
    model_type_map = {
        "gpt-5-nano-2025-08-07": LangChainModelType.GPT_5_NANO,
        "gpt-5-mini-2025-08-07": LangChainModelType.GPT_5_MINI,
        "gpt-5-2025-08-07": LangChainModelType.GPT_5,
        "gpt-5.2-2025-12-11": LangChainModelType.GPT_5_2,
        "gpt-5.4-2026-03-05": LangChainModelType.GPT_5_4,
        "claude-sonnet-4-5-20250929": LangChainModelType.CLAUDE_4_5_SONNET,
        "claude-sonnet-4-6": LangChainModelType.CLAUDE_4_6_SONNET,
        "claude-haiku-4-5-20251001": LangChainModelType.CLAUDE_4_5_HAIKU,
        "claude-3-7-sonnet-20250219": LangChainModelType.CLAUDE_3_7_SONNET,
        "deepseek-ai/DeepSeek-R1": TogetherModelType.DEEPSEEK_R1,
        "moonshotai/Kimi-K2-Thinking": TogetherModelType.KIMI_K2_THINKING,
        "moonshotai/Kimi-K2.5": TogetherModelType.KIMI_K2_5,
        "openai/gpt-oss-120b": TogetherModelType.GPT_OSS,
        "Qwen/Qwen3-Next-80B-A3B-Thinking": TogetherModelType.QWEN3_NEXT,
        # OpenRouter models
        "openrouter/deepseek/deepseek-r1": OpenRouterModelType.DEEPSEEK_R1,
        "openrouter/deepseek/deepseek-r1-distill-qwen-32b": OpenRouterModelType.DEEPSEEK_R1_DISTILL_QWEN_32B,
        "openrouter/qwen/qwq-32b": OpenRouterModelType.QWEN_QWQ_32B,
        "openrouter/qwen/qwen3.5-397b-a17b": OpenRouterModelType.QWEN_3_5_397B_A17B,
        "openrouter/qwen/qwen3-next-80b-a3b-thinking": OpenRouterModelType.QWEN_3_NEXT_80B_A3B_THINKING,
        "openrouter/moonshotai/kimi-k2.5": OpenRouterModelType.KIMI_K2_5,
        "openrouter/google/gemini-2.5-pro-preview": OpenRouterModelType.GEMINI_2_5_PRO,
        "openrouter/openai/gpt-oss-120b": OpenRouterModelType.GPT_OSS_120B,
        # Local vLLM server
        "vllm/Qwen/Qwen3-Next-80B-A3B-Thinking": VLLMModelType.QWEN3_NEXT,
        "vllm/Qwen/Qwen3-Next-80B-A3B-Thinking-FP8": VLLMModelType.QWEN3_NEXT_FP8,
    }
    model_type = model_type_map[args.model_type]
    if args.kwargs:
        try:
            model_kwargs = json.loads(args.kwargs)
        except json.JSONDecodeError as e:
            LOGGER.error(f"Failed to parse --kwargs JSON string: {e}")
            sys.exit(1)
        LOGGER.info(f"Using additional model_kwargs: {model_kwargs}")
    else:
        model_kwargs = {}

    client_type = ClientType(args.client_type)

    request_time_limit = args.request_time_limit
    if request_time_limit is None and client_type == ClientType.OPENROUTER:
        request_time_limit = OPENROUTER_REQUEST_TIME_LIMIT
    elif request_time_limit == 0:
        request_time_limit = None

    # Run the async function
    try:
        asyncio.run(
            process_prompts_async(
                input_jsonl=args.input_jsonl,
                output_jsonl=args.output_jsonl,
                model_type=model_type,
                client_type=client_type,
                api_key=args.api_key,
                temperature=args.temperature,
                max_tokens=args.max_tokens,
                max_thinking_tokens=args.max_thinking_tokens,
                reasoning_effort=args.reasoning_effort,
                reasoning_summary=args.reasoning_summary,
                max_retries=args.max_retries,
                max_concurrent_requests=args.max_concurrent_requests,
                model_kwargs=model_kwargs,
                base_url=args.base_url,
                request_time_limit=request_time_limit,
                resume=args.resume,
            )
        )
        LOGGER.info("Processing completed successfully")
    except KeyboardInterrupt:
        LOGGER.warning("Processing interrupted by user")
        sys.exit(1)
    except Exception as e:
        LOGGER.error(f"Processing failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
