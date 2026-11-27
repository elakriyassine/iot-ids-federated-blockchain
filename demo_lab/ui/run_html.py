"""
HTML of the page of the real system (design of the validated mock-up). Display only: every value comes from core/run_view.py, which reads the
real run. All sizes and colours are in assets/lab.css, through the variables of ui/theme.py: this file names roles (ok, wait, bad, run, off), never a colour.
"""
from demo_lab.core import run_view as V
from demo_lab.ui import style as S

e = S.e
PHASE_COUNT = 7
READY_TEXT = "Système prêt : le round 1 démarre dès le clic"     # a prestarted run whose every step of the start is done
RING = 175.9                     # circumference of the ring of a card (r = 28)
NET_W, NET_H = 1220, 336           # same diagram, nodes closer together, the text keeps its size
AGENT_Y, AGENT_H = (34, 94, 154, 214, 274), 52
VALIDATOR_Y, VALIDATOR_H = (40, 112, 184, 256), 58
PROSODY_Y, REDIS_Y, HUB_H = 84, 222, 62
AGG_Y, AGG_H = 146, 80
PROSODY_C, REDIS_C, AGG_C = PROSODY_Y + HUB_H // 2, REDIS_Y + HUB_H // 2, AGG_Y + AGG_H // 2
LANES = ((0, 200, "OBJETS IoT · SPADE"), (400, 230, "MESSAGERIE"), (675, 240, "AGRÉGATION"), (975, 245, "BLOCKCHAIN · BESU QBFT"))
NET_LEGEND = (("acl", "ACL", "message FIPA-ACL signé (Prosody)"), ("weights", "poids", "poids du modèle (Redis)"), ("tx", "tx", "transaction vers le contrat"), ("block", "bloc", "bloc propagé entre validateurs"))
AGENT_CLASS = {a: f"ag{i}" for i, a in enumerate(V.AGENTS)}


def _duration(seconds) -> str:
    return S.duration(seconds)


def pill(status: dict) -> str:
    return f'<span class="pill"><span class="dot k-{status["kind"]}{" live" if status["live"] else ""}"></span>{e(status["text"])}</span>'


def hero(eyebrow: str, title: str, sub: str, stack=()) -> str:
    chips = "".join(f"<span>{e(x)}</span>" for x in stack)
    return (f'<div class="hero"><div><div class="eyebrow">{e(eyebrow)}</div><h1 class="cx-h1">{e(title)}</h1><p class="sub">{e(sub)}</p></div>'
            + (f'<div class="stack">{chips}</div>' if stack else "") + "</div>")


def section_head(number, title: str, text: str = "", right: str = "", provenance: str = "") -> str:
    return (f'<div class="sech"><span class="num">{number}</span><h2 class="cx-sec"><span>{e(title)}</span>{provenance}</h2>'
            + (f"<p>{e(text)}</p>" if text else "") + (f'<div class="rt">{right}</div>' if right else "") + "</div>")


def badge(text: str, kind: str) -> str:
    return f'<span class="badge k-{kind}">{e(text)}</span>'


def services_html(rows: list) -> str:
    return '<div class="svcs">' + "".join(
        f'<div class="svc k-{x["kind"]}"><span class="led"></span><b>{e(x["name"])}</b><span class="mono svc-v">{e(x["value"])}</span><small>{e(x["detail"])}</small></div>' for x in rows) + "</div>"


def history_html(rows: list) -> str:
    return '<div class="hist-h"><span>Runs terminés — ouverts seulement à la demande, en lecture</span><span>verdict</span></div>'


def history_label(x: dict) -> str:
    import time
    when = time.strftime("%d/%m %H:%M", time.localtime(x["finished_at"])) if x["finished_at"] else "date inconnue"
    rounds = f"{x['n_rounds']} rounds" if x["n_rounds"] else x["status_label"]
    verdict = "vérifié ✓" if x["verified"] else "non vérifié" if x["verified"] is False else x["status_label"]
    return f"{when} · {x['scenario']} · {rounds} · {'démo' if x['demo'] else 'normal'} — {verdict}"


# ------------------------------------------------------------------------------------------------ band of the run
def _empty_cells(n: int) -> list:
    return [{"round": r, "state": "todo", "fill": 0, "cheater_in": False} for r in range(1, n + 1)]


def boot_html(boot: dict, typical: dict) -> str:
    """Under the counter, while the real system starts: its steps, each checked when its trace appears, and the time since the click."""
    steps = "".join(f'<span class="{"bt-ok" if x["done"] else "bt-wait"}">{"✓" if x["done"] else "○"} {e(x["label"])}</span>' for x in boot["steps"])
    if boot.get("ready"):                     # prestarted, every step done, the aggregator waits before openRound of R1
        waited = f' · prêt depuis {_duration(boot["ready_s"])}' if boot.get("ready_s") is not None else ""
        return (f'<div class="boot"><div class="boot-h"><span class="dot k-ok"></span><b>{e(READY_TEXT)}</b>'
                f'<span>Pré-démarré{waited} : contrat déployé, conteneurs, agents connectés, présence XMPP (journal de l\'agrégateur).</span></div>'
                f'<div class="boot-s">{steps}</div></div>')
    since = f' · {_duration(boot["elapsed_s"])} depuis le lancement' if boot["elapsed_s"] is not None else ""
    usual = (f' (médiane {_duration(typical["median_s"])} sur {typical["n"]} runs terminés : {e(typical["source"])})' if typical and typical["median_s"] is not None else "")
    return (f'<div class="boot"><div class="boot-h"><span class="dot k-wait live"></span><b>Démarrage du système réel{since}</b>'
            f'<span>Le démarrage prend quelques minutes{usual}.</span></div><div class="boot-s">{steps}</div></div>')


def mission_html(s, n_planned: int, boot=None, typical=None) -> str:
    """Left: counter and phase. Centre: one cell per round, events on 2 lines. Right: elapsed time and time left. Under it, while the system
    starts: boot_html."""
    if s is None:
        cells, events, shown, phase, kind, n = _empty_cells(n_planned), [], "—", "En attente", "off", n_planned
        elapsed, left = "—", "—"
    else:
        p = s["progress"]["value"]
        n = V.n_rounds_of(s) or n_planned
        cells = V.round_cells(s)
        chain = s["chain"]["value"] if s["chain"]["state"] == "ok" else None
        events = V.key_events(s["rounds"]["value"], chain["exclusions"] if chain else None)
        live = s["run"]["live"]
        pre = V.prestart_of(s)
        shown = "—" if pre else str(p["round"] if live and p["round"] else p["rounds_done"] or "—")
        if pre:
            phase, kind = ("Prêt · R1 au clic", "ok") if boot and boot.get("ready") else ("Démarrage", "wait")
        elif live and p["paused_round"]:
            phase, kind = "En pause", "wait"
        elif live:
            phase, kind = p["phase"] or s["run"]["status_label"], "run"
        else:
            phase, kind = f"Run {s['run']['status_label']}", "ok" if s["run"]["status"] == "termine" else "off"
        c = V.clocks(s)
        elapsed, left = _duration(c["elapsed_s"]), (_duration(c["left_s"]) if live else "terminé" if s["run"]["status"].startswith("termine") else "—")
    segs = []
    for x in cells:
        label = f'R{x["round"]}' + (" ✓" if x["state"] == "verified" else " …" if x["state"] == "anchored" else "")
        dot = '<b class="adot" title="modèle malveillant accepté dans le global de ce round"></b>' if x["cheater_in"] else ""
        segs.append(f'<div class="sg sg-{x["state"]}"><i style="width:{x["fill"]}%"></i><span>{label}</span>{dot}</div>')
    ticks = "".join(f'<span class="tick k-{x["kind"]}" style="left:{100 * (x["round"] - 1) / max(n, 1):.2f}%;top:{0 if i % 2 == 0 else 22}px">{e(x["text"])}</span>' for i, x in enumerate(events))
    legend = '<div class="adot-lg"><b class="adot"></b>modèle malveillant accepté dans le global du round</div>' if any(x["cheater_in"] for x in cells) else ""
    return (f'<div class="mission"><div class="rc"><small>ROUND</small><div class="big"><b class="mono">{shown}</b><span> / {n}</span></div>'
            f'<div class="ph"><span class="dot k-{kind}"></span>{e(phase)}</div></div>'
            f'<div class="mcenter"><div class="segs" style="grid-template-columns:repeat({n},minmax(0,1fr))">{"".join(segs)}</div><div class="ticks">{ticks}</div>{legend}</div>'
            f'<div class="eta"><small>ÉCOULÉ</small><b>{elapsed}</b><small>RESTANT ESTIMÉ</small><b class="muted">{left}</b></div>'
            + (boot_html(boot, typical) if boot else "") + '</div>')


def mode_html(mode: dict, waiting=None, identity: str = "") -> str:
    hint = ""
    if waiting:
        word = "terminé et vérifié" if waiting["verified"] else "terminé · chaîne sans réponse" if waiting["chain_silent"] else "terminé · vérification en cours"
        hint = f'<span class="rhint">round {waiting["done"]} {word} · le système attend</span>'
    who = f'<span class="rhint rwho">{e(identity)}</span>' if identity else ""
    return f'<div class="rnav"><span class="rview k-{mode["kind"]}">{e(mode["text"])}</span>{hint}{who}</div>'


def _spark(values: list, low: float, high: float) -> str:
    if len(values) < 2 or high <= low:
        return ""
    step = 82 / (len(values) - 1)
    pts = " ".join(f"{2 + i * step:.1f},{27 - (v - low) / (high - low) * 24:.1f}" for i, v in enumerate(values))
    return f'<svg width="86" height="30" viewBox="0 0 86 30" aria-hidden="true"><polyline points="{pts}" fill="none" stroke-width="1.8" stroke-linejoin="round"></polyline></svg>'


def tiles_html(s, constants: dict) -> str:
    """The 5 tiles under the band."""
    if s is None:
        t = None
    else:
        t = V.tiles(s, constants)

    def tile(kind, label, value, detail, spark=""):
        return f'<div class="kpi kc-{kind}"><small>{e(label)}</small><b>{value}</b><small class="kd">{e(detail)}</small>{spark}</div>'
    if t is None:
        cards = [tile("bl", "F1 macro VAL global", "—", "ACC après le 1er round"), tile("rs", "Confiance tricheurs", "—", "connue après le 1er round"),
                 tile("vi", "Blocs ancrés", "0", "un bloc par round"), tile("cy", "Transactions", "0", "votes + décisions"), tile("gr", "Vérifiés on-chain", "—", "registre = contrat")]
    else:
        f, tr, tx, ok = t["f1"], t["trust"], t["tx"], t["verified"]
        detail = (f"exclus on-chain au R{tr['excluded_at']}" if tr["excluded_at"] else f"▼ −{V.frc(tr['penalty'], 2)} par rejet" if len(tr["series"]) > 1 and tr["series"][-1] < tr["series"][0]
                  else " · ".join(tr["cheaters"]) if tr["cheaters"] else "aucun tricheur dans ce run" if tr["none"] else "connue après le 1er round")
        cards = [tile("bl", "F1 macro VAL global", V.frc(f["value"]), f"ACC {V.frc(f['acc'])}" if f["value"] is not None else "ACC après le 1er round", _spark(f["series"], 0.0, 1.0)),
                 tile("bad" if tr["excluded_at"] else "rs", "Confiance tricheurs", V.frc(tr["value"], 2), detail, _spark(tr["series"], 0.0, 1.0)),
                 tile("vi", "Blocs ancrés", str(t["blocks"]["value"]), "un bloc par round"),
                 tile("cy", "Transactions", S.num(tx["value"]), f"{tx['last_round']} au dernier round · {tx['active']} agents" if tx["last_round"] else "votes + décisions"),
                 tile("gr", "Vérifiés on-chain", f"{ok['value']} / {ok['total']}" if ok["total"] and ok["chain"] == "ok" else "—", {"ok": "registre = contrat", "connexion": "lecture de la chaîne…"}.get(ok["chain"], "chaîne sans réponse"))]
    return f'<div class="kpis">{"".join(cards)}</div>'


# ------------------------------------------------------------------------------------------------ round in progress
def phases_html(s, names) -> str:
    """7 circles joined by a line that fills up, then the rows of the rounds."""
    if s is None:
        steps = [{"name": n, "state": "todo", "seconds": None, "mean": None} for n in names]
        filled = 0.0
    else:
        x = V.phase_steps(s)
        steps, filled = x["steps"], x["filled"]
    out = []
    for i, st_ in enumerate(steps):
        if st_["state"] == "on":
            clock = f'{S.fr(st_["seconds"], 0)} s' + (f' / {S.fr(st_["mean"], 0)} s' if st_["mean"] else "")
        elif st_["state"] == "done" and st_["seconds"] is not None:
            clock = f'{S.fr(st_["seconds"], 0)} s'
        elif st_["mean"]:
            clock = f'moy. {S.fr(st_["mean"], 0)} s'
        else:
            clock = "—"
        out.append(f'<div class="ps ps-{st_["state"]} ph{i}"><div class="ring">{"✓" if st_["state"] == "done" else i + 1}</div><div class="pn">{e(st_["name"])}</div><div class="pt mono">{clock}</div></div>')
    return f'<div class="pipe"><div class="rail"><i style="width:{100 * filled:.1f}%"></i></div>{"".join(out)}</div>'


def frise_html(s, names) -> str:
    legend = '<div class="lg">' + "".join(f'<span><i class="ph{i}"></i>{e(n)}</span>' for i, n in enumerate(names)) + "</div>"
    if s is None:
        return ('<div class="subh"><span>Frise des rounds — chaque ligne = un round, chaque couleur = une phase</span></div><div class="idle">Aucun run en cours. '
                'Chaque round s\'ajoutera ici, phase par phase, dès le lancement.</div>' + legend)
    data = V.frise(s)
    if not data["rows"]:
        return '<div class="subh"><span>Frise des rounds — chaque ligne = un round, chaque couleur = une phase</span></div><div class="idle">La frise commence au premier round.</div>' + legend
    rows = []
    for x in data["rows"]:
        if x["pause_open"] or x["pause_s"] is not None:
            when = S.duration(x["pause_now_s"]) if x["pause_open"] else S.duration(x["pause_s"])
            rows.append(f'<div class="fr fr-pause"><span class="lab">⏸</span><span class="pz">pause avant R{x["round"]} · {when}, hors durée du round</span><span></span></div>')
        if x["parts"]:
            segs = "".join(f'<div class="seg ph{p["index"]}" style="width:{100 * p["seconds"] / data["longest"]:.2f}%" title="{e(names[p["index"]])} : {S.fr(p["seconds"], 0)} s"></div>' for p in x["parts"])
            rows.append(f'<div class="fr"><span class="lab">R{x["round"]}</span><div class="track">{segs}</div><span class="dur">{S.fr(x["total"], 0)} s</span></div>')
    return (f'<div class="subh"><span>Frise des rounds — chaque ligne = un round, chaque couleur = une phase</span><span class="mono">{len(data["rows"])} / {V.n_rounds_of(s)} rounds</span></div>'
            f'<div class="frise">{"".join(rows)}</div>' + legend)


# ------------------------------------------------------------------------------------------------ learning
def scores_html(s, n_planned: int) -> str:
    """Two bars per round: F1 macro and ACC of the global model; background of the column from the decisions of its block."""
    rows = s["rounds"]["value"] if s else []
    n = V.n_rounds_of(s) if s else n_planned
    p = s["progress"]["value"] if s else None
    current = p["round"] if s and s["run"]["live"] and not p["paused_round"] else None
    columns = V.score_columns(rows, n, current)
    head = V.f1_delta(rows)
    if head["value"] is None:
        chip, kind = "en attente du round 1", "off"
    elif head["delta"] is None:
        chip, kind = "premier round", "off"
    elif abs(head["delta"]) < 0.0005:
        chip, kind = f"= stable vs R{head['previous_round']}", "off"
    else:
        chip, kind = f"{'▲ +' if head['delta'] > 0 else '▼ −'}{V.frc(abs(head['delta']))} vs R{head['previous_round']}", "ok" if head["delta"] > 0 else "bad"
    ticks = tuple(i / 5 for i in range(6))      # graduations of a score, from 0 to 1
    y = "".join(f'<span style="bottom:{100 * t:.0f}%">{V.frc(t, 1)}</span>' for t in ticks)
    grid = "".join(f'<i class="gl" style="bottom:{100 * t:.0f}%"></i>' for t in ticks)
    slots, xs = [], []
    for c in columns:
        cls = "slot" + (f' slot-{c["kind"]}' if c["kind"] else "") + (" slot-cur" if c["current"] else "")
        if c["f1"] is not None:
            bars = f'<div class="bar f1" style="height:{100 * c["f1"]:.1f}%"><b>{V.frc(c["f1"])}</b></div>'
            if c["acc"] is not None:
                bars += f'<div class="bar acc" style="height:{100 * c["acc"]:.1f}%"><b>{V.frc(c["acc"])}</b></div>'
            slots.append(f'<div class="{cls}"><div class="pair">{bars}</div></div>')
        elif c["current"]:
            slots.append(f'<div class="{cls}"><span class="slw">en cours</span></div>')
        else:
            slots.append(f'<div class="{cls}"></div>')
        xs.append(f'<span class="{"cur" if c["current"] else ""}">R{c["round"]}</span>')
    grid_cols = f"grid-template-columns:repeat({n},minmax(0,1fr))"
    return ('<div class="fig2"><div class="fh"><div><div class="ft">Scores VAL du modèle global : F1 macro · ACC</div><div class="fs">calculés par l\'agrégateur à la fin de chaque round</div></div>'
            f'<div class="fv"><small>F1 macro · dernier round</small><b class="c-bl">{V.frc(head["value"])}</b><span class="dchip k-{kind}">{e(chip)}</span>'
            f'<small class="mono">{"ACC " + V.frc(head["acc"]) if head["acc"] is not None else ""}</small></div></div>'
            f'<div class="bc"><div class="bcy">{y}</div><div class="bcp" style="{grid_cols}">{grid}{"".join(slots)}</div><div class="bcx" style="{grid_cols}">{"".join(xs)}</div></div>'
            '<div class="axt"><span>axe Y : score (de 0 à 1)</span><span><i class="f1"></i>F1 macro</span><span><i class="acc"></i>ACC</span>'
            '<span><i class="bgbad"></i>fond rouge : global avec un modèle malveillant, ou figé</span><span><i class="bggood"></i>fond vert : global des seuls honnêtes</span><span>axe X : round</span></div></div>')


def _trust_style(v: float) -> str:
    """Colour scale of the heat map: red at 0, yellow, green at 1."""
    return f"background:hsl({round(v * 150)},68%,{62 if v < 0.2 else 58}%)"


def heat_html(s, n_planned: int, threshold: float) -> str:
    """Agents x rounds: the trust of each block, written in each cell."""
    blocks = V.blocks_of(s) if s else []
    rows = s["rounds"]["value"] if s else []
    n = V.n_rounds_of(s) if s else n_planned
    p = s["progress"]["value"] if s else None
    current = p["round"] if s and s["run"]["live"] and not p["paused_round"] else None
    data = V.heat_rows(blocks, n, threshold, current)
    trust = V.trust_of_cheaters(rows)
    excluded_at = next((x["round"] for x in rows if x["nouveaux_exclus"]), None)
    if not trust:
        chip, kind = "aucun tricheur" if s and V.cheater_free(s) else "en attente du round 1" if not rows else "rôles inconnus", "off"
    elif excluded_at:
        chip, kind = f"exclus on-chain au R{excluded_at}", "bad"
    elif trust[-1] < trust[0] or trust[-1] < 1.0:
        chip, kind = "▼ à chaque rejet", "wait"
    else:
        chip, kind = "aucun rejet", "off"
    grid = f"grid-template-columns:minmax(70px,17%) repeat({n},minmax(0,1fr))"
    head = '<span class="hh hh0">agent ↓ · round →</span>' + "".join(f'<span class="hh{" cur" if r == current else ""}">R{r}</span>' for r in range(1, n + 1))
    body = []
    for row in data:
        body.append(f'<span class="hn {AGENT_CLASS[row["agent"]]}">{e(row["agent"])}</span>')
        for c in row["cells"]:
            cur = " hc-cur" if c["current"] else ""
            if c["trust"] is None:
                body.append(f'<span class="hc hc-ex{cur}">✕</span>' if c["gone"] else f'<span class="hc hc-empty{cur}">{"…" if c["current"] else ""}</span>')
            elif c["gone"]:
                body.append('<span class="hc hc-ex">✕</span>')
            else:
                cross = "<sup>✕</sup>" if c["cross"] else ""
                body.append(f'<span class="hc{" thr" if c["below"] else ""}" style="{_trust_style(c["trust"])}">{V.frc(c["trust"], 2)}{cross}</span>')
    return ('<div class="fig2 tr"><div class="fh"><div><div class="ft">Confiance de chaque agent</div><div class="fs">lue dans le bloc de chaque round, comparé au contrat FLTrustRegistry</div></div>'
            f'<div class="fv"><small>tricheurs</small><b class="c-rs">{V.frc(trust[-1], 2) if trust else "—"}</b><span class="dchip k-{kind}">{e(chip)}</span></div></div>'
            f'<div class="hm" style="{grid}">{head}{"".join(body)}</div>'
            f'<div class="hscale"><span class="mono">0,00</span><i></i><span class="mono">1,00</span><em>contour rouge = sous le seuil d\'exclusion {V.frc(threshold, 2)} · ✕ = exclu par le contrat</em></div></div>')


def cards_html(s, threshold: float, moved=frozenset()) -> str:
    """5 cards: ring of trust, status (jumps when it changes), evolution, own F1, current state."""
    if s is None:
        rows = [{"agent": a, "status": "en attente", "excluded_round": None, "malicious": None, "trust": None, "previous": None, "threshold": threshold, "own_f1": None, "doing": "arrêté", "busy": False, "n_msg": None, "n_tx": None} for a in V.AGENTS]
    else:
        rows = V.card_rows(s, threshold)
    out = []
    for c in rows:
        status = c["status"]
        kind = {"ACCEPTED": "ok", "REJECTED": "wait", "EXCLU": "bad"}.get(status, "off")
        cls = "agc" + (" excl" if status == "EXCLU" else " bad" if c["malicious"] else "") + f' {AGENT_CLASS[c["agent"]]}'
        stamp = f'<div class="stamp">EXCLU · R{c["excluded_round"]}</div>' if c["excluded_round"] else ""
        role = "rôle connu après R1" if c["malicious"] is None else "malveillant" if c["malicious"] else "honnête"
        t, before = c["trust"], c["previous"]
        tk = "bad" if status == "EXCLU" or (t is not None and t < 0.45) else "rs" if c["malicious"] and t is not None and t < 1.0 else "ok"
        dash = f'{(t if t is not None else 0) * RING:.1f} {RING}'
        if t is None or before is None:
            evolution, ek = "—", "off"
        elif t < before:
            evolution, ek = f"▼ {V.frc(before, 2)} → {V.frc(t, 2)}", "bad"
        elif t > before:
            evolution, ek = f"▲ {V.frc(before, 2)} → {V.frc(t, 2)}", "ok"
        else:
            evolution, ek = "= stable", "ok"
        spin = '<i class="spin"></i>' if c["busy"] else ""
        counts = f'{c["n_msg"]} msg · {c["n_tx"] if c["n_tx"] is not None else "—"} tx' if c["n_msg"] is not None else ""
        pop = " pop" if c["agent"] in moved else ""
        out.append(f'<div class="{cls}">{stamp}<div class="agh"><span class="nm">{e(c["agent"])}</span><span class="chip{pop} k-{kind}">{e(status)}</span></div><div class="rl">{e(role)}</div>'
                   f'<div class="agb"><svg viewBox="0 0 72 72" class="ringsvg" role="img" aria-label="confiance {V.frc(t, 2)}"><circle class="r0" cx="36" cy="36" r="28"></circle>'
                   f'<circle class="r1 k-{tk}" cx="36" cy="36" r="28" stroke-dasharray="{dash}" transform="rotate(-90 36 36)"></circle>'
                   f'<text class="rv" x="36" y="38" text-anchor="middle">{V.frc(t, 2)}</text><text class="rl2" x="36" y="51" text-anchor="middle">confiance</text></svg>'
                   f'<div class="agm"><span>évolution <b class="mono k-{ek}">{evolution}</b></span><span>F1 propre <b class="mono">{V.frc(c["own_f1"])}</b></span>'
                   f'<span>{spin}<b>{e(c["doing"])}</b></span><span class="mono io">{counts}</span></div></div></div>')
    return f'<div class="agents">{"".join(out)}</div>'


# ------------------------------------------------------------------------------------------------ decision
def _cell(top: str, bottom: str, kind: str) -> str:
    return f'<td class="c-{kind}">{top}<small>{e(bottom)}</small></td>'


def matrix_html(d: dict) -> str:
    """Rows = evaluators, columns = models, each cell = F1 and vote, diagonal = own F1. A live round: votes read on the chain, no F1 before the block."""
    view = d["view"]
    active = view["active"]
    rows = []
    for i in active:
        cells = []
        for j in active:
            x = view["matrix"][i][j]
            f1 = V.frc(x["f1"]) if x["f1"] is not None else "—"
            if i == j:
                cells.append(_cell(f1, "propre", "self"))
            elif x["vote"]:
                star = "*" if x.get("concerted") else ""
                cells.append(_cell(f1, x["vote"] + star, "ok" if x["vote"] == "ACCEPT" else "no"))
            else:
                cells.append(_cell(f1, "vote à venir", "wait"))
        rows.append(f'<tr><th scope="row" class="{AGENT_CLASS[i]}">{e(i)}</th>{"".join(cells)}</tr>')
    head = "".join(f'<th scope="col">{e(a)}</th>' for a in active)
    star = "* vote concerté des tricheurs · " if any(x.get("concerted") for row in view["matrix"].values() for x in row.values()) else ""
    return ('<div class="panel dec-panel"><div class="ptitle">Évaluation croisée — F1 de chaque modèle sur les données de l\'évaluateur, puis vote</div>'
            f'<table class="mx"><thead><tr><th class="mx0">éval. ↓ · modèle →</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
            f'<p class="pnote">{star}vert = ACCEPT · rouge = REJECT · diagonale = F1 propre</p></div>')


def consensus_html(d: dict, note: str, state=None) -> str:
    """Same drawing: votes counted, decision, trust and weight of the block; the majority is the rule of the contract. Under it: where the
    decision is (state, run_view.decision_state), then what the block says (note)."""
    view = d["view"]
    majority = view["consensus"][0]["majority"] if view["consensus"] else None
    n_voters = len(view["active"]) - 1
    rows = []
    words = {"ACCEPTED": "modèle agrégé", "REJECTED": "modèle écarté", "ABSTAIN": "sans majorité"}
    for x in view["consensus"]:
        decision = x["decision"]
        dk = {"ACCEPTED": "ok", "REJECTED": "reject", "ABSTAIN": "self"}.get(decision, "wait")
        decided = _cell(e(decision), words[decision], dk) if decision else _cell("…", "en attente", "wait")
        before = x["trust_before"] if "trust_before" in x else None
        move = "initiale" if before is None else "= stable" if x["trust"] == before else f"▼ {V.frc(before - x['trust'], 2)}" if x["trust"] is not None and x["trust"] < before else f"▲ {V.frc((x['trust'] or 0) - before, 2)}"
        trust = _cell(V.frc(x["trust"], 2), move, "self" if x["trust"] == 1.0 else "low") if x["trust"] is not None else _cell("—", "avant décision", "wait")
        weight = _cell(V.frc(x["weight"]), "dans le global", "bl") if x["weight"] is not None else _cell("—", "aucun", "self")
        rows.append(f'<tr><th scope="row" class="{AGENT_CLASS[x["agent"]]}">{e(x["agent"])}</th>'
                    + _cell(str(x["accept"]), f"sur {n_voters}", "ok" if x["accept"] else "self") + _cell(str(x["reject"]), f"sur {n_voters}", "no" if x["reject"] else "self")
                    + decided + trust + weight + "</tr>")
    title = f'{majority} ACCEPT sur {n_voters}' if majority is not None else "pas assez de votants"
    line = " · ".join(x for x in ((f'<b class="dstate k-{state["kind"]}">{e(state["text"])}</b>' if state and state["text"] else ""), e(note)) if x)
    return (f'<div class="panel dec-panel"><div class="ptitle">Consensus calculé par le contrat — majorité requise : <b class="mono">{e(title)}</b></div>'
            '<table class="mx"><thead><tr><th class="mx0">modèle de ↓</th><th scope="col">ACCEPT</th><th scope="col">REJECT</th><th scope="col">décision</th><th scope="col">confiance</th><th scope="col">poids</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table><p class="pnote">{line}</p></div>')


# ------------------------------------------------------------------------------------------------ network
def _route(route) -> str:
    """Path of a packet in the coordinates of the diagram."""
    kind, arg = route
    cy = {a: y + AGENT_H // 2 for a, y in zip(V.AGENTS, AGENT_Y)}
    v = [y + VALIDATOR_H // 2 for y in VALIDATOR_Y]
    if kind == "agent_prosody":
        return f"M190,{cy[arg]} C300,{cy[arg]} 305,{PROSODY_C} 415,{PROSODY_C}"
    if kind == "agent_redis":
        return f"M190,{cy[arg]} C300,{cy[arg]} 305,{REDIS_C} 415,{REDIS_C}"
    if kind == "agent_chain":
        return f"M190,{cy[arg]} C560,{cy[arg]} 760,{v[0]} 990,{v[0]}"
    if kind == "prosody_agent":
        return f"M415,{PROSODY_C} C305,{PROSODY_C} 300,{cy[arg]} 190,{cy[arg]}"
    if kind == "prosody_agg":
        return f"M615,{PROSODY_C} C655,{PROSODY_C} 650,{AGG_C} 690,{AGG_C}"
    if kind == "redis_agg":
        return f"M615,{REDIS_C} C655,{REDIS_C} 650,{AGG_C} 690,{AGG_C}"
    if kind == "agg_prosody":
        return f"M690,{AGG_C} C650,{AGG_C} 655,{PROSODY_C} 615,{PROSODY_C}"
    if kind == "agg_chain":
        return f"M900,{AGG_C} C945,{AGG_C} 945,{v[arg]} 990,{v[arg]}"
    if kind == "validators":
        return f"M1190,{v[0]} C1214,{v[0]} 1214,{v[arg]} 1190,{v[arg]}"
    raise ValueError(kind)


def network_html(s) -> str:
    """The diagram, in one SVG that scales with the page. The links light up in the colour of their packets; the packets follow the real phase."""
    n = V.network(s)
    used = {(route, kind) for route, kind, _ in n["packets"]}
    kinds = {kind for _, kind in used}
    parts = [f'<svg class="topo" viewBox="0 0 {NET_W} {NET_H}" role="img" aria-label="Réseau du système réel">']
    for x, w, title in LANES:
        parts.append(f'<rect class="lane" x="{x}" y="0" width="{w}" height="{NET_H}" rx="14"></rect><text class="lane-t" x="{x + w / 2}" y="22" text-anchor="middle">{e(title)}</text>')

    def link(route):
        on = next((kind for r, kind in used if r == route), None)
        d = _route(route)
        return f'<path class="lk{" lk-" + on + " flow" if on else ""}" d="{d}"></path>'
    for a in V.AGENTS:
        for kind in ("agent_prosody", "agent_redis", "agent_chain", "prosody_agent"):
            if kind == "prosody_agent" and ("prosody_agent", a) not in {r for r, _ in used}:
                continue
            parts.append(link((kind, a)))
    parts += [link(("prosody_agg", None)), link(("redis_agg", None)), link(("agg_prosody", None))]
    parts += [link(("agg_chain", j)) for j in range(4)] + [link(("validators", j)) for j in (1, 2, 3)]

    def node(x, y, w, h, title, sub, cls, tag=""):
        tag_svg = ""
        if tag:
            tw = 7 * len(tag) + 12
            tag_svg = f'<rect class="tagm" x="{x + w - tw - 6}" y="{y + 7}" width="{tw}" height="16" rx="4"></rect><text class="tagm-t" x="{x + w - tw / 2 - 6}" y="{y + 19}" text-anchor="middle">{e(tag)}</text>'
        return (f'<g class="node {cls}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12"></rect><circle class="nd" cx="{x + 14}" cy="{y + 21}" r="4"></circle>'
                f'<text class="nt" x="{x + 26}" y="{y + 26}">{e(title)}</text><text class="ns" x="{x + 12}" y="{y + h - 12}">{e(sub)}</text>{tag_svg}</g>')
    live = n["phase"] is not None
    for a, y in zip(V.AGENTS, AGENT_Y):
        x = n["agents"][a]
        hot = " hot" if x["active"] and n["phase"] in (0, 1, 2, 3) else ""
        tag = ("exclu" if x["off"] else "malveillant" if x["malicious"] else "")
        parts.append(node(10, y, 180, AGENT_H, a, x["action"], f'{AGENT_CLASS[a]}{" off" if x["off"] else hot}', tag))
    parts.append(node(415, PROSODY_Y, 200, HUB_H, "Prosody", "relaie les messages signés" if n["prosody_on"] else "XMPP · FIPA-ACL signés", "n-acl" + (" hot" if n["prosody_on"] else "")))
    parts.append(node(415, REDIS_Y, 200, HUB_H, "Redis", "transfère les poids" if n["redis_on"] else "poids des modèles", "n-weights" + (" hot" if n["redis_on"] else "")))
    parts.append(node(690, AGG_Y, 210, AGG_H, "Agrégateur", n["aggregator"], "n-agg big" + (" hot" if live and n["phase"] >= 4 else ""), f'R{n["round"]}' if n["round"] else ""))
    for j, y in enumerate(VALIDATOR_Y):
        head = f'#{n["head"]}' if n["head"] is not None else "—"
        sub = f"valide (QBFT) · bloc {head}"
        hot = " vhot" if n["phase"] in (3, 4, 6) else ""
        parts.append(node(990, y, 200, VALIDATOR_H, f"Validateur {j + 1}", sub, "n-block" + hot))
    delays = {}
    for route, kind, label in n["packets"]:
        k = delays[kind] if kind in delays else 0
        delays[kind] = k + 1
        width = 7.4 * len(label) + 20
        d = _route(route)
        parts.append(f'<g class="pk pk-{kind}" style="offset-path:path(\'{d}\');animation-delay:{0.45 * k:.2f}s"><rect x="{-width / 2:.1f}" y="-11" width="{width:.1f}" height="22" rx="11"></rect>'
                     f'<text text-anchor="middle" y="4">{e(label)}</text></g>')
    parts.append("</svg>")
    legend = '<div class="nlg">' + "".join(f'<span class="nl-{k}{" on" if k in kinds else ""}"><i>{e(tag)}</i>{e(text)}</span>' for k, tag, text in NET_LEGEND) + "</div>"
    return '<div class="topow">' + "".join(parts) + "</div>" + legend, n["line"]


# ------------------------------------------------------------------------------------------------ blocks
def _short(h, n: int = 8) -> str:
    return e(str(h)[:n]) + "…" if h else "—"


def block_card(b: dict, selected: bool, first: bool = True, tampered: bool = False) -> str:
    """Card of a block of the aggregator; `tampered`: a falsification is shown for this round, on a copy (the block itself keeps its check)."""
    if b["state"] == "verified":
        stamp = f'<span class="ver ver-ok">✓ {b["n_ok"]}/{b["n"]}</span>'
    elif b["state"] == "mismatch":
        stamp = f'<span class="ver ver-bad">✗ {b["n_ok"]}/{b["n"]}</span>'
    else:
        stamp = '<span class="ver ver-wt"><i class="spin"></i>vérif…</span>'
    besu = f'Besu #{b["besu_block"]} · {b["n_tx"]} tx' if b["besu_block"] is not None else "Besu : lecture en cours"
    arrow = "" if first else '<span class="lnk"></span>'
    return (f'<div class="bw">{arrow}<div class="blk{" sel" if selected else ""}"><div class="bh"><span class="bt">R{b["round"]}</span>{stamp}</div><div class="bdec k-{b["kind"]}"><span>{e(b["decision"])}</span></div>'
            f'<div class="bmini">{besu}</div><div class="bhash"><span>{_short(b["previous"])}</span><i>→</i><span class="me">{_short(b["hash"])}</span></div>'
            + ('<div class="tmk">copie falsifiée</div>' if tampered else "") + '</div></div>')


def selected_html(b: dict, reg: dict, ch_gas=None) -> str:
    """Panel « Bloc sélectionné »: everything the block says, with what the chain answered."""
    intact = "intègre ✓" if b["intact"] else "écart de chaînage"
    copies = "copies identiques ✓" if reg["copies_identical"] else "copies différentes"
    n_copies = len(reg["processes"])
    if b["state"] == "verified":
        verified, vk = f"ON-CHAIN VERIFIED {b['n_ok']}/{b['n']}", "ok"
    elif b["state"] == "mismatch":
        verified, vk = f"MISMATCH {b['n_ok']}/{b['n']} : {', '.join(b['differences'])}", "bad"
    else:
        verified, vk = "en cours…", "off"
    honest = " – ".join(V.frc(x, 2) for x in b["trust_honest"]) or "—"
    cheaters = " – ".join(V.frc(x, 2) for x in b["trust_cheaters"])
    trust = f"honnêtes {honest}" + (f' · <span class="k-rs">tricheurs {cheaters}</span>' if cheaters else "")
    accepted = ", ".join(b["accepted"]) if b["accepted"] else "aucun (global inchangé)"
    anchor = (f'bloc #{b["besu_block"]} · {b["n_tx"]} transactions · gas {S.num(b["gas"])}' if b["besu_block"] is not None else "lecture en cours")
    contract = "décisions du contrat = console ✓" if b["state"] == "verified" else "écart" if b["state"] == "mismatch" else "en attente de la vérification"
    kv = [("bloc", f'R{b["round"]} · <span class="{"k-ok" if b["intact"] else "k-bad"}">{intact}</span> · <span class="{"k-ok" if reg["copies_identical"] else "k-bad"}">{n_copies} {copies}</span>'),
          ("décision", f'<span class="k-{b["kind"]}">{e(b["decision"])}</span>'), ("modèles acceptés", e(accepted)),
          ("scores du global", f'F1 macro {V.frc(b["f1"])} · ACC {V.frc(b["acc"])}'), ("actifs · votes", f'{b["n_active"]} agents · {b["n_votes"]} votes'), ("confiance", trust),
          ("exclus", f'<span class="{"k-bad" if b["excluded"] else "k-off"}">{e(b["excluded_text"])}</span>'), ("hash du bloc", e(b["hash"][:24]) + "…"), ("bloc précédent", e(b["previous"][:24]) + "…"),
          ("racine de Merkle", e(b["merkle"][:24]) + "…"), ("modèle global", e(b["global_hash"][:24]) + "…"), ("ancrage Besu", anchor),
          ("vérification", f'<span class="k-{vk}">{e(verified)}</span>'), ("contrat", f'<span class="k-{"ok" if b["state"] == "verified" else "bad" if b["state"] == "mismatch" else "off"}">{e(contract)}</span>')]
    return '<div class="panel"><div class="ptitle">Bloc sélectionné</div><div class="kv">' + "".join(f"<span>{e(k)}</span><b>{v}</b>" for k, v in kv) + "</div></div>"


def tamper_html(t: dict, channels, texts) -> str:
    """The 5 controls of a falsification, then the alarm: what the controls found on the copy."""
    rows = []
    found = 0
    proofs = t["evidence"] if "evidence" in t else {}
    for i, ch in enumerate(channels):
        hit, detail = t["detections"][ch]
        found += hit is True
        word, kind = {True: ("✗ DÉTECTÉ", "bad"), False: ("✓ inchangé", "ok"), None: ("– non comparé", "off")}[hit]
        lines = "".join(f'<li>R{x["round"]} · {e(x["what"])} <span class="mono">{e(x["copy"])}</span> ≠ <span class="mono">{e(x["reference"])}</span> '
                        f'<small>({e(x["source"])})</small></li>' for x in proofs.get(ch, [])) if hit else ""
        rows.append(f'<div class="ctl" style="animation-delay:{0.15 * i:.2f}s"><div class="ctl-h"><span>{e(texts[ch])}<small> — {e(detail)}</small></span><b class="mono k-{kind}">{word}</b></div>'
                    + (f'<ul class="proof">{lines}</ul>' if lines else "") + "</div>")
    verdict = (f'<div class="alarm">⚠ FALSIFICATION DÉTECTÉE — {found} / {len(channels)} contrôles · {"registre d" + chr(39) + "origine intact" if t["original_intact"] else "registre d" + chr(39) + "origine modifié"}</div>'
               if found else f'<div class="alarm-none">Aucun des {len(channels)} contrôles ne détecte la falsification</div>')
    rounds = t["rounds"] if "rounds" in t else [t["round"]]
    where = f'bloc R{rounds[0]}' if len(rounds) == 1 else "blocs " + " et ".join(f"R{r}" for r in rounds)
    moved = f'<br><small>{e(t["moved"])}</small>' if t.get("moved") else ""
    safe = ('<div class="tsafe">Le registre réel et la blockchain sont inchangés : seule une copie en mémoire a été modifiée.</div>' if t["original_intact"]
            else '<div class="tsafe k-bad">Le registre d\'origine a changé pendant l\'essai.</div>')
    return (f'<div class="pnote tfirst"><b>Copie du registre de {e(t["agent"])}, {where}</b><br>{e(t["label"])} : {e(t["what"])}{moved}</div>'
            f'<div class="ctr">{"".join(rows)}{verdict}</div>{safe}')


# ------------------------------------------------------------------------------------------------ journals
def log_html(rows: list, empty: str = "Rien pour l'instant.") -> str:
    import time
    if not rows:
        return f'<div class="log"><div class="idle">{e(empty)}</div></div>'
    timed = any(x["t"] for x in rows)                      # a column of times is never empty: without any time, no column
    lines = []
    for x in reversed(rows):
        when = (f'<span class="lt">{time.strftime("%H:%M:%S", time.localtime(x["t"])) if x["t"] else "—"}</span>') if timed else ""
        lines.append(f'<div class="ll{" ll-" + x["kind"] if x["kind"] else ""}{"" if timed else " ll-nt"}">{when}<span class="lr">{"R" + str(x["round"]) if x["round"] is not None else "tous"}</span><span>{e(x["text"])}</span></div>')
    return f'<div class="log">{"".join(lines)}</div>'
