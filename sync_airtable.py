#!/usr/bin/env python3
"""
sync_airtable.py -- regenerate the ATLAS_STUDIES, ATLAS_ENTITIES and ATLAS_GAPS
constants inside index.html straight from the Airtable base (Tier-0 static bake).
No secret ships in the page. Also stamps the "last updated" timestamp.

    set AIRTABLE_TOKEN=patXXXX         # Windows;  export ... on Linux/macOS
    py sync_airtable.py
Standard library only.

Changes 2026-09-02:
  * ATLAS_ENTITIES se nově bere z Airtable (fetch_entities). Do teď to nedělal
    NIKDO -- entities_baked.json zamrzl 2026-08-17 na 120 entitách proti 146
    v Airtable a každý bake ta stará čísla znovu orazítkoval do počtů, které
    čtou crawleři, i do Entity Browseru. Viz i map_entities_dump.py pro MCP
    cestu (sandbox bez tokenu a bez sítě na api.airtable.com).

Changes 2026-07-27 (Fáze 6, krok 1):
  * PMID a PMCID se nyní čtou z Airtable a bakují do stránky. Bez toho by každý
    sync tiše zahodil doplněné identifikátory.
  * Zapisuje i atlas_data/studies_baked.json, aby obě bake cesty
    (sync_airtable.py zde a bake_from_mcp.py v sandboxu) sdílely jeden zdroj.
    Dřív si každá držela vlastní stav a rozcházely se.
  * ATLAS_STUDIES se nahrazuje regexem ukotveným na následující deklaraci
    (const ATLAS_ENTITIES). Původní nekotvený `\\[.*?\\];` se dal utnout literálem
    "];" uvnitř abstraktu a zbytek pole nechat ve stránce jako mrtvý text.
  * Zápis jde přes write_verified() z bake_from_mcp.py -- tato složka je
    OneDrive-synced a velké zápisy se tu opakovaně tiše ořízly.
"""
import os, json, re, sys, urllib.request, urllib.parse, time, datetime

BASE = "appt2U6ObDHUcRlrj"
TOKEN = os.environ.get("AIRTABLE_TOKEN")
HERE = os.path.dirname(os.path.abspath(__file__))
HTML = os.path.join(HERE, "index.html")
STUDIES_JSON = os.path.join(HERE, "atlas_data", "studies_baked.json")
ENTITIES_JSON = os.path.join(HERE, "atlas_data", "entities_baked.json")
# 2026-09-21: TREti bake cesta, ktera se nikdy nesynchronizovala. ATLAS_GAPS se
# psalo do index.html, ale atlas_data/gaps_baked.json -- ze ktereho build_pages.py
# stavi VSECHNY verejne /question/ stranky -- nepsal nikdo. Audit 2026-09-21 nasel
# 27 rozdilnych poli mezi temi dvema ulozisti, vcetne oprav znenim, ktere uz v
# aplikaci davno byly a na verejne strance ne. Stejna trida chyby jako
# entities_baked.json zamrzle na 120/146 vyse.
GAPS_JSON = os.path.join(HERE, "atlas_data", "gaps_baked.json")
AUTHORS_JSON = os.path.join(HERE, "atlas_data", "author_allowlist.json")

# Ověřený atomický zápis sdílený s bake_from_mcp.py (ten modul má main()
# schovaný za __main__, takže import nic nespustí).
from bake_from_mcp import write_verified


def api(table, params=None):
    out, offset = [], None
    while True:
        q = dict(params or {})
        if offset:
            q["offset"] = offset
        url = "https://api.airtable.com/v0/%s/%s" % (BASE, urllib.parse.quote(table))
        if q:
            url += "?" + urllib.parse.urlencode(q, doseq=True)
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + TOKEN})
        data = json.load(urllib.request.urlopen(req))
        out += data.get("records", [])
        offset = data.get("offset")
        if not offset:
            break
        time.sleep(0.25)
    return out


def g(f, k, d=""):
    v = f.get(k, d)
    return v if v is not None else d


def fetch_studies():
    """Vrátí seznam studií v ploché podobě, kterou čeká stránka i ostatní skripty."""
    arr = []
    for r in api("Studies"):
        f = r["fields"]
        arr.append({
            "id": r["id"], "sid": g(f, "Study_ID"), "title": g(f, "Title"),
            "authors": g(f, "Authors"), "year": g(f, "Year", None), "journal": g(f, "Journal"),
            "category": g(f, "Category"), "model": g(f, "Model"), "finding": g(f, "Key_Finding"),
            "tier": g(f, "Evidence_Tier"), "pyramid": g(f, "Pyramid_Level"), "peer": g(f, "Peer_Reviewed"),
            "doi": g(f, "DOI"), "abstract": g(f, "Abstract (PubMed)"),
            # N12: registracni cislo patri sem, ne do DOI. Musi zustat
            # namapovane i v map_studies_dump.py::MAP, jinak ho MCP cesta
            # pri pristim bake tise smaze (past PMID/PMCID z 8/2026).
            "registry_id": g(f, "Registry_ID"),
            # SEO_Title (16. 10. 2026): kratky titulek pro <title>/og:title studie.
            # Prazdne = web pouzije automaticky zkraceny Title. Drz synchronne s
            # map_studies_dump.py::MAP.
            "seo_title": g(f, "SEO_Title"),
            # A14: stav kontroly extrahovanych AI_* poli. Prazdno =
            # neskontrolovano, nikdy "v poradku". Drz synchronne s
            # map_studies_dump.py::MAP.
            "extraction_review": g(f, "Extraction_Review"),
            "extraction_reviewed_by": g(f, "Extraction_Reviewed_By"),
            "pmid": g(f, "PMID"), "pmcid": g(f, "PMCID"),
            # Stazena studie (2026-12-18, WYA2018): zustava v Atlasu, ale se stitkem
            # Retracted a mimo pocty/dukazy. Drz synchronne s map_studies_dump.py::MAP.
            "retracted_on": g(f, "Retracted_On"), "retraction_notice": g(f, "Retraction_Notice"),
            # Oprava / erratum (28. 12. 2026): kontrola korpusu proti PubMedu
            # nasla 30 praci, u kterych casopis vydal opravu, a Atlas o zadne
            # z nich nevedel. Na rozdil od retrakce oprava z niceho nevyrazuje:
            # zaznam zustava ve vsech poctech na /evidence/audit/ a dal smi byt
            # dukazem, jen se u nej ukaze, ze oprava existuje. Correction_On je
            # vyplnene jen tam, kde PubMed uvadi den; citace v Correction_Notice
            # nese datum vzdy. Drz synchronne s map_studies_dump.py::MAP.
            "correction_on": g(f, "Correction_On"),
            "correction_notice": g(f, "Correction_Notice"),
            "ai_intervention": g(f, "AI_Intervention"), "ai_target": g(f, "AI_Target"),
            "ai_species": g(f, "AI_Species"), "ai_effect": g(f, "AI_Effect"),
            # Fáze 4 deep extraction (dávka/n/effect size/limitations z plného textu,
            # atlas_gaps/extract_facts.py) -- doplněno 2026-09-02 (SEO P0 Úkol 2).
            # Do tohoto dne se tahle 4 pole zapisovala jen do Airtable a sync_airtable.py
            # je nikdy nestahoval zpět, takže studies_baked.json na ně byl navždy
            # prázdný, přestože build_pages.py/study_page() je uměl vykreslit už dřív.
            # Stejná třída chyby jako entities_baked.json zamrzlé na 120/146 (viz
            # projektová paměť entities-bake-path) -- chybějící cesta, ne špatný běh.
            "ai_dose": g(f, "AI_Dose"), "ai_samplesize": g(f, "AI_SampleSize"),
            "ai_effectsize": g(f, "AI_EffectSize"), "ai_limitations": g(f, "AI_Limitations"),
            # Bod 7.5 (13. 9. 2026): časový režim intervence. Je to vlastní osa,
            # ne podrobnost dávky -- AI_Dose ji nese v próze, tahle čtyři pole ji
            # dělají dotazovatelnou. regimen_evidence je doslovný úryvek, který
            # zařazení dokládá; bez něj je hodnota v regimen neověřitelná, a proto
            # se peče spolu s ní, ne zvlášť.
            "regimen": g(f, "Regimen"), "regimen_evidence": g(f, "Regimen_Evidence"),
            "exposure": g(f, "Exposure_Window"), "washout": bool(f.get("Washout")),
            # Uroven B (21. 9. 2026): jak studie cte signal v case -- snapshot,
            # casova rada populace, zive jednotlive bunky, bunecny cyklus,
            # cirkadianni rytmus, model. Multi-select, proto seznam; klic se
            # zapisuje vzdy (i prazdny), aby build_timing_page.py poznal
            # nesynchronizovana data od neklasifikovane studie.
            "readout": list(f.get("Signal_Readout") or []),
            "readout_evidence": g(f, "Signal_Readout_Evidence"),
            # Dynamic Evidence Coverage (27. 12. 2026): ktera vlastnost
            # dynamiky je u studie ovladana (experimentator ji nastavil a
            # porovnal varianty) a ktera jen pozorovana, na jake urovni drahy
            # to sedi a ktere vystupy studie opravdu zmerila. Z techto ctyr
            # poli stavi build_coverage.py matici pokryti; klice se zapisuji
            # vzdy (i prazdne), stejne jako readout, aby build poznal
            # nesynchronizovana data od neotagovane studie.
            "dyn_controlled": list(f.get("Dynamic_Dimensions_Controlled") or []),
            "dyn_observed": list(f.get("Dynamic_Dimensions_Observed") or []),
            "dyn_level": g(f, "Dynamic_Dimension_Level"),
            "outputs_measured": list(f.get("Outputs_Measured") or []),
            # Faze 2 (27. 12. 2026): jak jemne studie vzorkuje a jak dlouho
            # sleduje. Jen z udaje uvedeneho v Methods, nikdy odvozene z
            # techniky -- "Not stated" je bezna a spravna hodnota.
            "time_resolution": g(f, "Time_Resolution"),
            "observation_window": g(f, "Observation_Window"),
            # 9. 10. 2026 (strategie dosahu A11): Oliverova vlastni poznamka ke
            # studii, v prvni osobe. Pise ji jen Oliver; prazdne = nic se neukaze.
            "oliver_note": g(f, "Oliver_Note"), "oliver_note_date": g(f, "Oliver_Note_Date"),
            # 1. 12. 2026: proc je studie v Atlasu podle kriterii IN1-IN5.
            # Na strance studie se ukaze jen pri inclusion_fit == "Clear fit".
            # Drz synchronne s map_studies_dump.py::MAP.
            "inclusion_criteria": list(f.get("Inclusion_Criteria") or []),
            "inclusion_rationale": g(f, "Inclusion_Rationale"),
            "inclusion_fit": g(f, "Inclusion_Fit"),
        })
    return arr


def fetch_entities():
    """Vrátí entity v ploché podobě, kterou drží ATLAS_ENTITIES.

    Přidáno 2026-09-02. Do té doby tuhle cestu NIKDO neměl: sync_airtable.py
    uměl jen Studies + Knowledge_Gaps, bake_from_mcp.py entities_baked.json
    pouze ČETL, a map_*_dump.py existovaly pro Studies a Events, ale ne pro
    Entities. Výsledek: entities_baked.json zamrzl 2026-08-17 na 120 entitách,
    zatímco Airtable jich měl 146, a každý bake znovu orazítkoval těch 120 do
    počtů viditelných pro crawlery i do Entity Browseru.

    desc_beginner je ručně psaný register-rewrite. Airtable ho sice má
    (Description_Beginner), ale kdyby tam u některé entity chyběl, přeneseme
    hodnotu z existujícího entities_baked.json místo vymazání -- stejný postup
    jako existing_gap_beginner_fields() u ATLAS_GAPS.
    """
    prev = {}
    if os.path.exists(ENTITIES_JSON):
        try:
            prev = {e["id"]: e for e in json.load(open(ENTITIES_JSON, encoding="utf-8"))}
        except Exception as e:
            print("  (existing entities_baked.json unreadable, no carry-forward)", e)

    arr, carried = [], 0
    for r in api("Entities"):
        f = r["fields"]
        row = {
            "id": r["id"],
            "name": g(f, "Entity_Name"),
            "type": g(f, "Entity_Type"),
            "desc": g(f, "Description"),
            "synonyms": g(f, "Synonyms"),
            # Linked records vrací record IDs; stránka chce Study_ID kódy.
            # Doplní se níž, až budou studie načtené.
            "studies": f.get("Studies", []) or [],
            "desc_beginner": g(f, "Description_Beginner"),
            # 31. 10. 2026 (konkurenční audit, bod 4): externí identifikátory.
            # Airtable je zdroj pravdy, proto se NEPŘENÁŠEJÍ z předchozího bake:
            # prázdné pole v Airtable znamená "není jednoznačný gen".
            "hgnc": g(f, "HGNC_ID"),
            "uniprot": g(f, "UniProt_ID"),
            # 7. 11. 2026 (externi audit R4): single | group | non-human. Rika, jestli
            # prazdne HGNC/UniProt znamena "dohledani ceka" nebo "jedno ID nedava smysl".
            "id_scope": g(f, "Identifier_Scope"),
            # 26. 12. 2026: ontologicke CURIE (MONDO, GO, ChEBI, chembl.compound)
            # pro entity, ktere nejsou jeden lidsky gen. Jako u HGNC/UniProt je
            # Airtable zdroj pravdy a hodnota se NEPRENASI z predchoziho bake.
            # Tohle mapovani musi zustat shodne s MAP v map_entities_dump.py:
            # kdyz se obe cesty rozejdou, ta, ktera pobezi druha, data te prvni
            # tise prepise. Presne to se 27. 12. stalo -- rucne prepecenou
            # davku s 58 identifikatory smazal hned nasledujici deploy.
            "ontology": g(f, "Ontology_IDs"),
        }
        old = prev.get(row["id"])
        if old:
            for k in ("desc", "desc_beginner"):
                if not row[k] and old.get(k):
                    row[k] = old[k]
                    carried += 1
        if not row["name"]:
            sys.exit("ABORT: entita %s nemá Entity_Name." % row["id"])
        arr.append(row)
    arr.sort(key=lambda r: r["id"])
    print("  ATLAS_ENTITIES: %d entit (%d polí přeneseno z předchozího bake)"
          % (len(arr), carried))
    return arr


def resolve_entity_studies(entities, studies):
    """Přepíše entity[*]['studies'] z Airtable record IDs na Study_ID kódy.

    Kód, který v korpusu není, se zahodí a nahlásí -- do stránky se nikdy
    nesmí dostat odkaz na studii, která tam není."""
    sid_by_rec = {s["id"]: s["sid"] for s in studies}
    dropped = 0
    for e in entities:
        out = []
        for rec in e["studies"]:
            sid = sid_by_rec.get(rec)
            if sid:
                out.append(sid)
            else:
                dropped += 1
        e["studies"] = out
    if dropped:
        print("  (%d odkazů na studie mimo korpus zahozeno)" % dropped)
    return entities


def write_entities_json(entities):
    return write_json_verified(ENTITIES_JSON, entities)


def existing_gap_beginner_fields(h):
    """Beginner-register basis/hyp (added 2026-08-04 for the site-wide reading
    level switch) are hand-authored, not sourced from Airtable -- Airtable has
    no Evidence_Basis_Beginner/Hypothesis_Beginner columns (yet). A plain
    resync would silently wipe them, since gaps_js() below rebuilds ATLAS_GAPS
    from scratch. This reads whatever is CURRENTLY baked into index.html
    before the rewrite, keyed by Gap_ID, so a resync can carry them forward.
    Returns {} (not a crash) if ATLAS_GAPS is missing/malformed -- a sync that
    can't preserve beginner text should still be able to update the rest."""
    try:
        m = re.search(r"const ATLAS_GAPS = (\[.*?\]);", h, re.S)
        if not m:
            return {}
        arr = json.loads(m.group(1))
        return {
            row["id"]: {
                "basis_beginner": row.get("basis_beginner", ""),
                "hyp_beginner": row.get("hyp_beginner", ""),
            }
            for row in arr if row.get("basis_beginner") or row.get("hyp_beginner")
        }
    except Exception as e:
        print("  (could not read existing beginner-level gap text, continuing without it)", e)
        return {}


def gaps_js(existing_beginner=None):
    existing_beginner = existing_beginner or {}
    try:
        rows = api("Knowledge_Gaps")
    except Exception as e:
        print("  (Knowledge_Gaps not found, leaving ATLAS_GAPS untouched)", e)
        return None
    arr = []
    carried = 0
    for r in sorted(rows, key=lambda r: r["fields"].get("Gap_ID", "")):
        f = r["fields"]
        codes = re.findall(r"\bNCT[0-9]{8}\b|\b[A-Z]{2,}[0-9]{4}[A-Z]?\b", f.get("Supporting_Studies", "") or "")
        gid = g(f, "Gap_ID")
        # Prefer an Airtable-sourced beginner field if one is ever added there;
        # otherwise carry forward whatever is already baked into the page.
        prev = existing_beginner.get(gid, {})
        basis_beginner = g(f, "Evidence_Basis_Beginner", "") or prev.get("basis_beginner", "")
        hyp_beginner = g(f, "Hypothesis_Beginner", "") or prev.get("hyp_beginner", "")
        if basis_beginner or hyp_beginner:
            carried += 1
        row = {"id": gid, "type": g(f, "Type"), "title": g(f, "Title"),
               "basis": g(f, "Evidence_Basis"), "hyp": g(f, "Hypothesis"),
               "exp": g(f, "Proposed_Experiment"), "studies": codes, "conf": f.get("Confidence", 0)}
        if basis_beginner:
            row["basis_beginner"] = basis_beginner
        if hyp_beginner:
            row["hyp_beginner"] = hyp_beginner
        # 2026-09-23, revize karet proti literature. Ctyri pole, ktera drzi novou
        # strukturu karty. Volitelna zamerne: kdyz sloupec v Airtable neexistuje
        # nebo je prazdny, karta se vykresli jako driv, jen bez te sekce -- bake
        # kvuli tomu nesmi spadnout.
        #   URL_Slug         -> slug   ZAMEK ADRESY. Bez nej se slug odvozuje z
        #                       Title, takze prejmenovani karty zmeni /question/
        #                       URL (R5 rika, ze se menit nesmi). Vyplneno u H8 a
        #                       H9, jejichz nazvy tvrdily neco, co publikovane
        #                       lidske vysledky vyvratily.
        #   Evidence_Stands_At -> tier na jakem patre dukazu otazka stoji
        #   What_Changed     -> changed  co se zmenilo VE VNEJSI literature; jedine
        #                       pole karty, ktere smi mluvit mimo korpus Atlasu
        #   Still_Open       -> open_now co presne zbyva otevrene
        #   Revision_Log     -> revlog  (2026-09-29) historie uprav karty, radek po
        #                       radku "YYYY-MM-DD: ...". Drive to stalo uvnitr
        #                       Evidence_Basis jako CORRECTION/SCOPE/SOURCING a
        #                       rozbijelo vedecky text; externi auditor to precetl
        #                       jako osirelou vetu. Web ji ukazuje sbalenou pod kartou.
        for src, dst in (("URL_Slug", "slug"), ("Evidence_Stands_At", "tier"),
                         ("What_Changed", "changed"), ("Still_Open", "open_now"),
                         ("Revision_Log", "revlog")):
            v = g(f, src, "")
            if v:
                row[dst] = v
        arr.append(row)
    print("  ATLAS_GAPS: %d/%d records carrying forward Beginner-level text" % (carried, len(arr)))
    # Zapisujeme i gaps_baked.json, jinak se verejne /question/ stranky rozejdou
    # s kartami v aplikaci (viz komentar u GAPS_JSON). Neni to fatalni cesta:
    # kdyz zapis selze, bake pokracuje, ale build_pages.py postavi stranky ze
    # stareho souboru -- proto to hlasi nahlas.
    if write_json_verified(GAPS_JSON, arr):
        print("  atlas_data/gaps_baked.json zapsan (%d zaznamu)" % len(arr))
    else:
        print("  VAROVANI: gaps_baked.json se nepodarilo zapsat -- /question/ stranky "
              "se postavi ze stare kopie")
    return "const ATLAS_GAPS = " + json.dumps(arr, ensure_ascii=False) + ";"



def fetch_author_allowlist(studies):
    """Per-person allowlist studii pro medailonky, z tabulky Authors.

    Proc to existuje: build_author_index() kliuje autory retezcem
    "prijmeni + iniciala" primo z pole Studies.Authors. U zapadnich jmen to
    funguje, u cinskych a korejskych ne. Faze 0 (2026-09-10, disambiguace proti
    PubMedu) nasla 27 klicu ze 136, pod kterymi je dva a vice ruznych lidi, a
    tri hotove medailonky (Wang S, Jiang J, Wang R) kvuli tomu pripisovaly
    cloveku cizi praci -- napr. Shuyu Wang z Whiteheadu nesl papir Siming Wang
    z Changchunu.

    Airtable drzi v poli Bio_Studies rucne overeny seznam studii, ktere patri
    te JEDNE osobe, o niz medailonek je. Tady se to vynasi do bake cesty, aby
    obe renderovaci cesty (build_pages.py i V2) cetly tyz zdroj.

    Name_Status = "Vice lidi" nebo "Chyba v datech" s prazdnym Bio_Studies
    znamena "medailonek se stavet nesmi"; vynucuje to build_pages.py.
    """
    sid_by_rec = {s["id"]: s["sid"] for s in studies if s.get("id") and s.get("sid")}
    out = {}
    for r in api("Authors"):
        f = r["fields"]
        key = g(f, "Author")
        if not key:
            continue
        allow = sorted(x for x in (sid_by_rec.get(i) for i in (f.get("Bio_Studies") or [])) if x)
        rec = {"status": g(f, "Name_Status"), "full": g(f, "Full_Name"),
               "affiliation": g(f, "Affiliation"), "studies": allow}
        note = g(f, "Disambiguation")
        if note:
            rec["note"] = note
        # People_JSON: strojovy rozpad klice na jednotlive lidi. Diky nemu umi
        # hledani na /authors/ vyrobit samostatny zaznam pro kazdeho cloveka
        # misto jednoho slouceneho, ktery by tvrdil, ze tri studie pod
        # "Wang S" napsal jeden clovek. Nevalidni JSON je duvod to pole
        # PRESKOCIT, ne shodit bake -- hledani pak jen spadne zpet na jeden
        # zaznam, coz je stav pred 10. 9. 2026.
        raw = g(f, "People_JSON")
        if raw:
            try:
                ppl = json.loads(raw)
            except ValueError as e:
                print("  ! People_JSON u '%s' neni platny JSON (%s) -- preskakuji" % (key, e))
                ppl = None
            if isinstance(ppl, list) and len(ppl) > 1:
                clean = [q for q in ppl
                         if isinstance(q, dict) and q.get("name") and q.get("studies")]
                if len(clean) > 1:
                    rec["people"] = clean
        out[key] = rec
    return out


def write_json_verified(path, obj):
    """Atomický zápis baked JSONu + ověření délky. Tahle složka je
    OneDrive-synced a velké zápisy se tu opakovaně tiše ořízly."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    content = json.dumps(obj, ensure_ascii=False)
    expected = len(content.encode("utf-8"))
    for attempt in range(1, 6):
        tmp = path + ".tmp%d" % os.getpid()
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            with open(path, encoding="utf-8") as f:
                if len(f.read().encode("utf-8")) != expected:
                    raise RuntimeError("write verification failed")
            return True
        except Exception as e:
            print("  %s attempt %d/5 failed: %s"
                  % (os.path.basename(path), attempt, e))
            time.sleep(1)
    return False


def write_studies_json(studies):
    """Zapíše atlas_data/studies_baked.json, aby ostatní skripty
    (backfill_pmids.py, gap analýza, build_chunk_index) viděly totéž co stránka."""
    return write_json_verified(STUDIES_JSON, studies)


def main():
    if not TOKEN:
        sys.exit("Set AIRTABLE_TOKEN (read-only PAT scoped to this base).")
    h = open(HTML, encoding="utf-8").read()
    existing_beginner = existing_gap_beginner_fields(h)

    studies = fetch_studies()
    n_pmid = sum(1 for s in studies if s.get("pmid"))
    n_pmcid = sum(1 for s in studies if s.get("pmcid"))
    print("Airtable: %d studies (%d s PMID, %d s PMCID)" % (len(studies), n_pmid, n_pmcid))

    if not write_studies_json(studies):
        sys.exit("ABORT: nepodařilo se zapsat studies_baked.json -- nepokračuji na bake.")
    print("atlas_data/studies_baked.json zapsán")

    # Allowlist medailonku (2026-09-10). Neni to fatalni cesta: kdyz se
    # nepodari, bake pokracuje a build_pages.py spadne zpet na authorIndex --
    # tedy na stav pred fazi 0, ne na prazdno.
    try:
        allowlist = fetch_author_allowlist(studies)
    except Exception as e:
        print("  (Authors se nepodarilo nacist, author_allowlist.json nechavam byt)", e)
        allowlist = None
    if allowlist:
        if write_json_verified(AUTHORS_JSON, allowlist):
            n_amb = sum(1 for v in allowlist.values() if v.get("status") in ("Vice lidi", "Více lidí", "Chyba v datech"))
            print("atlas_data/author_allowlist.json zapsán (%d jmen, %d nejednoznačných)"
                  % (len(allowlist), n_amb))
        else:
            print("  VAROVÁNÍ: author_allowlist.json se nepodařilo zapsat")

    # 2026-09-07 (SEO P0 Ukol 3b): ATLAS_STUDIES se uz NEPISE do index.html --
    # homepage si ho tahá za běhu z atlas_data/studies_baked.json (zapsáno o pár
    # řádků výš, write_studies_json()), takže tenhle krok je od teď zbytečný a
    # byl by navíc rozbitý: regex níž cekal na "const ATLAS_STUDIES = [...]",
    # coz uz v index.html neni (je tam jen "let ATLAS_STUDIES = [];", stabilni
    # a nikdy neplneny odsud).
    try:
        entities = resolve_entity_studies(fetch_entities(), studies)
    except Exception as e:
        print("  (Entities se nepodařilo načíst, ATLAS_ENTITIES nechávám být)", e)
        entities = None
    if entities:
        if not write_json_verified(ENTITIES_JSON, entities):
            sys.exit("ABORT: nepodařilo se zapsat entities_baked.json.")
        ejs = "const ATLAS_ENTITIES = " + json.dumps(entities, ensure_ascii=False) + ";"
        h, ce = re.subn(
            r"const ATLAS_ENTITIES = \[.*?\];\n\n// ---------- authors index",
            lambda m: ejs + "\n\n// ---------- authors index",
            h, count=1, flags=re.S,
        )
        if not ce:
            sys.exit("ABORT: ATLAS_ENTITIES nenalezen v index.html (pattern mismatch) -- "
                     "index.html nechávám v původním stavu.")
        print("ATLAS_ENTITIES: updated (%d records)" % len(entities))

    gjs = gaps_js(existing_beginner)
    if gjs:
        h, c2 = re.subn(r"const ATLAS_GAPS = \[.*?\];", lambda m: gjs, h, count=1, flags=re.S)
        print("ATLAS_GAPS:", "updated" if c2 else "NOT FOUND")

    ts = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    h = re.sub(r'ATLAS_UPDATED = "[^"]*"', 'ATLAS_UPDATED = "' + ts + '"', h, count=1)

    try:
        from stamp_updated import refresh_counts
        h = refresh_counts(h)
    except Exception as e:
        print("  refresh_counts skipped: %s" % e)

    write_verified(HTML, h, expect_suffix="</html>")
    print("index.html rewritten and verified (%d bytes, last updated %s)."
          % (len(h.encode("utf-8")), ts))


if __name__ == "__main__":
    main()
