r"""
TinyLlama-1.1B-Chat + LoRA NB08b adapter (merged), quantized GGUF with llama.cpp, on CPU. Runs ONLY in
C:\PFE_IOT\env_llm (llama_cpp is imported in Engine.__init__); demo_lab never imports this module.

Files (outside the project):
  GGUF        C:\PFE_IOT\llm_cache\merged\tinyllama_nb08b_q8_0.gguf
  provenance  same name + .provenance.json (base, adapter SHA-256, merged files, llama.cpp commit, GGUF SHA-256)
The adapter is only READ in place (models/.../final_adapter) to recompute its SHA-256 for /health.

Prompt: chat_prompt() of nb08b_prompt (NB08b template, pure Python), tokenized by llama.cpp then corrected to the HF ids
(fix_llama_cpp_ids), passed as a LIST of ids to create_completion (no BOS added for a list). Greedy decoding.
"""
import hashlib
import json
import os
import time
from pathlib import Path

from demo_lab.llm_server import nb08b_prompt as P

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ADAPTER_FILE = (PROJECT_ROOT / "models" / "tinyllama_ids_adapter_v2" / "tinyllama_ids_lora_v2" / "final_adapter"
                / "adapter_model.safetensors")
# Cache LLM partage, LECTURE SEULE : meme regle que config.paths.LLM_CACHE (surcharge PFE_LLM_CACHE)
LLM_CACHE = Path(os.environ.get("PFE_LLM_CACHE") or r"C:\PFE_IOT\llm_cache")
DEFAULT_GGUF = LLM_CACHE / "merged" / "tinyllama_nb08b_q8_0.gguf"
N_CTX, N_BATCH = 2048, 512
FILE_TYPES = {"0": "F32", "1": "F16", "7": "Q8_0", "15": "Q4_K_M", "32": "BF16"}   # GGUF general.file_type


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def provenance_path(gguf: Path) -> Path:
    return gguf.with_name(gguf.stem + ".provenance.json")


class Engine:
    def __init__(self, gguf: Path = DEFAULT_GGUF, threads: int = 4):
        import llama_cpp
        from llama_cpp import Llama
        t0 = time.perf_counter()
        self.gguf, self.threads = Path(gguf), int(threads)
        self.gguf_bytes = self.gguf.stat().st_size
        self.gguf_sha256 = sha256(self.gguf)
        pp = provenance_path(self.gguf)
        self.provenance = json.loads(pp.read_text(encoding="utf-8")) if pp.is_file() else None
        self.adapter_sha256 = sha256(ADAPTER_FILE)
        prov = self.provenance or {}
        self.provenance_ok = bool(prov) and prov.get("gguf_sha256") == self.gguf_sha256
        self.adapter_matches_provenance = bool(prov) and prov.get("adapter_sha256") == self.adapter_sha256
        self.llm = Llama(model_path=str(self.gguf), n_ctx=N_CTX, n_threads=self.threads, n_batch=N_BATCH, seed=P.SEED,
                         last_n_tokens_size=N_CTX, verbose=False)   # last_n_tokens_size = n_ctx: repeat_last_n -1
        self.format = FILE_TYPES.get(str(self.llm.metadata.get("general.file_type")), "inconnu")
        self.bos, self.eos = self.llm.token_bos(), self.llm.token_eos()
        if self.llm.detokenize([P.SPM_SPACE_ID]) != b" ":
            raise RuntimeError("vocabulary differs from TinyLlama's: the prompt correction would be wrong")
        self.llama_cpp_version = llama_cpp.__version__
        self.load_seconds = time.perf_counter() - t0

    def health(self) -> dict:
        prov = self.provenance or {}
        return {"description": P.describe(self.format), "base_model": prov.get("base_model"),
                "base_revision": prov.get("base_revision"), "format": self.format, "gguf": str(self.gguf),
                "gguf_bytes": self.gguf_bytes, "gguf_sha256": self.gguf_sha256, "adapter_sha256": self.adapter_sha256,
                "provenance_ok": self.provenance_ok, "adapter_matches_provenance": self.adapter_matches_provenance,
                "llama_cpp_commit": prov.get("llama_cpp_commit"), "llama_cpp_python": self.llama_cpp_version,
                "threads": self.threads, "n_ctx": N_CTX, "load_seconds": round(self.load_seconds, 2),
                "params": dict(P.COMPLETION_PARAMS)}

    def prompt_ids(self, facts: dict, audience: str) -> list:
        body = self.llm.tokenize(P.chat_prompt(facts, audience).encode("utf-8"), add_bos=False, special=True)
        return P.fix_llama_cpp_ids(body, self.bos, self.eos)

    def stream(self, facts: dict, audience: str, stats: dict):
        """Yields text pieces as they are produced. stats receives prompt_tokens, new_tokens, seconds,
        first_token_seconds, finish. Closing the generator (client gone, « ⏹ Arrêter ») stops the generation."""
        from llama_cpp import StoppingCriteriaList
        ids = self.prompt_ids(facts, audience)
        sampled = []   # one call per sampled token, incl. the last one (EOS, or the one past max_tokens) not returned

        def count(input_ids, logits):
            sampled.append(1)
            return False

        self.llm.reset()                   # every prompt evaluated in full (no KV reuse between requests)
        t0, first, finish = time.perf_counter(), None, None
        stats.update(prompt_tokens=len(ids), new_tokens=0, seconds=None, first_token_seconds=None, finish=None)
        gen = self.llm.create_completion(ids, stream=True, stopping_criteria=StoppingCriteriaList([count]),
                                       **P.COMPLETION_PARAMS)
        try:
            for chunk in gen:
                c = chunk["choices"][0]
                finish = c.get("finish_reason") or finish
                if c["text"]:
                    if first is None:
                        first = time.perf_counter() - t0
                    yield c["text"]
        finally:
            gen.close()
            n = len(sampled) - (1 if finish in ("stop", "length") else 0)
            stats.update(new_tokens=n, seconds=time.perf_counter() - t0, first_token_seconds=first,
                         finish=finish or "interrompu")
