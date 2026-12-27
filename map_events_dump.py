#!/usr/bin/env python3
"""
map_events_dump.py -- convert a raw Airtable MCP list_records_for_table result
(the {records:[{id, cellValuesByFieldId:{fldXXXX: value}}], metadata} shape) for
the Events table into atlas_data/events_baked.json, the flat key shape
bake_from_mcp.py expects for the ATLAS_EVENTS constant in index.html.

Usage:
    python3 map_events_dump.py <path-to-raw-mcp-result.json or .txt>

The raw file is whatever list_records_for_table returned for the Events table
(tbl142mcSZeCMay7o in base appt2U6ObDHUcRlrj) -- either the direct tool result
(if small) saved to a file, or the auto-saved tool-results file the MCP wrapper
writes when a result is too large for context. Either way it's the same JSON
shape. Fetch with no fieldIds filter (or all fields) so every column below is
present.
"""
import sys, os, json, datetime, re

# index.html colours each event row by parsing a "TIER 1|2|3" marker out of the
# free-text mTOR_Relevance field (see item() in renderEvents: /TIER\s*([123])/i).
# An event without that marker gets border-left:transparent and no wash -- it
# renders colourless, and nothing anywhere complains. That happened silently to
# 4 events before 2026-08-15. Since the marker lives in prose, every new event
# added by hand or by the daily check can reintroduce it, so this guard aborts
# the bake instead of shipping an invisible row. Fix by prefixing the Airtable
# mTOR_Relevance with "TIER n – ", per the legend rendered on the Events tab:
#   TIER 1  mTOR is a named subject of the programme, or the meeting's disease is mTOR
#   TIER 2  a major recurring theme alongside adjacent biology
#   TIER 3  relevance inferred from who attends, not what the programme says
TIER_RE = re.compile(r'TIER\s*([123])', re.I)

MAP = {
    'fld00aPAERi7S6vnq': 'name',
    'fld3PEpnlNAFut1WC': 'desc',
    'fld4AETssrVpT9L4O': 'mtor',
    'fldQ9D9XPnN6IhTXD': 'venue',
    'fldRh4PQTxRNcJYPB': 'series',
    'fldWWbAI9kOBm3YR7': 'country',
    'fldor5lmxHHkVnvvE': 'start',
    'fldrv79YdQ5wYi7CC': 'organizers',
    'fldtNurUE2HuyDjAD': 'city',
    'fldux5k83IcvZtAbn': 'speakers',
    'fldwiECQFBLe9Dqaf': 'url',
    'fldOlynNgRfTTgTwn': 'end',
}
AUTHORS_FIELD = 'fldKtmZPlTdpxiWYU'  # Linked_Authors, multipleRecordLinks

# Atlas_Topic (multipleSelects, 1. 12. 2026): témata pro filtr na /events/ a
# tematické stránky /events/<slug>/. Každá akce musí mít aspoň jedno, jinak by
# nová akce z čtvrtletní kontroly vypadla ze všech tematických stránek a nikdo
# by si toho nevšiml -- proto bake skončí chybou (stejně jako u TIER níže).
# Jména musí přesně odpovídat TOPICS v Atlas_v2/src/lib/eventTopics.ts.
TOPIC_FIELD = 'fldWEkV3MUdNRGYAG'
TOPICS = {
    'Autophagy, lysosomes & proteostasis',
    'Metabolism, mitochondria & nutrient sensing',
    'Ageing & lifespan',
    'Cancer & tumour metabolism',
    'Clinic: TSC, LAM & transplantation',
}

# Vstup pro studenty (27. 12. 2026, zadal Petr): pet poli Student_* v Airtable
# Events -> objekt "student" u akce. Web ho ukazuje jen u nadchazejicich akci
# (Atlas_v2/src/components/EventsList.astro). Nadchazejici akce bez Student_Access
# zastavi bake, jinak by nova akce tise zustala bez poznamky; kdyz poradatel nic
# nezverejnil, patri tam "Not announced yet".
STUDENT_FIELDS = {
    'fldKckSt27QfHrwiL': 'access',
    'fldv4ewqfzM0lAizH': 'summary',
    'fldCT0ixzPjRLFK6y': 'detail',
    'fld13Pphq0cfsNnNQ': 'url',
    'fldKZhGflL8xx2pNC': 'checked',
}
# Stejne hodnoty zna STUDENT_ACCESS v Atlas_v2/src/lib/studentAccess.ts.
STUDENT_ACCESS = {
    'Yes, high school included',
    'Yes',
    'Graduate level only',
    'Registration closed',
    'Not announced yet',
}

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "atlas_data", "events_baked.json")

MONTHS = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def unwrap(v):
    """singleSelect -> plain name string; other scalars pass through."""
    if isinstance(v, dict) and 'name' in v:
        return v['name']
    if isinstance(v, list):
        return ', '.join(unwrap(x) for x in v)
    return v if v is not None else ''


def unwrap_authors(v):
    """multipleRecordLinks -> list of linked record display names."""
    if not v:
        return []
    if isinstance(v, list):
        out = []
        for x in v:
            if isinstance(x, dict) and 'name' in x:
                out.append(x['name'])
            elif isinstance(x, str):
                out.append(x)
        return out
    return []


def fmt_date_range(start, end):
    """Build a human 'dates' string like existing entries, e.g.
    '24–27 Jun 2026', '2–3 Dec 2026', '25 Aug – 4 Sep 2026',
    '12 Dec 2026 – 3 Jan 2027'. Falls back to '' if dates unparseable."""
    def parse(d):
        try:
            return datetime.date.fromisoformat(d)
        except (TypeError, ValueError):
            return None

    s, e = parse(start), parse(end)
    if not s:
        return ''
    if not e or e == s:
        return "%d %s %d" % (s.day, MONTHS[s.month], s.year)
    if s.year == e.year and s.month == e.month:
        return "%d–%d %s %d" % (s.day, e.day, MONTHS[s.month], s.year)
    if s.year == e.year:
        return "%d %s – %d %s %d" % (s.day, MONTHS[s.month], e.day, MONTHS[e.month], s.year)
    return "%d %s %d – %d %s %d" % (s.day, MONTHS[s.month], s.year, e.day, MONTHS[e.month], e.year)


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python3 map_events_dump.py <raw-mcp-result-file>")
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    records = d["records"]
    out = []
    for r in records:
        cv = r.get("cellValuesByFieldId", {})
        row = {}
        for fid, key in MAP.items():
            row[key] = unwrap(cv.get(fid, ""))
        row["authors"] = unwrap_authors(cv.get(AUTHORS_FIELD))
        row["topics"] = unwrap_authors(cv.get(TOPIC_FIELD))  # list of choice names
        row["dates"] = fmt_date_range(row.get("start"), row.get("end"))
        # key order matches the hand-authored entries already in index.html
        ordered = {k: row[k] for k in
                   ["name", "series", "start", "end", "dates", "city", "country",
                    "venue", "url", "desc", "mtor", "organizers", "speakers", "authors", "topics"]}
        student = {k: unwrap(cv.get(fid)) for fid, k in STUDENT_FIELDS.items()}
        student = {k: v for k, v in student.items() if v}
        if student:
            ordered["student"] = student
        out.append(ordered)
    # stable, chronological-ish order: by start date (blank dates sort last)
    out.sort(key=lambda e: e["start"] or "9999-99-99")

    untiered = [e for e in out if not TIER_RE.search(e.get("mtor") or "")]
    if untiered:
        print("ABORT: %d event(s) have no 'TIER 1|2|3' marker in mTOR_Relevance."
              % len(untiered))
        print("These would render as colourless rows on the Events tab "
              "(no left border, no wash).")
        for e in untiered:
            print("  - %s  [%s]" % (e["name"], e.get("start") or "no start date"))
        print("Fix: prefix the Airtable mTOR_Relevance with 'TIER n – ' "
              "(1 = mTOR named in the programme; 2 = major recurring theme; "
              "3 = inferred from who attends). Then re-run this script.")
        sys.exit("events_baked.json NOT written -- do not proceed to bake/deploy")

    no_topic = [e for e in out if not e.get("topics")]
    bad_topic = [(e["name"], t) for e in out for t in e.get("topics") or [] if t not in TOPICS]
    if no_topic or bad_topic:
        if no_topic:
            print("ABORT: %d event(s) have no Atlas_Topic." % len(no_topic))
            for e in no_topic:
                print("  - %s  [%s]" % (e["name"], e.get("start") or "no start date"))
        for name, t in bad_topic:
            print("ABORT: unknown Atlas_Topic %r on %s" % (t, name))
        print("Fix: set Atlas_Topic in Airtable (Events) to one or more of: "
              + "; ".join(sorted(TOPICS)) + ". A new choice also needs an entry in "
              "Atlas_v2/src/lib/eventTopics.ts and in TOPICS here.")
        sys.exit("events_baked.json NOT written -- do not proceed to bake/deploy")

    today = datetime.date.today().isoformat()
    bad_student = []
    for e in out:
        access = e.get("student", {}).get("access")
        upcoming = (e.get("end") or e.get("start") or "") >= today
        if (access or upcoming) and access not in STUDENT_ACCESS:
            bad_student.append((e["name"], access))
    if bad_student:
        for name, access in bad_student:
            print("ABORT: Student_Access is %r on %s" % (access, name))
        print("Fix: set Student_Access in Airtable (Events) to one of: "
              + "; ".join(sorted(STUDENT_ACCESS))
              + ". Use 'Not announced yet' when the organiser has published nothing.")
        sys.exit("events_baked.json NOT written -- do not proceed to bake/deploy")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False)
    print("wrote %d events to %s (source total: %s)" % (
        len(out), OUT, d.get("metadata", {}).get("totalRecordCount")))


if __name__ == "__main__":
    main()
