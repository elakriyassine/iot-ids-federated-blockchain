"""HTML panels of PAGE 1 (display only; every value comes from the caller, with its provenance badge)."""
import html

from demo_soc.components.badges import badge_html

e = html.escape


def detection_card(det: dict, meta: dict) -> str:
    ok = det["correct"]
    verdict = ("CORRECT", "ok") if ok is True else ("ERREUR DU MODÈLE", "bad") if ok is False else ("NON CONFIRMÉ", "nc")
    mitre = f'{e(str(det["mitre_id"]))} · {e(det["mitre_technique"])}' if det["mitre_id"] else e(det["mitre_technique"])
    top3 = "".join(f'<div class="ds-top3-row"><span>{e(t["class_name"])}</span><span>{t["prob"]:.4f}</span></div>'
                   for t in det["top3"])
    return (
        f'<div class="ds-det ds-det-{verdict[1]}">'
        f'<div class="ds-det-head"><span class="ds-det-kicker">DÉTECTION IDS</span>'
        f'{badge_html("LIVE", "Inférence calculée maintenant par le modèle MSCNN-BiLSTM-Attention (seed 42)")} '
        f'{badge_html("EMPIRICAL REPLAY", "Fenêtre réelle du jeu TEST rejouée")}</div>'
        f'<div class="ds-det-class" style="color:{e(det["sev_color"])}">{e(det["class_name"])}</div>'
        f'<div class="ds-det-grid">'
        f'<div><span class="ds-k">confiance</span><span class="ds-v">{det["confidence"]:.4f}</span></div>'
        f'<div><span class="ds-k">sévérité</span><span class="ds-v" style="color:{e(det["sev_color"])}">{e(det["severity"])}</span></div>'
        f'<div><span class="ds-k">MITRE ATT&amp;CK</span><span class="ds-v">{mitre}</span></div>'
        f'<div><span class="ds-k">classe réelle</span><span class="ds-v">{e(str(det["true_class_name"]))}</span></div>'
        f'<div><span class="ds-k">verdict</span><span class="ds-v ds-verdict-{verdict[1]}">{verdict[0]}</span></div>'
        f'<div><span class="ds-k">inférence</span><span class="ds-v">{det["latency_ms"]:.1f} ms</span></div>'
        f'</div>'
        f'<div class="ds-det-foot">fenêtre TEST n° {int(meta["test_index"])} · fenêtre {meta["window_number"]}/{meta["total"]} '
        f'· passage {meta["pass_number"]} · {e(meta["time"])}</div>'
        f'<div class="ds-top3"><div class="ds-k">top-3 des classes</div>{top3}</div></div>')


def counters(stats: dict) -> str:
    acc = f'{stats["correct"] / stats["windows"]:.4f}' if stats["windows"] else "—"
    cells = (("fenêtres analysées", stats["windows"]), ("détections correctes", stats["correct"]),
             ("erreurs du modèle", stats["wrong"]), ("alertes (attaques)", stats["attacks"]),
             ("trafic bénin", stats["benign"]), ("exactitude de la session", acc))
    tiles = "".join(f'<div class="ds-count"><div class="ds-count-v">{e(str(v))}</div><div class="ds-count-k">{e(k)}</div></div>'
                    for k, v in cells)
    return (f'<div class="ds-counters-head">Compteurs de la session '
            f'{badge_html("LIVE", "Calculés sur les détections de cette session uniquement")}</div>'
            f'<div class="ds-counters">{tiles}</div>')


def feed(rows: list) -> str:
    if not rows:
        return '<div class="ds-feed-empty">Aucune détection pour l\'instant : lancez l\'analyse.</div>'
    body = "".join(
        f'<div class="ds-feed-row ds-feed-{"ok" if r["correct"] is True else "bad" if r["correct"] is False else "nc"}">'
        f'<span class="ds-feed-t">{e(r["time"])}</span><span class="ds-feed-i">#{int(r["test_index"])}</span>'
        f'<span class="ds-feed-c" style="color:{e(r["sev_color"])}">{e(r["class_name"])}</span>'
        f'<span class="ds-feed-p">{r["confidence"]:.3f}</span>'
        f'<span class="ds-feed-m">{e(str(r["mitre_id"] or "—"))}</span>'
        f'<span class="ds-feed-v">{"✓" if r["correct"] is True else "✗ réel : " + e(str(r["true_class_name"])) if r["correct"] is False else "?"}</span></div>'
        for r in rows)
    return f'<div class="ds-feed">{body}</div>'


# legend of the alert feed, colours unchanged
FEED_LEGEND = ('<div class="ds-tl-note">Légende : couleur du nom de classe = sévérité (règle du dashboard) · '
               '✓ / ✗ = verdict (détection correcte / erreur du modèle)</div>')
_feed_without_legend = feed


def feed(rows: list) -> str:
    return FEED_LEGEND + _feed_without_legend(rows)

def agents_panel(cards: list) -> str:
    items = []
    for c in cards:
        excl = c["excluded_from"]
        status = (f"EXCLU depuis R{excl}", "bad") if excl else ("ACTIF", "ok")
        trust = "NON CONFIRMÉ" if c["final_trust"] is None else f'{c["final_trust"]:.2f}'
        byz = (f'<div class="ds-agent-byz">configuré byzantin : {e(c["byzantine_type"])}</div>' if c["byzantine"] else "")
        rej = f'rejeté aux rounds {", ".join("R" + str(r) for r in c["rejected_rounds"])}' if c["rejected_rounds"] else "jamais rejeté"
        items.append(
            f'<div class="ds-agent ds-agent-{status[1]}"><div class="ds-agent-top"><span class="ds-agent-id">{e(c["agent"])}</span>'
            f'<span class="ds-agent-status">{e(status[0])}</span></div>'
            f'<div class="ds-agent-dev">{e(c["device"])}</div>{byz}'
            f'<div class="ds-agent-trust">trust final (R{c["last_round"]}) : <b>{e(trust)}</b></div>'
            f'<div class="ds-agent-rej">{e(rej)}</div></div>')
    return (f'<div class="ds-panel-head">Agents IoT du run fédéré final '
            f'{badge_html("EMPIRICAL REPLAY", "Trust, rejets et exclusion lus dans les 5 ledgers finaux")} '
            f'{badge_html("PRECOMPUTED", "Type d’appareil et rôle byzantin : configuration docker-compose.yml du run")}</div>'
            f'<div class="ds-agents">{"".join(items)}</div>')


def timeline_panel(rounds: list) -> str:
    rows = []
    for r in rounds:
        evs = "".join(f'<div class="ds-tl-ev ds-tl-{e(x["kind"])}">{e(x["text"])}</div>' for x in r["events"])
        rows.append(f'<div class="ds-tl-round"><div class="ds-tl-r">R{r["round"]}</div><div class="ds-tl-body">{evs}'
                    f'<div class="ds-tl-hash">hash du modèle global : {e(r["model_hash"])}</div></div></div>')
    return (f'<div class="ds-panel-head">Timeline du run fédéré (R1 → R{len(rounds)}) '
            f'{badge_html("EMPIRICAL REPLAY", "Valeurs globales confirmées par les ledgers finaux")}</div>'
            f'<div class="ds-tl-note">Affichage par round : les horodatages des ledgers sont synthétiques '
            f'(01/01/2025 + 60 s par round) et ne sont pas montrés.</div>'
            f'<div class="ds-tl">{"".join(rows)}</div>')
