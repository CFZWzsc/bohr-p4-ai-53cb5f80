# OOXML 流式解析机制、分块档案与契约控容规范

本说明记录 `scholarly-context-adjudicator` 的流式文档解析器（`adjudicator_core/xml_stream_parser.py`）、输入归一化器（`adjudicator_core/schema_consolidator.py`）、分块档案发布器（`adjudicator_core/dossier_publisher.py`）、分段协同裁决归并器（`adjudicator_core/span_triage_engine.py`）与确定性审计器（`adjudicator_core/verdict_gatekeeper.py`）的技术契约。

## 1. 纯标准库 OOXML 流式解析细节

统一入口 `/skills/weekly-skill/scripts/run_skill.py` 仅依赖 Python 3.10+ 标准库即可无损读取 `.docx` 文件，基于 `xml.etree.ElementTree.iterparse` 按精确文档顺序处理以下结构：

1. **断裂高亮跨空 Run 合并**：同时识别 `<w:rPr><w:highlight w:val="yellow|lightyellow|darkyellow"/>` 与 `<w:rPr><w:shd w:fill="FFFF00|FFF2CC|FFFF99|FFEB9C|FFE699|FFF59D|FEF2CB|FFFACD"/>`。当相邻黄色高亮 `<w:r>` 之间穿插不含 `<w:t>` 文本的空 `<w:r>`（例如 `<w:commentReference/>` 或分页锚点）时，状态机保持高亮缓冲区连续，防止同一短语被错误切碎。
2. **跨段落原生批注映射**：流式读取 `word/comments.xml` 提取 `w:id`、`w:author`、`w:date` 与正文；遍历 `word/document.xml` 时维护 `open_comment_ranges`，使跨段 `<w:commentRangeStart>/<w:commentRangeEnd>` 自动绑定区间内全部段落与高亮片段。
3. **表格与内容控件穿透**：透明遍历 `<w:sdt>/<w:sdtContent>` 与 `<w:tbl>/<w:tr>/<w:tc>`，完整保留表内单元格文本、高亮与批注，并附带 `in_table=true` 定位标记。
4. **修订删除隔离**：进入 `<w:del>` 时递增删除深度计数，严格跳过所有 `<w:delText>` 与删除态 run；正常保留 `<w:ins>` 插入内容。
5. **可选 PDF 与 SHA-256 溯源**：计算所有输入稿件真实 SHA-256 并校验 `material.sha256`；若输入为 `.pdf`，`fitz` / `pypdf` 均受 `try/except ImportError` 保护，缺库时如实登记至 `diagnostics` 而不报错或杜撰内容。

## 2. 完整基准 + 跨章节精修三步工作区、契约扁平化与 `<= 19,000 B` 控容

- **Step 1（`prepare`）确定性解析、完整基准交付与零截断紧凑卷宗**：单轮内解析全部候选及其邻段、表格、批注与远距跨章锚点，立即发布通过 `R01–R12` 核验的完整基准成品 `/app/output/result.json`（`status="answered"`，`<= 19,000 B`）、`/app/output/judgment-report.md` 与 `/app/output/candidate-inventory.csv`；同时按严格 `<= 7,200` 字符（零 `read_file` 截断）切分输出紧凑卷宗 `/app/work/ooxml_index.md` 与 `/app/work/ooxml_chunk_01.md`..（常规稿件仅 `2–3` 个文件）。
- **Step 2 单文件精修载荷**：智能体一轮并行读完紧凑卷宗后，仅调用 1 次 `write_file` 写入 `/app/work/ooxml_verdicts_payload.json`（推荐 `5,500–8,500 B`，上限 `<= 9,500 B`，含 `must_not_lose` 与非骑墙 `uncertainties`），无需手写 Markdown 报告或额外脚本。
- **Step 3（`finalize --autofix`）非阻塞 `R01–R12` 核验、自动报告合成与无损归并**：当 `/app/work/ooxml_verdicts_payload.json` 存在合规精修裁决时，非破坏性地归并全部合规智能体判断并自动合成完整五段式中文 `/app/output/judgment-report.md`（同步兼容可选 `ooxml_adjudication_report.md`），自动执行 `R12` 二元计数对齐、归并全组引文补全、七键结构化 `protection_ledger` 合成与可核验 `audit_provenance` 更新；若精修文件缺失、为空或格式无效，则无损保留 Step 1 的完整 `status="answered"` 成品并以退出码 `0` 输出 `DONE_STOP_NOW`。
- **顶层扁平化与无损控容**：`/app/output/result.json` 顶层直写五项统一外层键（`case_id`、`status`、`result`、`evidence`、`uncertainties`）及全部 `output_contract` 根键与基准超集键，严格采用紧凑编码（`separators=(",", ":")`）并控容于 `100..19,000 B`。
- **四形态输入与三态容错**：兼容 `/input/case.json`、`/input/input.json`、嵌套 `environment/cases/*/input.json` / `cases/*/input.json` 与 `--case <path> --output <dir>`；路径缺失或空 `{}` 时以退出码 `0` 输出 `status="insufficient_evidence"`。
