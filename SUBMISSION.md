# 科研写作语境判别工作台（YujingPanbie）提交说明

## 好任务

在科研论文与项目申请书的机辅审校流程里，编辑部通常会先用确定性规则扫描全稿，标出疑似具有“AI 生成腔”的表达（例如特定比较句式、段内编号枚举、高频过渡连接词、强调副词或宏观收束句）。这类自动化初筛擅长稳定定位候选位置，却缺乏对全文论证语境的理解力。

现实审校中因此出现两类棘手痛点：
- **过度误伤**：将原本承担操作性定义、实验步骤次序、阴性统计结论、临床适用条件、伦理知情边界或观察性研究局限的严谨表述，仅因表层命词便机械判成问题并建议删改，直接损害稿件的科学准确性；
- **边界失守**：部分助手在复核时擅自改写全文、扩大未高亮句子的处理范围，或脱离前文研究设计把观察性推论包装出的强制处方错判为可保留。

本技能专门承接**“只评不改”的语境化编辑判别任务**：
- **适用输入**：带黄色高亮锚点、正文表格与 Word 原生批注的 `.docx` 学术稿件（亦兼容 `.md`/`.txt`/`.json` 文本稿与可选 PDF 稿），辅以 `input.json` 或 `case.json`（含 `candidate_groups` 序数归并映射、体裁/作者锁定范围及动态 `output_contract`）。
- **期望产物**：针对全部输入候选 1-to-1 输出候选编号、普通语言描述的观察特征、严格二选一的 `"应修改"` 或 `"应保留"`、语境功能、可回查原文依据及处理/保护方向，落地为 `/app/output/judgment-report.md`、`/app/output/result.json`（含统一五外层字段及全部契约根键，`<= 22,528 B`）与 `/app/output/candidate-inventory.csv`。
- **明确边界**：不代写或改写原稿，不把未高亮句子纳入候选列表，不拆散 `candidate_groups` 归并组，亦不联网或虚构稿件未记载的文献编号与统计指标。

## 好作品

整套技能采用洁净室四层模块设计，由入口 `SKILL.md`、两份按需查阅的中文参考文档、轻量运行时配置与独立 Python 引擎 `yujing_panbie/` 协同构成：

1. **高信噪比中文入口与渐进参考（`SKILL.md` + `references/`）**：入口聚焦“四戒原则、三层语境核查法（本段邻句 / 结果—讨论—局限跨章 / 全文命题与伦理长程回看）及四步低轮次执行流”，将细致判据、可配置作者范围与复现记录规范下沉到 `references/context_rubric_cn.md` 与 `references/schema_and_repro_cn.md`，避免冗长提示挤占推理窗口。
2. **无偏多格式原稿流式解析（`yujing_panbie/ooxml_stream.py`）**：纯标准库 `zipfile` + `xml.etree.ElementTree` 直接遍历 OOXML 节点流（并将可选 `docx`/`fitz`/`lxml`/`openpyxl` 全部置于 `try...except ImportError` 保护下）。相较常见简化解析，本模块专门解决了三项隐蔽问题：高亮片段中间穿插空运行块或批注引用标记时不误拆片段；通过 `commentRangeStart/End` 区间栈把原生批注精确绑定到对应高亮；将正文黄色高亮与表格浅黄底纹严格隔离，同时主动识别稿件内的脚本候选清单表。
3. **分组归并与整篇语境组装（`yujing_panbie/anchor_linker.py`）**：严格遵循 `candidate_groups` 将同段多处序数高亮归并为单一候选，计算并核对冻结原稿 SHA-256 哈希，生成紧凑的 `/app/work/case_brief.md` 与保留完整全篇段落的 `/app/work/manuscript_full.txt`。**全流程绝不向模型注入带倾向性的正则预判标签**，确保二元裁决真正源于智能体对完整上下文的语义理解。
4. **非阻断契约补全与健康审计（`yujing_panbie/contract_guard.py` + `scripts/panbie_cli.py` + `scripts/run_skill_safe.py`）**：智能体直写审校报告与 `result.json` 后，`finalize --autofix` 始终以退出码 `0` 完成契约根键补齐、引文无损对齐、SHA-256 溯源记录及 `<= 22,528 B` 无损控容，绝不覆盖裁决，亦绝不把可读案例降级为 `partial`；同时对覆盖度、严格二元、只读防火墙、严重误伤措辞与未见 DOI/`p` 值给出清晰非阻断诊断。新案例只需替换 `/input` 目录即可按 `extract -> read -> write -> finalize --autofix` 复用；缺失或空输入通过 `scripts/run_skill_safe.py` 优雅返回 `insufficient_evidence`。

## 好效果

以下均为本地离线环境与沙箱回放的实测结果（未虚构任何未执行评测或在线分数）：

- **动态 OOXML `.docx` 自检套件（`scripts/panbie_cli.py selftest`）**：在隔离临时目录动态构造真实 OOXML `.docx`（包含跨批注引用不拆分的黄色高亮、带浅黄底纹且含候选表的 Word 表格、区间绑定原生批注及 4 成员同段序数 `candidate_groups`），离线验证了高亮零错拆、表格底纹零误报、SHA-256 一致性核验、非阻断 `--autofix` 契约补全、引文对齐、越界改写/严重误伤告警、超 `22,528 B` 无损压容以及缺失/空输入三态降级，全部断言通过。
- **静态合规与三态冒烟（`validate_monorepo.py --single-package` + `smoke_three_state.py`）**：全包仅含纯 UTF-8 文本文件，无二进制资源与字节码残留，无挑战编号字面量泄漏；`scripts/run_skill_safe.py` 在正常案例、路径缺失及空 `{}` 三种状态下均返回退出码 `0` 并输出结构合法的 JSON。
- **本地 16384-token Harness 沙箱回放（`samples/wetland_review_case/`）**：使用自备合成的湿地水文生态综述演示案例（7 项候选，含同段四步序数归并 `WR-7`、操作性定义、阴性检验 `p = 0.41`、单流域观察局限与越界工程处方）进行端到端多轮回放，智能体在低轮次内零报错完成抽取、通读、并行直写与非阻断审计，产出全中文审校报告、`candidate-inventory.csv` 及 `<= 22,528 B` 且 `"status": "answered"` 的 `result.json`，全部 7 项候选均准确实现严格二元判定与原文逐字溯源，且零改写稿越界。
- **已知限制**：本工具专注文本型 Word/Markdown/纯文本/JSON 稿件的离线解析，不执行扫描图片型文档 OCR；当输入为 PDF 或 `.xlsx` 且容器未安装可选依赖时，自动记录受限原因至 `uncertainties` 而不凭空臆测缺失内容。
