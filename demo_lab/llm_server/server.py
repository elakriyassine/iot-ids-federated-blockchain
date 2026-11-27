r"""
LIVE SOC report server: TinyLlama-1.1B-Chat + LoRA adapter (merged), quantized GGUF with llama.cpp, on CPU.
Standard library HTTP (http.server); the model is in gguf_engine.py (--modele nb08b, default) or engine_v2.py
(--modele v2_rev3 : LLM v2, hybrid report of src_fl.llm_rapports.generer_v2); llama_cpp, no torch at run time.

Started BY HAND (start_llm.ps1, Python of C:\PFE_IOT\env_llm), never by demo_lab. Listens on 127.0.0.1:18504 only.
The model is loaded once, offline, BEFORE the port opens (closed port = not ready).

  GET  /health    {"status": "ok", "modele": "nb08b"|"v2_rev3", "description", "format", "gguf_sha256",
                   "adapter_sha256", "provenance_ok", ..., "busy": bool}
  POST /generate  JSON {"facts": {...}, "audience": "expert"|"manager"|"novice"}
                  -> 200 text/plain, Transfer-Encoding: chunked, text pieces as they are produced, then one final
                     record STATS_SEP + JSON {prompt_tokens, new_tokens, seconds, first_token_seconds, tokens_per_s,
                     finish} (or STATS_SEP + {"error": ...} if generation failed mid-stream)
                  -> 400 bad request, 409 busy (one generation at a time), 413 body too large
  POST /rapport_v2  (--modele v2_rev3 only) JSON {"entree": {...}} (src_fl.rapports.construire_entree)
                  -> 200 JSON {texte, sections, etapes, controle, contenu_llm, jetons_generes, duree_s, llm}
                  -> 400 bad request, 404 other model, 409 busy, 413 body too large
  POST /rapport_v2_flux  (--modele v2_rev3 only) same request; 200 application/x-ndjson, chunked: one line
                  {"section": name, "texte": ...} as soon as each LLM section is generated (same generation as
                  /rapport_v2: generer_v2 unchanged), then {"final": <same JSON as /rapport_v2>} or {"error": ...}
Prompt = NB08b template filled with the received facts only (nb08b_prompt.py), or the v2 prompt of
src_fl.rapports_v2 (v2_rev3). Greedy decoding, fixed seed.
"""
import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.dont_write_bytecode = True
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from demo_lab.llm_server import nb08b_prompt as P  # noqa: E402

HOST, PORT = "127.0.0.1", 18504
MAX_BODY = 16 * 1024
MODELES = ("nb08b", "v2_rev3")
STATS_SEP = "\x1e"
CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    engine = None                      # gguf_engine.Engine: health(), stream() ; engine_v2.EngineV2: health(), rapport()
    gen_lock = threading.Lock()

    def log_message(self, fmt, *args):  # one short line per request
        sys.stderr.write("[llm_server] " + (fmt % args) + "\n")

    def handle(self):
        try:
            super().handle()
        except CLIENT_GONE:                # the client closed the connection: nothing to answer
            self.close_connection = True

    def _json(self, code: int, obj: dict):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _chunk(self, text: str):
        data = text.encode("utf-8")
        if data:
            self.wfile.write(f"{len(data):X}\r\n".encode("ascii") + data + b"\r\n")
            self.wfile.flush()

    def do_GET(self):
        if self.path != "/health":
            return self._json(404, {"error": "not found"})
        self._json(200, {"status": "ok", "modele": getattr(self.engine, "modele", "nb08b"), **self.engine.health(),
                         "busy": self.gen_lock.locked()})

    def _rapport_v2_flux(self, entree):
        """Sections sent as they are generated (chunked NDJSON), then the full result."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            rep = self.engine.rapport(entree, on_section=lambda name, texte: self._chunk(
                json.dumps({"section": name, "texte": texte}) + "\n"))
            self._chunk(json.dumps({"final": rep}) + "\n")
        except CLIENT_GONE:
            raise
        except Exception as ex:
            self._chunk(json.dumps({"error": f"{type(ex).__name__}: {ex}"}) + "\n")
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def _rapport_v2(self, n, flux=False):
        try:
            entree = json.loads(self.rfile.read(n).decode("utf-8"))["entree"]
            assert isinstance(entree, dict) and {"alerte", "classe_predite", "score", "top_features"} <= set(entree)
        except Exception as ex:
            return self._json(400, {"error": f"{type(ex).__name__}: {ex}"})
        if not self.gen_lock.acquire(blocking=False):
            return self._json(409, {"error": "busy: one generation at a time"})
        try:
            if flux:
                try:
                    return self._rapport_v2_flux(entree)
                except CLIENT_GONE:
                    self.close_connection = True
                    return None
            rep = self.engine.rapport(entree)
        except Exception as ex:
            return self._json(500, {"error": f"{type(ex).__name__}: {ex}"})
        finally:
            self.gen_lock.release()
        return self._json(200, rep)

    def do_POST(self):
        v2 = getattr(self.engine, "modele", "nb08b") == "v2_rev3"
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.close_connection = True
            return self._json(400, {"error": "bad Content-Length"})
        v2_paths = ("/rapport_v2", "/rapport_v2_flux")
        if self.path not in ("/generate", *v2_paths) or (self.path in v2_paths) != v2:
            if 0 < n <= MAX_BODY:
                self.rfile.read(n)                     # body read and discarded: the answer always reaches the client
            else:
                self.close_connection = True
            return self._json(404, {"error": "not found" if self.path not in ("/generate", *v2_paths) else
                                    f"{self.path} not served by model {getattr(self.engine, 'modele', 'nb08b')}"})
        if n <= 0 or n > MAX_BODY:
            return self._json(413 if n > MAX_BODY else 400, {"error": "body size"})
        if v2:
            return self._rapport_v2(n, flux=self.path == "/rapport_v2_flux")
        try:
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            audience = req.get("audience")
            facts = P.validate(req.get("facts"), audience)
        except Exception as ex:
            return self._json(400, {"error": f"{type(ex).__name__}: {ex}"})
        if not self.gen_lock.acquire(blocking=False):
            return self._json(409, {"error": "busy: one generation at a time"})
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            stats = {}
            gen = self.engine.stream(facts, audience, stats)
            try:
                for piece in gen:
                    self._chunk(piece)
                stats["tokens_per_s"] = round(stats["new_tokens"] / max(stats["seconds"], 1e-9), 2)
                tail = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in stats.items()}
            except CLIENT_GONE:
                raise                      # client pressed « ⏹ Arrêter » or went away: gen.close() stops llama.cpp
            except Exception as ex:
                tail = {"error": f"{type(ex).__name__}: {ex}"}
            finally:
                gen.close()
            self._chunk(STATS_SEP + json.dumps(tail))
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except CLIENT_GONE:
            self.close_connection = True
        finally:
            self.gen_lock.release()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gguf", default=None, help="GGUF file (default: gguf_engine.DEFAULT_GGUF)")
    ap.add_argument("--threads", type=int, default=4, help="CPU threads (default: 4 physical cores)")
    ap.add_argument("--modele", choices=MODELES, default="nb08b",
                    help="nb08b (LLM actuel, rapports par audience) or v2_rev3 (LLM v2 FIX 4c, rapport hybride)")
    a = ap.parse_args()
    if a.modele == "v2_rev3":
        from demo_lab.llm_server import engine_v2
        print("[llm_server] loading LLM v2 (TinyLlama + LoRA FIX 4c, GGUF Q8_0, llama.cpp, offline)...", flush=True)
        Handler.engine = engine_v2.EngineV2(a.threads)
    else:
        from demo_lab.llm_server import gguf_engine
        print("[llm_server] loading TinyLlama + LoRA NB08b (merged, GGUF, llama.cpp, offline)...", flush=True)
        Handler.engine = gguf_engine.Engine(a.gguf or gguf_engine.DEFAULT_GGUF, a.threads)
    h = Handler.engine.health()
    print(f"[llm_server] {h['description']}", flush=True)
    print(f"[llm_server] GGUF {h['gguf_sha256'][:16]}… · adapter {h['adapter_sha256'][:16]}… · provenance "
          f"{'ok' if h['provenance_ok'] and h['adapter_matches_provenance'] else 'NOT CONFIRMED'} · ready in "
          f"{h['load_seconds']:.1f} s · http://{HOST}:{PORT}/health", flush=True)
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
