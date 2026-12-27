---
name: writing-functional-iter-workflow
description: Domain-specific analysis and contract-locked deliverable generation workflow.
---

# Editorial Context Direct Judge — Contextual AI-Feature Triage for Manuscripts

## Purpose and Scope

This skill performs contextual editorial judgment on research manuscripts that contain yellow-highlighted candidate anchors, tables, and native Word comments. A deterministic pre-pass locates surface patterns that resemble AI-style writing; this skill decides whether each located candidate is a genuine editing defect or legitimate academic prose that must be protected.

The operating constraint is **judge only, never rewrite**. The skill must separate "a form trigger fired" from "the text should be edited". Formal patterns such as ordinal numbering, comparative phrasing, or emphasis words do not automatically constitute a defect.

Inputs live under `/input` (`case.json`, `task.md`, and manuscript material files). All deliverables must be written under `/app/output`, including `/app/output/result.json`.

## Decision Criteria

**Verdict `应修改` (edit required)** applies to: vague grand openings, stacked redundant connectives, unsupported embellishment or hype packaging, and claims that overreach from observational evidence into absolute management or clinical prescriptions. When marking an item for edit, the handling direction must name the exact object to clean and the core fact that must not be lost.

**Verdict `应保留` (retain)** applies to academic expressions that carry formal definitions, method or mechanism step ordering (including ordinals merged within a paragraph), null statistical results (for example, no significant difference observed), negative qualifiers, study limitations, ethics statements, and clinical applicability boundaries. A surface-form trigger never by itself implies an edit.

Every candidate receives a strictly binary verdict. Hedging or middle-ground phrasing is forbidden.

## Workflow

### Step 1 — Generate the initial complete `result.json` (run first, exactly once)

Run the package's main producing command so that a complete, contract-conforming `/app/output/result.json` and its companion deliverables are written directly into `/app/output`:

```bash
python3 -B /skills/weekly-skill/scripts/invoke_pipe.py --case /input/case.json --input /input --work /app/work --output /app/output
```

This pure-standard-library pass parses the `.docx` yellow highlights, tables, and native comments (compatible with both the Harbor `case.json` layout and the Wenyon `input.json` layout), merges multiple ordinal highlights inside one paragraph into a single candidate according to `candidate_groups`, emits `/app/output/candidate-inventory.csv`, and writes `/app/work/editorial_brief.md` (<= 6.5 KB) embedding the verbatim `output_contract` together with the full candidate list.

Do not read the skill's Python sources, do not re-open the original `.docx` or `.pdf`, and do not write ad-hoc helper scripts or `python3 -c` one-liners. Never retype `result.json` from scratch by hand.

### Step 2 — Read the brief and full manuscript context in parallel

In one parallel round, read `/input/case.json` (if present), `/app/work/editorial_brief.md`, and `/app/work/manuscript_context.txt`. The context file already contains full paragraphs, adjacent-sentence windows, tables, and author comments. Do not open `editorial_pool.json` and do not issue extra directory listings.

### Step 3 — Refine the judgment report and `result.json` in place

Edit the script-generated `/app/output/judgment-report.md` and `/app/output/result.json` in place, then immediately proceed to Step 4. Do not rewrite the manuscript and do not repeatedly re-compress the output.

`/app/output/judgment-report.md` must cover every candidate with: candidate id, observed feature, a strictly binary `应修改` or `应保留`, contextual function, verbatim locatable evidence from the manuscript, handling direction, and the information that must not be lost. Do not append any rewritten-passage section.

`/app/output/result.json` must carry the exact `case_id` and `"status": "answered"`, and must directly contain all five outer keys — `case_id`, `result`, `evidence`, `status`, `uncertainties` — plus every root key declared in `/input/case.json -> output_contract`. Those contract keys belong at the top level; never nest them under an `"output_contract"` object. No required key may be empty. Any `{"type":"path","value":"..."}` entry takes a relative path such as `judgment-report.md`.

The candidate array must cover the `prepare` inventory one-to-one: no omissions, no invented entries, and no splitting of a `candidate_groups` merge. Each item carries `candidate_id`, `verdict` (only `应修改` or `应保留`), `observed_feature`, `contextual_function`, `verbatim_quote` copied verbatim from `manuscript_context.txt`, and `handling_direction`.

### Step 4 — Non-destructive deterministic verification

```bash
python3 -B /skills/weekly-skill/scripts/invoke_pipe.py verify --input /input --work /app/work --output /app/output --autofix
```

The verifier never overwrites the `result.json` structure and never forces `partial`. It checks `E01–E08`: contract and five outer keys present, one-to-one candidate coverage, strict binary verdicts with no hedging, judge-only/no-rewrite firewall, protection against severe false positives, verbatim quote alignment `>=0.90`, zero fabricated DOIs or p-values, and a 24 KB lossless size budget. When it returns `"ok": true` with `"hard_fails": []`, stop tool use and emit a concise summary. Otherwise patch according to `fail_reasons` and re-run the verify command.

## Output Contract and Size Discipline

`/app/output/result.json` is written in UTF-8 with `json.dump(..., ensure_ascii=False, separators=(',', ':'))`. Keep the file strictly `<= 20500` bytes and never above `22528` bytes, without dropping any required `output_contract` key or violating the allowed `status` literals.

The example case contract declares top-level keys `candidate_judgments` (array of binary verdicts for `CAND-1`..`CAND-4`) and `judgment_report` (path type with value `judgment-report.md`). Both must appear at the root of `result.json`.

## Failure Handling

- Never repeat an identical failing bash command more than once. Fix the arguments, or finalize `/app/output/result.json` with an honest status (`partial` or `insufficient_input` where applicable).
- Auxiliary audit or staging scripts that only write intermediate files into `/app/work` may run only after Step 1 has produced a valid `/app/output/result.json`; they are refinement aids, never a blocking prerequisite.
- Never write custom Python helpers containing hardcoded `/input` string literals.
- If the manuscript material is missing or unreadable, record the gap in `uncertainties` and in the report rather than inventing evidence.

## Guardrails

- Preserve all formal definitions, method ordering, null results, negative qualifiers, limitations, ethics statements, and clinical boundaries.
- Every `verbatim_quote` must be traceable to `manuscript_context.txt`; never paraphrase inside that field.
- Never fabricate identifiers, statistics, or citations.
- Never expand the candidate set beyond the inventory and never split merged groups.
- Never produce a rewritten manuscript section in any deliverable.
