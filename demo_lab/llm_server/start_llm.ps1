# Starts the LIVE LLM server of demo_lab BY HAND (demo_lab never starts it).
# TinyLlama-1.1B-Chat + adaptateur LoRA NB08b (fusionné), quantifié GGUF Q8_0 avec llama.cpp, sur CPU.
# Python of C:\PFE_IOT\env_llm, offline, no .pyc. Listens on 127.0.0.1:18504 only. Stop with Ctrl+C.
# Ready when http://127.0.0.1:18504/health answers {"status": "ok", ...}; then start demo_lab.
$ErrorActionPreference = "Stop"
$py = "C:\PFE_IOT\env_llm\Scripts\python.exe"
$server = Join-Path $PSScriptRoot "server.py"
if (-not (Test-Path $py)) { throw "env_llm introuvable : $py" }
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:HF_HUB_OFFLINE = "1"
& $py -B $server @args
