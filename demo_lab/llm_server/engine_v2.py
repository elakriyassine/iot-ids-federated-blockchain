r"""
LLM v2 for the LIVE report server: TinyLlama + LoRA v2 adapter (merged), GGUF Q8_0, llama.cpp, CPU.
Runs ONLY in C:\PFE_IOT\env_llm (llama_cpp imported in EngineV2.__init__); demo_lab never imports this module.

GGUF and provenance: src_fl.llm_rapports.verifier_llm_v2 (SHA-256 of the GGUF == config/llm_v2_provenance.json,
otherwise the server does not start). Generation: src_fl.llm_rapports.generer_v2, the code of 08e (hybrid report:
DETECT written by the code, ANALYSIS / RESPOND / RECOVER by the LLM, headers imposed by the code, greedy decoding).
"""
import time

from src_fl import llm_rapports as L
from src_fl import rapports, rapports_v2


class EngineV2:
    modele = "v2_rev3"

    def __init__(self, threads: int = 4):
        import llama_cpp
        from llama_cpp import Llama
        t0 = time.perf_counter()
        self.gguf, self.info = L.verifier_llm_v2()          # raises if the GGUF differs from its provenance
        self.threads = int(threads)
        self.llm = Llama(model_path=str(self.gguf), n_ctx=L.N_CTX, n_threads=self.threads, n_batch=512,
                         seed=rapports.PARAMS_LLM["seed"], last_n_tokens_size=L.N_CTX, verbose=False)
        self.llama_cpp_version = llama_cpp.__version__
        self.load_seconds = time.perf_counter() - t0

    def health(self) -> dict:
        return {"modele": self.modele, "description": f"LLM v2 : {self.info['base_model']} + adaptateur FIX 4c "
                f"(époque {self.info['epoque']}), GGUF {self.info['format']}, llama.cpp",
                "base_model": self.info["base_model"], "base_revision": self.info["base_revision"],
                "chat_format": self.info["chat_format"], "format": self.info["format"], "gguf": str(self.gguf),
                "gguf_sha256": self.info["gguf_sha256"], "adapter_sha256": self.info["adapter_sha256"],
                "provenance_ok": True, "adapter_matches_provenance": True,
                "llama_cpp_commit": self.info["llama_cpp_commit"], "llama_cpp_python": self.llama_cpp_version,
                "threads": self.threads, "n_ctx": L.N_CTX, "load_seconds": round(self.load_seconds, 2),
                "params": dict(rapports.PARAMS_LLM)}

    def rapport(self, entree: dict, on_section=None) -> dict:
        """Hybrid report of one input (rapports.construire_entree), exactly as llm_rapports --modele v2_rev3.
        on_section(name, text): called after each LLM section (display as the report is generated); the model
        is wrapped by _Observer, which only reports each completion returned by llama.cpp (same call, same result)."""
        t0 = time.perf_counter()
        llm = self.llm if on_section is None else _Observer(self.llm, on_section)
        texte, sections, etapes = L.generer_v2(llm, entree, dict(rapports.PARAMS_LLM), self.info["chat_format"])
        return {"texte": texte, "sections": sections, "etapes": etapes,
                "controle": rapports.controle_sortie(texte, entree),
                "contenu_llm": rapports_v2.contenu_llm(sections, entree),
                "jetons_generes": sum(e["jetons_generes"] for e in etapes),
                "duree_s": round(time.perf_counter() - t0, 2), "llm": self.info}


class _Observer:
    """Same object as the Llama model for generer_v2 (attributes delegated); create_completion is the model's own call,
    its result is returned unchanged and its text (cleaned by rapports_v2.nettoyer, as in generer_v2) reported."""

    def __init__(self, llm, on_section):
        self._llm, self._on_section, self._k = llm, on_section, 0

    def __getattr__(self, name):
        return getattr(self._llm, name)

    def create_completion(self, *args, **kwargs):
        r = self._llm.create_completion(*args, **kwargs)
        name = rapports_v2.SECTIONS_LLM[min(self._k, len(rapports_v2.SECTIONS_LLM) - 1)]
        self._k += 1
        self._on_section(name, rapports_v2.nettoyer(r["choices"][0]["text"]))
        return r
