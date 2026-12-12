#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generates the /answers/ answer pages, the /answers/ hub, the /glossary/ page,
and sitemap-answers.xml for Oliver's mTOR Atlas.

Pure additive static content -- does not touch index.html, build_pages.py,
or any Airtable-driven TYPE_DIR. Matches the existing generated-page template
(same CSS, same head boilerplate, same tier colors) pulled from
drug/rapamycin/index.html and question/.../index.html on 2026-08-22.
"""
import os
import html
import re
import json
import hashlib
import datetime
from zoneinfo import ZoneInfo

from chrome_shared import (static_footer_html, MODE_TOGGLE_CSS, mode_toggle_html,
                            tier_badge_by_code, tier_bits, tier_css, TIER_LABEL, TIER_REVIEW,
                            THEME_FOUC_SCRIPT)

HERE = os.path.dirname(os.path.abspath(__file__))

def _type_css_version():
    """Same cache-busting approach as build_pages.py -- see that file's
    _type_css_version() for the rationale."""
    try:
        with open(os.path.join(HERE, "assets", "type.css"), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:12]
    except OSError:
        return "missing"


TYPE_CSS_VERSION = _type_css_version()

# Prague time, to match build_pages.py and the SPA homepage footer --
BUILD_TIMESTAMP = datetime.datetime.now(ZoneInfo("Europe/Prague")).strftime("%Y-%m-%d %H:%M") + " Prague time"

OUT = os.path.join(os.path.dirname(__file__), "out")

# The answer pages below cite studies by evidence code in hand-written prose.
# LEGACY_CODE translates the letters those call sites were written with; the
# codes, colours and badge markup themselves come from chrome_shared, which is
# the single source for all three generators (see the note there). Before
# 2026-09-07 this file kept its own copy of the palette and never got the
# equal-luminance fix -- exactly the drift that table now prevents.
LEGACY_CODE = {"A": "S", "B": "H", "C": "A", "D": "M", "R": "R"}
# 2026-09-07: TIER_MEANING used to be hand-written here and had already drifted
# (R read "Review -- secondary literature", dropping "not a new result") and had
# no PP/RT at all, so ev_table() raised KeyError on a preprint. Derived from
# chrome_shared now, which is the single source: a label edit there reaches this
# generator instead of quietly disagreeing with the other two.
TIER_MEANING = {}
for _k, _v in TIER_LABEL.items():
    TIER_MEANING[_v[0]] = _v[1]
TIER_MEANING[TIER_REVIEW[0]] = TIER_REVIEW[1]

# 2026-10-03: the study counts on the answer pages and in the glossary were
# typed in by hand on 2026-08-22 and had fallen to about half the live numbers
# (rapamycin "38" against 77, mTORC1 "75" against 176). They are now read from
# the same baked data build_pages.py uses, so an entity page and the answer
# that links to it cannot disagree again. An entity name that is not in the
# data raises instead of printing a stale or zero count.
_DATA = os.path.join(HERE, "atlas_data")
with open(os.path.join(_DATA, "studies_baked.json"), encoding="utf-8") as _f:
    _STUDIES = {_s["sid"]: _s for _s in json.load(_f)}
with open(os.path.join(_DATA, "entities_baked.json"), encoding="utf-8") as _f:
    _ENTITIES = {_e["name"].lower(): _e for _e in json.load(_f)}
CODE_ORDER = ["S", "H", "A", "M", "R", "PP", "RT"]


def _sids(*names):
    out = set()
    for name in names:
        ent = _ENTITIES.get(name.lower())
        if ent is None:
            raise KeyError("generate.py: entity {!r} not in entities_baked.json".format(name))
        out.update(ent.get("studies") or [])
    return out


def N(*names):
    """Number of distinct studies linked to the named entities (live)."""
    return len(_sids(*names))


def code_counts(*names):
    counts = {}
    for sid in _sids(*names):
        st = _STUDIES.get(sid)
        if st is None:
            continue
        code = tier_bits(st.get("tier"), st.get("pyramid"))[0]
        counts[code] = counts.get(code, 0) + 1
    return counts


def N_human(*names):
    c = code_counts(*names)
    return c.get("H", 0) + c.get("S", 0)


_CODE_WORD = {"S": ("synthesis of human data", "syntheses of human data"),
              "H": ("human", "human"), "A": ("animal", "animal"),
              "M": ("molecular", "molecular"), "R": ("review", "reviews"),
              "PP": ("preprint", "preprints"), "RT": ("registered trial", "registered trials")}


def breakdown(*names):
    """'19 animal, 19 molecular, 3 reviews, ...' from live data, largest first."""
    c = code_counts(*names)
    parts = sorted(((n, code) for code, n in c.items() if n),
                   key=lambda x: (-x[0], CODE_ORDER.index(x[1])))
    return ", ".join("{} {}".format(n, _CODE_WORD[code][0 if n == 1 else 1])
                     for n, code in parts)


def cnt_span(name):
    return '<span style="color:var(--muted-count,#7C7569)">{}</span>'.format(N(name))

STYLE = """:root{--paper:#fff;--ink:#0A0A0A;--soft:#55524C;--line:rgba(0,0,0,.13);
--teal:#A31F34;--amber:#A56827}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);
font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:26px 22px 70px}
a{color:var(--teal)}
/* ---- Site-wide topbar (logo + primary nav), matches build_pages.py shell() ---- */
.oma-topbar{border-bottom:2px solid var(--ink)}
.oma-topbar-inner{max-width:1100px;margin:0 auto;padding:22px 26px 16px;
display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.oma-wordmark{display:flex;align-items:center;gap:9px;text-decoration:none;
color:var(--ink);flex-shrink:0}
.oma-wordmark:hover{opacity:.75}
.oma-emblem{width:34px;height:34px;flex-shrink:0;align-self:center;color:var(--teal)}
.oma-name{font-family:'DM Sans',-apple-system,sans-serif;font-weight:700;
font-size:19px;letter-spacing:-.01em;white-space:nowrap}
.oma-tag{font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:.06em;
text-transform:uppercase;color:var(--soft);border-left:1px solid var(--line);
padding-left:9px;white-space:nowrap}
.oma-tabs-row{border-bottom:2px solid var(--ink)}
.oma-tabs-inner{max-width:1100px;margin:0 auto;padding:0 26px}
.oma-tabs{display:flex;flex-wrap:wrap;gap:4px}
.oma-tabs a{font-family:'IBM Plex Mono',monospace;font-weight:600;font-size:12px;
letter-spacing:.05em;text-transform:uppercase;padding:11px 18px;color:var(--ink);
text-decoration:none;border-bottom:3px solid transparent;margin-bottom:-2px}
.oma-tabs a:hover{background:rgba(163,31,52,.08);color:var(--teal)}
.oma-tabs a.active{color:var(--on-teal,#fff);background:var(--teal);border-bottom-color:var(--teal);font-weight:700}
nav.crumb{max-width:760px;margin:0 auto;padding:14px 22px 0;
font-family:var(--font-mono,'IBM Plex Mono',monospace);
font-size:var(--fs-micro,11px);letter-spacing:.14em;text-transform:uppercase;
color:var(--soft);border:0;margin-bottom:var(--sp-3,12px)}
nav.crumb a{color:inherit;text-decoration:none}
nav.crumb a:hover{color:var(--teal)}
h1{font-size:27px;line-height:1.25;margin:0 0 10px;letter-spacing:-.01em}
h2{font-size:17px;margin:30px 0 9px;padding-bottom:5px;
border-bottom:1px solid var(--line)}
.meta{color:var(--soft);font-size:14px;margin:0 0 18px}
.tier{display:inline-block;padding:2px 9px;border-radius:3px;
color:var(--paper);font-size:12px;font-weight:600;letter-spacing:.03em}
""" + tier_css() + """
.summary{font-size:17px;line-height:1.55;border-left:3px solid var(--teal);
padding:2px 0 2px 15px;margin:0 0 20px}
table{border-collapse:collapse;width:100%;font-size:14px;margin:6px 0 18px}
th{text-align:left;font-size:12px;letter-spacing:.04em;text-transform:uppercase;
color:var(--soft);border-bottom:1.5px solid var(--ink);padding:5px 10px 5px 0}
td{padding:7px 10px 7px 0;border-bottom:1px solid var(--line);vertical-align:top}
ul{padding-left:19px} li{margin-bottom:6px}
.tags a{display:inline-block;font-size:13px;border:1px solid var(--line);
border-radius:3px;padding:3px 9px;margin:0 5px 6px 0;text-decoration:none}
.cta{display:inline-block;background:var(--ink);color:var(--on-ink,#fff);text-decoration:none;
padding:10px 17px;border-radius:3px;font-size:14px;margin:6px 0 0}
footer.oma-footer{margin-top:44px;padding:22px 22px 26px;border-top:1px solid var(--line);
font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--soft);
text-align:center}
footer.oma-footer p{max-width:640px;margin:0 auto 8px;font-family:-apple-system,
BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;font-size:13px;line-height:1.55}
footer.oma-footer .oma-footer-links{margin-top:10px}
footer.oma-footer .oma-footer-links a{margin:0 8px}
footer.oma-footer .oma-footer-meta{margin-top:10px;opacity:.7}
.abstract{font-size:15px;color:var(--prose-ink,#26241F)}
.gloss dt{font-weight:600;font-size:16px;margin-top:20px}
.gloss dd{margin:4px 0 0;color:var(--prose-ink,#26241F)}
.gloss .cnt{color:var(--soft);font-weight:400;font-size:13px}

/* ─────────────────────────────────────────────────────────────────────
   MOBILE LAYER (added 2026-07-29)
   These pages previously had no media queries at all: a fixed 760px wrap
   and a four-column Studies table, which on a 360px phone meant a
   permanently horizontally-scrolled page with ~90px columns.
   ───────────────────────────────────────────────────────────────────── */
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
img,svg{max-width:100%;height:auto}
.wrap{overflow-wrap:break-word}
a{overflow-wrap:anywhere}

@media (max-width:760px){
  .oma-tabs-inner{overflow-x:auto;-webkit-overflow-scrolling:touch}
  .oma-tabs{flex-wrap:nowrap;min-width:max-content}
  .wrap{padding:20px 16px 56px;
    padding-left:max(16px,env(safe-area-inset-left));
    padding-right:max(16px,env(safe-area-inset-right))}
  h1{font-size:clamp(21px,5.4vw,25px);line-height:1.22}
  h2{font-size:16px;margin:26px 0 8px}
  .summary{font-size:16px;padding-left:13px}
  body{font-size:16px}
  nav.crumb{font-size:10.5px;line-height:1.9}
  nav.crumb a,footer.oma-footer .oma-footer-links a{display:inline-flex;align-items:center;
    padding:6px 0;min-height:44px}
  .oma-tabs a{padding:9px 10px;font-size:10.5px;min-height:38px;
    display:inline-flex;align-items:center}
  .tags a{padding:9px 12px;margin:0 6px 8px 0;font-size:14px;min-height:44px;
    display:inline-flex;align-items:center}
  .cta{padding:13px 20px;font-size:15px;min-height:44px;
    display:inline-flex;align-items:center}
  table a,.wrap li>a,.wrap p>a{display:inline-flex;align-items:center;min-height:44px}
  table{font-size:15px}
}

@media (max-width:560px){
  table.kv td{padding:7px 8px 7px 0}
  table.kv td:first-child{width:38%}
  table.st,table.ev{display:block}
  table.st tr:first-child,table.ev tr:first-child{
    position:absolute;width:1px;height:1px;padding:0;margin:-1px;
    overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
  table.st tbody,table.ev tbody,
  table.st tr,table.ev tr,
  table.st td,table.ev td{display:block;width:100%}
  table.st tr,table.ev tr{
    border:1px solid var(--line);padding:11px 13px;margin:0 0 10px}
  table.st td,table.ev td{border:none;padding:3px 0}
  table.st td[data-l]::before,table.ev td[data-l]::before{
    content:attr(data-l);display:block;
    font-size:10.5px;letter-spacing:.07em;text-transform:uppercase;
    color:var(--soft);margin-bottom:2px}
  table.st td[data-l="Study"]{font-weight:600;font-size:16px}
  table.st td[data-l="Year"],table.st td[data-l="Tier"]{
    display:inline-block;width:auto;margin-right:20px}
  table.st td[data-l="Finding"]{padding-top:7px;line-height:1.55}
  table.ev td[data-l="Tier"],table.ev td[data-l="Studies"]{
    display:inline-block;width:auto;margin-right:22px}
}

@media (max-width:380px){
  .wrap{padding:16px 13px 48px}
  h1{font-size:20px}
}

@media (prefers-reduced-motion:reduce){
  *{animation:none!important;transition:none!important}
}
""" + MODE_TOGGLE_CSS

HEAD_TMPL = """<!DOCTYPE html>
<html lang="en">
<!-- generated-by-generate-answers-2026-08-22 -->
<head>
{theme_fouc}
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-420TPC8J46"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', 'G-420TPC8J46');
</script>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{canonical}">
<meta name="robots" content="index, follow">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Oliver's mTOR Atlas">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="https://mtor-atlas.org/og-image.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="icon" type="image/png" sizes="192x192" href="/favicon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:opsz,wght@9..40,400;9..40,700&family=IBM+Plex+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/assets/type.css?v={type_css_v}">
{jsonld}
<style>
{style}</style>
</head>
"""

SITE = "https://mtor-atlas.org"

SITE_TABS = [
    ("welcome", "Welcome"), ("learn", "Learn"), ("ask", "Ask Atlas"), ("map", "Pathway"),
    ("studies", "Studies"), ("authors", "Authors"), ("questions", "Open Questions"),
    ("lineage", "Timeline"), ("about", "About"),
]

# Tabs with a real static page. Mirrors STATIC_TAB_URLS in build_pages.py --
# kept as a literal copy for the same reason SITE_TABS is (this script ships
# independently of the live repo checkout). 2026-08-30: "about" was previously
# missing here, so /answers/ and /glossary/ linked the JS-only #view=about hash
# while every build_pages.py page linked /about/; fixed in the same pass that
# added "learn" -> /academy/.
STATIC_TAB_URLS = {
    "about": "https://mtor-atlas.org/about/",
    "learn": "https://mtor-atlas.org/academy/",
}


def topbar_html(active_tab="ask"):
    """Same site-wide header as build_pages.py's topbar_html() -- kept as a
    literal copy (not imported) since this script ships independently of the
    live repo checkout. Defaults to highlighting 'Ask Atlas', since the
    /answers/ and /glossary/ pages are this site's Q&A / reference layer.

    Links use {SITE}/#view=<tab> -- the SPA reads the hash via
    URLSearchParams (applyHash() in index.html expects a `view` param), not
    a bare #<tab> fragment. Fixed 2026-08-23."""
    tabs = "".join(
        '<a href="{}"{}>{}</a>'.format(
            STATIC_TAB_URLS.get(tid, "{}/#view={}".format(SITE, tid)),
            ' class="active"' if tid == active_tab else "", esc(label))
        for tid, label in SITE_TABS)
    return f"""<div class="oma-topbar"><div class="oma-topbar-inner">
<a class="oma-wordmark" href="{SITE}/" title="Oliver's mTOR Atlas – home">
<svg class="oma-emblem" viewBox="0 0 64 64" role="img" aria-label="Oliver's mTOR Atlas emblem"><path d="M40.89 7.57 A26 26 0 1 1 23.11 7.57" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round"/><circle cx="32" cy="15" r="9" fill="currentColor"/></svg>
<span class="oma-name">Oliver's mTOR Atlas</span>
<span class="oma-tag">Evidence Platform</span>
</a>
<div class="topbar-controls">{mode_toggle_html()}</div>
</div></div>
<div class="oma-tabs-row"><div class="oma-tabs-inner"><nav class="oma-tabs" aria-label="Main">{tabs}</nav></div></div>"""


def esc(s):
    return html.escape(s, quote=True)


def faq_jsonld(question, answer):
    return """<script type="application/ld+json">
{{
 "@context": "https://schema.org",
 "@type": "FAQPage",
 "mainEntity": [
  {{
   "@type": "Question",
   "name": {q},
   "acceptedAnswer": {{
    "@type": "Answer",
    "text": {a}
   }}
  }}
 ]
}}
</script>""".format(q=jstr(question), a=jstr(answer))


def breadcrumb_jsonld(name):
    return """<script type="application/ld+json">
{{
 "@context": "https://schema.org",
 "@type": "BreadcrumbList",
 "itemListElement": [
  {{
   "@type": "ListItem",
   "position": 1,
   "name": "Oliver's mTOR Atlas",
   "item": "https://mtor-atlas.org/"
  }},
  {{
   "@type": "ListItem",
   "position": 2,
   "name": "Answers",
   "item": "https://mtor-atlas.org/answers/"
  }},
  {{
   "@type": "ListItem",
   "position": 3,
   "name": {name}
  }}
 ]
}}
</script>""".format(name=jstr(name))


def jstr(s):
    # minimal JSON string escaper (no external deps)
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') + '"'


def ev_table(rows):
    out = ['<table class="ev"><tr><th>Evidence</th><th>What it means</th>'
           '<th>Studies</th></tr>']
    for tier, n in rows:
        code = LEGACY_CODE.get(tier, tier)
        out.append(
            '<tr><td data-l="Evidence">{b}</td>'
            '<td data-l="Meaning">{m}</td><td data-l="Studies">{n}</td></tr>'.format(
                b=tier_badge_by_code(code), m=TIER_MEANING[code], n=n
            )
        )
    out.append("</table>")
    return "".join(out)


def ev_table_live(*names):
    """ev_table() from live data. Rows are in display codes already, so they
    must not pass through LEGACY_CODE (where "A" would turn into S)."""
    c = code_counts(*names)
    out = ['<table class="ev"><tr><th>Evidence</th><th>What it means</th>'
           '<th>Studies</th></tr>']
    for code in CODE_ORDER:
        if c.get(code):
            out.append(
                '<tr><td data-l="Evidence">{b}</td>'
                '<td data-l="Meaning">{m}</td><td data-l="Studies">{n}</td></tr>'.format(
                    b=tier_badge_by_code(code), m=TIER_MEANING[code], n=c[code]
                )
            )
    out.append("</table>")
    return "".join(out)


def cite(code, tier, text):
    return (
        '<li><a href="/study/{code}/">{code}</a> {b} – {text}</li>'
    ).format(code=code, b=tier_badge_by_code(LEGACY_CODE.get(tier, tier)), text=text)


def page(slug, title, description, h1, tldr, sections, related_links, faq_q=None, faq_a=None,
         base="answers", active_tab="ask"):
    canonical = "https://mtor-atlas.org/{}/{}/".format(base, slug)
    jsonld = ""
    if faq_q:
        jsonld += faq_jsonld(faq_q, faq_a) + "\n"
    jsonld += breadcrumb_jsonld(h1)
    head = HEAD_TMPL.format(
        title=esc(title), description=esc(description), canonical=canonical,
        jsonld=jsonld, style=STYLE, type_css_v=TYPE_CSS_VERSION,
        theme_fouc=THEME_FOUC_SCRIPT,
    )
    body = ["<body>\n" + topbar_html(active_tab) + '\n<div class="wrap">']
    body.append(
        '<nav class="crumb"><a href="https://mtor-atlas.org/">Oliver\'s mTOR Atlas</a> '
        '· <a href="https://mtor-atlas.org/answers/">Answers</a> · {}</nav>'.format(esc(h1))
    )
    body.append("<h1>{}</h1>".format(esc(h1)))
    body.append('<p class="summary">{}</p>'.format(tldr))
    for heading, html_content in sections:
        if heading:
            body.append("<h2>{}</h2>{}".format(esc(heading), html_content))
        else:
            body.append(html_content)
    if related_links:
        body.append('<h2>Related entities</h2><div class="tags">{}</div>'.format(related_links))
    body.append('<p><a class="cta" href="https://mtor-atlas.org/">Open in the Atlas explorer</a></p>')
    body.append(
        static_footer_html(SITE, BUILD_TIMESTAMP)
    )
    body.append("</div>\n</body>\n</html>\n")
    return head + "\n".join(body)


PAGES = []


def add(slug, title, description, h1, tldr, sections, related_links, faq_a):
    PAGES.append(dict(
        slug=slug, title=title, description=description, h1=h1, tldr=tldr,
        sections=sections, related_links=related_links, faq_q=h1, faq_a=faq_a,
    ))


# ---------------------------------------------------------------------------
# 1. Does rapamycin extend lifespan in humans?
# ---------------------------------------------------------------------------
add(
    slug="rapamycin-lifespan-humans",
    title="Does Rapamycin Extend Lifespan in Humans? | Oliver's mTOR Atlas",
    description="{} rapamycin studies labelled by the kind of study behind each – what's proven in mice, what's only measured as biomarkers in humans, and what's still an open question.".format(N("Rapamycin")),
    h1="Does rapamycin extend lifespan in humans?",
    tldr=(
        "Short answer: we don't know yet, and no study has directly tested it. What's well "
        "established is that rapamycin extends lifespan in mice (animal evidence). "
        "In humans, the evidence so far covers biomarkers and short-term safety, not actual "
        "lifespan – a human lifespan trial would take decades. The strongest human evidence "
        "to date is a systematic review of human data reporting improvements in immune, "
        "cardiovascular, and skin parameters, not a mortality outcome."
    ),
    sections=[
        ("The evidence, by study type", ev_table_live("Rapamycin") +
         "<p>Rapamycin is the most-studied intervention in this Atlas for its effect on the "
         "mTOR pathway (" + str(N("Rapamycin")) + " studies total).</p>"),
        ("What each kind of study actually shows", "<ul>" + "".join([
            cite("LEE2024", "A", "the first systematic review of rapamycin/rapalogs in "
                 "humans specifically for aging; found improvements in immune, "
                 "cardiovascular, and skin parameters – biomarkers and safety, not a "
                 "lifespan endpoint."),
            cite("MOE2025", "B", "a 48-week randomized controlled trial (n=114) found NO "
                 "significant change in its primary endpoint, visceral fat by DXA "
                 "(p=0.942) – a null result worth knowing about, since not every human "
                 "trial confirms the mouse findings."),
            cite("KRA2018", "B", "low-dose rapamycin was tolerable in older adults over "
                 "8+ weeks, with only minor adverse events."),
            cite("MAN2014", "B", "older volunteers given low-dose everolimus (a rapalog) "
                 "before a flu shot made about 20% more antibody, and fewer of their T "
                 "cells carried the exhaustion marker PD-1 – a lab marker of immune "
                 "ageing, not a lifespan or infection outcome."),
            cite("HAR2009", "C", "rapamycin fed starting at 600 days of age (late-middle-age "
                 "for a mouse) extended both median and maximal lifespan in both sexes "
                 "(age at 90% mortality rose 14% in females and 9% in males)."),
            cite("BIT2016", "C", "just 3 months of rapamycin late in life increased "
                 "subsequent life expectancy by up to 60% – the lifespan benefit doesn't "
                 "require lifelong dosing. The 60% figure comes from males on the high "
                 "injected dose. At that dose females gained no survival benefit and "
                 "developed more aggressive blood cancers; the lower dietary dose raised "
                 "survival in both sexes, so dose and route matter as much as the pulse."),
            cite("SAR2006", "D", "long-term dosing also suppresses mTORC2 signaling in many "
                 "cell types – the likely mechanism behind the insulin resistance seen "
                 "with daily dosing."),
        ]) + "</ul>"),
        ("The honest gap", "<p>Nobody has run – or can easily run – a randomized trial that "
         "follows healthy humans on rapamycin for the decades it would take to measure an "
         "actual lifespan effect. Every human data point so far is a proxy: biomarkers, "
         "short-term safety, or one physiological outcome like visceral fat. Whether "
         "mTORC1-selective (mTORC2-sparing) dosing could capture the mouse-study longevity "
         "signal without the human metabolic downside is one of the Atlas's 10 open "
         "questions, each paired with a proposed experiment. See "
         '<a href="/question/mtorc1-selective-mtorc2-sparing-dosing-captures-longevity-without-insulin-resistance/">'
         "the full open question</a>.</p>"),
    ],
    related_links='<a href="/drug/rapamycin/">Rapamycin ' + cnt_span("Rapamycin") + '</a>'
                  '<a href="/outcome/longevity/">Longevity</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>'
                  '<a href="/complex/mtorc2/">mTORC2</a>',
    faq_a=(
        "No study has directly tested this – a human lifespan trial would take decades. "
        "Rapamycin reliably extends lifespan in mice (animal evidence, e.g. HAR2009, where "
        "it extended lifespan in both sexes, more in females). In humans, the evidence so far covers biomarkers, "
        "immune/cardiovascular/skin parameters, and short-term safety (human evidence), not "
        "an actual mortality outcome."
    ),
)

# ---------------------------------------------------------------------------
# 2. mTORC1 vs mTORC2
# ---------------------------------------------------------------------------
add(
    slug="mtorc1-vs-mtorc2",
    title="mTORC1 vs mTORC2: What's the Difference? | Oliver's mTOR Atlas",
    description="mTOR forms two distinct complexes with different jobs and different drug sensitivity. What each does, backed by {} studies, each labelled by the kind of study behind it.".format(N("mTORC1", "mTORC2")),
    h1="mTORC1 vs mTORC2 – what's the difference?",
    tldr=(
        "mTOR (the protein) forms two separate complexes that do different jobs. "
        "<strong>mTORC1</strong> regulates protein synthesis, autophagy, and growth in "
        "response to nutrients and growth factors – and it's the one rapamycin blocks. "
        "<strong>mTORC2</strong> phosphorylates Akt/PKB and affects cell survival and "
        "glucose metabolism – and critically, it is <em>not</em> directly blocked by "
        "rapamycin (in mTORC2, the partner proteins Rictor and mSin1 cover the FRB site "
        "where the FKBP12-rapamycin pair docks). Long-term "
        "rapamycin dosing eventually suppresses mTORC2 too, indirectly – the likely "
        "source of the insulin-resistance side effect seen with daily dosing."
    ),
    sections=[
        ("Side by side", ev_table_live("mTORC1") +
         "<p><strong>mTORC1</strong> – " + str(N("mTORC1")) + " studies total. \"mTOR Complex 1; regulates protein "
         "synthesis, autophagy, and growth in response to nutrients and growth factors.\"</p>"
         + ev_table_live("mTORC2") +
         "<p><strong>mTORC2</strong> – " + str(N("mTORC2")) + " studies total. \"mTOR Complex 2; phosphorylates "
         "Akt/PKB, affects cell survival and glucose metabolism.\" mTORC2 "
         + "".join([cite("THO2009", "D", "rapamycin does NOT fully block mTORC1 either – "
             "using Torin1 (which jams the active site directly), this study showed "
             "rapamycin leaves important mTORC1 jobs running, notably 4E-BP1 "
             "phosphorylation.")]).replace("<li>", "").replace("</li>", "")
         + "</p>"),
        ("Why the distinction matters", "<p>mTORC1 is rapamycin's direct target, so its "
         "studies are where you'll find the growth/autophagy/protein-synthesis effects; "
         "mTORC2 is where the metabolic side effects trace back to, and it only shows up "
         "because chronic rapamycin dosing eventually reaches it indirectly – a consequence "
         "of chronic exposure, not of the effect the drug is used for. This is the basis of one of the Atlas's "
         "flagged open questions: whether a dosing strategy that hits mTORC1 (for the "
         "benefit) while sparing mTORC2 (avoiding the metabolic cost) is achievable, and "
         "if so, whether it's a matter of drug selectivity, dose, or timing. See "
         '<a href="/question/mtorc1-selective-mtorc2-sparing-dosing-captures-longevity-without-insulin-resistance/">'
         "the full open question</a>.</p>"),
    ],
    related_links='<a href="/gene/mtor/">mTOR ' + cnt_span("mTOR") + '</a>'
                  '<a href="/complex/mtorc1/">mTORC1 ' + cnt_span("mTORC1") + '</a>'
                  '<a href="/complex/mtorc2/">mTORC2 ' + cnt_span("mTORC2") + '</a>'
                  '<a href="/drug/rapamycin/">Rapamycin</a>',
    faq_a=(
        "mTORC1 regulates protein synthesis, autophagy, and growth, and is rapamycin's "
        "direct target (" + str(N("mTORC1")) + " studies in the Atlas). mTORC2 phosphorylates Akt/PKB and "
        "affects cell survival and glucose metabolism, and is NOT directly blocked by "
        "rapamycin – only indirectly, with chronic dosing (" + str(N("mTORC2")) + " studies in the Atlas). "
        "The mTORC2 disruption is the likely mechanism behind rapamycin's insulin-"
        "resistance side effect."
    ),
)

# ---------------------------------------------------------------------------
# 3. What are mTOR inhibitors? (list)
# ---------------------------------------------------------------------------
add(
    slug="mtor-inhibitors-list",
    title="What Are mTOR Inhibitors? Full List | Oliver's mTOR Atlas",
    description="Rapalogs vs ATP-competitive TORKinibs vs bi-steric inhibitors – every class of mTOR inhibitor, with the Atlas study that established each.",
    h1="What are mTOR inhibitors? The full list, by mechanism",
    tldr=(
        "mTOR inhibitors fall into three main mechanistic classes. <strong>Rapalogs</strong> "
        "(rapamycin/sirolimus and its analogs everolimus, temsirolimus, ridaforolimus) bind "
        "FKBP12 and allosterically block mTORC1 – the original class, in clinical use since "
        "1999. <strong>ATP-competitive inhibitors</strong> (\"TORKinibs\": Torin1, PP242, "
        "AZD8055, sapanisertib) jam the kinase's active site directly, blocking mTORC1 "
        "<em>and</em> mTORC2 – more complete inhibition, but less selective. "
        "<strong>Bi-steric inhibitors</strong> (RMC-6272, RMC-5552) are the newest class. "
        "They shut down mTORC1 completely, including 4E-BP1, which rapamycin cannot, while "
        "sparing mTORC2 far better than the ATP-competitive drugs, with roughly 25-fold "
        "selectivity rather than absolute sparing. A related group, <strong>dual "
        "PI3K/mTOR inhibitors</strong> (dactolisib, also called BEZ235 or RTB101, and "
        "gedatolisib), blocks the ATP site of both mTOR and PI3K."
    ),
    sections=[
        ("Rapalogs – allosteric, FKBP12-dependent, mTORC1-selective", "<ul>" + "".join([
            cite("VEZ1975", "D", "rapamycin (then \"AY-22,989\") was first isolated from "
                 "<i>Streptomyces hygroscopicus</i>, a soil bacterium collected on Rapa Nui "
                 "(Easter Island) – the parent compound of every rapalog since."),
            cite("HUD2007", "B", "temsirolimus (CCI-779, an IV rapalog) extended median "
                 "overall survival to 10.9 vs 7.3 months over interferon alfa in "
                 "poor-prognosis metastatic kidney cancer – the trial that made rapalogs "
                 "an oncology drug class, not just a transplant drug."),
            cite("BAS2012", "B", "everolimus (RAD001, an oral rapalog) added to endocrine "
                 "therapy roughly doubled progression-free survival in hormone-resistant "
                 "advanced breast cancer (n=724 phase 3 RCT)."),
        ]) + "</ul>"),
        ("ATP-competitive inhibitors (\"TORKinibs\") – hit both complexes", "<ul>" + "".join([
            cite("THO2009", "D", "using Torin1, a true ATP-competitive inhibitor, this study "
                 "showed rapamycin actually leaves some mTORC1 jobs running (notably "
                 "4E-BP1 phosphorylation) – the discovery that motivated building "
                 "TORKinibs in the first place, for more complete mTORC1 blockade."),
        ]) + "</ul><p>TORKinibs block the shared catalytic site both complexes use, so "
             "they inhibit mTORC1 and mTORC2 together – more complete, but harder to "
             "dose without hitting mTORC2-dependent side effects.</p>"),
        ("Dual PI3K/mTOR inhibitors: hit mTOR and PI3K together", "<p>Dactolisib "
         "(BEZ235, later developed as RTB101) and gedatolisib are ATP-competitive "
         "inhibitors of both mTOR and class I PI3K, the kinase just upstream of Akt. "
         "They block mTORC1, mTORC2 and PI3K at once, so they are the broadest class. "
         "RTB101 is the drug tested in the large phase 3 trial MAN2021 (see the "
         '<a href="/answers/rapamycin-side-effects/">side-effects page</a>).</p>'),
        ("Bi-steric inhibitors – the newest class", "<ul>" + "".join([
            cite("MEN2023", "C", "RMC-6272, a bi-steric molecule with >25-fold selectivity "
                 "for mTORC1 over mTORC2, completely suppresses mTORC1 – including "
                 "4E-BP1, the substrate rapamycin itself can't fully block – while largely "
                 "sparing mTORC2."),
            cite("SCH2025", "B", "the first human trial (n=57, advanced solid tumors) of a "
                 "bi-steric mTORC1-selective inhibitor; treatment-related hyperglycemia "
                 "was reported, showing even this more selective class isn't side-effect-free."),
        ]) + "</ul><p>The idea goes back to RapaLink-1 (2016), which joins rapamycin to "
             "an ATP-site inhibitor in one molecule and was the first of these "
             "third-generation (bivalent) mTOR inhibitors.</p>"),
        ("Where this connects to the Atlas's open questions", "<p>Whether higher mTORC1 "
         "selectivity actually delivers rapamycin's longevity benefit without its metabolic "
         "cost is untested in humans at aging-relevant doses – see the open question on "
         '<a href="/question/mtorc1-selective-mtorc2-sparing-dosing-captures-longevity-without-insulin-resistance/">'
         "mTORC1-selective, mTORC2-sparing dosing</a>.</p>"),
    ],
    related_links='<a href="/drug/rapamycin/">Rapamycin ' + cnt_span("Rapamycin") + '</a>'
                  '<a href="/drug/everolimus/">Everolimus ' + cnt_span("Everolimus") + '</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>'
                  '<a href="/complex/mtorc2/">mTORC2</a>',
    faq_a=(
        "Three main classes: rapalogs (rapamycin/sirolimus, everolimus, temsirolimus, "
        "ridaforolimus – allosteric, FKBP12-dependent, mTORC1-selective, in clinical use "
        "since 1999); ATP-competitive \"TORKinibs\" (Torin1, PP242, AZD8055, sapanisertib – "
        "block the shared catalytic site, hitting both mTORC1 and mTORC2); and bi-steric "
        "inhibitors (RMC-6272 and related compounds – the newest class, >25-fold "
        "mTORC1-over-mTORC2 selectivity, in early human trials as of 2025). A related "
        "group, dual PI3K/mTOR inhibitors (dactolisib, also called BEZ235 or RTB101, and "
        "gedatolisib), blocks PI3K as well as both mTOR complexes."
    ),
)

# ---------------------------------------------------------------------------
# 4. Rapamycin side effects
# ---------------------------------------------------------------------------
add(
    slug="rapamycin-side-effects",
    title="Rapamycin Side Effects – What the Evidence Shows | Oliver's mTOR Atlas",
    description="Rapamycin's side-effect profile differs sharply by dose and context – transplant immunosuppression vs. low-dose aging trials. What the Atlas's studies actually measured.",
    h1="What are rapamycin's side effects?",
    tldr=(
        "It depends enormously on dose. At the high, continuous doses used for decades to "
        "prevent transplant rejection, rapamycin (sirolimus) causes well-documented issues: "
        "mouth ulcers, elevated blood lipids, delayed wound healing, and insulin "
        "resistance, which mouse work links mainly to chronic mTORC2 suppression. At the much lower, often "
        "intermittent doses tested in recent aging trials, the picture looks different: "
        "the Atlas's own human studies report the drug as well tolerated, with only minor "
        "adverse events."
    ),
    sections=[
        ("The mechanism behind the metabolic side effects", "<ul>" + "".join([
            cite("SAR2006", "D", "chronic rapamycin dosing eventually suppresses mTORC2 "
                 "signaling too, not just mTORC1 – and mTORC2 is what phosphorylates "
                 "Akt/PKB, a key node in insulin signaling. This is the leading mechanistic "
                 "explanation, from cell and mouse work (see also LAM2012), for "
                 "rapamycin-associated insulin resistance: a consequence of chronic "
                 "exposure, not of the effect the drug is used for."),
        ]) + "</ul>"),
        ("What the Atlas's low-dose human trials actually report", "<ul>" + "".join([
            cite("KRA2018", "B", "a safety-first pilot RCT (n=25, ages 70–95) asking the "
                 "basic tolerability question before any longevity trial: daily rapamycin "
                 "over 8+ weeks was well tolerated, with only minor adverse events."),
            cite("MAN2018", "B", "a low-dose, selective mTORC1-inhibiting combination in "
                 "264 elderly people improved immune function – the opposite direction of "
                 "\"more immunosuppression\", showing dose and selectivity change the "
                 "safety picture, not just the benefit."),
            cite("GIL2026", "B", "in an uncontrolled pilot with no placebo group, people "
                 "with ME/CFS taking low-dose rapamycin reported less fatigue; the "
                 "mechanistic links were shown in lab assays, not in patients. A "
                 "tolerability signal, not evidence of benefit."),
            cite("MOE2025", "B", "a 48-week RCT (n=114) at an aging-relevant dose found no "
                 "significant change in its primary endpoint – a null efficacy result, "
                 "but also no signal of the adverse effects associated with chronic "
                 "high-dose use."),
        ]) + "</ul>"),
        ("Not every mTOR-inhibitor trial succeeds, or is side-effect free", "<ul>" + "".join([
            cite("MAN2021", "B", "the crucial reality check: the large phase 3 trial "
                 "(n=1024) of RTB101, an ATP-competitive inhibitor of PI3K and mTOR rather "
                 "than a rapalog, failed its primary endpoint for reducing symptomatic "
                 "respiratory illness. Dose-sparing strategies do not automatically "
                 "preserve efficacy."),
        ]) + "</ul>"),
        ("Why the dose distinction matters", "<p>Nearly everything people cite as "
         "\"rapamycin's side effects\" – mouth sores, hyperlipidemia, poor wound healing – "
         "comes from the transplant-immunosuppression literature, where the drug is dosed "
         "continuously and at a level that saturates FKBP12-rapamycin binding, which "
         "still leaves the rapamycin-resistant arm of mTORC1 running, and over time "
         "also disrupts mTORC2. "
         "The aging-research community's central bet is that much lower, often intermittent "
         "dosing keeps enough benefit while avoiding that profile – a bet the Atlas's open "
         "question on "
         '<a href="/question/mtorc1-selective-mtorc2-sparing-dosing-captures-longevity-without-insulin-resistance/">'
         "mTORC1-selective, mTORC2-sparing dosing</a> and "
         '<a href="/question/muscle-sparing-pulsed-mtorc1-inhibition/">pulsed dosing</a> '
         "track directly.</p>"),
    ],
    related_links='<a href="/drug/rapamycin/">Rapamycin ' + cnt_span("Rapamycin") + '</a>'
                  '<a href="/complex/mtorc2/">mTORC2</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>',
    faq_a=(
        "At transplant-immunosuppression doses (continuous, high), documented side effects "
        "include mouth ulcers, elevated blood lipids, delayed wound healing, and insulin "
        "resistance – the last one explained mainly, from cell and mouse work, by chronic "
        "mTORC2 suppression (SAR2006, LAM2012) rather than by the mTORC1 block the drug "
        "is used for. At the lower, often "
        "intermittent doses tested in recent aging trials, human studies in the Atlas "
        "report the drug as well tolerated with only minor adverse events (KRA2018, "
        "GIL2026, MOE2025)."
    ),
)

# ---------------------------------------------------------------------------
# 5. Is autophagy required for the lifespan benefit?
# ---------------------------------------------------------------------------
add(
    slug="autophagy-required-lifespan",
    title="Is Autophagy Required for Rapamycin's Lifespan Benefit? | Oliver's mTOR Atlas",
    description="Raising autophagy is enough to extend mouse lifespan, and worms and flies need it for the benefit of TOR inhibition. Whether mammals need it for rapamycin's effect has never been tested.",
    h1="Is autophagy actually required for the lifespan benefit of mTOR inhibition?",
    tldr=(
        "Short answer: in worms and flies, yes. In mammals, nobody has tested it. "
        "Blocking autophagy genes cancels the lifespan gain from TOR inhibition or dietary "
        "restriction in <em>C. elegans</em>, and rapamycin extends fly lifespan through "
        "autophagy. In mice the evidence runs one way only: turning autophagy up is "
        "enough to make them live longer, but no study has turned it off in mice given "
        "rapamycin to see whether the benefit goes away. Being enough (sufficiency) and "
        "being needed (necessity) are different claims, and in a mammal only the first "
        "has been shown."
    ),
    sections=[
        ("Shown in mice: raising autophagy is enough", "<ul>" + "".join([
            cite("PYO2013", "C", "mice carrying extra copies of the autophagy gene Atg5 "
                 "lived about 17% longer (median) and were leaner and more "
                 "insulin-sensitive. No drug was involved: higher autophagy on its own "
                 "was enough."),
        ]) + "</ul><p>A second mouse line points the same way. A Beclin 1 knock-in "
             "(F121A) that keeps autophagy running higher also extended lifespan "
             "(Fernandez et al., Nature 2018, PMID 29849149). That paper is not in this "
             "corpus, which is why it carries no evidence badge.</p>"
             "<p>Two Alzheimer's mouse studies add a weaker strand. They are about disease "
             "markers, not lifespan:</p><ul>" + "".join([
            cite("SPI2010", "C", "long-term rapamycin prevented memory deficits and "
                 "lowered amyloid-beta in PDAPP mice, and the benefit tracked with higher "
                 "autophagy in neurons. That is a correlation."),
            cite("CAC2010", "C", "in 3xTg-AD mice rapamycin lowered both amyloid and tau, "
                 "and the drop in amyloid needed autophagy to be switched on. That is "
                 "necessity, but for an amyloid readout, not for a longer life."),
        ]) + "</ul>"),
        ("Shown in worms and flies: autophagy is needed", "<ul>" + "".join([
            cite("HAN2008", "C", "in <em>C. elegans</em>, blocking autophagy genes "
                 "abolished the lifespan extension from both dietary restriction and TOR "
                 "inhibition. The same paper is careful about the limit: autophagy alone "
                 "did not make worms without DAF-16/FOXO live longer."),
            cite("MEL2003", "C", "worms lacking the autophagy gene bec-1 lost the "
                 "lifespan benefit of reduced insulin-like signalling."),
            cite("BJE2010", "C", "rapamycin extended fly lifespan through autophagy "
                 "and through reduced translation. Even in flies, autophagy is one part "
                 "of the mechanism, not the whole of it."),
        ]) + "</ul>"),
        ("What's missing", "<p>The causal experiment in a mammal. Nobody has blocked "
         "autophagy in mice given rapamycin and asked whether the lifespan benefit "
         "disappears. If it does, autophagy is required. If lifespan still extends, "
         "something else downstream of mTORC1 is doing the work, and higher autophagy is "
         "a companion of the benefit rather than its cause. "
         + str(N("Autophagy")) + " studies in the Atlas are linked to autophagy ("
         + breakdown("Autophagy") + "); none of them is this experiment. The open part, "
         "with a proposed test, has its own page: "
         '<a href="/question/is-autophagy-actually-required-for-the-mammalian-lifespan-benefit/">'
         "Is autophagy actually required for the mammalian lifespan benefit?</a></p>"),
        ("Why this matters beyond biology trivia", "<p>If autophagy isn't strictly "
         "required, then drugs or lifestyle interventions that boost autophagy through a "
         "completely different pathway (independent of mTOR) might not deliver the same "
         "longevity benefit rapamycin does – an assumption a lot of \"autophagy-boosting\" "
         "supplement marketing quietly skips over.</p>"),
    ],
    related_links='<a href="/process/autophagy/">Autophagy ' + cnt_span("Autophagy") + '</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>'
                  '<a href="/drug/rapamycin/">Rapamycin</a>',
    faq_a=(
        "In worms and flies, yes: blocking autophagy genes abolishes the lifespan "
        "extension from TOR inhibition or dietary restriction in C. elegans (HAN2008, "
        "MEL2003), and rapamycin extends fly lifespan through autophagy and reduced "
        "translation (BJE2010). In mammals it has not been tested. Raising autophagy is "
        "enough to extend mouse lifespan (Atg5 overexpression, PYO2013; Beclin 1 F121A "
        "knock-in, Fernandez 2018), but no study has blocked autophagy in mice given "
        "rapamycin to see whether the benefit survives. Sufficiency is shown in mammals; "
        "necessity is not."
    ),
)
# ---------------------------------------------------------------------------
# 6. Rapamycin dosing for longevity
# ---------------------------------------------------------------------------
add(
    slug="rapamycin-dosing-longevity",
    title="Rapamycin Dosing for Longevity – What the Studies Used | Oliver's mTOR Atlas",
    description="Continuous vs. intermittent, early vs. late-life – the actual dosing schedules behind rapamycin's mouse lifespan data, and why dosing is still an open question in humans.",
    h1="How is rapamycin dosed in the longevity studies?",
    tldr=(
        "The mouse lifespan data behind rapamycin's reputation as a longevity drug didn't "
        "use one fixed protocol. Two separate findings matter: rapamycin still works when "
        "started late in life (not just from birth), and it still works when given only "
        "briefly rather than continuously. Neither finding has been replicated with a "
        "matched dosing protocol in a human lifespan trial – that trial doesn't exist and "
        "may never be practical to run. Using rapamycin for longevity is off-label, and "
        "no dose or schedule has been established for people."
    ),
    sections=[
        ("Late-onset, continuous dosing", "<ul>" + "".join([
            cite("HAR2009", "C", "rapamycin fed starting at 600 days of age – "
                 "late-middle-age for a mouse – extended both median and maximal lifespan "
                 "in both sexes (age at 90% mortality rose 14% in females and 9% in males). "
                 "This was the finding that established rapamycin doesn't need to "
                 "start early to work."),
        ]) + "</ul>"),
        ("Brief, late-life dosing", "<ul>" + "".join([
            cite("BIT2016", "C", "just 3 months of rapamycin, given late in life, increased "
                 "subsequent life expectancy by up to 60% – the lifespan benefit doesn't "
                 "require lifelong daily dosing, at least in mice. The 60% figure comes "
                 "from males on the high injected dose. At that dose females gained no "
                 "survival benefit and developed more aggressive blood cancers; the lower "
                 "dietary dose raised survival in both sexes, so dose and route matter as "
                 "much as the pulse."),
        ]) + "</ul>"),
        ("Why intermittent/pulsed dosing is a live research question, not settled practice",
         "<p>If a few months of treatment can extend lifespan as much as continuous dosing "
         "in mice, the practical implication for humans is large: intermittent dosing could "
         "in principle deliver most of the benefit while limiting cumulative exposure to "
         "side effects like the mTORC2-linked insulin resistance discussed in the Atlas's "
         '<a href="/answers/rapamycin-side-effects/">side-effects answer page</a>. But the '
         "specific schedule – how often, how much, for how long – hasn't been established "
         "in humans at longevity-relevant doses. This is tracked directly by two of the "
         "Atlas's open questions: "
         '<a href="/question/muscle-sparing-pulsed-mtorc1-inhibition/">muscle-sparing '
         "pulsed mTORC1 inhibition</a> and "
         '<a href="/question/mtorc1-selective-mtorc2-sparing-dosing-captures-longevity-without-insulin-resistance/">'
         "mTORC1-selective, mTORC2-sparing dosing</a>.</p>"),
        ("What human trials have actually tested", "<ul>" + "".join([
            cite("KRA2018", "B", "a safety-first pilot RCT in older adults (n=25, ages "
                 "70–95) testing daily low-dose rapamycin over 8+ weeks for basic "
                 "tolerability – not a lifespan endpoint."),
            cite("MOE2025", "B", "the first completed long-term RCT of rapamycin for "
                 "healthy human aging (48 weeks, n=114) – still not a lifespan endpoint, "
                 "and its primary metabolic endpoint showed no significant change."),
        ]) + "</ul>"),
    ],
    related_links='<a href="/drug/rapamycin/">Rapamycin ' + cnt_span("Rapamycin") + '</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>'
                  '<a href="/complex/mtorc2/">mTORC2</a>',
    faq_a=(
        "The mouse data uses varied protocols, not one fixed dose. Two key findings: "
        "rapamycin still extends lifespan when started late (600 days old – HAR2009, "
        "which extended lifespan in both sexes, more in females) and when given only "
        "briefly (3 months late in life – BIT2016, up to 60% more subsequent life "
        "expectancy in males on a high injected dose; females on that dose gained no "
        "survival benefit, while a lower dietary dose helped both sexes). No human trial has "
        "tested a matched dosing protocol against a lifespan endpoint – human trials to "
        "date (KRA2018, MOE2025) have tested safety and short-term metabolic markers, "
        "not survival."
    ),
)

# ---------------------------------------------------------------------------
# 7. What is mTOR?
# ---------------------------------------------------------------------------
add(
    slug="what-is-mtor",
    title="What Is mTOR? The Basics | Oliver's mTOR Atlas",
    description="mTOR in plain language: what it is, what it does, and how a soil bacterium from Easter Island led to its discovery – with the Atlas's {} mTOR-specific studies behind it.".format(N("mTOR")),
    h1="What is mTOR?",
    tldr=(
        "mTOR (mechanistic target of rapamycin, also written FRAP1 in older literature) is "
        "a serine/threonine protein kinase – an enzyme that turns other proteins on or off "
        "by adding phosphate groups to them. It sits at the center of how a cell decides "
        "whether to grow: when nutrients, growth factors, and energy are abundant, mTOR is "
        "active and pushes the cell to build proteins and grow; when any of those are "
        "scarce, mTOR switches off and the cell shifts to conserving and recycling "
        "resources instead."
    ),
    sections=[
        ("Named after the drug that found it, not the other way around",
         "<p>mTOR wasn't discovered by studying growth signaling directly – it was found "
         "because of a drug.</p><ul>" + "".join([
            cite("VEZ1975", "D", "rapamycin was first isolated in 1975 from "
                 "<i>Streptomyces hygroscopicus</i>, a bacterium in a soil sample from Rapa "
                 "Nui (Easter Island) – originally studied as an antifungal antibiotic, "
                 "years before anyone knew what it did to cells."),
            cite("HEI1991", "D", "geneticists studying why yeast cells resist "
                 "growth-arrest by the immunosuppressant rapamycin found the genes "
                 "responsible – TOR1 and TOR2 (\"target of rapamycin\") – giving the "
                 "pathway its name before the human version was even known."),
            cite("PRI1992", "D", "showed rapamycin inhibits the 70-kilodalton S6 kinase, "
                 "identifying one of the first known downstream targets of the "
                 "then-unnamed pathway in mammalian cells."),
        ]) + "</ul><p>The mammalian version of TOR – what we now call mTOR – was cloned "
             "by three independent labs in 1994, using rapamycin itself as the molecular "
             "hook to fish it out.</p>"),
        ("What mTOR actually does", "<p>mTOR works as the catalytic core of two distinct "
         "protein complexes with different jobs – "
         '<a href="/answers/mtorc1-vs-mtorc2/">mTORC1 and mTORC2</a>, covered in full on '
         "their own answer page. In short: mTORC1 is the nutrient/growth-factor sensor "
         "that controls protein synthesis, autophagy, and growth – and is rapamycin's "
         "direct target. mTORC2 is involved in cell survival and glucose metabolism, and "
         "is only reached by rapamycin indirectly, with chronic dosing.</p>"),
        ("Why it matters beyond basic biology", "<p>Because mTOR sits at the intersection "
         "of nutrient sensing, growth, and metabolism, its dysregulation shows up across an "
         "unusually wide range of conditions: cancer (see "
         '<a href="/answers/mtor-cancer-connection/">how mTOR connects to cancer</a>), '
         "the genetic disorder tuberous sclerosis complex (where a mutation leaves mTORC1 "
         "switched on without its growth-factor brake), and the biology of aging, where "
         "inhibiting it with rapamycin is the most consistent drug-based way known to "
         "extend lifespan in "
         "laboratory animals across species.</p>"),
    ],
    related_links='<a href="/gene/mtor/">mTOR ' + cnt_span("mTOR") + '</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>'
                  '<a href="/complex/mtorc2/">mTORC2</a>'
                  '<a href="/drug/rapamycin/">Rapamycin</a>',
    faq_a=(
        "mTOR (mechanistic target of rapamycin) is a serine/threonine kinase that acts as "
        "a cell's central growth-vs-conservation switch, integrating nutrient availability, "
        "growth factor signals, and cellular energy status. It forms two complexes, "
        "mTORC1 (protein synthesis, autophagy, growth) and mTORC2 (cell survival, glucose "
        "metabolism). It was discovered indirectly, through the drug rapamycin – isolated "
        "from a soil bacterium on Easter Island in 1975 – years before the protein itself "
        "was identified and cloned in 1994."
    ),
)

# ---------------------------------------------------------------------------
# 8. Rapamycin vs metformin
# ---------------------------------------------------------------------------
add(
    slug="rapamycin-vs-metformin",
    title="Rapamycin vs Metformin for Longevity | Oliver's mTOR Atlas",
    description="Two very different mechanisms, two very different evidence bases – how rapamycin's direct mTOR inhibition compares to metformin's indirect, AMPK-mediated route.",
    h1="Rapamycin vs metformin – how do they compare for longevity?",
    tldr=(
        "They're often mentioned together as geroprotector candidates, but they work "
        "differently and have very different evidence behind them in this Atlas. Rapamycin "
        "inhibits mTORC1 at one step, through FKBP12, though not completely \u2013 part of "
        "the complex's output keeps running. It has " + str(N("Rapamycin")) + " "
        "evidence-labelled studies here, including a systematic review of human data. Metformin "
        "inhibits mTORC1 only indirectly – mainly by activating AMPK, though it also acts "
        "on mTORC1 through AMPK-independent routes – and has just " + str(N("Metformin")) + " studies in the Atlas, "
        "none of them a randomized trial for a longevity endpoint."
    ),
    sections=[
        ("Mechanism: direct vs indirect", "<p>Rapamycin binds FKBP12, and the pair docks on "
         "mTOR's FRB domain next to the kinase's substrate cleft, directly blocking "
         "mTORC1 – a precise, well-characterized mechanism. "
         "Metformin's route to mTORC1 is murkier and is itself an open scientific question: "
         "it activates AMPK, an energy-sensor that inhibits mTORC1 upstream, but studies "
         "in the Atlas show metformin still suppresses hepatic gluconeogenesis in "
         "AMPK-null and LKB1-null mouse liver, and still inhibits mTORC1 in AMPK-null "
         "cells via the Rag GTPases – meaning at least part of its action bypasses AMPK "
         "entirely.</p>"),
        ("What the human evidence actually shows", "<ul>" + "".join([
            cite("BAN2014", "B", "diabetic patients started on metformin had longer median "
                 "survival than matched non-diabetic controls who weren't on the drug. "
                 "Retrospective and observational – consistent with a benefit, but not "
                 "proof of one, since diabetics who get prescribed and stay on metformin "
                 "may differ from non-diabetics in other health-relevant ways."),
            cite("LEE2024", "A", "the Atlas's one systematic review of an mTOR-pathway "
                 "drug for human aging covers rapamycin and its rapalogs – not metformin, "
                 "reflecting how much further along the rapamycin evidence base is for "
                 "this specific question."),
        ]) + "</ul>"),
        ("The practical trade-off", "<p>Metformin has decades of safety data as an "
         "FDA-approved diabetes drug, is inexpensive, and is already prescribed off-label "
         "by some longevity-focused physicians – its safety profile is a real practical "
         "advantage. But the Atlas's evidence for metformin specifically extending healthy "
         "lifespan rests on one retrospective observational study, not a randomized trial. "
         "Rapamycin's mechanism is more direct and its dose-response in animal models "
         "better characterized, but comes with the mTORC2-linked side-effect profile "
         "covered on the "
         '<a href="/answers/rapamycin-side-effects/">side-effects answer page</a>.</p>'),
    ],
    related_links='<a href="/drug/rapamycin/">Rapamycin ' + cnt_span("Rapamycin") + '</a>'
                  '<a href="/drug/metformin/">Metformin ' + cnt_span("Metformin") + '</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>',
    faq_a=(
        "Rapamycin inhibits mTORC1 at one step, through FKBP12, though not completely (" + str(N("Rapamycin")) + " studies in the Atlas, "
        "including one systematic review of human data). Metformin inhibits mTORC1 mostly "
        "indirectly, via AMPK activation (though some of its action is AMPK-independent), "
        "and has only " + str(N("Metformin")) + " studies in the Atlas – the human evidence (BAN2014) is a "
        "retrospective observational study of diabetic patients, not a randomized trial "
        "for a longevity endpoint. Metformin has a longer safety track record as an "
        "approved diabetes drug; rapamycin's mechanism and animal dose-response are "
        "better characterized."
    ),
)

# ---------------------------------------------------------------------------
# 9. Are sirolimus and everolimus the same drug?
# ---------------------------------------------------------------------------
add(
    slug="sirolimus-everolimus-same-drug",
    title="Sirolimus vs Everolimus – Same Drug? | Oliver's mTOR Atlas",
    description="Everolimus is a chemically modified derivative of sirolimus (rapamycin), not the same molecule – here's exactly what differs and why it matters clinically.",
    h1="Are sirolimus and everolimus the same drug?",
    tldr=(
        "No – closely related, but not the same molecule. Sirolimus <em>is</em> rapamycin "
        "(same drug, two names). Everolimus (brand names include Afinitor and Zortress) is "
        "a semi-synthetic derivative of sirolimus – a \"rapalog\" – with one chemical "
        "modification (a 2-hydroxyethyl group at position 40) that gives it better oral "
        "bioavailability and a shorter half-life, making it easier to dose predictably for "
        "cancer treatment. Both share the same core mechanism: binding FKBP12 and "
        "allosterically inhibiting mTORC1."
    ),
    sections=[
        ("Same target, same core mechanism", "<p>Everolimus works the same way sirolimus "
         "does – it's why the Atlas's systematic review of aging-relevant mTOR-inhibitor "
         "trials covers both together as one drug class.</p><ul>" + "".join([
            cite("LEE2024", "A", "the Atlas's systematic review of \"rapamycin/rapalogs\" "
                 "in humans explicitly groups sirolimus and its analogs, including "
                 "everolimus, as one mechanistic class for the purposes of assessing "
                 "aging-relevant effects."),
        ]) + "</ul>"),
        ("Where everolimus has its own, separate evidence base", "<p>Despite the shared "
         "mechanism, everolimus is the rapalog most tested in oncology trials – it has "
         + str(N("Everolimus")) + " studies in the Atlas, " + str(N_human("Everolimus")) + " of them human studies or syntheses of human "
         "data, most of them in cancer and tuberous sclerosis.</p><ul>" + "".join([
            cite("BAS2012", "B", "a phase 3 RCT (n=724) showing everolimus added to "
                 "endocrine therapy roughly doubles progression-free survival in "
                 "hormone-resistant advanced breast cancer."),
            cite("YAO2011", "B", "a phase 3 RCT (n=410) that made everolimus a standard "
                 "treatment for pancreatic neuroendocrine tumors, more than doubling "
                 "progression-free survival (11.0 vs 4.6 months)."),
            cite("FRA2013", "B", "a phase 3 RCT (n=117) in tuberous sclerosis showing "
                 "everolimus shrinks SEGA brain tumors by ≥50% in over a third of "
                 "patients – a genetic disease where mTORC1 is held on regardless of hormones, "
                 "though nutrients still gate it."),
            cite("MAN2014", "B", "outside oncology: in older volunteers, low-dose everolimus "
                 "before an influenza vaccine raised the antibody response by about 20%. "
                 "This is an immune marker, and the Atlas's later RTB101 trial (MAN2021) "
                 "did not turn a similar idea into fewer infections."),
        ]) + "</ul>"),
        ("The practical difference", "<p>The two drugs aren't interchangeable in clinical "
         "practice, even though they share a mechanism: sirolimus is mainly used for "
         "transplant immunosuppression (its original, longest-standing indication), is also "
         "approved for lymphangioleiomyomatosis and, as nab-sirolimus, for advanced "
         "malignant PEComa, and is the molecule most of the aging/longevity mouse and "
         "human trials in this Atlas actually test. Everolimus is mainly used in oncology "
         "and for tuberous sclerosis complex (and, as Zortress, in transplantation), where its more predictable pharmacokinetics matter for precise dosing "
         "against tumors.</p><ul>" + "".join([
            cite("MCC2011", "B", "the trial behind sirolimus's approval for "
                 "lymphangioleiomyomatosis (LAM): in 89 women over 12 months, lung function "
                 "(FEV1) held steady on sirolimus and fell by about 12 ml a month on "
                 "placebo. The benefit faded after the drug was stopped, so it is "
                 "continuous treatment."),
        ]) + "</ul>"),
    ],
    related_links='<a href="/drug/rapamycin/">Rapamycin ' + cnt_span("Rapamycin") + '</a>'
                  '<a href="/drug/everolimus/">Everolimus ' + cnt_span("Everolimus") + '</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>',
    faq_a=(
        "No – sirolimus is rapamycin itself, while everolimus is a semi-synthetic "
        "chemical derivative of it (a \"rapalog\"), modified for better oral "
        "bioavailability and a shorter, more predictable half-life. Both bind FKBP12 and "
        "allosterically inhibit mTORC1 through the same core mechanism. Sirolimus is "
        "mainly used for transplant immunosuppression and is the molecule tested in most "
        "aging/longevity studies; everolimus is mainly used in oncology and for tuberous "
        "sclerosis complex, where " + str(N_human("Everolimus")) + " of its " + str(N("Everolimus")) + " Atlas studies come from people (human studies or syntheses of human data)."
    ),
)

# ---------------------------------------------------------------------------
# 10. How does mTOR connect to cancer?
# ---------------------------------------------------------------------------
add(
    slug="mtor-cancer-connection",
    title="How Does mTOR Connect to Cancer? | Oliver's mTOR Atlas",
    description="From a genetic proof-of-concept disease to three FDA-approved cancer indications – how mTOR hyperactivation drives tumors, and where mTOR inhibitors are already standard treatment.",
    h1="How does mTOR connect to cancer?",
    tldr=(
        "mTORC1 promotes cell growth and proliferation – the same activity that makes it a "
        "longevity target makes its hyperactivation a cancer risk. The clearest "
        "proof-of-concept is tuberous sclerosis complex, a genetic disorder where losing "
        "the TSC1/TSC2 brake leaves mTORC1 switched on without its growth-factor brake "
        "and drives tumor "
        "growth – and where an mTOR inhibitor (everolimus) is a direct, FDA-approved "
        "treatment. mTOR inhibitors are also approved treatments in kidney cancer, "
        "hormone-resistant breast cancer, and pancreatic neuroendocrine tumors."
    ),
    sections=[
        ("The genetic proof of concept: tuberous sclerosis complex", "<ul>" + "".join([
            cite("FRA2013", "B", "a phase 3 RCT (n=117) in TSC – the disease where mTOR is "
                 "left on by a genetic fault that removes its growth-factor brake – showed everolimus shrinks SEGA brain "
                 "tumors by ≥50% in 35% of patients versus 0% on placebo."),
            cite("BIS2013", "B", "the companion phase 3 RCT (n=118) targeting kidney "
                 "tumors (angiomyolipomas) in the same disease: everolimus shrank them by "
                 "≥50% in 42% of patients."),
            cite("GAO2026B", "B", "in a multicenter cohort of 183 TSC-associated renal "
                 "angiomyolipoma patients, everolimus reduced tumor volume by ≥50% in 44% "
                 "of patients at 3 months, rising further with continued treatment."),
        ]) + "</ul><p>TSC matters because it isolates mTOR as the cause, not just a "
             "correlate – the tumors exist specifically because mTORC1 runs without its "
             "growth-factor brake (nutrients still gate it), and turning it down "
             "pharmacologically shrinks them.</p>"),
        ("Sporadic cancers where mTOR signaling gets switched on", "<ul>" + "".join([
            cite("BAS2012", "B", "in hormone-receptor-positive advanced breast cancer, "
                 "resistance to endocrine therapy is partly driven by mTOR signaling "
                 "switching on; adding everolimus to endocrine therapy roughly doubled "
                 "progression-free survival in a phase 3 RCT (n=724)."),
            cite("HUD2007", "B", "in poor-prognosis metastatic kidney cancer, temsirolimus "
                 "(a rapalog) extended median overall survival to 10.9 vs 7.3 months over "
                 "standard interferon therapy."),
            cite("YAO2011", "B", "in pancreatic neuroendocrine tumors, everolimus more "
                 "than doubled progression-free survival (11.0 vs 4.6 months) in a phase "
                 "3 RCT (n=410), making it a standard treatment for this cancer."),
        ]) + "</ul>"),
        ("The double-edged-sword problem for longevity research", "<p>This is exactly why "
         "mTOR inhibition is scientifically interesting for aging, not just cancer: a "
         "pathway that drives unwanted growth when overactive is a plausible target for "
         "slowing the growth-related decline of aging when partially turned down. But it "
         "also means any long-term, population-wide use of mTOR inhibitors for healthy "
         "aging needs to reckon with a drug class whose clearest, best-proven human "
         "benefit so far is in treating cancers that mTOR hyperactivation helps drive.</p>"),
    ],
    related_links='<a href="/disease/tuberous-sclerosis-complex/">Tuberous sclerosis complex ' + cnt_span("Tuberous sclerosis complex") + '</a>'
                  '<a href="/disease/breast-cancer/">Breast cancer ' + cnt_span("Breast cancer") + '</a>'
                  '<a href="/disease/renal-cell-carcinoma-rcc/">Renal cell carcinoma (RCC) ' + cnt_span("Renal cell carcinoma (RCC)") + '</a>'
                  '<a href="/drug/everolimus/">Everolimus</a>'
                  '<a href="/complex/mtorc1/">mTORC1</a>',
    faq_a=(
        "mTORC1 promotes cell growth and proliferation, so its hyperactivation is a "
        "cancer driver. The clearest proof is tuberous sclerosis complex, a genetic "
        "disorder where losing the TSC1/TSC2 brake leaves mTORC1 active without its growth-factor brake and "
        "causes tumors – treatable with the mTOR inhibitor everolimus (FRA2013, BIS2013). "
        "mTOR inhibitors are also FDA-approved treatments in kidney cancer (temsirolimus, "
        "HUD2007), hormone-resistant breast cancer (everolimus, BAS2012), and pancreatic "
        "neuroendocrine tumors (everolimus, YAO2011)."
    ),
)

# ---------------------------------------------------------------------------
# 11-20. Ten new answers (2026-12-08). Bing Webmaster Tools AI Performance
# (3 months to 6 Dec 2026) showed that Copilot cites the /answers/ pages far
# more than any other page type (~4,900 of 7,300 citations), so the set was
# extended to the general questions people ask about the pathway. Every
# mechanistic statement cites an Atlas study; the evidence badge is read from
# the live data (cite_s), not typed, so it cannot drift from the study page.
# ---------------------------------------------------------------------------


def cite_s(sid, text):
    """Like cite(), but the evidence code comes from studies_baked.json.
    A SID that is not in the corpus raises instead of linking to a 404."""
    st = _STUDIES.get(sid)
    if st is None:
        raise KeyError("generate.py: study {!r} not in studies_baked.json".format(sid))
    code = tier_bits(st.get("tier"), st.get("pyramid"))[0]
    return ('<li><a href="/study/{sid}/">{sid}</a> {b} – {text}</li>').format(
        sid=sid, b=tier_badge_by_code(code), text=text)


def ul(*items):
    return "<ul>" + "".join(items) + "</ul>"


def rel(href, label, entity=None):
    return '<a href="{}">{}{}</a>'.format(href, label, (" " + cnt_span(entity)) if entity else "")


# 11. PI3K/Akt/mTOR
add(
    slug="pi3k-akt-mtor-pathway",
    title="The PI3K/Akt/mTOR Pathway, Step by Step | Oliver's mTOR Atlas",
    description="How a growth-factor signal reaches mTORC1: PI3K makes PIP3, Akt lifts the TSC and PRAS40 brakes, Rheb switches mTORC1 on. With the studies behind each step.",
    h1="How does the PI3K/Akt/mTOR pathway work?",
    tldr=(
        "It is a relay that tells a cell the rest of the body wants it to grow. A hormone or "
        "growth factor such as insulin or IGF-1 binds its receptor; the enzyme PI3K then makes "
        "a lipid messenger, PIP3, in the inner face of the cell membrane; PIP3 recruits the "
        "kinase Akt, which is switched on and then removes two brakes on mTORC1: the TSC "
        "complex and the PRAS40 subunit. With both brakes off, the small protein Rheb "
        "activates mTORC1, which drives protein synthesis and growth. The phosphatase PTEN "
        "runs the relay backwards by erasing PIP3, and mTORC1 damps the relay itself through "
        "negative feedback."
    ),
    sections=[
        ("Step by step", ul(
            cite_s("CAN2002", "review placing PI3K as the hub downstream of growth-factor "
                   "receptors and upstream of Akt and mTOR."),
            cite_s("SAR2005", "Akt needs two phosphates to be fully active: Thr308 from PDK1 "
                   "and Ser473 from mTORC2 (TOR bound to rictor)."),
            cite_s("INO2002", "Akt phosphorylates TSC2 and releases the TSC complex's brake "
                   "on mTORC1."),
            cite_s("MAN2002", "an independent search for Akt substrates picked out TSC2 "
                   "(tuberin) in the same year."),
            cite_s("POT2002", "in fruit flies, Akt phosphorylates Tsc2 at two conserved sites "
                   "to control growth."),
            cite_s("TEE2003", "the TSC complex is a GTPase-activating protein for Rheb: with "
                   "TSC inactive, Rheb stays in its active GTP-bound form."),
            cite_s("SAN2007", "PRAS40 is a brake inside mTORC1 that Akt removes when insulin "
                   "is present."),
        )),
        ("Why the relay limits itself", "<p>An active mTORC1 turns the relay down from "
         "the inside. Its kinase S6K1 marks the insulin-receptor adaptor IRS-1 for "
         "shutdown, so long-lasting mTORC1 activity makes cells less responsive to insulin. "
         "Blocking mTORC1 removes this feedback, which is why Akt activity can rise in "
         "tumours treated with a rapalog.</p>" + ul(
            cite_s("HAR2004", "constitutive TSC-Rheb-S6K1 activity suppresses IRS proteins "
                   "and PI3K signalling."),
            cite_s("SHA2004", "the companion paper: persistent Rheb/mTOR/S6K activity "
                   "depletes IRS1 and IRS2."),
            cite_s("ORE2006", "mTORC1 inhibition activates upstream receptor signalling and "
                   "Akt, seen in cell lines and in tumours of patients given everolimus."),
            cite_s("CAR2008", "mTORC1 inhibition also activates the MAPK pathway through a "
                   "PI3K-dependent loop, again seen in patient biopsies."),
        ) + '<p>See also <a href="/answers/mtor-cancer-connection/">how mTOR connects to '
         "cancer</a>.</p>"),
        ("Other signals use the same brake", "<p>The TSC complex is a meeting point. "
         "Besides Akt, the Ras-ERK pathway and the energy sensor AMPK act on it, while "
         "amino acids reach mTORC1 through a separate route at the lysosome (see "
         '<a href="/answers/how-mtorc1-senses-amino-acids/">how mTORC1 senses amino '
         "acids</a>).</p>" + ul(
            cite_s("MA2005", "ERK phosphorylates and inactivates TSC2."),
            cite_s("ROU2004", "RSK, downstream of Ras, phosphorylates tuberin without Akt."),
            cite_s("INO2003", "AMPK phosphorylates TSC2 and makes the brake stronger when "
                   "energy is low."),
        )),
        ("When the relay is stuck on", ul(
            cite_s("POD2001", "Pten+/- mice show raised Akt and S6 kinase activity; an mTOR "
                   "inhibitor reduced tumour growth."),
            cite_s("NES2001", "PTEN-null tumour cells were more sensitive to the rapalog "
                   "temsirolimus."),
            cite_s("BAL2019", "in 80 children operated for drug-resistant epilepsy, "
                   "brain-only variants in MTOR, AKT3, PIK3CA and RHEB were found in focal "
                   "cortical dysplasia."),
        )),
    ],
    related_links=rel("/gene/pi3k/", "PI3K", "PI3K") + rel("/gene/akt-pkb/", "Akt/PKB", "Akt/PKB")
                  + rel("/gene/tsc1-tsc2/", "TSC1/TSC2", "TSC1/TSC2") + rel("/gene/rheb/", "Rheb", "Rheb")
                  + rel("/gene/pras40/", "PRAS40") + rel("/gene/pten/", "PTEN")
                  + rel("/complex/mtorc1/", "mTORC1") + rel("/relation/PI3K-AKT/", "Link: PI3K activates Akt"),
    faq_a=(
        "The PI3K/Akt/mTOR pathway carries growth-factor signals to mTORC1. Insulin or IGF-1 "
        "activates its receptor, PI3K makes the membrane lipid PIP3, and PIP3 recruits Akt, "
        "which is activated by PDK1 and mTORC2. Akt phosphorylates TSC2, switching off the "
        "TSC brake on Rheb, and phosphorylates PRAS40, releasing a brake inside mTORC1. Rheb "
        "then activates mTORC1. PTEN reverses the signal by removing PIP3, and mTORC1 limits "
        "it through S6K1-driven feedback on IRS-1."
    ),
)

# 12. Rapamycin vs ATP-competitive inhibitors
add(
    slug="rapamycin-vs-atp-competitive-mtor-inhibitors",
    title="Rapamycin vs ATP-Competitive mTOR Inhibitors (Torin1) | Oliver's mTOR Atlas",
    description="Rapamycin binds FKBP12 and blocks mTORC1 only partly; Torin1, PP242 and AZD8055 occupy the kinase site and block both complexes. What each class shows.",
    h1="Rapamycin vs ATP-competitive mTOR inhibitors: what is the difference?",
    tldr=(
        "Rapamycin and its relatives (rapalogs such as everolimus) are allosteric inhibitors: "
        "rapamycin first binds a small protein, FKBP12, and the pair docks onto the FRB domain "
        "of mTOR next to the kinase. That blocks some mTORC1 outputs strongly (S6K1) and "
        "others only partly (4E-BP1), and reaches mTORC2 only with prolonged exposure. "
        "ATP-competitive inhibitors such as Torin1, PP242, AZD8055 and Ku-0063794 sit in the "
        "kinase's ATP pocket, so they shut down the outputs of both mTORC1 and mTORC2. "
        "Bi-steric drugs combine the two binding modes to block all of mTORC1 while sparing "
        "mTORC2."
    ),
    sections=[
        ("How rapamycin binds", ul(
            cite_s("CHO1996", "crystal structure: one rapamycin molecule glues FKBP12 to the "
                   "FRB domain of mTOR."),
            cite_s("YIP2010", "cryo-EM of human mTORC1 and what its shape implies for how "
                   "rapamycin inhibits it."),
        ) + "<p>Because rapamycin works from the side of the kinase rather than in its "
         "active site, it leaves part of mTORC1's work running.</p>"),
        ("What the ATP-site drugs showed", ul(
            cite_s("THO2009", "Torin1 slowed cell growth far more than rapamycin; the extra "
                   "effect came from mTORC1 jobs rapamycin leaves running (cap-dependent "
                   "translation via 4E-BP1, suppression of autophagy), not from mTORC2."),
            cite_s("FEL2009", "the parallel discovery from the Shokat lab: PP242 and PP30 "
                   "block rapamycin-resistant outputs."),
            cite_s("CHR2009", "AZD8055, an orally available ATP-competitive inhibitor of "
                   "both complexes."),
            cite_s("GAR2009", "Ku-0063794, a specific ATP-competitive mTOR inhibitor."),
            cite_s("THO2012", "with Torin1, translational control was traced largely to the "
                   "4E-BPs acting on TOP mRNAs."),
        )),
        ("Why selectivity matters", "<p>Blocking mTORC2 has costs, notably for glucose "
         "control (see <a href=\"/answers/rapamycin-glucose-intolerance/\">why rapamycin "
         "causes glucose intolerance</a>). Both complexes share the same ATP pocket, so an "
         "ATP-site drug cannot choose between them.</p>" + ul(
            cite_s("SAR2006", "even rapamycin, given for longer, can prevent new mTORC2 "
                   "from assembling in some cell types."),
            cite_s("MEN2023", "the bi-steric RMC-6272 (over 25-fold selective for mTORC1) "
                   "blocked 4E-BP1 phosphorylation and overcame drug resistance in breast "
                   "cancer models."),
            cite_s("SCH2025", "first-in-human trial of the bi-steric RMC-5552 (n=57): "
                   "hyperglycaemia in 4%, but no comparator arm."),
            cite_s("ROD2016", "RapaLink-1, a bivalent rapamycin-plus-kinase-site drug, "
                   "overcame resistance mutations in mTOR."),
        )),
        ("Getting into the brain", ul(
            cite_s("BRA2018", "brain-to-plasma ratios of 0.0057 for rapamycin and 0.016 for "
                   "everolimus, against about 1.6 for the ATP-site inhibitor PQR620 in mice."),
        )),
    ],
    related_links=rel("/drug/rapamycin/", "Rapamycin", "Rapamycin") + rel("/drug/torin1/", "Torin1")
                  + rel("/drug/atp-competitive-mtor-inhibitors/", "ATP-competitive mTOR inhibitors")
                  + rel("/drug/pp242/", "PP242") + rel("/gene/fkbp12/", "FKBP12")
                  + rel("/gene/4e-bp1/", "4E-BP1") + rel("/relation/TORIN-MTORC1/", "Link: Torin1 and mTORC1")
                  + rel("/relation/TORIN-MTORC2/", "Link: Torin1 and mTORC2"),
    faq_a=(
        "Rapamycin is an allosteric inhibitor: bound to FKBP12, it docks on mTOR's FRB domain "
        "and blocks only part of mTORC1's activity (S6K1 strongly, 4E-BP1 partly), reaching "
        "mTORC2 only after prolonged exposure. ATP-competitive inhibitors such as Torin1, "
        "PP242 and AZD8055 occupy the kinase's ATP site and block both mTORC1 and mTORC2 "
        "fully, which revealed rapamycin-resistant functions of mTORC1. Bi-steric inhibitors "
        "such as RMC-6272 aim to block all of mTORC1 while sparing mTORC2."
    ),
)

# 13. mTOR and autophagy mechanism
add(
    slug="how-mtor-controls-autophagy",
    title="How Does mTOR Control Autophagy? ULK1 and TFEB | Oliver's mTOR Atlas",
    description="mTORC1 keeps autophagy off two ways: it phosphorylates the starter kinase ULK1 and keeps TFEB out of the nucleus. What switches it on, and the AMPK dispute.",
    h1="How does mTOR control autophagy?",
    tldr=(
        "When nutrients are plentiful, mTORC1 keeps autophagy, the cell's self-digestion and "
        "recycling system, switched off in two ways. The fast way: it phosphorylates the "
        "autophagy-starting kinase ULK1 and its partner ATG13, so the starter complex stays "
        "inactive. The slow way: at the lysosome it phosphorylates the transcription factor "
        "TFEB, which then stays in the cytoplasm instead of switching on genes for new "
        "lysosomes and autophagy machinery. Starvation or mTOR inhibitors release both "
        "brakes. Whether the energy sensor AMPK pushes ULK1 on or holds it back is currently "
        "disputed."
    ),
    sections=[
        ("The fast brake: ULK1", ul(
            cite_s("KAM2000", "in yeast, TOR keeps the ULK1 counterpart Apg1 inactive; "
                   "starvation or rapamycin raises its activity."),
            cite_s("CHA2007", "a kinome-wide siRNA screen in human cells picked out ULK1 as "
                   "a regulator of autophagy."),
            cite_s("HOS2009", "with nutrients present, mTORC1 joins the ULK1-ATG13-FIP200 "
                   "complex and phosphorylates it to keep it off."),
            cite_s("GAN2009", "the ULK1-ATG13-FIP200 complex carries the mTOR signal to "
                   "start autophagy."),
            cite_s("KIM2011", "mTORC1 phosphorylates ULK1 at Ser757 to keep it off."),
            cite_s("RUS2013", "once released, ULK1 phosphorylates Beclin-1 and activates the "
                   "VPS34 lipid kinase that builds the autophagosome."),
        )),
        ("The slow brake: TFEB", ul(
            cite_s("SAR2009", "most lysosomal genes share a promoter motif (CLEAR) bound by "
                   "TFEB."),
            cite_s("SET2011", "TFEB switches on genes for autophagosome formation, fusion "
                   "and degradation."),
            cite_s("MAR2012", "mTORC1 phosphorylates TFEB on Ser211, and 14-3-3 proteins "
                   "then hold it in the cytoplasm."),
            cite_s("ROC2012", "an independent report of the same Ser211 mechanism."),
            cite_s("MAR2013", "the Rag GTPases bring TFEB to the lysosome, where mTORC1 can "
                   "reach it."),
        )),
        ("The AMPK question", "<p>The classic reading is that low energy switches "
         "autophagy on directly through AMPK, not only by releasing mTORC1. Newer work "
         "reads it the other way.</p>" + ul(
            cite_s("EGA2010", "AMPK phosphorylates ULK1, linking energy sensing to "
                   "autophagy and mitophagy."),
            cite_s("KIM2011", "AMPK phosphorylates ULK1 at activating sites."),
            cite_s("PAR2023", "in cultured cells under energy stress, AMPK inhibited ULK1 "
                   "and autophagy induction while protecting the ULK1 machinery from "
                   "degradation."),
        ) + '<p>See the link <a href="/relation/AMPK-ULK1/">AMPK and ULK1</a> for how the '
         "Atlas records the dispute.</p>"),
        ("Why rapamycin is a weak autophagy inducer", "<p>Part of mTORC1's hold on "
         "autophagy resists rapamycin.</p>" + ul(
            cite_s("THO2009", "the ATP-competitive inhibitor Torin1 released autophagy "
                   "where rapamycin only partly did."),
        ) + '<p>Whether autophagy is what extends lifespan when mTOR is inhibited is a '
         'separate question: see <a href="/answers/autophagy-required-lifespan/">is '
         "autophagy required for the lifespan benefit?</a></p>"),
    ],
    related_links=rel("/process/autophagy/", "Autophagy", "Autophagy") + rel("/gene/ulk1/", "ULK1")
                  + rel("/gene/tfeb/", "TFEB", "TFEB") + rel("/gene/ampk/", "AMPK", "AMPK")
                  + rel("/organelle/lysosome/", "Lysosome") + rel("/process/lysosomal-biogenesis/", "Lysosomal biogenesis")
                  + rel("/complex/mtorc1/", "mTORC1"),
    faq_a=(
        "mTORC1 suppresses autophagy in two ways. It directly phosphorylates the "
        "autophagy-initiating kinase ULK1 (for example at Ser757) and its partner ATG13, "
        "keeping the ULK1 complex inactive. It also phosphorylates the transcription factor "
        "TFEB on Ser211 at the lysosome, so 14-3-3 proteins hold TFEB in the cytoplasm and "
        "it cannot switch on lysosome and autophagy genes. Starvation or mTOR inhibition "
        "releases both brakes. Whether AMPK activates or restrains ULK1 under energy stress "
        "is disputed."
    ),
)

# 14. Amino-acid sensing
add(
    slug="how-mtorc1-senses-amino-acids",
    title="How Does mTORC1 Sense Amino Acids? Rags, Sestrin2, CASTOR1 | Oliver's mTOR Atlas",
    description="mTORC1 reads amino acids at the lysosome: Sestrin2 senses leucine, CASTOR1 and SLC38A9 arginine, SAMTOR methionine, all acting on the Rag GTPases.",
    h1="How does mTORC1 sense amino acids?",
    tldr=(
        "Amino acids do not reach mTORC1 through the insulin relay; they use a separate route "
        "on the surface of the lysosome. There, the Rag GTPases, anchored by the Ragulator "
        "complex, grab mTORC1 when amino acids are present and bring it next to its "
        "activator Rheb. Whether the Rags are on is set by a chain of switches (GATOR1 turns "
        "them off, GATOR2 restrains GATOR1) and by individual sensors: Sestrin2 binds "
        "leucine, CASTOR1 binds arginine, SAMTOR reads S-adenosylmethionine (a readout of "
        "methionine), and the lysosomal transporter SLC38A9 senses arginine inside the "
        "lysosome. Each sensor lets go of its brake when its nutrient binds."
    ),
    sections=[
        ("The docking site: Rags and Ragulator", ul(
            cite_s("SAN2008", "the Rag GTPases bind raptor and are needed for amino acids to "
                   "activate mTORC1."),
            cite_s("KIM2008", "the parallel discovery of Rag GTPases in TORC1 signalling."),
            cite_s("SAN2010", "Ragulator anchors the Rags on the lysosome and brings mTORC1 "
                   "to the membrane where Rheb sits."),
            cite_s("ZON2011", "sensing starts inside the lysosome and is relayed outward "
                   "through the v-ATPase."),
        )),
        ("The switches: GATOR1 and GATOR2", ul(
            cite_s("BAR2013", "GATOR1 switches the Rags off when amino acids run low; "
                   "GATOR2 opposes it. GATOR1 genes are mutated in some cancers."),
            cite_s("PAR2014", "Sestrins inhibit mTORC1 through GATOR2."),
            cite_s("DIB2013B", "loss-of-function mutations in the GATOR1 subunit DEPDC5 "
                   "cause a familial focal epilepsy."),
            cite_s("VAL2022", "cryo-EM structure of the GATOR2 complex."),
        )),
        ("The sensors", ul(
            cite_s("WOL2015", "Sestrin2 binds leucine directly (dissociation constant about "
                   "20 micromolar) and releases GATOR2."),
            cite_s("CHA2016", "CASTOR1 binds arginine and lets go of GATOR2."),
            cite_s("SAX2016", "the structure of CASTOR1 shows how it binds arginine."),
            cite_s("GU2017", "SAMTOR reads S-adenosylmethionine, linking methionine to "
                   "mTORC1."),
            cite_s("WAN2015", "the lysosomal transporter SLC38A9 signals arginine "
                   "sufficiency."),
            cite_s("WYA2017", "SLC38A9 also moves leucine and other essential amino acids "
                   "out of the lysosome."),
            cite_s("CAS2017", "lysosomal cholesterol activates mTORC1 through SLC38A9 as "
                   "well."),
        )),
        ("What is still open", "<p>Almost all of this comes from cultured human cells and "
         "purified proteins. How much each sensor matters in a whole animal, and over a "
         "lifetime, is far less clear.</p>" + ul(
            cite_s("LEE2010", "flies lacking Sestrin develop age-related fat, muscle and "
                   "heart pathology."),
        ) + '<p>Related open question: <a href="/question/sensor-selective-geroprotection-'
         'without-the-metabolic-penalty/">which methionine sensor carries the benefit of '
         'methionine restriction?</a> For a step-by-step lesson, see '
         '<a href="/academy/core/nutrient-sensing/">Academy: nutrient sensing</a>.</p>'),
    ],
    related_links=rel("/gene/rag-gtpases/", "Rag GTPases", "Rag GTPases") + rel("/complex/ragulator/", "Ragulator")
                  + rel("/complex/gator1/", "GATOR1") + rel("/complex/gator2/", "GATOR2")
                  + rel("/gene/sestrin2/", "Sestrin2") + rel("/gene/castor1/", "CASTOR1")
                  + rel("/gene/slc38a9/", "SLC38A9") + rel("/nutrient/leucine/", "Leucine")
                  + rel("/nutrient/arginine/", "Arginine") + rel("/organelle/lysosome/", "Lysosome"),
    faq_a=(
        "mTORC1 senses amino acids at the lysosome. The Rag GTPases, anchored by Ragulator, "
        "recruit mTORC1 to the lysosomal surface when amino acids are present, bringing it to "
        "its activator Rheb. GATOR1 inactivates the Rags and GATOR2 restrains GATOR1. "
        "Dedicated sensors control this: Sestrin2 binds leucine, CASTOR1 binds arginine, "
        "SAMTOR senses S-adenosylmethionine, and the lysosomal transporter SLC38A9 senses "
        "arginine inside the lysosome. Most of this was worked out in cultured cells."
    ),
)

# 15. AMPK and mTOR
add(
    slug="ampk-and-mtor",
    title="AMPK and mTOR: How Low Energy Switches mTORC1 Off | Oliver's mTOR Atlas",
    description="When ATP falls, AMPK restrains mTORC1 twice: it strengthens the TSC2 brake and phosphorylates Raptor. How LKB1 and metformin fit in.",
    h1="How do AMPK and mTOR interact?",
    tldr=(
        "AMPK is the cell's fuel gauge. When the supply of ATP falls and AMP and ADP rise, "
        "AMPK is switched on, largely by the kinase LKB1, and puts mTORC1 on hold in two "
        "independent ways: it phosphorylates TSC2, strengthening the brake on Rheb, and it "
        "phosphorylates Raptor, a core subunit of mTORC1. A cell short of energy therefore "
        "stops spending it on building proteins. The two kinases meet again at the autophagy "
        "kinase ULK1, where AMPK's role is now disputed."
    ),
    sections=[
        ("Two brakes from one sensor", ul(
            cite_s("DEN2001", "lowering cellular ATP reduced mTOR signalling."),
            cite_s("INO2003", "AMPK phosphorylates TSC2 and makes it more active."),
            cite_s("GWI2008", "AMPK also phosphorylates Raptor directly, a checkpoint that "
                   "works even beside TSC."),
            cite_s("SHW2004", "LKB1 is the upstream kinase that phosphorylates AMPK on "
                   "Thr172."),
            cite_s("SHAW2004", "without LKB1, cells cannot switch mTOR signalling off when "
                   "ATP falls."),
            cite_s("COR2004", "the LKB1-AMPK-TSC2 link explains why two inherited tumour "
                   "syndromes look alike."),
            cite_s("XIA2011", "the structure of AMPK shows how AMP and ADP keep it "
                   "active."),
        )),
        ("Metformin: partly through AMPK, partly not", ul(
            cite_s("ZHO2001", "metformin activates AMPK."),
            cite_s("KAL2010", "metformin still inhibits mTORC1 in cells lacking AMPK or TSC, "
                   "through the Rag GTPases."),
            cite_s("FOR2010", "metformin lowered blood glucose in mice whose livers lacked "
                   "AMPK."),
            cite_s("HOW2017", "in liver, the route metformin takes to mTORC1 depends on the "
                   "dose."),
        ) + '<p>See <a href="/answers/rapamycin-vs-metformin/">rapamycin vs metformin</a>.</p>'),
        ("Where they meet again: ULK1", ul(
            cite_s("KIM2011", "AMPK phosphorylates ULK1 at activating sites while mTORC1 "
                   "phosphorylates an inhibitory one."),
            cite_s("LOF2011", "ULK1 phosphorylates AMPK in return, a feedback loop."),
            cite_s("PAR2023", "under energy stress in cultured cells, AMPK inhibited ULK1 and "
                   "autophagy induction instead."),
        )),
        ("Other stresses that use AMPK", ul(
            cite_s("BUD2008", "after DNA damage, the p53 targets Sestrin1 and 2 activate AMPK "
                   "and through it TSC2."),
            cite_s("ALE2010", "raised reactive oxygen species act through ATM, LKB1 and "
                   "AMPK."),
            cite_s("CON2021", "CRISPR screens: AMPK and the HRI stress kinase relay "
                   "mitochondrial dysfunction to mTORC1."),
        )),
    ],
    related_links=rel("/gene/ampk/", "AMPK", "AMPK") + rel("/gene/lkb1-stk11/", "LKB1 (STK11)")
                  + rel("/gene/tsc1-tsc2/", "TSC1/TSC2") + rel("/gene/raptor/", "Raptor")
                  + rel("/drug/metformin/", "Metformin") + rel("/gene/ulk1/", "ULK1")
                  + rel("/relation/AMPK-MTORC1/", "Link: AMPK inhibits mTORC1"),
    faq_a=(
        "AMPK senses low cellular energy (rising AMP and ADP) and inhibits mTORC1 in two "
        "ways: it phosphorylates TSC2, increasing the TSC complex's brake on Rheb, and it "
        "phosphorylates the mTORC1 subunit Raptor directly. LKB1 is the main kinase that "
        "activates AMPK. Metformin activates AMPK but can also inhibit mTORC1 without it, "
        "through the Rag GTPases. AMPK and mTORC1 also both act on the autophagy kinase "
        "ULK1, where AMPK's effect is disputed."
    ),
)

# 16. TSC
add(
    slug="mtor-inhibitors-tuberous-sclerosis",
    title="Why mTOR Inhibitors Treat Tuberous Sclerosis (TSC) | Oliver's mTOR Atlas",
    description="A faulty TSC1 or TSC2 gene leaves mTORC1 stuck on. What everolimus and sirolimus trials showed in brain and kidney tumours, seizures and LAM, and the limits.",
    h1="Why do mTOR inhibitors treat tuberous sclerosis complex?",
    tldr=(
        "Tuberous sclerosis complex (TSC) is caused by a faulty copy of TSC1 or TSC2, the two "
        "genes that make the brake on Rheb and mTORC1. In cells that also lose the remaining "
        "good copy, mTORC1 runs without that brake, and benign growths form in the brain, "
        "kidneys, skin and lungs. Rapalogs put a brake back on pharmacologically. In "
        "randomised trials everolimus shrank brain tumours (SEGA) and kidney angiomyolipomas "
        "and reduced seizures, and sirolimus stabilised lung function in "
        "lymphangioleiomyomatosis (LAM). The drugs control the disease while they are taken "
        "rather than cure it."
    ),
    sections=[
        ("The molecular fault", ul(
            cite_s("TEE2003", "the TSC complex is the GTPase-activating protein that keeps "
                   "Rheb, and so mTORC1, off."),
            cite_s("DIB2012", "TBC1D7 is the third core subunit of the complex."),
            cite_s("ZEN2008", "in mice lacking Tsc1 in glial cells, rapamycin prevented "
                   "epilepsy and early death when started early."),
        )),
        ("What the trials showed", ul(
            cite_s("FRA2006", "case series of 5 patients: rapamycin shrank growing brain "
                   "astrocytomas."),
            cite_s("KRU2010", "open-label, n=28: everolimus shrank SEGA volume by 30% or more "
                   "in three-quarters of patients."),
            cite_s("FRA2013", "EXIST-1, randomised, n=117: SEGA shrank by half or more in 35% "
                   "on everolimus against 0% on placebo."),
            cite_s("BIS2013", "EXIST-2, n=118: kidney angiomyolipomas shrank by half or more "
                   "in 42% against 0%."),
            cite_s("FRE2016", "EXIST-3, n=366: seizure frequency halved in 15.1% on placebo, "
                   "28.2% on low and 40.0% on high everolimus exposure."),
            cite_s("MCC2011", "MILES, n=89 women with LAM: lung function (FEV1) held steady on "
                   "sirolimus while it fell by about 12 ml a month on placebo."),
            cite_s("GAO2026B", "cohort of 183 patients: fat-poor angiomyolipomas responded "
                   "better; tumours regrew after treatment stopped."),
        )),
        ("The limits", "<p>Benefit lasts while the drug is taken; in MILES lung function "
         "began to fall again after sirolimus was stopped. Side effects rise with dose "
         "(grade 3-4 adverse events in 11%, 18% and 24% across the EXIST-3 arms).</p>" + ul(
            cite_s("SAX2026", "randomised, n=38: everolimus did not beat placebo on "
                   "neuropsychological improvement (87% against 75% responders)."),
            cite_s("BRA2018", "rapamycin and everolimus reach the brain poorly in mice, a "
                   "limit for brain symptoms."),
        )),
    ],
    related_links=rel("/disease/tuberous-sclerosis-complex/", "Tuberous sclerosis complex", "Tuberous sclerosis complex")
                  + rel("/gene/tsc1-tsc2/", "TSC1/TSC2") + rel("/drug/everolimus/", "Everolimus", "Everolimus")
                  + rel("/disease/lymphangioleiomyomatosis/", "LAM") + rel("/disease/renal-angiomyolipoma/", "Renal angiomyolipoma")
                  + rel("/disease/epilepsy/", "Epilepsy") + rel("/gene/rheb/", "Rheb"),
    faq_a=(
        "Tuberous sclerosis complex is caused by mutations in TSC1 or TSC2, which together "
        "form the brake on Rheb and mTORC1, so affected cells have overactive mTORC1. "
        "Rapalogs restore a brake. In phase 3 trials everolimus shrank subependymal giant "
        "cell astrocytomas (EXIST-1) and renal angiomyolipomas (EXIST-2) and reduced "
        "treatment-resistant seizures in a dose-dependent way (EXIST-3); sirolimus "
        "stabilised lung function in LAM (MILES). The effect lasts only while the drug is "
        "taken, and a small trial found no benefit over placebo on neuropsychological "
        "deficits."
    ),
)

# 17. Muscle growth
add(
    slug="mtor-muscle-growth",
    title="mTOR and Muscle Growth: Exercise, Leucine, Rapamycin | Oliver's mTOR Atlas",
    description="Exercise and leucine switch on mTORC1 in muscle, and rapamycin blocks the rise in muscle protein synthesis in people. What is shown and what is assumed.",
    h1="How does mTOR drive muscle growth?",
    tldr=(
        "Skeletal muscle grows when it builds protein faster than it breaks it down, and "
        "mTORC1 is one of the main switches for building. In rodents the Akt/mTOR pathway "
        "turns on when muscles are overloaded, and rapamycin blocks the growth. In people, "
        "rapamycin taken before a heavy resistance-exercise session prevented the usual rise "
        "in muscle protein synthesis over the next hours. Leucine reaches mTORC1 through its "
        "sensor Sestrin2. The Atlas does not show that more mTOR activity is always better, "
        "or that the short-term protein-synthesis response predicts long-term gains."
    ),
    sections=[
        ("In animals and cultured muscle", ul(
            cite_s("BOD2001", "in several rodent models, Akt/mTOR switched on during muscle "
                   "growth; rapamycin blocked growth without shrinking normal muscle."),
            cite_s("ROM2001", "IGF-1 enlarges cultured muscle fibres through Akt, via both "
                   "mTOR and GSK3."),
        )),
        ("In people", ul(
            cite_s("DRU2009", "rapamycin before resistance exercise blocked the roughly 40% "
                   "rise in muscle protein synthesis seen in controls 1 to 2 hours later. "
                   "It also blocked ERK1/2, so mTORC1 is probably only part of the "
                   "response. One session, small group."),
        ) + '<p>See the pathway link <a href="/relation/LOAD-MTORC1/">mechanical load '
         "activates mTORC1</a>.</p>"),
        ("Leucine", ul(
            cite_s("WOL2015", "Sestrin2 binds leucine and releases the GATOR2 brake, "
                   "switching mTORC1 on."),
            cite_s("SHIM2026", "a D-leucine prodrug activated mTORC1 through Sestrin2 and "
                   "preserved muscle in a rat steroid-induced wasting model (not an ageing "
                   "model)."),
        )),
        ("The tension with longevity", "<p>mTORC1 is needed to build muscle, yet turning it "
         "down is one of the best-studied ways to extend lifespan in animals. How to get "
         "one without losing the other is open: see <a href=\"/question/muscle-sparing-"
         "pulsed-mtorc1-inhibition/\">can pulsed mTORC1 inhibition spare muscle?</a></p>"
         + ul(cite_s("ANC2026", "review of drug strategies for age-related muscle loss "
                     "(sarcopenia), including the mTOR axis."))),
    ],
    related_links=rel("/process/muscle-growth/", "Muscle growth", "Muscle growth")
                  + rel("/intervention/resistance-exercise-mechanical-load/", "Resistance exercise")
                  + rel("/nutrient/leucine/", "Leucine") + rel("/gene/sestrin2/", "Sestrin2")
                  + rel("/process/protein-synthesis/", "Protein synthesis") + rel("/complex/mtorc1/", "mTORC1"),
    faq_a=(
        "mTORC1 drives muscle protein synthesis. In rodents, the Akt/mTOR pathway is "
        "activated during muscle hypertrophy and rapamycin blocks growth. In humans, "
        "rapamycin taken before resistance exercise blocked the rise in muscle protein "
        "synthesis over the following hours, although ERK signalling is probably also "
        "involved. Leucine activates mTORC1 through the sensor Sestrin2. These results show "
        "that mTORC1 is needed for the response, not that more mTOR activity always gives "
        "more muscle."
    ),
)

# 18. Immune system
add(
    slug="rapamycin-immune-system",
    title="Does Rapamycin Suppress or Boost the Immune System? | Oliver's mTOR Atlas",
    description="Sirolimus suppresses immunity at transplant doses; low-dose rapalogs improved vaccine responses in older adults. The trials, and the phase 3 that missed.",
    h1="Does rapamycin suppress or boost the immune system?",
    tldr=(
        "Both, depending on dose, schedule and which immune cells you look at. At the blood "
        "levels used after organ transplantation, sirolimus prevents rejection. In mice, "
        "rapamycin given during an infection increased the number and quality of memory "
        "CD8 T cells. In older adults, low doses of the rapalog everolimus improved the "
        "antibody response to a flu vaccine, and a low-dose combination reduced "
        "self-reported infections over a year. A larger phase 3 trial of a related drug "
        "alone, RTB101, found no difference on its main endpoint, so a clinical immune "
        "benefit in older people is not confirmed."
    ),
    sections=[
        ("Why one drug can do both", "<p>mTOR helps decide what a T cell becomes, so "
         "partial inhibition shifts the balance between cell types rather than simply "
         "turning immunity down.</p>" + ul(
            cite_s("DEL2009", "T cells lacking mTOR fail to become effector cells and turn "
                   "into regulatory T cells instead."),
            cite_s("DEL2011", "mTORC1 and mTORC2 program different helper T-cell lineages."),
            cite_s("ARA2009", "in mice, rapamycin enhanced memory CD8 T-cell responses."),
            cite_s("RAO2010", "the strength and duration of mTOR signalling steer CD8 T cells "
                   "toward effector or memory fate."),
        )),
        ("The human trials", ul(
            cite_s("KAH2000", "phase 3, n=719 kidney transplant patients: sirolimus reduced "
                   "acute rejection, its original clinical use."),
            cite_s("MAN2014", "older volunteers on low-dose everolimus had about a 20% "
                   "higher antibody response to a flu vaccine (a lab marker, not fewer "
                   "infections)."),
            cite_s("MAN2018", "phase 2a, n=264: a low-dose combination of BEZ235 and "
                   "everolimus for 6 weeks, fewer self-reported infections over a year."),
            cite_s("MAN2021", "phase 3, n=1,024: RTB101 alone showed no difference in "
                   "respiratory illness (26% against 25%)."),
        )),
        ("What it means", "<p>The direction of the immune effect depends on dose and "
         "timing, and the human evidence for a benefit rests on lab markers and one "
         "phase 2a trial. The open question is set out at <a href=\"/question/low-dose-mtor-"
         "inhibition-rejuvenates-the-aging-immune-system-without-net-immunosuppression/\">is "
         "there a low-dose mTOR schedule whose immune effects come out favourable?</a> For "
         'side effects and dosing see <a href="/answers/rapamycin-side-effects/">rapamycin '
         'side effects</a> and <a href="/answers/rapamycin-dosing-longevity/">rapamycin '
         "dosing</a>.</p>"),
    ],
    related_links=rel("/outcome/immune-function/", "Immune function", "Immune function")
                  + rel("/drug/rapamycin/", "Rapamycin") + rel("/drug/everolimus/", "Everolimus")
                  + rel("/process/t-cell-differentiation/", "T cell differentiation")
                  + rel("/complex/mtorc1/", "mTORC1") + rel("/complex/mtorc2/", "mTORC2"),
    faq_a=(
        "Rapamycin can do both. At transplant doses sirolimus is an immunosuppressant that "
        "prevents organ rejection. Because mTOR also steers T-cell fate, partial inhibition "
        "can enhance memory T cells in mice. In older adults, low-dose everolimus improved "
        "flu-vaccine antibody responses by about 20%, and a low-dose combination reduced "
        "self-reported infections in a phase 2a trial, but a phase 3 trial of RTB101 alone "
        "found no difference in respiratory illness. A clinical immune benefit in older "
        "people is therefore not confirmed."
    ),
)

# 19. Glucose intolerance
add(
    slug="rapamycin-glucose-intolerance",
    title="Why Does Rapamycin Cause Glucose Intolerance? mTORC2 | Oliver's mTOR Atlas",
    description="Chronic rapamycin can block mTORC2 assembly. In mice, losing liver mTORC2 caused glucose intolerance, while lower mTORC1 extended female lifespan.",
    h1="Why does rapamycin cause glucose intolerance?",
    tldr=(
        "Rapamycin is used as an mTORC1 inhibitor, but with prolonged exposure it can also "
        "stop new mTORC2 complexes from forming in some cell types. mTORC2 helps fully "
        "activate Akt, which the liver needs to respond to insulin. In mice, chronic "
        "rapamycin made the liver keep producing glucose; deleting mTORC2 in the liver alone "
        "reproduced this, while lowering mTORC1 genetically did not, and extended lifespan "
        "in females. That separation is the rationale for mTORC1-selective drugs and "
        "intermittent dosing, which are still being tested."
    ),
    sections=[
        ("The mechanism", ul(
            cite_s("SAR2005", "mTORC2 phosphorylates Akt on Ser473, needed for full "
                   "activity."),
            cite_s("SAR2006", "prolonged rapamycin prevents new mTORC2 from assembling in "
                   "susceptible cell types, so Akt signalling falls over time."),
            cite_s("LAM2012", "chronic rapamycin (about 2 mg/kg a day) made mice glucose "
                   "intolerant through the liver; liver Rictor deletion reproduced it, "
                   "while mice with about 50% less liver mTORC1 signalling kept normal "
                   "glucose tolerance and lived 14.4% longer (females only)."),
        )),
        ("Feedback works in the other direction too", "<p>Overactive mTORC1 also causes "
         "insulin resistance, through S6K1 shutting down the insulin-receptor adaptor IRS-1. "
         "So mTORC1 inhibition can improve insulin signalling while mTORC2 loss worsens "
         "it; the net effect depends on dose, duration and tissue.</p>" + ul(
            cite_s("HAR2004", "persistent mTORC1/S6K1 activity suppresses IRS proteins."),
            cite_s("SHA2004", "persistent Rheb/mTOR/S6K activity depletes IRS1 and IRS2 and "
                   "makes cells insulin resistant."),
        )),
        ("In people", ul(
            cite_s("SCH2025", "first-in-human trial of the mTORC1-selective bi-steric "
                   "RMC-5552 in advanced cancer: hyperglycaemia in 4%, not dose-limiting, "
                   "with no comparator arm."),
        ) + "<p>Whether mTORC1-selective drugs or intermittent schedules keep the lifespan "
         "effect without the metabolic cost has not been tested in humans: see <a "
         'href="/question/mtorc1-selective-mtorc2-sparing-dosing-captures-longevity-without-'
         'insulin-resistance/">the open question</a> and <a href="/answers/rapamycin-side-'
         'effects/">rapamycin side effects</a>.</p>'),
    ],
    related_links=rel("/complex/mtorc2/", "mTORC2", "mTORC2") + rel("/gene/rictor/", "Rictor")
                  + rel("/outcome/insulin-resistance/", "Insulin resistance")
                  + rel("/drug/rapamycin/", "Rapamycin") + rel("/gene/akt-pkb/", "Akt/PKB")
                  + rel("/drug/bi-steric-mtorc1-selective-inhibitors/", "Bi-steric mTORC1-selective inhibitors"),
    faq_a=(
        "Prolonged rapamycin can prevent assembly of new mTORC2 complexes, reducing Akt "
        "Ser473 phosphorylation and hepatic insulin signalling. In mice, chronic rapamycin "
        "caused glucose intolerance by keeping liver glucose output high; deleting the "
        "mTORC2 component Rictor in liver reproduced it, while genetically lowering mTORC1 "
        "did not and extended female lifespan by 14.4%. This motivates mTORC1-selective "
        "inhibitors and intermittent dosing, which have not yet been tested for this in "
        "humans."
    ),
)

# 20. Protein synthesis
add(
    slug="mtorc1-protein-synthesis",
    title="How Does mTORC1 Control Protein Synthesis? S6K1, 4E-BP1 | Oliver's mTOR Atlas",
    description="mTORC1 speeds up translation by releasing eIF4E from 4E-BP1 and activating S6K1. Which mRNAs respond most, and why rapamycin misses part of it.",
    h1="How does mTORC1 control protein synthesis?",
    tldr=(
        "mTORC1 turns up protein synthesis mainly through two direct targets. It "
        "phosphorylates 4E-BP1, which then lets go of eIF4E, the protein that binds the cap "
        "at the start of an mRNA and helps recruit the ribosome. And it activates the kinase "
        "S6K1, which phosphorylates several parts of the translation machinery. The "
        "strongest effect falls on a particular class of messages, the 5'TOP mRNAs that "
        "mostly encode ribosomal proteins, so a cell with active mTORC1 builds more of its "
        "own protein-making machinery. Rapamycin blocks S6K1 strongly but 4E-BP1 only "
        "partly, so part of this control resists rapamycin."
    ),
    sections=[
        ("Two arms", ul(
            cite_s("BRU1997", "mTOR phosphorylates 4E-BP1 (PHAS-I), releasing eIF4E."),
            cite_s("GIN1999", "4E-BP1 is phosphorylated in an ordered, two-step way before it "
                   "lets go of eIF4E."),
            cite_s("KIM2002", "Raptor is the scaffold that lets mTOR find its substrates."),
            cite_s("SCH2003", "a short motif (TOS) in S6K1 and 4E-BP1 binds raptor."),
            cite_s("HOL2005", "mTOR and S6K1 assemble the translation preinitiation complex "
                   "on eIF3."),
            cite_s("FIN2002", "mTOR controls mammalian cell size through S6K1 and "
                   "4E-BP1/eIF4E."),
        )),
        ("Which messages respond most", ul(
            cite_s("THO2012", "ribosome profiling with Torin1: control of TOP mRNAs runs "
                   "largely through the 4E-BPs."),
            cite_s("RUV2005", "mice whose ribosomal protein S6 cannot be phosphorylated still "
                   "control TOP mRNAs normally."),
            cite_s("HSI2012", "in prostate cancer, oncogenic mTOR selectively translates "
                   "pro-invasion mRNAs."),
            cite_s("WAN2026", "in flies, a fat-body protein links mTORC1 to TOP mRNA "
                   "translation and lifespan; this output is barely touched by rapamycin."),
        )),
        ("The part rapamycin misses", ul(
            cite_s("THO2009", "Torin1 blocked cap-dependent translation that rapamycin left "
                   "running, partly through 4E-BP1."),
            cite_s("FEL2009", "PP242 and PP30 shut down cap-dependent translation that "
                   "rapamycin misses."),
        ) + '<p>See <a href="/answers/rapamycin-vs-atp-competitive-mtor-inhibitors/">rapamycin '
         "vs ATP-competitive inhibitors</a>.</p>"),
        ("Beyond growth", ul(
            cite_s("SEL2009", "deleting S6K1 extended median lifespan by 19% in female mice; "
                   "not significant in males."),
        )),
    ],
    related_links=rel("/process/protein-synthesis/", "Protein synthesis", "Protein synthesis")
                  + rel("/gene/s6k1/", "S6K1", "S6K1") + rel("/gene/4e-bp1/", "4E-BP1", "4E-BP1")
                  + rel("/gene/eif4e/", "eIF4E") + rel("/gene/raptor/", "Raptor")
                  + rel("/process/ribosome-biogenesis/", "Ribosome biogenesis") + rel("/complex/mtorc1/", "mTORC1"),
    faq_a=(
        "mTORC1 controls protein synthesis mainly by phosphorylating 4E-BP1, which releases "
        "the cap-binding protein eIF4E so translation can start, and by activating S6K1, "
        "which acts on the translation machinery. The most sensitive messages are the 5'TOP "
        "mRNAs encoding ribosomal proteins, controlled largely through the 4E-BPs. "
        "Rapamycin inhibits S6K1 strongly but 4E-BP1 only partially, so ATP-competitive "
        "inhibitors such as Torin1 block translation more completely."
    ),
)

print("Loaded {} answer page definitions".format(len(PAGES)))


# ===========================================================================
# GLOSSARY -- len(GLOSSARY) terms (30 since 12. 12. 2026), DefinedTermSet schema, linked to real Atlas entity
# pages wherever one exists (verified against the live repo's directory
# listing on 2026-08-22 -- never link a slug that wasn't confirmed to exist).
# ===========================================================================

GLOSSARY = [
    ("mTOR", "/gene/mtor/", "mTOR",
     "Mechanistic target of rapamycin. A serine/threonine kinase that acts as a cell's "
     "central growth-vs-conservation switch, integrating nutrient availability, growth "
     "factor signals, and energy status. Forms two distinct complexes, mTORC1 and mTORC2."),
    ("mTORC1", "/complex/mtorc1/", "mTORC1",
     "mTOR Complex 1. Regulates protein synthesis, autophagy, and cell growth in response "
     "to nutrients and growth factors. Rapamycin acts on this complex directly, but "
     "it blocks some of its outputs (S6K1) much more fully than others (4E-BP1)."),
    ("mTORC2", "/complex/mtorc2/", "mTORC2",
     "mTOR Complex 2. Phosphorylates Akt/PKB and affects cell survival and glucose "
     "metabolism. Not directly blocked by rapamycin – only reached indirectly, with "
     "chronic dosing, which is the likely source of rapamycin's insulin-resistance "
     "side effect."),
    ("Rapamycin (Sirolimus)", "/drug/rapamycin/", "Rapamycin",
     "The founding mTOR inhibitor, first isolated in 1975 from a soil bacterium on Rapa "
     "Nui (Easter Island). Binds the protein FKBP12 and allosterically blocks mTORC1. "
     "Among the most consistently reported lifespan-extending drugs in laboratory "
     "animals, mostly mice; no lifespan benefit has been shown in people."),
    ("Rapalog", "/answers/mtor-inhibitors-list/", None,
     "Any chemical analog of rapamycin engineered from the same core structure – "
     "everolimus, temsirolimus, and ridaforolimus are the main examples. All share "
     "rapamycin's FKBP12-dependent, mTORC1-selective mechanism."),
    ("Everolimus", "/drug/everolimus/", "Everolimus",
     "A semi-synthetic rapalog with better oral bioavailability and a shorter half-life "
     "than rapamycin itself. Used clinically in oncology (breast cancer, pancreatic "
     "neuroendocrine tumors, kidney cancer), for tuberous sclerosis complex, and to "
     "prevent organ-transplant rejection (as Zortress)."),
    ("Metformin", "/drug/metformin/", "Metformin",
     "A widely used antidiabetic drug that activates AMPK and inhibits mTORC1 indirectly "
     "— though part of its action bypasses AMPK entirely. Frequently proposed as a "
     "geroprotector candidate alongside rapamycin, with a weaker evidence base in "
     "this Atlas."),
    ("Resveratrol", "/drug/resveratrol/", "Resveratrol",
     "A plant polyphenol popularized as a sirtuin activator and \"calorie-restriction "
     "mimetic.\" Failed to extend lifespan in the Interventions Testing Program's mouse "
     "studies and showed no metabolic benefit in a human RCT."),
    ("Autophagy", "/process/autophagy/", "Autophagy",
     "The cell's internal recycling process – breaking down and reusing damaged proteins "
     "and organelles. Suppressed by active mTORC1 and switched on when mTORC1 is "
     "inhibited. Widely proposed, but not proven, as the mechanism behind rapamycin's "
     "lifespan benefit."),
    ("Cellular senescence", "/process/cellular-senescence/", "Cellular senescence",
     "A state in which a cell permanently stops dividing but stays alive, secreting "
     "inflammatory signals (the SASP). Senescent cells accumulate with age and drive "
     "age-related disease; mTOR both promotes the senescent state and powers its "
     "inflammatory secretions."),
    ("TSC1/TSC2", "/gene/tsc1-tsc2/", None,
     "A protein complex (TSC1, TSC2 and TBC1D7) that acts as the principal brake on mTORC1, integrating "
     "signals about cellular stress and growth-factor availability. Loss-of-function "
     "mutations in either gene cause tuberous sclerosis complex."),
    ("Tuberous sclerosis complex", "/disease/tuberous-sclerosis-complex/", "Tuberous sclerosis complex",
     "A genetic disorder caused by TSC1/TSC2 mutations that leaves mTORC1 active "
     "without its growth-factor brake (nutrients still gate it), causing benign tumors in the brain, kidney, and elsewhere. The "
     "clearest human proof-of-concept that mTOR hyperactivation alone can drive tumor "
     "growth – and that mTOR inhibitors (everolimus) can treat it directly."),
    ("AMPK", "/gene/ampk/", None,
     "AMP-activated protein kinase – a cellular energy sensor that activates when ATP "
     "runs low. Inhibits mTORC1 upstream, making it mTOR's functional opposite in the "
     "growth-vs-conservation decision. The main (though not sole) route by which "
     "metformin affects mTORC1."),
    ("Akt/PKB", "/gene/akt-pkb/", None,
     "A kinase downstream of growth-factor signaling (via PI3K) that activates mTORC1 and "
     "is itself phosphorylated by mTORC2 – placing it at a hinge point between the "
     "pathway's two complexes."),
    ("4E-BP1", "/gene/4e-bp1/", None,
     "A direct mTORC1 substrate that, when phosphorylated, releases the translation "
     "initiation factor eIF4E to start protein synthesis. Notable as one of the mTORC1 "
     "substrates rapamycin blocks incompletely – a gap that motivated newer, more potent "
     "ATP-competitive and bi-steric mTOR inhibitors."),
    ("S6K1", "/gene/s6k1/", None,
     "p70 S6 kinase – one of the first mTORC1 substrates identified, back when the "
     "pathway itself was still unnamed. Promotes protein synthesis and cell growth "
     "downstream of active mTORC1."),
    ("Raptor", "/gene/raptor/", None,
     "Regulatory-associated protein of mTOR – the defining scaffold subunit of mTORC1, "
     "which presents substrates such as S6K1 and 4E-BP1 to the kinase. In mTORC1 the "
     "FRB site where FKBP12-rapamycin docks stays exposed, so this is the complex "
     "rapamycin blocks directly."),
    ("Rictor", "/gene/rictor/", None,
     "Rapamycin-insensitive companion of mTOR – the defining scaffold subunit of mTORC2, "
     "and the reason mTORC2 isn't directly blocked by rapamycin the way mTORC1 is."),
    ("Rheb", "/gene/rheb/", None,
     "A small GTPase that directly activates mTORC1 once TSC1/TSC2's inhibitory "
     "brake is released – the step the growth-factor inputs converge on. "
     "Which membrane the activating pool sits on is not settled; the Atlas "
     "records that as an open question rather than asserting the lysosome."),
    ("Rag GTPases", "/gene/rag-gtpases/", None,
     "A family of GTPases that recruit mTORC1 to the lysosomal surface in response to "
     "amino acid availability – the mechanism by which mTORC1 senses nutrients, "
     "independent of growth-factor signaling through Rheb."),
    ("TFEB", "/gene/tfeb/", None,
     "A transcription factor that drives expression of autophagy and lysosomal genes. "
     "Normally kept inactive by mTORC1-dependent phosphorylation; when mTORC1 is "
     "inhibited, TFEB moves to the nucleus and switches on the cell's recycling program."),
    ("Lysosome", "/organelle/lysosome/", None,
     "The cell's main digestive/recycling organelle, and the physical platform where "
     "mTORC1 is activated (via the Rag GTPases and Ragulator complex) and where "
     "autophagy's breakdown products are processed."),
    ("Caloric restriction", "/intervention/caloric-restriction/", None,
     "Sustained reduction in calorie intake without malnutrition – the original, "
     "best-replicated lifespan-extending intervention across species, and one that "
     "lowers mTORC1 activity through multiple converging nutrient- and energy-sensing "
     "pathways."),
    ("Insulin resistance", "/outcome/insulin-resistance/", None,
     "A reduced cellular response to insulin. Relevant to mTOR biology as rapamycin's "
     "best-documented metabolic side effect, linked mainly to chronic suppression of "
     "mTORC2 in mice (LAM2012); how much of the effect in people comes from mTORC2 "
     "loss and how much from other routes has not been separated."),
    ("Ragulator", "/complex/ragulator/", None,
     "A five-protein complex (LAMTOR1-5) anchored in the lysosome membrane that holds "
     "the Rag GTPases in place, so that mTORC1 can be pulled to the lysosome when "
     "amino acids are present."),
    ("GATOR1 / GATOR2", "/complex/gator1/", None,
     "Two complexes that sit upstream of the Rag GTPases. GATOR1 switches the Rags "
     "off (it is a GAP for RagA/B); GATOR2 restrains GATOR1. Amino-acid sensors such "
     "as Sestrin2 (leucine) and CASTOR1 (arginine) act by letting go of GATOR2 when "
     "their amino acid binds."),
    ("GAP (GTPase-activating protein)", None, None,
     "A protein that speeds up the switching-off of a small GTPase by helping it cut "
     "its bound GTP to GDP. TSC2 is the GAP for Rheb and GATOR1 the GAP for RagA/B, "
     "which is why losing either one leaves mTORC1 switched on."),
    ("Autophagic flux", "/process/autophagy/", None,
     "The rate at which material actually passes through autophagy, from capture to "
     "breakdown in the lysosome. A snapshot of autophagy markers (for example LC3-II) "
     "can rise because autophagy speeds up or because breakdown is blocked, so flux "
     "has to be measured, for instance with and without a lysosome inhibitor."),
    ("Akt Ser473", "/gene/akt-pkb/", None,
     "The site on Akt phosphorylated by mTORC2. Its phosphorylation is the usual "
     "read-out of mTORC2 activity, for example when asking whether long rapamycin "
     "treatment has started to block mTORC2."),
    ("Evidence code (S/H/A/M/R)", None, None,
     "This Atlas's label for WHICH SYSTEM a finding was established in \u2014 never a "
     "mark for how good the work is: S = synthesis of human data, H = human study, "
     "A = animal model, M = molecular (cells, biochemistry, structure), R = review. "
     "Every study and claim carries one, visible as a badge next to its citation. "
     "Two outlined markers sit beside these: PP, a preprint not yet peer-reviewed, "
     "and RT, a registered trial with no results yet. They say how complete the "
     "record is, not which system a finding comes from. "
     "Until September 2026 these codes ran A\u2013D; they were renamed because a "
     "lettered ladder reads as a school grade whatever the caption says."),
]


def gloss_anchor(term):
    """Stabilni kotva hesla: 'Rag GTPases' -> 'rag-gtpases'."""
    a = re.sub(r"\(.*?\)", "", term.lower())
    return re.sub(r"[^a-z0-9]+", "-", a).strip("-")


def glossary_page():
    dts = []
    for term, url, count, definition in GLOSSARY:
        entry = {"@type": "DefinedTerm", "name": term,
                 "description": re.sub(r'\s+', ' ', definition).strip()}
        if url:
            entry["url"] = "https://mtor-atlas.org" + url
        dts.append(entry)
    ld = {
        "@context": "https://schema.org", "@type": "DefinedTermSet",
        "name": "Oliver's mTOR Atlas – Glossary",
        "description": f"{len(GLOSSARY)} core terms for understanding mTOR biology, from the complexes "
                        "themselves to the genes, drugs, and processes around them.",
        "url": "https://mtor-atlas.org/glossary/",
        "hasDefinedTerm": dts,
    }
    bc = breadcrumb_jsonld_flat("Glossary", "https://mtor-atlas.org/glossary/")

    dl = ['<dl class="gloss">']
    for term, url, count, definition in GLOSSARY:
        name_html = ('<a href="{}">{}</a>'.format(url, esc(term)) if url else esc(term))
        count_html = (' <span class="cnt">({} studies in the Atlas)</span>'.format(N(count))
                      if count else "")
        # Kotva u kazdeho hesla (12. 12. 2026): lekce a beginner texty mohou
        # odkazovat primo na pojem (/glossary/#rag-gtpases), ne jen na stranku.
        dl.append('<dt id="{}">{}{}</dt><dd>{}</dd>'.format(gloss_anchor(term), name_html, count_html, definition))
    dl.append("</dl>")

    body_html = (
        f'<p class="summary">{len(GLOSSARY)} core terms for understanding mTOR biology – from the two '
        "mTOR complexes themselves down to the individual genes, drugs, and processes "
        "that make up the pathway. Each term links to its full evidence page in the "
        "Atlas where one exists.</p>" + "".join(dl)
    )
    head = HEAD_TMPL.format(
        title=esc("Glossary of mTOR Terms | Oliver's mTOR Atlas"),
        description=esc(f"{len(GLOSSARY)} core mTOR-pathway terms, plain-language definitions, linked to "
                         "the full evidence-graded Atlas entry for each."),
        canonical="https://mtor-atlas.org/glossary/",
        jsonld="\n".join([
            '<script type="application/ld+json">\n' + json.dumps(ld, ensure_ascii=False, indent=1) + '\n</script>',
            bc,
        ]),
        style=STYLE, type_css_v=TYPE_CSS_VERSION, theme_fouc=THEME_FOUC_SCRIPT,
    )
    out = [head, "<body>\n" + topbar_html("ask") + '\n<div class="wrap">']
    out.append('<nav class="crumb"><a href="https://mtor-atlas.org/">Oliver\'s mTOR Atlas</a> '
               '· Glossary</nav>')
    out.append("<h1>Glossary of mTOR terms</h1>")
    out.append(body_html)
    out.append('<p><a class="cta" href="https://mtor-atlas.org/">Open in the Atlas explorer</a></p>')
    out.append(
        static_footer_html(SITE, BUILD_TIMESTAMP)
    )
    out.append("</div>\n</body>\n</html>\n")
    return "\n".join(out)


def breadcrumb_jsonld_flat(name, url):
    return """<script type="application/ld+json">
{{
 "@context": "https://schema.org",
 "@type": "BreadcrumbList",
 "itemListElement": [
  {{"@type": "ListItem", "position": 1, "name": "Oliver's mTOR Atlas", "item": "https://mtor-atlas.org/"}},
  {{"@type": "ListItem", "position": 2, "name": {name}}}
 ]
}}
</script>""".format(name=jstr(name))


# ===========================================================================
# /answers/ HUB PAGE -- avoids orphan pages (linked from footer + glossary +
# each other, but each answer page also needs an index that links back to
# ALL 10, matching the site's existing pattern of /browse/ as a rozcestník).
# ===========================================================================

def hub_page():
    ld = {
        "@context": "https://schema.org", "@type": "CollectionPage",
        "name": "Answers", "url": "https://mtor-atlas.org/answers/",
        "description": "Direct answers to the most common questions about mTOR, rapamycin, "
                        "and longevity, each graded by the evidence behind it.",
    }
    bc = breadcrumb_jsonld_flat("Answers", "https://mtor-atlas.org/answers/")
    items = "".join(
        '<p style="margin:0 0 10px"><a href="/answers/{slug}/"><strong>{h1}</strong></a><br>'
        '<span style="color:var(--soft);font-size:14px">{desc}</span></p>'.format(
            slug=p["slug"], h1=esc(p["h1"]), desc=esc(p["description"]))
        for p in PAGES
    )
    body_html = (
        '<p class="summary">{} direct answers to the questions people most often ask '
        "about mTOR, rapamycin, longevity and how the pathway works – each labelled".format(len(PAGES)) + " with the same evidence "
        "codes used throughout the Atlas, and each linking back to the primary studies "
        "behind it.</p><h2 id=\"all-answers\">All {} answers</h2>".format(len(PAGES)) + items +
        '<h2>Also see</h2><p><a href="/glossary/">Glossary of mTOR terms</a> · '
        '<a href="/browse/">Browse all studies and topics</a></p>'
    )
    head = HEAD_TMPL.format(
        title=esc("Answers | Oliver's mTOR Atlas"),
        description=esc("Direct, evidence-graded answers to the most common questions "
                         "about mTOR, rapamycin, and longevity."),
        canonical="https://mtor-atlas.org/answers/",
        jsonld="\n".join([
            '<script type="application/ld+json">\n' + json.dumps(ld, ensure_ascii=False, indent=1) + '\n</script>',
            bc,
        ]),
        style=STYLE, type_css_v=TYPE_CSS_VERSION, theme_fouc=THEME_FOUC_SCRIPT,
    )
    out = [head, "<body>\n" + topbar_html("ask") + '\n<div class="wrap">']
    out.append('<nav class="crumb"><a href="https://mtor-atlas.org/">Oliver\'s mTOR Atlas</a> '
               '· Answers</nav>')
    out.append("<h1>Answers</h1>")
    out.append(body_html)
    out.append('<p><a class="cta" href="https://mtor-atlas.org/">Open in the Atlas explorer</a></p>')
    out.append(
        static_footer_html(SITE, BUILD_TIMESTAMP)
    )
    out.append("</div>\n</body>\n</html>\n")
    return "\n".join(out)


def sitemap_answers_xml():
    urls = ["https://mtor-atlas.org/answers/", "https://mtor-atlas.org/glossary/"]
    urls += ["https://mtor-atlas.org/answers/{}/".format(p["slug"]) for p in PAGES]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        lines.append('  <url><loc>{}</loc><changefreq>monthly</changefreq>'
                     '<priority>0.7</priority></url>'.format(u))
    lines.append('</urlset>')
    lines.append('')
    return "\n".join(lines)


def write(rel_path, content):
    fp = os.path.join(OUT, rel_path)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with open(fp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    # independent fresh read-back verification
    with open(fp, encoding="utf-8") as f:
        check = f.read()
    assert check == content, "write/readback mismatch for " + fp
    return len(content)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    # 2026-12-08: 10 -> 20 (deset novych odpovedi o mechanismech drahy).
    assert len(PAGES) == 20, "expected exactly 20 answer pages, got {}".format(len(PAGES))
    assert len(GLOSSARY) == 30, "expected exactly 30 glossary terms, got {}".format(len(GLOSSARY))

    total = 0
    for p in PAGES:
        html_out = page(p["slug"], p["title"], p["description"], p["h1"], p["tldr"],
                        p["sections"], p["related_links"], p["faq_q"], p["faq_a"])
        n = write("answers/{}/index.html".format(p["slug"]), html_out)
        total += n
        print("wrote answers/{}/index.html  ({} bytes)".format(p["slug"], n))

    n = write("answers/index.html", hub_page())
    total += n
    print("wrote answers/index.html  ({} bytes)".format(n))

    n = write("glossary/index.html", glossary_page())
    total += n
    print("wrote glossary/index.html  ({} bytes)".format(n))

    n = write("sitemap-answers.xml", sitemap_answers_xml())
    total += n
    print("wrote sitemap-answers.xml  ({} bytes)".format(n))

    print()
    print("Done. {} files, {} bytes total.".format(len(PAGES) + 3, total))
