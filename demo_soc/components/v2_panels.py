"""Panels of the v2, display only, shared by demo_soc, demo_lab and the dashboard.

Every value comes from src_fl.demo_v2 / src_fl.runs_v2 (read, never written) and carries one of the seven provenance
labels of badges.py. The origin of each section of an incident report is shown separately: DETECT is written by the
code from verified facts; ANALYSIS / RESPOND / RECOVER are written by the LLM v2 (hybrid report) or by fixed
templates (template report, never presented as an LLM).
"""
import html
from datetime import datetime

from demo_soc.components.badges import badge_html

e = html.escape
V2_CSS = """
.v2-card{border:1px solid #1e3a5f;border-radius:10px;padding:12px 14px;margin:6px 0 10px 0;background:rgba(13,20,36,.6)}
.v2-t{font-weight:700;color:#e2e8f0;margin-bottom:6px}
.v2-k{color:#94a3b8;font-size:12px}
.v2-v{color:#e2e8f0;font-family:ui-monospace,Consolas,monospace;font-size:12px}
.v2-sec{border-left:3px solid #334155;padding:6px 10px;margin:8px 0;background:rgba(15,23,42,.6)}
.v2-sec pre{white-space:pre-wrap;margin:4px 0 0 0;font-size:12.5px;color:#e2e8f0;background:transparent}
.v2-o{display:inline-block;border-radius:6px;padding:1px 8px;font-size:11px;font-weight:700;margin-left:6px}
.v2-o-code{background:#0e7490;color:#ecfeff}.v2-o-LLM{background:#6d28d9;color:#f5f3ff}
.v2-o-gabarit{background:#475569;color:#f8fafc}
.v2-agents{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}
.v2-agent{border:1px solid #1e3a5f;border-radius:8px;padding:8px;font-size:12px;background:rgba(15,23,42,.6)}
.v2-agent b{color:#e2e8f0}.v2-x{border-color:#ef4444}.v2-ok{color:#10b981}.v2-bad{color:#ef4444}
.v2-tab{width:100%;border-collapse:collapse;font-size:12px}
.v2-tab td,.v2-tab th{border-bottom:1px solid #1e293b;padding:3px 6px;text-align:left;color:#cbd5e1}
"""


# badge style for an app without the demo_soc theme (dashboard); same look as demo_soc's .ds-badge
BADGE_CSS = ("<style>.ds-badge{display:inline-block;border:1px solid var(--c);color:var(--c);border-radius:6px;"
             "padding:0 6px;font-size:10.5px;font-weight:700;letter-spacing:.3px;margin-left:4px}</style>")


def css() -> str:
    return f"<style>{V2_CSS}</style>"


def _row(k: str, v: str) -> str:
    return f'<div><span class="v2-k">{e(k)} : </span><span class="v2-v">{v}</span></div>'


def table(headers, rows) -> str:
    h = "".join(f"<th>{e(str(x))}</th>" for x in headers)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="v2-tab"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>'


# ------------------------------------------------------------------------------------------------ model
def modele_html(m: dict) -> str:
    """Model of the demos (config/modele_demo.json) — values PRECOMPUTED, SHA-256 of the file recomputed (LIVE)."""
    sha = (f'{e(m["sha256"][:16])}… <span class="{"v2-ok" if m["sha256_ok"] else "v2-bad"}">'
           f'{"fichier identique (SHA-256 recalculé)" if m["sha256_ok"] else "FICHIER DIFFÉRENT"}</span>')
    return (f'<div class="v2-card"><div class="v2-t">Modèle de détection : {e(m["nom"])} '
            f'{badge_html("PRECOMPUTED", "Lu dans config/modele_demo.json (jamais réécrit)")} '
            f'{badge_html("LIVE" if m["sha256_ok"] else "NON CONFIRMÉ", "SHA-256 du fichier recalculé maintenant")}</div>'
            + _row("paramètres", e(f'{m["n_parametres"]:,}'.replace(",", " ")))
            + _row("fichier", e(m["fichier"])) + _row("SHA-256", sha)
            + _row("provenance", e(m["provenance"]))
            + _row("F1-macro VAL / TEST", e(f'{m["f1_macro_val"]:.4f} / {m["f1_macro_test"]:.4f}'))
            + _row("règle de choix", e(m["regle"])) + _row("source", e(m["source"])) + "</div>")


def modele_sidebar_html() -> str:
    """Short model line for a sidebar (config/modele_demo.json, SHA-256 recomputed); NON CONFIRMÉ if unreadable."""
    try:
        from src_fl import demo_v2
        m = demo_v2.modele_demo()
    except Exception as ex:                       # config or model file unreadable: said, never replaced
        return (f'<div class="v2-k" style="margin:6px 0">Modèle de la démo {badge_html("NON CONFIRMÉ")} '
                f'{e(type(ex).__name__)}</div>')
    n_par = f'{m["n_parametres"]:,}'.replace(",", " ")
    return (f'<div style="margin:6px 0 10px 0;font-size:11.5px;color:#cbd5e1">'
            f'<b>Modèle de la démo</b> {badge_html("PRECOMPUTED", "config/modele_demo.json")}<br>'
            f'{e(m["nom"])} · {e(n_par)} paramètres<br>'
            f'SHA-256 {e(m["sha256"][:12])}… {"✓" if m["sha256_ok"] else "≠ FICHIER"}<br>'
            f'F1-macro VAL {m["f1_macro_val"]:.4f} · TEST {m["f1_macro_test"]:.4f}<br>'
            f'<span style="color:#94a3b8">{e(m["provenance"])}</span></div>')


# ------------------------------------------------------------------------------------------------ report
def explication_html(expl: dict, entree: dict) -> str:
    """Explanation of the displayed instance (xai.expliquer_instance, computed now)."""
    rows = [[str(f["rang"]), e(f["feature"]), f'{f["shap"]:+.4f}', f'{f["valeur"]:.4f}'] for f in entree["top_features"]]
    return (f'<div class="v2-card"><div class="v2-t">Explication de l\'instance affichée '
            f'{badge_html("LIVE", "SHAP KernelExplainer (protocole NB08a v2) et attention, calculés maintenant")}</div>'
            + _row("classe prédite / score", e(f'{expl["classe_predite"]} / {expl["score"]:.4f}'))
            + _row("pas d'attention maximal", e(f'T{expl["pas_attention_max"]} sur 15'))
            + _row("ATT&CK (contexte, pas une attribution)",
                   e(f'{entree["mitre"]["technique_id"]} {entree["mitre"]["technique_nom"]}'))
            + _row("SHAP", e(f'{expl["nsamples"]} échantillons, fond : {expl["fond"]}, {expl["temps_shap_s"]:.1f} s'))
            + table(["rang", "feature", "SHAP", "valeur (moyenne standardisée)"], rows) + "</div>")


def rapport_html(r: dict) -> str:
    """Incident report with the origin of each section (code / LLM v2 / templates)."""
    if r["type"] == "llm_v2":
        tip = "Généré maintenant par le LLM v2 (ANALYSIS, RESPOND, RECOVER) ; DETECT écrit par le code"
        head = f'Rapport hybride du LLM v2 {badge_html("LIVE", tip)}'
        sub = (f'Choix de la démo : {e(r["choix"]["rapport"])} (lu dans {e(r["choix"]["source"])}). '
               f'Généré en {r["duree_s"]:.0f} s.' if r.get("duree_s") is not None else "")
    else:
        tip = "Texte fixe rempli maintenant avec les faits : ce n'est pas un LLM"
        head = f'Rapport à gabarits {badge_html("LIVE", tip)}'
        sub = (f'Ce n\'est pas un LLM. {e(r["raison"] or "")}. Choix de la démo : {e(r["choix"]["rapport"])} '
               f'(lu dans {e(r["choix"]["source"])}).')
    secs = "".join(f'<div class="v2-sec"><b>{e(s)}</b><span class="v2-o v2-o-{e(o)}">'
                   f'{e({"code": "code", "LLM": "LLM v2", "gabarit": "gabarit"}[o])}</span>'
                   f'<pre>{e(r["sections"].get(s, ""))}</pre></div>' for s, o in r["origine"].items())
    c = r["controle"]
    ctrl = (f'contrôle de sortie : {"conforme" if c["conforme"] else "NON conforme"} · MITRE '
            f'{"conforme" if c["conforme_mitre"] else "NON conforme"}'
            + ("" if c["conforme"] else f' · motifs : {"; ".join(c["motifs"])}'))
    return (f'<div class="v2-card"><div class="v2-t">{head}</div><div class="v2-k">{sub}</div>{secs}'
            f'<div class="v2-k">{e(ctrl)} (le texte n\'est jamais corrigé)</div></div>')


# ------------------------------------------------------------------------------------------- multi-agent
def sma_html(v: dict, run_id: str) -> str:
    """One round of a Docker v2 run, replayed from the files of the run (EMPIRICAL REPLAY)."""
    cards = []
    for p, etats in v["etats"].items():
        cons = v["consensus"].get(p, "—" if p == "aggregateur" else "exclu")
        exclu = p in v["exclus"] or p in v["nouveaux_exclus"]
        last = etats[-1][1] if etats else "—"
        conf = v["confiance"].get(p)
        cards.append(f'<div class="v2-agent{" v2-x" if exclu else ""}"><b>{e(p)}</b><br>'
                     f'FSM : {e(" → ".join(x for _, x in etats)) or "—"}<br>dernier état : {e(last)}<br>'
                     + (f'consensus : {e(cons)}<br>confiance : {conf:.2f}' if conf is not None else "agrégateur")
                     + ("<br><span class='v2-bad'>EXCLU</span>" if exclu else "") + "</div>")
    t0 = v["messages"][0]["t"] if v["messages"] else 0.0
    rows = []
    for m in v["messages"]:
        qui = m.get("destinataire") or m.get("emetteur") or m.get("expediteur") or m.get("emetteur_annonce") or ""
        rows.append([f'+{m["t"] - t0:6.1f} s', e(m["processus"]), e(m["sens"]), e(m["protocol"] if "protocol" in m
                                                                                 else m.get("type", "")),
                     e(m.get("performative", "")), e(str(qui)), e(m.get("statut", ""))])
    tx = [[e(t["type"]), e(t["emetteur"]), str(t["bloc"]), f'{t["gas_utilise"]:,}'.replace(",", " "),
           "ok" if t["statut"] == 1 else "REVERT"] for t in v["transactions"]]
    return (f'<div class="v2-card"><div class="v2-t">Système multi-agents — round {v["round"]} '
            f'{badge_html("EMPIRICAL REPLAY", "Rejoué depuis les fichiers du run (acl.jsonl, journal.log, registre)")}'
            f'</div><div class="v2-k">run {e(run_id)} · {len(v["etats"]) - 1} agents IoT et un agrégateur '
            f'(SPADE / XMPP, FIPA-ACL, TLS '
            f'vérifié, messages signés EIP-191)</div><div class="v2-agents">{"".join(cards)}</div></div>'
            f'<div class="v2-card"><div class="v2-t">Décision du round</div>'
            + _row("acceptés (poids d'agrégation)", e(", ".join(f'{a} ({w:.3f})' for a, w in v["poids"].items()) or "aucun"))
            + _row("nouveaux exclus", e(", ".join(v["nouveaux_exclus"]) or "aucun"))
            + _row("hash du modèle global", e(v["global_hash"][:32]) + "…")
            + _row("bloc du registre (hash, racine de Merkle)", e(f'{v["hash_bloc"][:16]}… / {v["racine_merkle"][:16]}…'))
            + _row("bloc Besu de finalizeRound", e(str(v["bloc_besu_finalisation"])))
            + _row("gas du round (toutes transactions)", e(f'{v["gas_total"]:,}'.replace(",", " ")))
            + _row("contrat", e(v["contrat"]))
            + _row("présence XMPP", e(f'{len(v["presence"].get("presents", []))} présents, absents : '
                                      f'{", ".join(v["presence"].get("absents", [])) or "aucun"}'))
            + "</div>"
            + f'<div class="v2-card"><div class="v2-t">Messages FIPA-ACL du round ({len(rows)} lignes, dans l\'ordre)</div>'
            + table(["t", "processus", "sens", "protocole", "performative", "pair", "statut"], rows) + "</div>"
            + f'<div class="v2-card"><div class="v2-t">Transactions Besu du round ({len(tx)})</div>'
            + table(["type", "émetteur", "bloc", "gas", "statut"], tx) + "</div>")


def verification_html(off: dict) -> str:
    """Offline verification of the run: recomputation now vs files of the run (no chain read)."""
    rows = [[f'R{x["round"]}', e(x["racine_merkle"][:16]) + "…", e(x["global_hash"][:16]) + "…",
             '<span class="v2-ok">concordant</span>' if x["ok"] else '<span class="v2-bad">ÉCART</span>',
             e("; ".join(x["ecarts"]) or "—")] for x in off["rounds"]]
    return (f'<div class="v2-card"><div class="v2-t">Vérification hors ligne du run {e(off["scenario"])} '
            f'{badge_html("LIVE", "Racines de Merkle, votes, consensus, confiance, exclusions recalculés maintenant")} '
            f'{badge_html("PRECOMPUTED", "verification_onchain.json écrit à la fin du run")}</div>'
            + _row("registres des 6 processus identiques", "oui" if off["registres_identiques"] else "NON")
            + _row("hash du modèle final (modele_final.safetensors)", e(off["hash_modele_final"][:32]) + "…")
            + table(["round", "racine recalculée", "hash du global", "résultat", "écarts"], rows)
            + f'<div class="v2-k">Lecture du contrat : seulement si la chaîne v2 répond (port 18545). Vérifié à '
              f'{datetime.now().strftime("%H:%M:%S")}.</div></div>')
