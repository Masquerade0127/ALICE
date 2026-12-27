import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

URL = "http://127.0.0.1:8080/v1/chat/completions"
RAG_URL = "http://127.0.0.1:8000/rag/ask"
RAG_TIMEOUT_S = 30  # Allow headroom for embedding cold starts


def fetch_rag_context(file_path, timeout_s=RAG_TIMEOUT_S):
    path = Path(file_path)
    topic = path.stem.replace("_", " ")
    question = f"Coding rules for {path.name} ({topic}): C and Java"
    req = urllib.request.Request(
        RAG_URL,
        data=json.dumps({"question": question}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"[RAG] Request to {RAG_URL} failed ({exc}); falling back without RAG\n--")
        return []

    sources = data.get("sources") or []
    if not sources:
        print("[RAG] No matching chunks under MAX_DISTANCE; proceeding without RAG\n--")
        return []

    labels = []
    for item in sources:
        src = item.get("source", "unknown")
        chunk = item.get("chunk", "?")
        dist = item.get("distance")
        dist_str = f"{dist:.4f}" if isinstance(dist, (int, float)) else "n/a"
        labels.append(f"{src}#{chunk} (d={dist_str})")
    print(f"[RAG] Hit {len(sources)} source(s): {', '.join(labels)}\n--")
    return sources


def build_rag_block(sources):
    if not sources:
        return ""

    lines = [
        "Internal coding rules (apply every rule strictly and keep "
        "[source#chunk] citations when used):"
    ]
    for item in sources:
        src = item.get("source", "unknown")
        chunk = item.get("chunk", "?")
        text = (item.get("text") or "").strip()
        lines.append(f"- [{src}#{chunk}] {text}")
    return "\n".join(lines)


def analyze_code(file_path, use_rag=True):
    with open(file_path, "r", encoding="utf-8") as f:
        code = f.read()

    rag_sources = fetch_rag_context(file_path) if use_rag else []
    rag_block = build_rag_block(rag_sources)

    user_content = f"Phân tích file `{file_path}`:\n```c\n{code}\n```"
    if rag_block:
        # Append to user content to keep the system prompt KV cache intact
        user_content = f"{user_content}\n\n{rag_block}"

    payload = {
        "model": "qwen2.5-coder-3b-instruct",
        "messages": [
            {
                "role": "system",
                "content": "Bạn là chuyên gia C/C++. Hãy chỉ ra ngắn gọn các lỗi bộ nhớ/bảo mật trong đoạn code và đưa ra bản sửa an toàn, sau đó viết lại theo code java.",
            },
            {
                "role": "user",
                "content": user_content,
            },
        ],
        "temperature": 0.0,
        "max_tokens": 1024,
        "seed": 42,
        "stream": True,
        "stream_options": {"include_usage": True},
    }

    req = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    finish_reason = None
    usage = {}
    timings = {}

    with urllib.request.urlopen(req) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8").strip()
            if not line or not line.startswith("data:"):
                continue

            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break

            chunk = json.loads(data_str)
            choices = chunk.get("choices", [])
            if choices:
                choice = choices[0]
                text = choice.get("delta", {}).get("content")
                if text:
                    print(text, end="", flush=True)
                if choice.get("finish_reason") is not None:
                    finish_reason = choice.get("finish_reason")

            if chunk.get("usage"):
                usage = chunk["usage"]
            if chunk.get("timings"):
                timings = chunk["timings"]

    print("\n--")
    print("finish_reason: ", finish_reason)

    if usage:
        print(
            f"tokens: prompt={usage.get('prompt_tokens')},"
            f"output: {usage.get('completion_tokens')}"
        )
    if timings:
        cache_n = timings.get("cache_n")
        prompt_n = timings.get("prompt_n")

        cache_info = (
            f" (cache={cache_n}, new={prompt_n})"
            if cache_n is not None and prompt_n is not None
            else ""
        )
        print(
            f"speed: pp={timings.get('prompt_per_second', 0):.1f} t/s{cache_info}, "
            f"tg={timings.get('predicted_per_second', 0):.1f} t/s"
        )


if __name__ == "__main__":
    # Support --no-rag for quick A/B comparison
    raw_args = sys.argv[1:]
    use_rag = "--no-rag" not in raw_args
    args = [arg for arg in raw_args if arg != "--no-rag"]

    if len(args) < 1:
        print("Usage: python3 src/analyze_bug.py <path_to_c_file> [--no-rag]")
        sys.exit(1)
    analyze_code(args[0], use_rag=use_rag)