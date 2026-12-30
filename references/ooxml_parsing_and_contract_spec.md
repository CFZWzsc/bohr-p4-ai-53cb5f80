# OOXML 流式解析机制与输出契约控容规范

本说明记录 `scholarly-context-adjudicator` 的文档解析引擎（`adjudicator_core/xml_stream_parser.py`）、输入归一化器（`adjudicator_core/schema_consolidator.py`）与确定性审计器（`adjudicator_core/verdict_gatekeeper.py`）的技术契约，供复核与跨案例复用参考。

## 1. 纯标准库 OOXML 流式解析细节

入口脚本 `scripts/run_skill_safe.py` 仅依赖 Python 3.10+ 标准库即可无损读取 `.docx` 文件，基于 `xml.etree.ElementTree.iterparse` 按精确文档顺序处理以下结构：

1. **断裂高亮跨空 Run 合并**：同时识别 `<w:rPr><w:highlight w:val="yellow|lightyellow|darkyellow"/>` 与 `<w:rPr><w:shd w:fill="FFFF00|FFF2CC|FFFF99|FFEB9C|FFE699|FFF59D|FEF2CB|FFFACD"/>`。当相邻黄色高亮 `<w:r>` 之间穿插不含 `<w:t>` 文本的空 `<w:r>`（例如批注锚点 `<w:commentReference/>`、分页标记或纯格式 run）时，状态机保持高亮缓冲区开启，不会把同一高亮短语错误切碎。
2. **跨段落原生批注映射**：流式读取 `word/comments.xml` 提取 `w:id`、`w:author`、`w:date` 与完整正文；遍历 `word/document.xml` 时维护 `open_comment_ranges` 集合，从 `<w:commentRangeStart>` 到 `<w:commentRangeEnd>` 跨越多个 `<w:p>` 段落持续生效，并将对应批注关联到区间内全部段落与高亮片段。
3. **表格与内容控件穿透**：透明遍历 `<w:sdt>/<w:sdtContent>` 与 `<w:tbl>/<w:tr>/<w:tc>`，完整抽取表内单元格文本、表内高亮及表内批注，同时保留 `in_table=true` 定位标记。
4. **修订删除隔离**：进入 `<w:del>` 时递增删除深度计数器，严格跳过所有 `<w:delText>` 与删除态 run，避免已删草稿污染原文与引文匹配；正常保留 `<w:ins>` 插入文本。
5. **可选 PDF 与 SHA-256 溯源**：对所有输入稿件计算真实 SHA-256 并与 `input.json` 中声明的 `material.sha256` 比对；若提供 `.pdf`，`fitz` / `pypdf` 均包裹于 `try/except ImportError` 内，缺库时如实写入 `diagnostics` 而不报错或编造正文。

## 2. 统一外层字段、动态 `output_contract` 与 `<= 19,500 B` 控容

- **顶层扁平化**：`/app/output/result.json` 顶层必须同时包含：
  - 五项统一外层键：`case_id`、`result`、`evidence`、`status`、`uncertainties`；
  - 输入 `output_contract` 声明的全部根键（禁止嵌套在 `"output_contract"` 子对象内；`finalize --autofix` 会无损提升误嵌套键）。
- **路径对象与字符串双兼容**：若契约将报告键定义为 `{"type": "path", "value": "judgment-report.md"}`，输出必须维持对象形态且 `value` 使用相对路径（禁止前缀 `/app/output/`）；若契约定义为普通字符串路径，则保留相对字符串并校验目标文件非空。
- **状态枚举与零防御推诿**：有效可读稿件必须填写契约允许的正向完成态（默认 `"answered"`），`finalize --autofix` 绝不将有效案例降级为 `"partial"`，并拦截有效输入上的“由于缺乏数据”类防御性免责声明。
- **无损控容**：`/app/output/result.json` 严格不超过 `19,500` 字节。超限时 `finalize --autofix` 先切换为紧凑 JSON 分隔符（`separators=(",", ":")`），必要时仅渐进截断冗长非引文分析字段（如 `detailed_analysis`、`commentary`），绝不删除任何契约根键、候选记录或 `verbatim_quote`。
- **三态容错**：输入路径缺失或为空 JSON `{}` 时，返回退出码 `0` 并写出 `status: "insufficient_evidence"` 的合法契约 JSON。
