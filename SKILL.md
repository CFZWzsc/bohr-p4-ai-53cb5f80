---
name: ai-edit-triage-lab
description: 面向科研稿件的语境化编辑分诊技能：在只判断不改稿的约束下，将脚本圈出的疑似 AI 表层表达与真正需要修订的语言缺陷区分开，逐项给出严格二元的应修改或应保留裁决，保护定义、方法流程、阴性结果及跨章节证据边界。
---

# 科研写作语境分诊工作流（AI Edit Triage Lab）

本技能用于复核学术原稿中被规则脚本标出的候选表达，核心目标是**剥离“表层形式触发”与“实质编辑缺陷”的绑定关系**。出现序数词、连接副词、限定从句或强调句式并不构成修改理由，必须回到上下文功能、审校批注与研究设计约束中作出独立判断。

## 适用场景与输入兼容

- **适用对象**：带黄色高亮锚点、正文表格与原生批注的 Word 稿件（`.docx`），或含高亮标注的 Markdown/文本/PDF 稿件。
- **双格式配置**：原生兼容 Wenyon `input.json`（含相对路径 `material.path`、`common_task`、`common_output` 与 `candidate_groups`）与 Harbor `case.json`（含动态 `output_contract` 根键与任务说明）。
- **明确不处理**：不生成润色改写稿，不扩编未命中句子，不联网检索或补造稿件外文献与统计检验值。

## 语言与审校铁律

1. **全中文专业产出**：`/app/output/judgment-report.md` 以及 `/app/output/result.json` 中的全部语境功能分析、特征描述、处理方向与总结陈述均须使用**自然、准确的中文**撰写；原文佐证引文（`verbatim_quote`）必须从稿件正文**逐字原样摘录**，保留原有数字、符号与标点。
2. **严格二元裁决**：每条候选的结论字段只能填写 `"应修改"` 或 `"应保留"` 二选一，不得出现“酌情微调”“建议视情况修改”等模糊骑墙措辞。
3. **只判断不改稿（只读防火墙）**：仅输出诊断结论、功能解析、原文依据与修改/保留方向，严禁附带改写后段落、替代句子或全文润色稿，亦不得增设 `改写稿` 章节或相关 JSON 键。
4. **候选范围 1-to-1 锁定**：严格对应解析所得的全部候选编号，不漏判、不将未高亮句子纳入候选列表，更不得把 `candidate_groups` 合并的同段序数拆分计数。
5. **零额外探查开销**：标准运行中禁止查看 `/skills/weekly-skill/ai_edit_triage_lab/`、`bin/`、`references/` 源码或重复解析原始 `.docx`/`.pdf`，严禁编写临时 `python3 -c` 脚本或循环列目录。

## 四阶段执行步骤

### 阶段一：解析稿件锚点、批注与风险画像（`ingest`）
```bash
python3 -B /skills/weekly-skill/bin/triage_lab_cli.py ingest --input /input --work /app/work --output /app/output
```
命令使用纯标准库解析 Word 文档（`.docx`）中的段落、表格、黄色高亮与原生批注（亦兼容文本与带安全降级的 PDF 稿件），自动依据 `candidate_groups` 归并同段序数，构建三维度语境风险提示与远距局限索引（`DISTANT_REFS`），预先生成 `/app/output/candidate-inventory.csv`，并输出精简简报 `/app/work/triage_brief.md`（不超过 6.2 KB）及完整上下文卷宗 `/app/work/manuscript_dossier.txt`。

### 阶段二：单轮并行读取简报、卷宗与契约（`read_file`）
在同一回合内并行读取以下文件（切勿打开 `triage_bundle.json`）：
- `/app/work/triage_brief.md`：核对原样 `output_contract`、候选清单、作者锁定批注与任务要点；
- `/app/work/manuscript_dossier.txt`：审阅逐段正文、前后相邻段窗口、表格内容与远距局限对照；
- `/input/case.json`：仅在存在时读取（若仅提供 `input.json` 则跳过）。

### 阶段三：单轮并行直写中文报告与契约结果（`write_file`）
在同一回合内并行写入两份核心产物，完成后直接进入阶段四：
- `/app/output/judgment-report.md`：面向审校人员的中文逐项判别报告，涵盖每项候选的编号、观察到的表层特征、二元结论（`应修改`/`应保留`）、语境功能、原文逐字依据及处理/保护方向，并附简要的只读保护汇总；严禁输出任何改写稿章节。
- `/app/output/result.json`（严格控容 **`<= 22,528` 字节 / 22 KB**，精确匹配 `case_id`）：
  - **外层与契约根键扁平齐备**：直接在 JSON 顶层写入统一五字段（`case_id`、`result`、`evidence`、`status`、`uncertainties`）以及 `/input/case.json -> output_contract` 声明的**每一个根键**（严禁嵌套在 `"output_contract"` 子对象内，且必需键均不得为空）；路径类契约项统一填写 `/app/output/` 下的相对路径（如 `{"type": "path", "value": "judgment-report.md"}`）。
  - **状态对齐**：可读稿件正常完成后将 `"status"` 设为 `"answered"`（若运行时 `output_contract` 显式声明了 `status` 枚举，则严格选用对应的完成态枚举值，切勿误写 `"partial"`）。
  - **逐候选字段**：每项包含 `candidate_id`、`paragraph_id`、`observed_feature`、`verdict`（仅 `"应修改"` 或 `"应保留"`）、`contextual_function`、`verbatim_quote`（逐字复制自卷宗）、`handling_direction`。

### 阶段四：契约闭环与控容审计（`audit --autofix`）
```bash
python3 -B /skills/weekly-skill/bin/triage_lab_cli.py audit --input /input --work /app/work --output /app/output --autofix
```
审计工具非破坏性地核验 JSON 合法性、`case_id` 与 `status` 枚举对齐、统一五字段与 `output_contract` 全部根键完备性、`judgment-report.md` 非空及 `result.json <= 22,528 B` 无损控容，同时将引文对齐、防误伤、覆盖度与只读检查作为提示输出（`warnings`）而绝不覆盖你的裁决。当输出 `"ok": true` 时**立即停止工具调用**并输出精炼中文总结；若 `"ok": false`，按 `failure_details` 补齐缺失结构项后重跑一次即可。

## 三类语境边界与不改保护矩阵

| 语境层次 | 常见文体与任务 | 必须保护（`应保留` — 严禁误伤） | 实质缺陷（`应修改` — 仅限窄幅清理） |
|---|---|---|---|
| **1. 局部段落与邻句语境** | 医学综述、临床评述 | 正式操作性定义、因果限定条件、临床适用范围、阴性/无显著统计结果（如 `p >= 0.05`）、同段归并机制链条（如 `其一…其五`）。 | 空洞宏大背景开场（如“在当今…时代背景下”）、叠床架屋的冗余连接词（如“总而言之，综上所述”）、毫无实证支撑的纯装饰强调语。 |
| **2. 跨章节结果—讨论—局限对齐** | 生态学、临床队列等实证论文 | 测量互证陈述、结果审慎解释、单中心/样本量/观察窗口约束与外推边界。 | 脱离观察性或横断面设计前提、直接推出绝对化强制管理/临床处方（须对照远距局限段核实），或缺乏数据支撑的极端夸饰。 |
| **3. 长程结构、伦理与价值连贯** | 社会学与科研项目论证 | 核心研究命题、知情同意与隐私伦理约束、理论边界否定说明、按 `candidate_groups` 归并的多阶段研究流程（如 `第一…第六`）。 | 与远端研究方法及伦理边界脱节的空泛口号、宏大价值拔高或堆叠过渡套话。 |

## 处理方向、防误伤核对与异常降级

- **判为 `应修改` 时**：明确点出仅需精简或弱化的表层套话/越界处方，并同时列出句中**必须完整保留**的科学事实、统计量、引文或谨慎限定。
- **判为 `应保留` 时**：准确阐明该句承担的学术功能（定义、阴性证据、外推限制、流程顺序或伦理边界），说明为何表层命中不等于编辑问题。
- **跨段复核防误伤**：
  - 遇到强制性管理/临床建议时，先核对卷宗 `DISTANT_REFS` 指向的局限与研究设计段，确认是否违背观察性/单中心边界；
  - 遇到 `candidate_groups` 归并的段内序数（如 `其一…其五`、`第一…第六`），结合全组成员的逻辑衔接整体出具一次裁决，绝不拆组；
  - 凡涉及阴性统计结果、适用条件、伦理知情同意或正式定义，严禁在任何处理方向中主张删除或削弱。
- **严谨诚实与空输入降级**：绝不编造原稿未出现的 DOI、样本量或 `p` 值；若 `/input` 缺少可读稿件或内容为空，在 `uncertainties` 中如实披露缺口并输出 `"status": "insufficient_evidence"`（独立容错入口见 `scripts/run_skill_safe.py`）。

## 渐进式参考文档（仅在遇复杂边界时查阅）

- `/skills/weekly-skill/references/contextual_horizons_matrix.md` — 三类语境边界判别细则与对照表；
- `/skills/weekly-skill/references/severe_harm_and_readonly_guardrails.md` — 防严重误伤、只读防火墙与 `candidate_groups` 归并规范；
- `/skills/weekly-skill/references/output_contract_and_sizing.md` — 统一五字段、动态契约根键映射、引文对齐与 22 KB 控容说明。
