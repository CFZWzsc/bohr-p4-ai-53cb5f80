## 好任务

This skill addresses a recurring editorial problem in research manuscript production: a deterministic pre-pass flags surface patterns that resemble AI-style writing (ordinal numbering, comparative phrasing, emphasis words, stacked connectives), but a form trigger is not evidence of a defect. The skill performs contextual triage on manuscripts that contain yellow-highlighted candidate anchors, tables, and native Word comments, and decides for each located candidate whether it is a genuine editing defect or legitimate academic prose that must be protected.

Applicable objects and scenarios: `.docx` manuscripts with highlight-based candidate marking, accompanying tables, and author comments; editorial review of AI-feature triage before copyediting; pre-publication quality gates where formal definitions, method step ordering, null statistical results, negative qualifiers, study limitations, ethics statements, and clinical applicability boundaries must survive untouched.

Typical inputs live under `/input`: `case.json` (case identity plus the declared `output_contract`), `task.md`, and the manuscript material files. The Harbor `case.json` layout and the Wenyon `input.json` layout are both accepted. Expected deliverables are written under `/app/output`: `result.json` conforming to `output_contract`, `judgment-report.md` covering every candidate, and `candidate-inventory.csv` as the auditable candidate list.

Explicit non-goals: the skill never rewrites manuscript prose, never produces a rewritten-passage section, never expands or shrinks the candidate inventory, never splits a merged `candidate_groups` entry, and never fabricates identifiers, statistics, or citations. Out-of-scope cases include manuscripts with no candidate anchors, requests to improve style rather than adjudicate, and any task requiring new manuscript text.

This matters because false positives in AI-style detection silently destroy scientific precision — removing a definition, a step ordinal, or a null result changes meaning — while missed hype and overreach survive into publication. A binary, evidence-locatable verdict per candidate makes the triage auditable and reversible.

## 好作品

Division of labor is strict. `SKILL.md` defines scope, decision criteria (`应修改` versus `应保留`), the four-step workflow, the output contract, size discipline, and guardrails; it contains no executable logic. The Python scripts carry all determinism:

- `scripts/invoke_pipe.py` is the single CLI entry point. It orchestrates the producing pass and the `verify` subcommand, resolves `/input`, `/app/work`, and `/app/output`, and never rewrites `result.json` structure.
- `scripts/editorial_context_judge/__init__.py` exposes the package surface used by the entry point.
- `scripts/editorial_context_judge/collect_lib.py` performs the deterministic pre-pass: parses `.docx` yellow highlights, tables, and native comments, normalizes both input layouts, merges multiple ordinal highlights inside one paragraph according to `candidate_groups`, emits `candidate-inventory.csv`, and writes `/app/work/editorial_brief.md` (<= 6.5 KB) embedding the verbatim `output_contract` plus the full candidate list, together with `/app/work/manuscript_context.txt` holding full paragraphs, adjacent-sentence windows, tables, and comments.
- `scripts/editorial_context_judge/verify_ops.py` implements the non-destructive checks `E01–E08`: contract and five outer keys present, one-to-one candidate coverage, strict binary verdicts with no hedging, judge-only/no-rewrite firewall, protection against severe false positives, verbatim quote alignment, zero fabricated DOIs or p-values, and the size budget.

Resource directories: none. The package is pure standard library and fully offline.

Pipeline stages: (1) producing pass — parse materials, merge groups, write inventory, brief, and context; (2) contextual reading of the brief and context in one parallel round; (3) in-place refinement of `judgment-report.md` and `result.json`; (4) deterministic verification with `--autofix`.

Exact invocations:

```bash
python3 -B /skills/weekly-skill/scripts/invoke_pipe.py --case /input/case.json --input /input --work /app/work --output /app/output
python3 -B /skills/weekly-skill/scripts/invoke_pipe.py verify --input /input --work /app/work --output /app/output --autofix
```

Runtime distinguishes three failure classes explicitly. Missing or unreadable materials are recorded as gaps in `uncertainties` and in the report, with `status` set honestly (`insufficient_input` where applicable) rather than filled with invented evidence. Insufficient evidence for a specific candidate is expressed inside that candidate's `contextual_function` and `handling_direction` while the verdict stays strictly binary — hedging wording is rejected by the verifier. Execution failure (non-zero exit, unparsable input, contract violation) surfaces through `fail_reasons` and `hard_fails`, and an identical failing command is never repeated; arguments are corrected or the output is finalized with `partial`.

## 好效果

Quality is enforced by verifiable local controls rather than claims. The verifier checks that `result.json` carries the exact `case_id`, `"status": "answered"`, all five outer keys — `case_id`, `result`, `evidence`, `status`, `uncertainties` — and every root key declared in `/input/case.json -> output_contract`, placed at the top level and never nested under an `"output_contract"` object, with no required key empty. Allowed `status` literals are validated against the enum, and any `{"type":"path","value":"..."}` entry must resolve to a relative path such as `judgment-report.md`.

Candidate coverage is checked one-to-one against the `prepare` inventory: no omissions, no invented entries, no splitting of a `candidate_groups` merge. Each item must carry `candidate_id`, `verdict` (only `应修改` or `应保留`), `observed_feature`, `contextual_function`, `verbatim_quote`, and `handling_direction`. Verdicts are checked for strict binarity with hedging phrasing rejected, and the judge-only firewall rejects any rewritten manuscript section in any deliverable.

Evidence integrity is verified by aligning every `verbatim_quote` against `manuscript_context.txt` at a `>=0.90` alignment threshold, so quotes are traceable and never paraphrased, and by scanning for fabricated DOIs or p-values. Protection against severe false positives is checked so that definitions, method ordering, null results, negative qualifiers, limitations, ethics statements, and clinical boundaries are not marked for edit.

Size discipline is enforced by byte-budget control: `result.json` is serialized with `json.dump(..., ensure_ascii=False, separators=(',', ':'))` and kept compact under 22 KB, with a hard ceiling of 22528 bytes and a target of 20500 bytes, without dropping any required `output_contract` key. Script execution is deterministic and offline, using only the Python standard library, with graceful fallback when optional material files are absent. Verification runs as a local harness replay and contract self-check on the provided sample inputs, returning `"ok": true` with `"hard_fails": []` only when every check passes; otherwise `fail_reasons` drives a targeted patch and a single re-run.
