#!/usr/bin/env python3
"""
map_studies_dump.py -- convert a raw Airtable MCP list_records_for_table result
(the {records:[{id, cellValuesByFieldId:{fldXXXX: value}}], metadata} shape) for
the Studies table into atlas_data/studies_baked.json, the flat key shape
bake_from_mcp.py expects (matching the field mapping sync_airtable.py uses).

Usage:
    python3 map_studies_dump.py <path-to-raw-mcp-result.json or .txt>

The raw file is whatever list_records_for_table returned -- either the direct
tool result (if small) saved to a file, or the auto-saved tool-results file the
MCP wrapper writes when a result is too large for context (>~600KB). Either way
it's the same JSON shape.
"""
import sys, os, json

MAP = {
    'fldnmqtOHZ0luHRiI': 'sid',
    'fld6QJ2apz6exanv3': 'title',
    'fld789JOK2CZfOFMF': 'authors',
    'fldr4Y3f7UBDjgf9m': 'year',
    'fldeaAeolBZJ3clDq': 'journal',
    'fldrA91CoCz55saM1': 'category',
    'fldVv6X2fO2isC57l': 'model',
    'fldGuPFKa9vjthWRW': 'finding',
    'fld4mOmLgEYFA4mYE': 'tier',
    'fldlsktpNFL3Dt5tj': 'pyramid',
    'fldgxdypgVYKM0l1e': 'peer',
    'fldpLul0CsatnyUuo': 'doi',
    # N12 (audit 2026-10-10): NCT cislo bylo ulozene v poli DOI, takze API
    # exportovalo registracni cislo jako DOI. Drz synchronne se
    # sync_airtable.py::fetch_studies -- jinak jedna cesta pole smaze.
    'fldTHKDT4I8dxpgYV': 'registry_id',
    # SEO_Title (2026-10-16): kratky titulek pro <title>. Drz synchronne se sync_airtable.py.
    'flddDbsCWfemGDMqu': 'seo_title',
    # A14 (audit 2026-10-10): stav kontroly extrahovanych AI_* poli.
    'fldeeSZYGcwgf59p8': 'extraction_review',
    'fld7BA8VlHdb4PeiM': 'extraction_reviewed_by',
    'fldJLD0FAgqKVp6tZ': 'abstract',
    # PMID/PMCID must stay in this map. sync_airtable.py (the AIRTABLE_TOKEN
    # path used by deploy.bat) has always emitted "pmid"/"pmcid", but this MCP
    # path silently omitted them until 2026-08-15 -- so every bake driven by the
    # scheduled daily check stripped all 291 PMIDs back out of ATLAS_STUDIES,
    # undoing the Fáze 6 backfill. Keep the two mappings in sync.
    'fldCP8agzjRmiw2Ra': 'pmid',
    'fldKm43Y9TLaMxVld': 'pmcid',
    # Stazena studie (2026-12-18). Drz synchronne se sync_airtable.py::fetch_studies.
    'fldMVVNKj1Np2oTQU': 'retracted_on',
    'fldlmgSHDjMDyekDE': 'retraction_notice',
    # Oprava / erratum (28. 12. 2026). Drz synchronne se sync_airtable.py.
    'fldZMqEbTfR9Khhnc': 'correction_on',
    'fldgqzEPkcCOEy08R': 'correction_notice',
    'fldDlRPeV8PbKxh7y': 'ai_intervention',
    'fldm6p7U6VWzSTcEY': 'ai_target',
    'fld9TFn1dlFKdEZD0': 'ai_species',
    'fldtDNasqhy7uT3dw': 'ai_effect',
    # Fix 2026-11-07: tato pole byla v sync_airtable.py::fetch_studies, ale ne tady,
    # takze kazdy bake pres MCP cestu je smazal u vsech studii (regimen, readout,
    # ai_dose, oliver_note...). Drz synchronne se sync_airtable.py.
    'fldhnBr39hgo1vJTW': 'ai_dose',
    'fldet5gS7PvtLEaF6': 'ai_samplesize',
    'fldyzOau2488dy6BU': 'ai_effectsize',
    'fldmDrV1vgJgJ2j9M': 'ai_limitations',
    'fldqaIu3bJOFdlgao': 'regimen',
    'fldgL4zNXTYfmQnoF': 'regimen_evidence',
    'fldLuUjgUd4Gom6T0': 'exposure',
    'fldK5woVNUc9b3gsZ': 'washout',          # checkbox -> bool
    'fldQKf3TjRtWIegqu': 'readout',          # multipleSelects -> list
    'fld7C7i2xXY4E4TvL': 'readout_evidence',
    'fldzPjjtzIwsAgpy2': 'oliver_note',
    'fld3eFqG8aiCcmvKZ': 'oliver_note_date',
    # 2026-12-01: proc je studie v Atlasu (kriteria IN1-IN5). Drz synchronne
    # se sync_airtable.py::fetch_studies, jinak je ta druha cesta smaze.
    'fldAfstpqUFvHj4PN': 'inclusion_criteria',   # multipleSelects -> list
    'fldkvNrfy7ROqD0dx': 'inclusion_rationale',
    'fldQ3nfk5vxCoxny9': 'inclusion_fit',        # singleSelect
    # Dynamic Evidence Coverage (27. 12. 2026) a jeji faze 2. Tahle sestice
    # byla v sync_airtable.py::fetch_studies od zacatku, ale TADY chybela --
    # presne ta chyba, kterou popisuje komentar u ai_dose vyse a trap c. 2
    # v sekci 10 AGENTS.md: kdyz jedna z obou mapovacich cest pole nezna,
    # bake pres ni je u vsech studii smaze. Konkretni nasledek: po baku pres
    # MCP cestu (denni kontrola) by klic dyn_controlled chybel vsem studiim,
    # build_coverage.py by se preskocil a web by dal servíroval starou matici
    # pokryti, aniz by to cokoli ohlasilo. Nalezeno pri kontrole 28. 12. 2026.
    'fldRiTzKriXcagkvU': 'dyn_controlled',       # multipleSelects -> list
    'fldNrrEZ4YemijGw8': 'dyn_observed',         # multipleSelects -> list
    'fld354VGDU1PCW8li': 'dyn_level',            # singleSelect
    'fldO4eycBmXqBX9NY': 'outputs_measured',     # multipleSelects -> list
    'fld48qCAkVhpecjNQ': 'time_resolution',      # singleSelect
    'fldfWD9ShxKHql8xV': 'observation_window',   # singleSelect
}

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "atlas_data", "studies_baked.json")


def unwrap(v):
    if isinstance(v, dict) and 'name' in v:
        return v['name']
    if isinstance(v, list):
        return ', '.join(unwrap(x) for x in v)
    return v if v is not None else ''


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python3 map_studies_dump.py <raw-mcp-result-file>")
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    records = d["records"]
    out = []
    for r in records:
        row = {"id": r["id"]}
        cv = r.get("cellValuesByFieldId", {})
        for fid, key in MAP.items():
            if key == 'washout':
                row[key] = bool(cv.get(fid))
            elif key in ('readout', 'inclusion_criteria', 'dyn_controlled',
                         'dyn_observed', 'outputs_measured'):
                row[key] = [x['name'] if isinstance(x, dict) else x for x in (cv.get(fid) or [])]
            else:
                row[key] = unwrap(cv.get(fid, ""))
        out.append(row)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    content = json.dumps(out, ensure_ascii=False)
    expected_len = len(content.encode("utf-8"))
    last_err = None
    for attempt in range(1, 6):
        tmp = OUT + ".tmp%d" % os.getpid()
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, OUT)
            with open(OUT, encoding="utf-8") as f:
                final = f.read()
            if len(final.encode("utf-8")) != expected_len:
                raise RuntimeError("write verification failed: expected %d bytes, found %d" % (
                    expected_len, len(final.encode("utf-8"))))
            last_err = None
            break
        except Exception as e:
            last_err = e
            print("  attempt %d/5 failed: %s" % (attempt, e))
    if last_err is not None:
        sys.exit("ABORT: %s write verification failed after retries: %s -- do not proceed to bake/deploy" % (OUT, last_err))
    print("wrote %d studies to %s (source total: %s)" % (
        len(out), OUT, d.get("metadata", {}).get("totalRecordCount")))


if __name__ == "__main__":
    main()
