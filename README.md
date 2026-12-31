# Oliver's mTOR Atlas

The mTOR pathway, mapped by what the evidence can actually carry: 550+ hand-picked studies, each labelled by the kind of study behind it. Every claim carries its source, the conditions it was measured under, and the point where it stops holding. Studies trace back to their primary source and are linked to genes, diseases and interventions, with a layer of open questions naming what the evidence does not yet resolve.

**Live site:** https://mtor-atlas.org

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.22059963.svg)](https://doi.org/10.5281/zenodo.22059963)
[![open-mtor-atlas/atlas MCP server](https://glama.ai/mcp/servers/open-mtor-atlas/atlas/badges/score.svg)](https://glama.ai/mcp/servers/open-mtor-atlas/atlas)

## What's inside

- 550+ hand-curated records on the mTOR signaling pathway (mTORC1/mTORC2, autophagy, rapamycin and related interventions): mostly primary studies, plus reviews, preprints and registered trials. Each is labelled by the kind of study behind it and linked back to its DOI, PubMed or trial-registry record. The exact current count is in [`meta.json`](https://mtor-atlas.org/api/v1/meta.json).
- A knowledge-graph view connecting genes, diseases, and interventions.
- An "open questions" layer - evidence gaps identified across the corpus, each paired with a proposed testable experiment.
- [Common questions](https://mtor-atlas.org/answers/) about the pathway, answered with links back to the source studies.

## Findings you can check in the data

Counts are from the export of 31 December 2026 (586 records, 145 pathway links). They describe this hand-picked corpus, not the whole mTOR literature.

- **About one record in ten is human evidence.** 60 human studies and 3 syntheses of human data, 63 of 586. The rest is mostly animal and molecular work. See the [evidence audit](https://mtor-atlas.org/evidence/audit/).
- **18 of 145 pathway links have a human study among their supporting papers, and 37 rest on a single supporting paper.** The [audit](https://mtor-atlas.org/evidence/audit/) recomputes both numbers on every build.
- **Rapamycin extends lifespan in mice; a human longevity benefit has not been shown.** In registry data on kidney transplant recipients, at immunosuppressive doses, there was no meaningful survival advantage. See [rapamycin and longevity](https://mtor-atlas.org/relation/RAPA-LONGEVITY/).
- **In the lung disease LAM, sirolimus held lung function steady while patients took it.** In the 12-month randomised trial the decline resumed after they stopped. See [rapamycin and LAM](https://mtor-atlas.org/relation/RAPA-LAM/).
- **Studies disagree on what reactive oxygen species do to mTORC1.** One cell-line study reports activation, another reports repression through ATM and TSC2. See [ROS and mTORC1](https://mtor-atlas.org/relation/ROS-MTORC1/).

Most links still await a second reader: 144 of 145 are marked `unreviewed` in `relations.csv`.

## Evidence grading

Studies are hand-selected from PubMed / Europe PMC and labelled by **study design**, not by quality, importance, or citation count:

- **S** - synthesis of human data (systematic review / meta-analysis)
- **H** - human study (clinical trial or observational)
- **A** - animal model
- **M** - molecular / in-vitro (mechanistic)
- **R** - review (secondary literature, not a new result)
- **PP** - preprint, not peer-reviewed
- **RT** - registered trial, no results yet

Until September 2026 the codes were the letters A-D. They were renamed because a lettered ladder reads as a quality grade, which it never was, and because the old bottom tier merged primary mechanistic work with narrative reviews - two different kinds of claim. The change was prompted by an external critique from a researcher in the field; the underlying data was not re-graded, only the labels shown to readers.

A mechanistic paper is not "worse" than a trial. The code says what kind of claim a study can support, not how good it is.

## About this project

Built and maintained independently by Oliver, a high-school student, together with his father Petr. Not affiliated with any lab, company, or institution. Feedback on the evidence grading, missing studies, or anything that looks wrong is very welcome - please open an issue. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Programmatic access

- **JSON API** (read-only, no key): https://mtor-atlas.org/api/ - studies with evidence codes, entities, signed pathway relations with supporting and conflicting studies, open questions. OpenAPI 3.1: https://mtor-atlas.org/api/openapi.json
- **MCP server** for AI assistants: source and install instructions in [`mcp/`](mcp/).

## Live data and archived releases

| | What it is | Where |
|---|---|---|
| **Live data** | Changes with every deploy | [CSV and JSON exports](https://mtor-atlas.org/data/), [JSON API](https://mtor-atlas.org/api/), `data/exports/` in this repo |
| **Archived release** | Fixed and citable. Latest: v2.1.0 (6 December 2026, 540 studies) | [10.5281/zenodo.24892282](https://doi.org/10.5281/zenodo.24892282) |

[`snapshot.json`](https://mtor-atlas.org/data/exports/snapshot.json) records the export date, the counts and a checksum for every live file. Changes to the grading method are listed at https://mtor-atlas.org/changelog/.

Copies on other sites, such as Hugging Face, are snapshots and can be older than the live data.

## Citing this dataset

- **All versions:** https://doi.org/10.5281/zenodo.22059963
- **A specific release:** use that release's own DOI, for example v2.1.0 above.
- **Live data:** cite the all-versions DOI and add the export date from `snapshot.json`.
- **Research Resource Identifier:** RRID:SCR_028924

A single page with all identifiers, registrations (bio.tools, FAIRsharing, SciCrunch, GitHub, ORCID) and a ready-to-use citation is at https://mtor-atlas.org/data/.

## License

This repository is dual-licensed, because it contains two different kinds of thing:

- **Curated content and data** - the study records, evidence grades, curated prose, gap hypotheses, and everything under `atlas_data/` and the generated pages - are licensed under **CC BY 4.0** (see [LICENSE](LICENSE)): https://creativecommons.org/licenses/by/4.0/
- **Source code** - the Python generators, validation and verification scripts, and site JavaScript - is licensed under the **MIT License** (see [LICENSE-CODE](LICENSE-CODE)).

If you reuse the data, attribute it. If you reuse the code, MIT terms apply.
