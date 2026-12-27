# ALICE - local AI C++ lab

A local AI assistant and engineering lab, focus on deploying, optimizing and integrating Large Language Models (LLMs) in C/C++ on Linux/WSL2 with NVIDIA hardware acceleration.

## Hardware & System Environment
- **Laptop:** HP Victus 16 (11th Gen Intel Core i7, 8GB RAM)
- **GPU:** NVIDIA GeForce RTX 3050 Ti Laptop GPU (4GB VRAM), ~3,28GB free)
- **OS:** Ubuntu 24.04 LTS on WSL2
- **Inference Engine:** `llama.cpp` compiled from source with `-DGGML_CUDA=ON` (throttled with `-j 2` to prevent peak RAM OOM during compilation )

## 2026-12-19: API Client & Streaming (`llama-server`)
- Model: `Qwen2.5-Coder-3B-Instruct` (`Q4_K_M`) on RTX 3050 Ti (WSL2 Ubuntu 24.04).
- Client: `src/analyze_bug.py` (Python stdlib `urllib`, SSE streaming, reads `usage` and `timings`).
- Observed performance:
  - Mostly uncached prompt (`cache=32, new=118`): `pp = 250.8 t/s`, `tg = 79.8 t/s`.
  - Prompt/KV cache hit (`cache=140, new=1`): `pp = 4.1 t/s` (skewed by slot setup overhead with only 1 new token), `tg = 81.2 t/s`.
- Empirical notes on the 3B model:
  - At `temperature = 0.2`, outputs still vary across runs due to sampling (the same prompt produced 3 different fix strategies).
  - Catches basic bugs but still introduces subtle issues without verification: off-by-one check (`> 16` instead of `>= 16`), missing `free()` on the normal path, and hallucinations/repetition when also translating to Java (`\0` appended to `String`, confusing GC with `delete`/`free`).

## 2026-12-20: Project 1 Wrap-Up & Quantization Comparison (`local-ai-cpp-lab`)
- Server launch (`Q8_0`, run from `~/ai-workspace`):
  - `./llama.cpp/build/bin/llama-server -m ./local-ai-cpp-lab/models/qwen2.5-coder-3b-instruct-q8_0.gguf -ngl 99 -c 4096 --port 8080 --host 127.0.0.1`
  - Runtime config: `n_slots = 4`, `n_ctx_slot = 4096`, `kv_unified = 'true'`, `graphs reused = 457`, `graph reallocs = 0 / 0`; VRAM usage `3459MiB / 4096MiB` (`nvidia-smi`, PID `28019`).
  - Non-fatal startup warnings: `common_fit_params` aborted because `-ngl 99` was explicitly set, no API key / open CORS on `127.0.0.1`, and `control-looking token: 128247 '</s>'` overridden.
- Benchmark (`python3 ./src/analyze_bug.py <sample>`):
  - `samples/unchecked_malloc.c` (`prompt=124, cache=0, new=124`):
    - `Q4_K_M`: `output=588`, `pp = 252.5 t/s`, `tg = 75.1 t/s`, `finish_reason: stop`.
    - `Q8_0`: `output=460`, `pp = 172.6 t/s`, `tg = 49.9 t/s`, `finish_reason: stop` (~32% slower `pp`, ~34% slower `tg`).
  - `samples/use_after_free.c` (`prompt=146, cache=54, new=92`):
    - `Q4_K_M`: `output=559`, `pp = 217.5 t/s`, `tg = 74.6 t/s`, `finish_reason: stop`.
    - `Q8_0`: `output=290`, `pp = 190.3 t/s`, `tg = 48.6 t/s`, `finish_reason: stop` (~13% slower `pp`, ~35% slower `tg`).
- Empirical comparison (`Q4_K_M` vs `Q8_0`):
  - `unchecked_malloc.c`: `Q4_K_M` caught the missing `NULL` check but flagged a false-positive `strcpy` buffer-size warning and copy-pasted C checks to Java (`new String("hello") == null`); `Q8_0` produced a cleaner C fix and correctly noted Java GC (no `free`), though it still wrote `new String(new char[32])` before overwriting with `"hello"` and drifted to English under `Giải thích Java`.
  - `use_after_free.c`: `Q4_K_M` named the bug but kept the UAF in C (checked `if (buf != NULL)` after `free(buf)` without assigning `buf = NULL`) and hallucinated an unused `Scanner` + `buf = null; // Free the memory` in Java; `Q8_0` avoided UAF by re-allocating after `free(buf)` (safe but redundant vs printing before `free`), inaccurately stated freed memory could be read by other programs, and omitted the Java section and `###` headings despite `finish_reason: stop`.
- Key takeaway: `Q8_0` fits in 4GB VRAM with noticeable reasoning gains over `Q4_K_M` at ~34–35% lower `tg`, but a 3B model still requires compiler/human verification for both code correctness and instruction adherence.

## 2026-12-27: RAG Integration & A/B Comparison (`alice-rag-api` + `local-ai-cpp-lab`)
- Architecture & client updates:
  - Backend: FastAPI RAG API on port `8000` backed by ChromaDB (`alice_docs`), feeding context from `alice-rag-api/data/docs/c_java_fix_rules.md` (chunked by heading via `app/ingest.py`).
  - Client: `src/analyze_bug.py` updated to query `/rag/ask` with timeout/fallback handling, `--no-rag` flag, and deterministic `temperature = 0.0` for A/B reproducibility.
- Data cleanup (root cause fix):
  - Observed stale retrieval (`project1_notes.md#1`, `d=0.8074`) polluting rule lookups even after moving the file to `data/archive/` and re-running `app/ingest.py` (`removed 0 stale`).
  - Verified with `app/check_chroma.py` that `project1_notes.md#0` and `#1` remained in `alice_docs`; deleted both stale IDs manually so only `c_java_fix_rules.md#0` and `#1` remain (`count=2`).
- Benchmark (`python3 src/analyze_bug.py samples/use_after_free.c`, `temperature = 0.0`):
  - **With RAG** (`c_java_fix_rules.md#0`, `d=0.6930`):
    - `prompt=308–323`, `output=700–702`, `pp=2152.3–2721.2 t/s`, `tg=75.8–76.4 t/s`, `finish_reason: stop`.
    - Accurate C/Java diagnosis and GC explanation; however, the 3B model still kept crash/print lines (`printf` / `System.out.println`) inside code blocks rather than deleting or relocating them.
  - **`--no-rag`**:
    - `prompt=145`, `output=503`, `pp=19.7 t/s` (`cache=139, new=6`), `tg=74.3 t/s`, `finish_reason: stop`.
    - Missing `buf = NULL;` guard after `free(buf);` in C; Java section drifted with unused `import java.io.IOException;`, fake `try/finally`, and incorrect GC/`new == null` reasoning.
- Known follow-ups:
  - Enforce `[source#chunk]` citations more strictly in model output.
  - Add a `/rag/retrieve` endpoint to avoid redundant LLM calls when the client only needs retrieved context.
  - Audit stale-ID deletion in `app/ingest.py` when source files are removed.