# Oliver's mTOR Atlas -- data exports

Machine-readable exports of the curated corpus behind
[Oliver's mTOR Atlas](https://mtor-atlas.org/), generated from the same source data as
the live site. Regenerated on every deploy by
`tools/seo/build_data_exports.py` -- if you're reading this from a
downloaded copy, check https://mtor-atlas.org/data/ for the current version.

## Files

- **studies.csv / studies.json** -- 547 hand-curated
  records on the mTOR signaling pathway (primary studies, reviews, preprints and registered trials). Each row: Atlas ID
  (`sid`), `evidence_code` and `evidence_label` (the displayed study
  type: S synthesis of human data, H human study, A animal model, M
  molecular/in vitro, R narrative review, PP preprint, RT registered
  trial -- the code names the KIND of study, not its quality), title,
  authors, year, journal, `legacy_tier` (the letter stored until September 2026, kept
  only for backward compatibility; it does NOT match the displayed codes:
  B = H, C = A, D = M or R, A = S -- use `evidence_code`), `pyramid`.
  Then study category and model system, DOI/PMID/PMCID, the
  curated one-line finding, the PubMed abstract, and (where extracted)
  AI-assisted deep-extraction fields: intervention, target, species,
  effect, dose, sample size, effect size, and limitations. `atlas_url`
  links back to the full record page.
- **relations.csv / relations.json** -- 143 signed pathway
  links (source, effect, target) with mechanism, boundary conditions,
  supporting and conflicting study IDs (`sid`, semicolon-separated),
  `source_id` / `target_id` (the entity `id` from entities.csv),
  evidence grades, `curation_status` and `review_status`. A
  `review_status` of `unreviewed` means no named curator has signed the
  link off yet.
- **entities.csv / entities.json** -- 179 pathway
  entities (genes/proteins, complexes, drugs, interventions, biological
  processes, diseases, outcomes, organelles, nutrients/metabolites,
  conditions) referenced across the corpus, with a technical and a
  plain-language description, synonyms, how many studies link to each,
  a stable `id` (the same identifier the Atlas API uses), `has_page`
  and `atlas_url`. An entity has its own page when at least
  3 studies link to it or when it is a node of the
  pathway map; the other entities are catalogue entries only, with
  `has_page` false and an empty `atlas_url`.

## Data dictionary (studies)

| Column | Meaning |
|---|---|
| `sid` | Atlas study ID, stable key (joins to `supporting_studies` / `conflicting_studies` in relations) |
| `evidence_code`, `evidence_label` | Displayed study type (S, H, A, M, R, PP, RT); design, not quality |
| `legacy_tier` | Letter stored until September 2026 (plus Preprint, Registered trial); superseded by `evidence_code` |
| `pyramid` | Finer study-design label; splits narrative reviews out of M |
| `category`, `model` | Curated topic and model system |
| `peer_reviewed` | Peer-review flag of the source record |
| `finding` | Curated one-line finding |
| `abstract` | PubMed abstract |
| `ai_*` | AI-assisted extraction fields (may be empty; not independently verified) |
| `atlas_url` | Record page on the Atlas |

`snapshot.json` (next to the data files) records the dataset version, the
export date, record counts, the evidence-code distribution and the sha256 of
every file, so a result computed from these files can be tied to one snapshot.

## License & citation

CC BY 4.0 -- free to use, share and adapt, including commercially, with
attribution. Cite as:

Barton, O. (2026). *Oliver's mTOR Atlas* [Data set]. Zenodo.
https://doi.org/10.5281/zenodo.22059963

Full details: https://mtor-atlas.org/data/ and https://mtor-atlas.org/CITATION.cff.

## Caveats

- The code is a study-DESIGN classification, not a quality grade
  (a well-run animal study, A, is not "worse" than a poorly-run human
  one, H, on every axis -- the code just says what kind of evidence it
  is). This is why the displayed codes stopped being the letters A-D in
  September 2026: a lettered ladder reads as a school grade however it
  is captioned.
- "Record last updated" dates on individual study pages (not included
  in this export) are approximate for older records -- see
  https://mtor-atlas.org/study/ pages for the caveat, or the site's changelog files.
- This is a living dataset; corpus size and content change as new
  studies are curated. The formally versioned, permanently citable
  snapshot is the Zenodo archive (DOI above), not this export.
