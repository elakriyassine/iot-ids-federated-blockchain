"""
Display of the incident report of the demo — pure functions, the report itself is never changed.

The report is produced by src_fl.demo_v2.rapport_incident: hybrid report of the LLM v2 (DETECT written by the code,
ANALYSIS / RESPOND / RECOVER by the LLM, the code of 08e) when its server answers, otherwise the v2 template report of
src_fl.rapports (the one evaluated in 08c / 08e), shown as such.

Display rule (declared in ERRATA_ET_PRECISIONS.md): the generation stops at a token limit, so the last line of a
section written by the LLM can be a sentence cut in the middle. At DISPLAY only, the last line of an LLM section is
hidden when it does not end with a final punctuation mark; the complete text stays in the result and is shown in the
« texte brut » expander. Sections written by the code or by the templates are shown as they are.

The LLM v2 server returns only its own sections (ANALYSIS / RESPOND / RECOVER) in « sections »; DETECT, written
by the code, is only in the final text. display_sections reads it there (src_fl.rapports_v2.decouper, the splitter of
the final report), so the DETECT card is never empty. section_html renders every line of a section as an item of one
bullet list, on ONE line of HTML: st.markdown re-parses as Markdown the lines of a multi-line HTML string that follow
the <style> block (the cause of the first line shown as « - text » and of the next ones as Markdown bullets).

Display only (the report is never changed): the attention weights are not an explanation of the decision, so
every line about the attention of the model (DETECT « Temporal focus … (attention) », a line of ANALYSIS) is hidden,
and the note « (not an attribution) » of the MITRE context line is removed. The « texte brut » expander is replaced by
a download of the report AS DISPLAYED (plain_text).

Display only (the report, the text sent to the LLM and the output control are never changed): the line of run traceability of DETECT
(src_fl/rapports.py writes its fields on one line, joined by spaces) is shown on separate lines, with only the fields that have a value; the
« not available » of the ledger block and of the Besu anchoring become one short sentence (trace_lines).
"""
import re
from html import escape

from src_fl import rapports_v2

FINAL_PUNCTUATION = ".!?…"
CLOSING = "\"'’”»)]"
ORIGIN_LABELS = {"code": "code", "LLM": "LLM v2", "gabarit": "gabarit v2"}
ATTENTION_CONTEXT = re.compile(r"\bt\d+\b|step|peak|focus|weight|mechanism|model|temporal")
NOT_ATTRIBUTION = " (not an attribution)"
TRACE_HEAD = "FIX3 traceability: "
TRACE_FIELDS = ("Round: ", "Global model hash (prefix): ", "Ledger block hash (prefix): ", "Besu transaction registerGlobalModelHash (prefix): ", "Besu anchoring: ")
TRACE_SPLIT = re.compile(" (?=" + "|".join(re.escape(f) for f in TRACE_FIELDS) + ")")
ANCHORS = TRACE_FIELDS[3:4]       # only a Besu transaction anchors the hash on the chain
MISSING = "not available"
NOT_ANCHORED = "This model hash is not anchored on Besu."


def about_attention(line: str) -> bool:
    """A line about the attention of the MODEL (« Temporal focus: T6 of 15 (attention) », « the attention of the model
    peaks at T6 »), not an ordinary use of the word (« requires immediate attention »)."""
    low = (line or "").lower()
    return "attention" in low and bool(ATTENTION_CONTEXT.search(low))


def shown_line(line: str):
    """None for a line about the attention of the model; otherwise the line without « (not an attribution) »."""
    if about_attention(line):
        return None
    return line.replace(NOT_ATTRIBUTION, "")


def trace_lines(line: str) -> list:
    """The line of run traceability as separate lines: model, round, hash of the global model, then the ledger block and the Besu transaction
    if they have a value; without a Besu transaction, the one sentence NOT_ANCHORED. Any other line: [line]."""
    lead = "- " if line.startswith("- ") else ""
    body = line[len(lead):]
    if not body.startswith(TRACE_HEAD) or body[len(TRACE_HEAD):].startswith(MISSING):
        return [line]
    parts = TRACE_SPLIT.split(body)
    out, anchored = [f"Model: {parts[0][len(TRACE_HEAD):]}"], False
    for p in parts[1:]:
        label = next(f for f in TRACE_FIELDS if p.startswith(f))
        if label == "Besu anchoring: " or p[len(label):].startswith(MISSING):
            continue
        anchored = anchored or label in ANCHORS
        out.append(p)
    if not anchored:
        out.append(NOT_ANCHORED)
    return [lead + x for x in out]


def shown_text(text: str) -> str:
    return "\n".join(y for x in (shown_line(ln) for ln in (text or "").split("\n")) if x is not None for y in trace_lines(x))


def ends_with_final_punctuation(line: str) -> bool:
    t = line.rstrip().rstrip(CLOSING).rstrip()
    return bool(t) and t[-1] in FINAL_PUNCTUATION


def trim_last_line(text: str):
    """(text shown, hidden line or None): the last non-empty line is hidden if it has no final punctuation."""
    lines = (text or "").rstrip().split("\n")
    if lines and lines[-1].strip() and not ends_with_final_punctuation(lines[-1]):
        return "\n".join(lines[:-1]).rstrip(), lines[-1].strip()
    return "\n".join(lines).rstrip(), None


def display_sections(rapport: dict) -> list:
    """[{section, origin, label, text, hidden}] in the order of the report; the rule applies to LLM sections only.
    A section absent from rapport["sections"] (DETECT of the LLM v2 report) is read in the final text."""
    out, final = [], None
    for sec, origin in rapport["origine"].items():
        raw = rapport["sections"].get(sec)
        if raw is None:
            final = rapports_v2.decouper(rapport["texte"]) if final is None else final
            raw = final.get(sec, "")
        text, hidden = trim_last_line(raw) if origin == "LLM" else ((raw or "").rstrip(), None)
        out.append({"section": sec, "origin": origin, "label": ORIGIN_LABELS[origin], "text": shown_text(text),
                    "hidden": hidden})
    return out


def plain_text(rapport: dict) -> str:
    """The report as displayed, as plain text (download of page 1): one title per section, one « - » line per item."""
    return "\n\n".join(x["section"] + "\n" + "\n".join(f"- {i}" for i in items(x["text"]))
                       for x in display_sections(rapport)) + "\n"


def items(text: str) -> list:
    """Lines of a section as list items: blank lines skipped, the leading « - » bullet mark removed, text unchanged."""
    out = []
    for line in (text or "").split("\n"):
        t = line.strip()
        if t:
            out.append(t[2:] if t.startswith("- ") else t)
    return out


def section_html(name: str, origin: str, text: str, extra: str = "") -> str:
    """Card of one section: title, origin, then one bullet list; one line of HTML (no newline)."""
    lis = "".join(f"<li>{escape(x)}</li>" for x in items(text))
    return (f'<div class="v2-sec"><b>{escape(name)}</b><span class="v2-o v2-o-{escape(origin)}">'
            f'{escape(ORIGIN_LABELS[origin])}</span>{extra}<ul class="v2-list">{lis}</ul></div>')
