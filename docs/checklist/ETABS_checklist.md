---
title: "Model-Review Checklists (ETABS & SAP2000)"
description: "Per-program, per-jurisdiction structural FEA model-review checklists, generated from a single tagged source so shared content cannot drift."
status: "complete"
tags: [checklist, review, qa, etabs, sap2000, model-review]
category: [checklists]
related: [checklist/ETABS_checklist_is.md, checklist/ETABS_checklist_gb.md, checklist/ETABS_checklist_hk.md, checklist/SAP2000_checklist_gb.md, checklist/SAP2000_checklist_hk.md, checklist/checklist_es.md, model_review.md]
---

# Structural FEA Model Review Checklist (ETABS & SAP2000)

The model-review checklist is published as **per-program, per-jurisdiction
editions**, generated from a single tagged source so that shared content cannot
drift.

## 1. Editions

| Document | Program | Jurisdiction | Codes referenced |
|---|---|---|---|
| [`ETABS_checklist_is.md`](ETABS_checklist_is.md) | ETABS | India | IS 456:2000, IS 1893 (Part 1): 2016, IS 875 (Parts 1-5), IS 800:2007, IS 1786:2008, IS 13920:2016, IS 16700:2017 |
| [`ETABS_checklist_gb.md`](ETABS_checklist_gb.md) | ETABS | Mainland China | GB 50009-2012, GB 50010-2010 (2015), GB 50011-2010 (2016), GB 50017-2017, GB 50068-2018, GB 50007-2011, GB 50223-2008, GB 18306-2015, JGJ 3-2010, GB/T 1499.2-2018 |
| [`ETABS_checklist_hk.md`](ETABS_checklist_hk.md) | ETABS | Hong Kong | CoP for Structural Use of Concrete 2013, CoP for Structural Use of Steel 2011, CoP for Dead and Imposed Loads 2011, CoP on Wind Effects in Hong Kong 2019 |
| [`SAP2000_checklist_gb.md`](SAP2000_checklist_gb.md) | SAP2000 | Mainland China | as above (GB / JGJ) |
| [`SAP2000_checklist_hk.md`](SAP2000_checklist_hk.md) | SAP2000 | Hong Kong | as above (Hong Kong Codes of Practice) |

Every edition carries the same *Disclaimer and legal notices* section (see
below) and the same eight-phase workflow; only the code references and the
program-specific menu paths and tables differ.

A first **Spanish-language (Latin America)** draft exists at
[`checklist_es.md`](checklist_es.md) — the first localization artefact, not yet
in the generation pipeline; its header records the integration path.

## 2. Disclaimer and legal notices

> **Not a design authority.** This checklist is a quality-assurance aid. It is
> not a substitute for the applicable design code or for the judgement of a
> suitably qualified engineer. **The engineer using it retains full
> professional responsibility for the analysis and for the decisions taken on
> the basis of its results.**

> **Verify every reference.** Code clauses, tables and numerical limits quoted
> in the guidance notes are indicative only and may be revised or superseded.
> Confirm each reference against the current official edition of the relevant
> standard before relying on it.

> **Trademarks.** **ETABS®, SAP2000®, SAFE® and CSi® are registered trademarks of
> Computers and Structures, Inc. (CSI).** These documents are independent and
> are not affiliated with, authorised by, sponsored by or endorsed by CSI;
> CSI software and its documentation are copyrighted, so they cite or link to
> CSI material rather than reproducing manual text, tables or figures.

## 3. Source of truth

`ETABS_checklist_src.md` is the single source. Every checklist row carries three
trailing tags:

- **`Jurisdiction`** - `general`, `IS`, `GB` or `HK`.
- **`Program`** - `general`, `etabs` or `sap2000`.
- **`Language`** - `general` or `en` (`es` editions to follow once Spanish rows
  are added to the source).

A row is emitted into an edition when **each** of its tags is `general` or match
that edition's target. Where a provision differs, the source holds one row per
variant sharing the same `Ref`, so numbering stays aligned across editions.
Tables without a tag column (the phase summary and the key-resources summary)
pass through unchanged.

The system is now *program × jurisdiction × language* — the first two are the
**design-code axis** (`docs/milestones.md` §5.1), the third is the
**interface-language axis** (§5.2).  `checklist_es.md` is the first Spanish
artefact, currently hand-authored outside the pipeline; adding `es` source rows
will let `build.py` emit a generated Spanish edition.

## 4. Build

```bash
python docs/checklist/build.py          # regenerate the editions
python docs/checklist/build.py --check  # CI: fail if any edition is stale
```

Editing the generated `ETABS_checklist_*` / `SAP2000_checklist_*` files by hand
is a mistake - edit `ETABS_checklist_src.md` and rebuild. The QA tests in
`tests/test_etabs_checklist.py` enforce the regenerate-and-diff contract and the
per-jurisdiction and per-program isolation.
