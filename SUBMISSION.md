# Scholarly Context Adjudicator 作品提交说明

## 好任务

科研期刊与课题评审机构在批量引入确定性规则脚本初筛“疑似 AI 表达”时，普遍面临一项结构性难题：脚本只能捕获表层词形（如段内序数词、认识论限定短语、过渡连接词或强调句式），却无法分辨该表达在具体学术语境中究竟属于无信息包装，还是承担着不可或缺的科学功能。一旦机械套用词表判错，极易误删核心操作性定义、阴性统计检验、样本与季节外推局限、伦理审批声明或方法流程顺序；反之，若未经跨章节核验就盲目放行空泛开场、堆叠套话或违背观察性研究前提的强制管理处方，同样会削弱审校把关价值。

`scholarly-context-adjudicator` 专门针对科研稿件中的**只评不改（judgment-only）语境二元复核**场景设计：
- **适用对象与典型输入**：附带黄色高亮或底纹锚点、表格、内容控件与原生批注的 Word 手稿（`.docx`），或带内联高亮标注的 Markdown/文本/PDF 稿件，配合 `case.json` 或 `input.json`（含 `candidate_groups` 序数归并映射、作者锁定批注及动态 `output_contract`）。
- **期望交付物**：与冻结候选严格 1-to-1 对齐的 `/app/output/candidate-inventory.csv`、可读中文判别报告 `/app/output/judgment-report.md`，以及 `<= 19,500 B` 的机器可读 `/app/output/result.json`（顶层同时写入统一五外层字段及全部 `output_contract` 根键，每项严格输出 `"应修改"` 或 `"应保留"`、语境功能、逐字可回查原文依据及处理/保护方向）。
- **明确边界**：严禁生成改写稿或替代段落，严禁扩大至未圈选句子，严禁拆散 `candidate_groups` 同段归并组，亦不编造稿件外的 DOI 或统计检验值。

## 好作品

本包采用零强制第三方依赖的纯 Python 3.10+ 分层架构，由入口 `SKILL.md`、四组核心引擎模块（`adjudicator_core/`）、统一 CLI 入口（`scripts/run_skill_safe.py`）、两份按需技术参考（`references/`）以及合成示例（`examples/marine_biogeochemistry_triage_demo/`）组成：

1. **事件驱动 OOXML 流式解析（`adjudicator_core/xml_stream_parser.py`）**：基于标准库 `zipfile` 与 `xml.etree.ElementTree.iterparse` 状态机按文档原始顺序扫描 `word/document.xml` 与 `word/comments.xml`，完整支持跨空 run 断裂的黄色 `<w:highlight>`/`<w:shd>` 高亮合并、跨段落 `<w:commentRangeStart>/<w:commentRangeEnd>` 批注区间绑定、表格与 `<w:sdt>` 内容控件穿透，以及 `<w:del>` 修订删除严格过滤；同时内置 Markdown/文本解析、受 `try/except ImportError` 保护的可选 PDF 读取与源文件 SHA-256 校验。
2. **输入归一化、序数归并与中性事实画像（`adjudicator_core/schema_consolidator.py`）**：统一兼容 Harbor `case.json`、Wenyon `input.json` 与 `review_notes.json` 等多套别名；严格依据 `candidate_groups` 的 `paragraph_anchor` 与成员列表将同段多处序数归并为单一冻结候选并动态推导编号前缀；为每条候选抽取纯客观中性事实（数值/单位/`p` 值、DOI/引文、Hyland 认识论限定四类词项、阴性统计、临床/伦理标记、界定与顺序结构及跨章节远距参照），简报中绝不植入带偏见的预判贬损标签。
3. **中性档案发布与紧凑输出（`adjudicator_core/dossier_publisher.py`）**：`ingest` 阶段写出 `candidate-inventory.csv`、`<= 6 KB` 的 `triage_brief.md` 与 `manuscript_dossier.txt`，并提供正向状态枚举对齐及 `<= 2 KB` 紧凑 JSON 标准输出控容。
4. **非破坏性 R01–R10 门禁与无损控容（`adjudicator_core/verdict_gatekeeper.py`）**：智能体直写报告与 `result.json` 后，`finalize --autofix` 通过递归生成器扫描与十项声明式规则门禁完成校验（五外层键与契约根键扁平闭环、1-to-1 冻结覆盖、严格二元裁决、只评不改防火墙、`>= 0.90` 引文对齐与自动贴合、定量/DOI/`p` 值守恒、Hyland 限定与阴性结果防误伤、零防御性推诿套话、紧凑 JSON `<= 19,500 B` 无损控容及伴随文件核查），绝不篡改合理裁决或将有效案例降级为 `partial`。
5. **复用与容错入口（`scripts/run_skill_safe.py`）**：指向任意新案例目录即可复用 `ingest -> read_file -> write_file -> finalize --autofix` 四步闭环；面对路径缺失或空对象 `{}` 时，三态安全模式以退出码 `0` 输出 `insufficient_evidence` 并在 `uncertainties` 诚实披露缺项。

## 好效果

以下均为本机离线执行的真实核验记录（未捏造任何外部评测分数）：

- **多特性 OOXML 与 R01–R10 对抗自检（`scripts/run_skill_safe.py --selftest`）**：在临时目录动态构造包含跨空 run 断裂黄色高亮、`<w:shd>` 底纹、跨段批注区间、表格内高亮、`<w:sdt>` 内容控件、`<w:del>` 修订删除及四步 `candidate_groups` 归并的真实 `.docx` 案例，全部 7 组测试一次性通过，覆盖正常闭环（8/8 候选去重统计准确）、契约提升/路径对象包裹/防 `partial` 降级、拆组/骑墙/改写拦截、引文 `>= 0.90` 贴合与伪造拦截、虚假 DOI/`p` 值与阴性结果误删拦截、防御推诿拦截，以及超 `19,500 B` 无损压缩与缺失/空输入三态退出码 `0`。
- **双样例离线验证与三态冒烟**：分别在全新的海洋生物地球化学示例（`examples/marine_biogeochemistry_triage_demo/`）与冰川学样例、路径缺失目录及空 `{}` 输入上验证了 `ingest`、独立安全模式及三态退出码 `0`；静态检查、语法检查（`pyflakes`）与单包合规校验均 0 报错、0 警告，全部 16 个文件均为纯 UTF-8 文本且无二进制文件或字节码残留。
- **方法论审稿样例复验（2026-12-30 R2 批次复核）**：在 7 候选方法学分诊本地样例上复测 7 轮完整四步闭环回放，核验 `candidate-inventory.csv`、`judgment-report.md` 与 `result.json`（`status="answered"`、`14.2 KB <= 19.5 KB`、零漏键）一次性落盘且未改动任何核心校验模块。
- **已知边界与限制**：核心模块纯离线运行，不对扫描图片型文档执行 OCR；若待审稿件为 PDF 且当前运行环境未安装可选 `pymupdf` 或 `pypdf`，程序将如实记录 `pdf_backend_unavailable` 至诊断与 `uncertainties` 中，绝不凭空补造原文段落。
