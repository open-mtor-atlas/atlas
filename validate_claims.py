#!/usr/bin/env python3
"""
validate_claims.py -- scientific-calibration linter for Oliver's mTOR Atlas.

PROC TOHLE EXISTUJE
-------------------
Kazde tvrzeni v Atlasu ma byt formulovano tak silne, jak silny je dukaz za nim
-- ne silneji. Tenhle skript to kontroluje strojove, aby se prehnana formulace
nedostala na web pri pristim syncu z Airtable.

Neni to nahrada za redakcni usudek. Skript nezna vyznam vety; zna jen dvojici
(sila tvrzeni, design studie) a upozorni, kdyz spolu nesedi. Vysledek je
seznam k rozhodnuti, ne automaticka oprava.

    py validate_claims.py                 # zkontroluje vse, vypise nalezy
    py validate_claims.py --strict        # exit 1 pri ERROR (pro deploy gate)
    py validate_claims.py --json out.json # strojove citelny report

VSTUP   atlas_data/studies_baked.json, index.html (ATLAS_GAPS / ATLAS_RELATIONS
        / ATLAS_ENTITIES + rucne psana proza), atlas_data/entities_baked.json
VYSTUP  textovy report; s --strict navic navratovy kod

PRAVIDLA (viz RULES nize)
  R1  nekontrolovana / oteviena Phase I nebo single-arm studie popsana jako
      definitivni potvrzeni
  R2  observacni studie popsana jako dukaz kauzality
  R3  mechanisticka / in vitro / zvireci prace popsana jako klinicky dukaz
  R4  preprint / registered trial / narrative review s A-D tierem
  R5  absolutni jazyk kdekoli (proves / definitive / settles / avoids ...)
  R6  homepage tvrdi plosne hodnoceni ("every study receives ...") pritom
      preprinty / narativni review / registrovane studie stoji mimo
  R7  Evidence_Tier nesouhlasi s Pyramid_Level (dve osy si odporuji)
  R8  navrat absolutniho tvrzeni, ktere uz jednou bylo opraveno
  R9  cislo bez kodu studie, ze ktere pochazi
  R10 kod studie, ktery neni v seznamu podpurnych studii
  R11 mrtva render-vrstva porad v HTML
  R12 tvrzeni o absenci bez omezeni na tento korpus
  R13 nulovy vysledek citovany jako podpora / titulek odporuje znamenku
  R14 verejny text porad popisuje kody jako zebricek A-D, ackoli od
      2026-09-07 jsou to S/H/A/M/R a znaci TYP studie, ne znamku
  R15 identifikator ulozeny v poli pro jiny typ identifikatoru
      (registracni cislo NCT v poli DOI), nebo zadny trvaly identifikator
  R16 tvrzeni o prvenstvi nebo vylucnosti (first / only / never) bez
      ohraniceni -- bud doprovodit rozsahem, ve kterem plati, nebo
      prepsat na pozitivni popis toho, co studie ukazala
  R17 extrahovana pole oznacena jako zkontrolovana bez toho, kdo je
      zkontroloval
  R18 Category=Negative_result bez kriteria IN4 v Inclusion_Criteria

  Vedome prijaty nalez patri do claims_allow.json (rule, where, volitelne
  match, reason, added) -- stejny tvar jako consistency_allow.json u
  check_consistency.py. Vypise se jako [povoleno] a nepocita se mezi nalezy;
  vyjimka, ktera uz nic nechyta, se vypise jako [stale] (--strict kvuli ni
  neshazuje, uklid neni vada dat).

  POZOR pri pridavani pravidla: cislo se bere z identifikatoru predavaneho
  do add(), ne z tohoto seznamu -- ten byl do 2026-09-07 utnuty u R6, takze
  se R7 omylem obsadilo podruhe. Pred pridanim spust:
      grep -o '"R[0-9]* [a-z-]*"' validate_claims.py | sort -u
  (R13 nese dve ruzna pravidla uz z drivejska -- neresi se tady.)
"""

import os, re, sys, json, html

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIES = os.path.join(HERE, "atlas_data", "studies_baked.json")
GAPS_BAKED = os.path.join(HERE, "atlas_data", "gaps_baked.json")
# 2026-10-11: ATLAS_EDGES v index.html nese jen 16 ze 30 poli hrany, takze
# tahle brana z nej NEMOHLA skenovat mech_beginner (123 neprazdnych), teach
# (43) ani context (18) -- ta pole tam nejsou. Overeno testem: veta
# "Rapamycin proves that mTOR inhibition extends human lifespan" vlozena do
# mech_beginner prosla obema branami, protoze validate_claims to pole necte
# a check_consistency ma disjunktni slovnik. Cteme proto plnou reprezentaci.
RELATIONS_BAKED = os.path.join(HERE, "atlas_data", "relations_baked.json")
FRONTIER = os.path.join(HERE, "atlas_data", "frontier_baked.json")
# Kurátorské rozhodnutí u každé studie vedené jako Negative_result: ke kterému
# vztahu patří a proč. Čte to R13 (viz check_edge_direction) a hlídá to
# build_evidence_audit.py, který deploy zastaví, když záznam chybí.
NEG_RESULTS = os.path.join(HERE, "atlas_data", "negative_results.json")
# Vědomě přijaté nálezy s důvodem a datem, stejný tvar jako
# consistency_allow.json u sousední brány: rule, where, volitelně match,
# reason, added. Nález, na který vyjímka sedne, se vypíše jako [povoleno]
# a nepočítá se; vyjímka, která už nic nechytá, se vypíše jako [stale].
CLAIMS_ALLOW = os.path.join(HERE, "claims_allow.json")
PW_MODEL = os.path.join(HERE, "pathway", "model.json")
INDEX = os.path.join(HERE, "index.html")

STRICT = "--strict" in sys.argv
JSON_OUT = None
if "--json" in sys.argv:
    i = sys.argv.index("--json")
    JSON_OUT = sys.argv[i + 1] if len(sys.argv) > i + 1 else "claim_validation.json"


# ---------------------------------------------------------------- vocabularies

# Absolutni jazyk. Klic = regex, hodnota = navrhovana nahrada.
# 2026-10-11: oba seznamy zakazanych formulaci zily zvlast a jejich prekryv
# byl nulovy (viz atlas_wording.py). Odted je zdroj jeden.
from atlas_wording import FORBIDDEN as ABSOLUTE, scan as scan_wording

# Slabsi, ale kontextove citliva slovesa -- flagujeme jen u slabych designu.
CAUSAL = {
    r"\bconfirm(s|ed|ing|ation)\b": "is consistent with",
    r"\bavoids?\b": "reduces / spares (with species + design scope)",
    r"\bcauses?\b": "drives / is associated with (scope the model)",
    r"\bdemonstrat(es|ed|ing)\b": "supports / shows",
}

# Vyrazy, ktere signalizuji klinicky/lidsky zaver.
CLINICAL_LANG = re.compile(
    r"\b(in patients|clinically|clinical (confirmation|evidence|benefit|proof)|"
    r"therapeutic target|treats? a human|in humans|human (proof|confirmation))\b", re.I)

# Design markery
UNCONTROLLED = re.compile(
    r"\b(phase\s*(1|i)\b|first-in-human|open-label|single-arm|dose[- ]escalation|"
    r"uncontrolled|no comparator)\b", re.I)
CONTROLLED = re.compile(r"\b(randomi[sz]ed|randomi[sz]ation|\bRCT\b|placebo|"
                        r"double-blind|controlled trial|phase\s*(3|iii)\b)", re.I)
OBSERVATIONAL = re.compile(
    r"\b(retrospective|prospective cohort|cohort study|observational|"
    r"case[- ]control|cross[- ]sectional|registry|epidemiolog)", re.I)

# DVE OSY, NEZAMENOVAT.
#   Pyramid_Level = TYP studie. Narrative Review / Preprint / Registered Trial
#                   stoji mimo pyramidu 1-5.
#   Evidence_Tier = SILA dukazu pro tvrzeni o lidskem zdravi. Tier D je z
#                   definice "mechanistic / in vitro / theoretical / narrative
#                   review", takze narativni prehled tier D dostava zamerne --
#                   je to nejslabsi stupen, ne chyba.
# Mimo A-D hierarchii proto stoji jen prace, ktere jeste neprosly recenzi nebo
# nemaji vysledky: preprinty a registrovane studie. Ty A-D tier dostat nesmi.
OUT_OF_HIERARCHY_PYRAMID = {"Preprint", "Registered Trial"}
AD_TIERS = ("A -", "B -", "C -", "D -")

# Slova, kde "cause" neni kauzalni sloveso.
NOT_CAUSAL_CONTEXT = re.compile(r"(all-cause|the cause|root cause|underlying cause|"
                                r"a cause of death|cause of)", re.I)
# Negace v okoli 70 znaku pred nalezem ruzi tvrzeni misto aby ho posilovala.
NEGATION = re.compile(r"\b(not|never|no|nor|without|lacking|absent|yet to|fails? to|"
                      r"cannot|can't|isn't|is not|does not|did not|unable to|"
                      r"rather than|instead of)\b", re.I)

# Kategorie, ktere NEJSOU lidsky dukaz.
NONHUMAN_TIERS = ("C -", "D -")


# ---------------------------------------------------------------- helpers

def add(findings, sev, rule, where, text, msg, fix=None):
    findings.append({
        "severity": sev, "rule": rule, "where": where,
        "excerpt": (text or "")[:300].replace("\n", " ").strip(),
        "message": msg, "suggested": fix,
    })


def negated(text, start):
    """True if the match at `start` sits inside a negation, e.g. 'not proven',
    'no OS benefit demonstrated', 'benefit not yet established'. Negated use of
    a strong word is the cautious use -- flagging it would push the Atlas
    toward hedging its own null results, which is the opposite of the goal."""
    pre = text[max(0, start - 70):start]
    post = text[start:start + 40]
    return bool(NEGATION.search(pre) or NEGATION.search(post))


def scan_absolute(findings, where, text, sev="ERROR"):
    # Vzory i kontrola negace jsou v atlas_wording.py, aby obe brany
    # posuzovaly stejna slova stejne. Negovane uziti se nehlasi -- to je
    # prave to opatrne uziti.
    for word, fix, _pos in scan_wording(text):
        add(findings, sev, "R5 absolute-language", where, text,
            "Absolute claim word %r -- stronger than any single study licenses." % word,
            "Replace with: %s" % fix)


# ---------------------------------------------------------------- rules

def check_studies(findings):
    d = json.load(open(STUDIES, encoding="utf-8"))
    for s in d:
        sid = s.get("sid")
        tier = (s.get("tier") or "")
        pyr = (s.get("pyramid") or "")
        model = (s.get("model") or "")
        peer = (s.get("peer") or "")
        blob = " ".join(filter(None, [s.get("finding"), s.get("ai_effect")]))
        where = "study:%s" % sid

        # R4 / R6 -- tier vs. publication category
        if pyr in OUT_OF_HIERARCHY_PYRAMID and tier.startswith(AD_TIERS):
            sev = "ERROR" if pyr in ("Preprint", "Registered Trial") else "WARN"
            add(findings, sev, "R4 tier-on-out-of-hierarchy", where, tier,
                "Pyramid_Level=%r sits outside the A-D hierarchy but Evidence_Tier=%r." % (pyr, tier),
                "Set Evidence_Tier to %r (or the matching out-of-hierarchy label)." % pyr)
        if peer.strip().lower() in ("no", "false") and tier.startswith(AD_TIERS):
            add(findings, "ERROR", "R4 tier-on-non-peer-reviewed", where, tier,
                "Peer_Reviewed=%r but graded %r. Preprints must not carry an A-D tier." % (peer, tier),
                "Set Evidence_Tier='Preprint'.")

        # R5 -- absolute language anywhere
        scan_absolute(findings, where, blob)
        # 2026-12-01: zduvodneni zarazeni je verejna proza na strance studie.
        if s.get("inclusion_rationale"):
            scan_absolute(findings, where + ".inclusion_rationale", s.get("inclusion_rationale"))

        # R15 -- typ identifikatoru musi odpovidat poli, ve kterem lezi.
        # Pridano 2026-10-10 po nalezu N12: NCT05835999 lezelo v poli DOI,
        # takze API i OpenAPI schema vydavaly registracni cislo za DOI a
        # doi.org z nej delal 404. Registracni cislo ma od te doby vlastni
        # pole Registry_ID. Pravidlo neodmita registrovanou studii jako
        # takovou -- kriteria zarazeni NCT jako trvaly identifikator uznavaji.
        doi = (s.get("doi") or "").strip()
        reg = (s.get("registry_id") or "").strip()
        if doi:
            if re.match(r"^(NCT|ISRCTN|EudraCT)", doi, re.I):
                add(findings, "ERROR", "R15 identifier-in-wrong-field", where, doi,
                    "Pole DOI nese registracni cislo %r, ne DOI. API ho pak exportuje "
                    "jako doi a doi.org na nem vraci 404." % doi,
                    "Presun hodnotu do pole Registry_ID a DOI nech prazdne, "
                    "dokud studie nema publikaci.")
            elif not re.match(r"^10\.\d{4,9}/", doi):
                add(findings, "WARN", "R15 doi-syntax", where, doi,
                    "Pole DOI nese %r, co nema tvar DOI (10.xxxx/...)." % doi,
                    "Oprav DOI, nebo hodnotu presun do pole, kam patri.")
        if reg and not re.match(r"^(NCT\d+|ISRCTN\d+|EudraCT\s*\S+)$", reg, re.I):
            add(findings, "WARN", "R15 registry-syntax", where, reg,
                "Registry_ID nese %r, co neodpovida znamemu tvaru registracniho cisla." % reg,
                "Zkontroluj hodnotu proti registru.")
        # R17 -- "zkontrolovano" potrebuje kontrolujiciho.
        # A14 (audit 2026-10-10): extrahovana AI_* pole se zobrazuji jako
        # "Extracted findings"; bez stavu kontroly ctenar nepozna, ze je
        # nikdo neporovnal se zdrojem. Stav Reviewed bez jmena by ten problem
        # jen prebarvil na opacny.
        exr = (s.get("extraction_review") or "").strip().lower()
        exby = (s.get("extraction_reviewed_by") or "").strip()
        if exr in ("reviewed", "corrected") and not exby:
            add(findings, "ERROR", "R17 review-without-reviewer", where, exr,
                "Extraction_Review=%r, ale Extraction_Reviewed_By je prazdne." % exr,
                "Doplnit, kdo extrahovana pole porovnal se zdrojem, nebo stav vratit "
                "na Unreviewed.")

        if not doi and not reg and not (s.get("pmid") or "").strip():
            add(findings, "ERROR", "R15 no-permanent-identifier", where, sid,
                "Zaznam nema zadny trvaly identifikator (DOI, PMID ani Registry_ID).",
                "Kriteria zarazeni trvaly identifikator vyzaduji -- doplnit, nebo zaznam vyradit.")

        # R7 -- Evidence_Tier must agree with Pyramid_Level.
        # Pridano 2026-07-29 po externim review. Tier a pyramida jsou dve osy,
        # ale nesmi si odporovat: DEN2026 mel tier "C - Animal" a zaroven
        # pyramid "5 - Mechanistic / In Vitro" v jednom zaznamu -- jedna z tech
        # dvou hodnot byla proste spatne, a nic to nezachytilo. LAM2012 byl
        # cely mysi in vivo experiment gradovany D/5. Tohle pravidlo obojí
        # chytne driv, nez to najde recenzent.
        exp_pyr = {"A": ("1",), "B": ("2", "3"), "C": ("4",), "D": ("5", "Narrative Review")}
        t0 = (tier or " ")[0]
        if t0 in exp_pyr and pyr:
            if not any(pyr.startswith(p) for p in exp_pyr[t0]):
                add(findings, "ERROR", "R7 tier-pyramid-disagreement", where,
                    "tier=%s / pyramid=%s" % (tier, pyr),
                    "Evidence_Tier %r implies Pyramid_Level %s, but the record says %r. "
                    "One of the two axes is wrong." % (tier, " or ".join(exp_pyr[t0]), pyr),
                    "Decide what claim the study supports: an organismal phenotype grades C/4, "
                    "a signalling mechanism grades D/5. See the Evidence_Tier field description.")

        # R1 -- uncontrolled trial + confirmation language
        design = model + " " + blob
        if UNCONTROLLED.search(design) and not CONTROLLED.search(design):
            marker = UNCONTROLLED.search(design).group(0)
            for pat, fix in CAUSAL.items():
                for m in re.finditer(pat, blob, re.I):
                    if negated(blob, m.start()):
                        continue
                    if NOT_CAUSAL_CONTEXT.search(blob[max(0, m.start() - 20):m.end() + 12]):
                        continue
                    add(findings, "ERROR", "R1 uncontrolled-as-confirmation", where, blob,
                        "Uncontrolled/single-arm design (%s) paired with %r." % (marker, m.group(0)),
                        "Use: %s; state 'no comparator arm' explicitly." % fix)

        # R2 -- observational described causally
        if OBSERVATIONAL.search(model + " " + pyr):
            extra = [(r"\bleads? to\b", "is associated with"),
                     (r"\bprevent(s|ed)\b", "was associated with lower rates of"),
                     (r"\bpinpoints?\b", "implicates")]
            for pat, fix in list(CAUSAL.items()) + extra:
                for m in re.finditer(pat, blob, re.I):
                    if negated(blob, m.start()):
                        continue
                    if NOT_CAUSAL_CONTEXT.search(blob[max(0, m.start() - 20):m.end() + 12]):
                        continue
                    add(findings, "ERROR", "R2 observational-as-causal", where, blob,
                        "Observational design paired with causal verb %r." % m.group(0),
                        "Use: %s; note residual confounding." % fix)
            if not re.search(r"(confound|observational|association|associated|"
                             r"causation cannot|not randomi|non-randomi|selection bias|"
                             r"retrospective|hypothesis-generating|n-of-1|single[- ]patient|"
                             r"case report|cannot be excluded)", blob, re.I):
                add(findings, "WARN", "R2 observational-missing-caveat", where, blob,
                    "Observational study with no confounding/association caveat in the text.",
                    "Add: 'observational; confounding by indication not excluded'.")

        # R3 -- non-human evidence described as clinical
        if tier.startswith(NONHUMAN_TIERS) and pyr not in ("2 - Human Clinical Trial",
                                                           "3 - Human Observational",
                                                           "1 - Systematic Review"):
            m = CLINICAL_LANG.search(blob)
            if m and not re.search(r"\bno human data|not (yet )?(tested|shown) in humans\b", blob, re.I):
                add(findings, "WARN", "R3 mechanistic-as-clinical", where, blob,
                    "Tier %s (%s) but the text uses clinical language %r." % (tier, pyr, m.group(0)),
                    "Scope to the model organism/system, or add 'no human data'.")

        # R3b -- animal/in-vitro claim with no species scope
        if tier.startswith(NONHUMAN_TIERS) and re.search(r"\bcauses?\b", blob, re.I):
            if not re.search(r"\b(mouse|mice|rat|monkey|macaque|yeast|worm|fly|"
                             r"drosophila|c\.? elegans|in vitro|cells?|cell line|"
                             r"in these cells|in this model)\b", blob, re.I):
                add(findings, "WARN", "R3b unscoped-causal-claim", where, blob,
                    "Causal verb in a non-human study with no species/system scope in the sentence.",
                    "Name the model explicitly ('in mice', 'in these cells').")
    return len(d)



# ---------------------------------------------------------------- R8-R12
# Added 2026-08-30 after the external scientific audit. Root cause the audit
# named for the Category-1/2 findings it caught (H1 "ZERO", H7 Araki 2009,
# H8 Halloran 2012, 4EBP1-MITO/ZID2009): the pipeline verified a citation
# EXISTS, never that it supports the DIRECTION or SCOPE assigned to it, and
# an announced correction (Welcome page) was never re-asserted against the
# card it corrected. These five rules are static/regex heuristics, not full
# semantic checks -- they narrow where a human needs to look, same spirit
# as R1-R7 above.

ABSENCE_WORD = re.compile(r"\b(ZERO|ONLY|EVERY|NONE|ALL)\b")
ABSENCE_PHRASE = re.compile(r"\b(no study|not a single|not one)\b", re.I)
SCOPE_PHRASE = re.compile(r"in this (corpus|atlas|dataset|collection)", re.I)
NUMERAL = re.compile(r"\b\d+(\.\d+)?\s*%|\bp\s*[<=]\s*0\.\d+|\bHR\s*[\d.]+|\bn\s*=\s*\d+|"
                     r"\b\d+/\d+\b|\b\d+(\.\d+)?\s*(months?|weeks?|years?)\b", re.I)
CODE = re.compile(r"\b[A-Z]{2,6}\d{4}[A-Za-z]?\b")

# Genuinely unreachable: no caller, no reader. renderFullMap() was reduced to a
# handoff button on 2026-08-06 and renderMechanism() is never called.
# MAP_CORE_EDGES also carries three wrong signs (SAMTOR->GATOR2; AKT->PRAS40 as
# "activate"; 4E-BP1->Muscle as "activate"), so deleting it fixes biology too.
DEAD_LAYERS = ["MAP_NODES", "MAP_CORE_EDGES", "MAP_PERIPH_EDGES", "MAP_BANDS"]
DEAD_FUNCS = ["renderMechanism", "mxBuildSVG", "mxSetRoute"]

# NOT dead, despite never being rendered. ATLAS_ROUTES is build input:
# build_pathway_model.py reads it out of index.html. ATLAS_EDGES is, since
# 2026-09-30, a DERIVED copy (relations_bake.py writes it from
# atlas_data/relations_baked.json, the Airtable bake) that the V1 SPA,
# verify_index_html.py and the checks below still read. Deleting either breaks
# something. Corrected 2026-09-04, after R11 was found advising that deletion.
BUILD_INPUT_ARRAYS = ["ATLAS_EDGES", "ATLAS_ROUTES"]


# ---------------------------------------------------------------------------
# Correction-log awareness (added 2026-09-04).
#
# This Atlas logs its own corrections in place, quoting the wording it replaced:
#   "CORRECTION LOG (2026-08-30): this block previously read '... ZERO ...'"
# A rule that greps for the superseded phrasing will therefore fire on the audit
# trail itself. R8 had a private look-back for this; R9 and R12 did not, which
# produced 14 of 17 WARNs on a correct build. Shared here so the next rule that
# needs it does not have to reinvent it.
CORRECTION_MARKER = re.compile(
    r"CORRECTION LOG|WORDING CORRECTION|BENEFIT-SIDE CORRECTION|CORRECTION \(|"
    r"WITHDRAWN CLAIM|SCOPE \(|previously read|previously cited|"
    r"previously carried|previously asserted|already false",
    re.I)


# A correction log quotes the wording it replaced, in single quotes:
#   CORRECTION LOG (...): this block previously read '... ZERO ...'.
# Suppression is therefore scoped to the QUOTED SPAN, not to a distance from the
# marker. A distance window is wrong: H10's live claim "Missing: no study tests
# whether BLOCKING senescence suppression..." sits 665 characters after its
# WITHDRAWN CLAIM marker and a 700-char look-back silenced it, which is exactly
# the kind of false negative that makes a validator worse than none.
# The opening quote must not be a possessive apostrophe: in "rapamycin's
# mammalian lifespan extension ... previously read 'No study tests whether...'"
# a naive pairing joins the apostrophe in "rapamycin's" to the real opening
# quote and swallows the whole correction, so nothing gets suppressed.
_QUOTED = re.compile(r"(?<![A-Za-z])'[^']{10,400}'(?![A-Za-z])")


def in_correction_log(text, pos, back=350):
    """True if pos falls inside a quotation that a correction marker introduces,
    i.e. the match is superseded wording being logged, not a live claim."""
    for q in _QUOTED.finditer(text):
        if q.start() < pos < q.end():
            if CORRECTION_MARKER.search(text[max(0, q.start() - back):q.start()]):
                return True
    return False


# Abbreviations that must not end a sentence when splitting prose. Without this,
# "8 mg/kg/day i.p. x 90 days" splits after "i.p." and orphans the figures from
# the study code that introduced them.
_ABBREV = re.compile(r"\b(i\.p|i\.v|e\.g|i\.e|vs|cf|approx|etc|Fig|no|ca)\.",
                     re.I)


def split_sentences(text):
    """Sentence split that survives common scientific abbreviations. Returns
    (sentence, start_offset) pairs so callers can look at surrounding context."""
    guarded = _ABBREV.sub(lambda m: m.group(0).replace(".", "\x00"), text)
    out, pos = [], 0
    for part in re.split(r"(?<=[.!?])\s+", guarded):
        out.append((part.replace("\x00", "."), pos))
        pos += len(part) + 1
    return out

# --- R13 support: does a cited study actually back the edge's direction? -----
# Generic nouns are stripped from the target name before matching, or "growth"
# and "function" would pair with any verb in any title.
R13_STOP = {"function", "growth", "signaling", "signalling", "response",
            "activity", "cells", "cell", "human", "mouse", "factor",
            "pathway", "complex", "protein", "synthesis", "disease"}
R13_UP = r"enhanc\w*|increas\w*|promot\w*|elevat\w*|upregulat\w*|augment\w*"
# "inhibit" and "suppress" are deliberately absent: they describe the
# intervention more often than the outcome ("mTOR inhibition improves ...").
R13_DOWN = r"reduc\w*|decreas\w*|impair\w*|abolish\w*|blunt\w*"


def r13_target_tokens(name):
    return [w for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{4,}", name or "")
            if w.lower() not in R13_STOP]


def r13_title_contradicts(title, sign, target):
    """Opposite-direction verb within two words of the target entity."""
    opp = R13_UP if sign == "inhibits" else R13_DOWN
    for t in r13_target_tokens(target):
        m = re.search(r"(?:%s)\W+(?:\w+\W+){0,2}%s" % (opp, re.escape(t)),
                      title or "", re.I)
        if m:
            return m.group(0)
    return None

# 2026-09-23: co se pocita jako dohledatelny zdroj v poli changed/open_now
# (pravidlo R13). Atlasove kody resi CODE; tohle je pro literaturu mimo korpus.
EXTERNAL_CITE = re.compile(r"\bPMID\s*\d{5,}|\bNCT\d{6,}|\bpreprint\b", re.I)


def load_atlas_gaps(h):
    m = re.search(r"const ATLAS_GAPS = (\[.*?\]);", h, re.S)
    if not m:
        return []
    try:
        return json.loads(m.group(1))
    except Exception:
        return []


def check_gap_regression_rules(findings, h):
    gaps = load_atlas_gaps(h)

    # R8 -- absolute-claim regression: re-assert a specific claim class
    # against the live pathway model each run, per the audit's own example
    # ("assert no sensor -> aging edge would have failed the moment
    # SESN2-AGING was added, catching 1.3 automatically").
    try:
        model = json.load(open(os.path.join(HERE, "pathway", "model.json"), encoding="utf-8"))
        sensor_to_aging_edges = [e["id"] for e in model.get("interactions", [])
                                  if e.get("target", "").lower() in ("aging", "longevity")
                                  and any(s in e.get("source", "") for s in
                                          ("Sestrin", "SAMTOR", "CASTOR", "sensor"))]
    except Exception:
        sensor_to_aging_edges = None

    for g in gaps:
        gid = g.get("id", "?")
        basis = g.get("basis") or ""
        hyp = g.get("hyp") or ""
        # 2026-09-23: changed/open_now jsou nova pole karty. Do blobu patri,
        # aby je pokryla R10 (kod zmineny v textu musi byt v Supporting_Studies).
        # R9 a R12 se na ne ZAMERNE nepousti -- viz R13 nize.
        outside = " ".join(x for x in (g.get("changed"), g.get("open_now")) if x)
        blob = basis + " " + hyp + " " + outside

        # R8, concretely: an amino-acid-sensor gap asserting a ZERO/NONE-style
        # absence of any sensor->aging outcome, while the model already
        # carries such an edge, is a live regression.
        if sensor_to_aging_edges and gid == "H1":
            for m in re.finditer(r"\bZERO\b.{0,40}(aging|longevity)", basis, re.I):
                # Skip a match that is itself being quoted as the OLD, already-
                # corrected wording (e.g. inside a "CORRECTION LOG ... previously
                # read '...'" note) -- that is documentation of the fix, not a
                # live regression of it.
                if in_correction_log(basis, m.start()):
                    continue
                add(findings, "ERROR", "R8 absolute-claim-regression", "gap:%s" % gid, basis,
                    "H1 claims a ZERO sensor->aging/longevity link, but pathway/model.json "
                    "already carries %s. Re-run the correction." % ", ".join(sensor_to_aging_edges),
                    "Update Evidence_Basis to acknowledge the edge (see LEE2010/SESN2-AGING).")

        # R9 -- every numeral in a gap's basis needs a NEARBY study code.
        # "Nearby" is deliberately not "in the same sentence": a code is
        # normally attached once and then carried by the clauses that follow
        # ("QUANTIFIED: BIT2016 ... males +60% ... females p=0.261"). Requiring
        # it per sentence flagged ordinary prose. The window is the sentence
        # plus the preceding 400 characters of the same basis.
        for sent, off in split_sentences(basis):
            if not NUMERAL.search(sent):
                continue
            window = basis[max(0, off - 400):off + len(sent)]
            if CODE.search(window):
                continue
            if in_correction_log(basis, off):
                continue
            add(findings, "WARN", "R9 number-without-code", "gap:%s.basis" % gid, sent,
                "Figure with no study code anywhere near it: nothing in this "
                "sentence or the preceding context says which study it comes from.",
                "Attach the supporting study code next to the figure.")

        # R10 -- codes mentioned in the prose should be in the gap's own
        # Supporting_Studies list (bidirectional citation integrity, the
        # achievable half -- the full corpus-wide reachability check needs
        # the Studies table cross-referenced and is left to a human pass).
        mentioned = set(CODE.findall(blob)) - {"NCT" + m for m in []}
        mentioned = {c for c in mentioned if not c.startswith("NCT")}
        listed = set(g.get("studies") or [])
        missing = mentioned - listed
        if missing:
            add(findings, "WARN", "R10 code-not-in-supporting-list", "gap:%s" % gid,
                ", ".join(sorted(missing)),
                "Study code(s) %s appear in the gap's text but not in its Supporting_Studies "
                "list." % ", ".join(sorted(missing)),
                "Add the code(s) to Supporting_Studies, or remove the in-text citation.")

        # R13 -- What changed / What is still open jsou JEDINA pole karty, ktera
        # smi mluvit o literature mimo korpus Atlasu; prave proto na ne nesmi
        # R9 (cislo potrebuje kod studie Z KORPUSU) ani R12 (absence musi byt
        # scopnuta na korpus) -- obe by tady hlasily prave to, kvuli cemu ta
        # pole vznikla. Misto toho plati prisnejsi, ne volnejsi pravidlo:
        # kazde cislo musi mit u sebe DOHLEDATELNY zdroj. Kod z korpusu staci,
        # jinak PMID, NCT nebo oznaceni preprintu. Bez toho je to cislo, ktere
        # ctenar nema jak overit -- a cela ta sekce stoji na overitelnosti.
        for field in ("changed", "open_now"):
            text = g.get(field) or ""
            if not text:
                continue
            for sent, off in split_sentences(text):
                if not NUMERAL.search(sent):
                    continue
                window = text[max(0, off - 400):off + len(sent)]
                if CODE.search(window) or EXTERNAL_CITE.search(window):
                    continue
                add(findings, "WARN", "R13 figure-without-traceable-source",
                    "gap:%s.%s" % (gid, field), sent,
                    "Figure in an outside-the-corpus block with no PMID, NCT number, "
                    "preprint marker or Atlas study code anywhere near it.",
                    "Attach the PMID (or NCT number) of the study the figure comes from.")

        # R12 -- scope guard: an absence claim not scoped to "in this
        # corpus/Atlas" reads as a claim about the whole literature.
        for m in list(ABSENCE_WORD.finditer(basis)) + list(ABSENCE_PHRASE.finditer(basis)):
            window = basis[max(0, m.start() - 120):m.end() + 120]
            # A superseded absolute quoted inside a correction log is the audit
            # trail, not a live claim.
            if in_correction_log(basis, m.start()):
                continue
            if not SCOPE_PHRASE.search(window):
                add(findings, "WARN", "R12 unscoped-absence-claim", "gap:%s.basis" % gid,
                    window,
                    "Absence/absolute word %r with no 'in this corpus/Atlas' scoping nearby." % m.group(0),
                    "Add 'in this corpus' (or similar) next to the claim, or drop the absolute word.")


def check_dead_layers(findings, h):
    # R11 -- dead render layer. WARN, not ERROR: the MAP_* arrays and the
    # renderMechanism()/mx*() helpers are unreachable (renderFullMap() became a
    # handoff button on 2026-08-06; the live explorer reads pathway/model.json),
    # but deleting ~900 lines is a separate reviewed change, not something to
    # fold into a content pass. Flip to ERROR once they are gone, so that a
    # reintroduction fails the build.
    #
    # ATLAS_EDGES / ATLAS_ROUTES are deliberately NOT in this list. They are also
    # never rendered, but build_pathway_model.py reads them out of index.html to
    # generate pathway/model.json, so they are build input, not dead weight.
    # Until 2026-09-04 this rule listed them and told the reader to delete them,
    # which would have broken the build.
    present = [name for name in DEAD_LAYERS + DEAD_FUNCS
               if re.search(r"\b" + re.escape(name) + r"\b", h)]
    if present:
        add(findings, "WARN", "R11 dead-pathway-layer", "index.html", ", ".join(present),
            "Unreachable render-layer constants/functions still shipped (never "
            "called, but machine-readable to crawlers): %s. MAP_CORE_EDGES also "
            "carries three wrong signs." % ", ".join(present),
            "Safe to delete: nothing reads these. Do NOT also remove ATLAS_EDGES "
            "or ATLAS_ROUTES -- the build and the checks still read them.")

    # R11b -- the inverse guard. If a build-input array goes missing, the next
    # build_pathway_model.py run raises SystemExit("missing %s in index.html").
    # Catch it here, before the build, and say why.
    gone = [name for name in BUILD_INPUT_ARRAYS
            if not re.search(r"const\s+" + re.escape(name) + r"\s*=", h)]
    if gone:
        add(findings, "ERROR", "R11b build-input-array-missing", "index.html", ", ".join(gone),
            "%s is missing from index.html. build_pathway_model.py reads it via "
            "read_atlas_array() and will fail, and pathway/model.json cannot be "
            "regenerated." % ", ".join(gone),
            "Restore from git history. These arrays are unrendered but they are "
            "the source of truth for the pathway model.")


def check_index(findings):
    h = open(INDEX, encoding="utf-8").read()

    # -- ATLAS_GAPS
    m = re.search(r"const ATLAS_GAPS = (\[.*?\]);", h, re.S)
    if m:
        for g in json.loads(m.group(1)):
            for k in ("basis", "hyp", "exp", "title"):
                scan_absolute(findings, "gap:%s.%s" % (g.get("id"), k), g.get(k))

    # -- ATLAS_EDGES
    # Re-audit 2026-10-10: tahle vetev R5 nikdy nebezela. Hledala
    # `const ATLAS_RELATIONS`, ktere v index.html neexistuje -- pole se jmenuje
    # ATLAS_EDGES (127 zaznamu, stejne klice mech/ctx/note). Absolutni jazyk
    # v proze vazeb tedy nebyl nikdy kontrolovany.
    m = re.search(r"const ATLAS_EDGES = (\[.*?\]);", h, re.S)
    if not m:
        # Nikdy tise neprojit: prave takhle se ta vetev dva mesice tvarila,
        # ze je v poradku, kdyz hledala neexistujici nazev pole.
        add(findings, "ERROR", "R5 absolute-language", "index.html", "",
            "ATLAS_EDGES array not found in index.html, so relation prose was not "
            "checked for absolute language at all.",
            "Zkontrolovat nazev pole v index.html a regex v teto funkci.")
    else:
        try:
            edges = json.loads(m.group(1))
        except Exception as exc:
            add(findings, "ERROR", "R5 absolute-language", "index.html", "",
                "ATLAS_EDGES array failed to parse (%s), so relation prose was not "
                "checked for absolute language." % exc,
                "Opravit JSON v ATLAS_EDGES; dokud neprojde, tahle brana nic nekontroluje.")
        else:
            for r in edges:
                for k in ("mech", "ctx", "note"):
                    scan_absolute(findings, "relation:%s.%s" % (r.get("id"), k), r.get(k))

    # Plna reprezentace hran: pole, ktera ATLAS_EDGES nenese. Bez tohohle bloku
    # zustavala beginner veta hrany -- tedy vrstva, kde prestreleni uskodi
    # nejvic -- neskenovana. Kdyz soubor chybi, hlasime to jako ERROR; ticho by
    # znamenalo, ze brana nekontroluje a nikdo to nepozna.
    if not os.path.exists(RELATIONS_BAKED):
        add(findings, "ERROR", "R5 absolute-language", "relations_baked.json", "",
            "atlas_data/relations_baked.json chybi, takze mech_beginner, teach a "
            "context zadne hrany nebyly zkontrolovany.",
            "Spustit sync_relations.py --write.")
    else:
        try:
            baked = json.load(open(RELATIONS_BAKED, encoding="utf-8")).get("edges") or []
        except Exception as exc:
            add(findings, "ERROR", "R5 absolute-language", "relations_baked.json", "",
                "relations_baked.json se nepodarilo precist (%s), takze mech_beginner, "
                "teach a context nebyly zkontrolovany." % exc,
                "Opravit soubor nebo znovu spustit sync_relations.py --write.")
        else:
            for r in baked:
                for k in ("mech_beginner", "teach", "context"):
                    scan_absolute(findings, "relation:%s.%s" % (r.get("id"), k), r.get(k))

    # -- ATLAS_ENTITIES
    m = re.search(r"const ATLAS_ENTITIES = (\[.*?\]);", h, re.S)
    if m:
        try:
            for e in json.loads(m.group(1)):
                scan_absolute(findings, "entity:%s" % e.get("name"), e.get("desc"))
        except Exception:
            pass

    # -- R15 (audit 2026-10-16): rucne vepsana ID studii v popisech entit musi
    # existovat a mit entitu mezi svymi studiemi. U PXR zbyl odkaz (KUS2026) na
    # nesouvisejici studii o lupusu; ctenar kliknul jinam, nez popis tvrdil.
    try:
        _studs = {s["sid"]: s for s in json.load(open(STUDIES, encoding="utf-8"))}
        _ents = json.load(open(os.path.join(HERE, "atlas_data", "entities_baked.json"),
                               encoding="utf-8"))
        for e in _ents:
            linked = set(e.get("studies") or [])
            for fld in ("desc", "desc_beginner"):
                for sid in sorted(set(re.findall(r"\(([A-Z]{2,}\d{4})\)", e.get(fld) or ""))):
                    if sid not in _studs:
                        add(findings, "ERROR", "R15 entity-citation", "entity:%s.%s" % (e["name"], fld),
                            sid, "Popis entity cituje ID studie, ktere v korpusu neexistuje.",
                            "Opravit ID nebo citaci odstranit.")
                    elif sid not in linked:
                        add(findings, "WARN", "R15 entity-citation", "entity:%s.%s" % (e["name"], fld),
                            sid, "Popis entity cituje studii, ktera mezi studiemi teto entity neni "
                                 "(%s: %s)." % (sid, (_studs[sid].get("title") or "")[:70]),
                            "Overit, ze citace patri k tvrzeni; jinak ji zmenit na spravne SID "
                            "nebo studii k entite pripojit.")
        # DOI bez PMID: ne chyba (DOI vede k clanku), ale nechat videt.
        _nopmid = sorted(s["sid"] for s in _studs.values() if s.get("doi") and not s.get("pmid"))
        if _nopmid:
            add(findings, "WARN", "R16 doi-without-pmid", "studies_baked.json", ", ".join(_nopmid),
                "%d studii ma DOI, ale ne PMID." % len(_nopmid),
                "Dohledat PMID v PubMedu (shoda DOI <-> PMID) a doplnit.")
    except Exception as exc:
        add(findings, "ERROR", "R15 entity-citation", "entities_baked.json", "",
            "Kontrola citaci v popisech entit selhala (%s)." % exc, None)

    # -- hand-written prose (skip the baked data lines)
    for i, line in enumerate(h.split("\n"), 1):
        if len(line) > 4000:
            continue
        txt = re.sub(r"<[^>]+>", " ", line)
        txt = html.unescape(txt)
        if not txt.strip():
            continue
        scan_absolute(findings, "index.html:%d" % i, txt, sev="WARN")

    # -- R6: does the homepage still claim blanket grading?
    # Strip <script>/<style> BODIES first, not just their tags: without this,
    # every JS comment and string literal counts as reader-facing prose. R7
    # below tripped on index.html's own comment explaining why A-D was dropped.
    prose_only = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", h,
                        flags=re.S | re.I)
    plain = html.unescape(re.sub(r"<[^>]+>", " ", prose_only))
    for bad in [r"grades every one by evidence tier",
                r"[Ee]very study receives an? (A-D |A–D |S/H/A/M/R )?evidence tier",
                r"[Ee]very study is (labelled|graded|coded)",
                r"evidence tier on every study"]:
        if re.search(bad, plain):
            add(findings, "ERROR", "R6 tier-scope-overclaim", "index.html", bad,
                "Copy claims every study is graded, but preprints / narrative reviews / "
                "registered trials sit outside the hierarchy.",
                "Say 'every eligible peer-reviewed primary study'.")

    # -- R14: does anything the reader sees still use the old tier vocabulary?
    #
    # Added 2026-09-07 after the S/H/A/M/R switch (9f025468). The first version
    # of this rule only looked for "A-D" in index.html and that was not enough:
    # the same day, a reader found "evidence tier (A>B>C>D)" in the Open
    # Questions intro, and a full sweep then turned up 133 occurrences across 22
    # files -- 39 of them inside Academy lessons ("That study is tier C rather
    # than tier D"), plus CITATION.cff, the pathway model and the Dataset
    # JSON-LD. One spelling of one pattern in one file is not a gate.
    #
    # So this scans every reader-facing source, for every spelling:
    #   the ladder itself (A>B>C>D), the range (A-D, A&ndash;D),
    #   "tier A/B/C/D", and the old glosses (A = systematic, B = human,
    #   C = animal, D = mechanistic). NOTE "A = animal" is the NEW meaning and
    #   must not be flagged; only the old pairings are.
    #
    # Two exemptions, both real:
    #   - text that dates the old letters ("until September 2026 these codes
    #     ran A-D") -- that is how the rename is honestly explained, and the
    #     changelog entry recording it must keep saying so;
    #   - "RagA-D", the Rag GTPase family (RagA/B/C/D). A PubMed abstract in
    #     study/EFE2012 says it, it has nothing to do with evidence codes, and
    #     a gate that cries wolf gets switched off.
    # 2026-09-07 (druhy pruchod): pridan build_pathway_model.py -- je to
    # GENERATOR prozy do pathway/model.json, takze regrese slovniku se v nem
    # objevi driv, nez se projevi ve vystupu, a hlavne ji tam nejde opravit
    # "jen v modelu": nejblizsi build ji vrati. Pridan i data/exports/README.md
    # (verejny soubor ke stazeni) a vsechny huby, ktere nese staticka vrstva.
    SCAN = ["index.html", "CITATION.cff", "llms.txt",
            os.path.join("academy_data", "lessons.json"),
            os.path.join("atlas_data", "gaps_baked.json"),
            os.path.join("pathway", "model.json"),
            "build_pathway_model.py",
            os.path.join("data", "exports", "README.md")]
    SCAN += [os.path.join(d, "index.html") for d in
             ("browse", "authors", "questions", "pathway", "events", "about",
              "evidence", "glossary", "data", "academy")]
    OLD_TIER = re.compile(
        r"A\s*>\s*B\s*>\s*C\s*>\s*D"          # the ladder, spelled out
        r"|A\s*[\u2013\u2014-]\s*D\b"            # the range: A-D / A-D
        r"|\b[Tt]iers?[\s-][ABCD]\b"               # "tier C" AND "tier-C"
        r"|\bGraded\s+[ABCD]\b"                    # "Graded D because ..."
        r"|\bfrom\s+[ABCD]\s+to\s+[ABCD]\b"       # "drops from C to D"
        r"|\bA\s*=\s*systematic"                  # the old glosses
        r"|\bB\s*=\s*human"
        r"|\bC\s*=\s*animal"
        r"|\bD\s*=\s*mechanistic"
        r"|evidence tier \([ABCD]")
    DATED = re.compile(
        r"until september 2026|were renamed|renamed from|used to (run|be)|"
        r"at that point|was a mistake|stopped being|previously|no longer|"
        r"the letters used|old codes ran", re.I)
    RAG = re.compile(r"Rag\s*A\s*[\u2013\u2014-]\s*D|RRAGA", re.I)
    # Treti vyjimka (2026-09-07, druhy pruchod): text, ktery vyslovne popisuje
    # ULOZENOU hodnotu. data/exports/studies.csv skutecne nese "A - Systematic
    # review" ... "D - Mechanistic/Review", takze jeho README ta pismena
    # vyjmenovat MUSI -- prepsat je by z nej udelalo lez o vlastnim souboru.
    # Vyjimka je uzka zamerne: chytit se musi jen veta, ktera rekne, ze jde o
    # ulozenou hodnotu, ne jakakoli zminka o datech.
    STORED = re.compile(r"stored (study-type )?value|original letters|"
                        r"recorded with its original|the stored \w+ value", re.I)

    for rel in SCAN:
        fp = os.path.join(HERE, rel)
        if not os.path.exists(fp):
            continue
        raw = open(fp, encoding="utf-8", errors="ignore").read()
        if rel.endswith(".html"):
            # <script>/<style> BODIES, not just their tags: otherwise every JS
            # comment counts as copy. R7's first run tripped on index.html's own
            # comment explaining why A-D was dropped.
            raw = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", raw,
                         flags=re.S | re.I)
            raw = re.sub(r"<[^>]+>", " ", raw)
        text = html.unescape(raw)
        for m in OLD_TIER.finditer(text):
            window = text[max(0, m.start() - 240):m.end() + 240]
            if DATED.search(window) or RAG.search(window) or STORED.search(window):
                continue
            add(findings, "ERROR", "R14 stale-tier-vocabulary", rel,
                window.strip()[:300],
                "Reader-facing copy still uses the old tier vocabulary (%r). Since "
                "2026-09-07 the codes are S/H/A/M/R and they name the KIND of study "
                "rather than ranking it -- R is split out because a review is not a "
                "new result." % m.group(0).strip(),
                "Say S / H / A / M / R and describe them as study types, or date the "
                "old letters explicitly ('until September 2026 these codes ran A-D').")


def check_academy(findings):
    """Academy prose (2026-08-30). Lekce jsou jedina rucne psana veda na webu,
    ktera NENI v index.html -- bez teto funkce by prosly branou nezkontrolovane.
    Stejne skenery jako vsude jinde: R5 (absolutni jazyk) nad kazdym kusem prozy
    a R3 (mechanisticka prace popsana jako klinicky dukaz) nad temi kusy, ktere
    zaroven mluvi klinickym jazykem. ERROR, ne WARN: v lekci je prehnana
    formulace horsi nez v poznamce -- uci se z ni."""
    p = os.path.join(HERE, "academy_data", "lessons.json")
    if not os.path.exists(p):
        return 0
    lessons = json.load(open(p, encoding="utf-8"))["lessons"]
    for l in lessons:
        blobs = [("coreIdea", x) for x in l.get("coreIdea") or []]
        blobs += [("uncertainty", l.get("uncertainty") or "")]
        blobs += [("subtitle", l.get("subtitle") or ""), ("question", l.get("question") or "")]
        for i, sec in enumerate(l.get("sections") or []):
            blobs += [("section%d" % i, x) for x in sec.get("body") or []]
            blobs += [("section%d.beginner" % i, x) for x in sec.get("bodyBeginner") or []]
        blobs += [("coreIdeaBeginner", x) for x in l.get("coreIdeaBeginner") or []]
        for j, t in enumerate(l.get("thinkQuestions") or []):
            blobs += [("think%d.prompt" % j, t.get("prompt") or ""),
                      ("think%d.hint" % j, t.get("hint") or ""),
                      ("think%d.reveal" % j, t.get("reveal") or "")]
        # Interaktivni cviceni (Faze 2, 2026-08-31). Stejny duvod jako u kvizu:
        # zpetna vazba k navrhu experimentu a "what this does not show" jsou
        # proza, kterou si student precte pozorneji nez hlavni text.
        for j, x in enumerate(l.get("exercises") or []):
            w2 = "ex%d.%s" % (j, x.get("kind"))
            for f in ("prompt", "explain", "why", "bothSupport", "differ",
                      "nextExperiment", "question", "wouldResolve"):
                blobs.append(("%s.%s" % (w2, f), x.get(f) or ""))
            for f in ("options", "shows", "doesNotShow", "limitations",
                      "whatWeKnow", "whatWeDont", "competing"):
                v = x.get(f)
                if isinstance(v, list):
                    blobs += [("%s.%s%d" % (w2, f, k), str(i)) for k, i in enumerate(v)]
            for sk, st in (x.get("states") or {}).items():
                blobs.append(("%s.state[%s]" % (w2, sk), st.get("note") or ""))
            for d in x.get("dimensions") or []:
                blobs += [("%s.%s.%s" % (w2, d.get("id"), o.get("label")), o.get("note") or "")
                          for o in d.get("options") or []]
            for side in ("a", "b"):
                if isinstance(x.get(side), dict):
                    blobs += [("%s.%s.perturbation" % (w2, side), x[side].get("perturbation") or ""),
                              ("%s.%s.readout" % (w2, side), x[side].get("readout") or "")]
            if isinstance(x.get("observe"), dict):
                blobs += [("%s.observe.method" % w2, x["observe"].get("method") or ""),
                          ("%s.observe.readout" % w2, x["observe"].get("readout") or "")]
        blobs += [("objective%d" % k, o)
                  for k, o in enumerate(l.get("learningObjectives") or [])]

        # Kviz (2026-08-30). Distraktory jsou taky proza a ctou se stejne jako
        # zbytek lekce -- kdyby prosly nezkontrolovane, absolutni formulace by
        # se do webu dostala prave tou vetou, kterou si student precte dvakrat.
        for j, q in enumerate(l.get("quiz") or []):
            blobs += [("quiz%d.prompt" % j, q.get("prompt") or ""),
                      ("quiz%d.explain" % j, q.get("explain") or "")]
            blobs += [("quiz%d.option%d" % (j, k), o)
                      for k, o in enumerate(q.get("options") or [])]
        for field, raw in blobs:
            if not raw:
                continue
            txt = html.unescape(re.sub(r"<[^>]+>", " ", raw))
            where = "academy:%s.%s" % (l["slug"], field)
            scan_absolute(findings, where, txt, sev="ERROR")
            # R3 se testuje na textu BEZ uvozovkovanych pasazi. Lekce o cteni
            # papiru cituje vetne tvary, pred kterymi varuje ("X is a
            # therapeutic target for Y") -- to je pouziti - zminka, ne tvrzeni,
            # a scanner ho jinak hlasi napored. R5 (absolutni jazyk) se naopak
            # scanuje na plnem textu: absolutni slovo je problem i v citaci.
            unquoted = re.sub(u"[\u2018\u201c'\"][^\u2019\u201d'\"]{0,400}"
                              u"[\u2019\u201d'\"]", " ", txt)
            if CLINICAL_LANG.search(unquoted):
                add(findings, "WARN", "R3 mechanistic-as-clinical", where, txt,
                    "Lesson prose uses clinical/human language -- check the claim is scoped "
                    "to the species and design of the studies the lesson actually cites.",
                    "Name the model system in the sentence, or move the claim to a "
                    "human-evidence lesson.")
    return len(lessons) + check_modules_prose(findings)


def check_modules_prose(findings):
    """Proza v modules.json (2026-09-13): otazky a "co uz umis" u tri casti
    kurzu a cela stranka /academy/before-you-start/.

    Duvod je tyz jako u lekci: je to rucne psana proza mimo index.html, tedy
    misto, kudy by absolutni formulace prosla nezkontrolovana. Stranka
    prerekvizit navic definuje pojmy, takze je to prvni veda, kterou uplny
    zacatecnik na webu precte."""
    p = os.path.join(HERE, "academy_data", "modules.json")
    if not os.path.exists(p):
        return 0
    d = json.load(open(p, encoding="utf-8"))
    blobs = []
    for mod in d.get("modules") or []:
        for part in mod.get("parts") or []:
            blobs += [("part:%s.question" % part.get("id"), part.get("question") or ""),
                      ("part:%s.youCanNow" % part.get("id"), part.get("youCanNow") or "")]
    b = d.get("beforeYouStart") or {}
    if b:
        blobs.append(("before.lede", b.get("lede") or ""))
        for i, c in enumerate(b.get("concepts") or []):
            blobs.append(("before.concept%d" % i, c.get("says") or ""))
        for i, q in enumerate(b.get("checks") or []):
            blobs += [("before.check%d.q" % i, q.get("q") or ""),
                      ("before.check%d.a" % i, q.get("a") or "")]
        blobs += [("before.notNeeded%d" % i, x)
                  for i, x in enumerate(b.get("notNeeded") or [])]
        blobs += [("before.elsewhere%d" % i, r.get("says") or "")
                  for i, r in enumerate(b.get("elsewhere") or [])]
    fl = d.get("furtherLearning") or {}
    if fl:
        # /academy/free-courses/ (2026-09-28): popisky cizich kurzu jsou nase
        # proza -- tvrzeni typu "this course proves" by proslo jinak bez kontroly.
        blobs += [("free.lede", fl.get("lede") or ""), ("free.note", fl.get("note") or ""),
                  ("free.certNote", fl.get("certNote") or ""),
                  ("free.pickNote", fl.get("pickNote") or "")]
        blobs += [("free.order%d" % i, o.get("says") or "")
                  for i, o in enumerate(fl.get("order") or [])]
        for g in fl.get("groups") or []:
            blobs += [("free.%s.%d" % (g.get("id"), i), it.get("says") or "")
                      for i, it in enumerate(g.get("items") or [])]
    for field, raw in blobs:
        if not raw:
            continue
        txt = html.unescape(re.sub(r"<[^>]+>", " ", raw))
        where = "academy:%s" % field
        scan_absolute(findings, where, txt, sev="ERROR")
        if CLINICAL_LANG.search(txt):
            add(findings, "WARN", "R3 mechanistic-as-clinical", where, txt,
                "Course-frame prose uses clinical/human language -- scope it or drop it.",
                "Say which model system, or leave the clinical claim to a lesson.")
    return 1 if blobs else 0


def check_challenges(findings):
    """Research Challenges (2026-09-01). Stejny duvod jako u lekci, jen ostrejsi:
    vyzva je psana jako rozhodovaci prostredi, takze skoro kazdy retezec v ni je
    komentar k volbe -- a komentar k volbe si student precte pozorneji nez hlavni
    text. Prehnana formulace v nem uci spatne cist evidenci, coz je presne to, co
    ma vyzva odnaucovat."""
    p = os.path.join(HERE, "academy_data", "challenges.json")
    if not os.path.exists(p):
        return 0
    chs = json.load(open(p, encoding="utf-8"))["challenges"]
    for c in chs:
        if c.get("status") != "published":
            continue
        blobs = [("subtitle", c.get("subtitle") or ""),
                 ("researchQuestion", c.get("researchQuestion") or "")]
        blobs += [("objective%d" % i, x) for i, x in enumerate(c.get("learningObjectives") or [])]
        blobs += [("know%d" % i, k.get("claim") or "")
                  for i, k in enumerate(c.get("whatWeKnow") or [])]
        blobs += [("uncertainty%d" % i, x) for i, x in enumerate(c.get("uncertainty") or [])]
        blobs += [("budget.note", (c.get("budget") or {}).get("note") or "")]
        md = c.get("model") or {}
        blobs.append(("model.caption", md.get("caption") or ""))
        for sk, st in (md.get("states") or {}).items():
            blobs.append(("model.state[%s]" % sk, st.get("note") or ""))
        for b in c.get("break") or []:
            blobs += [("break.%s.prompt" % b.get("id"), b.get("prompt") or ""),
                      ("break.%s.explain" % b.get("id"), b.get("explain") or "")]
            blobs += [("break.%s.option%d" % (b.get("id"), i), x)
                      for i, x in enumerate(b.get("options") or [])]
        h = c.get("hypotheses") or {}
        blobs.append(("hypotheses.prompt", h.get("prompt") or ""))
        for op in h.get("options") or []:
            blobs += [("hypothesis.%s.label" % op.get("id"), op.get("label") or ""),
                      ("hypothesis.%s.note" % op.get("id"), op.get("note") or "")]
        rv = c.get("revise") or {}
        blobs += [("revise.prompt", rv.get("prompt") or ""),
                  ("revise.note", rv.get("note") or "")]
        blobs += [("revise.feedback.%s" % k, v)
                  for k, v in (rv.get("feedback") or {}).items()]
        lab = c.get("lab") or {}
        blobs.append(("lab.budget.note", (lab.get("budget") or {}).get("note") or ""))
        blobs.append(("lab.startNote", lab.get("startNote") or ""))
        for g in lab.get("goals") or []:
            blobs += [("lab.goal.%s.q" % g.get("id"), g.get("question") or ""),
                      ("lab.goal.%s.note" % g.get("id"), g.get("note") or "")]
        for x in lab.get("nodes") or []:
            xw = "lab.%s" % x.get("id")
            for f in ("label", "addresses", "equipment", "opensNote", "informative"):
                blobs.append(("%s.%s" % (xw, f), x.get(f) or ""))
            for f in ("model", "perturbation", "readout", "control"):
                blobs.append(("%s.design.%s" % (xw, f), (x.get("design") or {}).get(f) or ""))
            blobs.append(("%s.evidence.basis" % xw,
                          (x.get("evidence") or {}).get("basis") or ""))
            blobs.append(("%s.result.caption" % xw, (x.get("result") or {}).get("caption") or ""))
            for f in ("conclude", "cannotConclude"):
                blobs += [("%s.%s%d" % (xw, f, i), v) for i, v in enumerate(x.get(f) or [])]
            for i, op in enumerate(x.get("interpret") or []):
                blobs += [("%s.interpret%d.label" % (xw, i), op.get("label") or ""),
                          ("%s.interpret%d.note" % (xw, i), op.get("note") or "")]
            fa = x.get("falsify") or {}
            blobs.append(("%s.falsify.prompt" % xw, fa.get("prompt") or ""))
            for i, op in enumerate(fa.get("options") or []):
                blobs += [("%s.falsify%d.label" % (xw, i), op.get("label") or ""),
                          ("%s.falsify%d.note" % (xw, i), op.get("note") or "")]
            ev = x.get("event") or {}
            for f in ("info", "prompt", "explain", "control"):
                blobs.append(("%s.event.%s" % (xw, f), ev.get(f) or ""))
            for i, op in enumerate(ev.get("options") or []):
                blobs += [("%s.event.option%d.label" % (xw, i), op.get("label") or ""),
                          ("%s.event.option%d.note" % (xw, i), op.get("note") or "")]
        for i, r in enumerate((lab.get("debrief") or {}).get("rules") or []):
            blobs.append(("lab.debrief.rule%d" % i, r.get("note") or ""))

        # Answer (2026-09-01). Jediny text, ktery student cte jako "takhle to
        # dneska je" -- prehnana formulace je tu nejdrazsi, protoze si ji odnese
        # jako zaver cele vyzvy.
        ans = c.get("answer") or {}
        blobs.append(("answer.short", ans.get("short") or ""))
        for i, row in enumerate(ans.get("observation") or []):
            blobs.append(("answer.observation%d" % i, row.get("text") or ""))
        for f in ("interpretation", "stillOpen"):
            blobs += [("answer.%s%d" % (f, i), v) for i, v in enumerate(ans.get(f) or [])]
        for k, v in (ans.get("hypothesisVerdicts") or {}).items():
            blobs.append(("answer.verdict.%s" % k, v or ""))

        cp = c.get("compare") or {}
        blobs += [("compare.whatTheyTested", cp.get("whatTheyTested") or ""),
                  ("compare.howToRead", cp.get("howToRead") or "")]
        for f in ("whatItAnswered", "whatItDidNot"):
            blobs += [("compare.%s%d" % (f, i), v) for i, v in enumerate(cp.get(f) or [])]
        for r in c.get("reflection") or []:
            blobs.append(("reflect.%s.prompt" % r.get("id"), r.get("prompt") or ""))
            blobs += [("reflect.%s.option%d" % (r.get("id"), i), v)
                      for i, v in enumerate(r.get("options") or [])]
        nq = c.get("nextQuestion") or {}
        blobs += [("next.text", nq.get("text") or ""), ("next.prompt", nq.get("prompt") or "")]
        for i, op in enumerate(nq.get("options") or []):
            blobs += [("next.option%d.label" % i, op.get("label") or ""),
                      ("next.option%d.note" % i, op.get("note") or "")]
        blobs += [("prereq%d.why" % i, pr.get("why") or "")
                  for i, pr in enumerate(c.get("prerequisites") or [])]

        for field, raw in blobs:
            if not raw:
                continue
            txt = html.unescape(re.sub(r"<[^>]+>", " ", raw))
            where = "challenge:%s.%s" % (c["slug"], field)
            scan_absolute(findings, where, txt, sev="ERROR")
            unquoted = re.sub(u"[\u2018\u201c'\"][^\u2019\u201d'\"]{0,400}"
                              u"[\u2019\u201d'\"]", " ", txt)
            if CLINICAL_LANG.search(unquoted):
                add(findings, "WARN", "R3 mechanistic-as-clinical", where, txt,
                    "Challenge prose uses clinical/human language -- check the claim is "
                    "scoped to the species and design of the studies it cites.",
                    "Name the model system in the sentence, or drop the clinical framing.")
    return len([c for c in chs if c.get("status") == "published"])


# ---------------------------------------------------------------- main

def load_atlas_edges(h):
    i = h.find("const ATLAS_EDGES = [")
    if i < 0:
        return []
    head = "const ATLAS_EDGES = "
    seg = h[i + len(head):]
    return json.loads(seg[:seg.find("];") + 1])


def load_atlas_studies(h):
    # 2026-09-07 (SEO P0 Ukol 3b, lazy-load ATLAS_STUDIES): index.html no
    # longer carries a `const ATLAS_STUDIES = [...]` literal -- the homepage
    # now fetches it at runtime from atlas_data/studies_baked.json, which
    # was already this repo's independent source of truth (sync_airtable.py
    # writes it separately from what it used to also inline into index.html)
    # and is verified byte-identical to the old inline copy. Read it from
    # there instead of regexing it out of h. `h` is kept as a parameter for
    # call-site compatibility even though it's unused now.
    try:
        return json.load(open(STUDIES, encoding="utf-8"))
    except Exception:
        return []


def load_negative_results():
    """SID -> kurátorský záznam z negative_results.json, nebo None, když soubor
    chybí či se nedá přečíst (tehdy se R13 chová jako dřív a hlásí všechno)."""
    try:
        d = json.load(open(NEG_RESULTS, encoding="utf-8"))
    except Exception:
        return None
    return {e["sid"]: e for e in d.get("entries", []) if e.get("sid")}


def check_edge_direction(findings, h):
    """R13 -- a study on the SUPPORTING side that does not support the direction.
    The match is deliberately narrow (see commit history for R13)."""
    edges = load_atlas_edges(h)
    by_sid = {s.get("sid"): s for s in load_atlas_studies(h) if s.get("sid")}
    negres = load_negative_results()
    for e in edges:
        sign = e.get("sign")
        if sign not in ("activates", "inhibits"):
            continue
        conflicting = set(e.get("cf") or [])
        for sid in e.get("st") or []:
            if sid in conflicting:
                continue          # already declared as cutting both ways
            s = by_sid.get(sid)
            if not s:
                continue
            where = "edge:%s" % e.get("id")
            if s.get("category") == "Negative_result":
                # 28. 12. 2026: tohle pravidlo hlásilo MIL2011 na RAPA-LONGEVITY
                # při každém běhu, přestože negative_results.json u té studie
                # přesně vysvětluje, proč je zápis správný (negativní ramena
                # jsou resveratrol a simvastatin, které nejsou uzly mapy, a
                # rapamycinové rameno té samé práce je pro hranu platný důkaz).
                # Brána ten soubor nečetla. Dva trvalé nálezy v každém běhu učí
                # výstup bran přeskakovat, takže R13 se teď ptá kurátorského
                # záznamu. Chybějící záznam hlásí dál -- a hlásí nově i případ,
                # kdy záznam tvrdí pravý opak toho, co je v datech.
                entry = (negres or {}).get(sid)
                if negres is None:
                    add(findings, "WARN", "R13 null-result-as-support", where, sid,
                        "%s is filed as Negative_result but is cited as SUPPORTING "
                        "%s (sign: %s); negative_results.json could not be read."
                        % (sid, e.get("id"), sign),
                        "Check atlas_data/negative_results.json.")
                elif entry is None:
                    add(findings, "WARN", "R13 null-result-as-support", where, sid,
                        "%s is filed as Negative_result but is cited as SUPPORTING "
                        "%s (sign: %s), and negative_results.json has no entry "
                        "for it." % (sid, e.get("id"), sign),
                        "Record in atlas_data/negative_results.json which claim "
                        "the study tested and why it may stand on this edge, or "
                        "add %s to Conflicting_Studies." % sid)
                elif (entry.get("relation") == e.get("id")
                      and entry.get("relation_role") == "conflicting_study"):
                    add(findings, "WARN", "R13 null-result-as-support", where, sid,
                        "negative_results.json records %s as a CONFLICTING study "
                        "on %s, but the edge lists it as supporting."
                        % (sid, e.get("id")),
                        "The two disagree. Fix whichever is wrong: the edge's "
                        "Supporting_Studies, or the entry in negative_results.json.")
            hit = r13_title_contradicts(s.get("title"), sign, e.get("t"))
            if hit:
                add(findings, "WARN", "R13 title-contradicts-sign", where, sid,
                    "%s supports %s (sign: %s) but its title says %r about the "
                    "target." % (sid, e.get("id"), sign, hit),
                    "Check the direction. If the study points the other way, move it "
                    "to Conflicting_Studies or scope the edge by species/context.")

# --- R16: tvrzeni o prvenstvi / vylucnosti -----------------------------------
# Pridano 2026-10-10 (nalez A21). R5 chyta "proves / definitive / settles",
# ale TRIDA "first / only / never" hlidana nebyla vubec -- a prave do ni
# patrily dva major nalezy auditu 2026-10-10: H2 datovala prvni savci in vivo
# ucinnost bi-sterika do 2026, ackoli MEN2023 ji mel uz 2023, a TRI2026 psal
# "the only six completed human clinical trials" o seznamu, ktery je vysledkem
# kriterii zarazeni jednoho prehledu. Tvrzeni o prvenstvi je overitelne jen
# proti prohledane literature; bez zaznamu o tom hledani je to domnenka.
#
# Tvrzeni PROJDE, kdyz je ve stejne vete ohraniceno jednim z tehle zpusobu:
#   - epistemicka vyhrada ("to our knowledge", "as far as we know")
#   - rozsah na vlastni korpus ("in this corpus", "in this Atlas")
#   - pripsani autorum zdroje ("the authors describe it as the first ...")
#   - casove omezeni ("so far", "to date")
#   - vyslovne popreni prvenstvi ("not the first", "is not the only")
# "the first" se pocita jen tam, kde jde o PRVENSTVI, ne o poradi nebo idiom:
# "the first step", "in the first place", "the first minutes", "the first half"
# jsou poloha v sekvenci. "the only" se pocita jen u literaturnich podstatnych
# jmen -- "the only variable", "the only route in this section" nebo "the only
# independent predictor" jsou popis designu a statisticky vysledek, ne tvrzeni
# o prvenstvi v oboru.
PRIORITY = re.compile(
    r"\b(?:"
    # "the first" ma dve uplne jine uziti a jen jedno je tvrzeni o prvenstvi.
    # Ordinalni uziti = poloha v posloupnosti, planu nebo textu ("prvni ze dvou
    # duvodu", "prvni predspecifikovana analyza", "prvni krok"). To se
    # neflaguje -- re-audit 2026-10-10 vecer odhalil tri takove falesne
    # poplachy v jedne boundary u EVE-IMMUNE, kde "the first prespecified
    # analysis" je nazev analyzy ze statistickeho planu. Seznam nize je proto
    # seznam ordinalnich kontextu; tvrzeni o prvenstvi v literature
    # ("the first to show", "the first study") jim neprojde.
    # Vyzaduje nasledujici slovo: samotne "the first" na konci vety je vzdy
    # ordinalni ("not from the first"). A pripousti cislo mezi tim
    # ("the first 90 minutes").
    r"the first(?=\s+\w)(?!\s+(?:\d[\d.,]*\s+)?(?:place|step|steps|stage|half|part|parts|minute|minutes|"
    r"hour|hours|day|days|week|weeks|thing|things|few|time\b|times\b|line\b|lines\b|"
    r"author|authors|one\b|two\b|three\b|of\s+(?:two|three|the\s+two|the\s+three)|"
    r"reason|reasons|analysis|analyses|endpoint|endpoints|arm\b|arms\b|cohort|"
    r"sentence|sentences|clause|paragraph|column|row|rows|entry|item|items|"
    r"question|questions|draft|version|round|pass\b|attempt|attempts|helix|"
    r"prespecified|pre-specified|interim|sensitivity|planned))"
    r"|first (?:ever|study|trial|evidence|demonstration)"
    r"|the only(?:\s+[\w-]+){0,5}?\s+(?:study|studies|trial|trials|paper|papers|evidence|"
    r"demonstration|comparison|case|example|report|reports|measurement)"
    r"|the sole|no other|has never been|have never been"
    r"|nobody has|no one has|no study has"
    # 12. 12. 2026 (trojita kritika): tvrzeni o absenci experimentu v cele
    # literature -- "still untested in any mammal", "it has not been run",
    # "zero human endpoint". Stejne jako prvenstvi se da overit jen proti
    # prohledane literature, takze potrebuje stejne ohraniceni.
    r"|untested in any|(?:has|have) not been (?:run|done|performed|attempted)"
    r"|zero human|not a single (?:study|trial)"
    r")", re.I)
BOUNDED = re.compile(
    r"(to our knowledge|as far as we know|so far|to date|in this corpus|"
    r"in the corpus|in our corpus|in this collection|in this atlas|this atlas|"
    r"in this section|in this map|the authors (?:describe|state|call|report)|"
    r"describ(?:ed|es) (?:by )?(?:its|the) authors|the paper describes it as|"
    r"its authors describe|not the first|is not the only|among the|one of the|"
    r"of the (?:studies|trials) (?:included|held)|included in|eligibility criteri)", re.I)
# Vyjimka jen s pisemnym duvodem: {("kde", "zachycene slovo"): "proc je to v poradku"}
PRIORITY_EXEMPT = {
    # Tahle veta NETVRDI absenci -- vysvetluje, ze absence je v tomhle
    # Atlasu dvojznacna ("nobody has done the experiment, OR the Atlas has
    # not yet found the paper"). Je to prave ten disclaimer, ktery R16
    # jinde vymaha, takze flagovat ho by tlacilo text k opaku.
    ("route:open.journey.unknowns", "nobody has"):
        "meta-veta o dvojznacnosti absence, scopuje se sama v te same vete",
}

def _sentence_around(text, pos):
    a = max(text.rfind(".", 0, pos), text.rfind("?", 0, pos), text.rfind("!", 0, pos))
    b = min([x for x in (text.find(".", pos), text.find("?", pos), text.find("!", pos))
             if x != -1] or [len(text)])
    return text[a + 1:b + 1]

def scan_priority(findings, where, text):
    if not text:
        return
    text = str(text)
    for m in PRIORITY.finditer(text):
        word = m.group(0)
        if (where, word.lower()) in PRIORITY_EXEMPT:
            continue
        sent = _sentence_around(text, m.start())
        if BOUNDED.search(sent):
            continue
        # POZOR: generické negated() se tu ZÁMĚRNĚ nepoužívá. Kouká 70 znaků
        # dozadu na negaci, což je správné u R5 ("not proven" je opatrné
        # použití), ale u tvrzení o prvenství to dává falešné průchody:
        # ve větě F5 stálo "no placebo arm, n=6, men only - but it is the
        # first human functional phenotype...", a to "no" celé zjištění
        # umlčelo, přitom s prvenstvím nemá nic společného. Popření prvenství
        # ("not the first", "is not the only") pokrývá BOUNDED výše.
        add(findings, "ERROR", "R16 unbounded-priority-claim", where, sent.strip(),
            "Tvrzeni o prvenstvi/vylucnosti (%r) bez ohraniceni. Overit se da jen "
            "proti prohledane literature, a ta tady zaznamenana neni." % word,
            "Doprovod rozsahem, ve kterem to plati ('in this corpus', 'to our "
            "knowledge', pripis autorum zdroje), nebo prepis na pozitivni popis "
            "toho, co studie skutecne ukazala.")

def check_priority_claims(findings):
    """R16 napric vsemi verejnymi vrstvami, ne jen studiemi.

    Revision_Log se ZAMERNE neskenuje: je to append-only historie oprav a
    cituje v ni stara, uz opravena tvrzeni. Curator_Note je interni.
    """
    for st in json.load(open(STUDIES, encoding="utf-8")):
        scan_priority(findings, "study:%s.finding" % st.get("sid"), st.get("finding"))
        scan_priority(findings, "study:%s.inclusion_rationale" % st.get("sid"), st.get("inclusion_rationale"))
    if os.path.exists(GAPS_BAKED):
        g = json.load(open(GAPS_BAKED, encoding="utf-8"))
        for x in (g if isinstance(g, list) else list(g.values())):
            for k in ("title", "basis", "hyp", "exp", "changed", "open_now",
                      "basis_beginner", "hyp_beginner"):
                scan_priority(findings, "gap:%s.%s" % (x.get("id"), k), x.get(k))
    if os.path.exists(FRONTIER):
        for x in json.load(open(FRONTIER, encoding="utf-8")):
            for k in ("title", "gap", "changed", "open_now", "exp", "why",
                      "gap_beginner", "relation_note"):
                scan_priority(findings, "frontier:%s.%s" % (x.get("id"), k), x.get(k))
            # Strukturovane reference a stav mezery (15. 10. 2026): tez verejny text.
            scan_priority(findings, "frontier:%s.gap_status.basis" % x.get("id"),
                          (x.get("gap_status") or {}).get("basis"))
            for i, r in enumerate(x.get("refs") or []):
                scan_priority(findings, "frontier:%s.refs[%d].supports" % (x.get("id"), i),
                              r.get("supports"))
    if os.path.exists(PW_MODEL):
        m = json.load(open(PW_MODEL, encoding="utf-8"))
        for ed in m.get("interactions", []):
            for k in ("mechanism", "mechanism_beginner", "teaching_note", "note",
                      "boundary", "context_note"):
                scan_priority(findings, "edge:%s.%s" % (ed.get("id"), k), ed.get(k))
        for r in (m.get("routes") or []):
            if not isinstance(r, dict):
                continue
            for k, v in (r.get("journey") or {}).items():
                if isinstance(v, str):
                    scan_priority(findings, "route:%s.journey.%s" % (r.get("id"), k), v)


def check_negative_in4(findings):
    """R18 (12. 12. 2026): Category=Negative_result musi nest kriterium IN4.

    Trojita kritika nasla rozjeti obou os: STR2012 byla Negative_result bez IN4
    a nulove hlavni vysledky (SAX2026, PEARL) nesly IN4 bez kategorie. Opacny
    smer (IN4 bez Negative_result) se nehlida: IN4 pokryva i necekane nebo
    dogma vyvracejici vysledky (FOR2010, SHI1998), ktere nulove nejsou.
    """
    for st in json.load(open(STUDIES, encoding="utf-8")):
        ic = st.get("inclusion_criteria") or []
        ic = ic if isinstance(ic, list) else [ic]
        if st.get("category") == "Negative_result" and not any("IN4" in str(x) for x in ic):
            add(findings, "ERROR", "R18 negative-without-IN4", "study:%s" % st.get("sid"),
                st.get("title") or "",
                "Studie je vedena jako Negative_result, ale v Inclusion_Criteria chybi IN4.",
                "Doplnit IN4 do Inclusion_Criteria, nebo zmenit Category.")


def apply_allow_list(findings):
    """Vědomě přijaté nálezy (claims_allow.json) vytáhne ze seznamu, aby
    nehlučely při každém běhu. Stejný tvar a stejná logika jako
    consistency_allow.json u check_consistency.py, s jediným rozdílem:
    zastaralá vyjímka se tu jen vypíše a NEshodí --strict. Důvod: --strict
    u téhle brány shazuje deploy a nová cesta, jak ho shodit, sem nepatří;
    vyjímka, která už nic nechytá, je úklid, ne vada dat.

    Pole: rule (prefix, např. "R10"), where (přesně), match (volitelně,
    podřetězec zprávy nebo úryvku), reason, added.
    """
    try:
        allow = json.load(open(CLAIMS_ALLOW, encoding="utf-8"))
    except Exception:
        return findings, [], []
    for a in allow:
        if not (a.get("rule") and a.get("where") and a.get("reason")):
            sys.exit("claims_allow.json: kazda vyjimka potrebuje rule, where a reason: %r" % a)
    used, kept, allowed = set(), [], []
    for f in findings:
        hit = next((i for i, a in enumerate(allow)
                    if f["rule"].split()[0] == a["rule"]
                    and f["where"] == a["where"]
                    and a.get("match", "") in (f["message"] + " " + f["excerpt"])), None)
        if hit is None:
            kept.append(f)
        else:
            used.add(hit)
            allowed.append((f, allow[hit]["reason"]))
    stale = [a for i, a in enumerate(allow) if i not in used]
    return kept, allowed, stale


def main():
    findings = []
    n = check_studies(findings)
    check_priority_claims(findings)
    check_negative_in4(findings)
    check_index(findings)
    h = open(INDEX, encoding="utf-8").read()
    check_gap_regression_rules(findings, h)
    check_dead_layers(findings, h)
    check_edge_direction(findings, h)
    n_les = check_academy(findings)
    n_ch = check_challenges(findings)

    findings, allowed, stale = apply_allow_list(findings)

    errs = [f for f in findings if f["severity"] == "ERROR"]
    warns = [f for f in findings if f["severity"] == "WARN"]

    print("=" * 78)
    print("Atlas claim calibration -- %d studies, %d Academy lessons, "
          "%d research challenges scanned" % (n, n_les, n_ch))
    print("  %d ERROR   %d WARN" % (len(errs), len(warns)))
    print("=" * 78)
    for f, why in allowed:
        print("\n[povoleno] [%s] %s\n  %s\n  -- %s" % (f["rule"], f["where"], f["message"], why))
    for a in stale:
        print("\n[stale] vyjimka %s %s uz nic nezachytava -- smaz ji z claims_allow.json"
              % (a.get("rule"), a.get("where")))

    for group, label in ((errs, "ERROR"), (warns, "WARN")):
        if not group:
            continue
        print("\n---- %s (%d) ----" % (label, len(group)))
        for f in group:
            print("\n[%s] %s" % (f["rule"], f["where"]))
            print("  %s" % f["message"])
            if f["excerpt"]:
                print("  text: %s" % f["excerpt"][:220])
            if f["suggested"]:
                print("  fix : %s" % f["suggested"])

    if JSON_OUT:
        json.dump(findings, open(JSON_OUT, "w", encoding="utf-8", newline="\n"),
                  ensure_ascii=False, indent=1)
        print("\nwrote %s" % JSON_OUT)

    if STRICT and errs:
        print("\nFAIL: %d error-level findings (--strict)." % len(errs))
        return 1
    print("\nOK." if not errs else "\n%d error-level findings." % len(errs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
