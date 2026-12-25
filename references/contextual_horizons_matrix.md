# Contextual Horizons Matrix — Three Editorial Decision Boundaries

Deterministic pattern detectors flag surface forms (ordinals, emphatic transitions, comparative hedges, summary connectives) without understanding scholarly function. Always evaluate each candidate against the appropriate context horizon before issuing a binary verdict (`应修改` vs. `应保留`).

## Horizon 1: Local Paragraph & Adjacent-Sentence Context

Common in literature reviews, clinical summaries, and technical background sections where functional clues reside inside the host paragraph and immediate neighbors.

- **Protect (`应保留`)**:
  - **Formal or operational definitions**: Phrases that pin down a construct's exact scope or distinguish it from adjacent phenomena (e.g., `操作性定义为…`, `界定为…`).
  - **Causal qualification & clinical eligibility**: Clauses restricting mechanism claims to specific patient subgroups, dosages, exposure durations, or clinical windows.
  - **Null / negative findings & exact statistics**: Non-significant test outcomes (`未见显著差异`, `未达到统计学显著性`, `p = 0.38`) and sample sizes (`n = 72`) that guard against confirmation bias.
  - **Intra-paragraph sequential mechanisms**: Grouped ordinal cues (`其一，…其五，`) structuring ordered causal chains or physiological phases. Under `candidate_groups`, all members form **one** candidate; intra-paragraph enumeration is a surface trigger and does not equate to consecutive-paragraph boilerplate.
- **Revise (`应修改`)**:
  - **Empty macro-grandiose openings**: Throat-clearing clichés (`毋庸置疑，在当今…时代背景下`) adding zero scientific context; specify removing only the decorative clause while retaining the topic sentence and citations.
  - **Stacked redundant transitions**: Consecutive near-synonymous connectives (`总而言之，综上所述，不言而喻的是`) that inflate prose without adding logical structure.

## Horizon 2: Cross-Section Result–Discussion–Limitation Alignment

Common in empirical research manuscripts where a candidate in Discussion or Conclusion must be audited against Methods, Results, and Limitations paragraphs located elsewhere in the manuscript.

- **Protect (`应保留`)**:
  - **Cross-measurement corroboration (`测量互证`)**: Statements comparing independent instruments, assays, or sensitivity checks to triangulate robustness.
  - **Explicit observational & extrapolation caveats**: Sentences stating single-center, cross-sectional, seasonal, or sample-size boundaries (`受限于单中心横断面设计`, `不能直接外推`).
  - **Calibrated interpretive hedges**: Nuanced distinctions between statistical association and causal inference.
- **Revise (`应修改`)**:
  - **Over-extrapolated management or clinical prescriptions**: Absolute policy mandates (`应立即全面强制…`, `全面替代现有临床标准`) derived from observational or pilot data that directly contradict limitation paragraphs elsewhere in the manuscript. Check `DISTANT_REFS` in `manuscript_dossier.txt`.
  - **Unsubstantiated superlatives**: Claims that a modest empirical result "completely overturns" or "revolutionizes" an entire discipline (`彻底颠覆`, `彻底改写现有格局`).

## Horizon 3: Long-Range Proposal, Ethics & Value Coherence

Common in grant proposals, social-science research designs, and multi-section methodological arguments where validation spans distant sections.

- **Protect (`应保留`)**:
  - **Research propositions & theoretical framework anchors**: Deliberate scoping statements defining what a theoretical lens does—and does not—claim (`并非全盘否定既有理论`).
  - **Ethics, consent & privacy boundaries**: Clauses documenting IRB review, informed consent, anonymization, or vulnerable-population protections.
  - **Multi-part methodological roadmaps**: Grouped sequential plans (`第一，…第六，`) tying together sampling, data collection, validation, and triangulation across the proposal.
- **Revise (`应修改`)**:
  - **Hollow value inflation or promotional filler**: Generic praise or sweeping social impact slogans unsupported by the proposal's actual design or ethical commitments.
