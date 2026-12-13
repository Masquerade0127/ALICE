# ALICE - local AI C++ lab

A local AI assistant and engineering lab, focus on deploying, optimizing and integrating Large Language Models (LLMs) in C/C++ on Linux/WSL2 with NVIDIA hardware acceleration.

## Hardware & System Environment
- **Laptop:** HP Victus 16 (11th Gen Intel Core i7, 8GB RAM)
- **GPU:** NVIDIA GeForce RTX 3050 Ti Laptop GPU (4GB VRAM), ~3,28GB free)
- **OS:** Ubuntu 24.04 LTS on WSL2
- **Inference Engine:** `llama.cpp` compiled from source with `-DGGML_CUDA=ON` (throttled with `-j 2` to prevent peak RAM OOM during compilation )
