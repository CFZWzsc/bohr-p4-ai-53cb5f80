---
name: scholarly-context-adjudicator
description: Turn-1 complete OOXML baseline plus 3-step single-JSON cross-section scholarly adjudication separating surface AI-style rule triggers from genuine editorial defects under judgment-only boundaries, Hyland epistemic hedge conservation, and R01-R12 lossless verification.
---

# 学术写作语境裁决引擎（完整基准 + 单文件精修三步版）

当规则初筛脚本在科研稿件中标出疑似“机器写作痕迹”的高亮片段时，本技能在**严格只评不改（judgment-only）**边界内执行跨章节二元语境裁决（仅二选一：`应保留` / `应修改`）。核心原则：**形式触发绝不自动构成编辑缺陷**；每条裁决均须综合高亮句、邻段、表格、原生批注与远距局限/伦理章节的语义证据，严密保护操作性定义、阴性统计结果、Hyland 认识论限定、伦理边界与归并流程顺序。

## 一、三步高可靠协同工作流（目标 `5–6` 轮、`< 60s`）

### Step 1：确定性解析、完整基准落盘与紧凑卷宗建档（`prepare`）
```bash
python3 -B /skills/weekly-skill/scripts/run_skill.py prepare --input /input --work /app/work --output /app/output
```
首次调用直接运行上述命令即可自动适配四形态输入拓扑（`/input/case.json`、`/input/input.json`、嵌套 `environment/cases/*/input.json` 或 `cases/*/input.json`、`--case <path>`），纯标准库流式解析 `.docx` 正文、表格、`<w:sdt>` 控件、跨空 run 断裂黄色 `<w:highlight>`/`<w:shd>` 高亮与跨段原生批注（过滤 `<w:del>` 修订删除，支持 `.md`/`.txt`/`.tex` 与可选 `.pdf`），按 `candidate_groups` 归并同段序数，并在单轮内一次性产出：
- **完整通过 `R01–R12` 核验的正向基准成品**：
  - `/app/output/result.json`（`status="answered"`，`100..19,000 B`，含统一五外层键、全部 `output_contract` 顶层键、完整归并序数引文、逐项 `must_not_lose`、七键结构化 `protection_ledger`、非骑墙 `uncertainties` 与可核验 `audit_provenance`）；
  - `/app/output/judgment-report.md`（五段式中文学术审查报告）与 `/app/output/candidate-inventory.csv`（全量客观特征与二元判定台账，保留完整置信区间与复合单位）；
- **零截断紧凑卷宗（通常仅 `2–3` 个文件，每份严格 `<= 7,200` 字符）**：`/app/work/ooxml_index.md` 与 `/app/work/ooxml_chunk_01.md`..（含全部冻结候选、原生批注、表格与精确段号全文流，一轮并行即可完整读完）。
- **空/缺失输入安全降级**：若输入目录缺失或为空 `{}`，Step 1 直接以退出码 `0` 交付 `status="insufficient_evidence"` 并返回 `DONE_STOP_NOW`，此时可直接回复缺项说明并结束。

### Step 2：一轮并行精读卷宗 + 仅写入 1 个紧凑 JSON 载荷（`5,500–8,500 B`，上限 `<= 9,500 B`）
在同一轮并行调用 `read_file` 完整读取 `/app/work/ooxml_index.md` 与 Step 1 输出的 `chunk_files`（每份 `< 7,200` 字符，无截断），通览所在句、邻段、表格、原生批注与远距局限/伦理章节后，仅调用 **1 次 `write_file`** 直接写出 **`/app/work/ooxml_verdicts_payload.json`**（推荐紧凑 JSON，控制在 `5,500–8,500 B`，不超过 `9,500 B`）：

- **精简高效路径**：直接读完卷宗并一次写出 `/app/work/ooxml_verdicts_payload.json`，然后运行 `finalize --autofix`，无需再查阅 `/skills/weekly-skill/scripts/run_skill.py`、`/input/*` 或 `/app/output/*`，也无需手写 `judgment-report.md` 或额外脚本（Step 3 会基于精修裁决自动合成完整的五段式中文 `/app/output/judgment-report.md`、`candidate-inventory.csv` 与 `result.json`）。
- **字段精度与体量预算**（1-to-1 全覆盖全部冻结候选）：
  - `summary`（或 `global_recommendation`）：`<= 95` 字，核对准确的 `应修改/应保留` 计数与跨章保护综述；
  - `verdict`（或 `judgment`）：仅二选一 `应修改` / `应保留`；
  - `observed_feature`：`<= 35` 字，描述表层触发特征；
  - `contextual_function`（或 `reason`）：`<= 65` 字，阐明跨章语境功能或越界缺陷；
  - `verbatim_quote`：逐字摘录完整高亮句；`candidate_groups` 归并候选摘录覆盖全部序数步骤的完整句子；
  - `handling_direction`（或 `suggested_revision`）：`<= 65` 字，只评不改边界内的窄幅清理目标或保护方向；
  - `cross_section_evidence`：`<= 45` 字，精确引用卷宗中的 `P0xx`/`#N`/`TBL1` 编号；
  - `must_not_lose`：2–4 项精确不可丢失锚点（DOI、样本量、单位、`p`/OR/CI、适用局限、伦理条款或研究主题，不保留越界收益承诺）；
  - `uncertainties`：1–3 条基于原稿实存事实的非骑墙编辑边界说明（如只评不改边界下清理后的最终措辞由作者/责编定稿）。

```json
{"case_id":"<精确case_id>","summary":"<=95字跨章裁决计数与守恒要点","judgments":[{"candidate_id":"<精确编号>","verdict":"应修改|应保留","observed_feature":"<=35字表层特征","contextual_function":"<=65字跨章语境功能或越界缺陷","verbatim_quote":"整句或归并全组原文逐字摘录","handling_direction":"<=65字只评不改清理或保护边界","cross_section_evidence":"<=45字精确P0xx/#N/TBL1依据","must_not_lose":["精确DOI/数值/p值/CI/单位/边界条款"]}],"uncertainties":["只评不改边界下应修改项清理后的最终措辞由责编定稿"],"m02_audit":{"boundary_cases_reviewed":["<临界编号>"],"invariants_checked":["binary_only","read_only_no_rewrite","quant_citation_conserved","grouped_ordinals_intact"]}}
```

### Step 3：无损归并审计、自动合成五段式报告与终态发布（`finalize --autofix`）
```bash
python3 -B /skills/weekly-skill/scripts/run_skill.py finalize --input /input --work /app/work --output /app/output --autofix
```
审计发布器执行 `R01–R12` 确定性核验并完成终态交付：
- **非破坏性精修归并与自动成稿**：完整保留 `/app/work/ooxml_verdicts_payload.json` 中全部合规的 keep-vs-edit 裁决、跨章依据与 `must_not_lose`（仅对缺项或触犯硬不变量的个别条目实施单点外科修复），自动合成包含核验计数、总览表、逐候选跨章剖析、全量原生批注 `#1..#N` 与表格 `TBL1` 核查及编辑边界的五段式中文 `/app/output/judgment-report.md`，并同步更新 `/app/output/candidate-inventory.csv` 与紧凑终态 `/app/output/result.json`（含七键结构化 `protection_ledger` 与可核验 `audit_provenance`）。
- **无损回退保障**：若 `/app/work/ooxml_verdicts_payload.json` 缺失、为空或格式无效，系统自动无损保留 Step 1 已落盘的完整 `status="answered"` 成品，仍以退出码 `0` 通过 `R01–R12` 核验。
- **核心核验矩阵（`R01–R12`）**：`R01` 顶层五外层键与动态 `output_contract` 扁平化、`R02` 1-to-1 覆盖无扩编拆组、`R03` 严格二元无骑墙、`R04` 只评不改防火墙、`R05` 原文引文 `>= 0.90` 对齐及归并全组补全、`R06` 定量/引文/DOI/`p` 值零虚构、`R07` 防严重误伤双闸、`R08` 零防御套话、`R09` 紧凑 `result.json` `100..19,000 B` 无损控容、`R10` 伴随文件齐全、`R11` 零残留占位符、`R12` 摘要/报告与裁决数组二元计数同步。
- **即刻停机信号**：标准输出返回 `{"ok": true, "signal": "DONE_STOP_NOW"}` 时即刻停止工具调用，直接向用户输出精炼中文审校摘要。

## 二、跨章节临界判别准则与 Hyland 认识论保护

1. **Hyland (1998) 四类认识论限定（默认保护，防严重误伤）**：
   - **情态限定**：`可能`/`或许`/`未必`/`may`/`might`/`could`——标示推断不确定性与工作假说；
   - **认识动词**：`提示`/`倾向于`/`suggest`/`indicate`/`appear`——区分统计关联与严格因果；
   - **程度修饰**：`初步`/`相对`/`潜在`/`tentatively`/`partially`/`potentially`——校准证据等级；
   - **适用范围限定**：`仅适用于`/`受限于`/`不能直接外推`/`观察性研究`/`单中心`/`横断面`——划定外推半径，属高保护条款。
2. **keep-vs-edit 临界语境对照矩阵**：

| 语境层次 | 必判 `应保留`（防严重误伤） | 必判 `应修改`（窄幅清理，不改写全文） |
| :--- | :--- | :--- |
| **近距句群（综述/方法）** | 操作性定义（`定义为`/`界定为`）、临床适应证与禁忌、阴性检验（`未见显著相关，p = ...`）、同段 `candidate_groups` 归并步骤/机制序数。 | 空泛宏大时代开场（如“在当今…日新月异时代背景下”）、多层同义过渡词堆叠（如“总而言之，综上所述，不言而喻”）、纯装饰零信息提示语。 |
| **跨章互证（实证/生态/队列）** | 独立测量互证、敏感性检验阐释、观察性/季节/单中心外推局限与审慎因果限定。 | 违背远距局限段或阴性检验的绝对强制临床/工程/政策处方（须回查局限与结果段落明确列出冲突依据）、脱离实证的极端夸饰。 |
| **全文论证（社科/项目设计）** | 研究命题边界、理论否定范围（如“并非全盘否定…”）、伦理审批/知情同意/去标识化条款、多阶段研究设计顺序。 | 脱离实证与研究方法的空泛价值口号及宏大拔高表述。 |

3. **信息守恒与反过度编辑自查**：
   - **数值与引文零失真**：样本量（`n = ...`）、精确 `p` 值、置信区间（如 `95% CI: 0.91–1.19`）、复合单位（如 `6 个月`）、不等号、有效数字、引文与 DOI 完整守恒；判 `应修改` 时在 `handling_direction` 与 `must_not_lose` 中逐项写明不可丢失的原始事实与限定，同时剥离无实证收益承诺尾句。
   - **阴性结果与伦理零妥协**：任何披露无显著差异或划定伦理/隐私边界的表述均完整保护。
   - **归并序数不拆组**：`candidate_groups` 合并的同段多处序数作为单一候选整体裁决。

## 三、按需扩展参考（常规执行无需额外读取）

- `/skills/weekly-skill/references/hyland_hedges_and_context_rubric.md`
- `/skills/weekly-skill/references/ooxml_parsing_and_contract_spec.md`
