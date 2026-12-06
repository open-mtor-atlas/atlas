"""Jednostrankova tisknutelna mapa evidence (A4 PDF) -- papers/mtor-evidence-map-a4.pdf.

Petr 6. 12. 2026: mapa se obnovuje CTVRTLETNE, ne pri kazdem deployi (stabilni verze,
kterou lze dat na papire a citovat). build_pages.py vola maybe_build() pri kazdem
behu; PDF se prestavi jen kdyz posledni snimek je z jineho kalendarniho ctvrtleti
nez dnesek, nebo s --force.

Pevne je jen rozvrzeni a vyber 15 vazeb (EDGES nize). Z dat se pocita:
  - styl kazde sipky (lidska / zvireci / jen molekularni studie) z tiers hrany,
  - aktivace vs inhibice ze sign,
  - ikona hodin z temporal_evidence == "Direct time course",
  - ctyri cisla, pocet mysich studii u rapamycinu a datum snimku.
Kdyz vazba z EDGES v datech chybi nebo neni publikovana, build se zastavi s chybou
(rozvrzeni je potreba upravit rucne) -- stare PDF zustane.

PDF tiskne Chrome bez okna (--headless --print-to-pdf). Kdyz Chrome neni, jen
varuje a nic nemeni. Metadata snimku: papers/mtor-evidence-map-a4.json (cte je
build_pages.py, build_timing_page.py a build_evidence_audit.py pro datum v odkazech).

  py build_evidence_map.py            # jen kdyz je ctvrtleti nove
  py build_evidence_map.py --force    # hned
  py build_evidence_map.py --html-only  # jen HTML do _work_evidence_map/ (kontrola)
"""
import base64, datetime, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PDF = os.path.join(HERE, "papers", "mtor-evidence-map-a4.pdf")
META = os.path.join(HERE, "papers", "mtor-evidence-map-a4.json")
# Nahled mapy na /about/research-focus/ (Petr 6. 12. 2026). Vznika ze stejneho
# HTML jako PDF, aby obrazek a PDF nikdy nebyly z jinych snimku.
THUMB = os.path.join(HERE, "papers", "mtor-evidence-map-a4.webp")
THUMB_W = 480
QR = os.path.join(HERE, "brand", "mtor-atlas-qr.svg")
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


def long_date(iso):
    d = datetime.date.fromisoformat(iso)
    return "%d %s %d" % (d.day, MONTHS[d.month - 1], d.year)


def snapshot_date():
    """Datum snimku mapy pro odkazy na webu, napr. '5 December 2026'."""
    try:
        return long_date(json.load(open(META, encoding="utf-8"))["snapshot"])
    except Exception:
        return None


def quarter(d):
    return (d.year, (d.month - 1) // 3)


def is_due(today=None):
    today = today or datetime.date.today()
    try:
        snap = datetime.date.fromisoformat(json.load(open(META, encoding="utf-8"))["snapshot"])
    except Exception:
        return True
    return quarter(snap) != quarter(today)


# ---------------------------------------------------------------- data
HUMAN, ANIMAL = {"A", "B"}, {"C"}


def load():
    S = json.load(open(os.path.join(HERE, "atlas_data", "studies_baked.json"), encoding="utf-8"))
    R = json.load(open(os.path.join(HERE, "atlas_data", "relations_baked.json"), encoding="utf-8"))["edges"]
    return S, [e for e in R if e.get("published")]


def reach(e):
    t = set(e.get("tiers") or [])
    return "H" if t & HUMAN else ("A" if t & ANIMAL else "M")


def compute(S, P):
    coded = [s for s in S if (s.get("tier") or "")[:1] in "ABCD"]
    human = [s for s in coded if (s.get("tier") or "")[:1] in "AB"]
    by = {e["id"]: e for e in P}
    rapa = by.get("RAPA-LONGEVITY")
    return {
        "studies": len(S), "coded": len(coded), "human": len(human),
        "links": len(P),
        "links_human": sum(1 for e in P if reach(e) == "H"),
        "links_single": sum(1 for e in P if len(e.get("st") or []) == 1),
        "links_time": sum(1 for e in P if e.get("temporal_evidence") == "Direct time course"),
        "mouse_lifespan": len(rapa["st"]) if rapa else None,
        "by": by,
    }


# ---------------------------------------------------------------- layout
W, H = 794, 1123
CW, CH = 130, 44
CX = {1: 85, 2: 265, 3: 445, 4: 625}
RY = {"in": 50, "p1": 145, "p2": 225, "cx": 330, "out": 450, "auto": 535}
STY = {"M": dict(c="#6e6e6e", w=1.6, dash="5 4"),
       "A": dict(c="#26303f", w=2.4, dash=None),
       "H": dict(c="#c2410c", w=4.5, dash=None),
       "N": dict(c="#8a93a3", w=1.6, dash=None)}
NAMES = {"INS-PI3K": ("Insulin", "PI3K"), "PI3K-AKT": ("PI3K", "Akt"), "AKT-TSC": ("Akt", "TSC"),
         "AMPK-TSC": ("AMPK", "TSC"), "TSC-RHEB": ("TSC", "Rheb"), "RHEB-MTORC1": ("Rheb", "mTORC1"),
         "RAG-MTORC1": ("Rag GTPases", "mTORC1"), "RAPA-MTORC1": ("Rapamycin", "mTORC1"),
         "RAPA-MTORC2": ("Rapamycin", "mTORC2"), "MTORC2-AKT": ("mTORC2", "Akt"),
         "MTORC1-S6K1": ("mTORC1", "S6K1"), "MTORC1-4EBP1": ("mTORC1", "4E-BP1"),
         "MTORC1-ULK1": ("mTORC1", "ULK1"), "MTORC1-TFEB": ("mTORC1", "TFEB"),
         "ULK1-AUTOPHAGY": ("ULK1", "autophagy")}
# id: (x, y, n, orient, direction, clock position or None, extra plain segment before it)
EDGES = [
    ("INS-PI3K", 85, 72, 50, "v", "down", (95, 88), None),
    ("PI3K-AKT", 85, 167, 35, "v", "down", (95, 176), None),
    ("AKT-TSC", 150, 225, 49, "h", "right", (166, 198), None),
    ("AMPK-TSC", 265, 72, 130, "v", "down", (275, 128), None),
    ("TSC-RHEB", 330, 225, 49, "h", "right", (346, 198), None),
    ("RHEB-MTORC1", 445, 247, 60, "v", "down", (455, 268), None),
    ("RAG-MTORC1", 511, 330, 114, "h", "left", (559, 304), (625, 72, 258, "v", "down")),
    ("RAPA-MTORC1", 330, 330, 49, "h", "right", (346, 304), None),
    ("RAPA-MTORC2", 151, 330, 49, "h", "left", (166, 304), None),
    ("MTORC2-AKT", 85, 248, 60, "v", "up", (95, 269), None),
    ("MTORC1-S6K1", 85, 404, 23, "v", "down", (95, 407), None),
    ("MTORC1-4EBP1", 265, 404, 23, "v", "down", (275, 407), None),
    ("MTORC1-ULK1", 445, 404, 23, "v", "down", (455, 407), None),
    ("MTORC1-TFEB", 625, 404, 23, "v", "down", (635, 407), None),
    ("ULK1-AUTOPHAGY", 445, 472, 40, "v", "down", (455, 483), None),
]


class Svg:
    def __init__(self):
        self.k = 0

    def seg(self, x, y, n, orient, direction, kind, head, label=None):
        s = STY[kind]; sw = s["w"]
        h = 2 * sw if head == "arrow" else (1 if head == "bar" else 0)
        if orient == "h":
            left, top, wd, ht = x, y - 4, n, 8
            d = "M 0 4 L %g 4" % (n - h) if direction == "right" else "M %d 4 L %g 4" % (n, h)
        else:
            left, top, wd, ht = x - 4, y, 8, n
            d = "M 4 0 L 4 %g" % (n - h) if direction == "down" else "M 4 %d L 4 %g" % (n, h)
        dash = " stroke-dasharray: %s;" % s["dash"] if s["dash"] else ""
        defs = me = ""
        if head:
            self.k += 1; mid = "head-%d" % self.k
            if head == "arrow":
                defs = ('<defs><marker id="%s" orient="auto" markerWidth="5" markerHeight="5" refX="2" refY="2" overflow="visible">'
                        '<path d="M0 0 L4 2 L0 4 Z" fill="%s" stroke="none" style="stroke: none; fill: %s"/></marker></defs>' % (mid, s["c"], s["c"]))
            else:
                defs = ('<defs><marker id="%s" orient="auto" markerWidth="2" markerHeight="8" refX="1" refY="4" overflow="visible">'
                        '<path d="M1 0 L1 8" fill="none" stroke="%s" style="fill: none; stroke: %s; stroke-dasharray: none; stroke-width: 1.4"/></marker></defs>' % (mid, s["c"], s["c"]))
            me = ' marker-end="url(#%s)"' % mid
        a = 'role="img" aria-label="%s"' % label if label else 'aria-hidden="true"'
        return ('<svg %s width="%d" height="%d" viewBox="0 0 %d %d" preserveAspectRatio="none" '
                'style="position: absolute; left: %dpx; top: %dpx; width: %dpx; height: %dpx; overflow: visible; fill: none; '
                'stroke: %s; stroke-width: %s;%s stroke-linecap: round; stroke-linejoin: round">%s<path d="%s"%s></path></svg>'
                % (a, wd, ht, wd, ht, left, top, wd, ht, s["c"], sw, dash, defs, d, me))


SUB = "font-size: 10.5px; line-height: 13px; font-weight: 500; opacity: 0.75"
PAL = {"in": ("#ffffff", "#7f9fc0", "#16324f"), "sig": ("#ffffff", "#b5ad9f", "#2b2722"),
       "c1": ("#1f2a44", "#1f2a44", "#ffffff"), "c2": ("#46536f", "#46536f", "#ffffff"),
       "drug": ("#f7e7bd", "#c29a3f", "#4a3708"), "out": ("#ffffff", "#86b59a", "#173d27"),
       "proc": ("#d9eee1", "#86b59a", "#173d27")}


def card(c, r, label, sub=None, kind="sig"):
    p = PAL[kind]
    inner = '<span><b style="font-weight: 600">%s</b>%s</span>' % (label, ('<br><span style="%s">%s</span>' % (SUB, sub)) if sub else "")
    return ('<div style="position: absolute; left: %dpx; top: %dpx; width: %dpx; height: %dpx; box-sizing: border-box; padding: 3px 8px; '
            'display: flex; align-items: center; justify-content: center; text-align: center; font-size: 13.5px; line-height: 16px; '
            'background: %s; border: 1.5px solid %s; border-radius: 10px; color: %s">%s</div>'
            % (CX[c] - CW // 2, RY[r] - CH // 2, CW, CH, p[0], p[1], p[2], inner))


CLK = ('<svg aria-hidden="true" width="11" height="11" viewBox="0 0 12 12" style="fill: none; stroke: #1f2a44; stroke-width: 1.4; '
       'stroke-linecap: round"><circle cx="6" cy="6" r="5"></circle><path d="M6 3 L6 6 L8.2 7.3"></path></svg>')


def clock(l, t, label="followed over time"):
    return ('<div role="img" aria-label="%s" style="position: absolute; left: %dpx; top: %dpx; width: 18px; height: 18px; box-sizing: border-box; '
            'border-radius: 9px; background: #fff7d6; border: 1.2px solid #1f2a44; display: flex; align-items: center; justify-content: center">%s</div>'
            % (label, l, t, CLK))


def band(top, h, fill, label):
    return ('<div style="position: absolute; left: 0px; top: %dpx; width: 706px; height: %dpx; background: %s; border-radius: 12px"></div>'
            '<div style="position: absolute; left: 162px; top: %dpx; font-size: 10px; line-height: 12px; letter-spacing: 1.3px; font-weight: 600; '
            'color: #4f5868; text-transform: uppercase">%s</div>' % (top, h, fill, top + 7, label))


KIND_WORD = {"H": "human evidence", "A": "animal evidence", "M": "molecular evidence"}


def render(m, snap_iso, qr_uri):
    sv = Svg()
    D = [band(0, 90, "#edf3f9", "Inputs"), band(98, 164, "#f4f1eb", "Signalling"),
         band(270, 102, "#efedf5", "mTOR complexes and the drug"), band(380, 200, "#ecf5ef", "Outputs")]
    E, K = [], []
    for eid, x, y, n, o, dr, ck, pre in EDGES:
        e = m["by"].get(eid)
        if not e:
            raise SystemExit("build_evidence_map: vazba %s neni mezi publikovanymi -- uprav EDGES" % eid)
        kind = reach(e)
        head = "bar" if e.get("sign") == "inhibits" else "arrow"
        timed = e.get("temporal_evidence") == "Direct time course"
        verb = "inhibits" if head == "bar" else "acts on"
        label = "%s %s %s; %s%s" % (NAMES[eid][0], verb, NAMES[eid][1], KIND_WORD[kind], "; followed over time" if timed else "")
        if pre:
            E.append(sv.seg(pre[0], pre[1], pre[2], pre[3], pre[4], kind, None))
        E.append(sv.seg(x, y, n, o, dr, kind, head, label))
        if eid in ("MTORC1-S6K1",):
            # spolecny kmen z mTORC1 k vystupum (kresli se jednou)
            E.insert(0, sv.seg(445, 352, 52, "v", "down", "N", None))
            E.insert(1, sv.seg(85, 404, 540, "h", "right", "N", None))
        if timed:
            K.append(clock(*ck))
    C = [card(1, "in", "Insulin", kind="in"), card(2, "in", "AMPK", "low energy", "in"),
         card(4, "in", "Rag GTPases", "amino acids", "in"), card(1, "p1", "PI3K"), card(1, "p2", "Akt"),
         card(2, "p2", "TSC"), card(3, "p2", "Rheb"), card(1, "cx", "mTORC2", kind="c2"),
         card(2, "cx", "Rapamycin", "drug", "drug"), card(3, "cx", "mTORC1", kind="c1"),
         card(1, "out", "S6K1", "cell growth", "out"), card(2, "out", "4E-BP1", "protein synthesis", "out"),
         card(3, "out", "ULK1", "autophagy switch", "out"), card(4, "out", "TFEB", "lysosome genes", "out"),
         card(3, "auto", "Autophagy", kind="proc")]

    def lg(kind, x, y, text):
        s = STY[kind]; dash = " stroke-dasharray: %s;" % s["dash"] if s["dash"] else ""
        return ('<svg aria-hidden="true" width="34" height="8" viewBox="0 0 34 8" style="position: absolute; left: %dpx; top: %dpx; width: 34px; height: 8px; '
                'overflow: visible; fill: none; stroke: %s; stroke-width: %s;%s stroke-linecap: round"><path d="M 0 4 L 34 4"></path></svg>'
                '<div style="position: absolute; left: %dpx; top: %dpx; font-size: 11.5px; line-height: 14px; color: #2b2f38">%s</div>'
                % (x, y + 3, s["c"], s["w"], dash, x + 42, y, text))
    LBL = ('<div style="position: absolute; left: %dpx; top: %dpx; font-size: 11.5px; line-height: 14px; color: #2b2f38">%s</div>')
    L = ['<div style="position: absolute; left: 20px; top: 498px; font-size: 10px; line-height: 12px; letter-spacing: 1.3px; font-weight: 600; color: #4f5868; text-transform: uppercase">How to read the arrows</div>',
         lg("H", 20, 518, "cites a human study"), lg("A", 20, 538, "animal model, no human study"), lg("M", 20, 558, "molecular work only"),
         '<svg aria-hidden="true" width="34" height="8" viewBox="0 0 34 8" style="position: absolute; left: 252px; top: 521px; width: 34px; height: 8px; overflow: visible; fill: none; stroke: #26303f; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M 0 4 L 30 4"></path><path d="M 26 0 L 32 4 L 26 8"></path></svg>',
         LBL % (294, 518, "activates"),
         '<svg aria-hidden="true" width="34" height="10" viewBox="0 0 34 10" style="position: absolute; left: 252px; top: 540px; width: 34px; height: 10px; overflow: visible; fill: none; stroke: #26303f; stroke-width: 2; stroke-linecap: round"><path d="M 0 5 L 32 5"></path><path d="M 32 0 L 32 10"></path></svg>',
         LBL % (294, 538, "inhibits"), clock(260, 556), LBL % (294, 558, "followed over time")]
    G = "font-family: 'Space Grotesk', 'Inter', sans-serif;"

    def stat(num, label, pct):
        return ('<div style="display: flex; flex-direction: column; gap: 4px; padding: 10px 12px; background: #f6f7f9; border-radius: 10px">'
                '<div style="%s font-size: 26px; line-height: 30px; font-weight: 600; color: #1f2a44">%s</div>'
                '<div style="height: 6px; border-radius: 3px; background: #dde1e8; overflow: hidden"><div style="width: %.1f%%; height: 6px; background: #c2410c"></div></div>'
                '<div style="font-size: 11.5px; line-height: 15px; color: #2b2f38">%s</div></div>' % (G, num, pct, label))
    ARR = ('<svg aria-hidden="true" width="34" height="12" viewBox="0 0 34 12" style="flex: none; width: 34px; height: 12px; fill: none; stroke: #26303f; '
           'stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M 1 6 L 30 6"></path><path d="M 25 1 L 31 6 L 25 11"></path></svg>')
    ARRD = ('<svg aria-hidden="true" width="34" height="12" viewBox="0 0 34 12" style="flex: none; width: 34px; height: 12px; fill: none; stroke: #8a93a3; '
            'stroke-width: 2; stroke-dasharray: 3 4; stroke-linecap: round; stroke-linejoin: round"><path d="M 1 6 L 30 6"></path><path d="M 25 1 L 31 6 L 25 11" style="stroke-dasharray: none"></path></svg>')

    def chip(t, s, bg, bd):
        return ('<div style="flex: 1 1 0; min-width: 0; padding: 8px 10px; background: %s; border: 1.5px solid %s; border-radius: 10px">'
                '<div style="font-size: 13px; line-height: 16px; font-weight: 600; color: #1d2330">%s</div>'
                '<div style="font-size: 11px; line-height: 14px; color: #3d4350">%s</div></div>' % (bg, bd, t, s))
    ratio = max(1, round(m["coded"] / m["human"])) if m["human"] else 0
    ml = m["mouse_lifespan"]
    mouse_sub = ("%d studies, including late and short treatment" % ml) if ml else "lifespan studies in mice"
    snap = long_date(snap_iso)
    body = f'''<div style="width: {W}px; height: {H}px; box-sizing: border-box; padding: 30px 44px 28px; display: flex; flex-direction: column; gap: 10px; overflow: hidden; background: #ffffff; color: #1d2330; font-family: 'Inter', system-ui, sans-serif">
<div style="display: flex; align-items: flex-start; gap: 20px">
<div style="flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 6px">
<div style="font-size: 11px; line-height: 14px; letter-spacing: 1.4px; font-weight: 600; text-transform: uppercase; color: #c2410c">Oliver's mTOR Atlas · evidence map</div>
<h1 style="margin: 0; {G} font-size: 29px; line-height: 34px; font-weight: 600; letter-spacing: -0.4px; color: #1f2a44">mTOR: how far the evidence reaches</h1>
<div style="font-size: 12.5px; line-height: 18px; color: #3d4350; max-width: 520px">Each arrow is one link in the Atlas, drawn by the strongest kind of study behind it. Most links rest on work in cells; few reach a person.</div>
<div style="font-size: 12px; line-height: 16px; color: #3d4350; font-weight: 500">Oliver Barton · Prague · mtor-atlas.org</div>
</div>
<div style="flex: none; width: 112px; display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 8px; border: 1.5px solid #1f2a44; border-radius: 12px">
<img src="{qr_uri}" alt="QR code linking to mtor-atlas.org" style="width: 92px; height: 92px">
<div style="font-size: 10px; line-height: 12px; color: #1f2a44; font-weight: 600">mtor-atlas.org</div>
</div>
</div>
<div style="position: relative; flex: none; width: 706px; height: 580px">
{"".join(D)}{"".join(E)}{"".join(C)}{"".join(K)}{"".join(L)}
</div>
<div style="display: flex; flex-direction: column; gap: 6px">
<div style="font-size: 10px; line-height: 12px; letter-spacing: 1.3px; font-weight: 600; color: #4f5868; text-transform: uppercase">From mouse to person: rapamycin and lifespan</div>
<div style="display: flex; align-items: center; gap: 8px">
{chip("Rapamycin", "blocks mTORC1; with long use, mTORC2 too", "#f7e7bd", "#c29a3f")}{ARR}{chip("Longer life in mice", mouse_sub, "#ecf5ef", "#86b59a")}{ARRD}{chip("People: not shown", "no lifespan trial yet; a transplant registry saw no benefit", "#fbeee6", "#c2410c")}
</div>
</div>
<div style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px">
{stat("1 in %d" % ratio, "studies is human work (%d of %d)" % (m["human"], m["coded"]), 100.0 * m["human"] / m["coded"])}{stat("%d / %d" % (m["links_human"], m["links"]), "pathway links cite a human study", 100.0 * m["links_human"] / m["links"])}{stat("%d / %d" % (m["links_single"], m["links"]), "links rest on a single study", 100.0 * m["links_single"] / m["links"])}{stat("%d / %d" % (m["links_time"], m["links"]), "links were ever followed over time", 100.0 * m["links_time"] / m["links"])}
</div>
<div style="padding: 12px 16px; background: #1f2a44; color: #ffffff; border-radius: 12px; display: flex; flex-direction: column; gap: 3px">
<div style="font-size: 10px; line-height: 12px; letter-spacing: 1.4px; font-weight: 600; text-transform: uppercase; color: #f3b48f">My question</div>
<div style="{G} font-size: 17px; line-height: 23px; font-weight: 500">Does the timing of mTORC1 activity, pulses rather than the average level, decide what the cell does?</div>
</div>
<div style="font-size: 10.5px; line-height: 14px; color: #555b66">Data: Oliver's mTOR Atlas, snapshot {snap} · CC BY 4.0 · doi:10.5281/zenodo.22059963 · RRID:SCR_028924. Simplified: {len(EDGES)} of {m["links"]} links drawn. The kind of study is not a quality grade. Corrections welcome on any page of the Atlas.</div>
</div>'''
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>mTOR: how far the evidence reaches</title>'
            '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600&display=swap" rel="stylesheet">'
            '<style>@page{size:794px 1123px;margin:0}html,body{margin:0;padding:0}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}</style>'
            '</head><body>' + body + '</body></html>')


def find_chrome():
    for c in ("chrome", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "msedge"):
        p = shutil.which(c)
        if p:
            return p
    for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if os.path.exists(p):
            return p
    return None


def build_thumb(chrome, src, tmp):
    """WebP nahled 480 px ze stejneho HTML jako PDF. Selhani jen varuje (stary nahled zustava)."""
    png = os.path.join(tmp, "map.png")
    url = "file:///" + src.replace("\\", "/").lstrip("/")
    cmd = [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
           "--virtual-time-budget=8000", "--user-data-dir=" + os.path.join(tmp, "profile-thumb"),
           "--window-size=%d,%d" % (W, H), "--force-device-scale-factor=1",
           "--screenshot=" + png, url]
    try:
        subprocess.run(cmd, check=True, timeout=120, capture_output=True)
        from PIL import Image
        im = Image.open(png).convert("RGB").crop((0, 0, W, H))
        im = im.resize((THUMB_W, round(H * THUMB_W / W)), Image.LANCZOS)
        im.save(THUMB, "WEBP", quality=82, method=6)
        print("  evidence map: nahled ->", os.path.relpath(THUMB, HERE))
        return True
    except Exception as ex:
        print("  evidence map: VAROVANI - nahled nevznikl (%s), zustava stary" % ex)
        return False


def build(html_only=False):
    S, P = load()
    m = compute(S, P)
    today = datetime.date.today().isoformat()
    qr = "data:image/svg+xml;base64," + base64.b64encode(open(QR, "rb").read()).decode()
    html = render(m, today, qr)
    if html_only:
        out = os.path.join(HERE, "_work_evidence_map"); os.makedirs(out, exist_ok=True)
        p = os.path.join(out, "evidence-map.html"); open(p, "w", encoding="utf-8").write(html)
        print("evidence map: HTML ->", p); return True
    chrome = find_chrome()
    if not chrome:
        print("  evidence map: VAROVANI - Chrome/Edge nenalezen, PDF zustava stare (snimek %s)" % (snapshot_date() or "?"))
        return False
    tmp = tempfile.mkdtemp(prefix="evmap-")
    src = os.path.join(tmp, "map.html"); out = os.path.join(tmp, "map.pdf")
    open(src, "w", encoding="utf-8").write(html)
    url = "file:///" + src.replace("\\", "/").lstrip("/")
    cmd = [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--no-first-run",
           "--virtual-time-budget=8000", "--user-data-dir=" + os.path.join(tmp, "profile"),
           "--print-to-pdf=" + out, url]
    try:
        subprocess.run(cmd, check=True, timeout=120, capture_output=True)
    except Exception as ex:
        print("  evidence map: VAROVANI - tisk PDF selhal (%s), PDF zustava stare" % ex)
        return False
    if not os.path.exists(out) or os.path.getsize(out) < 20000:
        print("  evidence map: VAROVANI - PDF nevzniklo nebo je podezrele male, PDF zustava stare")
        return False
    os.makedirs(os.path.dirname(PDF), exist_ok=True)
    shutil.copyfile(out, PDF)
    build_thumb(chrome, src, tmp)
    meta = {"snapshot": today, "studies": m["studies"], "coded": m["coded"], "human": m["human"],
            "links": m["links"], "links_human": m["links_human"], "links_single": m["links_single"],
            "links_time": m["links_time"], "edges_drawn": len(EDGES),
            "_about": "Snimek mapy papers/mtor-evidence-map-a4.pdf. Pise build_evidence_map.py (ctvrtletne)."}
    json.dump(meta, open(META, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("  evidence map: nove PDF, snimek %s (%d studii, %d vazeb)" % (today, m["studies"], m["links"]))
    return True


def maybe_build():
    """Pro build_pages.py: prestavi PDF jen v novem ctvrtleti. Nikdy nezastavi deploy."""
    try:
        if is_due():
            build()
    except SystemExit as ex:
        print("  evidence map: VAROVANI -", ex)
    except Exception as ex:
        print("  evidence map: VAROVANI - %s: %s" % (type(ex).__name__, ex))


if __name__ == "__main__":
    if "--html-only" in sys.argv:
        build(html_only=True)
    elif "--force" in sys.argv or is_due():
        sys.exit(0 if build() else 1)
    else:
        print("evidence map: snimek %s je z tohoto ctvrtleti, nic se nedela (--force pro prestavbu)" % snapshot_date())
