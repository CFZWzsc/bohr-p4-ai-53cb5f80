---
name: scholarly-context-adjudicator
description: Contextual scholarly adjudication separating flagged AI-style surface patterns from genuine editorial flaws under strict judgment-only boundaries, OOXML highlight/comment streaming, Hyland epistemic hedge conservation, and deterministic contract gating.
---

# 学术写作语境裁决引擎（Scholarly Context Adjudicator）

当确定性规则脚本在科研手稿中圈出疑似“机器写作痕迹”的候选片段时，本技能负责执行**只评不改（judgment-only）**的语境化二元复核。核心准则：**表层词形或句式触发绝不自动构成编辑错误**；每条裁决必须扎根原文段落、相邻句群、跨章节局限说明与审校批注，严密保护学术定义、方法步骤、阴性统计、Hyland 认识论限定与伦理边界。

## 一、输入兼容与 Schema 别名映射

本引擎原生适配 Harbor 与 Wenyon 两套输入规范，所有字段别名均由 `ingest` 阶段自动归一化：

| 逻辑项 | 支持的输入别名与形态 | 解析与归一化行为 |
| :--- | :--- | :--- |
| 配置文件 | `case.json`、`input.json`、嵌套 `*/input.json` 或直接 JSON 路径 | 自动合并配置并锁定相对路径基准目录 |
| 案例标识 | `case_id` / `id` / `caseId` | 精确锁存至输出根键 `case_id`，缺失时回退目录名 |
| 原稿材料 | `material`（对象 `path`/`sha256` 或字符串）、`materials` 列表、目录内 `.docx`/`.md`/`.txt`/`.tex`/`.pdf` | 优先流式解析 `.docx` 并核验 SHA-256；PDF 经 `try/except ImportError` 安全降级 |
| 任务与批注 | `task.md`、`common_task`、`common_output`、`instruction`/`task_instruction`、`review_notes.json`/`author_comments.json` 及 Word `word/comments.xml` | 聚合作者范围、锁定条款与批注作者/日期/正文，支持跨段批注区间绑定 |
| 序数归并 | `candidate_groups`（含 `id`、`paragraph_anchor`、`members`、`scope`、`reference_boundary`） | 将同段多处序数高亮归并为单一冻结候选；动态推导未命名候选前缀（如 `C01-`/`MT-`/`MB-`/`E`） |
| 路径契约 | `output_contract` 中 `{"type":"path","value":"judgment-report.md"}` 或裸字符串路径 | 保留路径对象结构并转为 `/app/output/` 下相对路径，校验目标文件存在且非空 |

## 二、四步极速执行闭环

标准执行全程 **4 轮完成**。运行期间**禁止**翻阅 `/skills/weekly-skill/adjudicator_core/` 或 `scripts/` 源码、禁止重新打开原始 `.docx`/`.pdf`、禁止编写临时 `python3 -c` 脚本或重复列目录。

### 第 1 步：流式文档解析与中性事实提取（`ingest`）
```bash
python3 -B /skills/weekly-skill/scripts/run_skill_safe.py ingest --input /input --work /app/work --output /app/output
```
脚本依托纯标准库 `zipfile` + `xml.etree.ElementTree.iterparse` 按精确文档顺序解析 Word 正文、表格、`<w:sdt>` 内容控件、跨空 run 断裂的黄色 `<w:highlight>`/`<w:shd>` 高亮及跨段 `<w:commentRangeStart>/<w:commentRangeEnd>` 批注，严格跳过 `<w:del>` 修订删除内容；按 `candidate_groups` 归并同段序数，生成 `/app/output/candidate-inventory.csv`、`/app/work/triage_brief.md`（`<= 6 KB`）与 `/app/work/manuscript_dossier.txt`。工作区简报仅展示**中性客观事实**（数值/单位/`p` 值、DOI/引文、Hyland 限定词、阴性统计、临床/伦理标记与远距章节参照），绝不向你灌输带偏见的预设贬损标签。

### 第 2 步：并行研读简报与全文档案（`read_file`）
同轮并行调用 `read_file` 读取 `/app/work/triage_brief.md`、`/app/work/manuscript_dossier.txt` 以及 `/input/case.json`（若存在）。切勿打开内部机器文件 `adjudication_state.json`。

### 第 3 步：并行直写中文审校报告与 `result.json`（`write_file`）
综合本段、邻句与跨章节语境独立判断每条冻结候选，同轮并行写入两份中文核心产物：
1. **`/app/output/judgment-report.md`**：按冻结编号逐项呈现观察特征（可用普通语言描述）、严格二选一的 `应修改` 或 `应保留`、语境功能、原文逐字回查依据、处理或保护方向；**严禁附带任何改写后段落、替代句或“改写稿”标题章节**。
2. **`/app/output/result.json`（紧凑上限 `<= 19,500` 字节）**：
   - **扁平根键齐备**：顶层必须同时写出五项统一外层字段（`case_id`、`result`、`evidence`、`status`、`uncertainties`）以及 `output_contract` 中声明的**全部根键**（严禁外包 `"output_contract": {...}`，必需键不可为空）。
   - **正向状态与零推诿**：可读有效稿件统一填契约允许的正向完成态（默认 `"answered"`；**绝不可降级为 `"partial"`**，严禁写出“由于缺乏数据”等防御性推诿套话）。
   - **1-to-1 冻结范围**：严格覆盖 `ingest` 输出的全部候选编号，不漏判、不扩编未高亮句、不拆散 `candidate_groups` 合并项。顶层与单条裁决结构示意如下：
```json
{
  "case_id": "<exact case_id>",
  "status": "answered",
  "result": {
    "read_only_mode": true,
    "judgments": [{
      "candidate_id": "C01-1", "paragraph_id": "P002",
      "observed_feature": "段首宏大背景铺垫", "verdict": "应修改",
      "contextual_function": "纯装饰性开场，未承载科学限定或定义功能",
      "verbatim_quote": "<exact substring from manuscript_dossier.txt>",
      "handling_direction": "仅删去空泛开场修饰，完整保留研究主题、样本量与原句 DOI。"
    }]
  },
  "evidence": [{"candidate_id": "C01-1", "paragraph_id": "P002", "quote": "<verbatim excerpt>"}],
  "uncertainties": [],
  "<every_output_contract_root_key>": "<populated value or {type:'path', value:'judgment-report.md'}>"
}
```

### 第 4 步：非破坏性确定审计与控容（`finalize --autofix`）
```bash
python3 -B /skills/weekly-skill/scripts/run_skill_safe.py finalize --input /input --work /app/work --output /app/output --autofix
```
审计器按 `R01–R10` 校验并自动完成安全机械修复（提升误嵌套契约键、规范相对路径对象、对齐 `>= 0.90` 引文、无损压缩至 `<= 19,500 B`），stdout 恒控于 `<= 2 KB` 紧凑 JSON，且绝不覆盖你的裁决或将有效案例降为 `partial`。返回 `"ok": true` 时**立刻停止工具调用**并输出精炼中文总结；否则按 `fail_reasons` 定点修补后重跑一次。

## 三、Hyland 认识论限定与学术信息守恒准绳

科研文本的严谨度依赖精确的认识论校准与数据守恒，裁决时须严守下列不可侵犯的不变量：

1. **Hyland (1998) 认识论限定四类词项（默认保护，切忌视作机器腔删改）**：
   - **情态限定（Modal Hedges）**：`可能`/`或许`/`未必`/`may`/`might`/`could`——表达不确定性与工作假说边界；
   - **认识动词（Epistemic Lexical Verbs）**：`提示`/`倾向于`/`suggest`/`indicate`/`appear`——区分统计关联与严格因果；
   - **程度副词/形容词（Epistemic Adverbs/Adjectives）**：`初步`/`相对`/`潜在`/`tentatively`/`partially`/`potentially`——标示证据成熟度；
   - **适用范围限定（Scope Limiters）**：`仅适用于`/`受限于`/`不能直接外推`/`观察性研究`/`单中心`/`横断面`——限定外推半径。
2. **定量、有效数字、引文与阴性结果守恒**：
   - 凡出现样本量（`n = ...`）、精确 `p` 值、置信区间、单位、不等号、DOI 或文献引文，即使该句因外围修辞判为 `应修改`，`handling_direction` 亦必须明示**完整保留全部定量信息与引文锚点**，绝不可主张删去或改弱，更不得捏造原稿不存在的 DOI 或 `p` 值。
   - **阴性/无显著差异结果**（如 `未见显著相关（p = 0.46）`、`无统计学差异`）和**理论否定范围**（如 `并非全盘否定…`）承担防止确认偏倚的核心功能，必须判为 `应保留`。
3. **临床、伦理与流程结构保护**：
   - 承担正式操作性定义（`定义为`/`界定为`/`是指`）、临床适应证/禁忌、伦理审批/知情同意/隐私匿名条款，以及由 `candidate_groups` 归并的多步机制或方法顺序（如 `其一…其五`、`第一…第六`），必须结合整段功能整体裁决，严禁因表层序数词命中而误伤或拆组。

## 四、跨体裁语境核查与防过度编辑护栏

| 体裁与核查跨度 | 典型 `应保留`（严防严重误伤） | 典型 `应修改`（窄幅清理，不改稿） |
| :--- | :--- | :--- |
| **近距段落与邻句**（如医学文献综述） | 操作性概念界定、因果限定条件、临床适用人群边界、阴性检验统计量、同段归并机制链条。 | 空洞宏大背景起手（如“在当今…日新月异时代背景下”）、同义总结连接语多层堆叠、零信息装饰副词。 |
| **结果—讨论—局限跨章对齐**（如生态/海洋/队列实证研究） | 独立测量互证、敏感性检验阐释、观察性/季节/单中心外推局限与审慎推断。 | 脱离观察性或横断面设计前提直接推出强制性管理/工程/临床处方（须回查远距局限段核实）、无数据支撑的极端夸饰。 |
| **全文长程逻辑与伦理呼应**（如社会学项目论证） | 研究命题边界、理论框架否定说明、知情同意与隐私伦理声明、按 `candidate_groups` 归并的多部分研究设计顺序。 | 与后文方法及伦理边界脱节的空泛价值口号、无实证支撑的宏大拔高。 |

- **反过度编辑自查清单**：写完两份产物前核对四点——(1) 是否每条 `应修改` 都同时写明“只剥离哪处空泛包装 + 必保哪些事实/数据/引文”？(2) 是否每条 `应保留` 都指明了具体语境功能与原文句位？(3) 是否零改写段落、零骑墙结论、零拆组？(4) `result.json` 是否控制在 `19,500 B` 以内且不含任何防御性推诿套话？

## 五、R01–R10 确定性门禁速查与异常降级

| 门禁 | 核验内容 | 失败时的定点修补方式 |
| :--- | :--- | :--- |
| `R01` / `R09` / `R10` | 五外层键 + `output_contract` 顶层扁平齐备、正向 `status`、路径文件存在、`<= 19,500 B`、`candidate-inventory.csv` 与 `judgment-report.md` 齐全 | 补齐缺失根键或报告内容，缩短非引文冗余描述后重跑 `finalize --autofix` |
| `R02` / `R03` | 冻结候选 1-to-1 覆盖（零漏判、零扩编、零拆组、零冲突），`verdict` 仅限 `"应修改"`/`"应保留"` | 对照 `triage_brief.md` 核对编号并消除骑墙表述 |
| `R04` | 只评不改防火墙（禁止改写键与“改写稿”标题章节） | 删除任何替代段落或改写章节，仅保留诊断与处理方向 |
| `R05` / `R06` | `verbatim_quote` 与原稿对齐 `>= 0.90`；零虚构 DOI/`p` 值；不主张删除定量或引文 | 从 `manuscript_dossier.txt` 原样复制引文并删除未在原稿出现的统计量/DOI |
| `R07` / `R08` | 严防主张删除 Hyland 限定/阴性结果/定义/伦理；有效稿件零防御性推诿套话 | 修正误伤性处理方向并删去“由于缺乏数据”等免责套话 |

- **三态安全降级**：仅当 `/input` 路径缺失、无可读稿件或输入为空 `{}` 时，输出 `status: "insufficient_evidence"` 并在 `uncertainties` 如实登记缺口（独立三态容错调用：`scripts/run_skill_safe.py --case <path> --output <path>`）。
- **按需扩展参考**（仅遇疑难语境或需核对 XML/契约细则时查阅，常规流程无需读取）：
  - `/skills/weekly-skill/references/hyland_hedges_and_context_rubric.md` — Hyland 认识论限定四维分类、定量阴性守恒与严重误伤双闸细则；
  - `/skills/weekly-skill/references/ooxml_parsing_and_contract_spec.md` — OOXML 流式高亮/批注/删除过滤机制、Schema 别名与 `19,500 B` 契约控容规范。
