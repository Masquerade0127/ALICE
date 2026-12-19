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