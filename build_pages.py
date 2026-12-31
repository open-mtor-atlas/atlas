#!/usr/bin/env python3
"""
build_pages.py -- Fáze 6, krok B: statické pre-renderování.

PROČ TOHLE EXISTUJE
-------------------
Celý Atlas žije v jednom index.html jako JSON uvnitř <script>. Googlebot
JavaScript vyrenderuje, ale GPTBot, PerplexityBot, ClaudeBot ani Common Crawl
zpravidla ne -- po odstranění skriptů zbývá ve stránce ~18 000 znaků navigace a
žádná studie. Pro AI vyhledávače je Atlas dnes prázdný.

Tenhle skript z týchž dat vyrobí statické stránky, kde je text PŘÍMO V HTML.
SPA zůstává nedotčená; nové stránky jsou vstupní body, které na ni odkazují.

    py build_pages.py            # vygeneruje
    py build_pages.py --clean    # smaže dřív vygenerované a vygeneruje znovu
    py build_pages.py --dry-run  # jen spočítá, nic nezapíše

VSTUP   atlas_data/studies_baked.json, atlas_data/entities_baked.json
VÝSTUP  study/<SID>/index.html            (jedna na studii)
        <typ>/<slug>/index.html           (entity s >=3 studiemi)
        sitemap.xml + sitemap-*.xml
        robots.txt

URL JSOU NEMĚNNÉ. Jakmile je adresa venku a někdo na ni odkáže, přejmenovat ji
znamená rozbít odkaz -- což je přesně to, čemu má fáze 6 zabránit. Slug se
odvozuje z Entity_Name; když se entita v Airtable přejmenuje, PŘIDEJ starý slug
do LEGACY_SLUGS níž, nikdy negeneruj jinou adresu potichu.
"""

# A13 (audit 2026-10-07): conf u otázek je kurátorský odhad, ne pravděpodobnost.
CONF_TIP = ("The curator's judgement of how likely this hypothesis is to hold, given the studies in the Atlas. Set by hand, not computed from data, and not a calibrated probability.")
import os, sys, json, re, html, shutil, unicodedata, datetime, hashlib, io
from zoneinfo import ZoneInfo

from chrome_shared import (FOOTER_LINKS, static_footer_html,
                            spa_footer_link_html, assert_crumb_matches_ld,
                            entity_explain_for, ENTITY_NAME_TO_NODE_ID,
                            LEVEL_SWITCH_CSS, level_switch_html,
                            MODE_TOGGLE_CSS, mode_toggle_html, THEME_FOUC_SCRIPT,
                            TIER_LABEL, TIER_REVIEW, TIER_NOTE,
                            tier_bits, tier_badge, tier_badge_by_bits, tier_css)

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "atlas_data")
SITE = "https://mtor-atlas.org"

def _type_css_version():
    """Hash assets/type.css at build time and use it as the cache-busting
    ?v= for every generated static page's <link>. Unlike index.html (hand-
    maintained, needs stamp_type_version.py), static pages are regenerated
    from this template on every build, so there is nothing to stamp
    separately -- the hash is always current by construction."""
    try:
        with io.open(os.path.join(HERE, "assets", "type.css"), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:12]
    except OSError:
        return "missing"


TYPE_CSS_VERSION = _type_css_version()

# Prague-time timestamp for the static footer's "last updated" line --
# computed once per build run. Matches the SPA homepage's own footer, which
# converts ATLAS_UPDATED (UTC) to Europe/Prague via Intl.DateTimeFormat at
# view time (see index.html's #lastUpdated script) -- static pages have no
# such live JS conversion, so the same "YYYY-MM-DD HH:MM Prague time" text
# is baked in directly at build time instead, using the real wall-clock
# time in Prague (DST-aware) rather than a fixed UTC offset.
BUILD_TIMESTAMP = datetime.datetime.now(ZoneInfo("Europe/Prague")).strftime("%Y-%m-%d %H:%M") + " Prague time"

DRY = "--dry-run" in sys.argv
CLEAN = "--clean" in sys.argv

PAGE_THRESHOLD = 3          # quality gate z plánu fáze 6
GENERATED_MARKER = "<!-- generated-by-build-pages -->"

def _read_citation_version():
    """Single source of truth for the dataset's formal version: CITATION.cff's
    own `version:` field, bumped by hand whenever a new Zenodo release is cut.
    Read here instead of hardcoding the same string separately in DATASET_REF
    and in index.html's own JSON-LD block -- exactly the kind of two-copies
    drift this project has been bitten by before. No PyYAML dependency: the
    `version:` line in CITATION.cff is a single simple scalar, so a narrow
    regex is enough. Returns "unknown" (never invents a number) if the file
    or field is missing -- a bake still succeeds either way."""
    try:
        text = open(os.path.join(HERE, "CITATION.cff"), encoding="utf-8").read()
    except OSError:
        return "unknown"
    m = re.search(r'^version:\s*"?([^"\n]+?)"?\s*$', text, re.M)
    return m.group(1) if m else "unknown"


# Stav verze datasetu (release_status.py, 17. 10. 2026): je zivy obsah shodny
# s posledni archivovanou release, nebo uz je za ni?
sys.path.insert(0, HERE)
import release_status as _rs
_RELEASE = _rs.load_status()


# --- SEO P0 Ukol 3 (2026-09-02): data exports -- DATASET_REF.distribution ---


def _load_export_distribution():
    """DataDownload entries for the live CSV/JSON exports in data/exports/,
    read from that directory's own manifest.json (written by
    tools/seo/build_data_exports.py, which must run before this module --
    same ordering convention as build_academy.py before build_pages.py).
    Returns [] (never fails the build) if the exports haven't been
    generated yet -- the Zenodo entry in DATASET_REF stays the one
    unconditional distribution. Reading contentUrl/contentSize/sha256 from
    the manifest instead of hand-listing file names here means this list
    can never silently drift from what's actually on disk."""
    p = os.path.join(HERE, "data", "exports", "manifest.json")
    if not os.path.exists(p):
        return []
    try:
        manifest = json.load(open(p, encoding="utf-8"))
    except Exception:
        return []
    out = []
    for m in manifest:
        out.append({
            "@type": "DataDownload",
            "name": m["name"],
            "encodingFormat": m["encodingFormat"],
            "contentUrl": m["contentUrl"],
            "contentSize": str(m["contentSize"]),
        })
    return out



# Google Rich Results validuje i VNOŘENÉ Dataset uzly (isPartOf). Holý stub
# {name, url} = "chybí pole description / creator / license" v Search Console.
# Musí sedět s hlavním Dataset blokem v index.html -- both read the SAME
# version (CITATION.cff, via _read_citation_version()) and are re-stamped
# with the same dateModified at build time; patch_dataset_meta() below is
# what pushes these two values into index.html's separate hand-written block.
DATASET_REF = {
    "@type": "Dataset",
    "name": "Oliver's mTOR Atlas",
    "url": SITE + "/",
    "description": (
        "A curated, evidence-graded database of mTOR pathway research in which every "
        "claim carries its source, the conditions it was measured under, and the point "
        "where its validity ends. Over 500 studies, mostly peer-reviewed, each labelled "
        "by the kind of study behind it (S = synthesis of human data, H = human study, "
        "A = animal model, M = molecular/in-vitro, R = review), linked to a knowledge "
        "graph of genes, diseases and interventions, plus named knowledge gaps and "
        "testable hypotheses \u2014 what the literature has tested and failed to show, and "
        "what it has not tested at all."
    ),
    "identifier": "https://doi.org/10.5281/zenodo.22059963",
    "sameAs": [
        "https://doi.org/10.5281/zenodo.22059963",
        "https://bio.tools/olivers_mtor_atlas",
        "https://fairsharing.org/8905",
        "https://doi.org/10.25504/FAIRsharing.691885",
        "https://ngdc.cncb.ac.cn/databasecommons/database/id/10866",
        "https://scicrunch.org/resolver/RRID:SCR_028924",
        "https://www.wikidata.org/wiki/Q141256074",
        "https://huggingface.co/datasets/pampalini1/olivers-mtor-atlas",
        "https://www.kaggle.com/datasets/petrbarton/olivers-mtor-atlas",
    ],
    "creator": {"@type": "Person", "name": "Oliver Barton",
                "url": "https://orcid.org/0009-0008-2025-2148",
                "sameAs": ["https://orcid.org/0009-0008-2025-2148"]},
    "publisher": {"@type": "Organization", "name": "Oliver's mTOR Atlas",
                  "url": SITE + "/"},
    "distribution": [
        {
            "@type": "DataDownload",
            "name": "Archived snapshot (Zenodo)",
            "encodingFormat": "text/html",
            "contentUrl": "https://doi.org/10.5281/zenodo.22059963",
        },
    ] + _load_export_distribution(),
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "isAccessibleForFree": True,
    "inLanguage": "en",
    "keywords": ["mTOR", "mTORC1", "mTORC2", "autophagy", "rapamycin", "longevity",
                 "aging biology", "TSC complex", "evidence-based research"],
    # 17. 10. 2026 (externi audit, BLOCKING): "version" uz neni holy
    # `version:` z CITATION.cff. Ten jmenuje posledni archivovanou release,
    # ale tahle stranka popisuje ZIVA data; release_status.py da "2.0.1" jen
    # pri shode otisku obsahu s archivem, jinak "2.0.1+unreleased".
    # Puvodni poznamka: "version" je posledni release, NE velikost korpusu, which changes
    # far more often than a release should. dateModified tracks the living
    # corpus itself (stamped at build time, same convention as the sitemap
    # <lastmod>): a reader/crawler can see the page changed even between
    # formal version bumps.
    "version": _RELEASE["dataset_version"],
    "dateModified": datetime.date.today().isoformat(),
}

# Entity_Type -> URL prefix. Změna = rozbité odkazy, viz hlavička.
TYPE_DIR = {
    "Gene/Protein": "gene",
    "Pathway/Complex": "complex",
    "Drug": "drug",
    "Intervention": "intervention",
    "Biological process": "process",
    "Disease": "disease",
    "Outcome": "outcome",
    "Organelle": "organelle",
    "Nutrient/Metabolite": "nutrient",
    # Přidáno 2026-08-04: "Condition" v Airtable existuje (např. "Energy &
    # cellular stress"), ale chybělo mapování -> padalo do fallbacku "entity/",
    # což by při prvním buildu vytvořilo adresu, kterou už nejde tiše změnit.
    # Tohle je PRVNÍ build s touto entitou, takže žádný LEGACY_SLUGS není potřeba.
    "Condition": "condition",
}
LEGACY_SLUGS = {}           # {"stary-slug": "novy-slug"} -> vygeneruje redirect

# 2026-08-04 -- SEO/GEO vylepšení, druhé kolo (schváleno Petrem).
#
# Wikidata Q-ID pro entity, kde jde jednoznačně přiřadit JEDNU konkrétní
# položku (gen, sloučenina, nemoc, proces). Každé ID bylo ověřeno přes
# wikidata.org search, ne odhadnuto z paměti -- špatné ID na vědeckém webu je
# horší než žádné. Composite entity (např. "TSC1/TSC2" ale ne jako pár genů
# dohromady, "IRS-1 / IRS-2", "Rag GTPases" jako rodina, "Energy & cellular
# stress") jsou vynechané záměrně: nejde je napojit na jedinou Wikidata
# položku, aniž by to bylo zavádějící.
EXTERNAL_IDS = {
    "mTOR": ["https://www.wikidata.org/wiki/Q14876086"],
    "Akt/PKB": ["https://www.wikidata.org/wiki/Q17816452"],
    "PI3K": ["https://www.wikidata.org/wiki/Q14887700"],
    "Raptor": ["https://www.wikidata.org/wiki/Q18043110"],
    "Rictor": ["https://www.wikidata.org/wiki/Q18053691"],
    "Rheb": ["https://www.wikidata.org/wiki/Q18031127"],
    "S6K1": ["https://www.wikidata.org/wiki/Q18031289"],
    "4E-BP1": ["https://www.wikidata.org/wiki/Q17916086"],
    "eIF4E": ["https://www.wikidata.org/wiki/Q5408696"],
    "SLC38A9": ["https://www.wikidata.org/wiki/Q18052220"],
    "ULK1": ["https://www.wikidata.org/wiki/Q18032908"],
    "TFEB": ["https://www.wikidata.org/wiki/Q18032677"],
    "AMPK": ["https://www.wikidata.org/wiki/Q295240"],
    "TSC1/TSC2": ["https://www.wikidata.org/wiki/Q14908106"],
    "mTORC1": ["https://www.wikidata.org/wiki/Q14876060"],
    "mTORC2": ["https://www.wikidata.org/wiki/Q14876061"],
    "Autophagy": ["https://www.wikidata.org/wiki/Q288322"],
    "Rapamycin": ["https://www.wikidata.org/wiki/Q32089"],
    "Everolimus": ["https://www.wikidata.org/wiki/Q421052"],
    "Metformin": ["https://www.wikidata.org/wiki/Q19484"],
    "Resveratrol": ["https://www.wikidata.org/wiki/Q407329"],
    "Alzheimer's disease": ["https://www.wikidata.org/wiki/Q11081"],
    "Breast cancer": ["https://www.wikidata.org/wiki/Q128581"],
    "Renal cell carcinoma (RCC)": ["https://www.wikidata.org/wiki/Q1164529"],
    "Tuberous sclerosis complex": ["https://www.wikidata.org/wiki/Q1362721"],
    "Arginine": ["https://www.wikidata.org/wiki/Q173670"],
    "Leucine": ["https://www.wikidata.org/wiki/Q483745"],
    "Lysosome": ["https://www.wikidata.org/wiki/Q83330"],
    "Longevity": ["https://www.wikidata.org/wiki/Q1066907"],
    "Caloric restriction": ["https://www.wikidata.org/wiki/Q1332886"],
    "Insulin resistance": ["https://www.wikidata.org/wiki/Q1053470"],
    "Protein synthesis": ["https://www.wikidata.org/wiki/Q211935"],
    "Actin cytoskeleton": ["https://www.wikidata.org/wiki/Q14860845"],
    "Cellular senescence": ["https://www.wikidata.org/wiki/Q9075999"],
    "Lipid synthesis": ["https://www.wikidata.org/wiki/Q21096257"],
    "Nucleotide synthesis": ["https://www.wikidata.org/wiki/Q14819381"],
    "Immune function": ["https://www.wikidata.org/wiki/Q1612119"],
    "Tumor growth": ["https://www.wikidata.org/wiki/Q133212"],
    "Muscle growth": ["https://www.wikidata.org/wiki/Q1955391"],
}

# The evidence-code vocabulary, palette and badge builder live in
# chrome_shared.py so this generator and generate.py cannot drift apart --
# they did, for six weeks, which is why every static page kept the old
# quality-ramp palette. See the long note there.


# ---------------------------------------------------------------- helpers ---

def src_url(d):
    """Odkaz na zdroj z identifikatoru.

    Od 2026-10-10 (nalez N12) nese registracni cislo vlastni pole
    Registry_ID a do DOI patri jen tvar 10.xxxx/... Vetev NCT tu zustava
    jako zachrana pro pripad, ze by se registracni cislo znovu objevilo
    v poli DOI -- rozbity odkaz na doi.org je horsi nez tenhle fallback.
    """
    d = (d or "").strip()
    if re.match(r"^NCT\d+$", d, re.I):
        return "https://clinicaltrials.gov/study/" + d.upper()
    return "https://doi.org/" + d


def registry_url(r):
    """Odkaz do registru klinickych studii z pole Registry_ID."""
    r = (r or "").strip()
    if not r:
        return ""
    if re.match(r"^NCT\d+$", r, re.I):
        return "https://clinicaltrials.gov/study/" + r.upper()
    if re.match(r"^ISRCTN\d+$", r, re.I):
        return "https://www.isrctn.com/" + r.upper()
    return ""


_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9-]*(?:\s[^<>]*)?/?>")


def _strip_tags(x):
    """Odstrani HTML tagy, ale NE vedecky zapis. Re-audit 2026-10-10: vzor
    r"<[^>]+>" sezere jakykoli usek od '<' do nasledujiciho '>', takze
    'p < 0.001) ... (p > 0.05' zmizi cele. Ve V2 to u SEL2009 smazalo sexovou
    specificitu z publikovaneho pole. Tag musi zacinat pismenem (pripadne po
    '/'), takze '< 0.001' i '<0.001' zustanou. Drz synchronne s plain()
    v Atlas_v2/src/lib/data.ts."""
    return _TAG_RE.sub("", x or "")


def _effect_label(i):
    """Popisek znamenka do staticke tabulky /pathway/. Re-audit 2026-10-10:
    tabulka vypisovala `effect` surove, takze zaznam typu association
    (MTORC1-RCC) se cetl jako "mTORC1 | activates | RCC". Nekauzalni vazba
    dostane slovni formu bez smeru. Model uz nese effect 'associated-with'
    a causal False; ctou se obe, aby to fungovalo i na starsim modelu."""
    eff = i.get("effect", "") or ""
    if i.get("causal") is False or eff == "associated-with":
        return "is associated with"
    return eff


def slugify(s):
    s = unicodedata.normalize("NFKD", s)
    s = s.replace("\u03b1", "alpha").replace("\u03b2", "beta").replace("\u03b3", "gamma")
    # Apostrof se ZAHAZUJE, nenahrazuje pomlckou. Jinak z "Alzheimer's disease"
    # vznikne /disease/alzheimer-s-disease/ -- adresa, kterou nikdo nenapise ani
    # neodhadne, a po zverejneni se uz menit nesmi.
    s = re.sub(r"['\u2019\u02bc`]", "", s)
    s = s.encode("ascii", "ignore").decode()
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "unnamed"


def e(s):
    # html.unescape() nejdriv rozbali pripadne uz-zakodovane entity
    # (&mdash; &lsquo; &rsquo; &ndash; ...), ktere kuratori pisou rucne
    # primo do dat (funguje pro SPA, kde se vklada pres innerHTML) --
    # bez tohohle by html.escape() zakodoval i to & v nich znovu a
    # vysledek by se na strance zobrazil doslova jako "&amp;mdash;".
    # unescape+escape je bezpecne idempotentni i pro text bez entit.
    return html.escape(html.unescape(str(s or "")), quote=True)


def _short_title(title, limit=70):
    """Trims a study title for the <title> tag, breaking at a word boundary --
    SEO P1 Ukol 4: study <title> tags were the literal paper title (median
    121 chars, max 293 across the corpus), which both got truncated in the
    SERP and put every page in direct competition with PubMed/the publisher
    for a query almost nobody actually searches. <h1> and the
    ScholarlyArticle JSON-LD headline/name keep the FULL real title --
    only the <title> tag changes shape, to lead with what the Atlas adds
    (year + evidence tier) that a PubMed listing doesn't show."""
    if len(title) <= limit:
        return title
    cut = title[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(",;:.- ") + "…"


def breadcrumb_ld(items):
    """BreadcrumbList schema z (name, url|None) dvojic -- doplněk 2026-08-04
    k viditelné <nav class="crumb">, kterou stránky měly už od fáze 6.
    Poslední položka (aktuální stránka) může mít url=None."""
    els = []
    for i, (name, url) in enumerate(items, 1):
        el = {"@type": "ListItem", "position": i, "name": name}
        if url:
            el["item"] = url
        els.append(el)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": els}


SITE_TABS = [
    ("welcome", "Welcome"), ("learn", "Learn"), ("ask", "Ask Atlas"), ("map", "Pathway"),
    ("studies", "Studies"), ("authors", "Authors"), ("questions", "Open Questions"),
    ("lineage", "Timeline"), ("about", "About"),
]

# Taby, které mají SKUTEČNOU statickou stránku, a odkazují se tedy na ni místo
# na hash-route do SPA. "about" tu je od 2026-08-23, "learn" od 2026-08-30
# (Academy -- generuje build_academy.py, ne tenhle skript; odkaz sem patří,
# aby ho měly i všechny pre-renderované stránky, a crawler bez JS ho viděl).
STATIC_TAB_URLS = {
    "welcome": f"{SITE}/",
    "about": f"{SITE}/about/",
    "learn": f"{SITE}/academy/",
    # "map" -- 2026-09-05 (SEO P0 Ukol 5): the pathway map is a canvas
    # diagram with zero indexable text; /pathway/ is the static, crawlable
    # form of the same pathway/model.json (see pathway_page()).
    "map": f"{SITE}/pathway/",
    # "studies"/"authors"/"questions"/"lineage" -- 2026-09-07 (SEO P0 Ukol 1):
    # these four tabs used to link to {SITE}/#view=<tab>, a JS-only hash
    # route invisible to a non-JS crawler -- across ~500 pages that was
    # roughly 3,000 internal links pointing at a SINGLE url ("/") and zero
    # at the static hub each of these already has. "ask" stays a hash link
    # on purpose: Ask Atlas is genuinely an app feature with no static
    # equivalent to send a crawler to.
    "studies": f"{SITE}/browse/",
    "authors": f"{SITE}/authors/",
    "questions": f"{SITE}/questions/",
    "lineage": f"{SITE}/events/",
}


def topbar_html(active_tab=None):
    """Site-wide header (logo + primary nav), added 2026-08-22 so every static
    entry-point page (study/entity/question/author/browse, plus the hand-baked
    /answers/ and /glossary/ pages) carries the same top-level branding and
    navigation as the SPA (index.html), instead of just a bare breadcrumb.

    Deliberately NOT a clone of the SPA topbar: no search box (nothing here to
    search against without the SPA's JS + data) and no Level switch (that's a
    stateful reading-level control that only some page types have anything to
    act on -- see shell(level_switch=...) instead, which renders it separately
    below the breadcrumb, only on entity/study/question pages, per Faze 2b/
    Faze 6's decision not to relocate it). Mode IS included here (Faze 6,
    2026-08-31): every page has visible color, so unlike Level there is no
    'only where it applies' branch -- mode_toggle_html() renders
    unconditionally inside .topbar-controls, mirroring the SPA's own
    .topbar-controls > .topbar-switch-group markup/class names (index.html)
    so the two chrome layers read as the same site in both themes. Just the
    wordmark, Mode toggle, and the 9 tabs, as plain links into
    the SPA's own hash-addressed views -- the SPA reads {SITE}/#view=<tab>
    (URLSearchParams over location.hash, see applyHash() in index.html), NOT
    a bare {SITE}/#<tab> fragment. Fixed 2026-08-23 after the bare-fragment
    version shipped broken (linked to "#questions" instead of "#view=questions").

    EXCEPTION (2026-08-23): the "about" tab points at the static /about/ page
    (STATIC_TAB_URLS above), not {SITE}/#view=about. That hash route is real
    but only resolves once the SPA's JS has run -- exactly the audit finding
    this fixes: a crawler or a skeptical reader landing on a /study/ or
    /answers/ page had no *static* link explaining who curates the Atlas or
    how it's graded. Same for "learn" -> /academy/ (2026-08-30), which has no
    hash route at all: the Academy is a static section, not an SPA view. The
    remaining 7 tabs were left as hash links at the time. 2026-09-07 (SEO P0
    Ukol 1): welcome/studies/authors/questions/lineage joined the static
    list too (see STATIC_TAB_URLS) -- only "ask" is still a hash link now,
    since Ask Atlas has no static equivalent to link to."""
    static_urls = STATIC_TAB_URLS
    tabs = "".join(
        '<a href="{}"{}>{}</a>'.format(
            static_urls.get(tid, f"{SITE}/#view={tid}"),
            ' class="active"' if tid == active_tab else "", e(label))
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


def shell(title, desc, canonical, jsonld, body, breadcrumb, active_tab=None,
          extra_css="", extra_body="", level_switch=False, robots="index, follow",
          extra_head=""):
    """Jedna šablona pro všechny stránky. Obsah je v HTML, ne v JS -- to je
    celý bod. Styl je inline, aby stránka nezávisela na dalším requestu.

    `extra_css` (přidáno 2026-08-30 kvůli build_academy.py): volitelný blok
    CSS připojený NA KONEC <style>, takže smí přepsat cokoli výš (Academy si
    tak rozšíří .wrap na dva sloupce, aniž by to ovlivnilo ostatní stránky --
    každá stránka je samostatný dokument). Prázdný řetězec = beze změny, takže
    všech ~390 dosavadních stránek se generuje bajt po bajtu stejně jako dřív.

    `extra_body`: volitelný HTML/JS blok vložený za patičku, uvnitř <body>.
    Academy tudy posílá svůj progress skript; nic jiného ho zatím nepoužívá.

    `jsonld` je buď jeden dict, nebo seznam dictů -- každý dostane vlastní
    <script> blok. Google Rich Results podporuje víc bloků na stránce; jeden
    blok s @graph by fungoval taky, ale oddělené bloky se snáz generují a
    snáz se v nich hledá při debugování.

    `active_tab` (přidáno 2026-08-22): id z SITE_TABS, který se v horní
    navigaci zvýrazní jako aktivní -- volitelné, viz volání v jednotlivých
    *_page() funkcích níž.

    `extra_head` (přidáno 2026-10-06 kvůli build_paper_page.py): volitelný
    blok vložený do <head> hned za JSON-LD. Vznikl kvůli Highwire tagům
    (citation_title, citation_pdf_url, ...), které Google Scholar čte jen
    z <head> landing page a které nedávají smysl na žádné jiné stránce.
    Vkládá se BEZ vlastního newline, takže prázdná hodnota negeneruje ani
    prázdný řádek a všech ~460 dosavadních stránek zůstává bajt po bajtu
    stejných; volající si newline přinese na začátku svého řetězce."""
    blocks = jsonld if isinstance(jsonld, list) else [jsonld]
    ld_html = "\n".join(
        '<script type="application/ld+json">\n'
        + json.dumps(b, ensure_ascii=False, indent=1) + "\n</script>"
        for b in blocks)
    # Bezpecnostni sit (plan SS11.3): viditelny drobecek MUSI sedet s
    # BreadcrumbList JSON-LD, jinak build spadne. Kontrola je tu jednou,
    # centralne pro vsech ~460 stranek, misto rucniho volani v kazde
    # *_page() funkci -- shell() uz oba kusy (breadcrumb, jsonld) dostava.
    for b in blocks:
        assert_crumb_matches_ld(breadcrumb, b, context=title)
    topbar = topbar_html(active_tab)
    return f"""<!DOCTYPE html>
<html lang="en">
{GENERATED_MARKER}
<head>
{THEME_FOUC_SCRIPT}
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
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{e(canonical)}">
<meta name="robots" content="{robots}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Oliver's mTOR Atlas">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:image" content="{SITE}/og-image.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="icon" type="image/png" sizes="192x192" href="/favicon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:opsz,wght@9..40,400;9..40,700&family=IBM+Plex+Mono:wght@400;500;600&display=swap" rel="stylesheet">
{ld_html}{extra_head}
<link rel="stylesheet" href="/assets/type.css?v={TYPE_CSS_VERSION}">
<style>
:root{{--paper:#fff;--ink:#0A0A0A;--soft:#55524C;--line:rgba(0,0,0,.13);
--teal:#A31F34;--amber:#A56827}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--paper);color:var(--ink);
font:var(--fs-body,16px)/var(--lh-body,1.62) var(--font-text,
-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif)}}
.wrap{{max-width:var(--measure-wide,1100px);margin:0 auto;padding:26px 22px 70px}}
a{{color:var(--teal)}}
/* ---- Site-wide topbar (logo + primary nav) -- unified 2026-08-30 with the
   SPA's own header so every static page (Academy, Browse, Study, Answers,
   Glossary, About...) reads as the same site as the interactive Atlas
   instead of a second, smaller-looking nav bolted on beside it. ---- */
.oma-topbar{{border-bottom:2px solid var(--ink)}}
.oma-topbar-inner{{max-width:1100px;margin:0 auto;padding:22px 26px 16px;
display:flex;align-items:center;gap:9px;flex-wrap:wrap}}
.oma-wordmark{{display:flex;align-items:center;gap:9px;text-decoration:none;
color:var(--ink);flex-shrink:0}}
.oma-wordmark:hover{{opacity:.75}}
.oma-emblem{{width:34px;height:34px;flex-shrink:0;align-self:center;color:var(--teal)}}
.oma-name{{font-family:'DM Sans',-apple-system,sans-serif;font-weight:700;
font-size:19px;letter-spacing:-.01em;white-space:nowrap}}
.oma-tag{{font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:.06em;
text-transform:uppercase;color:var(--soft);border-left:1px solid var(--line);
padding-left:9px;white-space:nowrap}}
.oma-tabs-row{{border-bottom:2px solid var(--ink)}}
.oma-tabs-inner{{max-width:1100px;margin:0 auto;padding:0 26px}}
.oma-tabs{{display:flex;flex-wrap:wrap;gap:4px}}
.oma-tabs a{{font-family:'IBM Plex Mono',monospace;font-weight:600;font-size:12px;
letter-spacing:.05em;text-transform:uppercase;padding:11px 18px;color:var(--ink);
text-decoration:none;border-bottom:3px solid transparent;margin-bottom:-2px}}
.oma-tabs a:hover{{background:rgba(163,31,52,.08);color:var(--teal)}}
.oma-tabs a.active{{color:var(--on-teal,#fff);background:var(--teal);border-bottom-color:var(--teal);font-weight:700}}
nav.crumb{{max-width:var(--measure-wide,1100px);margin:0 auto;padding:14px 22px 0;
font-family:var(--font-mono,'IBM Plex Mono',monospace);
font-size:var(--fs-micro,11px);letter-spacing:.14em;text-transform:uppercase;
color:var(--soft);border:0;margin-bottom:var(--sp-3,12px)}}
nav.crumb a{{color:inherit;text-decoration:none}}
nav.crumb a:hover{{color:var(--teal)}}
h1{{font-size:var(--fs-h1,clamp(26px,3.4vw,34px));line-height:1.2;
margin:0 0 10px;letter-spacing:-.01em;max-width:var(--measure,68ch)}}
.wrap ul{{max-width:var(--measure,68ch)}}
h2{{font-size:var(--fs-h2,21px);margin:var(--sp-6,34px) 0 9px;padding-bottom:5px;
border-bottom:1px solid var(--line)}}
.meta{{color:var(--soft);font-size:14px;margin:0 0 18px}}
.tier{{display:inline-block;padding:2px 9px;border-radius:3px;
color:var(--paper);font-size:12px;font-weight:600;letter-spacing:.03em}}
{tier_css()}
.summary{{font-size:var(--fs-lead,17px);line-height:var(--lh-body,1.62);
border-left:3px solid var(--teal);padding:2px 0 2px 15px;margin:0 0 20px;
max-width:var(--measure,68ch)}}
table{{border-collapse:collapse;width:100%;font-size:14px;margin:6px 0 18px}}
th{{text-align:left;font-size:12px;letter-spacing:.04em;text-transform:uppercase;
color:var(--soft);border-bottom:1.5px solid var(--ink);padding:5px 10px 5px 0}}
td{{padding:7px 10px 7px 0;border-bottom:1px solid var(--line);vertical-align:top}}
ul{{padding-left:19px}} li{{margin-bottom:6px}}
.tags a{{display:inline-block;font-size:13px;border:1px solid var(--line);
border-radius:3px;padding:3px 9px;margin:0 5px 6px 0;text-decoration:none}}
.cta{{display:inline-block;background:var(--ink);color:var(--on-ink,#fff);text-decoration:none;
padding:10px 17px;border-radius:3px;font-size:14px;margin:6px 0 0}}
footer.oma-footer{{margin-top:44px;padding:22px 22px 26px;border-top:1px solid var(--line);
font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--soft);
text-align:center}}
footer.oma-footer p{{max-width:640px;margin:0 auto 8px;font-family:-apple-system,
BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;font-size:13px;line-height:1.55}}
footer.oma-footer .oma-footer-links{{margin-top:10px}}
footer.oma-footer .oma-footer-links a{{margin:0 8px}}
footer.oma-footer .oma-footer-meta{{margin-top:10px;opacity:.7}}
.abstract{{font-size:var(--fs-lead,17px);line-height:var(--lh-body,1.62);
color:var(--prose-ink,#26241F);max-width:var(--measure,68ch)}}
.tier-why{{color:var(--soft);font-size:14px;margin:-10px 0 20px;max-width:var(--measure,68ch)}}
pre.cite{{background:var(--code-bg,rgba(0,0,0,.04));border:1px solid var(--line);
border-radius:4px;padding:12px 14px;font-family:'IBM Plex Mono',monospace;
font-size:12.5px;line-height:1.6;white-space:pre-wrap;word-break:break-word;
max-width:var(--measure,68ch)}}
h3{{font-size:var(--fs-h3,16px);margin:18px 0 8px}}

/* ─────────────────────────────────────────────────────────────────────
   MOBILE LAYER (added 2026-07-29)
   These pages previously had no media queries at all: a fixed 760px wrap
   and a four-column Studies table, which on a 360px phone meant a
   permanently horizontally-scrolled page with ~90px columns.
   ───────────────────────────────────────────────────────────────────── */
html{{-webkit-text-size-adjust:100%;text-size-adjust:100%}}
img,svg{{max-width:100%;height:auto}}
.wrap{{overflow-wrap:break-word}}
a{{overflow-wrap:anywhere}}

@media (max-width:760px){{
  .oma-tabs-inner{{overflow-x:auto;-webkit-overflow-scrolling:touch}}
  .oma-tabs{{flex-wrap:nowrap;min-width:max-content}}
  .wrap{{padding:20px 16px 56px;
    padding-left:max(16px,env(safe-area-inset-left));
    padding-right:max(16px,env(safe-area-inset-right))}}
  h1{{font-size:clamp(21px,5.4vw,25px);line-height:1.22}}
  h2{{font-size:16px;margin:26px 0 8px}}
  .summary{{font-size:16px;padding-left:13px}}
  body{{font-size:16px}}
  nav.crumb{{font-size:10.5px;line-height:1.9}}
  /* breadcrumb + tag links need finger-sized targets */
  nav.crumb a,footer a{{display:inline-flex;align-items:center;
    padding:6px 0;min-height:44px}}
  .tags a{{padding:9px 12px;margin:0 6px 8px 0;font-size:14px;min-height:44px;
    display:inline-flex;align-items:center}}
  .cta{{padding:13px 20px;font-size:15px;min-height:44px;
    display:inline-flex;align-items:center}}
  /* study-id and entity links inside tables were 21px tall */
  table a,.wrap li>a,.wrap p>a{{display:inline-flex;align-items:center;min-height:44px}}
  table{{font-size:15px}}
}}

@media (max-width:560px){{
  /* two-column key/value tables stay tabular but tighten up */
  /* A14: provenience tabulky Extracted findings */
  p.ef-provenance{{font-size:.9rem;line-height:1.55;max-width:62ch;opacity:.85;
    border-left:3px solid var(--line-strong,#bbb);padding-left:12px;margin:10px 0 14px}}
  table.kv td{{padding:7px 8px 7px 0}}
  table.kv td:first-child{{width:38%}}

  /* the Studies and Evidence tables become cards */
  table.st,table.ev{{display:block}}
  table.st tr:first-child,table.ev tr:first-child{{
    position:absolute;width:1px;height:1px;padding:0;margin:-1px;
    overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}}
  table.st tbody,table.ev tbody,
  table.st tr,table.ev tr,
  table.st td,table.ev td{{display:block;width:100%}}
  table.st tr,table.ev tr{{
    border:1px solid var(--line);padding:11px 13px;margin:0 0 10px}}
  table.st td,table.ev td{{border:none;padding:3px 0}}
  table.st td[data-l]::before,table.ev td[data-l]::before{{
    content:attr(data-l);display:block;
    font-size:10.5px;letter-spacing:.07em;text-transform:uppercase;
    color:var(--soft);margin-bottom:2px}}
  /* Study id, Year and Tier read as one compact header line */
  table.st td[data-l="Study"]{{font-weight:600;font-size:16px}}
  table.st td[data-l="Year"],table.st td[data-l="Tier"]{{
    display:inline-block;width:auto;margin-right:20px}}
  table.st td[data-l="Finding"]{{padding-top:7px;line-height:1.55}}
  table.ev td[data-l="Tier"],table.ev td[data-l="Studies"]{{
    display:inline-block;width:auto;margin-right:22px}}
}}

@media (max-width:380px){{
  .wrap{{padding:16px 13px 48px}}
  h1{{font-size:20px}}
}}

@media (prefers-reduced-motion:reduce){{
  *{{animation:none!important;transition:none!important}}
}}{extra_css}
{LEVEL_SWITCH_CSS}
{MODE_TOGGLE_CSS}</style>
</head>
<body>
{topbar}
<div class="wrap">
<nav class="crumb">{breadcrumb}</nav>
{level_switch_html() if level_switch else ""}
{body}
{static_footer_html(SITE, BUILD_TIMESTAMP)}{extra_body}
</div>
</body>
</html>
"""


# ------------------------------------------------------------ study pages ---

def ent_ref(x, haspage):
    """Odkaz na entitu POUZE když její stránka existuje.

    Entity pod prahem PAGE_THRESHOLD stránku nedostanou, ale pořád se objevují
    jako sousedé. Odkazovat na ně znamená vyrobit 404 -- při prvním generování
    jich takhle vzniklo 110. Bez stránky se vypíšou jako text: informace
    zůstane, rozbitý odkaz ne.
    """
    d = TYPE_DIR.get(x["type"], "entity")
    slug = slugify(x["name"])
    if (d, slug) in haspage:
        return f'<a href="/{d}/{slug}/">{e(x["name"])}</a>'
    return f'<span>{e(x["name"])}</span>'


def _load_academy_index():
    """Reverzní index {SID: [{title, url}]}, který zapisuje build_academy.py.
    Chybí-li (první běh, nebo Academy zatím nevygenerovaná), vrátí prázdno a
    blok "Learn the biology" se prostě nevykreslí -- žádný mrtvý odkaz, žádná
    tvrdá závislost jedním směrem. build_academy.py se proto spouští PŘED
    tímhle skriptem, viz deploy.bat / deploy.sh."""
    p = os.path.join(HERE, "academy_data", "_sid_to_lesson.json")
    if not os.path.exists(p):
        return {}
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}


ACADEMY_BY_SID = _load_academy_index()


# --- SEO P0 Ukol 2 (2026-09-02): study_page rebuild -- new helpers ---


def _load_gap_citations():
    """Reverse index {SID: [(title, url)]} for Open Questions/hypotheses that
    cite this study -- Ukol 2, "In the Atlas" section. Empty if gaps_baked.json
    is missing (mirrors _load_academy_index's no-hard-dependency pattern).
    URL construction mirrors gap_page()'s own slug -- if that ever changes,
    change it there and here together or the two will silently disagree."""
    p = os.path.join(DATA, "gaps_baked.json")
    if not os.path.exists(p):
        return {}
    try:
        gaps = json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for g in gaps:
        url = f"{SITE}/question/{g.get('slug') or slugify(g['title'])}/"
        for sid in g.get("studies") or []:
            out.setdefault(sid, []).append((g["title"], url))
    return out


GAPS_BY_SID = _load_gap_citations()


def _load_answer_citations():
    """Reverse index {SID: [(title, url)]} for /answers/ pages that cite this
    study. /answers/ is hand-baked by generate.py (Petr's explicit static-
    section decision, 2026-08-22) with no separate machine-readable source,
    so the already-published HTML *is* the source here -- grep, not a data
    file. Re-run after any /answers/ content change or this index goes
    stale (same caveat as ACADEMY_BY_SID: no hard dependency, just silently
    empty until the next build)."""
    out = {}
    base = os.path.join(HERE, "answers")
    if not os.path.isdir(base):
        return out
    for slug in sorted(os.listdir(base)):
        fp = os.path.join(base, slug, "index.html")
        if not os.path.isfile(fp):
            continue
        try:
            text = open(fp, encoding="utf-8").read()
        except OSError:
            continue
        m = re.search(r"<h1>(.*?)</h1>", text, re.S)
        title = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else slug
        url = f"{SITE}/answers/{slug}/"
        for sid in set(re.findall(r"/study/([A-Za-z0-9]+)/", text)):
            out.setdefault(sid, []).append((title, url))
    return out


ANSWERS_BY_SID = _load_answer_citations()


# --- SEO P0 Ukol 11.4 (2026-09-02): answers->question backlinks ---


def _load_answer_gap_backlinks():
    """Reverse index {question-slug: [(answer_title, answer_url), ...]} --
    which /answers/ pages link to a given /question/ page. Same source-of-
    truth approach as _load_answer_citations() (grep the published /answers/
    HTML, since it has no separate machine-readable source) but matching
    /question/ links instead of /study/ links.

    Supersedes the old hand-picked GAP_TO_ANSWER dict (2026-08-29, exactly
    one pair): that fix assumed every gap<->answer relationship is a clean
    1:1 pair, but this session's audit (Ukol 11.4) found questions cited by
    MULTIPLE different answer pages -- a many-to-one relationship a single
    hardcoded pair can't express. This index handles both cases uniformly
    and never goes stale when a new /answers/ page is added, unlike the
    hardcoded dict."""
    out = {}
    base = os.path.join(HERE, "answers")
    if not os.path.isdir(base):
        return out
    for slug in sorted(os.listdir(base)):
        fp = os.path.join(base, slug, "index.html")
        if not os.path.isfile(fp):
            continue
        try:
            text = open(fp, encoding="utf-8").read()
        except OSError:
            continue
        m = re.search(r"<h1>(.*?)</h1>", text, re.S)
        title = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else slug
        url = f"{SITE}/answers/{slug}/"
        for qslug in set(re.findall(r"/question/([a-z0-9-]+)/", text)):
            out.setdefault(qslug, []).append((title, url))
    return out


ANSWER_GAP_BACKLINKS = _load_answer_gap_backlinks()


def _load_related_studies(max_related=4, max_entity_size=60):
    """Reverse index {SID: [SID, ...]} of the studies most likely to interest
    someone reading this one -- SEO P1 Ukol 8 (median 3 inbound internal
    links per study page was thin for a 360-page corpus). Weighted by
    shared entities, each entity weighted by 1/|its studies| so sharing a
    rare entity (e.g. GATOR2, 2 studies) counts far more than sharing a
    ubiquitous one (mTORC1, 80 studies) -- otherwise every study would end
    up "related" to every other one through the same handful of hub
    entities. `max_entity_size` excludes those hubs from scoring outright
    (they add noise, not signal, once an entity is in dozens of studies)."""
    ep = os.path.join(DATA, "entities_baked.json")
    if not os.path.exists(ep):
        return {}
    try:
        entities = json.load(open(ep, encoding="utf-8"))
    except Exception:
        return {}
    scores = {}
    for x in entities:
        sids = [s for s in (x.get("studies") or []) if s]
        n = len(sids)
        if n < 2 or n > max_entity_size:
            continue
        w = 1.0 / n
        for i, a in enumerate(sids):
            for b in sids[i + 1:]:
                scores.setdefault(a, {}).setdefault(b, 0.0)
                scores[a][b] += w
                scores.setdefault(b, {}).setdefault(a, 0.0)
                scores[b][a] += w
    out = {}
    for sid, others in scores.items():
        ranked = sorted(others.items(), key=lambda kv: (-kv[1], kv[0]))[:max_related]
        out[sid] = [sid2 for sid2, _ in ranked]
    return out


RELATED_BY_SID = _load_related_studies()




def _load_record_dates():
    """SID -> ISO date for the "Record last updated" row + JSON-LD
    dateModified (Ukol 2 item 7). CAVEAT (checked 2026-09-02): neither
    AUDIT_changelog_studies.json nor REVIEW_changelog_studies.json carries a
    per-entry date -- their keys are only sid/field/old/new/why. Both files
    correspond to the audit round documented alongside AUDIT_scientific_
    calibration_2026-07-29.md / REVIEW_external_scientific_2026-07-29.md, so
    a SID appearing in either gets that round's date; everything else falls
    back to CITATION.cff's date-released. This is coarser than a real
    per-field timestamp -- flagged in the handover, not silently assumed."""
    AUDIT_ROUND_DATE = "2026-07-29"
    fallback = "unknown"
    try:
        cff = open(os.path.join(HERE, "CITATION.cff"), encoding="utf-8").read()
        m = re.search(r'^date-released:\s*"?([\d-]+)"?\s*$', cff, re.M)
        if m:
            fallback = m.group(1)
    except OSError:
        pass
    dates = {}
    for fn in ("AUDIT_changelog_studies.json", "REVIEW_changelog_studies.json"):
        p = os.path.join(DATA, fn)
        if not os.path.exists(p):
            continue
        try:
            rows = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for row in rows:
            sid = row.get("sid")
            if sid:
                dates[sid] = AUDIT_ROUND_DATE
    return dates, fallback


RECORD_DATE_BY_SID, RECORD_DATE_FALLBACK = _load_record_dates()


def _load_noindex_studies():
    """SIDs to serve noindex,follow -- decided by tools/seo/decide_noindex.py
    from a post-rebuild seo_study_audit.csv and stored here so the decision
    is reversible/auditable (a plain JSON list) instead of baked silently
    into a one-off script run. Empty (not an error) on first run, before
    that file exists -- every study indexes normally until a human/curator
    decision produces the list."""
    p = os.path.join(DATA, "seo_noindex_studies.json")
    if not os.path.exists(p):
        return set()
    try:
        return set(json.load(open(p, encoding="utf-8")))
    except Exception:
        return set()


NOINDEX_STUDIES = _load_noindex_studies()


def tier_reason(s):
    """One sentence on WHY this record carries this evidence code.

    Eight templates keyed by (tier, category), not one generic sentence, so
    the reader can tell which kind of animal or molecular record this is (a
    null result is not a weak result; molecular work is not lesser work --
    it is often where causal biology actually gets established). Since
    2026-09-07 the codes name the system studied (S/H/A/M/R) instead of
    running A-D, so none of these sentences has to talk a reader out of a
    grade the label itself implied."""
    tier = (s.get("tier") or "").strip()
    category = (s.get("category") or "").strip()
    pyramid = (s.get("pyramid") or "").strip()
    model = s.get("model") or s.get("ai_species") or "the studied system"
    if tier == "A - Systematic review":
        return ("Marked S because it synthesizes multiple human studies (a "
                "systematic review or meta-analysis); the code names the kind "
                "of study, not the quality of any single included study.")
    if tier == "B - Human":
        return ("Marked H because it is direct evidence from a human clinical "
                "trial or human cohort; the code names the kind of study, not "
                "its quality -- a small, well-run trial is still H.")
    if tier == "C - Animal":
        if category == "Negative_result":
            return (f"Marked A because it is an animal study reporting a "
                    f"negative or null result (model: {e(model)}); a "
                    f"well-designed null result is still evidence, and the "
                    f"code names the system studied, not the importance.")
        return (f"Marked A because it is an animal intervention or observation "
                f"study measuring an organismal outcome (model: {e(model)}); "
                f"the code names the system studied -- animal work can be "
                f"rigorous and still not be human data.")
    if tier == "D - Mechanistic/Review":
        if category == "Review" or "narrative review" in pyramid.lower():
            return ("Marked R because it is a review or synthesis of existing "
                    "evidence rather than a new primary result; that is a "
                    "different form of writing, not a weaker one.")
        if category == "Side effect":
            return (f"Marked M because it reports a mechanistic or side-effect "
                    f"finding (model: {e(model)}) rather than a whole-organism "
                    f"health outcome; the code names the system studied.")
        return (f"Marked M because it is molecular or in-vitro work (model: "
                f"{e(model)}) rather than a whole-organism health-outcome "
                f"study. That is often exactly where causal biology gets "
                f"established -- the code says which system the finding was "
                f"shown in, and nothing about how good the work is.")
    if tier == "Preprint":
        return ("This is a preprint, not yet peer-reviewed -- treat its "
                "findings as provisional until formal publication. Preprints "
                "carry their own marker because peer-review status is a "
                "different question from which system was studied.")
    if tier == "Registered trial":
        return ("This is a registered clinical trial with no results "
                "reported yet. There is no evidence code until results are "
                "published -- registration alone is not evidence of an "
                "effect.")
    return ("Evidence code " + e(tier or "\u2014") + "; the code names the kind "
            "of study, not its quality.")

def _truncate_at_sentence(text, limit=600):
    """First ~limit chars of text, cut at the end of the last full sentence
    at-or-before the limit. Falls back to a word-boundary cut (+ ellipsis)
    only when there is no sentence boundary at all before the limit -- never
    a mid-word cut. Returns (snippet, was_truncated)."""
    text = text.strip()
    if len(text) <= limit:
        return text, False
    window = text[:limit]
    cut = max(window.rfind(". "), window.rfind(".\n"),
              window.rfind("? "), window.rfind("! "))
    if cut == -1:
        cut = window.rfind(" ")
        if cut == -1:
            cut = limit
        return text[:cut].rstrip() + "…", True
    return text[:cut + 1], True


def _cite_block(sid, title, url):
    """APA-style line + BibTeX for the ATLAS RECORD (not the original paper
    -- Ukol 2 item 6). Built with plain concatenation, not nested f-string
    braces, on purpose: BibTeX's own {...} syntax and an f-string's {{
    escaping are an easy way to silently produce the wrong literal braces."""
    year = (RECORD_DATE_BY_SID.get(sid) or RECORD_DATE_FALLBACK or "2026")[:4]
    if not year.isdigit():
        year = "2026"
    apa = (f"Barton, O. ({year}). {title} – evidence-graded record {sid}. "
           f"In Oliver's mTOR Atlas. {url} · Dataset DOI 10.5281/zenodo.22059963")
    bibtex_lines = [
        "@misc{atlas_" + sid + ",",
        "  author       = {Barton, Oliver},",
        "  title        = {{" + title + "} --- evidence-graded record " + sid + "},",
        "  howpublished = {Oliver's mTOR Atlas},",
        "  year         = {" + year + "},",
        "  url          = {" + url + "},",
        "  note         = {Dataset DOI: 10.5281/zenodo.22059963}",
        "}",
    ]
    return apa, "\n".join(bibtex_lines)



def study_page(s, ent_by_sid, haspage, by_sid):
    sid = s["sid"]
    code, label, colour, _outlined = tier_bits(s.get("tier"), s.get("pyramid"))
    url = f"{SITE}/study/{sid}/"
    title = s.get("title") or sid
    desc = (s.get("finding") or s.get("abstract") or title)[:300]
    record_date = RECORD_DATE_BY_SID.get(sid, RECORD_DATE_FALLBACK)
    noindex = sid in NOINDEX_STUDIES

    ld = {
        "@context": "https://schema.org", "@type": "ScholarlyArticle",
        "headline": title, "name": title,
        "datePublished": str(s.get("year") or ""),
        "url": url, "inLanguage": "en",
        "isPartOf": dict(DATASET_REF),
    }
    if record_date and record_date != "unknown":
        ld["dateModified"] = record_date
    if s.get("journal"):
        ld["publication"] = {"@type": "Periodical", "name": s["journal"]}
    if s.get("authors"):
        ld["author"] = [{"@type": "Person", "name": a.strip()}
                        for a in re.split(r";|,(?![^(]*\))", s["authors"])
                        if a.strip() and "et al" not in a.lower()][:12]
    ids = []
    if s.get("doi"):
        ids.append({"@type": "PropertyValue", "propertyID": "DOI", "value": s["doi"]})
        ld["sameAs"] = src_url(s["doi"])
    if s.get("registry_id"):
        ids.append({"@type": "PropertyValue", "propertyID": "ClinicalTrials.gov",
                    "value": s["registry_id"]})
        if not ld.get("sameAs") and registry_url(s["registry_id"]):
            ld["sameAs"] = registry_url(s["registry_id"])
    if s.get("pmid"):
        ids.append({"@type": "PropertyValue", "propertyID": "PMID", "value": s["pmid"]})
    if ids:
        ld["identifier"] = ids
    if s.get("abstract"):
        # Full text stays in JSON-LD for machines even though the visible
        # <p class="abstract"> below is truncated (Ukol 2 item 5) -- Google
        # does not count a JSON-LD-only field as visible duplicate content.
        ld["abstract"] = s["abstract"]

    rows = [("Evidence type", f'{tier_badge(s.get("tier"), s.get("pyramid"))} {e(label)}'),
            ("Study type", e(re.sub(r"^\d+\s*-\s*", "", s.get("pyramid") or "") or s.get("category") or "—")),
            ("Model system", e(s.get("model") or s.get("ai_species") or "—")),
            ("Journal", e(s.get("journal") or "—")),
            ("Year", e(s.get("year") or "—")),
            ("Peer reviewed", e(s.get("peer") or "—")),
            ("Record last updated", e(record_date if record_date != "unknown" else "—"))]
    links = []
    if s.get("doi"):
        links.append(f'<a href="{e(src_url(s["doi"]))}">{"ClinicalTrials.gov" if s["doi"].upper().startswith("NCT") else "DOI"} {e(s["doi"])}</a>')
    # N12: registrovana studie bez publikace nema DOI, ale ma registracni cislo.
    if s.get("registry_id") and not (s.get("doi") or "").upper().startswith("NCT"):
        _ru = registry_url(s["registry_id"])
        _lbl = f'ClinicalTrials.gov {e(s["registry_id"])}' if _ru else e(s["registry_id"])
        links.append(f'<a href="{e(_ru)}">{_lbl}</a>' if _ru else f'<span>{_lbl}</span>')
    if s.get("pmid"):
        links.append(f'<a href="https://pubmed.ncbi.nlm.nih.gov/{e(s["pmid"])}/">'
                     f'PMID {e(s["pmid"])}</a>')
    if s.get("pmcid"):
        links.append(f'<a href="https://www.ncbi.nlm.nih.gov/pmc/articles/'
                     f'{e(s["pmcid"])}/">Free full text ({e(s["pmcid"])})</a>')
    if links:
        rows.append(("Source", " · ".join(links)))

    ents = ent_by_sid.get(sid, [])
    tag_html = "".join(ent_ref(x, haspage) for x in ents)

    body = [f"<h1>{e(title)}</h1>",
            f'<p class="meta">{e(s.get("authors") or "")} · {e(s.get("year") or "")} · '
            f'<em>{e(s.get("journal") or "")}</em> · Atlas ID <code>{e(sid)}</code></p>']

    # 1) What this study shows -- finding + one sentence on why this tier
    # (Ukol 2 item 2).
    # Stazena prace netvrdi nic, co by Atlas mohl vydavat za zjisteni, takze
    # nadpis mluvi v minulem case o tom, co bylo PUVODNE hlaseno (externi audit
    # 2026-12-20). Rozhodnuti 2026-12-18: zaznam zustava, ale nikdy jako dukaz.
    body.append("<h2>%s</h2>" % ("What the study originally reported"
                                 if (s.get("retracted_on") or "").strip()
                                 else "What this study shows"))
    if s.get("finding"):
        body.append(f'<p class="summary">{e(s["finding"])}</p>')
    body.append(f'<p class="tier-why">{tier_reason(s)}</p>')

    body.append("<h2>At a glance</h2><table class=\"kv\">")
    for k, v in rows:
        body.append(f"<tr><td><strong>{e(k)}</strong></td><td>{v}</td></tr>")
    body.append("</table>")

    # 2) Extracted findings -- ALWAYS visible (no lv-hide-beginner: this is
    # the most valuable curatorial content on the page) whenever ANY field
    # is present, now including the four Phase-4 deep-extraction fields
    # (dose/n/effect size/limitations) that sync_airtable.py started pulling
    # down in this same commit -- see fetch_studies() and projektova pamet
    # entities-bake-path for the same class of bug on the entities side.
    ef_fields = [("Intervention", "ai_intervention"), ("Target", "ai_target"),
                 ("Model", "ai_species"), ("Effect", "ai_effect"),
                 ("Dose", "ai_dose"), ("Sample size", "ai_samplesize"),
                 ("Effect size", "ai_effectsize"), ("Limitations", "ai_limitations")]
    if any(s.get(f) for _, f in ef_fields):
        body.append("<h2>Extracted findings</h2>")
        # A14 (audit 2026-10-10): rict nahlas, ze tahle tabulka je
        # AI-asistovana extrakce a jaky ma stav kontroly. Prazdno =
        # neskontrolovano; "Reviewed" bez jmena zastavi validator (R17).
        _exr = (s.get("extraction_review") or "").strip()
        _exby = (s.get("extraction_reviewed_by") or "").strip()
        if _exr.lower() in ("reviewed", "corrected") and _exby:
            _note = ("These fields were extracted from the paper with AI assistance and "
                     "then checked against the source: %s. Where an extracted field and "
                     "the curated summary above disagree, the curated summary stands."
                     % e(_exby))
        else:
            _note = ("These fields were extracted from the paper with AI assistance and "
                     "have <strong>not</strong> been checked against the source. Read them "
                     "as a pointer into the paper, not as curated claims; where they "
                     "disagree with the curated summary above, the curated summary stands.")
        body.append(f'<p class="ef-provenance">{_note}</p>')
        body.append("<table class=\"kv\">")
        for k, f in ef_fields:
            if s.get(f):
                body.append(f"<tr><td><strong>{e(k)}</strong></td><td>{e(s[f])}</td></tr>")
        body.append("</table>")

    # 3) In the Atlas -- every internal cross-link this record has, each
    # with a sentence of context instead of a bare list (Ukol 2 item 4).
    atlas_blocks = []
    if tag_html:
        atlas_blocks.append(f'<h3>Related topics</h3><div class="tags">{tag_html}</div>')
    gap_hits = GAPS_BY_SID.get(sid, [])
    if gap_hits:
        items = "".join(f'<li>Cited as supporting evidence for the open question '
                        f'<a href="{e(u)}">{e(t)}</a>.</li>' for t, u in gap_hits)
        atlas_blocks.append(f"<h3>Open questions that cite this study</h3><ul>{items}</ul>")
    answer_hits = ANSWERS_BY_SID.get(sid, [])
    if answer_hits:
        items = "".join(f'<li>Discussed in the plain-language answer '
                        f'<a href="{e(u)}">{e(t)}</a>.</li>' for t, u in answer_hits)
        atlas_blocks.append(f"<h3>Answers that reference this study</h3><ul>{items}</ul>")
    # SEO P1 Ukol 8: related-by-shared-entity studies, see RELATED_BY_SID
    # above -- median inbound internal links per study page was 3 across a
    # 360-page corpus; this adds up to 4 more, chosen by topical overlap
    # rather than just chronological/alphabetical order.
    related_sids = [r for r in RELATED_BY_SID.get(sid, []) if r in by_sid and r != sid]
    if related_sids:
        items = "".join(
            f'<li><a href="/study/{e(r)}/">{e(by_sid[r].get("title") or r)}</a>'
            f' <span class="tier-why" style="display:inline;margin:0">'
            f'({e(by_sid[r].get("year") or "")})</span></li>' for r in related_sids)
        atlas_blocks.append(f"<h3>More studies on this topic</h3><ul>{items}</ul>")
    for les in ACADEMY_BY_SID.get(sid, []):
        atlas_blocks.append('<h3>Learn the biology</h3>'
                            '<p>Want to understand the biology behind this study? '
                            '&rarr; ' + f'<a href="{e(les["url"])}">{e(les["title"])}</a></p>')
        break
    if atlas_blocks:
        body.append("<h2>In the Atlas</h2>")
        body.extend(atlas_blocks)

    # 4) Abstract -- truncated, moved below "In the Atlas" (Ukol 2 item 5):
    # the full PubMed abstract is exactly the text Google was reading as
    # thin/duplicate content.
    if s.get("abstract"):
        snippet, truncated = _truncate_at_sentence(s["abstract"], 600)
        more = ""
        if truncated:
            if s.get("pmid"):
                more = (f' <a href="https://pubmed.ncbi.nlm.nih.gov/{e(s["pmid"])}/">'
                       f'Read the full abstract on PubMed &rarr;</a>')
            elif s.get("doi"):
                more = f' <a href="{e(src_url(s["doi"]))}">Read the full abstract &rarr;</a>'
        body.append(f'<div class="lv-hide-beginner"><h2>Abstract</h2>'
                    f'<p class="abstract">{e(snippet)}{more}</p></div>')

    # 5) Cite this record -- the ATLAS RECORD, not the original paper
    # (Ukol 2 item 6).
    apa, bibtex = _cite_block(sid, title, url)
    body.append('<h2>Cite this record</h2><pre class="cite">'
               + e(apa) + "\n\n" + e(bibtex) + "</pre>")

    body.append(f'<p><a class="cta" href="{SITE}/#view=studies">Open in the Atlas explorer</a></p>')

    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · <a href="{SITE}/browse/">Studies</a> · {e(sid)}'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("Studies", SITE + "/browse/"),
                        (sid, None)])
    robots = "noindex, follow" if noindex else "index, follow"
    # SEO P1 Ukol 4 -- see _short_title() docstring: <title> leads with
    # year + evidence tier instead of repeating the bare paper title.
    title_bits = [_short_title(title)]
    if s.get("year"):
        title_bits.append(f"({s['year']})")
    title_bits.append(f"— evidence {code}")
    page_title = " ".join(title_bits) + " | Oliver's mTOR Atlas"
    return url, shell(page_title, desc, url, [ld, bc],
                      "\n".join(body), crumb, active_tab="studies",
                      level_switch=True, robots=robots)


# ----------------------------------------------------------- entity pages ---

def entity_page(ent, studies_by_sid, all_entities, haspage):
    d = TYPE_DIR.get(ent["type"], "entity")
    slug = slugify(ent["name"])
    url = f"{SITE}/{d}/{slug}/"
    linked = [studies_by_sid[x] for x in ent["studies"] if x in studies_by_sid]
    linked.sort(key=lambda s: (["A - Systematic review", "B - Human", "C - Animal",
                                "D - Mechanistic/Review"].index(s["tier"])
                               if s.get("tier") in TIER_LABEL and s["tier"] in
                               ["A - Systematic review", "B - Human", "C - Animal",
                                "D - Mechanistic/Review"] else 9,
                               -(s.get("year") or 0)))

    counts = {}
    for s in linked:
        _c = tier_bits(s.get("tier"), s.get("pyramid"))[0]
        counts[_c] = counts.get(_c, 0) + 1

    syn = [x.strip() for x in re.split(r"[;\n]", ent.get("synonyms") or "")
           if x.strip() and not x.lower().startswith("pozn")]
    desc = (ent.get("desc") or
            f"{ent['name']} in the mTOR pathway: {len(linked)} curated studies, "
            f"labelled by the kind of study behind each finding.")[:300]

    ld = {"@context": "https://schema.org", "@type": "DefinedTerm",
          "name": ent["name"], "description": desc, "url": url,
          "inDefinedTermSet": {"@type": "DefinedTermSet",
                               "name": "Oliver's mTOR Atlas", "url": SITE + "/"}}
    if syn:
        ld["alternateName"] = syn
    if ent["name"] in EXTERNAL_IDS:
        ld["sameAs"] = EXTERNAL_IDS[ent["name"]]

    body = [f"<h1>{e(ent['name'])}</h1>",
            f'<p class="meta">{e(ent["type"])} · {len(linked)} studies in the Atlas'
            + (f' · also known as {e(", ".join(syn[:6]))}' if syn else "") + "</p>"]
    explain = entity_explain_for(ent["name"])
    if explain and ent.get("desc"):
        body.append(f'<p class="summary lv-student">{e(ent["desc"])}</p>')
        body.append(f'<p class="summary lv-beginner">{e(explain["beginner"])}</p>')
        body.append(f'<p class="summary lv-research">{e(explain["research"])}</p>')
    elif ent.get("desc"):
        body.append(f'<p class="summary">{e(ent["desc"])}</p>')

    body.append("<h2>Evidence at a glance</h2><table class=\"ev\">"
                "<tr><th>Evidence</th><th>What it means</th><th>Studies</th></tr>")
    for key, (code, label, colour, outlined) in (list(TIER_LABEL.items())
                                                 + [("Review", TIER_REVIEW)]):
        n = counts.get(code, 0)
        if code == "—" or n == 0:
            continue
        badge = tier_badge_by_bits(code, label, colour, outlined)
        body.append(f'<tr><td data-l="Evidence">{badge}'
                    f'</td><td data-l="Meaning">{e(label)}</td><td data-l="Studies">{n}</td></tr>')
    body.append("</table>")
    # 2026-09-07: `counts` is keyed by the DISPLAYED code (tier_bits above), so
    # since the S/H/A/M/R rename this test has to ask for S and H. It still read
    # "A"/"B" -- the old letters -- which after the rename means it was asking
    # "is there an ANIMAL study?" ("A" is now animal) and "is there a B?" (no
    # such code any more). Result on the live site: 6 entity pages declared no
    # human evidence while showing H or S in the table above the sentence, and 9
    # that genuinely have none were not warned. A false claim about the evidence
    # is the one kind of bug this project cannot ship.
    if not counts.get("S") and not counts.get("H"):
        body.append("<p><em>No direct human evidence in the Atlas for this entity yet – "
                    "everything below rests on animal or molecular work.</em></p>")

    body.append("<h2>Studies</h2><table class=\"st\">"
                "<tr><th>Study</th><th>Year</th><th>Evidence</th><th>Finding</th></tr>")
    for s in linked:
        body.append(
            f'<tr><td data-l="Study"><a href="/study/{e(s["sid"])}/">{e(s["sid"])}</a></td>'
            f'<td data-l="Year">{e(s.get("year") or "")}</td>'
            f'<td data-l="Evidence">{tier_badge(s.get("tier"), s.get("pyramid"))}</td>'
            f'<td data-l="Finding">{e((s.get("finding") or s.get("title") or "")[:200])}</td></tr>')
    body.append("</table>")

    # Sousední entity podle sdílených studií.
    shared = {}
    mine = set(ent["studies"])
    for o in all_entities:
        if o["id"] == ent["id"]:
            continue
        n = len(mine & set(o["studies"]))
        if n:
            shared[o["id"]] = (n, o)
    top = sorted(shared.values(), key=lambda kv: -kv[0])[:12]
    if top:
        chips = []
        for n, o in top:
            d2, s2 = TYPE_DIR.get(o["type"], "entity"), slugify(o["name"])
            count = f' <span style="color:var(--muted-count,#7C7569)">{n}</span>'
            if (d2, s2) in haspage:
                chips.append(f'<a href="/{d2}/{s2}/">{e(o["name"])}{count}</a>')
            else:
                chips.append(f'<span>{e(o["name"])}{count}</span>')
        body.append('<h2>Related entities</h2><div class="tags">'
                    + "".join(chips) + "</div>")

    body.append(f'<p><a class="cta" href="{SITE}/#view=map">Open in the Atlas explorer</a></p>')
    crumb = (f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · '
             f'<a href="{SITE}/browse/">{e(ent["type"])}</a> · {e(ent["name"])}')
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        (ent["type"], SITE + "/browse/"),
                        (ent["name"], None)])
    return url, d, slug, shell(f"{ent['name']} – evidence in the mTOR pathway | Oliver's mTOR Atlas",
                               desc, url, [ld, bc], "\n".join(body), crumb, active_tab="map",
                               level_switch=bool(explain and ent.get("desc")))


# ------------------------------------------------------- question/gap pages ---
# Added 2026-08-04. The "Open Questions" tab (knowledge gaps + testable
# hypotheses, atlas_data/gaps_baked.json) is the Atlas's most original
# content -- not an aggregated abstract, but synthesis a crawler can't get
# anywhere else. It lived only inside the JS SPA. FAQPage/Question schema is
# exactly the shape AI answer engines lift straight into a response, so this
# is the single highest-leverage GEO gap on the site.

# --- SEO P0 Ukol 11.4 (2026-09-02): answers->question backlinks (removal): the hand-picked pair above (2026-08-29) is now
# handled generally by ANSWER_GAP_BACKLINKS, defined earlier in this file
# alongside ANSWERS_BY_SID -- see gap_page() below. ---

GAP_TYPE_LABEL = {
    "Evidence desert": "No study yet tests this",
    "Contradiction / tension": "Studies point in different directions",
    "Mechanism-to-outcome gap": "Mechanism shown, outcome untested",
    "Human-endpoint gap": "No human trial endpoint yet",
}


def gap_page(g, studies_by_sid):
    # 2026-09-23: slug uz NENI odvozeny z title. Revize karet proti literature
    # prepsala dva nazvy (H8, H9), ktere tvrdily neco, co publikovane lidske
    # vysledky vyvratily -- ale URL musi zustat (R5). Kdo meni title, nemeni
    # adresu; pole `slug` je zamek. Totez dela [slug].astro ve V2.
    slug = g.get("slug") or slugify(g["title"])
    url = f"{SITE}/question/{slug}/"
    kind = GAP_TYPE_LABEL.get(g.get("type"), g.get("type") or "Open question")
    conf = g.get("conf")
    desc = (g.get("basis_beginner") or g.get("basis") or g["title"])[:300]

    qa = [
        ("What's the evidence gap?", g.get("basis_beginner") or g.get("basis") or ""),
        ("What changed since this question was written?", g.get("changed") or ""),
        ("What is still open?", g.get("open_now") or ""),
        ("What's the testable hypothesis?", g.get("hyp_beginner") or g.get("hyp") or ""),
        ("How could this be tested?", g.get("exp") or ""),
    ]
    ld = {"@context": "https://schema.org", "@type": "FAQPage",
          "mainEntity": [
              {"@type": "Question", "name": q,
               "acceptedAnswer": {"@type": "Answer", "text": _strip_tags(a)}}
              for q, a in qa if a]}

    body = [f"<h1>{e(g['title'])}</h1>",
            f'<p class="meta">{e(kind)}'
            + (f' · <abbr title="{e(CONF_TIP)}">editorial confidence</abbr> {e(round(conf*100))}%' if conf is not None else "")
            + (f' · evidence stands at: {e(g["tier"])}' if g.get("tier") else "")
            + f' · Atlas ID <code>{e(g["id"])}</code></p>']
    if conf is not None:
        body.append('<p class="meta">Editorial confidence is the curator\'s judgement of how likely the '
                    'hypothesis is to hold, given the studies in the Atlas. It is set by hand, not '
                    'computed from data, and it is not a calibrated probability.</p>')
    lv_needed = False
    if g.get("basis_beginner"):
        body.append(f'<h2>The gap</h2><p class="summary">{g["basis_beginner"]}</p>')
        if g.get("basis") and g["basis"] != g["basis_beginner"]:
            body.append(f'<p class="meta lv-hide-beginner"><em>Technical framing:</em> {e(g["basis"])}</p>')
            lv_needed = True
    elif g.get("basis"):
        body.append(f'<h2>The gap</h2><p class="summary">{e(g["basis"])}</p>')
    if g.get("changed"):
        body.append(f'<h2>What changed since this question was written</h2>'
                    f'<p>{e(g["changed"])}</p>')
    if g.get("open_now"):
        body.append(f'<h2>What is still open</h2><p>{e(g["open_now"])}</p>')
    if g.get("hyp_beginner"):
        body.append(f'<h2>The hypothesis</h2><p>{g["hyp_beginner"]}</p>')
        if g.get("hyp") and g["hyp"] != g["hyp_beginner"]:
            body.append(f'<p class="meta lv-hide-beginner"><em>Technical framing:</em> {e(g["hyp"])}</p>')
            lv_needed = True
    elif g.get("hyp"):
        body.append(f'<h2>The hypothesis</h2><p>{e(g["hyp"])}</p>')
    if g.get("exp"):
        body.append(f'<h2>How it could be tested</h2><p>{e(g["exp"])}</p>')

    links = [f'<a href="/study/{e(sid)}/">{e(sid)}</a>'
             for sid in g.get("studies") or [] if sid in studies_by_sid]
    if links:
        body.append(f'<h2>Related studies</h2><p>{" · ".join(links)}</p>')
    # 2026-09-29: historie uprav karty je oddelena od vedeckeho textu (pole
    # Revision_Log). Zustava verejna, ale sbalena, aby nelamala argument.
    # Zrcadlo: Atlas_v2/src/pages/question/[slug].astro a renderGaps v index.html.
    if g.get("revlog"):
        items = "".join(f"<li>{e(ln)}</li>" for ln in g["revlog"].splitlines() if ln.strip())
        body.append(f'<details class="revlog"><summary>Revision history</summary><ul>{items}</ul></details>')
    backlinks = ANSWER_GAP_BACKLINKS.get(slug, [])
    if backlinks:
        label = "Discussed in the plain-language answer" if len(backlinks) == 1 \
            else "Discussed in these plain-language answers"
        items = " · ".join(f'<a href="{e(u)}">{e(t)}</a>' for t, u in backlinks)
        body.append(f'<p class="meta">{label}: {items}</p>')
    body.append(f'<p><a class="cta" href="{SITE}/#view=questions">Open in the Atlas explorer</a></p>')

    crumb = (f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · '
             f'<a href="{SITE}/questions/">Open Questions</a> · {e(g["title"])}')
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("Open Questions", SITE + "/questions/"),
                        (g["title"], None)])
    return url, slug, shell(f"{g['title']} | Open Questions | Oliver's mTOR Atlas",
                            desc, url, [ld, bc], "\n".join(body), crumb, active_tab="questions",
                            level_switch=lv_needed)


# --------------------------------------------------------- author pages ---
# Added 2026-08-04. The five scientist bio cards (AUTHOR_BIOS in index.html)
# are hand-written narrative content -- exactly the kind of thing that signals
# authorship/expertise (E-E-A-T) to Google and gives an AI answer engine a
# citable source for "who discovered mTORC2" style questions. Until now they
# only rendered inside a JS modal (showAuthorBio()), invisible to a
# non-JS crawler. 2026-09-22: the ONLY source of truth is
# atlas_data/author_bios_baked.json. index.html no longer carries an inline
# AUTHOR_BIOS copy; the SPA fetches this same JSON at runtime (ensureAuthorBios).
# The inline copy had drifted to 98 bios against 232 here, because new bios
# were written only to this file and nothing checked the other one.

def build_author_index(studies):
    """Replicates buildAuthorsIndex() from index.html in Python: split each
    study's `authors` field on ';', strip trailing 'et al.'. Must stay in
    sync with the JS version or a name matches in the SPA but not here."""
    idx = {}
    for s in studies:
        # Jedno jmeno se v seznamu autoru jedne studie muze objevit vickrat
        # (dva ruzni lide "Hu Y" u HU2026). JS verze to hlida mnozinou
        # seenInStudy; bez ni se studie pocitala u autora dvakrat.
        seen = set()
        for part in (s.get("authors") or "").split(";"):
            name = re.sub(r"\s*et al\.?\s*$", "", part, flags=re.I).strip()
            if name and name not in seen:
                seen.add(name)
                idx.setdefault(name, []).append(s)
    return idx



def apply_author_allowlist(author_idx):
    """Orizne author_idx na studie, ktere doopravdy patri osobe medailonku.

    build_author_index() vyse kliuje autory retezcem "prijmeni + iniciala".
    U cinskych a korejskych jmen to sleva vice lidi do jednoho klice: faze 0
    (2026-09-10, disambiguace proti PubMedu) nasla 27 takovych klicu ze 136 a
    tri hotove medailonky, ktere kvuli tomu pripisovaly cloveku cizi praci.

    atlas_data/author_allowlist.json (pise sync_airtable.py z pole Bio_Studies
    v tabulce Authors) rika, ktere Study_ID patri te jedne osobe. Dve pravidla:
      * je-li allowlist neprazdny, plati misto indexu;
      * je-li klic oznacen jako nejednoznacny a allowlist prazdny, stranka se
        NESMI postavit -- vratime prazdny seznam a volajici ji preskoci.
    Chybejici soubor neni chyba: bake pak bezi jako pred fazi 0.

    Vraci dvojici (index, jmena_z_rozpadu). Druha polozka rika volajicimu,
    ktere klice jsou plna jmena vytazena zpod kolizniho klice -- potrebuje ji
    k poradi, aby duplicitni medailonek nepresal ten korpusovy.

    author_idx NEmenime pro ucely odkazu u studii -- ten musi zustat synchronni
    s buildAuthorsIndex() v index.html. Tahle funkce se pouziva jen pro
    medailonky a /authors/.
    """
    ap = os.path.join(DATA, "author_allowlist.json")
    if not os.path.exists(ap):
        print("atlas_data/author_allowlist.json chybí -- medailonky běží bez allowlistu")
        return author_idx
    allow = json.load(open(ap, encoding="utf-8"))
    AMBIG = ("Více lidí", "Vice lidi", "Chyba v datech")
    out, trimmed, blocked = {}, 0, []
    for key, studies in author_idx.items():
        rec = allow.get(key)
        if not rec:
            out[key] = studies
            continue
        ok = rec.get("studies") or []
        if ok:
            keep = [s for s in studies if s.get("sid") in set(ok)]
            if len(keep) != len(studies):
                trimmed += 1
            out[key] = keep
        elif rec.get("status") in AMBIG:
            blocked.append(key)
            out[key] = []
        else:
            out[key] = studies
    # Rozpad kolizniho klice na jednotlive lidi (pole people[] z faze 0).
    # Medailonek pro ne lezi pod PLNYM jmenem ("Jing Wang"), jenze author_idx
    # je klicovany "prijmeni + iniciala" -- pod plnym jmenem tedy nenajde nic
    # a stranka se nepostavi. Takhle zustalo 46 hotovych medailonku (mezi nimi
    # Sunghoon Kim, senior autor HAN2012) mimo web i mimo sitemapu.
    # Overeny seznam u kazdeho cloveka je prave ta chybejici vazba.
    # TOTEZ dela bioSids()/SPLIT_PERSON_SIDS v Atlas_v2/src/lib/data.ts. Kdyz
    # se meni jedno, musi se i druhe -- jinak se sitemapa rozejde s webem.
    split_names, split_added = set(), 0
    for key, rec in allow.items():
        parent = author_idx.get(key, [])
        for person in (rec.get("people") or []):
            name = person.get("name")
            sids = set(person.get("studies") or [])
            if not name or not sids:
                continue
            split_names.add(name)
            if name in out:
                continue
            mine = [s for s in parent if s.get("sid") in sids]
            if mine:
                out[name] = mine
                split_added += 1
    print("author allowlist: %d jmen v seznamu, %d oříznuto, %d zablokováno%s"
          % (len(allow), trimmed, len(blocked), (" (" + ", ".join(sorted(blocked)[:8]) + ")") if blocked else ""))
    print("author allowlist: %d medailonků navázáno přes rozpad kolizního klíče" % split_added)
    return out, split_names


def author_page(key, bio, studies):
    slug = slugify(bio["full"])
    url = f"{SITE}/author/{slug}/"
    desc = f"{bio['full']} ({bio['role']}) – publication timeline in Oliver's mTOR Atlas."[:300]

    ld = {"@context": "https://schema.org", "@type": "Person",
          "name": bio["full"], "description": bio["role"], "url": url}
    if bio.get("photo"):
        # JSON-LD image musi byt absolutni URL -- konzumenti schema.org
        # relativni cestu nerozresi, protoze strukturovana data ctou mimo
        # kontext stranky. <img src> nize relativni zustava. Doplneno
        # 2026-09-05 spolu s vytazenim base64 fotek do /img/people/.
        ld["image"] = (SITE + bio["photo"]) if bio["photo"].startswith("/") else bio["photo"]
    same_as = []
    # ORCID prvni: je to identifikator OSOBY, kdezto lab_url a bluesky casto
    # patri laboratori, ne tomu cloveku. Doplneno 20. 9. 2026, zdrojem je DOI
    # (Crossref byline nebo autoruv vlastni doi-self zaznam), ne shoda jmena.
    if bio.get("orcid"):
        same_as.append("https://orcid.org/" + bio["orcid"])
    if bio.get("lab_url"):
        same_as.append(bio["lab_url"])
    if bio.get("bluesky"):
        same_as.append("https://bsky.app/profile/" + bio["bluesky"].lstrip("@"))
    if same_as:
        ld["sameAs"] = same_as

    ordered = sorted(studies, key=lambda s: (s.get("year") or 0))
    body = [f"<h1>{e(bio['full'])}</h1>",
            f'<p class="meta">{e(bio["role"])}'
            + (f' · {bio["sub"]}' if bio.get("sub") else "") + "</p>"]
    if bio.get("photo"):
        cred = f'<div style="font-size:12px;color:var(--soft);margin:-12px 0 16px">{bio["credit"]}</div>' if bio.get("credit") else ""
        body.append(f'<img src="{e(bio["photo"])}" alt="{e(bio["full"])}" loading="lazy" '
                    f'style="max-width:220px;border-radius:4px;margin:0 0 6px" '
                    f'onerror="this.style.display=\'none\'">' + cred)
    for p in bio.get("story") or []:
        body.append(f"<p>{p}</p>")

    # 2026-09-15: lab_url/lab_name/bluesky have been sitting unused in
    # author_bios_baked.json for a couple dozen researchers -- baked in but
    # never rendered anywhere on the actual /author/ page. Surface them here
    # the same way oliver_page() already does for Oliver's own contact line,
    # but conditionally, since most of the 218 entries still lack them.
    extras = []
    if bio.get("orcid"):
        extras.append(f'ORCID: <a href="https://orcid.org/{e(bio["orcid"])}">{e(bio["orcid"])}</a>')
    if bio.get("lab_url"):
        extras.append(f'<a href="{e(bio["lab_url"])}">Lab website</a>')
    if bio.get("bluesky"):
        handle = bio["bluesky"].lstrip("@")
        bsky_url = f"https://bsky.app/profile/{handle}"
        extras.append(f'Bluesky: <a href="{e(bsky_url)}">{e(bio["bluesky"])}</a>')
    if extras:
        body.append(f'<p class="meta">{" &middot; ".join(extras)}</p>')

    if ordered:
        body.append("<h2>Milestones in the Atlas</h2>"
                    "<p class=\"meta\">A selection, not a full bibliography: only papers that "
                    "meet the Atlas <a href=\"/about/#how-a-study-gets-in\">inclusion criteria</a>.</p>"
                    "<table class=\"st\">"
                    "<tr><th>Study</th><th>Year</th><th>Evidence</th><th>Finding</th></tr>")
        for s in ordered:
            if not s.get("sid"):
                continue
            hl = (bio.get("highlights") or {}).get(s["sid"])
            finding = hl if hl else (s.get("finding") or s.get("title") or "")
            finding_html = finding if hl else e(finding[:220])
            body.append(
                f'<tr><td data-l="Study"><a href="/study/{e(s["sid"])}/">{e(s["sid"])}</a></td>'
                f'<td data-l="Year">{e(s.get("year") or "")}</td>'
                f'<td data-l="Evidence">{tier_badge(s.get("tier"), s.get("pyramid"))}</td>'
                f'<td data-l="Finding">{finding_html}</td></tr>')
        body.append("</table>")
    body.append(f'<p><a class="cta" href="{SITE}/#view=authors">Open in the Atlas explorer</a></p>')

    crumb = (f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · '
             f'<a href="{SITE}/authors/">Researchers</a> · {e(bio["full"])}')
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("Researchers", SITE + "/authors/"),
                        (bio["full"], None)])
    return url, slug, shell(f"{bio['full']} – {bio['role']} | Oliver's mTOR Atlas",
                            desc, url, [ld, bc], "\n".join(body), crumb, active_tab="authors")


# --------------------------------------------------------------- about page ---

# --- SEO P0 Ukol 11.3 (2026-09-02): /changelog/ ---
def changelog_page(studies):
    """Static /changelog/ page -- Ukol 11.3 (SEO P0 brief 2026-09-02): a
    public corrections log, requested by the 2026-08-23 audit as a missing
    E-E-A-T signal (a site that grades OTHER people's evidence should be
    checkable itself). Built from the same two changelog JSON files
    _load_record_dates() already reads for "Record last updated" -- one
    entry per correction: SID, which field changed, and the curator's own
    one-sentence reason (the `why` field), never the full old/new diff
    text (some of those run to several paragraphs and belong in the
    underlying audit docs, not a public list).

    Same date caveat as _load_record_dates(): neither changelog file
    carries a true per-entry date, only the audit-round association
    (2026-07-29 for both rounds currently on file) -- shown here as-is,
    flagged, not invented as a fake precise timestamp."""
    url = f"{SITE}/changelog/"

    ld = {"@context": "https://schema.org", "@type": "CollectionPage",
          "name": "Changes to the method | Oliver's mTOR Atlas", "url": url,
          "isPartOf": dict(DATASET_REF)}
    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · Changes to the method'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("Changes to the method", None)])

    # Methodology changes are a different kind of entry from a per-study
    # correction -- they change how EVERY record is read, so they are listed
    # first and by hand. Added 2026-09-07 with the evidence-code rename.
    #
    # Scope rule (decided 2026-09-12): this list is for changes to
    # methodology, or to how studies are processed or read as data --
    # e.g. a tiering/grading-system change, a change to how evidence is
    # classified or scored, a change to what counts as in/out of the
    # corpus. It is NOT for implementation bugs, rendering/display fixes,
    # or anything where the underlying method and data were already
    # correct and only the presentation lagged behind (e.g. a palette or
    # tooltip not reaching the static pages). Those belong in commit
    # messages / build handover docs, not here.
    method_changes = [
        ("2026-12-09",
         "Human evidence is counted three ways",
         "One number used to mix studies done in people, animal or cell studies "
         "that also used patient samples, and human studies that contradict a "
         "link. /evidence/audit/ now counts them separately. Human relevance "
         "also gained a grade for links tested in people without a benefit "
         "shown, so such a link no longer reads as untested."),
        ("2026-12-01",
         "Each study states which inclusion rule it meets, and why",
         "The rules were public, but a reader could not see which one let a "
         "given study in. Each study page now names the rule (IN1 to IN5) with "
         "a short reason in its At a glance table. About one study in ten is "
         "marked borderline and waits for my review; those show no reason yet."),
        ("2026-11-25",
         "\u201cConsensus\u201d means agreement in the literature",
         "An external audit read the consensus label as replication inside this "
         "corpus. It means agreement in the field. How thin the Atlas itself is "
         "on a link is shown separately, by the single-study tag and on "
         "/evidence/audit/."),
        ("2026-10-31",
         "Part of the screening is now logged",
         "Searches for registered trials and preprints record every decision "
         "with its reason at /about/screening/. The daily screen of new papers "
         "and the retrospective passes still keep no per-candidate record, so no "
         "overall exclusion count is quoted."),
        ("2026-10-18",
         "One-off pass adding foundational papers",
         "Older work was thin wherever a branch had not been revisited. A pass "
         "branch by branch took the corpus from 449 to 518 records, mostly "
         "papers from 1997 to 2018, selected and graded by the same rules. It "
         "was a single catch-up, not a new update rate."),
        ("2026-10-10",
         "Associations are no longer drawn as causal arrows",
         "Some links rest on a correlation, for example between mTORC1 activity "
         "and a cancer outcome, but were drawn and worded as activation. They "
         "now have no arrowhead and read “associated with”, because no "
         "study tested the direction."),
        ("2026-10-10",
         "AI-extracted findings show whether a person has checked them",
         "Dose, sample size and effect size are extracted from papers with AI "
         "help. Each study page now says so and shows whether the numbers were "
         "checked against the paper, and by whom."),
        ("2026-10-10",
         "Claims of “first”, “only” or “never” must name their limit",
         "An audit found such claims that published work contradicted. They are "
         "now limited to this corpus or to what the authors report, and a build "
         "check flags any that are not."),
        ("2026-09-23",
         "Open Questions rewritten against human results",
         "A check found cards saying something had never been tested in humans "
         "when trials existed. Each card now says what evidence it stands on, "
         "what has changed since it was written, and what is still open. Older "
         "wording is kept in a revision history."),
        ("2026-09-14",
         "Inclusion criteria rewritten to match the corpus",
         "The rules asked for systematic reviews or large trials, which the "
         "corpus never followed. The rule is now the strongest evidence "
         "available for the claim. A DOI or trial number is enough without a "
         "PMID, and narrative reviews have their own rule. The rules are "
         "numbered IN1 to IN5 and EX1 to EX4."),
        ("2026-09-13",
         "The corpus audits itself in public",
         "Two pages report its weak spots: /evidence/audit/ shows how much of "
         "the evidence is human and how many links rest on one study, and "
         "/pathway/timing/ records under what dosing and for how long each "
         "finding was measured."),
        ("2026-09-07",
         "Evidence codes A to D replaced by S, H, A, M and R",
         "A lettered ladder reads like a school grade, and most of the corpus "
         "sat at the bottom letter, including the work that established the "
         "pathway. The new codes name the system a finding comes from, and "
         "reviews have their own code. No study was re-graded. The change "
         "followed a public comment from Prof. Brendan Manning."),
        ("2026-08-03",
         "Statements labelled as fact, interpretation or hypothesis",
         "Absolute wording was replaced by wording that names its limit, and "
         "“Gaps and Hypotheses” became Open Questions."),
        ("2026-07-29",
         "External review: a citation must carry its claim",
         "The review checked all 93 pathway links and found no wrong sign, but "
         "16 other problems, mostly citations that did not support their claim. "
         "Confidence was split into three judgements (mechanism, relevance to "
         "humans, consensus). Relevance to humans is now derived from the cited "
         "studies, which lowered it for 29 of 100 links."),
    ]
    method_html = "".join(
        f'<tr><td data-l="Date">{e(d)}</td>'
        f'<td data-l="Change"><strong>{e(t)}</strong></td>'
        f'<td data-l="Why">{e(w)}</td></tr>'
        for d, t, w in method_changes)

    body = f"""<h1>Changes to the method</h1>
<p class="summary">What changed in how studies are selected,
graded or read, newest first, each with its date and reason.</p>

<table class="st"><tr><th>Date</th><th>Change</th><th>Why</th></tr>
{method_html}</table>
<p><a class="cta" href="{SITE}/about/">About &amp; Methodology</a></p>
"""
    return url, shell(
        "Changes to the method | Oliver's mTOR Atlas",
        "Changes to how Oliver's mTOR Atlas selects, grades and reads "
        "evidence, each with its date and the reason -- a public "
        "accountability log.",
        url, [ld, bc], body, crumb, active_tab=None)


def pathway_page(model, entities, haspage):
    """Static /pathway/ page -- Ukol 5 (SEO P0 handover 2026-09-04): the
    interactive pathway map (SPA #view=map) is a canvas-drawn diagram --
    zero indexable text for a crawler that doesn't execute JS. This page
    is NOT a second copy of the diagram; it's the same underlying model
    (pathway/model.json, read-only, generated by build_pathway_model.py)
    written out as prose + a full reference table, so the mechanistic
    content the SPA already has becomes crawlable.

    Deliberately ONE page, not two: an earlier draft split this into
    /pathway/ (routes) and /mechanism/ (interaction table), but the data
    model doesn't distinguish the two -- a route IS a curated walk through
    a subset of the interaction table. Splitting them would mean a second
    thin page and a false distinction; Petr agreed (2026-09-05) to keep it
    as one page, same shape as changelog_page(studies).

    `model` is pathway/model.json's already-parsed dict. `entities` /
    `haspage` are the same objects main() already builds for every other
    page -- reused here so node links point at real entity pages (never a
    404), via the same ent_ref() every other page uses."""
    url = f"{SITE}/pathway/"
    entities_by_name = {x["name"]: x for x in entities}
    node_id_to_entity = {v: k for k, v in ENTITY_NAME_TO_NODE_ID.items()}
    # model.json's best_tier is the stored INTERNAL letter (A-D), not a
    # display code -- translate before it reaches a reader.
    tier_display = {k.strip()[0]: v for k, v in TIER_LABEL.items()}

    def node_link(node_id):
        name = node_id_to_entity.get(node_id, node_id)
        ent = entities_by_name.get(name)
        if ent:
            return ent_ref(ent, haspage)
        return f'<span>{e(node_id)}</span>'

    counts = model["meta"]["counts"]

    # ---- 11 guided "routes", each a narrated walk through a subset of
    # the interaction graph -------------------------------------------
    toc_items = []
    route_html = []
    for r in model["routes"]:
        rid = "route-" + slugify(r["id"])
        toc_items.append(f'<li><a href="#{rid}">{e(r["name"])}</a></li>')
        j = r.get("journey", {}) or {}
        steps_html = []
        for n, st in enumerate(r.get("steps", []), 1):
            iid = st.get("interaction", "")
            anchor = "int-" + slugify(iid)
            matters = st.get("matters", "")
            matters_html = f'<p class="summary">{e(matters)}</p>' if matters else ""
            steps_html.append(f"""<li class="step">
<p class="step-what"><strong>{n}. {e(st.get("what", ""))}</strong>
<a class="step-jump" href="#{anchor}">mechanism &darr;</a></p>
<p>{e(st.get("why", ""))}</p>
<p><em>{e(st.get("changed", ""))}</em> {e(st.get("consequence", ""))}</p>
<p class="tier-why">Certainty: {e(st.get("certainty", ""))}</p>
{matters_html}</li>""")
        bt = j.get("breakthrough") or {}
        bt_html = ""
        if bt.get("sid"):
            bt_html = (f'<p><strong>Key paper:</strong> '
                       f'<a href="{SITE}/study/{e(bt["sid"])}/">{e(bt["sid"])}</a>'
                       f' &mdash; {e(bt.get("why", ""))}</p>')
        story = r.get("story") or e(r.get("summary", ""))
        route_html.append(f"""<section class="route-block" id="{rid}">
<h2>{e(r["name"])}</h2>
<p class="meta">{e(r.get("territory", ""))}</p>
<p class="summary">{e(j.get("question", r.get("summary", "")))}</p>
<p>{story}</p>
<ol class="step-list">
{"".join(steps_html)}
</ol>
{bt_html}
<p class="tier-why"><strong>Evidence base:</strong> {e(j.get("evidence", ""))}</p>
<p class="tier-why"><strong>Still unresolved:</strong> {e(j.get("unknowns", ""))}</p>
</section>""")

    # ---- full reference table of all interactions ----------------------
    rows = []
    for i in model["interactions"]:
        ev = i.get("evidence", {}) or {}
        best_raw = ev.get("best_tier", "\u2014")
        best_bits = tier_display.get(str(best_raw).strip()[:1])
        best_badge = (tier_badge_by_bits(*best_bits) if best_bits
                      else f'<span class="tier out">{e(best_raw)}</span>')
        supporting = ev.get("supporting", []) or []
        study_links = ", ".join(
            f'<a href="{SITE}/study/{e(sid)}/">{e(sid)}</a>' for sid in supporting) or "—"
        conflicting = ev.get("conflicting") or []
        conflict_note = (f' <span class="tier-why">(conflicting: '
                          f'{", ".join(e(s) for s in conflicting)})</span>'
                          if conflicting else "")
        mech = i.get("mechanism", "")
        mech_beginner = i.get("mechanism_beginner") or mech
        rows.append(f"""<tr id="int-{slugify(i["id"])}">
<td data-l="Source">{node_link(i["source"])}</td>
<td data-l="Effect">{e(_effect_label(i))}</td>
<td data-l="Target">{node_link(i["target"])}</td>
<td data-l="Type">{e(i.get("type", ""))}</td>
<td data-l="Mechanism"><span class="lv-beginner">{e(mech_beginner)}</span>\
<span class="lv-student">{e(mech)}</span>\
<span class="lv-research">{e(mech)}</span></td>
<td data-l="Evidence">{best_badge}</td>
<td data-l="Studies">{study_links}{conflict_note}</td>
</tr>""")

    table_html = ("""<table class="st int-table"><tr><th>Source</th><th>Effect</th>
<th>Target</th><th>Type</th><th>Mechanism</th><th>Evidence</th><th>Studies</th></tr>"""
                  + "".join(rows) + "</table>")

    ld = {"@context": "https://schema.org", "@type": "CollectionPage",
          "name": "The mTOR pathway map | Oliver's mTOR Atlas", "url": url,
          "isPartOf": dict(DATASET_REF)}
    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · Pathway map'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"), ("Pathway map", None)])

    body = f"""<h1>The mTOR pathway, node by node</h1>
<p class="summary">The same curated model behind the Atlas's interactive
pathway map ({counts["nodes"]} nodes, {counts["interactions"]} interactions,
{counts["routes"]} guided routes, {counts["loops"]} feedback loops), written
out as text: eleven guided walks through the network, each followed by the
full interaction reference table below.</p>
<p><a class="cta" href="{SITE}/#view=map">Open the interactive pathway map
&rarr;</a></p>
<p><strong>Guided routes:</strong></p>
<ol>{"".join(toc_items)}</ol>
{"".join(route_html)}
<h2 id="interactions">All {counts["interactions"]} interactions</h2>
<p class="summary">Every modelled interaction in the network: source,
direction of effect, target, mechanism, the closest-to-human evidence behind
it, and the studies that support it. Rows are the same interactions the
eleven routes above walk through, cross-referenced by each step's
&quot;mechanism&quot; link.</p>
{table_html}
"""
    extra_css = """
.route-block{margin-top:38px}
.step-list{padding-left:0;list-style:none}
.step-list .step{margin-bottom:16px;padding-left:16px;border-left:2px solid var(--line)}
.step-what{margin-bottom:4px}
.step-jump{font-size:12px;margin-left:8px;white-space:nowrap}
table.int-table{font-size:13px}
table.int-table td[data-l="Mechanism"]{max-width:420px}
"""
    return url, shell(
        "The mTOR pathway, node by node | Oliver's mTOR Atlas",
        f"All {counts['nodes']} nodes and {counts['interactions']} interactions "
        "of the curated mTOR pathway model, as eleven guided routes plus a full "
        "evidence-graded interaction table -- the static, crawlable form of the "
        "Atlas's interactive pathway map.",
        url, [ld, bc], body, crumb, active_tab="map", level_switch=True,
        extra_css=extra_css)


def events_page(events):
    """Static /events/ page -- Ukol 5 (SEO P0 handover 2026-09-04): the
    Timeline tab's conference/meeting list (#eventsView in index.html) is
    filled by renderEvents() at JS runtime. prerender_tabs.js already bakes
    that same HTML statically into index.html so a crawler sees something
    there, but it's still one collapsed-by-default tab inside a single-page
    app, with no URL of its own to link to or cite. This page is the same
    atlas_data/events_baked.json content at its own indexable address,
    always fully expanded -- no accordion JS -- the opposite of the SPA's
    click-to-expand list, on purpose: nothing here needs to be interactive
    for a page whose whole point is to be read by a crawler in one pass."""
    url = f"{SITE}/events/"
    today = datetime.date.today().isoformat()

    def block(ev):
        auth = ""
        if ev.get("authors"):
            auth = (f'<p class="tier-why"><strong>Speakers in the Atlas '
                    f'(authors):</strong> {e(", ".join(ev["authors"]))}</p>')
        st = ev.get("student") or {}
        student = ""
        if st.get("access") and (ev.get("end") or "") >= today:
            student = (f'<p class="tier-why"><strong>Students:</strong> '
                       f'{e(st["access"])}. {e(st.get("detail", ""))}</p>')
        return f"""<article class="ev-block">
<h3>{e(ev.get("name", ""))}</h3>
<p class="meta">{e(ev.get("dates", ""))} &middot; {e(ev.get("city", ""))}, \
{e(ev.get("country", ""))} &middot; {e(ev.get("venue", ""))}</p>
<p>{e(ev.get("desc", ""))}</p>
<p class="tier-why"><strong>Why it matters for mTOR:</strong> {e(ev.get("mtor", ""))}</p>
<p class="tier-why"><strong>Organizers:</strong> {e(ev.get("organizers", ""))}</p>
<p class="tier-why"><strong>Speakers:</strong> {e(ev.get("speakers", ""))}</p>
{student}{auth}<p><a href="{e(ev.get("url", ""))}" target="_blank" rel="noopener">Conference site &rarr;</a></p>
</article>"""

    upcoming = sorted([ev for ev in events if (ev.get("end") or "") >= today],
                       key=lambda ev: ev.get("start", ""))
    past = sorted([ev for ev in events if (ev.get("end") or "") < today],
                  key=lambda ev: ev.get("start", ""), reverse=True)

    sections = []
    if upcoming:
        sections.append(f'<h2>Upcoming ({len(upcoming)})</h2>'
                         + "".join(block(ev) for ev in upcoming))
    if past:
        # A meeting that has happened is not dropped, only filed under its year:
        # the Past list is split into per-year subheadings, newest first, so it
        # stays readable as the history grows. Upcoming stays one chronological
        # run -- a year heading would sort nothing there.
        sections.append(f'<h2>Past ({len(past)})</h2>')
        years = sorted({(ev.get("start") or "")[:4] for ev in past
                        if (ev.get("start") or "")}, reverse=True)
        for year in years:
            in_year = [ev for ev in past
                       if (ev.get("start") or "").startswith(year)]
            sections.append(f'<h3 class="ev-year">{e(year)} '
                             f'<span>({len(in_year)})</span></h3>'
                             + "".join(block(ev) for ev in in_year))
        undated = [ev for ev in past if not (ev.get("start") or "")]
        if undated:
            sections.append('<h3 class="ev-year">Undated</h3>'
                             + "".join(block(ev) for ev in undated))

    ld = {"@context": "https://schema.org", "@type": "CollectionPage",
          "name": "mTOR conferences & meetings | Oliver's mTOR Atlas", "url": url,
          "isPartOf": dict(DATASET_REF)}
    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · Events'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"), ("Events", None)])

    body = f"""<h1>mTOR conferences &amp; meetings</h1>
<p class="summary">{len(events)} conferences and scientific meetings relevant
to mTOR, autophagy, nutrient sensing and longevity research, each rated for
how directly it bears on the pathway this Atlas curates. See also the
<a href="{SITE}/#view=lineage">interactive timeline</a>, which places these
events alongside the Atlas's own study corpus.</p>
{"".join(sections)}
"""
    extra_css = """
h3.ev-year{font-family:var(--font-mono);font-size:13px;letter-spacing:.09em;
  margin:30px 0 16px;font-weight:600}
h3.ev-year span{font-weight:400;color:var(--soft)}
.ev-block{margin:0 0 28px;padding-bottom:22px;border-bottom:1px solid var(--line)}
.ev-block:last-child{border-bottom:none}
.ev-block h3{margin:0 0 6px;font-size:18px}
"""
    return url, shell(
        "mTOR conferences & meetings | Oliver's mTOR Atlas",
        f"{len(events)} conferences and scientific meetings relevant to mTOR, "
        "autophagy and longevity research, each rated for relevance to the "
        "pathway -- upcoming and past, with organizers, speakers and dates.",
        url, [ld, bc], body, crumb, active_tab="lineage", extra_css=extra_css)


# Oliverův věk se počítá při buildu z data narození (13. 11. 2010, pražský
# čas), aby /about/ a role v bio nezastarávaly. Stejné pravidlo jako
# oliverAge() v Atlas_v2/src/lib/data.ts.
OLIVER_BIRTH = datetime.date(2010, 11, 13)


def oliver_age(today=None):
    if today is None:
        try:
            from zoneinfo import ZoneInfo
            today = datetime.datetime.now(ZoneInfo("Europe/Prague")).date()
        except Exception:
            today = datetime.date.today()
    b = OLIVER_BIRTH
    return today.year - b.year - ((today.month, today.day) < (b.month, b.day))


def about_page(studies, entities, bio=None):
    """Statická /about/ stránka -- přidáno 2026-08-23 v reakci na audit finding
    (SEO_GEO_AUDIT.md §14): AI systém nebo skeptický čtenář, co přistane na
    /study/... nebo /answers/... ze search výsledků, neměl žádný STATICKÝ odkaz
    vysvětlující kdo je Oliver, proč věřit hodnocení důkazů od středoškoláka,
    jaká je politika oprav, ani jak projekt kontaktovat -- ta stránka existovala
    jen jako SPA view ({SITE}/#view=about), neviditelná pro crawlery bez JS,
    tedy přesně ty, kvůli kterým celá fáze 6 (build_pages.py) existuje.

    Obsah je věcně převzatý z existujícího AUTHOR_BIOS / About tabu v index.html
    (abProjectPane/abMethodologyPane/abAuthorPane) -- nic tu není nové ani
    vymyšlené, jen zpřístupněné bez JS. Počty studií/entit se počítají ze
    stejných dat jako zbytek buildu (`studies`, `entities`), NE napsané ručně --
    přesně to, co se pokazilo u "about 275 studies" bugu, co tenhle audit
    našel a opravil (viz DATASET_REF výše). Kontrolní poznámka: SPA text v
    Methodology panelu ("corpus size currently 283") je STEJNÝ typ zastaralého
    čísla -- žádané tady, ale mimo rozsah tohohle patche (je to v index.html,
    ne v datech, které tenhle skript čte); stojí za samostatnou opravu."""
    url = f"{SITE}/about/"
    n_studies = len(studies)
    n_entities = len(entities)
    n_entity_pages = sum(1 for x in entities if len(x["studies"]) >= PAGE_THRESHOLD)

    ld_about = {
        "@context": "https://schema.org", "@type": "AboutPage",
        "name": "About Oliver's mTOR Atlas", "url": url,
        "mainEntity": dict(DATASET_REF),
        "author": {
            "@type": "Person", "name": "Oliver Barton",
            "jobTitle": "Creator & Curator",
            "description": "High school student in Prague, Czech Republic, "
                            "curating an evidence-graded database of mTOR "
                            "pathway research.",
        },
    }
    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · About &amp; Methodology'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("About & Methodology", None)])

    # 2026-09-27: Oliver's research focus zila kratce primo tady jako sekce
    # (#research-focus) -- Petr chtel misto toho VLASTNI stranku v About
    # submenu, ne kotvu v prostred jineho dokumentu (stejny duvod, proc uz
    # drive dostala vlastni stranku Methodology, viz split_methodology()
    # v Atlas_v2/scripts/sync_prose.py). Stranka je proto jen ve V2:
    # Atlas_v2/src/pages/about/research-focus/index.astro, cte primo
    # oliver_bio_baked.json (stejny zdroj jako tady) -- V1 na ni jen odkazuje
    # absolutni URL, takze zadny soubor tu chybet nemusi (K9 v verify_parity.py
    # kontroluje jen V1 -> V2 smer).
    research_focus_html = ""
    if bio:
        research_focus_html = (
            f'\n<p><a href="{SITE}/about/research-focus/">My research focus &rarr;</a> '
            f'&mdash; the studies I am watching most closely right now, the frontier questions '
            f'they grow out of, and clinical trials or preprints not yet in the graded corpus.</p>\n')

    body = f"""<h1>About Oliver's mTOR Atlas</h1>
<p class="summary">A curated, evidence-graded database of mTOR pathway
research -- {n_studies} studies and {n_entities} cross-linked entities
({n_entity_pages} with their own page), each claim traced to a primary
source and labelled by the kind of study behind it. Here I explain who I
am, how a study earns a place, what those labels do and don't guarantee,
and how to report an error.</p>

<h2>What this is</h2>
<p>Oliver's mTOR Atlas is a narrow, hand-curated corpus -- not an attempt
to index all of PubMed's roughly sixty thousand mTOR-related records, but
a set small enough that I can read, grade and defend every entry, and then
connect them, by hand or with AI assistance, into a knowledge graph of genes,
drugs, diseases and outcomes. Every claim carries an explicit
evidence label naming the system it was established in (S = synthesis of
human data, H = human study, A = animal model, M = molecular/in-vitro,
R = review), together with the boundary conditions that claim was
established under -- species, sex, tissue, dose, nutrient state, duration --
because that is where a finding stops being general. I deliberately keep
negative results -- studies where a popular longevity compound did
<em>not</em> extend lifespan -- as visible as positive findings, and I
name what has not been tested at all.</p>

<h2>Who curates it</h2>
<p><strong><a href="{SITE}/author/oliver-barton/">Oliver Barton</a></strong> -- Creator &amp; Curator, Prague, Czech
Republic, age {oliver_age()}. I am a high school student with a self-directed
research interest in mTOR signaling and evidence-based science curation.
I am building the Atlas to be the structured resource I wished existed when
I started reading primary literature on the pathway: studies, mechanisms
and honest evidence grades held side by side, rather than scattered across
review articles.</p>
<p>There is no editorial board and no second reviewer, so every decision
here is mine.</p>
<p><strong>Contact:</strong> Bluesky <a href="https://bsky.app/profile/oliver-barton.bsky.social">@oliver-barton.bsky.social</a>.</p>
{research_focus_html}
<h2 id="how-a-study-gets-in">How a study gets in</h2>
<p>Every study passes through the same four steps before it's added:</p>
<ol>
<li><strong>Source</strong> -- candidates are found via PubMed, prioritizing
landmark discovery papers, systematic reviews and large human RCTs over
secondary commentary; bioRxiv supplies preprints (always flagged as such,
never treated as equivalent to peer-reviewed work), and ClinicalTrials.gov
supplies ongoing human trials. Each new issue of
<a href="https://biomed.news/bims-auttor">bims-auttor</a> -- the weekly
"Autophagy and mTOR" reading list on <a href="https://biomed.news/">biomed.news</a>,
selected by Viktor Korolchuk at Newcastle University -- is screened here
as well: a reading queue, not an inclusion criterion, since an item still
has to clear the same bar as anything else on this page.</li>
<li><strong>Verify</strong> -- each citation's PMID, DOI, year and journal
are confirmed against PubMed's own metadata before the entry is written;
no citation is added from memory alone.</li>
<li><strong>Label</strong> -- the study gets an evidence code naming the
system the claim actually rests on (S/H/A/M/R), not a mark for how good it
is. Until September 2026 these codes ran A&ndash;D; they were renamed
because a lettered ladder is read as a school grade however it is
captioned, and that quietly devalued molecular work that the pathway was
built on. See the <a href="{SITE}/changelog/">changelog</a>.</li>
<li><strong>Link</strong> -- the genes, drugs and outcomes the study
mentions are connected to it in the graph, so the same paper surfaces
wherever any of its subjects is explored.</li>
</ol>
<p>Every DOI resolves to the publisher's own page (Nature, Cell, Science,
NEJM, Lancet and others), so any claim traces back to the original paper
in one click.</p>

<h2>Inclusion &amp; exclusion criteria</h2>
<p>A candidate enters the corpus if it does at least one of these five
things.</p>
<ol>
<li><strong>IN1 &middot; Landmark mechanism</strong> -- establishes a
mechanism in mTOR biology that the rest of the field builds on.</li>
<li><strong>IN2 &middot; Best available human evidence</strong> -- supplies
the strongest human evidence that exists for a claim. The ladder runs
systematic review (S), then randomised trial (H), then observational human
study (H). A small trial qualifies when nothing stronger exists; its size
and limits are then recorded in the study's own sample-size and limitations
fields rather than left for the reader to guess at.</li>
<li><strong>IN3 &middot; Pathway coverage</strong> -- fills a pathway node
that would otherwise have no supporting study, using representative animal
(A) or mechanistic (M) work.</li>
<li><strong>IN4 &middot; Negative or null result</strong> -- reports a
result that failed, or a relationship that was tested and not found.
Included deliberately, since a database that only shows what worked
misrepresents the actual state of the science.</li>
<li><strong>IN5 &middot; Synthesis anchor</strong> -- an authoritative
review (R), used for orientation and framing. A review never stands as the
only evidence behind a causal edge.</li>
</ol>
<p>A candidate is left out if any one of these holds.</p>
<ol>
<li><strong>EX1 &middot; Not a study</strong> -- secondary commentary,
editorial or news piece rather than a primary study or review.</li>
<li><strong>EX2 &middot; Adds nothing</strong> -- duplicates a pathway node
already covered by a stronger study and makes no new claim.</li>
<li><strong>EX3 &middot; Unverifiable metadata</strong> -- no persistent
identifier that resolves to the source's own record: a PMID, a DOI, or an
NCT number for a registered trial. PubMed is the first check, not the only
one; papers awaiting indexing, preprints and registry entries are verified
at their own source.</li>
<li><strong>EX4 &middot; Incidental to mTOR</strong> -- mTOR measured as one
readout among many in a paper about something else.</li>
</ol>
<p><strong>Markers, not grades.</strong> Preprints (PP) and registered
trials (RT) are admitted only as the best available evidence for a claim,
and carry the PP or RT marker instead of an S/H/A/M/R code. A code names
the kind of study; it is not a quality score.</p>

<h2>What this doesn't guarantee</h2>
<p>An honest limitation, now partly addressed. Since 31 October 2026 one
part of the search keeps a dated record of what it examined and why each
candidate was taken in or turned down: the scan for registered trials and
preprints, published as the screening log under About.
The rest of the selection -- the daily screen of new papers, and the
retrospective passes that added foundational work -- leaves no record per
candidate. So no overall exclusion count can be quoted or inferred, and an
empty space in the log does not mean nothing was turned down. That remains
a real weakness compared with a systematic review, where the screening flow
is itself evidence that the search was unbiased. Selection is still a
judgement call made paper by paper by one curator, and it is auditable from
the outside only for the scope the log covers. The Atlas should be read as a
curated reading list with grades attached, not as a systematic review of the
mTOR literature. Extending the log to the daily screen is a planned change.</p>
<p><strong>Who reviews the selection:</strong> one person, the curator.
There is no second reviewer or independent adjudication of borderline
calls -- the usual safeguard against a single reader's blind spots is
absent.</p>

<h2>How often it updates</h2>
<p>An automated job screens PubMed for new candidate mTOR studies and
relevant conferences once daily, but the <em>corpus</em>
changes only when a human accepts a candidate -- typically a handful of
papers a month, sometimes none. Deliberate catch-up passes over older
literature are the exception: they can add dozens of records at once,
and each one is dated and described at
<a href="{SITE}/changelog/">/changelog/</a> (the largest so far, in
October 2026, added 66 papers from 1997 to 2018). The exact snapshot of the live corpus
(timestamp, dataset version and source commit) is published in the
machine-readable metadata at <a href="{SITE}/api/v1/meta.json">/api/v1/meta.json</a>,
and every count on this site, including the ones above, is computed from
that snapshot rather than typed in by hand. The date in each page footer
is when that page was last rebuilt, so it can be earlier than the snapshot
if the page's content did not change.</p>

<h2 id="corrections-log">Changes to the method</h2>
<p>Every change to the method itself (how studies are selected, graded or read), with its date and the reason, is public at <a href="{SITE}/changelog/">/changelog/</a>.</p>

<h2>License &amp; reuse</h2>
<p>Content is <a href="https://creativecommons.org/licenses/by/4.0/">CC BY
4.0</a> -- free to cite and reuse with attribution to "Oliver's mTOR
Atlas". The dataset is archived and citable via Zenodo, concept DOI
<a href="https://doi.org/10.5281/zenodo.22059963">10.5281/zenodo.22059963</a>.
Full identifiers, registrations (including <a href="https://bio.tools/olivers_mtor_atlas">bio.tools</a>,
<a href="https://fairsharing.org/8905">FAIRsharing</a>,
<a href="https://ngdc.cncb.ac.cn/databasecommons/database/id/10866">Database Commons</a>
and <a href="https://scicrunch.org/resolver/RRID:SCR_028924">SciCrunch</a>, RRID:SCR_028924)
and a ready-to-use citation are on the <a href="{SITE}/data/">Data &amp; Citation</a> page.</p>
"""
    return url, shell(
        "About & Methodology | Oliver's mTOR Atlas",
        f"Who curates Oliver's mTOR Atlas, how studies are selected and "
        f"evidence-graded, what the grading doesn't guarantee, and how to "
        f"report a correction.",
        url, [ld_about, bc], body, crumb, active_tab="about")


# --- SEO P0 Ukol 3 (2026-09-02): /data/ download section -- html fragment ---
def _export_files_html():
    """<ul> of data/exports/*.csv|json from manifest.json (same file
    _load_export_distribution() reads for DATASET_REF) -- human-readable
    counterpart to that machine-readable JSON-LD list, one source of
    truth for both."""
    p = os.path.join(HERE, "data", "exports", "manifest.json")
    if not os.path.exists(p):
        return ("<p><em>Exports are generated at build time and were not "
                "present in this build.</em></p>\n")
    try:
        manifest = json.load(open(p, encoding="utf-8"))
    except Exception:
        return ""
    items = []
    for m in manifest:
        kb = m["contentSize"] / 1024
        items.append(f'<li><a href="{m["contentUrl"]}">{m["name"]}</a> '
                     f'({m["encodingFormat"]}, {kb:.0f} KB)</li>')
    return "<ul>" + "".join(items) + "</ul>\n"


def data_page(studies, entities):
    """Static /data/ page -- added 2026-08-29 at Petr's request: one page
    that states, in plain HTML (no JS, no clicking through /about/,
    CITATION.cff, README.md and the JSON-LD separately), the handful of
    machine-checkable facts a registry reviewer, citation manager, or AI
    agent needs about the Atlas AS A DATASET: that it is registered with
    bio.tools, its dataset DOI, the curator's ORCID, its
    license, and exactly how to cite it. None of this is new information --
    it already lives in DATASET_REF's JSON-LD, /about/'s "License & reuse"
    section, README.md and CITATION.cff -- this page is the single
    human-readable place that puts it all together."""
    url = f"{SITE}/data/"
    n_studies = len(studies)
    year = datetime.date.today().year

    ld_dataset = dict(DATASET_REF)
    ld_dataset["identifier"] = [
        {"@type": "PropertyValue", "propertyID": "DOI",
         "value": "10.5281/zenodo.22059963",
         "url": "https://doi.org/10.5281/zenodo.22059963"},
        {"@type": "PropertyValue", "propertyID": "bio.tools",
         "value": "olivers_mtor_atlas",
         "url": "https://bio.tools/olivers_mtor_atlas"},
        {"@type": "PropertyValue", "propertyID": "FAIRsharing",
         "value": "FAIRsharing.org8905",
         "url": "https://fairsharing.org/8905"},
        {"@type": "PropertyValue", "propertyID": "FAIRsharing DOI",
         "value": "10.25504/FAIRsharing.691885",
         "url": "https://doi.org/10.25504/FAIRsharing.691885"},
        {"@type": "PropertyValue", "propertyID": "Database Commons",
         "value": "10866",
         "url": "https://ngdc.cncb.ac.cn/databasecommons/database/id/10866"},
        {"@type": "PropertyValue", "propertyID": "RRID",
         "value": "RRID:SCR_028924",
         "url": "https://scicrunch.org/resolver/RRID:SCR_028924"},
    ]
    ld_page = {
        "@context": "https://schema.org", "@type": "CollectionPage",
        "name": "Data & Citation | Oliver's mTOR Atlas", "url": url,
        "mainEntity": ld_dataset,
    }
    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · Data &amp; Citation'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("Data & Citation", None)])

    export_files_html = _export_files_html()
    _lr = _RELEASE["latest_release"]
    import build_evidence_map as _bem
    _map_date = _bem.snapshot_date() or "the date in the file"
    # Seznam archivovanych verzi z releases.json (v1.0.0 predchazi zavedeni
    # otisku, proto je v souboru jen od 2.0.0). Drive natvrdo; po nove
    # release by zustal stary.
    _archived_versions = ", ".join(["v1.0.0"] + ["v" + r["version"] for r in _rs.releases()])
    if _RELEASE["live_matches_release"]:
        _live_note = (f"identical to the archived v{_lr['version']} release "
                      f"(content fingerprint checked on every deploy)")
    else:
        _lc = _RELEASE["live"]["counts"]
        _live_note = (f"the live data have changed since v{_lr['version']} "
                      f"({_lc['studies']} studies now, {_lr['counts']['studies']} in the archive) "
                      f"and are not yet archived; the version DOI above does not contain them")
    body = f"""<h1>Data &amp; Citation</h1>
<p class="summary">Machine- and reviewer-facing facts about Oliver's mTOR
Atlas as a dataset: where it is registered, how it is identified, and how
to cite it. Everything below also appears in this dataset's
<code>CITATION.cff</code> and <code>LICENSE</code> files and in this
page's own JSON-LD, in case a script needs it rather than a human.</p>

<h2>Registered with</h2>
<table class="kv">
<tr><td>bio.tools</td><td>Oliver's mTOR Atlas is registered with
<a href="https://bio.tools/olivers_mtor_atlas">bio.tools</a> &mdash;
ELIXIR's registry of bioinformatics tools and databases &mdash; listed as
a Database portal under Genetics, Molecular biology and Systems
biology.</td></tr>
<tr><td>FAIRsharing</td><td>Oliver's mTOR Atlas is registered with
<a href="https://fairsharing.org/8905">FAIRsharing.org</a> (record
FAIRsharing.org8905) &mdash; a curated registry of databases, standards and
policies for the life sciences &mdash; listed as a Database resource under
Molecular Biology, Biochemistry, Bioinformatics and Aging.</td></tr>
<tr><td>Database Commons</td><td>Oliver's mTOR Atlas is listed in
<a href="https://ngdc.cncb.ac.cn/databasecommons/database/id/10866">Database Commons</a> (record 10866) &mdash; the catalogue of
biological databases kept by the National Genomics Data Center, China
National Center for Bioinformation &mdash; under the Literature and Pathway
categories.</td></tr>
<tr><td>SciCrunch</td><td>Oliver's mTOR Atlas is registered with the
<a href="https://scicrunch.org/resolver/RRID:SCR_028924">SciCrunch Registry</a> as RRID:SCR_028924 &mdash; the Research
Resource Identifier that journals ask authors to cite. Cite it in a methods
section as: Oliver's mTOR Atlas (RRID:SCR_028924).</td></tr>
<tr><td>Wikidata</td><td>Oliver's mTOR Atlas is item
<a href="https://www.wikidata.org/wiki/Q141256074">Q141256074</a>, which holds its identifiers in
machine-readable form.</td></tr>
<tr><td>AgingBiotech.info</td><td>Oliver's mTOR Atlas is listed in the
<a href="https://agingbiotech.info/databases">Aging Databases</a> table kept by Karl Pfleger, an
overview of databases for ageing research.</td></tr>
</table>

<h2 id="copies">Copies and source code</h2>
<table class="kv">
<tr><td>Hugging Face</td><td><a href="https://huggingface.co/datasets/pampalini1/olivers-mtor-atlas">pampalini1/olivers-mtor-atlas</a>
&mdash; studies, entities and relations as a dataset with a data card</td></tr>
<tr><td>Kaggle</td><td><a href="https://www.kaggle.com/datasets/petrbarton/olivers-mtor-atlas">petrbarton/olivers-mtor-atlas</a>
&mdash; the same files with a description of every column</td></tr>
<tr><td>GitHub</td><td><a href="https://github.com/open-mtor-atlas/atlas">open-mtor-atlas/atlas</a>
&mdash; the data, the build scripts and the MCP server</td></tr>
</table>
<p>The Hugging Face and Kaggle copies are dated snapshots and can be older
than the downloads on this page.</p>

<h2>Identifiers</h2>
<table class="kv">
<tr><td>Dataset DOI</td><td><a href="https://doi.org/10.5281/zenodo.22059963">10.5281/zenodo.22059963</a>
&mdash; concept DOI, always resolves to the latest archived version on
Zenodo</td></tr>
<tr><td>Version DOI</td><td><a href="https://doi.org/{_lr['version_doi']}">{_lr['version_doi']}</a>
&mdash; the archived v{_lr['version']} release of {_lr['date']} ({_lr['counts']['studies']} studies),
for citing exactly the state that release archived</td></tr>
<tr><td>Live dataset</td><td><code>{_RELEASE['dataset_version']}</code> &mdash; {_live_note}</td></tr>
<tr><td>FAIRsharing DOI</td><td><a href="https://doi.org/10.25504/FAIRsharing.691885">10.25504/FAIRsharing.691885</a>
&mdash; resolves to the FAIRsharing registry record above</td></tr>
<tr><td>Curator ORCID</td><td><a href="https://orcid.org/0009-0008-2025-2148">0009-0008-2025-2148</a>
(Oliver Barton)</td></tr>
<tr><td>License</td><td><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>
&mdash; free to share and adapt, including commercially, with
attribution</td></tr>
</table>

<h2 id="sustainability">Sustainability and preservation</h2>
<p>The Atlas is an independent curation project without institutional
funding. Its preservation does not depend on this website staying online.
Each release is deposited on Zenodo as a versioned, citable snapshot
({_archived_versions}) under a concept DOI that always points to the
latest version, and the accompanying analysis is deposited as a
<a href="https://doi.org/10.6084/m9.figshare.33772297">preprint on Figshare</a>. The full corpus is also published as open CSV and JSON files
(see the downloads above) under CC BY 4.0, so anyone can keep a copy or
build on it. A released version is never edited afterwards: corrections go
into a new version, and every change to the method is logged with its date
at <a href="/changelog/">/changelog/</a>.</p>

<h2 id="versions">Live data and archived versions</h2>
<p>Two different things carry the Atlas's name, and a citation should say
which one was used.</p>
<ul>
<li><strong>The live dataset</strong> is what this website, the
<a href="{SITE}/api/">API</a>, the MCP server and the downloads below serve.
It changes with every deploy. Its version is reported as
<code>dataset_version</code> in every API response. It is a plain release
number (for example <code>2.0.1</code>) only when the live content is
identical to that archived release, checked by a content fingerprint on
every deploy. Otherwise it reads <code>{_lr['version']}+unreleased</code>,
meaning "changed since v{_lr['version']}, not yet archived". To cite the live
state exactly, give the <code>corpus_snapshot</code> and
<code>source_commit</code> from the API response.</li>
<li><strong>An archived version</strong> is an immutable Zenodo deposit
with its own version DOI. Cite one when your analysis must be reproducible
from a file that will never change; download it and analyse that file, not
the live API.</li>
</ul>

<h2>Cite this resource</h2>
<p>If you use this dataset, please cite it as:</p>
<p style="font-family:'IBM Plex Mono',monospace;font-size:13px;
background:rgba(0,0,0,.03);padding:12px 14px;border-radius:4px;line-height:1.6;">
Barton, O. ({year}). <em>Oliver's mTOR Atlas</em> [Data set]. Zenodo.
<a href="https://doi.org/10.5281/zenodo.22059963">https://doi.org/10.5281/zenodo.22059963</a></p>
<p>A machine-readable citation file is also available:
<a href="{SITE}/CITATION.cff">CITATION.cff</a>.</p>

<h2>Download the data</h2>
<p>The full corpus as flat CSV/JSON files -- the same data behind every
page on this site, without scraping HTML. Regenerated on every deploy,
so file sizes below reflect the current corpus, not a stale snapshot.</p>
{export_files_html}<p>These exports are living data, not a permanent citable snapshot -- for a
DOI-versioned copy, use the Zenodo archive above.</p>
<p>For print: a one-page summary map, <a href="{SITE}/papers/mtor-evidence-map-a4.pdf">mTOR: how far the
evidence reaches</a> (A4 PDF, snapshot of {_map_date}).</p>

<h2>What's in the corpus right now</h2>
<p>{n_studies} hand-curated records on the mTOR signaling pathway (primary studies, plus reviews, preprints and registered trials),
each labelled by the kind of study behind it and linked back to its DOI or
PubMed record. See <a href="{SITE}/about/">About &amp; Methodology</a>
for how a study earns a place and how the grading works.</p>

<p><a class="cta" href="{SITE}/about/">About &amp; Methodology</a></p>
"""
    return url, shell(
        "Data & Citation | Oliver's mTOR Atlas",
        "Where Oliver's mTOR Atlas is registered (bio.tools, FAIRsharing, Database Commons, SciCrunch RRID), its "
        "dataset DOI, curator ORCID, license, and how to cite it.",
        url, [ld_page, bc], body, crumb, active_tab=None)



# --------------------------------------------------------- authors index ---
# Added 2026-09-07 (SEO P0 Ukol 2). Each of the 53 /author/ pages had
# exactly ONE inbound internal link (from /browse/'s combined list) --
# this gives them a second, topic-matched home page, and is what the
# "Authors" nav tab now points at instead of the JS-only #view=authors
# route (see STATIC_TAB_URLS).
def authors_page(author_bios, author_idx):
    url = f"{SITE}/authors/"
    rows = []
    for key, bio in author_bios.items():
        studies = author_idx.get(key, [])
        if not studies:
            continue
        slug = slugify(bio["full"])
        # keep the pyramid of the closest-to-human study alongside its tier:
        # tier_bits() needs it to tell R (narrative review) from M.
        graded = [(x.get("tier"), x.get("pyramid")) for x in studies if x.get("tier")]
        best_tier, best_pyr = min(graded, key=lambda g: g[0]) if graded else (None, None)
        rows.append((bio, slug, len(studies), best_tier, best_pyr))
    rows.sort(key=lambda r: (-r[2], r[0]["full"]))

    ld_list = {"@context": "https://schema.org", "@type": "ItemList",
               "name": "Researchers in Oliver's mTOR Atlas", "url": url,
               "itemListElement": [
                   {"@type": "ListItem", "position": i,
                    "url": f"{SITE}/author/{slug}/", "name": bio["full"]}
                   for i, (bio, slug, n, t, _p) in enumerate(rows, 1)]}
    ld_page = {"@context": "https://schema.org", "@type": "CollectionPage",
               "name": "Researchers", "url": url, "isPartOf": dict(DATASET_REF)}

    body = ["<h1>Researchers</h1>",
            f'<p class="summary">{len(rows)} scientists whose published work is curated '
            f'in the Atlas, each with a study-by-study timeline and a short account of '
            f'why their work matters to the mTOR pathway.</p>',
            # 2026-09-07: bridge to the interactive counterpart (see browse_page).
            f'<p><a class="cta" href="{SITE}/#view=authors">Open the sortable '
            f'researcher ranking \u2192</a></p>']
    for bio, slug, n, t, best_pyr in rows:
        sub = f' \u00b7 {e(bio["sub"])}' if bio.get("sub") else ""
        tier_bit = ""
        if t:
            # pyramid must be passed, or tier_bits() cannot split R (narrative
            # review) out of M and this row disagrees with every other page.
            tier_bit = (' \u00b7 closest to human: '
                        + tier_badge_by_bits(*tier_bits(t, best_pyr)))
        body.append(
            f'<p style="margin:0 0 10px"><a href="/author/{slug}/">{e(bio["full"])}</a> '
            f'<span class="meta" style="display:inline">\u2014 {e(bio["role"])}{sub} \u00b7 '
            f'{n} {"study" if n == 1 else "studies"}{tier_bit}</span></p>')

    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> \u00b7 Researchers'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"), ("Researchers", None)])
    return url, shell("Researchers | Oliver's mTOR Atlas",
                      f"The {len(rows)} scientists behind the studies curated in Oliver's "
                      f"mTOR Atlas, each with a publication timeline and evidence codes.",
                      url, [ld_page, ld_list, bc], "\n".join(body), crumb,
                      active_tab="authors")


# -------------------------------------------------------- questions index ---
# Added 2026-09-07 (SEO P0 Ukol 2). Same reasoning as authors_page(): the
# 10 Open Questions pages had exactly ONE inbound link each. Content
# mirrors the SPA's questionsView (31k chars of prose that lived ONLY on
# "/", invisible to a non-JS crawler) as short teasers into each
# question's own FAQPage.
def questions_page(gaps):
    url = f"{SITE}/questions/"
    items = [(g, g.get("slug") or slugify(g["title"])) for g in gaps]
    items.sort(key=lambda gi: -(gi[0].get("conf") or 0))

    ld_list = {"@context": "https://schema.org", "@type": "ItemList",
               "name": "Open questions in the mTOR Atlas", "url": url,
               "itemListElement": [
                   {"@type": "ListItem", "position": i,
                    "url": f"{SITE}/question/{slug}/", "name": g["title"]}
                   for i, (g, slug) in enumerate(items, 1)]}
    ld_page = {"@context": "https://schema.org", "@type": "CollectionPage",
               "name": "Open Questions", "url": url, "isPartOf": dict(DATASET_REF)}

    body = ["<h1>Open Questions</h1>",
            f'<p class="summary">{len(items)} open questions in the mTOR pathway. Each '
            f'card says where the evidence currently stands, what has changed since the '
            f'question was written, what remains open, and how it could be tested. Gaps '
            f'are computed against this curated corpus, not the whole literature '
            f'\u2014 so \u201cthe Atlas holds no study on this\u201d is not the same claim as '
            f'\u201cnobody has tested it\u201d, and where the wider literature has since '
            f'answered or contradicted a question, that is recorded under What changed.</p>',
            f'<p><a href="{SITE}/questions/frontier/">Frontier questions \u2192</a> '
            f'\u2014 five questions about how the pathway is being read, rather than gaps '
            f'in what has been read.</p>',
            # 2026-09-07: bridge to the interactive counterpart (see browse_page).
            f'<p><a class="cta" href="{SITE}/#view=questions">Open all {len(items)} '
            f'questions on one page \u2192</a></p>']
    for g, slug in items:
        kind = GAP_TYPE_LABEL.get(g.get("type"), g.get("type") or "Open question")
        conf = g.get("conf")
        conf_html = f' \u00b7 <abbr title="{e(CONF_TIP)}">editorial confidence</abbr> {e(round(conf * 100))}%' if conf is not None else ""
        synopsis = (g.get("basis_beginner") or g.get("basis") or "")[:220]
        body.append(
            f'<div style="margin:0 0 20px"><h3 style="margin:0 0 4px">'
            f'<a href="/question/{slug}/">{e(g["title"])}</a></h3>'
            f'<p class="meta" style="margin:0 0 6px">{e(kind)}{conf_html}'
            + (f' \u00b7 evidence stands at: {e(g["tier"])}' if g.get("tier") else "")
            + '</p>'
            f'<p style="margin:0;color:var(--soft)">{e(synopsis)}</p></div>')

    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> \u00b7 Open Questions'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"), ("Open Questions", None)])
    return url, shell("Open Questions | Oliver's mTOR Atlas",
                      f"{len(items)} evidence gaps and testable hypotheses identified in "
                      f"the mTOR pathway, each with a proposed experiment.",
                      url, [ld_page, ld_list, bc], "\n".join(body), crumb,
                      active_tab="questions")


# --------------------------------------------------------- frontier questions ---
# Pridano 2026-09-23 spolu s revizi Open Questions proti literature. ZAMERNE
# vlastni stranka a vlastni soubor (atlas_data/frontier_baked.json), ne polozky
# v gaps_baked.json: /questions/ drzi mezery vypoctene PROTI KORPUSU Atlasu
# ("tenhle Atlas na to nema studii"), kdezto tyhle otazky se ptaji, jestli se
# draha meri ve spravne veliciny. Smichat je by rozmazalo prave tu metodickou
# hranici, kterou /questions/ o sobe tvrdi. Obe stranky se na sebe odkazuji.
# Zrcadlo: Atlas_v2/src/pages/questions/frontier.astro -- kdo meni jedno,
# musi i druhe, jinak se parita rozejde.

def frontier_question_page(f, gaps, corpus_sids=None):
    """Jedna frontier otazka = jedna stranka. Stejna stavba jako gap_page:
    gap -> what changed -> what is still open -> how it could be tested.
    Zrcadlo: Atlas_v2/src/pages/questions/frontier/[slug].astro."""
    url = f"{SITE}/questions/frontier/{f['slug']}/"
    gap_by_id = {g["id"]: g for g in gaps}
    desc = (f.get("gap_beginner") or f.get("gap") or f["title"])[:300]

    qa = [("What is the gap?", f.get("gap_beginner") or f.get("gap") or ""),
          ("What changed?", f.get("changed") or ""),
          ("What is still open?", f.get("open_now") or ""),
          ("How could this be tested?", f.get("exp") or "")]
    ld = {"@context": "https://schema.org", "@type": "FAQPage",
          "mainEntity": [{"@type": "Question", "name": q,
                          "acceptedAnswer": {"@type": "Answer",
                                             "text": _strip_tags(a)}}
                         for q, a in qa if a]}

    meta = e(f.get("type") or "Frontier question")
    if f.get("tier"):
        meta += " · evidence stands at: %s" % e(f["tier"])
    body = ["<h1>%s</h1>" % e(f["title"]),
            '<p class="meta">%s · Atlas ID <code>%s</code></p>' % (meta, e(f["id"])),
            '<h2>The gap</h2><p class="summary">%s</p>'
            % e(f.get("gap_beginner") or f.get("gap") or "")]
    lv_needed = False
    if f.get("gap_beginner") and f.get("gap") and f["gap"] != f["gap_beginner"]:
        body.append('<p class="meta lv-hide-beginner"><em>Technical framing:</em> %s</p>'
                    % e(f["gap"]))
        lv_needed = True
    for label, key in (("What changed", "changed"),
                       ("What is still open", "open_now"),
                       ("How it could be tested", "exp"),
                       ("Why it matters", "why")):
        if f.get(key):
            body.append("<h2>%s</h2><p>%s</p>" % (label, e(f[key])))
    # Evidence behind the question (15. 10. 2026, externi audit M-02): strojove
    # citelna stopa. Zrcadlo: Atlas_v2/src/pages/questions/frontier/[slug].astro.
    refs = f.get("refs") or []
    gs = f.get("gap_status")
    if gs or refs or f.get("relation_note"):
        body.append("<h2>Evidence behind this question</h2>")
        if gs:
            body.append('<p><strong>%s.</strong> %s <span class="meta">(checked %s)</span></p>'
                        % (e(gs.get("label") or ""), e(gs.get("basis") or ""),
                           e(gs.get("checked") or "")))
        if f.get("relation_note"):
            body.append('<p class="meta"><em>How it relates to the other frontier questions:</em> %s</p>'
                        % e(f["relation_note"]))
        for role, title in (("direct", "Direct evidence for a premise"),
                            ("related", "Related evidence"),
                            ("inference", "Indirect mechanistic inference"),
                            ("assumption", "Assumption not yet verified")):
            rs = [r for r in refs if r.get("role") == role]
            if not rs:
                continue
            lis = []
            for r in rs:
                sid = r.get("sid")
                if sid and (corpus_sids is None or sid in corpus_sids):
                    href, tag = "/study/%s/" % sid, " (<code>%s</code>)" % e(sid)
                elif r.get("pmid"):
                    href, tag = "https://pubmed.ncbi.nlm.nih.gov/%s/" % r["pmid"], " (PMID %s, not in the Atlas corpus)" % e(r["pmid"])
                elif r.get("doi"):
                    href, tag = "https://doi.org/%s" % r["doi"], " (not in the Atlas corpus)"
                elif r.get("registry"):
                    href, tag = "https://clinicaltrials.gov/study/%s" % r["registry"], " (registered trial, not in the Atlas corpus)"
                elif r.get("relation"):
                    # Externi audit 2026-12-20: F7 vedla zpetnou vazbu S6K1 -> IRS1
                    # jako "assumption, no citation", prestoze Atlas tu vazbu ma
                    # zmapovanou jako hranu se ctyrmi studiemi. Otazka smi citovat
                    # vlastni hranu, ne jen studii -- jinak si Atlas nevidi do
                    # vlastnich dat. Zrcadlo ve V2 drzet shodne.
                    href, tag = ("/relation/%s/" % r["relation"],
                                 " (relation <code>%s</code> in this Atlas)" % e(r["relation"]))
                else:
                    href, tag = None, ""
                name = ('<a href="%s">%s</a>' % (e(href), e(r["label"]))) if href else e(r["label"])
                lis.append("<li>%s%s &mdash; %s</li>" % (name, tag, e(r.get("supports") or "")))
            body.append("<h3>%s</h3><ul>%s</ul>" % (title, "".join(lis)))
        if refs:
            body.append('<p class="meta">The grouping is the curator\'s reading of how each paper is used here. '
                        'It has not been checked by a second reader.</p>')
    rel = [gap_by_id[i] for i in (f.get("related") or []) if i in gap_by_id]
    if rel:
        items = "".join(
            '<li><a href="/question/%s/">%s</a></li>'
            % (e(g.get("slug") or slugify(g["title"])), e(g["title"])) for g in rel)
        body.append("<h2>Bears on these open questions</h2><ul>%s</ul>" % items)
    body.append('<p><a href="%s/questions/frontier/">← All frontier questions</a> '
                '· <a href="%s/questions/">Open questions</a></p>' % (SITE, SITE))

    crumb = ('<a href="%s/">Oliver\'s mTOR Atlas</a> · '
             '<a href="%s/questions/frontier/">Frontier Questions</a> · %s'
             % (SITE, SITE, e(f["id"])))
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("Frontier Questions", SITE + "/questions/frontier/"),
                        (f["id"], None)])
    return url, shell("%s | Frontier Questions | Oliver's mTOR Atlas" % f["title"],
                      desc, url, [ld, bc], "\n".join(body), crumb,
                      active_tab="questions", level_switch=lv_needed)


# --------------------------------------------------------- frontier questions ---
# Pridano 2026-09-23 spolu s revizi Open Questions proti literature. ZAMERNE
# vlastni soubor (atlas_data/frontier_baked.json), ne polozky v gaps_baked.json:
# /questions/ drzi mezery vypoctene PROTI KORPUSU Atlasu ("tenhle Atlas na to
# nema studii"), kdezto tyhle otazky se ptaji, jestli se draha meri ve spravne
# veliciny. Smichat je by rozmazalo prave tu metodickou hranici, kterou
# /questions/ o sobe tvrdi.
#
# Podoba je ale ZAMERNE stejna jako u /questions/: rejstrik sbalenych polozek,
# jedna otazka = jedna stranka. Rozdil v podobe budil dojem, ze jde o jiny druh
# obsahu, coz je naopak -- je to tyz druh karty, jen jina trida otazky.
# Zrcadlo: Atlas_v2/src/pages/questions/frontier/. Kdo meni jedno, musi i druhe.

def frontier_page(frontier, gaps):
    url = "%s/questions/frontier/" % SITE
    desc = ("%d frontier questions in mTOR biology — not gaps in the Atlas's "
            "corpus, but questions about how the pathway is being measured."
            % len(frontier))

    ld_list = {"@context": "https://schema.org", "@type": "ItemList",
               "name": "Frontier questions in the mTOR Atlas", "url": url,
               "itemListElement": [
                   {"@type": "ListItem", "position": i,
                    "url": "%s/questions/frontier/%s/" % (SITE, f["slug"]),
                    "name": f["title"]}
                   for i, f in enumerate(frontier, 1)]}
    ld_page = {"@context": "https://schema.org", "@type": "CollectionPage",
               "name": "Frontier Questions", "url": url, "isPartOf": dict(DATASET_REF)}

    body = ["<h1>Frontier Questions</h1>",
            '<p class="summary">%s</p>' % e(desc),
            '<p class="meta">These are a different kind of question from the ones on '
            '<a href="%s/questions/">Open Questions</a>. Those are gaps in what this '
            'corpus holds. These are about the shape of the measurement itself — '
            'which is why a card here can sit on a large literature and still be '
            'open.</p>' % SITE]
    for f in frontier:
        meta = e(f.get("type") or "Frontier question")
        if f.get("tier"):
            meta += " · evidence stands at: %s" % e(f["tier"])
        rel = len(f.get("related") or [])
        if rel:
            meta += " · bears on %d open questions" % rel
        synopsis = (f.get("gap_beginner") or f.get("gap") or "")[:220]
        body.append(
            '<div style="margin:0 0 20px"><h3 style="margin:0 0 4px">'
            '<a href="/questions/frontier/%s/">%s</a></h3>'
            '<p class="meta" style="margin:0 0 6px">%s</p>'
            '<p style="margin:0;color:var(--soft)">%s…</p></div>'
            % (e(f["slug"]), e(f["title"]), meta, e(synopsis)))
    body.append('<p><a href="%s/questions/">← All open questions</a></p>' % SITE)

    crumb = ('<a href="%s/">Oliver\'s mTOR Atlas</a> · '
             '<a href="%s/questions/">Open Questions</a> · Frontier Questions'
             % (SITE, SITE))
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("Open Questions", SITE + "/questions/"),
                        ("Frontier Questions", None)])
    return url, shell("Frontier Questions — how the mTOR pathway is being read | "
                      "Oliver's mTOR Atlas", desc, url, [ld_page, ld_list, bc],
                      "\n".join(body), crumb, active_tab="questions")


# ------------------------------------------------------------ Oliver's own page ---
# Added 2026-09-07, requested explicitly for E-E-A-T / "who is behind this"
# findability. Source content is AUTHOR-WRITTEN prose -- originally lifted
# verbatim from the SPA's About > Author panel and exported here once. As of
# 2026-09-07 (Author-bio dedup fix), the direction flipped: this JSON file is
# now the single source of truth, and index.html's #abAuthorPane is itself a
# runtime consumer of it (fetched + rendered by ensureOliverBio(), same
# pattern as ATLAS_STUDIES/pwEnsure) rather than the other way around. Edit
# Oliver's bio ONLY in atlas_data/oliver_bio_baked.json; both this static
# page and the SPA panel pick up the change automatically (the SPA panel on
# its next load, this page on the next full pipeline run). Lives in /author/
# (not /about/) so it sits in the same URL family and sitemap as every other
# researcher page, and "who is Oliver Barton" resolves to a Person page, not
# a methodology page.
def oliver_page(bio):
    slug = "oliver-barton"
    url = f"{SITE}/author/{slug}/"
    # 2026-09-07 (SEO P0 Ukol 4, child-safety pass): bio["role"] carries an
    # age clause ("... -- Age 15") that is already public on the homepage
    # body text, so it stays in the visible <p class="meta"> below unchanged
    # -- but this new page's whole point is to be MORE indexable, and title
    # tags / meta description / JSON-LD Person.description are exactly the
    # fields Google lifts into search snippets and knowledge-panel data. A
    # minor's exact age has no business being amplified into those specific
    # channels, so those three use role_public (age clause stripped) while
    # the on-page text keeps matching what's already elsewhere on the site.
    role_public = re.sub(r"\s*\u2014\s*Age\s+\d+\s*$", "", bio["role"]).strip()
    desc = f"{bio['full']} \u2014 {role_public} of Oliver's mTOR Atlas."[:300]

    ld = {"@context": "https://schema.org", "@type": "Person",
          "name": bio["full"], "url": url, "description": role_public,
          "image": SITE + bio["photo"],
          "sameAs": [bio["orcid"], bio["bluesky"]],
          "affiliation": {"@type": "Organization", "name": "Oliver's mTOR Atlas",
                          "url": SITE + "/"}}

    body = [f"<h1>{e(bio['full'])}</h1>",
            f'<p class="meta">{e(bio["role"])}</p>',
            f'<img src="{e(bio["photo"])}" alt="{e(bio["full"])}" loading="lazy" '
            f'style="max-width:220px;border-radius:4px;margin:0 0 16px">']
    # 2026-09-27: the second bio paragraph carries a {{RESEARCH_FOCUS_LINK}}
    # placeholder (same JSON used by index.html's renderOliverBio(), which
    # substitutes its own SPA-tab-switching link) -- here it resolves to the
    # dedicated /about/research-focus/ page (V2-only, see about_page() above),
    # which holds the frontier-questions summary, the on-the-horizon trials/
    # preprints, and the focus-studies table that used to be duplicated on
    # this page. Zrcadlo: Atlas_v2/src/pages/author/oliver-barton/index.astro.
    research_focus_link = f'<a href="{SITE}/about/research-focus/">Research focus</a>'
    for p in bio["bio_paragraphs"]:
        body.append(f'<p>{p.replace("{{RESEARCH_FOCUS_LINK}}", research_focus_link)}</p>')
    orcid_id = bio["orcid"].replace("https://orcid.org/", "")
    body.append(
        f'<p class="meta"><span class="mono">Contact \u2014</span> '
        f'<span class="mono">ORCID: '
        f'<a href="{e(bio["orcid"])}">{e(orcid_id)}</a> '
        f'&middot; Bluesky: <a href="{e(bio["bluesky"])}">{e(bio["bluesky_handle"])}</a>'
        f'</span></p>')

    # 2026-09-27: the "current focus" studies table moved to its own page,
    # /about/research-focus/ -- this page now just links there via the
    # {{RESEARCH_FOCUS_LINK}} substitution above, instead of duplicating
    # the table.

    # 2026-09-09: author-written acknowledgements, same single-source pattern as
    # the focus table above -- data lives in atlas_data/oliver_bio_baked.json
    # ("thanks_intro" + "thanks"), rendered here and mirrored by the SPA's
    # renderOliverBio(). Internal links (leading "/") stay in-tab; external ones
    # get target=_blank + rel=noopener like every other outbound link on the site.
    if bio.get("thanks"):
        body.append("<h2>Acknowledgements</h2>")
        if bio.get("thanks_intro"):
            body.append(f'<p class="meta">{e(bio["thanks_intro"])}</p>')
        body.append("<ul style=\"padding-left:0\">")
        for t in bio["thanks"]:
            nm = e(t["name"])
            href = t.get("url") or ""
            if href:
                ext = "" if href.startswith("/") else ' target="_blank" rel="noopener"'
                nm = f'<a href="{e(href)}"{ext}>{nm}</a>'
            aff = t.get("affiliation") or ""
            aff_html = (f'<br><span class="mono" style="font-size:11px;'
                        f'color:var(--soft)">{e(aff)}</span>') if aff else ""
            # Duvod je vec, ktera tenhle seznam dela podekovanim a ne adresarem:
            # cte se jako veta ("for showing me around IOCB"), proto normalni
            # pismo, ne mono jako afiliace.
            why = t.get("reason") or ""
            why_html = (f'<br><span style="font-size:13px;color:var(--soft)">'
                        f'&mdash; {e(why)}</span>') if why else ""
            th = t.get("thumb") or ""
            if th:
                av = (f'<img src="{e(th)}" alt="" width="40" height="40" loading="lazy" '
                      f'style="width:40px;height:40px;border-radius:50%;object-fit:cover;'
                      f'object-position:50% 20%;flex:none;margin-top:3px">')
            else:
                av = (f'<span aria-hidden="true" class="mono" style="width:40px;height:40px;'
                      f'border-radius:50%;flex:none;display:inline-flex;align-items:center;'
                      f'justify-content:center;font-size:11px;border:1px solid var(--soft);margin-top:3px;'
                      f'color:var(--soft)">{e(t.get("init") or "")}</span>')
            body.append(f'<li style="margin-bottom:12px;list-style:none;display:flex;gap:12px;'
                        f'align-items:flex-start">{av}<span>{nm}{aff_html}{why_html}</span></li>')
        body.append("</ul>")

    body.append(f'<p><a class="cta" href="{SITE}/about/">About &amp; Methodology</a></p>')

    crumb = (f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> \u00b7 '
             f'<a href="{SITE}/about/">About &amp; Methodology</a> \u00b7 {e(bio["full"])}')
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"),
                        ("About & Methodology", SITE + "/about/"),
                        (bio["full"], None)])
    return url, slug, shell(f"{bio['full']} \u2014 {role_public} | Oliver's mTOR Atlas",
                            desc, url, [ld, bc], "\n".join(body), crumb,
                            active_tab="about")


# --------------------------------------------------------- evidence page ---
# Added 2026-09-07 (SEO P1 Ukol 6). The tier breakdown lived only inside
# evidenceView on "/" (1,211 chars of pre-rendered text, one of six views
# mixed into a single URL). A dedicated page targets "how is this graded"
# / "evidence tier" queries directly, and its per-tier counts are short,
# exact, citable facts -- good GEO bait.
def evidence_page(studies):
    url = f"{SITE}/evidence/"
    ORDER = ["S", "H", "A", "M", "R"]
    by_code = {v[0]: v for v in list(TIER_LABEL.values()) + [TIER_REVIEW]}
    tier_order = [by_code[c] for c in ORDER if c in by_code]
    counts = {code: 0 for code, _, _, _ in tier_order}
    for s in studies:
        code, _, _, _ = tier_bits(s.get("tier"), s.get("pyramid"))
        if code in counts:
            counts[code] += 1
    total = sum(counts.values())

    ld = {"@context": "https://schema.org", "@type": "CollectionPage",
          "name": "Evidence codes | Oliver's mTOR Atlas", "url": url,
          "isPartOf": dict(DATASET_REF)}
    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> \u00b7 Evidence codes'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"), ("Evidence codes", None)])

    rows = "".join(
        f'<tr><td>{tier_badge_by_bits(code, label, colour, outlined)} '
        f'{e(label)}</td><td>{counts[code]}</td>'
        f'<td>{round(100 * counts[code] / total) if total else 0}%</td></tr>'
        for code, label, colour, outlined in tier_order)

    body = f"""<h1>Evidence codes in the Atlas</h1>
<p class="summary">Every study in the Atlas carries a code for the KIND of
study it is, never a mark for how convincing it sounds \u2014 an M
molecular paper can matter more to the field than an underpowered H human
trial. The code describes what was studied, and nothing else. Until
September 2026 these codes were the letters A&ndash;D; they were renamed
because a lettered ladder reads as a school report no matter what the
caption says. <a href="{SITE}/changelog/">What changed and why</a>.</p>
<p class="summary">The table below counts what the corpus is made of. For what
those proportions mean &mdash; how much of the pathway reaches a human, how many
links rest on a single paper, and how much of what is claimed carries a recorded
boundary &mdash; see the <a href="{SITE}/evidence/audit/"><strong>evidence
audit</strong></a>.</p>
<table class="kv">
<tr><th>Evidence</th><th>Studies</th><th>Share of coded studies</th></tr>
{rows}
</table>
<p class="meta">Percentages are of the {total} studies that carry an S/H/A/M/R code. The corpus holds {len(studies)} records in all; the other {len(studies) - total} are preprints (PP) or registered trials (RT), which carry a publication-status marker instead of a code.</p>
<h2>What each code means</h2>
<ul>
<li><strong>S \u2014 synthesis of human data:</strong> a formal synthesis of
multiple independent human studies (systematic review, meta-analysis).</li>
<li><strong>H \u2014 human study:</strong> a controlled or observational
study in living humans.</li>
<li><strong>A \u2014 animal model:</strong> a whole-organism study in a
non-human species (mouse, fly, worm, etc.).</li>
<li><strong>M \u2014 molecular:</strong> cell-culture, biochemical or
structural work \u2014 usually where causal biology gets established
first, well before anything reaches a human trial.</li>
<li><strong>R \u2014 review:</strong> secondary literature summarising
other people's results rather than reporting a new one. Split out of the
molecular bucket in September 2026, because a narrative review and a
primary structural paper are not the same kind of document.</li>
</ul>
<p>The code is independent of confidence: an M molecular finding can be
extremely well-established (e.g. rapamycin directly inhibiting mTORC1),
while an H human trial can still leave open questions about dose,
duration or generalisability. Full criteria are on the
<a href="{SITE}/about/">About &amp; Methodology</a> page.</p>
<p><a class="cta" href="{SITE}/browse/">Browse all {len(studies)} studies</a></p>"""

    return url, shell("Evidence codes | Oliver's mTOR Atlas",
                      f"How Oliver's mTOR Atlas grades {total} curated mTOR studies on an "
                      f"S/H/A/M/R evidence code, and what each code does and doesn't mean.",
                      url, [ld, bc], body, crumb, active_tab="studies")


# ------------------------------------------------------------------- main ---

def browse_page(studies, entities, haspage, gaps=(), authors=()):
    """HTML rozcestník na všechny vygenerované stránky.

    Bez něj jsou nové stránky SIROTCI: sitemapa je jen pozvánka, ale hlavní
    signál, podle kterého se rozhoduje, co procházet a jakou tomu dát váhu, je
    interní prolinkování. A crawler bez JS na homepage nevidí žádný odkaz --
    SPA si je kreslí až za běhu, takže se k obsahu nemá kudy proklikat.

    `gaps` a `authors` (přidáno 2026-08-04): [(title/name, url), ...] pro
    stránky otázek a autorů -- stejný důvod, jen novější obsah.
    """
    url = f"{SITE}/browse/"
    ld = {"@context": "https://schema.org", "@type": "CollectionPage",
          "name": "Browse the Atlas", "url": url,
          "isPartOf": dict(DATASET_REF)}
    body = ["<h1>Browse the Atlas</h1>",
            f'<p class="summary">Every study and every topic in the Atlas, as a '
            f'plain index. {len(studies)} studies, '
            f'{sum(1 for x in entities if len(x["studies"]) >= PAGE_THRESHOLD)} topics.</p>',
            # 2026-09-07: bridge to the interactive counterpart. The main menu
            # sends every visitor here, and until the v2 IA work merges the two
            # layers this page was a dead end: no way to reach the sortable,
            # filterable table of the same studies without knowing it exists.
            f'<p><a class="cta" href="{SITE}/#view=studies">Open the sortable, '
            f'filterable table \u2192</a></p>']

    if gaps:
        body.append("<h2>Open questions &amp; testable hypotheses</h2>"
                    "<p>AI-identified knowledge gaps in the pathway, each with a proposed "
                    "experiment.</p><p>" + " · ".join(
                        f'<a href="{u}">{e(t)}</a>' for t, u in gaps) + "</p>")
    if authors:
        body.append("<h2>Researchers</h2><p>Scientist bios with a study-by-study "
                    "timeline of their work in the Atlas.</p><p>" + " · ".join(
                        f'<a href="{u}">{e(t)}</a>' for t, u in authors) + "</p>")

    by_type = {}
    for x in entities:
        if len(x["studies"]) < PAGE_THRESHOLD:
            continue
        by_type.setdefault(x["type"], []).append(x)
    body.append("<h2>Topics</h2>")
    for t in sorted(by_type):
        items = sorted(by_type[t], key=lambda x: -len(x["studies"]))
        body.append(f"<h3>{e(t)}</h3><p>" + " · ".join(
            f'<a href="/{TYPE_DIR.get(t,"entity")}/{slugify(x["name"])}/">'
            f'{e(x["name"])}</a> <span style="color:var(--muted-count,#7C7569)">({len(x["studies"])})</span>'
            for x in items) + "</p>")

    body.append(f"<h2>Studies</h2><p>Sorted by year, newest first. "
                f"Each links to a page with the abstract, evidence code, DOI and PMID.</p>")
    for s in sorted(studies, key=lambda s: -(s.get("year") or 0)):
        if not s.get("sid"):
            continue
        body.append(
            f'<p style="margin:0 0 7px"><a href="/study/{e(s["sid"])}/">'
            f'{e(s.get("title") or s["sid"])}</a><br>'
            f'<span style="color:var(--soft);font-size:14px">{e(s.get("year") or "")} · '
            f'{e(s.get("journal") or "")} · {tier_badge(s.get("tier"), s.get("pyramid"))}'
            f'</span></p>')

    crumb = f'<a href="{SITE}/">Oliver\'s mTOR Atlas</a> · Browse'
    bc = breadcrumb_ld([("Oliver's mTOR Atlas", SITE + "/"), ("Browse", None)])
    return url, shell("Browse all studies and topics | Oliver's mTOR Atlas",
                      f"Index of all {len(studies)} curated mTOR studies and every "
                      f"pathway topic in the Atlas, each labelled by study type.",
                      url, [ld, bc], "\n".join(body), crumb, active_tab="studies")


HOME_MARKER = "<!-- browse-link-added-by-build-pages -->"
HOME_END = "<!-- /browse-link -->"


def patch_home(n_pages):
    """Vloží do patičky index.html odkaz na /browse/. Idempotentní.

    Musí to být obyčejné <a> ve statickém HTML -- odkaz vykreslený JavaScriptem
    crawler, kvůli kterému to celé děláme, neuvidí.
    """
    p = os.path.join(HERE, "index.html")
    if not os.path.exists(p):
        return "index.html nenalezen"
    h = open(p, encoding="utf-8").read()
    orig = h

    # Odstraň dřívější vložení kdekoli v souboru.
    #
    # Délkový limit {0,400} je tam schválně. Bez něj se mazalo od PRVNÍ značky
    # k PRVNÍ koncové -- a protože starší vložení koncovou značku nemá, druhý
    # běh smazal celý blok dokumentu mezi nimi, včetně patičky webu. Omezená
    # délka zaručí, že se v nejhorším případě nesmaže nic.
    h = re.sub(re.escape(HOME_MARKER) + r".{0,900}?" + re.escape(HOME_END),
               "", h, flags=re.S)
    # starší formát bez koncové značky (vložení před 2026-07-27)
    h = re.sub(re.escape(HOME_MARKER)
               + r"\s*(?:&middot;|·)\s*<a href=\"/browse/\"[^>]*>[^<]*</a>"
                 r"(?:\s*<span[^>]*>[^<]*</span>)?", "", h)

    link = (f'{HOME_MARKER} &middot; '
            f'{spa_footer_link_html(n_pages)}'
            f'{HOME_END}')

    # Ukotveno na SPRÁVNOU patičku, ne na první </footer> v souboru.
    m = re.search(r'<footer class="site-footer">.*?</footer>', h, re.S)
    if not m:
        return "POZOR: <footer class=\"site-footer\"> nenalezen, odkaz NEVLOŽEN"
    h = h[:m.end() - len("</footer>")] + link + h[m.end() - len("</footer>"):]

    if h == orig:
        return "odkaz už tam je"
    if DRY:
        return "dry-run"
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(h)
        f.flush()
        os.fsync(f.fileno())
    chk = open(tmp, encoding="utf-8").read()
    if len(chk) != len(h) or not chk.rstrip().endswith("</html>"):
        os.remove(tmp)
        return "POZOR: ověření zápisu index.html selhalo, NEZAPSÁNO"
    os.replace(tmp, p)
    return "odkaz v patičce webu"


SPA_MARKER = "/* deep-links-added-by-build-pages */"

SPA_HELPER = """
%s
function atlasPageUrl(ent){
  var TD={"Gene/Protein":"gene","Pathway/Complex":"complex","Drug":"drug",
          "Intervention":"intervention","Biological process":"process",
          "Disease":"disease","Outcome":"outcome","Organelle":"organelle",
          "Nutrient/Metabolite":"nutrient"};
  if(!ent || !ent.studies || ent.studies.length < 3) return null;
  var d = TD[ent.type] || "entity";
  var s = (ent.name||"").normalize("NFKD")
            .replace(/['’ʼ`]/g,"")
            .replace(/[\\u0300-\\u036f]/g,"")
            .toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-+|-+$/g,"");
  return "/"+d+"/"+s+"/";
}
""" % SPA_MARKER


def patch_spa_links():
    """Prolinkuje obsah SPA na statické stránky.

    POZOR NA OČEKÁVÁNÍ: tyhle odkazy vznikají až v JavaScriptu, takže je uvidí
    uživatel a Googlebot (ten JS renderuje), ale NE crawlery bez JS, kvůli
    kterým celá fáze 6 vznikla. Pro ně zůstává cestou /browse/ a vzájemné
    odkazy mezi statickými stránkami. Tohle je bonus pro lidi a pro Google,
    ne náhrada za pre-rendering.
    """
    p = os.path.join(HERE, "index.html")
    if not os.path.exists(p):
        return "index.html nenalezen"
    h = open(p, encoding="utf-8").read()
    if SPA_MARKER in h:
        return "odkazy už tam jsou"
    orig_len = len(h)
    done = []

    # 1) pomocná funkce před renderDetail()
    h, c = re.subn(r"function renderDetail\(\)\{",
                   lambda m: SPA_HELPER + "\nfunction renderDetail(){",
                   h, count=1)
    if not c:
        return "POZOR: renderDetail() nenalezen, nic nezměněno"
    done.append("helper")

    # 2) odkaz na stránku entity vedle type-badge
    old = ('<span class="type-badge" style="background:${TYPE_COLOR[e.type]}">'
           '${e.type}</span></div>')
    new = ('<span class="type-badge" style="background:${TYPE_COLOR[e.type]}">'
           '${e.type}</span>'
           '${atlasPageUrl(e) ? `<a class="doi-link" href="${atlasPageUrl(e)}" '
           'style="margin-left:10px;white-space:nowrap">standalone page &rarr;</a>` : ``}'
           '</div>')
    if old in h:
        h = h.replace(old, new, 1)
        done.append("entita")

    # 3) odkaz na stránku studie do sloupce Source v tabulce studií.
    #    stopPropagation, jinak by klik na odkaz zároveň rozbalil abstrakt.
    old2 = ('<td>${s.doi.startsWith(\'10.\') ? `<a class="doi-link" '
            'href="https://doi.org/${s.doi}" target="_blank">${s.doi}</a>` : '
            '`<span class="mono" style="font-size:10.5px;">${s.doi}</span>`}</td>')
    new2 = ('<td>${s.doi.startsWith(\'10.\') ? `<a class="doi-link" '
            'href="https://doi.org/${s.doi}" target="_blank">${s.doi}</a>` : '
            '`<span class="mono" style="font-size:10.5px;">${s.doi}</span>`}'
            '${s.sid ? `<br><a class="doi-link" href="/study/${s.sid}/" '
            'onclick="event.stopPropagation()">Atlas page &rarr;</a>` : ``}</td>')
    if old2 in h:
        h = h.replace(old2, new2, 1)
        done.append("studie")

    if len(done) < 2:
        return "POZOR: nalezeno jen %s – vzory se rozešly, NEZAPSÁNO" % done

    if DRY:
        return "dry-run (%s)" % ", ".join(done)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(h); f.flush(); os.fsync(f.fileno())
    chk = open(tmp, encoding="utf-8").read()
    if len(chk) != len(h) or not chk.rstrip().endswith("</html>") or len(h) < orig_len:
        os.remove(tmp)
        return "POZOR: ověření zápisu selhalo, NEZAPSÁNO"
    os.replace(tmp, p)
    return "prolinkováno: " + ", ".join(done)


def purge_generated():
    """Smaže jen to, co tenhle skript vyrobil -- pozná se podle markeru.
    Ručně psané soubory zůstanou i kdyby ležely ve stejné složce."""
    n = 0
    for d in ["study", "question", "author"] + sorted(set(TYPE_DIR.values())):
        p = os.path.join(HERE, d)
        if not os.path.isdir(p):
            continue
        for root, _, files in os.walk(p):
            for fn in files:
                fp = os.path.join(root, fn)
                try:
                    if GENERATED_MARKER in open(fp, encoding="utf-8").read(400):
                        os.remove(fp)
                        n += 1
                except Exception:
                    pass
        for root, dirs, files in os.walk(p, topdown=False):
            if not os.listdir(root):
                os.rmdir(root)
    return n


STATS = {"written": 0, "unchanged": 0}


def write(path, content):
    """Zapíše JEN když se obsah opravdu změnil.

    Bez tohohle by každý deploy přepsal všech ~306 stránek, git by je viděl jako
    změněné a do historie by šlo ~4,6 MB rozdílu i ve chvíli, kdy se v datech
    nezměnilo nic. Při týdenním nasazování je to čtvrt giga ročně za nic, a
    z historie už to nikdo nedostane bez jejího přepsání. Ze stejného důvodu
    není v patičce stránek datum buildu -- jinak by se každá stránka lišila
    pokaždé, i kdyby studie zůstala identická.
    """
    if DRY:
        return
    if os.path.exists(path):
        try:
            if open(path, encoding="utf-8").read() == content:
                STATS["unchanged"] += 1
                return
        except Exception:
            pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    STATS["written"] += 1


def patch_dataset_meta(version, date_modified):
    """Keeps index.html's own hand-written Dataset JSON-LD block (head of the
    file -- separate from DATASET_REF, which every *_page() function below
    uses) in sync with the same version/dateModified DATASET_REF just computed.
    Same idempotent read-check-write pattern as patch_home()/patch_spa_links()
    above; scoped to the FIRST <script type="application/ld+json"> block only,
    so it can never touch anything else in a 3+MB file by accident."""
    p = os.path.join(HERE, "index.html")
    if not os.path.exists(p):
        return "index.html nenalezen"
    h = open(p, encoding="utf-8").read()
    m = re.search(r'(<script type="application/ld\+json">\n)(.*?)(\n</script>)', h, re.S)
    if not m:
        return "POZOR: hlavni JSON-LD blok nenalezen, NEZAPSANO"
    block = m.group(2)
    new_block, n1 = re.subn(r'"version":\s*"[^"]*"', f'"version": "{version}"', block, count=1)
    new_block, n2 = re.subn(r'"dateModified":\s*"[^"]*"', f'"dateModified": "{date_modified}"', new_block, count=1)
    if not (n1 and n2):
        return "POZOR: version/dateModified pole v JSON-LD nenalezena, NEZAPSANO"
    json.loads(new_block)  # must still be valid JSON after the edit
    if new_block == block:
        return "verze uz sedi"
    if DRY:
        return "dry-run"
    h2 = h[:m.start(2)] + new_block + h[m.end(2):]
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(h2)
        f.flush()
        os.fsync(f.fileno())
    chk = open(tmp, encoding="utf-8").read()
    if len(chk) != len(h2) or not chk.rstrip().endswith("</html>"):
        os.remove(tmp)
        return "POZOR: overeni zapisu index.html selhalo, NEZAPSANO"
    os.replace(tmp, p)
    return f"version={version}, dateModified={date_modified}"


def patch_dataset_distribution(distribution):
    """Keeps index.html's own hand-written Dataset JSON-LD block's
    "distribution" field in sync with DATASET_REF's (Zenodo snapshot, plus
    the live CSV/JSON exports in data/exports/ once
    tools/seo/build_data_exports.py has run) -- SEO P1 Ukol 7: the
    homepage's own copy of this schema had fallen behind every
    *_page()-generated static page, which all read DATASET_REF directly and
    already listed the exports; homepage still only listed the Zenodo
    snapshot. Same idempotent, scoped-to-first-JSON-LD-block pattern as
    patch_dataset_meta(); replaces just the "distribution" field's raw
    value text, leaving every other field's formatting untouched."""
    p = os.path.join(HERE, "index.html")
    if not os.path.exists(p):
        return "index.html nenalezen"
    h = open(p, encoding="utf-8").read()
    m = re.search(r'(<script type="application/ld\+json">\n)(.*?)(\n</script>)', h, re.S)
    if not m:
        return "POZOR: hlavni JSON-LD blok nenalezen, NEZAPSANO"
    block = m.group(2)
    dm = re.search(r'("distribution":\s*)(.*?)(?=,\n  "license")', block, re.S)
    if not dm:
        return "POZOR: pole distribution v JSON-LD nenalezeno, NEZAPSANO"
    old_value = dm.group(2)
    new_value = json.dumps(distribution, ensure_ascii=False, indent=2).replace("\n", "\n  ")
    if old_value == new_value:
        return "distribution uz sedi"
    new_block = block[:dm.start(2)] + new_value + block[dm.end(2):]
    json.loads(new_block)  # must still be valid JSON after the edit
    if DRY:
        return "dry-run"
    h2 = h[:m.start(2)] + new_block + h[m.end(2):]
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(h2)
        f.flush()
        os.fsync(f.fileno())
    chk = open(tmp, encoding="utf-8").read()
    if len(chk) != len(h2) or not chk.rstrip().endswith("</html>"):
        os.remove(tmp)
        return "POZOR: overeni zapisu index.html selhalo, NEZAPSANO"
    os.replace(tmp, p)
    return f"distribution aktualizovana ({len(distribution)} polozek)"


def main():
    sp = os.path.join(DATA, "studies_baked.json")
    ep = os.path.join(DATA, "entities_baked.json")
    if not os.path.exists(ep):
        sys.exit("Chybí atlas_data/entities_baked.json – spusť nejdřív sync_airtable.py\n"
                 "(vyžaduje AIRTABLE_TOKEN; ověř přes `py check_token.py`).")
    studies = json.load(open(sp, encoding="utf-8"))
    entities = json.load(open(ep, encoding="utf-8"))
    by_sid = {s["sid"]: s for s in studies if s.get("sid")}
    print("studií: %d | entit: %d" % (len(studies), len(entities)))

    if CLEAN and not DRY:
        print("smazáno dřív vygenerovaných souborů:", purge_generated())

    # Tisknutelna mapa A4 (6. 12. 2026): prestavi se jen v novem ctvrtleti,
    # deploy nikdy nezastavi. Bezi PRED strankami, aby datum v odkazech sedelo.
    if not DRY:
        import build_evidence_map
        build_evidence_map.maybe_build()

    ent_by_sid = {}
    for x in entities:
        for sid in x["studies"]:
            ent_by_sid.setdefault(sid, []).append(x)

    # Které entity stránku DOSTANOU. Musí se spočítat PŘED generováním, jinak
    # se odkazuje na adresy, které nikdy nevzniknou.
    #
    # 2026-10-03: stránku dostane i entita pod PAGE_THRESHOLD, pokud je uzlem
    # mapy dráhy (pathway/model.json) s aspoň jednou interakcí. Do té doby
    # 29 uzlů (Grb10, DEPTOR, PRAS40, REDD1, KICSTOR...) v tabulce interakcí
    # na /pathway/ nevedlo nikam -- hrana s citacemi existovala, stránka uzlu
    # ne. Práh 3 studií je kvalitativní brána pro entity vytažené z korpusu;
    # uzel dráhy prošel kurací hrany (>=1 studie na hranu), takže tu bránu
    # už splnil jinak. V2 přebírá seznam stránek z existence těchto adresářů
    # (Atlas_v2/scripts/sync_data.py), takže tím vzniknou i tam.
    _pm_path = os.path.join(HERE, "pathway", "model.json")
    _pm_nodes = set()
    if os.path.exists(_pm_path):
        for _i in json.load(open(_pm_path, encoding="utf-8")).get("interactions", []):
            _pm_nodes.add(_i["source"].lower())
            _pm_nodes.add(_i["target"].lower())

    def gets_page(x):
        if len(x["studies"]) >= PAGE_THRESHOLD:
            return True
        node = ENTITY_NAME_TO_NODE_ID.get(x["name"], x["name"])
        return node.lower() in _pm_nodes

    haspage = {(TYPE_DIR.get(x["type"], "entity"), slugify(x["name"]))
               for x in entities if gets_page(x)}

    # Brana (audit 2026-10-12): export entit (data/exports/entities.json) musi
    # souhlasit se strankami, ktere tenhle build opravdu vytvori. Export bezi
    # pred build_pages.py a pravidlo ma zduplikovane, proto ho kontrolujeme zde.
    _exp = os.path.join(HERE, "data", "exports", "entities.json")
    if os.path.exists(_exp):
        _bad = []
        for _r in json.load(open(_exp, encoding="utf-8")):
            _ex = next((x for x in entities if x["name"] == _r["name"]), None)
            if _ex is None:
                _bad.append(f"{_r['name']}: v exportu, ne v entitach")
                continue
            _key = (TYPE_DIR.get(_ex["type"], "entity"), slugify(_ex["name"]))
            _want = f"https://mtor-atlas.org/{_key[0]}/{_key[1]}/" if _key in haspage else ""
            if _r.get("id") != _key[1] or _r.get("atlas_url") != _want:
                _bad.append(f"{_r['name']}: export id/url={_r.get('id')!r}/{_r.get('atlas_url')!r}, stranka={_want!r}")
        if _bad:
            print("CHYBA: export entit nesouhlasi se strankami (spust tools/seo/build_data_exports.py):")
            for _b in _bad[:20]:
                print("  -", _b)
            sys.exit(1)

    urls = []

    for s in studies:
        if not s.get("sid"):
            continue
        url, page = study_page(s, ent_by_sid, haspage, by_sid)
        write(os.path.join(HERE, "study", s["sid"], "index.html"), page)
        urls.append(("study", url))

    made, skipped, seen = 0, 0, {}
    for x in entities:
        if not gets_page(x):
            skipped += 1
            continue
        url, d, slug, page = entity_page(x, by_sid, entities, haspage)
        if (d, slug) in seen:
            print("  ! kolize slugu %s/%s: %s vs %s – přeskočeno"
                  % (d, slug, seen[(d, slug)], x["name"]))
            continue
        seen[(d, slug)] = x["name"]
        write(os.path.join(HERE, d, slug, "index.html"), page)
        urls.append(("entity", url))
        made += 1

    # Open Questions / hypotheses -- statické FAQPage stránky (2026-08-04).
    gp = os.path.join(DATA, "gaps_baked.json")
    gap_links = []
    if os.path.exists(gp):
        gaps = json.load(open(gp, encoding="utf-8"))
        seen_gap_slugs = {}
        for g in gaps:
            gurl, gslug, gpage = gap_page(g, by_sid)
            if gslug in seen_gap_slugs:
                print("  ! kolize slugu question/%s: %s vs %s – přeskočeno"
                      % (gslug, seen_gap_slugs[gslug], g["title"]))
                continue
            seen_gap_slugs[gslug] = g["title"]
            write(os.path.join(HERE, "question", gslug, "index.html"), gpage)
            urls.append(("question", gurl))
            gap_links.append((g["title"], gurl))
    else:
        gaps = []
        print("atlas_data/gaps_baked.json chybí -- Open Questions stránky přeskočeny")

    # Author bio stránky (2026-08-04) -- jediný zdroj pravdy je od 2026-09-22
    # atlas_data/author_bios_baked.json (SPA si ho načítá za běhu).
    abp = os.path.join(DATA, "author_bios_baked.json")
    author_links = []
    author_n = {}   # url -> pocet overenych studii (llms.txt: jen nejvic zastoupeni)
    if os.path.exists(abp):
        author_bios = json.load(open(abp, encoding="utf-8"))
        author_idx = build_author_index(studies)
        author_idx, split_names = apply_author_allowlist(author_idx)
        # Korpusove klice prvni. U Ruizhao Wanga a Jiana Jianga existuje
        # medailonek dvakrat -- jednou pod klicem, jednou pod plnym jmenem --
        # a oba davaji tentyz slug. Jsou to titiz lide, ne dva ruzni; druhy
        # v poradi by prepsal soubor prvniho a do sitemapy poslal tutez URL
        # dvakrat. Az ty dva redundantni klice z author_bios_baked.json zmizi,
        # seen_slugs uz nebude mit co zahazovat.
        seen_slugs = set()
        for key, bio in sorted(author_bios.items(), key=lambda kv: kv[0] in split_names):
            allowed = author_idx.get(key, [])
            if not allowed:
                # Bud ten clovek nema v korpusu zadnou studii, nebo je jeho klic
                # nejednoznacny a allowlist prazdny. V obou pripadech nemame co
                # na strance tvrdit, tak ji nestavime.
                print("  medailonek %s přeskočen -- žádné ověřené studie" % key)
                continue
            aurl, aslug, apage = author_page(key, bio, allowed)
            if aslug in seen_slugs:
                print("  medailonek %s přeskočen -- duplicitní slug %s" % (key, aslug))
                continue
            seen_slugs.add(aslug)
            write(os.path.join(HERE, "author", aslug, "index.html"), apage)
            urls.append(("author", aurl))
            author_links.append((bio["full"], aurl))
            author_n[aurl] = len(allowed)
    else:
        author_bios, author_idx = {}, {}
        print("atlas_data/author_bios_baked.json chybí -- author stránky přeskočeny")

    # /authors/ + /questions/ index huby (2026-09-07, SEO P0 Ukol 2) -- see
    # authors_page()/questions_page() docstrings above.
    authors_url = None
    if author_bios:
        authors_url, authors_page_html = authors_page(author_bios, author_idx)
        write(os.path.join(HERE, "authors", "index.html"), authors_page_html)
        urls.append(("about", authors_url))

    questions_url = None
    if gaps:
        questions_url, questions_page_html = questions_page(gaps)
        write(os.path.join(HERE, "questions", "index.html"), questions_page_html)
        urls.append(("about", questions_url))

        # Frontier questions (2026-09-23). Chybejici soubor neni chyba -- starsi
        # kopie repa ho nema a build kvuli tomu nesmi spadnout.
        fp = os.path.join(DATA, "frontier_baked.json")
        if os.path.exists(fp):
            frontier = json.load(open(fp, encoding="utf-8"))
            frontier_url, frontier_html = frontier_page(frontier, gaps)
            write(os.path.join(HERE, "questions", "frontier", "index.html"), frontier_html)
            urls.append(("about", frontier_url))
            for fq in frontier:
                fq_url, fq_html = frontier_question_page(
                    fq, gaps, {s["sid"] for s in studies})
                write(os.path.join(HERE, "questions", "frontier", fq["slug"], "index.html"),
                      fq_html)
                urls.append(("question", fq_url))
            print("Frontier Questions: %d otazek" % len(frontier))
        else:
            print("atlas_data/frontier_baked.json chybi -- Frontier Questions preskoceny")

    # Oliver's own /author/oliver-barton/ page (2026-09-07) -- see
    # oliver_page() docstring above. Rides sitemap-authors.xml (category
    # "author") alongside every other researcher page.
    oliver_bio_path = os.path.join(DATA, "oliver_bio_baked.json")
    oliver_bio = None
    if os.path.exists(oliver_bio_path):
        oliver_bio = json.load(open(oliver_bio_path, encoding="utf-8"))
        if isinstance(oliver_bio.get("role"), str):
            oliver_bio["role"] = re.sub(r"Age\s+\d+", f"Age {oliver_age()}", oliver_bio["role"])
        ourl, oslug, opage = oliver_page(oliver_bio)
        write(os.path.join(HERE, "author", oslug, "index.html"), opage)
        urls.append(("author", ourl))
    else:
        print("atlas_data/oliver_bio_baked.json chybí -- /author/oliver-barton/ přeskočeno")

    # /evidence/ (2026-09-07, SEO P1 Ukol 6) -- see evidence_page() docstring.
    evidence_url, evidence_page_html = evidence_page(studies)
    write(os.path.join(HERE, "evidence", "index.html"), evidence_page_html)
    urls.append(("about", evidence_url))

    aurl, apage = about_page(studies, entities, oliver_bio)
    write(os.path.join(HERE, "about", "index.html"), apage)
    urls.append(("about", aurl))

    durl, dpage = data_page(studies, entities)
    write(os.path.join(HERE, "data", "index.html"), dpage)
    urls.append(("about", durl))

    changelog_url, changelog_page_html = changelog_page(studies)
    write(os.path.join(HERE, "changelog", "index.html"), changelog_page_html)
    urls.append(("about", changelog_url))

    # /pathway/ + /events/ (2026-09-05, Ukol 5 ze SEO P0 handoveru): stejny
    # duvod jako u about/data/changelog vys -- oba jsou samostatne, jednou
    # generovane top-level stranky, ne stranka na zaznam.
    pathway_model_path = os.path.join(HERE, "pathway", "model.json")
    if os.path.exists(pathway_model_path):
        pathway_model = json.load(open(pathway_model_path, encoding="utf-8"))
        purl, ppage = pathway_page(pathway_model, entities, haspage)
        write(os.path.join(HERE, "pathway", "index.html"), ppage)
        urls.append(("about", purl))
    else:
        purl = None
        print("pathway/model.json chybí -- /pathway/ přeskočeno")

    events_path = os.path.join(DATA, "events_baked.json")
    if os.path.exists(events_path):
        events = json.load(open(events_path, encoding="utf-8"))
        eurl, epage = events_page(events)
        write(os.path.join(HERE, "events", "index.html"), epage)
        urls.append(("about", eurl))
    else:
        eurl = None
        print("atlas_data/events_baked.json chybí -- /events/ přeskočeno")

    burl, bpage = browse_page(studies, entities, haspage, gap_links, author_links)
    write(os.path.join(HERE, "browse", "index.html"), bpage)
    urls.append(("entity", burl))
    print("rozcestník /browse/ :", patch_home(len(urls) + 1))
    print("odkazy uvnitř SPA  :", patch_spa_links())
    print("dataset meta v SPA :", patch_dataset_meta(DATASET_REF["version"], DATASET_REF["dateModified"]))
    print("dataset distribution:", patch_dataset_distribution(DATASET_REF["distribution"]))

    for old, new in LEGACY_SLUGS.items():
        write(os.path.join(HERE, old, "index.html"),
              f'<!DOCTYPE html>{GENERATED_MARKER}<html><head><meta charset="utf-8">'
              f'<title>Moved</title><link rel="canonical" href="{SITE}/{new}/">'
              f'<meta http-equiv="refresh" content="0;url={SITE}/{new}/"></head>'
              f'<body><p>Moved to <a href="{SITE}/{new}/">{SITE}/{new}/</a></p></body></html>')

    today = datetime.date.today().isoformat()

    def sitemap(items, prio):
        # Žádný <lastmod> na úrovni URL. Razítkovat každou stránku datem buildu
        # by Googlu tvrdilo, že se změnilo všech 306 stránek při každém deployi
        # -- což je nepravda, a Google si nedůvěryhodný lastmod pamatuje a začne
        # ho ignorovat. Chybějící lastmod je lepší než falešný.
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for u in items:
            out.append(f"  <url><loc>{u}</loc>"
                       f"<changefreq>monthly</changefreq><priority>{prio}</priority></url>")
        out.append("</urlset>")
        return "\n".join(out) + "\n"

    def _study_sid_from_url(u):
        m = re.search(r"/study/([^/]+)/$", u)
        return m.group(1) if m else None

    write(os.path.join(HERE, "sitemap-studies.xml"),
          sitemap([u for k, u in urls if k == "study"
                   and _study_sid_from_url(u) not in NOINDEX_STUDIES], "0.6"))
    write(os.path.join(HERE, "sitemap-entities.xml"),
          sitemap([u for k, u in urls if k == "entity"], "0.8"))
    write(os.path.join(HERE, "sitemap-questions.xml"),
          sitemap([u for k, u in urls if k == "question"], "0.7"))
    write(os.path.join(HERE, "sitemap-authors.xml"),
          sitemap([u for k, u in urls if k == "author"], "0.5"))
    # sitemap-answers.xml (2026-08-22) is NOT generated by this script -- it's
    # hand-baked by a separate generate.py alongside /answers/ and /glossary/,
    # per Petr's explicit "static section" decision. This script still needs
    # to reference it here, or every build_pages.py re-run would silently
    # drop it from the sitemap index (it was hand-patched in once already;
    # that patch does NOT survive a re-run without this line).
    answers_line = (f'  <sitemap><loc>{SITE}/sitemap-answers.xml</loc><lastmod>{today}</lastmod></sitemap>\n'
                     if os.path.exists(os.path.join(HERE, "sitemap-answers.xml")) else "")
    # sitemap-academy.xml (2026-08-30) -- stejny pripad jako answers vys: pise
    # ho build_academy.py, ne tenhle skript, ale bez teto radky by ho kazdy
    # dalsi beh build_pages.py z indexu sitemap tise vyhodil.
    academy_line = (f'  <sitemap><loc>{SITE}/sitemap-academy.xml</loc><lastmod>{today}</lastmod></sitemap>\n'
                    if os.path.exists(os.path.join(HERE, "sitemap-academy.xml")) else "")
    write(os.path.join(HERE, "sitemap.xml"),
          '<?xml version="1.0" encoding="UTF-8"?>\n'
          '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          f'  <sitemap><loc>{SITE}/sitemap-entities.xml</loc><lastmod>{today}</lastmod></sitemap>\n'
          f'  <sitemap><loc>{SITE}/sitemap-studies.xml</loc><lastmod>{today}</lastmod></sitemap>\n'
          f'  <sitemap><loc>{SITE}/sitemap-questions.xml</loc><lastmod>{today}</lastmod></sitemap>\n'
          f'  <sitemap><loc>{SITE}/sitemap-authors.xml</loc><lastmod>{today}</lastmod></sitemap>\n'
          f'  <sitemap><loc>{SITE}/sitemap-home.xml</loc><lastmod>{today}</lastmod></sitemap>\n'
          + answers_line + academy_line +
          '</sitemapindex>\n')
    # /about/ (2026-08-23) rides in sitemap-home.xml alongside the homepage --
    # it's a hand-authored, singular top-level page like home, not a
    # per-record page like study/entity/question/author.
    pathway_events_lines = ""
    if purl:
        pathway_events_lines += (
            f'  <url><loc>{purl}</loc><changefreq>monthly</changefreq><priority>0.7</priority></url>\n')
    if eurl:
        pathway_events_lines += (
            f'  <url><loc>{eurl}</loc><changefreq>monthly</changefreq><priority>0.5</priority></url>\n')
    # /authors/, /questions/, /evidence/ (2026-09-07, SEO P0/P1) -- same
    # singular-hub treatment as pathway/events above.
    if authors_url:
        pathway_events_lines += (
            f'  <url><loc>{authors_url}</loc><changefreq>monthly</changefreq><priority>0.6</priority></url>\n')
    if questions_url:
        pathway_events_lines += (
            f'  <url><loc>{questions_url}</loc><changefreq>monthly</changefreq><priority>0.6</priority></url>\n')
    # /questions/frontier/ (2026-09-23) -- singularni hub jako /questions/ o radek
    # vys, ne per-record stranka, takze nepatri do sitemap-questions.xml. Ve V2 ji
    # bere pravidlo startswith("/questions/") v scripts/build_sitemaps.py.
    if os.path.exists(os.path.join(HERE, "questions", "frontier", "index.html")):
        pathway_events_lines += (
            f'  <url><loc>{SITE}/questions/frontier/</loc><changefreq>monthly</changefreq>'
            f'<priority>0.6</priority></url>\n')
    if evidence_url:
        pathway_events_lines += (
            f'  <url><loc>{evidence_url}</loc><changefreq>monthly</changefreq><priority>0.6</priority></url>\n')
    # /evidence/audit/ (2026-09-13, bod 7.1) -- stránku NEGENERUJE tenhle skript,
    # ale build_evidence_audit.py, který běží hned po něm. URL se sem přidává
    # napevno právě proto: kdyby se spoléhalo na existenci souboru, sitemapa by
    # se při prvním buildu lišila od druhého. Pokud se audit někdy přestane
    # stavět, musí zmizet i tenhle řádek.
    pathway_events_lines += (
        f'  <url><loc>{SITE}/evidence/audit/</loc><changefreq>monthly</changefreq><priority>0.5</priority></url>\n')
    # /authors/all/ (2026-09-20) -- abecední index všech medailonků. Stejný
    # případ jako /evidence/audit/ o řádek výš: stránku staví Astro v Atlas_v2,
    # ne tenhle skript, takže se URL přidává napevno. Vzniklo proto, že mřížka
    # na /authors/ má práh 3+ studie a odkazovala tak jen na 49 z 226 profilů.
    pathway_events_lines += (
        f'  <url><loc>{SITE}/authors/all/</loc><changefreq>monthly</changefreq><priority>0.5</priority></url>\n')
    # /evidence/audit/paper/ (2026-10-06) -- landing page práce pro Google
    # Scholar. Stejný případ jako /evidence/audit/ výš: staví ji
    # build_paper_page.py, ne tenhle skript, takže se URL přidává napevno,
    # aby se sitemapa nelišila mezi prvním a druhým během.
    pathway_events_lines += (
        f'  <url><loc>{SITE}/evidence/audit/paper/</loc><changefreq>monthly</changefreq>'
        f'<priority>0.6</priority></url>\n')
    write(os.path.join(HERE, "sitemap-home.xml"),
          '<?xml version="1.0" encoding="UTF-8"?>\n'
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          f'  <url><loc>{SITE}/</loc><changefreq>monthly</changefreq><priority>1.0</priority></url>\n'
          f'  <url><loc>{aurl}</loc><changefreq>monthly</changefreq><priority>0.7</priority></url>\n'
          f'  <url><loc>{durl}</loc><changefreq>monthly</changefreq><priority>0.6</priority></url>\n'
          f'  <url><loc>{changelog_url}</loc><changefreq>monthly</changefreq><priority>0.4</priority></url>\n'
          + pathway_events_lines +
          '</urlset>\n')

    # robots.txt: povolení AI crawlerů explicitně. "Allow: /" je funkčně totéž,
    # ale pojmenovaný záznam je dokumentace záměru a chrání před budoucím omylem.
    write(os.path.join(HERE, "robots.txt"),
          "# Oliver's mTOR Atlas\n"
          "# AI search crawlers are explicitly welcome: the point of this site is\n"
          "# to be cited. Most of them do not execute JavaScript, which is why the\n"
          "# /study/ and entity pages exist as pre-rendered HTML.\n\n"
          + "".join("User-agent: %s\nAllow: /\n\n" % b for b in [
              "*", "Googlebot", "Google-Extended", "Bingbot", "GPTBot",
              "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-Web",
              "anthropic-ai", "PerplexityBot", "Perplexity-User", "CCBot",
              "Applebot", "Applebot-Extended"])
          + f"Sitemap: {SITE}/sitemap.xml\n")

    # llms.txt (2026-08-04): an emerging, informal convention (llmstxt.org),
    # not yet universally read by AI crawlers, but cheap to provide -- a
    # plain-text map straight to the most citable content, so an agent
    # doesn't have to guess which of 343 URLs matter most.
    core_entities = sorted(
        [x for x in entities if len(x["studies"]) >= 8],
        key=lambda x: -len(x["studies"]))
    core_lines = "\n".join(
        f'- [{x["name"]}](https://mtor-atlas.org/{TYPE_DIR.get(x["type"],"entity")}/'
        f'{slugify(x["name"])}/): {x["type"]}, {len(x["studies"])} studies'
        for x in core_entities)
    gap_lines = "\n".join(f"- [{t}]({u})" for t, u in gap_links)
    # 8. 12. 2026: llms.txt mel 1 155 radku, z toho 1 030 profilu autoru, a
    # ani jednu vazbu drahy, prestoze vazby maji ve vyhledavani nejvic zobrazeni.
    # Do llms.txt jde 40 autoru s nejvic studiemi a 25 nejpodlozenejsich vazeb;
    # uplne vypisy (vsichni autori, vsechny vazby, entity a studie) jdou do
    # llms-full.txt.
    LLMS_AUTHORS = 40
    LLMS_RELATIONS = 25
    _auth_sorted = sorted(author_links, key=lambda tu: (-author_n.get(tu[1], 0), tu[0]))
    author_lines = "\n".join(f"- [{t}]({u}): {author_n.get(u, 0)} studies" for t, u in _auth_sorted[:LLMS_AUTHORS])
    author_lines_full = "\n".join(f"- [{t}]({u}): {author_n.get(u, 0)} studies" for t, u in _auth_sorted)
    _VERB = {"activates": "activates", "inhibits": "inhibits", "binds": "binds",
             "required-for": "is required for", "recruits": "recruits",
             "no-effect": "has no measurable effect on", "context-dependent": "acts on"}
    rel_rows = []
    try:
        _pm = json.load(open(os.path.join(HERE, "pathway", "model.json"), encoding="utf-8"))
        _lab = {n["id"]: (n.get("label") or n["id"]) for n in _pm["nodes"]}
        for _i in _pm["interactions"]:
            _ev = _i.get("evidence") or {}
            _ns, _nc = len(_ev.get("supporting") or []), len(_ev.get("conflicting") or [])
            _verb = "is associated with" if _i.get("type") == "association" else _VERB.get(_i.get("effect"), "relates to")
            # Shoda podmetu: "Rag GTPases recruit", "ATP-competitive mTOR inhibitors inhibit".
            _src = _lab.get(_i["source"], _i["source"])
            if _verb.endswith("s") and " " not in _verb and _src.split()[-1].lower().endswith(("ases", "inhibitors", "drugs", "rapalogs", "analogs", "acids", "sensors")):
                _verb = _verb[:-1]
            _claim = "%s %s %s" % (_lab.get(_i["source"], _i["source"]), _verb, _lab.get(_i["target"], _i["target"]))
            _tail = "%d supporting %s" % (_ns, "study" if _ns == 1 else "studies") + (", %d conflicting" % _nc if _nc else "")
            rel_rows.append((_ns, _claim, f"{SITE}/relation/{_i['id']}/", _tail))
    except Exception as exc:
        print("  ! llms.txt: vazby drahy nezjisteny (%s)" % exc)
    rel_rows.sort(key=lambda r: (-r[0], r[1]))
    rel_lines = "\n".join(f"- [{c}]({u}): {t}" for _, c, u, t in rel_rows[:LLMS_RELATIONS])
    rel_lines_full = "\n".join(f"- [{c}]({u}): {t}" for _, c, u, t in rel_rows)

    # /answers/ + /glossary/ (2026-08-22): hand-baked by a separate generate.py,
    # NOT written by this script -- same reasoning as the sitemap-answers.xml
    # guard above. Templated here (not hardcoded) so the list stays a single
    # source of truth if a page gets added or renamed later.
    # 8. 12. 2026: seznam se uz nepise rucne (mel 10 polozek a generate.py jich
    # dela 20). Poradi a nazvy se ctou z hotoveho rozcestniku /answers/ a <h1>
    # kazde stranky, takze llms.txt nemuze ukazovat na stranku, ktera neexistuje,
    # ani vynechat novou.
    answers_titles = []
    _ans_idx = os.path.join(HERE, "answers", "index.html")
    if os.path.exists(_ans_idx):
        for _slug in re.findall(r'href="/answers/([a-z0-9-]+)/"', open(_ans_idx, encoding="utf-8").read()):
            _ap = os.path.join(HERE, "answers", _slug, "index.html")
            if not os.path.exists(_ap) or any(_slug == x[1] for x in answers_titles):
                continue
            _h1 = re.search(r"<h1>(.*?)</h1>", open(_ap, encoding="utf-8").read(), re.S)
            if _h1:
                answers_titles.append((html.unescape(re.sub(r"<[^>]+>", "", _h1.group(1))).strip(), _slug))
    answers_section = ""
    if os.path.exists(os.path.join(HERE, "answers", "index.html")):
        answers_lines = "\n".join(
            f"- [{t}](https://mtor-atlas.org/answers/{s}/)" for t, s in answers_titles)
        answers_section = (
            "\n## Direct answers & glossary\n"
            "Plain-language answers to the questions people most often ask about mTOR, "
            "rapamycin and longevity, each graded by the same evidence system used "
            "throughout the Atlas.\n"
            "- [Answers index](https://mtor-atlas.org/answers/): all "
            f"{len(answers_titles)} answer pages\n"
            f"{answers_lines}\n"
            "- [Glossary of mTOR terms](https://mtor-atlas.org/glossary/): 30 core "
            "terms, linked to the full Atlas entry for each\n")

    # /academy/ (2026-08-30): same guard-and-template pattern as answers above.
    # The list is READ from academy_data, never retyped here -- a lesson renamed
    # in lessons.json must not be able to leave a stale title in llms.txt.
    academy_section = ""
    if os.path.exists(os.path.join(HERE, "academy", "index.html")):
        try:
            _les = {l["slug"]: l for l in json.load(
                open(os.path.join(HERE, "academy_data", "lessons.json"),
                     encoding="utf-8"))["lessons"]}
            _mods = json.load(open(os.path.join(HERE, "academy_data", "modules.json"),
                                   encoding="utf-8"))["modules"]
            _lines = []
            for _m in _mods:
                _lines.append(f'- [{_m["title"]} curriculum]'
                              f'(https://mtor-atlas.org/academy/{_m["slug"]}/): '
                              f'{len(_m["lessons"])}-lesson sequence')
                for _r in _m["lessons"]:
                    if _r["status"] != "published":
                        continue
                    _l = _les[_r["lesson"]]
                    _lines.append(
                        f'- [{_r["n"]} - {_l["title"]}]'
                        f'(https://mtor-atlas.org/academy/{_m["slug"]}/{_l["slug"]}/): '
                        f'{_l["subtitle"]}')
            academy_section = (
                "\n## Learn the mechanisms (mTOR Academy)\n"
                "Short, question-led lessons that build the mental model most mTOR papers "
                "assume. Every mechanistic claim links to the Atlas study behind it, with "
                "that study's evidence code attached, and every lesson names what is "
                "still uncertain.\n"
                "- [mTOR Academy](https://mtor-atlas.org/academy/): course overview and "
                "entry points\n"
                + "\n".join(_lines) + "\n")
            _fl = json.load(open(os.path.join(HERE, "academy_data", "modules.json"),
                                 encoding="utf-8")).get("furtherLearning")
            if _fl and os.path.exists(os.path.join(HERE, "academy", "free-courses",
                                                   "index.html")):
                _n = sum(len(g["items"]) for g in _fl["groups"])
                academy_section += (
                    f'- [{_fl["title"]}](https://mtor-atlas.org/academy/free-courses/): '
                    f'{_n} free courses, lectures and readings elsewhere (MITx, Coursera, '
                    f'iBiology, FutureLearn), each with level, certificate and how much '
                    f'mTOR it covers\n')
            for _sub, _txt in (("practice", "Practice Arena: short games on the pathway "
                                "model, scored on calibration rather than speed"),
                               ("qual", "Qualifying Exam: ten hard questions for people who "
                                "work on mTOR, placed by accuracy and calibration")):
                if os.path.exists(os.path.join(HERE, "academy", _sub, "index.html")):
                    academy_section += (f'- [{_txt.split(":")[0]}](https://mtor-atlas.org/'
                                        f'academy/{_sub}/): {_txt.split(": ", 1)[1]}\n')
        except Exception as exc:
            print("  ! llms.txt: sekce Academy přeskočena (%s)" % exc)

    # 22. 10. 2026: pocty uzlu/interakci/tras se do llms.txt psaly natvrdo
    # ("88 nodes, 119 interactions") a zastaraly. Ted z pathway/model.json;
    # kdyz model chybi, zavorka se vynecha misto stareho cisla.
    _pw_counts = ""
    try:
        _pc = json.load(open(os.path.join(HERE, "pathway", "model.json"), encoding="utf-8"))["meta"]["counts"]
        _pw_counts = " (%d nodes, %d interactions, %d guided routes)" % (
            _pc["nodes"], _pc["interactions"], _pc["routes"])
    except Exception as exc:
        print("  ! llms.txt: pocty drahy nezjisteny (%s)" % exc)
    write(os.path.join(HERE, "llms.txt"), f"""# Oliver's mTOR Atlas

> The mTOR pathway, mapped by what the evidence can actually carry. Every claim \
carries its source, the conditions it was measured under, and the point where its \
validity ends -- species, sex, dose, nutrient state, duration. {len(studies)} \
studies (mostly peer-reviewed papers, plus a few preprints and registered trials) \
labelled by study type (S = synthesis of human data, \
H = human study, A = animal model, M = molecular/in vitro, R = review), linked to \
a knowledge graph of genes, drugs, diseases and outcomes, plus a layer of named \
knowledge gaps and testable hypotheses: what the literature has tested and failed \
to show, and what it has not tested at all. Content is CC BY 4.0 -- free to cite \
and reuse with attribution to "Oliver's mTOR Atlas".

## Start here
- [Browse the Atlas](https://mtor-atlas.org/browse/): plain-HTML index of every study and topic page
- [The mTOR pathway, node by node](https://mtor-atlas.org/pathway/): the full pathway model{_pw_counts} as text -- the static form of the interactive pathway map
- [mTOR conferences & meetings](https://mtor-atlas.org/events/): upcoming and past conferences relevant to mTOR, autophagy and longevity research
- [About & Methodology](https://mtor-atlas.org/about/): who curates this, how a study is selected and evidence-graded, what the grading doesn't guarantee, correction policy
- [Full interactive Atlas](https://mtor-atlas.org/): the SPA (pathway map, keyword search over the corpus, timeline) -- requires JavaScript
- [Data & Citation](https://mtor-atlas.org/data/): dataset DOI https://doi.org/10.5281/zenodo.22059963, bio.tools/FAIRsharing registration, ORCID, license, how to cite
- [Evidence audit](https://mtor-atlas.org/evidence/audit/): what the corpus is actually built on -- share of human evidence, how much of the pathway has any human data behind it, how many links rest on a single paper, how much carries a recorded boundary condition; every figure recomputed from the corpus on each build
- [Timing](https://mtor-atlas.org/pathway/timing/): how mTOR interventions were delivered over time -- acute, intermittent, chronic, withdrawal-tested -- and which pathway links are known to depend on duration; plus time inside the cell: how each study reads the signal (snapshot, time course, live single cells, cell cycle, 24-hour clock, model) and which negative feedback loops on the map have ever been followed in time
- [Does the pattern matter more than the average?](https://mtor-atlas.org/pathway/timing/pattern/): the open question of whether the pattern of mTORC1 activity over time, not just its average level, decides outcomes like autophagy or growth -- what has been measured, what has only been modelled, and what no study in the atlas has done yet
{academy_section}{answers_section}
## Pathway links with the most evidence
Each link is a claim (source, effect, target) with its mechanism, boundary conditions, supporting and conflicting studies. All {len(rel_rows)} links: [All interactions](https://mtor-atlas.org/pathway/interactions/) and [llms-full.txt](https://mtor-atlas.org/llms-full.txt).
{rel_lines}

## Open questions & testable hypotheses
Original synthesis, not aggregated abstracts -- each page states an evidence gap, a hypothesis and a proposed experiment.
{gap_lines}

## Core pathway entities
Every entity page lists its full evidence-code breakdown and every linked study; this is a subset with the deepest evidence base.
{core_lines}

## Researchers
The {min(LLMS_AUTHORS, len(author_links))} scientists most represented in the corpus. All {len(author_links)} profiles: [Researchers](https://mtor-atlas.org/authors/) and [llms-full.txt](https://mtor-atlas.org/llms-full.txt).
{author_lines}

## Machine-readable
- [Data & Citation](https://mtor-atlas.org/data/): dataset DOI https://doi.org/10.5281/zenodo.22059963, ORCID, license, bio.tools/FAIRsharing registration, citation string
- [Data exports (CSV/JSON)](https://mtor-atlas.org/data/exports/): the full corpus as flat files, regenerated on every deploy
- [Changes to the method](https://mtor-atlas.org/changelog/): every change to the method (selection, grading, reading of evidence), with date and reason
- [Sitemap index](https://mtor-atlas.org/sitemap.xml)
- [robots.txt](https://mtor-atlas.org/robots.txt)

## License
Creative Commons Attribution 4.0 International. Reuse and citation welcome with attribution.
""")

    # llms-full.txt (8. 12. 2026): uplne vypisy, na ktere llms.txt odkazuje.
    _ent_full = "\n".join(
        f'- [{x["name"]}](https://mtor-atlas.org/{TYPE_DIR.get(x["type"],"entity")}/{slugify(x["name"])}/): {x["type"]}, {len(x["studies"])} studies'
        for x in sorted(entities, key=lambda x: (-len(x["studies"]), x["name"]))
        if (TYPE_DIR.get(x["type"], "entity"), slugify(x["name"])) in haspage)
    _ans_full = "\n".join(f"- [{t}](https://mtor-atlas.org/answers/{u}/)" for t, u in answers_titles)
    _study_full = "\n".join(
        f'- [{st["sid"]}: {(st.get("title") or "").strip()}]({SITE}/study/{st["sid"]}/): {st.get("year") or "n.d."}, evidence code {tier_bits(st.get("tier"), st.get("pyramid"))[0]}'
        for st in sorted(studies, key=lambda st: (str(st.get("year") or ""), st["sid"])))
    write(os.path.join(HERE, "llms-full.txt"), f"""# Oliver's mTOR Atlas -- full index

> Complete lists behind https://mtor-atlas.org/llms.txt: every answer page, pathway link, open question, entity page, researcher profile and study. Evidence codes describe the kind of study, not its quality: S = synthesis of human data, H = human study, A = animal model, M = molecular/in vitro, R = review, PP = preprint, RT = registered trial. Content is CC BY 4.0; cite "Oliver's mTOR Atlas", dataset DOI https://doi.org/10.5281/zenodo.22059963.

## Answers ({len(answers_titles)})
{_ans_full}

## Pathway links ({len(rel_rows)})
{rel_lines_full}

## Open questions ({len(gap_links)})
{gap_lines}

## Entity pages
{_ent_full}

## Researchers ({len(author_links)})
{author_lines_full}

## Studies ({len(studies)})
{_study_full}
""")

    print("""
%s
  stránek studií  : %d
  stránek entit   : %d   (pod prahem %d studií přeskočeno: %d)
  stránek otázek  : %d
  stránek autorů  : %d
  URL v sitemap   : %d   (bylo 1)
  zapsáno         : %d   (beze změny, nezapisováno: %d)
""" % ("DRY RUN – nic nezapsáno" if DRY else "Hotovo.",
       len([1 for k, _ in urls if k == "study"]), made, PAGE_THRESHOLD, skipped,
       len(gap_links), len(author_links),
       len(urls) + 1, STATS["written"], STATS["unchanged"]))
    if not DRY:
        print("Kontrola, že crawler bez JS opravdu něco uvidí:")
        print("  py verify_prerender.py")


if __name__ == "__main__":
    main()
