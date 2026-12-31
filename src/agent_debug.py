import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

# Add repository root to sys.path so `python3 ./src/agent_debug.py` resolves `src.*` imports.
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.tools_io import list_files, read_log_file  # noqa: E402

# OpenAI-compatible llama-server endpoint and safety/runtime bounds.
LLM_URL = os.getenv("LLM_URL", "http://127.0.0.1:8080/v1/chat/completions")
MODEL_NAME = os.getenv("MODEL_NAME", "qwen2.5-coder-3b-instruct")
MAX_ROUNDS = int(os.getenv("MAX_ROUNDS", "6"))  # Guard against infinite tool-call loops.
TIMEOUT_SEC = int(os.getenv("LLM_TIMEOUT", "120"))
TOOLS_SCHEMA_PATH = Path(__file__).resolve().parent / "tools_schema.json"

# Map tool names declared in JSON schema to executable Python functions.
TOOL_MAP = {
    "list_files": list_files,
    "read_log_file": read_log_file,
}


def load_tools_schema(schema_path: Path = TOOLS_SCHEMA_PATH) -> list[dict]:
    """Load tool schemas from JSON and validate consistency with TOOL_MAP at startup."""
    try:
        raw = schema_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except FileNotFoundError as e:
        raise RuntimeError(f"Missing tools schema file: {schema_path}") from e
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Invalid JSON in {schema_path}: {e}") from e

    if not isinstance(data, list) or not data:
        raise RuntimeError(f"Tools schema in {schema_path} must be a non-empty JSON list.")

    # Verify each tool entry follows the OpenAI function-tool format and has a backing handler.
    schema_names: list[str] = []
    for idx, item in enumerate(data):
        if not isinstance(item, dict) or item.get("type") != "function":
            raise RuntimeError(f"Invalid tool entry at index {idx} in {schema_path}.")
        fn = item.get("function") or {}
        name = fn.get("name")
        if not isinstance(name, str) or not name.strip():
            raise RuntimeError(f"Missing function name at index {idx} in {schema_path}.")
        schema_names.append(name)

    missing_in_map = [name for name in schema_names if name not in TOOL_MAP]
    if missing_in_map:
        raise RuntimeError(
            f"Tools in {schema_path} missing from TOOL_MAP: {', '.join(missing_in_map)}"
        )

    return data


# Load once at module initialization to fail fast on schema/mapping mismatches.
TOOLS = load_tools_schema()


def call_llm(messages: list[dict], use_tools: bool = True) -> dict:
    """Send conversation to llama-server; enable tools during agent rounds, disable on final summary."""
    payload: dict = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": 0.0,  # Keep deterministic for A/B debugging and tool-call stability.
        "max_tokens": 800,
    }
    if use_tools:
        payload["tools"] = TOOLS
        payload["tool_choice"] = "auto"

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        LLM_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code} from {LLM_URL}: {body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Cannot reach {LLM_URL}: {e.reason}") from e


def run_tool(name: str, raw_args: str) -> str:
    """Execute a registered tool safely and return JSON error payloads so the model can recover."""
    fn = TOOL_MAP.get(name)
    if fn is None:
        return json.dumps({"error": f"Unknown tool: {name}"}, ensure_ascii=False)

    # OpenAI-compatible servers typically serialize tool arguments as a JSON string.
    try:
        args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
    except json.JSONDecodeError as e:
        return json.dumps({"error": f"Invalid JSON args: {e}"}, ensure_ascii=False)

    try:
        result = fn(**args)
    except TypeError as e:
        return json.dumps({"error": f"Bad arguments for {name}: {e}"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"Tool {name} failed: {e}"}, ensure_ascii=False)

    return json.dumps(result, ensure_ascii=False) if not isinstance(result, str) else result


def _extract_fallback_tool_calls(content: str) -> list[dict]:
    """Parse one or more JSON tool-call objects emitted inside message.content."""
    text = (content or "").strip()
    if not text:
        return []

    # Strip Markdown code fences before scanning for JSON objects.
    cleaned = re.sub(r"```(?:json)?\s*|\s*```", "", text).strip()

    candidates: list[str] = []
    decoder = json.JSONDecoder()
    idx = 0
    length = len(cleaned)
    while idx < length:
        brace = cleaned.find("{", idx)
        if brace == -1:
            break
        try:
            obj, end_idx = decoder.raw_decode(cleaned, brace)
            if isinstance(obj, dict) and isinstance(obj.get("name"), str) and "arguments" in obj:
                candidates.append(json.dumps(obj, ensure_ascii=False))
            idx = end_idx
        except json.JSONDecodeError:
            idx = brace + 1

    calls: list[dict] = []
    for i, raw_obj in enumerate(candidates, start=1):
        parsed = json.loads(raw_obj)
        args = parsed.get("arguments")
        if not isinstance(args, dict):
            args = {}
        calls.append(
            {
                "id": f"fallback_call_{i}",
                "type": "function",
                "function": {
                    "name": parsed["name"],
                    "arguments": json.dumps(args, ensure_ascii=False),
                },
            }
        )
    return calls


def chat_with_tools(user_prompt: str) -> str:
    """Run the tool-calling loop up to MAX_ROUNDS and return the final diagnostic answer."""
    messages = [
        {
            "role": "system",
            "content": (
                "You are a debugging assistant. Use list_files and read_log_file "
                "to inspect logs before concluding. Be concise and cite the suspicious function."
                "If a tool returns an access-denied error, report it directly to the user "
                "instead of reading unrelated files."
            ),
        },
        {"role": "user", "content": user_prompt},
    ]

    for round_idx in range(1, MAX_ROUNDS + 1):
        res = call_llm(messages, use_tools=True)
        choices = res.get("choices") or []
        if not choices:
            return f"[WARN] Empty choices in round {round_idx}: {json.dumps(res, ensure_ascii=False)}"

        msg = choices[0].get("message") or {}
        tool_calls = msg.get("tool_calls") or []

        # Fallback for llama-server builds that emit JSON tool calls inside `content`.
        if not tool_calls:
            fallback_calls = _extract_fallback_tool_calls(msg.get("content") or "")
            if fallback_calls:
                print(
                    f"[round {round_idx}] fallback parsed {len(fallback_calls)} tool call(s)",
                    file=sys.stderr,
                )
                tool_calls = fallback_calls
                msg = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": tool_calls,
                }

        # Branch 1: Execute requested tools and append role="tool" results to the transcript.
        if tool_calls:
            messages.append(msg)
            for tc in tool_calls:
                tc_id = tc.get("id", f"call_{round_idx}")
                fn_obj = tc.get("function") or {}
                fn_name = fn_obj.get("name", "")
                fn_args = fn_obj.get("arguments", "{}")
                # Write tool traces to stderr so stdout stays clean for piping/capture.
                print(f"[round {round_idx}] tool_call: {fn_name}({fn_args})", file=sys.stderr)

                tool_output = run_tool(fn_name, fn_args)
                print(f"[round {round_idx}] tool_output: {tool_output}", file=sys.stderr)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": fn_name,
                        "content": tool_output,
                    }
                )
            continue

        # Branch 2: No tool calls returned; emit final content (with reasoning fallback if present).
        content = (msg.get("content") or "").strip()
        reasoning = (msg.get("reasoning_content") or "").strip()
        if content:
            return content
        if reasoning:
            return f"[reasoning_content]\n{reasoning}"

        # If tools already executed but the server returned empty content, force one summary call.
        if len(messages) > 2:
            summary_messages = list(messages) + [
                {
                    "role": "user",
                    "content": (
                        "Based strictly on the tool outputs above, summarize the findings, "
                        "mention any access-denied errors, and cite the suspicious function."
                    ),
                }
            ]
            res_sum = call_llm(summary_messages, use_tools=False)
            msg_sum = ((res_sum.get("choices") or [{}])[0]).get("message") or {}
            content_sum = (msg_sum.get("content") or "").strip()
            if content_sum:
                return content_sum

        return f"[WARN] Model returned empty content in round {round_idx}."

    # Max rounds reached: force a single summary turn with tools disabled.
    messages.append(
        {
            "role": "user",
            "content": "Summarize the findings and suspicious function now based on the tool outputs above.",
        }
    )
    res = call_llm(messages, use_tools=False)
    msg = ((res.get("choices") or [{}])[0]).get("message") or {}
    return (msg.get("content") or "").strip() or "[WARN] Reached MAX_ROUNDS with empty summary."


def main() -> None:
    """CLI entrypoint: use argv prompt if provided, otherwise run the default log triage prompt."""
    if len(sys.argv) > 1:
        prompt = " ".join(sys.argv[1:]).strip()
    else:
        prompt = "Kiểm tra thư mục logs và đọc file log để khoanh vùng hàm nghi vấn gây crash."

    answer = chat_with_tools(prompt)
    print(answer)


if __name__ == "__main__":
    main()