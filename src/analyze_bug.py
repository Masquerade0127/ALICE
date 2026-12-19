import json;
import sys;
import urllib.request;

URL = "http://127.0.0.1:8080/v1/chat/completions";

def analyze_code(file_path):
    with open(file_path, "r", encoding="utf-8") as f:
        code = f.read();
    
    payload ={
        "model": "qwen2.5-coder-3b-instruct",
        "messages": [
            {
                "role": "system",
                "content": "Bạn là chuyên gia C/C++. Hãy chỉ ra ngắn gọn các lỗi bộ nhớ/bảo mật trong đoạn code và đưa ra bản sửa an toàn, sau đó viết lại theo code java."
            },
            {
                "role": "user",
                "content": f"Phân tích file `{file_path}`:\n```c\n{code}\n```"
            }
        ],
        "temperature": 0.2,
        "max_tokens": 1024,
        "seed": 42,
        "stream": True,
        "stream_options": {"include_usage": True}
    }

    req = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    finish_reason = None;
    usage = {};
    timings = {};

    with urllib.request.urlopen(req) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8").strip();
            if not line or not line.startswith("data:"):
                continue

            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break;

            chunk = json.loads(data_str);
            choices = chunk.get("choices", []);
            if choices:
                choice = choices[0];
                text = choice.get("delta", {}).get("content");
                if text:
                    print(text, end="", flush=True);
                if choice.get("finish_reason") is not None:
                    finish_reason = choice.get("finish_reason");

            if chunk.get("usage"):
                usage = chunk["usage"];
            if chunk.get("timings"):
                timings = chunk["timings"];

    print("\n--");
    print("finish_reason: ", finish_reason);

    if usage:
        print(
            f"tokens: prompt={usage.get('prompt_tokens')},"
            f"output: {usage.get('completion_tokens')}"
        );
    if timings:
        cache_n = timings.get("cache_n");
        prompt_n = timings.get("prompt_n");

        cache_info = (
            f" (cache={cache_n}, new={prompt_n})"
            if cache_n is not None and prompt_n is not None
            else ""
        )
        print(
            f"speed: pp={timings.get('prompt_per_second', 0):.1f} t/s{cache_info}, "
            f"tg={timings.get('predicted_per_second', 0):.1f} t/s"
        );


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Cách dùng: python3 src/analyze_bug.py <đường_dẫn_file_c>");
        sys.exit(1)
    analyze_code(sys.argv[1]);