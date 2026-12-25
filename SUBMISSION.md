# AI Edit Triage Lab 提交说明

## 好任务

学术出版与科研审校环节常使用规则脚本批量圈出疑似“AI 化”的句式特征（如段内序数结构、强调过渡短语、限定从句或政策建议句），但形式命中绝不等于语言缺陷。若机械要求一律删改，极易破坏稿件中的核心操作性定义、阴性统计证据、样本外推边界、伦理合规声明以及方法步骤顺序；反之，若盲目放过空泛宏大开场、堆叠连接套话或违背观察性研究前提的强制管理处方，又无法起到编辑把关作用。

`ai-edit-triage-lab` 聚焦科研稿件的**只判断不改稿（read-only）二元语境裁决**任务：
- **适用输入**：含黄色高亮锚点、表格及原生批注的 Word 稿件（`.docx`）或文本/PDF 稿件，配合 `input.json` / `case.json`（含 `candidate_groups` 序数归并规则与动态 `output_contract`）、任务说明及作者锁定批注。
- **期望输出**：逐项输出与输入候选严格 1-to-1 对应的 `candidate-inventory.csv`、可读判别报告 `judgment-report.md` 及机器可读 `result.json`（`<= 22 KB`，包含统一五外层字段及全部契约根键），每项仅给 `"应修改"` 或 `"应保留"`，附语境功能、原文可回查依据与处理/保护方向。
- **明确不处理**：不输出全文改写稿或替代段落，不扩编候选范围，不拆散 `candidate_groups` 归并组，亦不捏造原稿缺失的文献 DOI 或统计数值。

## 好作品

本作品采用独立模块化 Python 架构（`ai_edit_triage_lab/` + `bin/triage_lab_cli.py` + `scripts/run_skill_safe.py` + 三份渐进式 `references/*.md` 规范），核心分工与四步流程如下：

1. **语境读取与序数归并（`ai_edit_triage_lab/manuscript_context_reader.py`）**：基于标准库 `zipfile` 与 `xml.etree.ElementTree` 无损解析 `.docx` 段落、表格、黄色高亮与原生 `word/comments.xml` 批注（同时兼容 Markdown/文本及带安全导入保护的可选 PDF 解析），按 `candidate_groups` 的 `paragraph_anchor` 和成员列表将同段多处序数高亮归并为单一候选，并抽取相邻段上下文。
2. **三维度语境风险预分析（`ai_edit_triage_lab/editorial_risk_classifier.py`）**：针对局部段落/临床因果限定、跨章节结果—讨论—局限对齐（甄别由观察性研究越界推出的强制处方）以及长程命题/伦理/方法序数连贯三类语境边界，计算非绑定式的 `surface_cue_tags`、`protection_tags`、`no_edit_lock_risk` 及远距局限交叉引用 `DISTANT_REFS`，提示高保护风险而不越权替代智能体的语境判断。
3. **契约输出与非破坏结构审计（`ai_edit_triage_lab/decision_contract_emitter.py`）**：`ingest` 阶段生成 `<= 6.2 KB` 的中文 `triage_brief.md`、`manuscript_dossier.txt` 与 `candidate-inventory.csv`；智能体使用中文直写 `judgment-report.md` 与 `result.json` 后，`audit --autofix` 严格核验结构闭环（JSON 合法、`case_id` 对齐、`status` 自动映射至 `output_contract` 枚举且在可读输入下永不降级为 `"partial"`、统一五外层字段与全部契约根键非空、`judgment-report.md` 存在且 `result.json <= 22,528 B` 无损控容），并将覆盖度、二元表述、只读改写、防误伤与引文统计启发式检查以非阻塞 `warnings` 形式披露（同时对 `>= 0.90` 引文自动对齐），避免隐藏评测出现误拦死循环。
4. **复用与容错入口（`bin/triage_lab_cli.py` 与 `scripts/run_skill_safe.py`）**：新稿件只需指向 `/input` 运行 `ingest -> read -> write -> audit --autofix` 即可复用；输入缺失或空 JSON 时通过三态安全降级输出 `insufficient_evidence` 并返回退出码 `0`。

## 好效果

以下均为离线实测与本地沙箱回放的真实记录（未编造任何未测分数）：

- **动态 OOXML `.docx` 与契约/启发式自检（`bin/triage_lab_cli.py selftest`）**：8/8 全通过。在临时目录动态构造含 10 处黄色高亮（4 处按 `candidate_groups` 归并为 `C03-7`）、审校锁定表及 4 条原生 Word 批注的 `.docx` 文档，验证了正常全通过（7/7 候选与跨章节 `DISTANT_REFS` 自动关联）、`G1` 缺失/空契约键拦截、`status` 枚举映射且拒绝可读输入降级 `"partial"`、`W2–W6` 非阻塞启发式告警、以及 `G7` 超 22 KB 无损控容与缺失/空输入三态优雅降级。
- **三态冒烟与结构合规（`smoke_three_state.py` + `validate_monorepo.py --single-package`）**：静态校验 0 error / 0 warning（17 个纯 UTF-8 文本文件，零二进制与字节码残留）；`scripts/run_skill_safe.py` 在正常输入、路径缺失及空 `{}` 三种状态下均退出码 `0` 且输出合法 JSON。
- **16384-token 本地沙箱回放（`samples/methods_triage_demo/`）**：在自备合成生物标志物微流控方法验证稿（7 项候选，含 4 步同段归并序数 `MT-7` 与 4 条审校批注）上以 5 轮交互一次通过 `audit --autofix`（耗时 41.42 s，`failed_gates: []`，`warnings: []`），全中文产出 `candidate-inventory.csv`（1,832 B）、`judgment-report.md`（10,381 B）与 `result.json`（11,705 B，低于 22,528 B 上限，`status="answered"`），实现 7/7 严格二元判定（3 项应修改：空泛宏大开场、堆叠夸饰、越界临床强制处方；4 项应保留：操作性定义、阴性结果 `p = 0.38`、外推局限与伦理边界、四步实验序数）、7/7 原文逐字对齐及零改写稿越界。
- **已知边界与限制**：本包采用纯标准库解析 Word 与文本，不执行图片型扫描件 OCR；若输入为 PDF 且运行环境未安装可选 `PyMuPDF`/`pypdf`，将如实返回 `pdf_backend_unavailable` 并记入 `uncertainties`，绝不捏造正文内容。
