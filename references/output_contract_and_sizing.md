# Output Contract Schema, Grounding & 22 KB Sizing Rules

## 1. Unified Five Outer Fields + Dynamic `output_contract` Root Binding

Every completed `/app/output/result.json` must place **both** sets of keys directly at the top level:
1. **Unified outer fields**:
   - `case_id`: Exact string matching `case.json` / `input.json`.
   - `status`: `"answered"` (or `"success"`) on completed runs; `"insufficient_evidence"` on missing/empty inputs.
   - `result`: Primary structured adjudication object containing `read_only_mode: true` and the 1-to-1 `judgments` list.
   - `evidence`: Traceable list mapping every `candidate_id` to its `paragraph_id` and verbatim manuscript `quote`.
   - `uncertainties`: List of honest scope limits, missing inputs, or ambiguous author locks (`[]` when none).
2. **Dynamic `output_contract` keys**:
   - Copy every root key from `/input/case.json -> output_contract` directly onto the root object of `/app/output/result.json`.
   - Never nest them inside `"output_contract": {...}` and never leave any required key `null`, `""`, `[]`, or `{}`.
   - For path-typed contract entries, use relative filenames inside `/app/output/`, e.g. `{"type": "path", "value": "judgment-report.md"}`, and verify the file exists and is non-empty.

## 2. Per-Candidate Record Fields

Each candidate entry inside `result.judgments` (and any contract array such as `candidate_judgments`) should include:
- `candidate_id` (exact ID from `triage_brief.md`)
- `paragraph_id` (e.g. `P003`)
- `observed_feature` (plain-language or highlighted expression description)
- `verdict` (`"应修改"` or `"应保留"` exclusively)
- `contextual_function` (grounded scholarly role in local/cross-section/long-range context)
- `verbatim_quote` (exact substring copied from `manuscript_dossier.txt`; audited at `>= 0.90` similarity)
- `handling_direction` (narrow cleanup + preserve target for `应修改`, or protection rationale for `应保留`)

## 3. Verbatim Grounding & Strict `<= 22 KB` (`22,528 B`) Budget

- **Zero Fabricated Identifiers or Statistics**: Never introduce DOIs or `p`-values absent from the input manuscript.
- **Byte Ceiling**: Keep `/app/output/result.json` comfortably under `22,528` bytes (typically `8–18 KB`) by writing crisp, high-signal rationales and putting extended narrative detail in `/app/output/judgment-report.md`.
- If `result.json` slightly exceeds `22,000` bytes, `audit --autofix` trims only verbose non-quote commentary and compacts whitespace without dropping any contract key or candidate record.
- **Missing/Empty Fallback**: When no readable manuscript exists, `scripts/run_skill_safe.py` and `bin/triage_lab_cli.py audit` emit a valid exit-0 `insufficient_evidence` JSON respecting declared contract keys.
