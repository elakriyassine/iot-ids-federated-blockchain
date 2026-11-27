"""
Client of the LLM v2 server for the incident report shown as it is generated. Standard library only, 127.0.0.1.

stream_report(entree, on_section) -> the same dict as POST /rapport_v2 (src_fl.demo_v2.generer_llm_v2), after calling
on_section(name, text) for each LLM section as soon as the server has generated it (POST /rapport_v2_flux). A server
started without streaming answers 404 to that path: the full report is then requested from /rapport_v2 (no progress).
"""
import http.client
import json
from http import HTTPStatus

from src_fl import demo_v2

TIMEOUT_S = 600.0


class NotStreamed(Exception):
    pass


def _post(path: str, entree: dict, timeout: float):
    c = http.client.HTTPConnection(demo_v2.LLM_HOTE, demo_v2.LLM_PORT, timeout=timeout)
    c.request("POST", path, body=json.dumps({"entree": entree}).encode("utf-8"),
              headers={"Content-Type": "application/json"})
    return c, c.getresponse()


def stream_report(entree: dict, on_section=None, timeout: float = TIMEOUT_S) -> dict:
    c, r = _post("/rapport_v2_flux", entree, timeout)
    try:
        if r.status == HTTPStatus.NOT_FOUND:
            r.read()
            raise NotStreamed()
        if r.status != HTTPStatus.OK:
            raise RuntimeError(json.loads(r.read().decode("utf-8")).get("error", f"HTTP {r.status}"))
        while True:
            line = r.readline()
            if not line:
                raise RuntimeError("flux interrompu")
            msg = json.loads(line.decode("utf-8"))
            if "section" in msg and on_section is not None:
                on_section(msg["section"], msg["texte"])
            elif "final" in msg:
                return msg["final"]
            elif "error" in msg:
                raise RuntimeError(msg["error"])
    except NotStreamed:
        return demo_v2.generer_llm_v2(entree, timeout)
    finally:
        c.close()
