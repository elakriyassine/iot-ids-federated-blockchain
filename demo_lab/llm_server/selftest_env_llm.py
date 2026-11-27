r"""
Self-test of the LLM server, run with env_llm (transformers + llama_cpp), offline:

    $env:PYTHONDONTWRITEBYTECODE='1'; C:\PFE_IOT\env_llm\Scripts\python.exe -B demo_lab\llm_server\selftest_env_llm.py [--generate]

1. chat_prompt() (pure Python) == tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
   with the tokenizer of the merged model (= tokenizer of the NB08b adapter), for the 3 audiences and 2 fact sets;
2. Engine.prompt_ids() (llama.cpp tokens, corrected) == HF token ids of the same string, for the same 6 prompts;
3. --generate: one LIVE expert report through Engine.stream (timings printed).
Prints one line per check and « SELFTEST: n/n PASS » or stops at the first failure.
"""
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from demo_lab.llm_server import nb08b_prompt as P  # noqa: E402
from src_fl.mitre import technique  # noqa: E402  (table MITRE unique)

DNS_ID, DNS_NOM = technique("DNS_SPOOFING")

# Cache LLM partage, LECTURE SEULE : meme regle que config.paths.LLM_CACHE (surcharge PFE_LLM_CACHE)
MERGED_DIR = Path(os.environ.get("PFE_LLM_CACHE") or r"C:\PFE_IOT\llm_cache") / "merged" / "tinyllama_nb08b_merged"
FACTS = [
    {"class_name": "DNS_SPOOFING", "confidence": 0.9412, "mitre_id": DNS_ID, "mitre_name": DNS_NOM,
     "top_features": ["IAT", "Tot sum", "Header_Length", "Protocol Type", "Rate"], "key_timestep": 9,
     "fl_state": "demo_lab simulation, rounds 10 / 10, defense Vote + trust (règles du projet), attackers jetson "
                 "(sign-flip (mise à jour × −k) from R4); rejected: jetson in R4, R5; excluded: jetson at R9",
     "proof_state": "simulation ledger 10 blocks, intact, last Merkle root 0f1e2d3c4b5a6978…; validated Docker run: "
                    "Besu not read (NOT CONFIRMED)"},
    {"class_name": "BENIGN", "confidence": 0.9731, "mitre_id": None, "mitre_name": None, "top_features": [],
     "key_timestep": None, "fl_state": None, "proof_state": None},
]


def main():
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(str(MERGED_DIR), local_files_only=True)
    from demo_lab.llm_server import gguf_engine
    eng = gguf_engine.Engine()
    n = 0
    for facts in FACTS:
        for aud in P.AUDIENCES:
            f = P.validate(facts, aud)
            ref = tok.apply_chat_template(P.messages(f, aud), tokenize=False, add_generation_prompt=True)
            mine = P.chat_prompt(f, aud)
            assert mine == ref, (facts["class_name"], aud, mine[-80:], ref[-80:])
            n += 1
            print(f"[PASS] {n:2d}. template {facts['class_name']}/{aud}: chat_prompt == apply_chat_template "
                  f"({len(mine)} chars)", flush=True)
            hf_ids = tok(ref)["input_ids"]
            cpp = eng.prompt_ids(f, aud)
            assert cpp == hf_ids, (facts["class_name"], aud, len(cpp), len(hf_ids))
            n += 1
            print(f"[PASS] {n:2d}. ids {facts['class_name']}/{aud}: llama.cpp corrected == HF ({len(cpp)} ids)",
                  flush=True)
    if "--generate" in sys.argv:
        st = {}
        text = "".join(eng.stream(P.validate(FACTS[0], "expert"), "expert", st))
        assert text.strip() and st["new_tokens"] > 0, st
        n += 1
        print(f"[PASS] {n:2d}. generation: {st['new_tokens']} tokens in {st['seconds']:.1f} s, first token "
              f"{st['first_token_seconds']:.2f} s, finish {st['finish']}, MITRE {P.mitre_check(text, DNS_ID)}",
              flush=True)
        print(text)
    print(f"SELFTEST: {n}/{n} PASS · {eng.health()['description']} · GGUF {eng.gguf_sha256}")


if __name__ == "__main__":
    main()
