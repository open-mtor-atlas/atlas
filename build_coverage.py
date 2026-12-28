# -*- coding: utf-8 -*-
"""
build_coverage.py -- Dynamic Evidence Coverage (27. 12. 2026)

Spocita z korpusu matici pokryti dynamiky mTOR a zapise ji do
atlas_data/coverage_baked.json. Nic nevyrabi rucne: cely obsah vznika ze
ctyr poli v Airtable (Dynamic_Dimensions_Controlled, _Observed,
Dynamic_Dimension_Level, Outputs_Measured), ktera do studies_baked.json
peče sync_airtable.py.

PROC TO EXISTUJE
Atlas uz nese tri casove osy: Signal_Readout (jak studie cte signal v
case), Temporal_Evidence na hranach a Regimen/Time_Dependence (jak se
davkovalo). Zadna z nich ale neodlisuje "nekdo tu vlastnost videl" od
"nekdo ji nastavil a porovnal varianty". Prave na tomhle rozdilu stoji
frontier otazka F1: neptá se, jestli nekdo dynamiku pozoroval, ale
jestli ji nekdo ovladal pri zachovanem integralu a precetl dva vystupy
zaroven. Matice Controlled x Level a prazdne bunky v ni jsou odpoved,
kterou lze prepocitat, ne tvrzeni napsane rukou.

STRUKTURA VYSTUPU se nesmi rozejit s src/lib/data.ts (typ Coverage) a se
zalozkou "Evidence coverage" na /about/research-focus/.
"""
import io, json, os, sys
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "atlas_data")
SRC = os.path.join(DATA, "studies_baked.json")
OUT = os.path.join(DATA, "coverage_baked.json")

# Poradi je zamerne: amplituda je nejsnazsi k zmereni, lokalizace nejtezsi.
DIMENSIONS = ["Amplitude", "Duration", "Frequency", "Phase", "Localisation"]
LEVELS = ["mTORC1", "mTORC2", "Upstream input", "Downstream output"]

# Kuratorska tabulka: kterou frontier otazku ktera prazdna bunka blokuje.
# Zapsana rucne proto, ze je to cteni otazek, ne vlastnost dat -- stejne
# jako method_changes v build_pages.py. Bunka, ktera tu neni, se zobrazi
# jako prazdna bez otazky.
BLOCKS = {
    ("Duration", "mTORC1"): "F1",
    ("Frequency", "mTORC1"): "F1",
    ("Localisation", "mTORC1"): "F3",
    ("Phase", "mTORC1"): "F4",
    ("Amplitude", "mTORC1"): "F6",
    ("Duration", "mTORC2"): "F7",
}

# Rozhodujici experiment podle F1: stejna celkova aktivita mTORC1 dodana
# jako jeden dlouhy nebo nekolik kratkych pulzu, s autofagii a
# cap-dependent translaci ctenymi vedle sebe.
DECISIVE_DIMS = {"Duration", "Frequency"}
DECISIVE_LEVEL = "mTORC1"
DECISIVE_OUTPUTS = {"Autophagy", "Cap-dependent translation"}


def load():
    if not os.path.exists(SRC):
        sys.exit("build_coverage: chybi %s -- spust nejdriv sync_airtable.py" % SRC)
    with io.open(SRC, encoding="utf-8") as fh:
        return json.load(fh)


# Tri stavy, ne dva (oprava 28. 12. 2026). Prazdno a "Not stated" NEJSOU
# totez a slit je dohromady bylo nefer: prazdno znamena "kurator tu praci
# jeste necetl", kdezto "Not stated" znamena "cetl jsem Methods a cislo tam
# neni". Prvni verze je scitala a vychazelo z toho, ze sedmnact praci neco
# zamlcelo -- pritom patnact z nich nikdo neotevrel. Tvrzeni o oboru
# postavene na takovem souctu by bylo nefer vuci jmenovanym autorum.
def _stated(v):
    """Studie to cislo uvadi."""
    return bool(v) and v not in ("Not stated", "Not time-resolved")


def _checked(s):
    """Nekdo uz u teto studie Methods na tohle otevrel: aspon jedno z poli
    nese hodnotu, treba i prizname "Not stated"."""
    return bool((s.get("time_resolution") or "").strip()
                or (s.get("observation_window") or "").strip())


def card(s):
    return OrderedDict([
        ("sid", s["sid"]),
        ("year", s.get("year")),
        ("tier", s.get("tier")),
        ("model", s.get("model") or ""),
        # G3, provenience: hodnota opřená o nezkontrolovanou AI extrakci se
        # do pokryti nepocita, jen se ukaze jako kandidat. Rozhoduje
        # Extraction_Review, ne duvera v text.
        ("reviewed", (s.get("extraction_review") or "").strip().lower()
                     in ("reviewed", "prošlo", "proslo", "opraveno po review")),
    ])


def build():
    studies = load()

    # Pojistka proti nesynchronizovanym datum: klic dyn_controlled zapisuje
    # sync_airtable.py u KAZDE studie, i kdyz je prazdny. Kdyz chybi uplne,
    # je kopie starsi nez tahle vrstva a matice by tise vysla prazdna.
    # Dva ruzne pripady, zamerne rozlisene:
    #  - klic nema ZADNA studie -> bake s novym mapovanim vubec neprobehl
    #    (typicky deploy bez AIRTABLE_TOKEN, kdy se obnova z Airtable jen
    #    preskoci s radkem v logu). Tady se nic neprepisuje a deploy se
    #    nezabiji; web ponese starou matici, stejne jako ostatni baked data.
    #  - klic nema jen CAST studii -> to uz je rozpor v mapovani a tise
    #    prazdna matice by tvrdila, ze nikdo nic nemeril. Takovy beh se
    #    zastavi.
    missing = [s["sid"] for s in studies if "dyn_controlled" not in s]
    # time_resolution / observation_window pribyly pozdeji nez zbytek vrstvy.
    # Kdyz je bake jeste nezna, instrument cast se spocita jako prazdna, coz je
    # pravda ("nic neni uvedeno"), ne chyba -- proto tu neni dalsi abort.
    if missing and len(missing) == len(studies):
        print("coverage: PRESKOCENO -- zadna studie nema klice coverage, bake "
              "z Airtable zrejme neprobehl. " + ("Stavajici coverage_baked.json "
              "zustava beze zmeny." if os.path.exists(OUT) else "Soubor se zatim nevytvari."))
        return
    if missing:
        sys.exit("build_coverage: %d z %d studii nema klic dyn_controlled (napr. %s). "
                 "To je rozpor v mapovani, ne stara data -- srovnej sync_airtable.py "
                 "a map_studies_dump.py." % (len(missing), len(studies), ", ".join(missing[:3])))

    tagged = [s for s in studies
              if s.get("dyn_controlled") or s.get("dyn_observed") or s.get("outputs_measured")]

    # G4, uroven: zaznam bez Dynamic_Dimension_Level do matice nepatri.
    # Bez nej by studie, ktera ovlada delku inzulinoveho pulzu, vyplnila
    # bunku mTORC1, kterou nevyplnuje.
    no_level = sorted(s["sid"] for s in tagged
                      if (s.get("dyn_controlled") or s.get("dyn_observed"))
                      and not (s.get("dyn_level") or "").strip())

    matrix = []
    for dim in DIMENSIONS:
        cells = OrderedDict()
        for lvl in LEVELS:
            ctrl, obs = [], []
            for s in tagged:
                if (s.get("dyn_level") or "") != lvl:
                    continue
                if dim in (s.get("dyn_controlled") or []):
                    ctrl.append(card(s))
                elif dim in (s.get("dyn_observed") or []):
                    obs.append(card(s))
            ctrl.sort(key=lambda c: (-(c["year"] or 0), c["sid"]))
            obs.sort(key=lambda c: (-(c["year"] or 0), c["sid"]))
            cells[lvl] = OrderedDict([("controlled", ctrl), ("observed", obs)])
        matrix.append(OrderedDict([("dimension", dim), ("cells", cells)]))

    empty = []
    for dim in DIMENSIONS:
        for lvl in LEVELS:
            row = next(r for r in matrix if r["dimension"] == dim)
            if not row["cells"][lvl]["controlled"]:
                empty.append(OrderedDict([
                    ("dimension", dim), ("level", lvl), ("state", "controlled"),
                    ("question", BLOCKS.get((dim, lvl))),
                    # Pozorovano, ale neovladano: tohle je ten uzitecny
                    # rozdil. Prazdna bunka s pozorovanimi vedle sebe je
                    # proveditelny experiment, prazdna bez nich je obor,
                    # ktery tam jeste nedosahl.
                    ("observed_here", [c["sid"] for c in row["cells"][lvl]["observed"]]),
                ]))

    # Vystupni parovani: studie, ktera merila dva a vic vystupu zaroven.
    coupling = []
    for s in sorted(tagged, key=lambda s: (-(s.get("year") or 0), s["sid"])):
        outs = s.get("outputs_measured") or []
        if len(outs) < 2:
            continue
        c = card(s)
        c["outputs"] = sorted(outs)
        c["level"] = s.get("dyn_level") or ""
        c["controlled"] = sorted(s.get("dyn_controlled") or [])
        coupling.append(c)

    # Rozhodujici experiment podle F1 -- hledany, ne tvrzeny.
    found = [c for c in coupling
             if c["level"] == DECISIVE_LEVEL
             and DECISIVE_DIMS.intersection(c["controlled"])
             and DECISIVE_OUTPUTS.issubset(set(c["outputs"]))]
    # Nejblizsi sousedi: splnuji dve ze tri podminek.
    def score(s):
        n = 0
        if (s.get("dyn_level") or "") == DECISIVE_LEVEL:
            n += 1
        if DECISIVE_DIMS.intersection(s.get("dyn_controlled") or []):
            n += 1
        if len(DECISIVE_OUTPUTS.intersection(s.get("outputs_measured") or [])) >= 1:
            n += 1
        return n
    nearest = sorted((s for s in tagged if score(s) >= 2),
                     key=lambda s: (-score(s), -(s.get("year") or 0), s["sid"]))

    checked = [s for s in tagged if _checked(s)]
    out_instrument_both = [s for s in checked
                           if _stated(s.get("time_resolution")) and _stated(s.get("observation_window"))]

    out = OrderedDict([
        ("dimensions", DIMENSIONS),
        ("levels", LEVELS),
        ("matrix", matrix),
        ("empty_cells", empty),
        ("output_coupling", coupling),
        ("decisive", OrderedDict([
            ("found", [c["sid"] for c in found]),
            ("nearest", [OrderedDict([("sid", s["sid"]), ("score", score(s)),
                                      ("level", s.get("dyn_level") or ""),
                                      ("controlled", sorted(s.get("dyn_controlled") or [])),
                                      ("outputs", sorted(s.get("outputs_measured") or []))])
                         for s in nearest[:6]]),
        ])),
        # Pristroj (27. 12. 2026, faze 2): jak jemne studie vzorkuje a jak
        # dlouho sleduje. Zamer byl nakreslit z toho rozptyl rozliseni x okno a
        # ukazat prazdny roh "jemne pres dlouhe okno", kde by F1 experiment
        # sedel. Data to zatim neunesou: vetsina praci interval snimani nebo
        # delku zaznamu vubec neuvadi. Proto se tu nedrzi jen dvojice, ale i
        # pocty toho, co je uvedeno -- ten pomer je sam o sobe nalez a stranka
        # ho rika vetou misto grafu, dokud dvojic nebude dost.
        ("instrument", OrderedDict([
            # Jmenovatel je "checked", ne cely korpus: jen u techto praci
            # nekdo Methods opravdu otevrel, takze jen o nich se da rict,
            # jestli to cislo uvadeji.
            ("checked", sorted(s["sid"] for s in checked)),
            ("unchecked", sorted(s["sid"] for s in tagged if not _checked(s))),
            ("pairs", [OrderedDict([("sid", s["sid"]),
                                    ("resolution", s.get("time_resolution")),
                                    ("window", s.get("observation_window"))])
                       for s in sorted(checked, key=lambda s: s["sid"])
                       if _stated(s.get("time_resolution")) and _stated(s.get("observation_window"))]),
            # Dve osy zvlast. Tohle je ten rozdil, ktery se pri scitani pres
            # cely korpus ztratil: interval snimani se uvadi obvykle,
            # celkova delka zaznamu skoro nikdy. Mapu pristroje tedy blokuje
            # chybejici svisla osa, ne nedbalost autoru.
            ("resolution_stated", sorted(s["sid"] for s in checked
                                         if _stated(s.get("time_resolution")))),
            ("resolution_absent", sorted(s["sid"] for s in checked
                                         if not _stated(s.get("time_resolution")))),
            ("window_stated", sorted(s["sid"] for s in checked
                                     if _stated(s.get("observation_window")))),
            ("window_absent", sorted(s["sid"] for s in checked
                                     if not _stated(s.get("observation_window")))),
        ])),
        ("counts", OrderedDict([
            ("corpus", len(studies)),
            ("tagged", len(tagged)),
            ("controlled_studies", len([s for s in tagged if s.get("dyn_controlled")])),
            ("reviewed", len([s for s in tagged if card(s)["reviewed"]])),
            ("unreviewed", len([s for s in tagged if not card(s)["reviewed"]])),
            ("empty_controlled_cells", len(empty)),
            ("instrument_checked", len(checked)),
            ("instrument_both", len(out_instrument_both)),
            ("cells_total", len(DIMENSIONS) * len(LEVELS)),
        ])),
        ("without_level", no_level),
    ])

    with io.open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print("coverage: %d otagovanych studii, %d s ovladanou dimenzi, "
          "%d/%d prazdnych Controlled bunek, rozhodujici experiment: %s"
          % (out["counts"]["tagged"], out["counts"]["controlled_studies"],
             len(empty), out["counts"]["cells_total"],
             ", ".join(out["decisive"]["found"]) or "nenalezen"))
    if no_level:
        print("  POZOR: bez Dynamic_Dimension_Level, mimo matici: %s" % ", ".join(no_level))


if __name__ == "__main__":
    build()
