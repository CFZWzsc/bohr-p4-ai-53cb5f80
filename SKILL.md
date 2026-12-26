---
name: yujing-panbie-kit
description: 面向科研稿件审校的语境判别技能：在只评不改约束下，读取 Word 原稿高亮、批注、表格与序数分组映射，逐项分辨规则初筛候选究竟属于无信息包装缺陷还是受保护的正常学术表达，输出严格二选一裁决与可回查依据。
---

# 科研写作语境判别工作台（YujingPanbie）

本技能解决学术编辑中“形式初筛命中”与“实质改稿必要”混为一谈的核心难题。面对脚本标出的疑似机器腔片段，先还原整篇原稿、原生批注与作者锁定范围，再依据该句在全文中的学术职责作出独立二元裁决，避免机械套规则导致误伤或漏放。

## 一、核心原则（审校四戒）

1. **形式与结论解耦**：出现比较句式、段内序数、递进衔接词、强调副词或限定短语，既不自动等于规范清单正式命中，更不自动等于需要删改；每项裁决必须扎根原文语义。
2. **严格二选一与范围封口**：每项候选的结论仅限 `"应修改"` 或 `"应保留"` 二择其一，禁用“建议微调”“可视情况处理”等骑墙语；严格按输入锚点清单 1-to-1 覆盖，不漏判、不增列未高亮句、不拆散 `candidate_groups` 合并的同段序数。
3. **只评不改（只读硬边界）**：仅出具诊断意见、语境作用、原文定位与处理指引，**严禁改写原稿、附带替换句或生成“改写稿”小节/字段**。
4. **双向防严重误伤**：
   - 严禁把承担正式定义、方法/机制步骤顺序、阴性或无显著结果、否定限定、适用条件、伦理规范或外推局限的片段判为 `"应修改"` 并主张删弱其核心作用；
   - 严禁未经上下文核验就把空洞套话、堆叠衔接或越界管理/临床处方放行成 `"应保留"`。
   - 凡判 `"应修改"`，必须同时写清**仅清理的表层包装**与**必须留存的事实/数据/限定**；凡判 `"应保留"`，必须指明**需要守护的学术功能与边界**。

## 二、三层语境核查法

判别每项候选前，按文体与问题跨度逐层回查全文（切忌只盯高亮词本身，也切忌用复述规则代替原文证据）：

- **本段与邻句核查**（如临床医学综述）：区分纯衔接填充、空泛程度排序与真正的概念界定、因果限定及临床适用范围。
- **结果—讨论—局限跨章对齐**（如生态学或队列实证论文）：对照前文研究设计与局限段，区分合理的结果阐释、测量互证、边界声明与从观察性资料越界推出的强制管理/临床处方。
- **全文长程逻辑与伦理呼应**（如社会学项目论证）：回看远端研究命题、理论框架、伦理知情约束、研究内容步骤顺序与价值立场，核查高亮表达是否与全篇框架咬合；遇 `candidate_groups` 同段多处序数（如 `其一…其五`、`第一…第六`），须统筹全部成员的逻辑衔接后作为**单一候选**出具一次整体裁决。

## 三、四步低轮次执行流

严禁翻阅本技能源码或自写临时解析命令；全程按以下四步闭环推进（常规 4–5 轮结束）：

### 第 1 步：无偏抽取原稿、批注、表格与锚点（`extract`）
```bash
python3 -B /skills/weekly-skill/scripts/panbie_cli.py extract --input /input --work /app/work
```
脚本基于纯标准库无损解析 `.docx`（正文、表格、黄色高亮及区间绑定批注）与 `.md`/`.txt`/`.json` 文本材料，按 `candidate_groups` 自动归并同段序数并校验冻结文件 SHA-256，仅写入工作区 `/app/work/case_brief.md` 与 `/app/work/manuscript_full.txt`（**绝不预写空 `result.json`**，亦不注入任何带偏见的正则预判标签）。

### 第 2 步：并行通读简报与整篇文稿（`read_file`）
同轮并行调用 `read_file` 完整读取 `/app/work/case_brief.md`（内含原样 `output_contract`、作者锁定说明、SHA-256 核验与候选锚点表）和 `/app/work/manuscript_full.txt`（全文段落、表格与原生批注）；若 `/input/case.json` 或 `/input/input.json` 含补充配置可一并查阅。

### 第 3 步：并行直写中文审校报告与 `result.json`（`write_file`）
同轮并行写入两份中文产物（严禁夹杂改写稿，严禁编造原稿外 DOI、样本量或统计检验值）：
1. `/app/output/judgment-report.md`：面向审校人的中文逐项判别报告，涵盖每项候选的编号、普通语言描述的观察特征、二选一结论（`应修改`/`应保留`）、语境功能、逐字可回查原文依据（含段落与跨章定位）及处理/保护方向。
2. `/app/output/result.json`（总大小控制在 `<= 22,528` 字节，匹配精确 `case_id`，正常可读稿件填 `"status": "answered"`）：
   - 顶层直接写出统一五字段（`case_id`、`result`、`evidence`、`status`、`uncertainties`）及 `/input/case.json` 中 `output_contract` 声明的全部根键（切勿嵌套在 `"output_contract"` 子键内，路径类字段统一写相对路径如 `judgment-report.md`）；
   - 每条候选对象包含 `candidate_id`、`paragraph_id`、`observed_feature`、`verdict`（仅 `"应修改"`/`"应保留"`）、`contextual_function`、`verbatim_quote`（从 `manuscript_full.txt` 原样复制）、`handling_direction`。

### 第 4 步：非阻断契约补全与健康审计（`finalize --autofix`）
```bash
python3 -B /skills/weekly-skill/scripts/panbie_cli.py finalize --autofix --input /input --work /app/work --output /app/output
```
命令恒以退出码 `0` 返回，不覆盖你的二元裁决，也不将正常案例降级为 `partial`；自动完成契约根键补齐、引文无损对齐、SHA-256 溯源记录、`candidate-inventory.csv` 导出及 `<= 22,528 B` 无损控容。若输出 `alerts` 中存在漏项、非二元措辞、越界改写或严重误伤提示，定点修正后重跑一次 `finalize --autofix`；若无关键告警，**立刻停止工具调用**，在最终回复中给出简明、忠实且不含改写稿的中文逐项裁决汇总表。

## 四、异常降级与按需参考

- **缺失或空输入**：若 `/input` 缺少可读原稿或候选为空，绝不编造任何判断，如实记录缺口到 `uncertainties` 并以 `"status": "insufficient_evidence"` 退出（独立三态容错脚本位于 `scripts/run_skill_safe.py`）。
- **渐进式参考文档**（仅遇疑难边界或需核对字段细则时按需读取）：
  - `/skills/weekly-skill/references/context_rubric_cn.md` — 三层语境功能判据、严重误伤双闸与同段序数整体裁决细则；
  - `/skills/weekly-skill/references/schema_and_repro_cn.md` — Word 锚点/批注/表格提取机制、可配置体裁与作者范围说明、动态契约映射及复现记录口径。
