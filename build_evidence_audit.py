#!/usr/bin/env python3
"""
build_evidence_audit.py -- Evidence audit stránky (bod 7.1, 13. 9. 2026).

PROČ TOHLE EXISTUJE
-------------------
Atlas o sobě tvrdí, že drží nejen literaturu, ale i to, co literatura
neukazuje. Dokud to ale bylo jen slovy v próze, nešlo to ověřit ani citovat.
Tahle stránka z korpusu počítá, jak jeho důkazní základna doopravdy vypadá:
jaký podíl stojí na lidských datech, které části dráhy nikdo v člověku
neproměřil, kolik vazeb visí na jediné práci a kolik tvrzení má zapsané
hranice platnosti.

Výstupem je číslo, které lze citovat -- ne popis webu. To je rozdíl mezi
statistikou provozu ("máme N studií") a tvrzením o oboru ("desetina toho,
co o téhle dráze víme, stojí na lidských datech").

PARAMETRIZACE
-------------
Celá stránka se generuje z PATHWAY níž. Pro druhou dráhu (AMPK, autofagie)
stačí druhý PATHWAY dict a druhý zdroj dat -- žádná z funkcí níž neví, že
jde o mTOR. To je záměr: cílem není další stránka o mTOR, ale přenositelná
metoda hodnocení důkazní základny dráhy.

ZDROJE DAT
----------
  atlas_data/studies_baked.json  -- korpus (pole tier, pyramid, year, ...)
  atlas_data/relations_baked.json -- hrany dráhy (pole tiers, st, ctx, status)

Od 2026-09-30 je zdrojem hran jen Airtable Relations; relations_bake.py je
peče do relations_baked.json a odtud je čte i tahle stránka (dřív z kopie
ATLAS_EDGES v index.html).

SPUŠTĚNÍ
--------
    py build_evidence_audit.py            # zapíše evidence/audit/index.html
    py build_evidence_audit.py --dry-run  # jen vypíše čísla, nic nezapisuje
"""
import collections
import io
import json
import os
import re
import sys
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from build_pages import SITE, shell, e  # noqa: E402
from build_pathway_model import NON_CAUSAL_TYPES  # noqa: E402

# --------------------------------------------------------------------------
# Konfigurace dráhy. Druhá dráha = druhý dict, nic jiného.
# --------------------------------------------------------------------------
PATHWAY = {
    "key": "mtor",
    "name": "mTOR",
    "out": "evidence/audit",
    "url": SITE + "/evidence/audit/",
    "studies": "atlas_data/studies_baked.json",
    "edges_from_index": "index.html",
}

# Evidence kódy, jak je vidí čtenář. Pořadí = síla pro tvrzení o člověku.
TIER_ORDER = ["A", "B", "C", "D"]
TIER_LABEL = {
    "A": "S &mdash; synthesis of human data",
    "B": "H &mdash; human study",
    "C": "A &mdash; animal model",
    "D": "M &mdash; molecular / in vitro / review",
}
HUMAN_TIERS = ("A", "B")
BUCKET = 5  # šířka časového okna v letech


# --------------------------------------------------------------------------
# Načtení
# --------------------------------------------------------------------------
def _load_studies(path):
    d = json.load(io.open(os.path.join(HERE, path), encoding="utf-8"))
    return d["studies"] if isinstance(d, dict) and "studies" in d else d


def _load_edges(path=None):
    """Publikované hrany z atlas_data/relations_baked.json, v tvaru ATLAS_EDGES.
    Argument `path` je pozůstatek čtení z index.html a ignoruje se.

    Tvar ATLAS_EDGES je ZÁMĚRNĚ tenčí než plný záznam hrany (ATLAS_EDGE_KEYS)
    a pole `type` v něm není. Tahle stránka ho ale potřebuje, aby neoznačila
    asociaci za kauzální vazbu, takže se sem `type` dotahuje z plných záznamů.
    Je to tatáž past, na kterou narazil audit 2026-12-20: když jedna věc žije
    ve dvou reprezentacích a kontrola čte tu tenčí, chybu nevidí. Nepřidávat
    `type` do ATLAS_EDGE_KEYS kvůli tomuhle -- index.html by se zbytečně
    nafoukl o pole, které SPA nepoužívá."""
    import relations_bake
    full = {r.get("id"): r for r in relations_bake.load()}
    rows = relations_bake.atlas_edges()
    for row in rows:
        src = full.get(row.get("id")) or {}
        row["type"] = src.get("type") or ""
    return rows


def tier_of(rec):
    return (rec.get("tier") or "")[:1]


def best_tier(edge):
    """Nejlepší evidence tier mezi studiemi, které tu hranu citují."""
    have = {t[:1] for t in (edge.get("tiers") or []) if t}
    for t in TIER_ORDER:
        if t in have:
            return t
    return None


# --------------------------------------------------------------------------
# Metriky. Každá vrací dict; žádná netiskne ani nic nevymýšlí.
# --------------------------------------------------------------------------
def code_of(rec):
    """Reader-facing evidence code for a study, from the one place that decides it.

    2026-11-06: this page used to print "M - molecular / in vitro / review" as a
    single row, so a narrative review and a primary molecular experiment were the
    same number -- and that number was the headline of the page. The split already
    existed in the data (Pyramid_Level) and in the display layer, and is taken from
    chrome_shared.tier_bits so this file does not become a second place that decides
    what a code means.
    """
    import chrome_shared
    return chrome_shared.tier_bits(rec.get("tier"), rec.get("pyramid"))[0]


# Kódy, jak je vidí čtenář, v pořadí síly pro tvrzení o člověku. M a R sedí
# na stejné příčce (oba jsou uvnitř tieru D), ale nejsou to stejné důkazy.
CODE_ORDER = ["S", "H", "A", "M", "R"]
CODE_LABEL = {
    "S": "S &mdash; synthesis of human data",
    "H": "H &mdash; human study",
    "A": "A &mdash; animal model",
    "M": "M &mdash; molecular (cells, biochemistry, structure)",
    "R": "R &mdash; review, secondary literature",
}
HUMAN_CODES = ("S", "H")


def corpus_mix(studies):
    c = collections.Counter(code_of(s) or "?" for s in studies)
    n = len(studies)
    rows = [(t, CODE_LABEL[t], c.get(t, 0), 100.0 * c.get(t, 0) / n)
            for t in CODE_ORDER]
    off = n - sum(c.get(t, 0) for t in CODE_ORDER)
    human = sum(c.get(t, 0) for t in HUMAN_CODES)
    return {"n": n, "rows": rows, "off_ladder": off,
            "human": human, "human_pct": 100.0 * human / n,
            "molecular": c.get("M", 0), "review": c.get("R", 0)}


def human_over_time(studies):
    b = collections.defaultdict(lambda: [0, 0])
    undated = 0
    for s in studies:
        try:
            y = int(s.get("year"))
        except (TypeError, ValueError):
            undated += 1
            continue
        k = (y // BUCKET) * BUCKET
        b[k][0] += 1
        if tier_of(s) in HUMAN_TIERS:
            b[k][1] += 1
    rows = [(k, k + BUCKET - 1, n, h, 100.0 * h / n) for k, (n, h) in sorted(b.items())]
    return {"rows": rows, "undated": undated}


def is_causal(edge):
    """Nese hrana kauzalni tvrzeni? Seznam typu se importuje z
    build_pathway_model, aby nezil na dvou mistech (externi audit 2026-12-20:
    stranka hlasila vsech 144 vazeb jako kauzalni, ackoli MTORC1-RCC je
    typovana jako association a model ji uz od 10. 10. 2026 publikuje s
    causal=False)."""
    return (edge.get("type") or "") not in NON_CAUSAL_TYPES


def pathway_coverage(edges):
    c = collections.Counter(best_tier(x) or "?" for x in edges)
    n = len(edges)
    human = sum(c.get(t, 0) for t in HUMAN_TIERS)
    mech_only = c.get("D", 0)
    desert = sorted(x["id"] for x in edges if best_tier(x) not in HUMAN_TIERS)
    noncausal = sorted(x["id"] for x in edges if not is_causal(x))
    return {"n": n, "counts": dict(c), "human": human,
            "human_pct": 100.0 * human / n,
            "mech_only": mech_only, "mech_pct": 100.0 * mech_only / n,
            "desert": desert,
            "causal": n - len(noncausal), "noncausal": noncausal}


HUMAN_MATERIAL = os.path.join(HERE, "atlas_data", "human_material.json")


def human_layers(studies, edges):
    """Tri ruzne veci, ktere jedno cislo "lidska evidence" slevalo dohromady
    (externi audit 2026-12-09):
      1. clinical  -- hranu podpira studie s kodem S nebo H,
      2. mechanistic -- hranu podpira studie A/M, ktera obsahuje lidsky material
         (biopsie, nadory lecenych pacientu); seznam je rucne vedeny
         atlas_data/human_material.json, takze je to dolni mez,
      3. conflicting -- mezi konfliktnimi studiemi je studie S nebo H; lidska
         data existuji, ale tvrzeni nepodporuji (napr. RAPA-LONGEVITY / STE2026).
    Kategorie 1 a 2 se nepreryvaji (hrana s klinickou oporou se do 2 nepocita),
    3 se muze prekryvat s obema."""
    tier = {x.get("sid"): tier_of(x) for x in studies}
    try:
        doc = json.load(io.open(HUMAN_MATERIAL, encoding="utf-8"))
    except Exception as ex:
        raise SystemExit("atlas_data/human_material.json: %s" % ex)
    problems, hm = [], {}
    for en in doc.get("entries", []):
        sid = en.get("sid")
        if sid not in tier:
            problems.append("%s: unknown SID" % sid)
        elif tier[sid] in HUMAN_TIERS:
            problems.append("%s: already coded S/H, does not belong in human_material.json" % sid)
        elif not (en.get("basis") or "").strip():
            problems.append("%s: empty basis" % sid)
        else:
            hm[sid] = en
    if problems:
        raise SystemExit("human_material.json: " + "; ".join(problems))
    clinical = sorted(x["id"] for x in edges if best_tier(x) in HUMAN_TIERS)
    cset = set(clinical)
    mech = sorted(x["id"] for x in edges
                  if x["id"] not in cset and set(x.get("st") or []) & set(hm))
    conf = sorted(x["id"] for x in edges
                  if any(tier.get(s) in HUMAN_TIERS for s in (x.get("cf") or [])))
    # Externi audit 2026-12-20: radek "Clinical or outcome" pocital kazdou
    # studii s kodem S/H, jenze kod H nese i observacni a geneticke prace.
    # RHEB-MTORC1 tak vychazelo jako klinicky podlozene, ackoli jeho lidska
    # opora jsou kohorty se somatickymi variantami RHEB (BAL2019, LEE2021) --
    # presne ten rozdil, ktery boundary te hrany sam popisuje. Rozliseni uz
    # v datech je: pole Pyramid_Level. Nepotrebuje rucne vedeny seznam.
    pyr = {x.get("sid"): (x.get("pyramid") or "") for x in studies}
    trial, obs = [], []
    for x in edges:
        if x["id"] not in cset:
            continue
        kinds = set(pyr.get(s, "") for s in (x.get("st") or [])
                    if tier.get(s) in HUMAN_TIERS)
        if any(k.startswith(("1 -", "2 -")) for k in kinds):
            trial.append(x["id"])
        else:
            obs.append(x["id"])
    n = len(edges)
    return {"n": n, "clinical": clinical, "mechanistic": mech, "conflicting": conf,
            "trial": sorted(trial), "observational": sorted(obs),
            "material_sids": sorted(hm),
            "none": n - len(cset | set(mech))}


def single_study_edges(edges):
    one = sorted(x["id"] for x in edges if len(x.get("st") or []) == 1)
    return {"n": len(one), "pct": 100.0 * len(one) / len(edges), "ids": one}


# Tagy, které nejsou psané rukou, ale počítané ze stavu hrany (sync_relations.py,
# blok DERIVED_TAGS). Na stránce se oddělují, protože říkají něco jiného:
# "tahle hrana stojí na jedné práci" je fakt o korpusu, "platí jen u samic" je
# fakt o biologii.
DERIVED_TAGS = {"time-dependent", "reversible-on-withdrawal",
                "single-study", "direction-contested"}
TAG_BLURB = {
    "sex-specific": "shown in one sex only",
    "single-species": "shown in one species and not tested elsewhere",
    "cell-line-only": "the studies cited for this link used cell culture only",
    "tissue-specific": "holds in particular tissues or cell types",
    "diet-dependent": "depends on the diet the animal was on",
    "nutrient-state-dependent": "depends on whether the cell is fed or starved",
    "dose-dependent": "depends on the dose, not merely on the drug being present",
    "time-dependent": "depends on how long the exposure lasted",
    "reversible-on-withdrawal": "the effect goes away when the intervention stops",
    "single-study": "the whole link rests on one paper in this corpus",
    "direction-contested": "the Atlas records the direction, mechanism or scope of this link as disputed",
}
# Zobrazovaný název tagu tam, kde se liší od id (id zůstává kvůli datům a dotazům).
TAG_LABEL = {"direction-contested": "contested"}
# Odvozené technicky (sync_relations.py), ale ze stavu Contested, který nastavuje
# kurátor ručně. Na stránce proto nepatří do skupiny "Computed from the corpus"
# (audit 21. 9. 2026). Kontrola sirotků výš dál používá DERIVED_TAGS.
CURATED_DERIVED = {"direction-contested"}


def boundary_coverage(edges):
    with_ctx = [x for x in edges if (x.get("ctx") or "").strip()]
    by_tag = collections.defaultdict(list)
    for x in edges:
        for t in (x.get("tags") or []):
            by_tag[t].append(x["id"])
    tagged = [x for x in edges if (x.get("tags") or [])]

    # Kontrola, ne dekorace: ruční tag na hraně bez Context_Note znamená
    # tvrzení bez opory v próze -- přesně to, co pravidlo u pole zakazuje.
    # Odvozené tagy se počítají ze stavu hrany, takže prózu mít nemusí.
    orphans = sorted(x["id"] for x in edges
                     if (set(x.get("tags") or []) - DERIVED_TAGS)
                     and not (x.get("ctx") or "").strip())

    # Hranice napsaná větou a hranice strojově dotazovatelná nejsou totéž.
    # Do 2026-11-06 stránka tvrdila, že každá zaznamenaná hranice nese i
    # strojový typ; ve skutečnosti ho nese menšina hran, a u části z nich
    # jen tagy odvozené ze stavu korpusu, ne z prózy. Obě čísla se teď
    # počítají a tisknou, aby text nemohl tvrdit víc, než data nesou.
    hand_tagged = [x for x in edges if (set(x.get("tags") or []) - DERIVED_TAGS)]

    return {"n": len(with_ctx), "total": len(edges),
            "pct": 100.0 * len(with_ctx) / len(edges),
            "tagged": len(tagged), "hand_tagged": len(hand_tagged),
            "by_tag": dict(by_tag), "orphans": orphans}


def curation_state(edges):
    c = collections.Counter(x.get("status") or "(unset)" for x in edges)
    # Contested je tvrzení o konsenzu, ne o recenzi: sporná hrana je stejně
    # nerecenzovaná jako Proposed. Recenzovaná je jen Confirmed.
    return {"counts": dict(c), "total": len(edges),
            "unreviewed": len(edges) - c.get("Confirmed", 0),
            "proposed": c.get("Proposed", 0), "contested": c.get("Contested", 0),
            "confirmed": c.get("Confirmed", 0),
            # 2026-10-09: kontrola vedcem mimo projekt, jen se souhlasem
            # (relations_bake.py dava "checked" jen pri Check_Consent).
            "checked": sorted(((x["id"], x["checked"]) for x in edges if x.get("checked")),
                              key=lambda t: (t[1].get("date") or "", t[0]))}


NEGATIVE_RESULTS = os.path.join(HERE, "atlas_data", "negative_results.json")


def negative_mapping(neg, edges):
    """Ke kazde Negative_result studii: jake tvrzeni se testovalo a proc z toho je
    / neni nulova hrana (atlas_data/negative_results.json, rucne vedeny).
    Vraci (entries, problems). Externi audit 2026-10-15 (M-04): pet negativnich
    studii, zadna hrana se znamenkem no-effect -- bez zaznamu nebylo poznat, jestli
    je to mezera, nebo spravne rozhodnuti."""
    problems = []
    try:
        doc = json.load(open(NEGATIVE_RESULTS, encoding="utf-8"))
        entries = doc.get("entries", [])
    except (OSError, ValueError) as ex:
        return [], ["negative_results.json: %s" % ex]
    by_sid = {x.get("sid"): x for x in entries}
    edge_by_id = {x["id"]: x for x in edges}
    for s in neg:
        sid = s.get("sid")
        x = by_sid.get(sid)
        if not x:
            problems.append("Negative_result studie %s nema zaznam v negative_results.json "
                            "(testovane tvrzeni + proc neni / je nulova hrana)" % sid)
            continue
        for k in ("tested_claim", "model", "endpoint", "reason"):
            if not (x.get(k) or "").strip():
                problems.append("negative_results.json: %s nema pole %s" % (sid, k))
        rid = x.get("relation")
        if rid:
            ed = edge_by_id.get(rid)
            if not ed:
                problems.append("negative_results.json: %s odkazuje na neexistujici hranu %s" % (sid, rid))
            else:
                role = x.get("relation_role")
                cited = (ed.get("cf") or []) if role == "conflicting_study" else (ed.get("st") or [])
                if sid not in cited:
                    problems.append("negative_results.json: hrana %s necituje %s jako %s"
                                    % (rid, sid, role))
        if x.get("null_edge") and not any(e_.get("sign") == "no-effect" and sid in (e_.get("st") or [])
                                          for e_ in edges):
            problems.append("negative_results.json: %s hlasi null_edge, ale zadna hrana no-effect ji necituje" % sid)
    known = {s.get("sid") for s in neg}
    for sid in by_sid:
        if sid not in known:
            problems.append("negative_results.json: %s uz neni Negative_result" % sid)
    return entries, problems


def null_results(studies, edges):
    neg = [s for s in studies if s.get("category") == "Negative_result"]
    no_effect = [x for x in edges if x.get("sign") == "no-effect"]
    entries, problems = negative_mapping(neg, edges)
    return {"studies": len(neg), "edges": len(no_effect),
            "study_ids": sorted(s["sid"] for s in neg if s.get("sid")),
            "mapping": entries, "mapping_problems": problems}


def retracted(studies):
    """Studie stazene casopisem. Zustavaji v Atlasu, aby odkazy fungovaly, ale
    nikdy nesmi vstoupit do dukazni statistiky: cislo "kolik toho stoji na
    lidskych datech" by jinak zapocitalo praci, kterou obor stahl.

    Rozhodnuti 2026-12-18 (prvni pripad WYA2018) rika "se stitkem Retracted a
    mimo pocty/dukazy" a sync_airtable.py u toho pole tutez vetu opakuje --
    jenze to az do auditu 2026-12-20 nikdo neprovedl: pole se synchronizovalo,
    a vsechny pocty ho dal ignorovaly. Odtud ta funkce."""
    return [x for x in studies if (x.get("retracted_on") or "").strip()]


def compute(cfg):
    all_studies = _load_studies(cfg["studies"])
    gone = retracted(all_studies)
    gone_sids = {x.get("sid") for x in gone}
    studies = [x for x in all_studies if x.get("sid") not in gone_sids]
    edges = _load_edges(cfg["edges_from_index"])
    # Hrana, ktera cituje stazenou studii, se NEMAZE a build se kvuli ni
    # nezastavuje: rozhodnuti 2026-12-18 rika, ze zmeny hran citujicich
    # stazenou praci zustavaji na Petrovi a Oliverovi. Stranka je ale musi
    # pojmenovat, jinak by podil "s lidskou oporou" tise stal na praci, kterou
    # obor stahl.
    hit = sorted(x["id"] for x in edges
                 if gone_sids & set((x.get("st") or []) + (x.get("cf") or [])))
    return {
        "retracted": {"n": len(gone),
                      "sids": sorted(s for s in gone_sids if s),
                      "corpus_total": len(all_studies),
                      "edges": hit},
        "mix": corpus_mix(studies),
        "time": human_over_time(studies),
        "cover": pathway_coverage(edges),
        "layers": human_layers(studies, edges),
        "single": single_study_edges(edges),
        "boundary": boundary_coverage(edges),
        "curation": curation_state(edges),
        "nulls": null_results(studies, edges),
    }


# --------------------------------------------------------------------------
# Render
# --------------------------------------------------------------------------
CSS = """
.aud-lead{font-size:1.05rem;line-height:1.65;max-width:62ch}
.aud-figure{display:flex;flex-wrap:wrap;gap:18px;margin:22px 0}
.aud-fig{flex:1 1 170px;min-width:150px;border:1px solid var(--line);
  border-radius:10px;padding:14px 16px;background:var(--card)}
.aud-fig .n{font-size:2rem;font-weight:700;line-height:1.1;color:var(--teal-deep)}
.aud-fig .l{font-size:.86rem;line-height:1.4;margin-top:4px;opacity:.85}
table.aud{border-collapse:collapse;width:100%;margin:16px 0;font-size:.93rem}
table.aud th,table.aud td{border-bottom:1px solid var(--line);padding:7px 10px;
  text-align:left;vertical-align:top}
table.aud th{font-weight:600;background:var(--card)}
table.aud td.num,table.aud th.num{text-align:right;font-variant-numeric:tabular-nums}
.aud-bar{display:block;height:7px;border-radius:4px;background:var(--teal);
  min-width:2px;margin-top:4px}
.aud-note{border-left:3px solid var(--teal);padding:10px 0 10px 14px;
  margin:16px 0;font-size:.93rem;line-height:1.55;max-width:62ch}
.aud-note code{font-size:.9em}
.aud-caveat{border-left:3px solid var(--amber,#c8892a);padding:10px 0 10px 14px;
  margin:20px 0;background:transparent}
.aud-caveat b{display:block;margin-bottom:4px}
.aud-ids{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.82rem;
  line-height:1.7;word-break:break-word;opacity:.9}
"""


def _bar(pct, scale=1.0):
    return '<span class="aud-bar" style="width:%.1f%%"></span>' % max(0.0, min(100.0, pct * scale))


def _fig(n, label):
    return '<div class="aud-fig"><div class="n">%s</div><div class="l">%s</div></div>' % (n, label)


def render(cfg, m):
    name = cfg["name"]
    mix, tm, cov = m["mix"], m["time"], m["cover"]
    _ids = lambda xs: ", ".join('<a href="%s/relation/%s/">%s</a>' % (SITE, i, i) for i in xs)
    sng, bnd, cur, nul = m["single"], m["boundary"], m["curation"], m["nulls"]
    P = []
    A = P.append

    A('<h1>Evidence audit of the Atlas&rsquo;s %s corpus</h1>' % e(name))
    A('<p class="aud-lead">This page measures the Atlas against itself. Not how '
      'many studies it holds &mdash; that number says nothing about the field &mdash; '
      'but what kind of evidence this Atlas&rsquo;s %s pathway map is built on: how much of it '
      'reaches a human, which parts of the map have no human study cited behind them, how '
      'many links in the map rest on a single paper, and how much of what is claimed '
      'carries a recorded boundary.</p>' % e(name))
    A('<p class="aud-lead">Every number below is computed from the corpus at build '
      'time, never written by hand. The method is at the bottom, so anyone can '
      'recompute them or apply the same audit to a different pathway.</p>')

    # --- headline figures ---
    A('<div class="aud-figure">')
    A(_fig("%.1f&nbsp;%%" % mix["human_pct"], "of the corpus is human evidence (%d of %d studies)" % (mix["human"], mix["n"])))
    A(_fig("%.0f&nbsp;%%" % cov["mech_pct"], "of pathway links rest on mechanistic or review papers alone"))
    A(_fig("%.0f&nbsp;%%" % sng["pct"], "of pathway links are carried by a single paper"))
    A(_fig("%.0f&nbsp;%%" % bnd["pct"], "of links record the conditions they hold under"))
    A('</div>')

    # --- 1. what the corpus is made of ---
    A('<h2 id="what-the-corpus-is-made-of">What the corpus is made of</h2>')
    # Externi audit 2026-12-20: stazena studie se dal pocitala do korpusu i do
    # dukazni statistiky. Od ted se vykazuje zvlast a do zadneho podilu nize
    # nevstupuje.
    _ret = m["retracted"]
    if _ret["n"]:
        A('<p class="aud-note"><strong>Retracted work is counted separately.</strong> '
          'The Atlas holds %d records in all. %s of them %s been retracted by the '
          'journal that published %s (%s), so %s kept for the links and the history '
          'but %s out of every count and proportion on this page. Every figure below '
          'is computed over the %d records that stand.</p>'
          % (_ret["corpus_total"],
             {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five"}.get(
                 _ret["n"], str(_ret["n"])),
             "has" if _ret["n"] == 1 else "have",
             "it" if _ret["n"] == 1 else "them",
             ", ".join('<a href="%s/study/%s/">%s</a>' % (SITE, x, x)
                       for x in _ret["sids"]),
             "it is" if _ret["n"] == 1 else "they are",
             "is" if _ret["n"] == 1 else "are",
             mix["n"]))
        if _ret["edges"]:
            A('<p class="aud-note">%d link%s in the map still cite%s a retracted '
              'paper among %s supporting or conflicting studies (%s). The citation is '
              'left in place so the record stays traceable, and the retracted paper is '
              'not treated as evidence; what each of those links should rest on instead '
              'is an open curation decision, not something this build decides.</p>'
              % (len(_ret["edges"]),
                 "" if len(_ret["edges"]) == 1 else "s",
                 "s" if len(_ret["edges"]) == 1 else "",
                 "its" if len(_ret["edges"]) == 1 else "their",
                 _ids(_ret["edges"])))
    A('<p>Each study carries a code for the <em>kind of claim it can support</em>, '
      'not for how good it is. A mechanistic paper is not worse than a trial; it '
      'answers a different question. The distribution matters because a pathway '
      'described almost entirely by molecular work supports conclusions about '
      'molecules, not about people.</p>')
    A('<table class="aud"><thead><tr><th>Evidence code</th><th class="num">Studies</th>'
      '<th class="num">Share</th><th>&nbsp;</th></tr></thead><tbody>')
    for t, label, n, pct in mix["rows"]:
        A('<tr><td>%s</td><td class="num">%d</td><td class="num">%.1f&nbsp;%%</td>'
          '<td>%s</td></tr>' % (label, n, pct, _bar(pct)))
    if mix["off_ladder"]:
        A('<tr><td>Off the ladder (preprint, registered trial)</td>'
          '<td class="num">%d</td><td class="num">%.1f&nbsp;%%</td><td>%s</td></tr>'
          % (mix["off_ladder"], 100.0 * mix["off_ladder"] / mix["n"],
             _bar(100.0 * mix["off_ladder"] / mix["n"])))
    A('</tbody></table>')
    A('<p><strong>%d of %d studies &mdash; %.1f&nbsp;%% &mdash; are human evidence.</strong> '
      'Almost everything else is animal, cellular or theoretical%s. That is the single most '
      'important number on this page, and it is a fact about this collection, not a '
      'measurement of the field. Read it as a count of study LABELS: each record '
      'carries one code for the kind of study it mainly is, so a paper that mixes a '
      'human component with animal or cell work is counted once, under its main code. '
      'ORE2006 and CAR2008 are the clearest examples -- both include patient material '
      'alongside experimental work, and a single code hides that. The number is '
      'therefore a floor on human experimental components, not an exhaustive count '
      'of them.</p>'
      % (mix["human"], mix["n"], mix["human_pct"],
         (" (the %d off-ladder records are preprints and registered trials, which can "
          "include human studies not yet reported)" % mix["off_ladder"]) if mix["off_ladder"] else ""))
    A('<p>M and R are listed apart on purpose. Both sit on the same rung of the '
      'internal grade, but a primary molecular experiment and a narrative review are '
      'not the same kind of evidence: one reports a measurement, the other reports '
      'what other papers measured. The corpus holds <strong>%d molecular studies and '
      '%d reviews</strong>. Where this page grades a pathway <em>link</em> rather than '
      'a study, the two cannot be separated, because a link can cite both and is '
      'graded by the strongest study behind it &mdash; so a link shown at that rung '
      'may rest on primary work, on a review, or on both.</p>'
      % (mix["molecular"], mix["review"]))

    # --- 2. over time ---
    A('<h2 id="does-it-reach-people">Is this corpus&rsquo;s human share rising over time?</h2>')
    A('<p>If the pathway were maturing towards clinical use, the share of human work '
      'would rise over time. Here is what the corpus shows, by five-year window.</p>')
    A('<table class="aud"><thead><tr><th>Period</th><th class="num">Studies</th>'
      '<th class="num">Human</th><th class="num">Share</th><th>&nbsp;</th></tr></thead><tbody>')
    for lo, hi, n, h, pct in tm["rows"]:
        A('<tr><td>%d&ndash;%d</td><td class="num">%d</td><td class="num">%d</td>'
          '<td class="num">%.0f&nbsp;%%</td><td>%s</td></tr>'
          % (lo, hi, n, h, pct, _bar(pct, 2.5)))
    A('</tbody></table>')
    A('<div class="aud-caveat"><b>Read this row-count with care.</b> The number of '
      'studies per period is a fact about <em>this corpus</em>, not about the field. '
      'Curation began with landmark papers, which cluster in the years a discovery '
      'was made, and then continued with current literature as it appeared. A thin '
      'period means the Atlas has not covered it, not that the field was quiet. The '
      'human <em>share</em> within a period is the more meaningful column, and even '
      'that is only as representative as the selection behind it.</div>')

    # --- 3. pathway coverage ---
    A('<h2 id="pathway-coverage">Which parts of the pathway reach a human</h2>')
    # Externi audit 2026-12-20: tahle veta hlasila vsech %d vazeb jako kauzalni.
    # Jedna z nich je typovana jako association (MTORC1-RCC) a model ji od
    # 10. 10. 2026 publikuje s causal=False -- chyba byla uz jen v agregovanem
    # cisle a v terminologii teto stranky, ne v datech.
    _nc = cov["noncausal"]
    A('<p>The map holds %d links. %d of them state a causal claim; %s, '
      'which records a statistical association without asserting that one thing '
      'drives the other. Every link must cite at least one study in the corpus. '
      'Grading every link by the strongest evidence behind it shows where the '
      'pathway is understood in people and where it is understood only in '
      'cells.</p>'
      % (cov["n"], cov["causal"],
         ("the remaining one is %s" % _ids(_nc)) if len(_nc) == 1
         else ("the remaining %d are %s" % (len(_nc), _ids(_nc)))
         if _nc else "none of the rest is non-causal"))
    A('<table class="aud"><thead><tr><th>Strongest evidence behind the link</th>'
      '<th class="num">Links</th><th class="num">Share</th><th>&nbsp;</th></tr></thead><tbody>')
    for t in TIER_ORDER:
        n = cov["counts"].get(t, 0)
        if not n:
            continue
        pct = 100.0 * n / cov["n"]
        A('<tr><td>%s</td><td class="num">%d</td><td class="num">%.0f&nbsp;%%</td>'
          '<td>%s</td></tr>' % (TIER_LABEL[t], n, pct, _bar(pct)))
    A('</tbody></table>')
    A('<p><strong>%d of %d links (%.0f&nbsp;%%) have any human evidence behind them; '
      '%d (%.0f&nbsp;%%) rest on mechanistic or review papers alone.</strong> This is the '
      'quantified form of what the Atlas elsewhere calls the human endpoint desert.</p>'
      % (cov["human"], cov["n"], cov["human_pct"], cov["mech_only"], cov["mech_pct"]))

    # Externi audit 2026-12-09: "lidska evidence" jako jedno cislo michala tri
    # ruzne veci. Tabulka je rozdeluje; definice jsou v human_layers().
    lay = m["layers"]
    A('<h3 id="human-evidence-kinds">Three kinds of human evidence</h3>')
    A('<p>&ldquo;Human evidence&rdquo; can mean three different things, and one number '
      'used to hide the difference. The table separates them.</p>')
    A('<table class="aud"><thead><tr><th>Kind of human evidence behind the link</th>'
      '<th class="num">Links</th><th>Which</th></tr></thead><tbody>')
    A('<tr><td>Clinical trial or synthesis: a human trial (or a systematic review of '
      'trials) supports the link</td>'
      '<td class="num">%d</td><td>%s</td></tr>' % (len(lay["trial"]), _ids(lay["trial"])))
    A('<tr><td>Human observational or genetic only: the human support is a cohort, '
      'case series or genetic study, not a trial</td>'
      '<td class="num">%d</td><td>%s</td></tr>'
      % (len(lay["observational"]), _ids(lay["observational"])))
    A('<tr><td>Human material only: the support is coded A or M but includes patient '
      'biopsies or tumours from treated patients</td><td class="num">%d</td><td>%s</td></tr>'
      % (len(lay["mechanistic"]), _ids(lay["mechanistic"])))
    A('<tr><td>Conflicting: a human study (S or H) is linked as conflicting, so human data '
      'exist but do not support the claim</td><td class="num">%d</td><td>%s</td></tr>'
      % (len(lay["conflicting"]), _ids(lay["conflicting"])))
    A('</tbody></table>')
    A('<p>The first three rows do not overlap: a link with human support is counted in '
      'exactly one of them. The last row can overlap with any. The split between the '
      'first two rows is read from each study&rsquo;s place on the evidence ladder, so '
      '&ldquo;supported in people&rdquo; is never allowed to stand in for &ldquo;tested '
      'in a trial&rdquo;: a genetic cohort showing that the pathway runs hot when a gene '
      'is altered is human evidence, but it is not a measured clinical effect. The third '
      'row rests on a hand-kept list of studies with human material (%s), so it is a '
      'floor, not a complete count. %d of %d links have neither human support nor human '
      'material behind them.</p>'
      % (", ".join(lay["material_sids"]), lay["none"], lay["n"]))

    # --- 4. single-study links ---
    A('<h2 id="single-study-links">How much rests on one paper</h2>')
    # N10 (audit 2026-10-10): "unreplicated" byl prestrelek. Jedna podpurna
    # prace V TOMHLE KORPUSU nedokazuje, ze v oboru replikace neexistuje --
    # ani ze ta jedna prace neobsahuje nekolik nezavislych experimentu.
    A('<p>A link cited by one study is not wrong. It is supported by one indexed '
      'publication in this corpus, which is a different thing, and it is the first '
      'place to look when a result fails to reproduce. Note what that count is not: '
      'it counts publications indexed here, so it does not establish that the field '
      'holds no replication, and a single paper often carries several independent '
      'experiments.</p>')
    A('<p><strong>%d of %d links (%.0f&nbsp;%%) are carried by a single paper in this '
      'corpus.</strong> Some of those papers are definitive structures; others are one '
      'result nobody has repeated. The Atlas does not currently distinguish the two, '
      'and that is itself a gap.</p>' % (sng["n"], cov["n"], sng["pct"]))
    A('<p class="aud-ids">%s</p>' % e(", ".join(sng["ids"])))

    # --- 5. boundary layer ---
    A('<h2 id="boundary-layer">How much carries its boundary</h2>')
    A('<p>A claim without its conditions is a claim that has quietly been generalised. '
      'The Atlas records, for each link, the species, tissue, dose, nutrient state or '
      'duration the finding was established under &mdash; the point where it stops '
      'being universal.</p>')
    # 2026-12-31: veta o "zbytku" se tiskla i pri 100% pokryti, kde zadny zbytek
    # neni -- pozustatek z doby, kdy hranici mela mensina hran (41 % v zari).
    # Na strance o metode cte takova veta, jako by Atlas nevedel, kolik hran
    # hranici ma. Podmineno poctem, aby se vratila sama, az pribude hrana bez ni.
    A('<p><strong>%d of %d links (%.0f&nbsp;%%) carry a recorded boundary condition.</strong>%s '
      'Treating a blank as "holds everywhere" is the exact error this layer exists '
      'to prevent.</p>'
      % (bnd["n"], bnd["total"], bnd["pct"],
         '' if bnd["n"] >= bnd["total"] else
         ' The remainder are not thereby unconditional: they are links where the '
         'boundary has not yet been written down.'))

    if bnd["by_tag"]:
        A('<h3 id="boundary-kinds">What kind of boundary</h3>')
        A('<p>The sentence is for a reader; the tag is what makes it answerable. '
          '"Female mice only in SEL2009" is clear to anyone and invisible to a '
          'query, which is why recorded boundaries are also given a '
          'machine-readable kind &mdash; but that tagging is still partial, and '
          'the numbers below say how partial. '
          '<strong>%d of %d links (%.0f&nbsp;%%) carry at least one kind, and %d '
          'carry a hand-written one</strong>; the rest state their boundary in '
          'prose only. A tag is only added where the boundary sentence actually '
          'carries that condition, so the gap closes as the prose is written, not '
          'by labelling links more confidently than they were measured. '
          'The first group below describes the biology; the second records a '
          'curator&rsquo;s judgement that the link is disputed; the third is computed '
          'from the state of the corpus rather than written by hand.</p>'
          % (bnd["tagged"], bnd["total"],
             100.0 * bnd["tagged"] / bnd["total"], bnd["hand_tagged"]))
        for heading, keys in (
            ("Boundaries on the biology",
             [t for t in sorted(bnd["by_tag"]) if t not in DERIVED_TAGS]),
            ("Set by the curator",
             [t for t in sorted(bnd["by_tag"]) if t in CURATED_DERIVED]),
            ("Computed from the corpus",
             [t for t in sorted(bnd["by_tag"]) if t in DERIVED_TAGS - CURATED_DERIVED])):
            if not keys:
                continue
            A('<p><strong>%s</strong></p>' % heading)
            A('<table class="aud"><thead><tr><th>Kind</th><th class="num">Links</th>'
              '<th>Which</th></tr></thead><tbody>')
            for t in keys:
                ids = sorted(bnd["by_tag"][t])
                shown = ", ".join("<code>%s</code>" % e(i) for i in ids[:8])
                if len(ids) > 8:
                    shown += " and %d more" % (len(ids) - 8)
                A('<tr><td><strong>%s</strong><br><span style="font-size:.87rem;opacity:.8">%s</span></td>'
                  '<td class="num">%d</td><td>%s</td></tr>'
                  % (e(TAG_LABEL.get(t, t)), e(TAG_BLURB.get(t, "")), len(ids), shown))
            A('</tbody></table>')
        A('<p>This is the query no other resource can answer. Reactome, KEGG, '
          'SIGNOR and Open Targets record the interaction; none of them record '
          'that it was only ever shown in one sex, or only in cell culture, in a '
          'form you can query across a whole pathway. '
          'The two time-related kinds have a page of their own: '
          '<a href="%s/pathway/timing/">how long the exposure lasted, and what '
          'happens when it stops</a>.</p>' % SITE)

    # --- 6. null results ---
    A('<h2 id="null-results">What has been tested and failed</h2>')
    A('<p>Findings that did not replicate, and compounds that did not extend lifespan, '
      'are kept with the same visibility as positive results.</p>')
    A('<p>The corpus holds <strong>%d studies whose curated category is '
      '<code>Negative_result</code></strong>%s. The label marks studies whose headline '
      'result was null; a trial with a null pre-registered primary endpoint may carry '
      'another category (MOE2025, the PEARL trial, is filed as Human). '
      'The pathway map also has a dedicated sign for a tested-and-null link '
      '(<code>no-effect</code>), and it is currently used <strong>%d times</strong>. '
      'That gap is real: null relationships are being recorded at the level of the '
      'study but not yet at the level of the map.</p>'
      % (nul["studies"],
         (" (" + e(", ".join(nul["study_ids"])) + ")") if nul["study_ids"] else "",
         nul["edges"]))
    if nul.get("mapping"):
        A('<p>Why that gap is smaller than it looks: for each of those studies the table '
          'below states the claim that was actually tested. A no-effect link is only '
          'created when the test was of a link between two nodes of the map; a null result '
          'about a compound that is not on the map, or about a clinical outcome, is '
          'recorded here instead.</p>')
        rows = []
        for x in nul["mapping"]:
            rel = ('<a href="%s/relation/%s/">%s</a> (%s)'
                   % (SITE, e(x["relation"]), e(x["relation"]),
                      "conflicting study" if x.get("relation_role") == "conflicting_study" else "supporting study")
                   ) if x.get("relation") else "none"
            rows.append('<tr><td data-l="Study"><a href="%s/study/%s/">%s</a></td>'
                        '<td data-l="Claim tested">%s</td><td data-l="Model">%s</td>'
                        '<td data-l="Edge">%s</td><td data-l="Why">%s</td></tr>'
                        % (SITE, e(x["sid"]), e(x["sid"]), e(x["tested_claim"]),
                           e(x["model"]), rel, e(x["reason"])))
        A('<div class="tbl-wrap"><table class="atlas-table"><thead><tr><th>Study</th>'
          '<th>Claim tested</th><th>Model</th><th>Edge</th><th>Why</th></tr></thead>'
          '<tbody>%s</tbody></table></div>' % "".join(rows))

    # --- 7. curation state ---
    A('<h2 id="curation-state">Who has checked this</h2>')
    A('<p>Each link in the map has a curation state. <em>Proposed</em> means it was '
      'drafted and cited but has not been signed off by a second reader; '
      '<em>Contested</em> means the Atlas records the direction, mechanism or scope of '
      'the link as disputed, which is a statement about the literature, not about '
      'review; <em>Confirmed</em> means a reviewer has checked the claim against the '
      'cited papers.</p>')
    # N10 (audit 2026-10-10): tahle tabulka a pole `contested` v API pocitaly
    # DVE RUZNA pole (Status vs. Consensus) a ctenar se u obou dozvedel, ze
    # znamenaji spornou biologii -- proto stranka hlasila 8 a API 7. Neni to
    # chyba v aritmetice, je to rozpor dvou reprezentaci. Definice se ted
    # jmenuji spolu s polem, ze ktereho pochazeji.
    A('<div class="aud-note"><b>Two different axes, counted from two different '
      'fields.</b> The table below counts the curation field <em>Status</em>: how far '
      'a link has got through this project\'s own review. The API\'s '
      '<code>contested</code> flag and its <code>contested_relations</code> count come '
      'from a different field, <em>Consensus</em>, which records the state of agreement '
      'in the literature. A link can be awaiting review while the underlying biology is '
      'settled, and it can be disputed in the field while nobody here has reviewed it, '
      'so the two numbers are not expected to match and neither is the number of '
      'disputed claims on its own. Where they disagree for a specific link, the reason '
      'is written on that link\'s own page rather than averaged away -- GLN-RAG is the '
      'current case.</div>')
    A('<table class="aud"><thead><tr><th>State</th><th class="num">Links</th>'
      '<th class="num">Share</th></tr></thead><tbody>')
    for k in sorted(cur["counts"], key=lambda x: -cur["counts"][x]):
        A('<tr><td>%s</td><td class="num">%d</td><td class="num">%.0f&nbsp;%%</td></tr>'
          % (e(k), cur["counts"][k], 100.0 * cur["counts"][k] / cur["total"]))
    A('</tbody></table>')
    # 2026-12-31: "There is no second reader on this project" kolidovalo s radkem
    # Confirmed v tabulce primo nad tim, ktery stranka definuje jako "a reviewer
    # has checked the claim against the cited papers". Obe vety mohly platit jen
    # pri cteni "second reader = nekdo mimo projekt", coz tam napsane nebylo.
    # Veta je ted zuzena na cteni zvenci a podpis kuratora se jmenuje zvlast.
    conf_n = cur["confirmed"]
    conf_clause = ''
    if conf_n:
        conf_clause = (' The %s marked <em>Confirmed</em> %s the curator&rsquo;s own '
                       'sign-off against the cited papers, which is not an outside '
                       'reader&rsquo;s check either.'
                       % ("link" if conf_n == 1 else "%d links" % conf_n,
                          "carries" if conf_n == 1 else "carry"))
    A('<div class="aud-caveat"><b>%d of %d links have not been reviewed by a second '
      'reader &mdash; and they are displayed anyway.</b> That count includes the %d '
      '<em>Contested</em> links as well as the %d <em>Proposed</em> ones. No reader '
      'outside the project reviews these links, so both states here mean drafted and '
      'cited by the curator, not independently verified.%s Both counts in the first '
      'sentence come from the '
      'curation field <em>Status</em>, not from the literature-consensus field. The map does not hide those links behind their status, because hiding '
      'most of the pathway would be a worse answer than labelling it. Every link, '
      'reviewed or not, names the studies it stands on, so the claim can be checked '
      'against the papers rather than taken on trust.</div>'
      % (cur["unreviewed"], cur["total"], cur["contested"], cur["proposed"], conf_clause))
    chk = cur["checked"]
    A('<p><b>Checked by a researcher outside the project: %d of %d links.</b> '
      'When a scientist whose own work supports a link checks it, their name is '
      'listed here and on the link\'s page, only with their permission.</p>' % (len(chk), cur["total"]))
    # 2026-11-06: a zero here read as "nobody has ever looked", which is not what
    # the record says. One external scientific review did happen; it was never
    # written back as per-link sign-off, so it cannot appear in the counts above.
    # Naming it next to the zero is the honest form -- and it must not be turned
    # into sign-off on links that did not exist when it ran.
    A('<p>That zero means no link currently carries a recorded external sign-off. '
      'It does not mean the map has never been read by anyone outside the project. '
      'On 29 July 2026 an external scientific review went through the %d links the '
      'map held at that date, sign by sign, and reported no incorrect signs; its '
      'other findings were corrected and are listed in the '
      '<a href="%s/changelog/">method changelog</a>. That pass was never written '
      'back onto the individual links as sign-off, which is why it is absent from '
      'the table. The map now holds %d links, so at least %d of them post-date that '
      'review entirely, and the links it did cover have been edited since. Read it '
      'as a historical check on an earlier state of the map, not as current '
      'verification of these claims.</p>' % (93, SITE, cur["total"], cur["total"] - 93))
    if chk:
        A('<ul>')
        for rid, c in chk:
            who = e(c.get("by") or "")
            if c.get("affiliation"):
                who += ", " + e(c["affiliation"])
            A('<li><a href="/relation/%s/">%s</a>: %s%s%s</li>'
              % (e(rid), e(rid), who,
                 (" &middot; " + e(c["date"][:7])) if c.get("date") else "",
                 (" &middot; " + e(c["outcome"].lower())) if c.get("outcome") else ""))
        A('</ul>')

    # --- 8. what this does not measure ---
    A('<h2 id="limits">What this audit does not measure</h2>')
    A('<ul>')
    A('<li><strong>It measures the corpus, not the literature.</strong> The Atlas is a '
      'hand-picked subset. Every proportion here is conditional on what one curator '
      'selected, and selection is the largest uncertainty on this page.</li>')
    A('<li><strong>It says nothing about quality.</strong> An evidence code is a '
      'statement about the kind of claim a study can support. A badly run trial still '
      'codes as human evidence; an excellent structure still codes as molecular.</li>')
    A('<li><strong>It does not weight by size or replication.</strong> A trial of '
      'twenty people and one of a thousand count the same here.</li>')
    A('<li><strong>It cannot see what was never published.</strong> Negative results '
      'that never reached a journal are invisible to any audit of the published '
      'record, including this one.</li>')
    A('</ul>')

    # --- 9. method ---
    A('<h2 id="method">Method</h2>')
    A('<p>Figures are recomputed on every build by <code>build_evidence_audit.py</code> '
      'from two sources: the study corpus (<code>atlas_data/studies_baked.json</code>) '
      'and the pathway links baked into the map. No number on this page is typed by '
      'hand, so a change in the data changes the page and nothing else has to be '
      'remembered.</p>')
    A('<p>Link grading takes the strongest evidence code among the studies citing that '
      'link. Human evidence means codes S and H. Period counts use five-year windows '
      'by publication year; undated records (%d) are excluded from that table only.</p>'
      % tm["undated"])
    A('<p>The audit is written to be pathway-agnostic: the same script, pointed at a '
      'different corpus and map, produces the same measurements for any signalling '
      'pathway. The interesting comparison is not this page in isolation but two of '
      'them side by side.</p>')
    A('<p>Data and code are CC&nbsp;BY&nbsp;4.0 &mdash; see <a href="%s/data/">Data &amp; '
      'Citation</a>. Corrections are welcome and are logged; see '
      '<a href="%s/about/">About &amp; Methodology</a>.</p>' % (SITE, SITE))

    # Odkaz na landing page práce (2026-10-06). Není to jen zdvořilost: Scholar
    # objevuje stránky crawlem a landing page musí být dosažitelná prostými
    # HTML odkazy. Tahle stránka je od homepage na dva kliky, takže odtud je
    # paper na tři -- hluboko pod limitem deseti z inclusion guidelines.
    A('<p>The write-up of this audit is a preprint: '
      '<a href="%s/evidence/audit/paper/"><em>Ten percent human: an '
      'evidence-graded audit of the mTOR literature and the pathway\'s '
      'translational gap</em></a> (PDF, DOI, how to cite). It is a fixed '
      'snapshot; the numbers on this page are recomputed on every build and '
      'will drift from it as the corpus grows.</p>' % SITE)
    # Jednostrankova tisknutelna mapa (6. 12. 2026): papers/mtor-evidence-map-a4.pdf,
    # do V2 ji kopiruje sync_assets.py spolu s PDF preprintu. Cisla jsou snimek.
    A('<p>A one-page summary for print: '
      '<a href="%s/papers/mtor-evidence-map-a4.pdf">mTOR: how far the evidence '
      'reaches</a> (A4 PDF). It draws 15 of the pathway links by the kind of study '
      'behind them, with the figures as of %s.</p>'
      % (SITE, __import__('build_evidence_map').snapshot_date() or 'the date in the file'))

    return "\n".join(P)


# --------------------------------------------------------------------------
# Zápis
# --------------------------------------------------------------------------
def build(cfg, dry_run=False):
    m = compute(cfg)
    body = render(cfg, m)

    desc = ("What this Atlas's %s corpus is built on: %.1f%% of the corpus is human "
            "evidence, %.0f%% of pathway links rest on mechanistic or review papers alone, and "
            "%.0f%% are carried by a single paper. Recomputed from the corpus on every "
            "build." % (cfg["name"], m["mix"]["human_pct"], m["cover"]["mech_pct"],
                        m["single"]["pct"]))

    today = datetime.date.today().isoformat()
    ld = [{
        "@context": "https://schema.org",
        "@type": "Report",
        "name": "Evidence audit of the Atlas's %s corpus" % cfg["name"],
        "url": cfg["url"],
        "description": desc,
        "dateModified": today,
        "isBasedOn": SITE + "/data/",
        "author": {"@type": "Person", "name": "Oliver Barton"},
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "inLanguage": "en",
    }, {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Oliver's mTOR Atlas",
             "item": SITE + "/"},
            {"@type": "ListItem", "position": 2, "name": "Evidence",
             "item": SITE + "/evidence/"},
            {"@type": "ListItem", "position": 3, "name": "Audit",
             "item": cfg["url"]},
        ],
    }]

    html = shell(
        title="Evidence audit of the Atlas's %s corpus — Oliver's mTOR Atlas" % cfg["name"],
        desc=desc,
        canonical=cfg["url"],
        jsonld=ld,
        body=body,
        breadcrumb="Oliver's mTOR Atlas · Evidence · <b>Audit</b>",
        active_tab="about",
        extra_css=CSS,
    )

    # Sanity: shell() vkládá GA4 i canonical. Kdyby to někdo z šablony vyndal,
    # nová stránka by tiše přestala měřit -- proto to kontrolujeme tady, ne až
    # v analytice za měsíc.
    problems = list(m["nulls"].get("mapping_problems") or [])
    if m["boundary"]["orphans"]:
        problems.append(
            "ruční boundary tag bez věty v Context_Note u hran: %s -- pravidlo u "
            "pole Boundary_Tags říká, že tag smí stát jen tam, kde ho próza nese"
            % ", ".join(m["boundary"]["orphans"]))
    if "G-420TPC8J46" not in html:
        problems.append("chybí GA4 tag")
    if 'rel="canonical"' not in html:
        problems.append("chybí canonical")
    if cfg["url"] not in html:
        problems.append("canonical neukazuje na %s" % cfg["url"])
    if problems:
        raise SystemExit("build_evidence_audit: " + "; ".join(problems))

    if dry_run:
        _report(m)
        print("\n(dry-run: nic nezapsáno; %d znaků HTML by šlo do %s/index.html)"
              % (len(html), cfg["out"]))
        return m, html

    out_dir = os.path.join(HERE, *cfg["out"].split("/"))
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "index.html")
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _report(m)
    print("\nzapsáno: %s (%d znaků)" % (path, len(html)))
    return m, html


def _report(m):
    mix, cov, sng, bnd, cur = m["mix"], m["cover"], m["single"], m["boundary"], m["curation"]
    print("korpus:            %d studií, %d lidských (%.1f %%)"
          % (mix["n"], mix["human"], mix["human_pct"]))
    print("hrany dráhy:       %d, s lidskou oporou %d (%.0f %%), jen mechanistické %d (%.0f %%)"
          % (cov["n"], cov["human"], cov["human_pct"], cov["mech_only"], cov["mech_pct"]))
    print("z toho kauzálních: %d, nekauzálních %d (%s)"
          % (cov["causal"], len(cov["noncausal"]),
             ", ".join(cov["noncausal"]) or "žádná"))
    print("na jediné studii:  %d (%.0f %%)" % (sng["n"], sng["pct"]))
    print("s hranicí platnosti: %d (%.0f %%)" % (bnd["n"], bnd["pct"]))
    print("nerecenzováno:     %d z %d" % (cur["unreviewed"], cur["total"]))
    print("checked by (ext.): %d" % len(cur["checked"]))
    lay = m["layers"]
    _r = m["retracted"]
    print("stažené studie:    %d z %d (%s)%s"
          % (_r["n"], _r["corpus_total"], ", ".join(_r["sids"]) or "žádná",
             "; hrany: " + ", ".join(_r["edges"]) if _r["edges"] else ""))
    print("lidská evidence:   klinická studie %d, observační/genetická %d, "
          "jen lidský materiál %d, lidská konfliktní %d"
          % (len(lay["trial"]), len(lay["observational"]),
             len(lay["mechanistic"]), len(lay["conflicting"])))
    if lay["observational"]:
        print("  observační/gen.: %s" % ", ".join(lay["observational"]))
    print("null results:      %d studií, %d hran se znaménkem no-effect"
          % (m["nulls"]["studies"], m["nulls"]["edges"]))


if __name__ == "__main__":
    build(PATHWAY, dry_run="--dry-run" in sys.argv)
