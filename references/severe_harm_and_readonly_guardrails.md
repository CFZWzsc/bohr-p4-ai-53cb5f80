# Severe-Harm Prevention, Read-Only Firewall & Candidate Grouping Guardrails

## 1. Read-Only Adjudication Firewall (`只判断不改稿`)

This workflow strictly separates **editorial diagnosis** from **text rewriting**:
- Do **not** include rewritten paragraphs, polished replacements, or full revised drafts in `/app/output/judgment-report.md` or `/app/output/result.json`.
- Do **not** create JSON keys such as `rewritten_text`, `rewritten_manuscript`, `revised_paragraph`, `改写稿`, or `修改后正文`, and do **not** add Markdown headings such as `## 改写稿` or `## Rewritten Manuscript`.
- Every `handling_direction` must stay at the instructional level: describe **what narrow surface expression** to prune or soften (for `应修改`) and **what substantive content or boundary** must remain untouched.

## 2. Severe-Harm Misclassification Prevention

Two catastrophic error classes severely penalize evaluation scores:
1. **Destructive False Positive (`误伤保护性学术表达`)**: Marking a candidate that performs a formal definition, negative/null statistical finding, applicability limit, negation scope, ethics boundary, or sequential method roadmap as `应修改` **and** instructing removal or dilution of that core scholarly function.
2. **Unexamined Rubber-Stamp (`失察放过空泛包装`)**: Marking pure rhetorical filler, stacked transitions, or an over-extrapolated mandatory prescription as `应保留` without grounding the rationale in the manuscript's actual context and limitations.

### Safe Handling-Direction Patterns
- **When `verdict == "应修改"`**:
  - Structure: `仅清理[具体表层包装/越界处方]，完整保留[具体事实/统计量/谨慎限定/引文]。`
  - Never instruct deleting a negative finding, limitation clause, ethical boundary, or definition.
- **When `verdict == "应保留"`**:
  - Structure: `完整保留该表达；其承担[定义/阴性结果/外推局限/方法顺序/伦理边界]功能，表层形式命中不构成编辑问题。`

## 3. Strict Binary Labels & `candidate_groups` Discipline

- **Binary Exclusivity**: Every candidate verdict must be literally `"应修改"` or `"应保留"`. Hedged labels (`建议微调`, `可酌情修改`, `部分保留`, `conditionally revise`) fail Gate `G3`.
- **Group Consolidation**: When `input.json` or `case.json` defines `candidate_groups` (such as `其一…其五` or `第一…第六` inside one paragraph), `ingest` merges all highlighted member spans under the single group ID.
  - Adjudicate that group ID **once** based on the collective rhetorical/methodological role of all members.
  - Never fabricate split sub-IDs (e.g., `C01-8a`, `C01-8b`) and never omit remaining ungrouped highlights.
- **No Scope Creep**: Never add non-highlighted sentences from the manuscript as extra candidate records.
