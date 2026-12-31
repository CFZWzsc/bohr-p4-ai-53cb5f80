# Scholarly Context Adjudicator（Wave-4 Split-Turn 跨章节协同版）作品提交说明

## 场景与设计目标

期刊编辑部与科研项目评审在采用规则脚本初筛手稿“疑似机器写作痕迹”时，常同时面临两类高风险偏差：其一，规则仅能匹配序数枚举、认识论限定词、否定统计或过渡连接语等表层形式，若机械判改极易严重误伤正式操作性定义、阴性统计结果、外推适用边界、伦理审批条款与实验方法顺序；其二，若未跨章节核对方法、结果与局限段落，又容易放行宏观套话开场、多层堆叠连接词或违背观察性/单中心设计前提的绝对强制处方。

`scholarly-context-adjudicator` 面向科研稿件的**只评不改（judgment-only）语境二元复核**任务，采用**完整基准 + 跨章节精修三步无损架构**：
- **四形态输入兼容与无损流式解析**：统一入口 `/skills/weekly-skill/scripts/run_skill.py` 原生兼容 `/input/case.json`、`/input/input.json`、嵌套 `environment/cases/*/input.json` / `cases/*/input.json` 与独立 `--case <path> --output <dir>`，使用纯 Python 3.10+ 标准库解析带黄色高亮/底纹、表格、`<w:sdt>` 内容控件与跨段原生批注的 `.docx`（以及 `.md`/`.txt`/`.tex` 与受保护可选 `.pdf`）。
- **首轮完整基准交付与三步单文件精修**：Step 1（`prepare`）一次性完成 OOXML 解析、上下文聚合与确定性基准裁决，立即发布完整通过 `R01–R12` 核验的正向成品 `/app/output/result.json`（`status="answered"`，`<= 19,000 B`）、`/app/output/judgment-report.md` 与 `/app/output/candidate-inventory.csv`，并按 `<= 7,200` 字符（零截断）生成紧凑卷宗 `/app/work/ooxml_index.md` 与 `1–2` 份 `/app/work/ooxml_chunk_*.md`；Step 2 一轮并行精读卷宗后仅写入 1 个紧凑 JSON 载荷 `/app/work/ooxml_verdicts_payload.json`（`<= 9,500 B`）；Step 3（`finalize --autofix`）执行非阻塞 `R01–R12` 确定性审计，非破坏性归并合规裁决并自动合成完整五段式中文 `judgment-report.md`，或在增强文件缺失/为空/无效时无损保留 Step 1 的完整 `status="answered"` 成品并以退出码 `0` 结束。

## 系统模块与工程架构

全包坚持纯标准库零强制依赖设计，由 `SKILL.md`、五组 clean-room 核心模块（`adjudicator_core/`）、标准 CLI 入口（`scripts/run_skill.py`）、两份按需技术参考（`references/`）与合成海洋生物地球化学演示案例（`examples/marine_biogeochemistry_triage_demo/`）组成：

1. **事件驱动 OOXML 流式解析器（`adjudicator_core/xml_stream_parser.py`）**：依托 `zipfile` 与 `xml.etree.ElementTree.iterparse` 状态机按文档原始顺序解析 `word/document.xml` 和 `word/comments.xml`，无缝拼接跨空 run 断裂的黄色 `<w:highlight>`/`<w:shd>` 高亮，跨段落绑定 `<w:commentRangeStart>/<w:commentRangeEnd>` 批注，穿透表格与 `<w:sdt>` 内容控件并严格过滤 `<w:del>` 修订删除；同时提供 SHA-256 溯源校验与 `try/except ImportError` 保护的可选 PDF 读取。
2. **输入归一化与中性事实画像器（`adjudicator_core/schema_consolidator.py`）**：自动识别四类输入拓扑并隔离同级案例；依据 `candidate_groups` 合并同段多处序数高亮为单一冻结候选；结合段落锚点、显式编号与唯一 `p` 值关联外部审校意见；为每条候选构建客观中性事实画像（数值/单位/`p` 值、DOI/引文、Hyland 四类认识论限定、阴性/否定标记、临床伦理标记、界定/顺序标记及宽窗口邻段与远距跨章对照锚点）。
3. **分块档案与首轮基准发布器（`adjudicator_core/dossier_publisher.py`）**：自动将候选详档、原生批注、表格与全文段落流按 `<= 5,800 B` 切块写入 `/app/work/ooxml_chunk_01.md`..，生成不含预设结论的 `/app/work/ooxml_index.md`，协同发布首轮完整的 `status="answered"` 成品并在 `<= 1,480 B` 紧凑标准输出中列明分块路径。
4. **无损归并发布引擎（`adjudicator_core/span_triage_engine.py`）**：首轮由 `BaselineTriageReference` + `publish_final_deliverables` 完整交付七键结构化 `protection_ledger`、`audit_provenance`、`must_not_lose` 与全组序数原文；Step 3 读入并审计可选精修载荷与报告正文，完整保留全部合规的 keep-vs-edit 语境裁决与深度学术论述，自动同步摘要与报告正文中的 `应修改/应保留` 二元计数，仅在单条缺失或触犯硬事实不变量时触发单点外科兜底；若精修文件缺失、为空或无效，则原样无损保留 Step 1 完整成品。
5. **非阻塞 R01–R12 确定性审计器（`adjudicator_core/verdict_gatekeeper.py`）**：核查顶层五外层键与动态 `output_contract` 扁平化、正向终态 `status="answered"`、1-to-1 候选覆盖、严格二元裁决、只评不改防火墙、`>= 0.90` 引文对齐、数值/DOI/`p` 值守恒、严重误伤双闸、零防御推诿、`100..19,000 B` 无损控容、伴随文件齐全、`R11` 零残留及 `R12` 文本二元计数一致性；入口 `main()` 外包顶层 `try/except` 保障非阻塞退出码 `0` 与缺失/空输入三态降级（`insufficient_evidence`）。

## 离线核验与合规测试记录

以下均为本机纯离线实测的真实运行记录（不虚构任何在线评分）：

- **11 项完整基准、无损归并与对抗自检全通过（`/skills/weekly-skill/scripts/run_skill.py --selftest`）**：在临时目录构造涵盖断裂黄色高亮、`<w:shd>` 底纹、跨段批注、表内高亮、`<w:sdt>` 内容控件、`<w:del>` 删除过滤、四/五步 `candidate_groups` 归并、科研编号防劫持/跨引用批注以及置信区间/复字单位保真与计数自动同步的多特征 `.docx` 案例，全部 `11/11` 项测试通过：
  - `T01`：Step 1 `prepare` 单轮精准解析全部 OOXML 边界，立即交付通过 `R01–R12` 核验的完整 `status="answered"` 成品与 `<= 6,000 B` 分块档案；并在无增强文件及畸形/违规增强文件两类场景下通过 `finalize --autofix` 逐字节无损保留验证；
  - `T02`：完整三步精修闭环（写入合法 `ooxml_verdicts_payload.json` + `ooxml_adjudication_report.md` -> `finalize --autofix`）100% 保留智能体边界裁决与报告正文，保持 `status="answered"` 并输出 `<= 1,480 B` `DONE_STOP_NOW`；
  - `T03` & `T04`：单点外科兜底与引文微修隔离验证（合规智能体条目与微漂移引文全部保留，缺失/违规单条精准修复，未知扩编 ID 自动剔除，含改写稿或 `TODO` 残留的报告草稿安全拦截并重合成）；
  - `T05`–`T11`：四形态输入拓扑自动识别、`R01–R12` 全部对抗规则精准拦截、`> 19,000 B` 紧凑 JSON 无损控容、缺失/空输入三态降级、`IRB-2025-0412`/`COVID-19`/`IL-6` 防误劫持与多 ID 跨引用批注精确绑定、首轮与归并双态 `95% CI: 0.91–1.19` 与 `6 个月` CSV 保真、摘要/报告错计数自动同步（`7/3 -> 6/4`）、归并全组摘录与七键结构化 `protection_ledger` 核验全通过。
- **内置合成示例与多案例端到端实测**：内置 `examples/marine_biogeochemistry_triage_demo` 与实测 `.docx` 案例均完整通过 Step 1 `prepare` 单轮直出 `status="answered"`（`result.json <= 19,000 B`、伴随文件齐全、分块均 `<= 6,000 B`）及 Step 3 `finalize --autofix` 无损回退与增强归并验证（`ok=true`、`DONE_STOP_NOW`）。
- **静态与原创合规核验**：`pyflakes` 全模块 `0` 告警、零 `__pycache__` 字节码、入口 `main()` 顶层 `try/except` 守卫核验通过、全部模块名与 `/app/work/ooxml_*` 工作文件零旁路重叠。
- **运行边界**：纯离线执行，不对扫描图片型 PDF 做 OCR；缺省无 `pymupdf`/`pypdf` 时如实写入 `pdf_backend_unavailable` 诊断而不伪造文稿内容。
