# Word 锚点读取、可配置契约与复现记录规范

## 一、Word 锚点与多格式输入解析机制

本技能的 `yujing_panbie/ooxml_stream.py` 与 `yujing_panbie/anchor_linker.py` 采用确定性离线流程解析输入：

1. **双配置自动识别**：兼容 Wenyon `input.json`（含相对路径 `material.path`、`material.sha256`、`common_task`、`common_output` 与 `candidate_groups`）及 Harbor `case.json`（含 `output_contract`、`candidates`、`genre`、`author_scope`、`locked_segments` 等可配置项）。
2. **OOXML 无损流式提取**：通过纯标准库读取 `.docx` 的 `word/document.xml` 与 `word/comments.xml`：
   - 保留正文段落、章节标题与表格全部内容，按原始阅读顺序编号（`P001` 起）；
   - 通过 `commentRangeStart` / `commentRangeEnd` / `commentReference` 区间栈精确关联批注与对应高亮片段；
   - 跨越空文本运行块、批注锚点与拼写检查标记连续拼合黄色高亮，避免单条高亮被拆成多条；
   - 严格区分正文真实黄色高亮（`w:highlight`）与表格表头浅黄底纹（`w:shd`），同时扫描表格中的脚本候选清单以交叉核对候选编号；
   - 依据 `candidate_groups` 的 `paragraph_anchor` 与 `members` 将同段多处序数合并为唯一候选。
3. **可配置参数复用**：新案例可在 `input.json` / `case.json` 中自由配置学科体裁（`genre` / `difficulty`）、作者编辑范围（`author_scope` / `instruction`）、锁定段落（`locked_segments`）、分组规则（`candidate_groups`）及自定义 `output_contract`，无需改动任何脚本代码即可复用。

## 二、统一外层字段与动态契约对齐

`/app/output/result.json` 必须同时满足统一五外层字段与运行时 `output_contract` 的全部顶层键（严禁嵌套在 `"output_contract"` 对象内部），且总字节数控制在 **`<= 22,528 B`（22 KB）**：

| 顶层字段 | 必需性 | 语义与填报规范 |
|---|---|---|
| `case_id` | 必需 | 与输入 `case_id` 精确逐字一致（如 `C01`、`C02`、`C03` 或自定义编号）。 |
| `status` | 必需 | 正常可读案例完成填 `"answered"`（若 `output_contract.status` 指定枚举，则取对应完成态）；缺失或空输入填 `"insufficient_evidence"`；绝不把完整完成的正常案例静默降级为 `"partial"`。 |
| `result` | 必需 | 主裁决对象，内含 `read_only_mode: true`、`summary` 及逐候选裁决数组 `judgments`（每项含 `candidate_id`、`paragraph_id`、`observed_feature`、`verdict`、`contextual_function`、`verbatim_quote`、`handling_direction`）。 |
| `evidence` | 必需 | 可回查依据数组，记录各候选的原文定位、逐字摘录、跨章/远距关联段落及输入文件 SHA-256 核验信息。 |
| `uncertainties` | 必需 | 列表类型，如实记录输入缺项、哈希不匹配、可选解析库缺失或语境冲突；无异常时为 `[]`。 |
| 动态 `output_contract` 根键 | 按输入契约 | 逐一平铺于 JSON 根层，均不得为空；凡契约声明 `{"type": "path", "value": "..."}` 的产物文件，均须落盘至 `/app/output/` 并填写相对路径。 |

## 三、复现关联与运行状态口径

- **输入—过程—输出关联**：`extract` 阶段自动计算输入原稿的实际 SHA-256，并与 `input.json` 中的 `material.sha256` 比对；`finalize --autofix` 将源文件列表、实际哈希、核验状态及候选覆盖计数一并写入审校输出与日志，实现冻结输入到产出文件的端到端可追溯。
- **依赖与随机设置**：解析与审计完全基于 Python 3 标准库确定性执行（零随机数），可选扩展库（`docx`/`fitz`/`pypdf`/`lxml`/`openpyxl`）均包裹在 `try...except ImportError` 中安全降级；底层大语言模型版本、温度与随机种子由评测容器统一管理并在运行记录中如实留存。
- **状态边界定义**：
  - `answered`：输入原稿可读且全部提取候选完成严格二元判断；
  - `insufficient_evidence`：输入目录不存在、空 `{}` 或无任何可读稿件与候选；
  - `partial`：仅在原稿明确残缺且只能覆盖部分候选时如实标注并说明影响范围。
