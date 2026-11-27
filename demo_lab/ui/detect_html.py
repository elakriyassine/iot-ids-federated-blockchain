"""
HTML of the detection centre (design of the validated mock-up). Display only: every value is computed now from the stream, the model or the explanation of the window.
"""
import time

import numpy as np

from demo_lab.ui import style as S

e = S.e
CHART_S = 30                   # seconds of the traffic chart
LABEL_COLUMNS = 9              # columns taken by the label of an injection zone


def rate_text(rate) -> str:
    """Windows per second; None (stream stopped or in pause): « — »."""
    return "—" if rate is None else f"{S.fr(rate, 1)} /s"


def kpis_html(k: dict, by_severity: dict, family) -> str:
    critical = by_severity["CRITICAL"] if "CRITICAL" in by_severity else 0

    def tile(kind, label, value, extra=""):
        return f'<div class="kpi kc-{kind}"><small>{e(label)}</small><b>{value}</b>{extra}</div>'
    sev = f'<div class="sev"><span class="chip k-bad">CRITICAL {critical}</span></div>'
    return ('<div class="kpis">' + tile("cy", "Fenêtres analysées", S.num(k["n"])) + tile("bl", "Débit", rate_text(k["rate"]))
            + tile("rs", "Alertes", S.num(k["alerts"]), sev) + tile("gr", "Latence moyenne", "—" if k["latency_ms"] is None else f'{S.fr(k["latency_ms"], 1)} ms')
            + tile("vi", "Famille dominante (alertes)", e(family) if family else "—") + "</div>")


def _n(n: int, word: str) -> str:
    """« 1 détectée », « 19 détectées », « 0 non détectée »: the agreement of French, the last word only."""
    head, _, last = word.rpartition(" ")
    return f"{n} {head + ' ' if head else ''}{last}{'s' if n > 1 else ''}"


def injection_line(x) -> str:
    """The last injection, counted on the outputs of the model: « Injection DDOS-ICMP_FLOOD : 20 fenêtres · 19 détectées · 1 confondue · 0 non
    détectée ». Detected: the class of the window; confused: another attack class; not detected: BENIGN. Empty before any injection."""
    if not x:
        return ""
    name = f"famille {x['target']}" if x["family"] else x["target"]
    count = f"{x['windows']}" if x["done"] else f"{x['windows']}/{x['planned']}"
    return (f'<p class="fnote inj-sum">Injection {e(name)} : <b class="mono">{count}</b> fenêtre{"s" if x["planned"] > 1 else ""} · '
            f'{_n(x["detected"], "détectée")} · {_n(x["confused"], "confondue")} · {_n(x["missed"], "non détectée")}</p>')


def traffic_html(rows: list, zones: list, k: dict, running: bool, burst: bool, summary=None) -> str:
    """Stacked columns of the last CHART_S seconds: real windows, 0 = now. The number written in a segment is its number of windows. Under the
    legend, the counts of the last injection (injection_line)."""
    top = max([n + a for _, n, a in rows] + [1])
    step = max(1, int(np.ceil(top / 5)))
    high = step * int(np.ceil(top / step))
    ticks = list(range(0, high + 1, step))
    y = "".join(f'<span style="bottom:{100 * t / high:.1f}%">{t}</span>' for t in ticks) + "<em>fenêtres / s</em>"
    grid = "".join(f'<i class="gl" style="bottom:{100 * t / high:.1f}%"></i>' for t in ticks)
    marks = []
    written = None
    for z in reversed(zones):                 # the label of the newest zone; an older one too close would be written over it
        count = f'{z["windows"]}' if z["done"] else f'{z["windows"]}/{z["planned"]}'
        label = f'☣ {count} fenêtre{"s" if z["planned"] > 1 else ""} · {e(z["label"])}' if written is None or written - z["start"] >= LABEL_COLUMNS else ""
        if label:
            written = z["start"]
        side = " injb-r" if z["start"] > CHART_S - LABEL_COLUMNS else ""
        marks.append(f'<div class="injb{side}" style="left:{100 * z["start"] / CHART_S:.2f}%;width:{100 * (z["end"] - z["start"]) / CHART_S:.2f}%">' + (f"<span>{label}</span>" if label else "") + "</div>")
    marks = "".join(reversed(marks))
    cols = []
    for _, n, a in rows:
        parts = ""
        if a:
            parts += f'<div class="tseg al" style="height:{100 * a / high:.2f}%"><b>{a}</b></div>'
        if n:
            parts += f'<div class="tseg nm" style="height:{100 * n / high:.2f}%"><b>{n}</b></div>'
        cols.append(f'<div class="tcol">{parts}</div>')
    xs = "".join(f'<span style="left:{100 * (i + 0.5) / CHART_S:.2f}%">{"0 s" if i == CHART_S - 1 else f"{i - CHART_S + 1} s"}</span>' for i in (0, 5, 10, 15, 20, 25, 29))
    total, alerts = sum(n + a for _, n, a in rows), sum(a for _, _, a in rows)
    info = f"{CHART_S} dernières s : {total} fenêtres · {alerts} en alerte" if total else "flux arrêté"
    if not running:
        chip, kind = ("flux en pause", "wait") if total else ("flux arrêté", "off")
    else:
        chip, kind = ("☣ attaque en cours", "rs") if burst else ("trafic normal", "run")
    return ('<div class="fig2"><div class="fh"><div><div class="ft">Fenêtres classées chaque seconde</div>'
            f'<div class="fs">{e(info)}</div></div><div class="fv"><small>débit actuel</small><b class="c-bl">{rate_text(k["rate"])}</b><span class="dchip k-{kind}">{e(chip)}</span></div></div>'
            f'<div class="tc"><div class="tcy">{y}</div><div class="tcp">{grid}{marks}{"".join(cols)}</div><div class="tcx">{xs}</div></div>'
            '<div class="tlg"><span><i class="nm"></i>fenêtres normales</span><span><i class="al"></i>fenêtres en alerte</span><span><i class="iz"></i>période d\'injection</span><span>chiffre = nombre de fenêtres · axe X : secondes, 0 = maintenant</span></div>'
            + injection_line(summary) + '</div>')


def families_html(rows: list, n_alerts: int, n_windows: int) -> str:
    """Alerts by family, BENIGN out of the chart: its share is written below."""
    high = max([v for _, v in rows] + [1])
    body = "".join(f'<div><span>{e(f)}</span><span class="t"><i style="width:{100 * v / high:.0f}%"></i></span><span class="mono">{v}</span></div>' for f, v in rows)
    benign = f"{S.fr(100 * (n_windows - n_alerts) / n_windows, 1)} %" if n_windows else "—"
    return ('<div class="fig2 tr"><div class="fh"><div><div class="ft">Alertes par famille</div><div class="fs">trafic normal (BENIGN) exclu pour garder les alertes lisibles</div></div>'
            f'<div class="fv"><small>alertes</small><b class="c-rs">{S.num(n_alerts)}</b></div></div><div class="fam">{body}</div>'
            f'<p class="fnote">Classé normal (BENIGN) : <b class="mono">{benign}</b> des fenêtres, hors graphique.</p></div>')


def alerts_html(rows: list, pinned, now: float, family_of, new_s: float) -> str:
    """Every alert, newest on top. The buttons « Épingler » are real buttons laid over the last column."""
    head = '<tr><th style="width:9%">heure</th><th style="width:7%">n°</th><th>classe prédite</th><th style="width:15%">famille</th><th style="width:9%">confiance</th><th style="width:11%">sévérité</th><th style="width:11%">MITRE</th><th class="w-pin"></th></tr>'
    body = []
    for x in rows:
        cls = ("pin " if x["n"] == pinned else "") + ("new" if now - x["t"] < new_s else "")
        kind = {"CRITICAL": "bad", "HIGH": "wait"}.get(x["severity"], "off")
        body.append(f'<tr class="{cls.strip()}"><td class="mono">{time.strftime("%H:%M:%S", time.localtime(x["t"]))}</td><td class="mono">{x["n"]}</td><td class="mono"><b>{e(x["class_name"])}</b></td>'
                    f'<td>{e(family_of(x["class_name"]) or "—")}</td><td class="mono">{S.fr(x["confidence"], 3)}</td><td><span class="chip k-{kind}">{e(x["severity"])}</span></td><td class="mono">{e(x["mitre_id"] or "—")}</td><td></td></tr>')
    return f'<table class="tbl"><thead>{head}</thead><tbody>{"".join(body)}</tbody></table>'


def detection_html(d: dict, family_of) -> str:
    fam = family_of(d["class_name"]) or "trafic normal"
    mitre = "aucune technique (trafic normal)" if d["mitre_id"] is None else f'{d["mitre_id"]} · {d["mitre_technique"]}'
    kind = {"CRITICAL": "bad", "HIGH": "wait"}.get(d["severity"], "off")
    top3 = "".join(f'<div><span class="mono">{e(t["class_name"])}</span><span class="t"><i class="pos" style="left:0;width:{100 * t["prob"]:.1f}%"></i></span><span class="mono">{S.fr(t["prob"], 3)}</span></div>' for t in d["top3"])
    kv = [("confiance", f'<b class="mono">{S.fr(d["confidence"], 3)}</b>'), ("sévérité", f'<b class="k-{kind}">● {e(d["severity"])}</b>'), ("famille", f"<b>{e(fam)}</b>"), ("MITRE ATT&amp;CK", f"<b>{e(mitre)}</b>"),
          ("latence", f'<b class="mono">{S.fr(d["latency_ms"], 1)} ms</b>')]
    return ('<div class="two eq"><div class="card"><div class="dclass">' + e(d["class_name"]) + '</div><div class="ckv">' + "".join(f"<span>{k}</span>{v}" for k, v in kv) + "</div></div>"
            f'<div class="card"><div class="more-m">Trois classes les plus probables</div><div class="bars" style="margin-top:8px">{top3}</div></div></div>')


def shap_rows(expl: dict, names, k: int = 10) -> list:
    phi = np.asarray(expl["shap"], dtype=float)
    return [(names[i], float(phi[i])) for i in np.argsort(-np.abs(phi), kind="stable")[:k]]


def shap_html(rows: list, cls: str) -> str:
    span = max([abs(v) for _, v in rows] + [1e-9])
    has_neg = any(v < 0 for _, v in rows)
    zero = 30 if has_neg else 0
    room = 100 - zero
    body = []
    for n, v in rows:
        w = abs(v) / span * (room if v >= 0 else zero)
        left = zero if v >= 0 else zero - w
        body.append(f'<div><span class="mono">{e(n)}</span><span class="t"><i class="{"pos" if v >= 0 else "neg"}" style="left:{left:.1f}%;width:{w:.1f}%"></i></span><span class="mono">{f"{v:+.3f}".replace(".", ",")}</span></div>')
    return (f'<div class="card"><h4>SHAP de cette fenêtre — {e(cls)} (top 10)</h4><div class="bars">{"".join(body)}</div>'
            '<p class="cnote">bleu : pousse vers la classe ; ambre : à l\'opposé.</p></div>')


def occlusion_html(rows: list) -> str:
    high = max([abs(v) for _, v in rows] + [1e-9])
    body = "".join(f'<div><span class="mono">{e(n)}</span><span class="t"><i class="pos" style="left:0;width:{max(0.5, 100 * abs(v) / high):.1f}%"></i></span><span class="mono">{S.fr(v, 3)}</span></div>' for n, v in rows)
    return (f'<div class="card"><h4>Occlusion de la fenêtre (top 10)</h4><div class="bars">{body}</div>'
            '<p class="cnote">baisse de la probabilité quand la feature est remplacée par sa moyenne.</p></div>')


def control_html(ctrl: dict) -> str:
    """Chip of the output control of the report (src_fl.rapports.controle_sortie): « conforme », else « écarts » with each of them."""
    if ctrl["conforme"] and ctrl["conforme_mitre"]:
        return '<span class="rep-chip rep-ok">contrôle de sortie : conforme</span>'
    items = "".join(f"<li>{e(x)}</li>" for x in ctrl["motifs"]) or "<li>identifiant MITRE incohérent avec la classe</li>"
    return f'<span class="rep-chip rep-no">contrôle de sortie : {len(ctrl["motifs"]) or 1} écart{"s" if len(ctrl["motifs"]) > 1 else ""}</span><ul class="rep-gaps">{items}</ul>'


def report_steps_html(steps: tuple, done: int) -> str:
    return '<div class="gen">' + "".join(f'<span class="{"done" if i < done else "on" if i == done else ""}">{e(s)}</span>' for i, s in enumerate(steps)) + "</div>"
