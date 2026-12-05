---
name: editable-relationship-schematic
description: Generate or edit source-bound scientific schematics, biological mechanism/pathway diagrams, experimental workflows, and direct source-data charts when an Agent must deliver layered editable SVG, real PNG/PDF previews, element-level evidence mappings, and change records. Use for case.json/task.md scientific drawing work orders, PDF/CSV-to-editable-figure tasks, and source-preserving SVG edits. Do not use for poster/cover artwork, pure bitmap beautification, statistical method selection, paper writing, or paper-to-PPT/slide generation.
---

# Editable Relationship Schematic

## 目标与边界

把实际论文、图页、表格、现有 SVG/Office 文件和任务说明转化为**科学关系可核对、图元可编辑、导出件可复核**的科研图稿。核心顺序是：

`实际输入 → 来源清单 → 实体—关系/数据映射 → 可编辑 SVG → 真实 PNG/PDF → 视觉与结构检查 → result.json`

适用于机制图、通路图、实验流程、结构关系图、技术路线、概念示意图，以及不改变数值的直接数据图表绘制或源文件编辑。科学正确性优先于装饰效果。

不用于海报/封面艺术插画、纯位图美化、统计方法选择、论文正文或综述写作、论文转 PPT。不要用图片生成模型替代实体—关系建模；不得根据文件名、领域标签或记忆中的论文补造科学内容。

## Harbor 运行契约（必须遵守）

1. 读取实际的 `/input/case.json`、`/input/task.md` 和输入文件；在可用时读取 `environment/resources.yaml`，以其中实际工具为准。不要假设存在预抽取答案层。
2. 在 `/app/work` 保存中间文本、提取结果和日志；最终图稿、可编辑源文件、预览和 `/app/output/result.json` 放在 `/app/output`。
3. `result.json` 必须包含真实 `case_id` 和原 `output_contract` **全部字段**，并保留 `status`、`artifacts`、`sources`、`uncertainty`、`change_records`、`validation`。若合约字段采用其他类型，以原合约为准；下列辅助字段不得替代原字段。
4. 状态只能据实填写：
   - `completed`：要求的科学内容、可编辑源文件、目标导出和复核均完成，无阻断性不确定性。
   - `partial`：已有可用成果，但明确列出缺失来源、未决关系、字体/格式或导出限制。
   - `failed`：无法形成可用请求成果；保留实际错误和结果骨架。
5. 不提交预制正式答案、不编造案例内容、分数、软件状态、科学数据或运行日志。材料缺失、来源矛盾、无法判断和工具失败分别记录。
6. 每例预算为 64 次模型请求、900 秒、单次响应 16384 tokens（含推理）。先保存诚实的结果骨架和可编辑初稿，再迭代；不要因追求美化而错过完整交付。

## 资源

| 路径 | 用途 |
|---|---|
| `scripts/case_contract.py` | 初始化输入清单和结果骨架；终检 `case_id`、原合约字段、状态及产物路径/哈希 |
| `scripts/figure_spec.py` | 校验证据和关系语义；自动/手动布局；生成分层 SVG 和直接数据图表；真实导出 PNG/PDF |
| `scripts/edit_svg.py` | 对现有 SVG 按 ID 定向修改文字、属性和样式；保留原文件及无关元素，输出修改记录 |
| `scripts/inspect_outputs.py` | 检查 SVG 可编辑文字/ID/证据、PNG 尺寸与非空像素、PDF 可解析性、预览版本一致性 |
| `references/specification.md` | 完整 JSON 字段、受控关系词汇、图表映射、编辑操作与命令参数 |
| `references/quality_protocol.md` | PDF/OCR/表格提取、生物关系复核、布局、导出、字体与失败处理规范 |
| `assets/export_presets.json` | 预览、85 mm 单栏、180 mm 双栏的参考导出参数；实际案例参数优先 |
| `assets/minimal_example/` | 明确标注 `EXAMPLE ONLY` 的合成最小输入，不是正式案例或白板 |

先读 `references/quality_protocol.md`；需要编写字段或调用脚本时读 `references/specification.md`。

## 调用步骤

### 1. 识别案例并尽早保存结果骨架

将 `SKILL_DIR` 解析为当前安装的 Skill 目录，不要沿用开发机器路径。

```bash
export SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/case_contract.py" init \
  --case /input/case.json --input-root /input \
  --result /app/output/result.json \
  --inventory /app/work/input_inventory.json
```

`init` 输出合约字段清单、输入文件数及 SHA-256 清单。若无法识别 `case_id`，它会保留骨架并非零退出；此时直接检查实际 JSON 结构并修正，不要猜测 ID。已存在的结果不会被默认覆盖；只有确认重新初始化才使用 `--force`。

从 `case.json/task.md` 提取：操作类型（新建/编辑）、目标图号或文件、原 `output_contract`、画布尺寸、目标格式、分辨率、字体/色彩要求、必需子图和标注。任务文字是工作要求；科学关系仍须由原始材料支持。

### 2. 读取实际来源并建立证据清单

- **PDF**：先用实际可用的 PDF 文本工具按页提取，再渲染并查看相关页/面板。视觉关系、箭头方向、分组、颜色和图例不能只靠文本推断。扫描件使用实际 OCR；无法辨认就标记未决。
- **CSV/TSV/XLSX**：读取真实表头、行、工作表、单位和缺失标记。数值映射定位到行/列或单元格，空值不自动当作零。
- **SVG/Office**：检查原始 ID、分组、文本、图层、尺寸和内嵌位图；保留原文件，另存编辑版本。
- **版本**：记录实际文件路径、哈希、来源版本/日期（若材料提供）和提取工具。来源路径仅指向真实输入。

为每个科学实体、关系、包含分组、数值/单位、图表系列与数据点建立证据项：`source + locator + quote/observation/data + kind`。`kind` 为 `explicit`、`inferred` 或 `user_request`；推断项必须说明不确定性。不得以“图上常见”“领域常识”代替证据。

### 3. 先复核关系，再安排布局

在 `/app/work/figure_spec.json` 中写入实体—关系模型。至少检查：

- 名称、变体、大小写、修饰状态、数值和单位与来源一致；没有新增基因、浓度、时间点或类别。
- 上下游和因果方向正确；激活为箭头，抑制为端棒，结合/关联不擅自加方向。
- 包含/复合体/区室用分组边界，不把包含画成激活或并列；时序、因果和结构关系不混用。
- 图表系列、类别、颜色与源表逐项一致；缺图例、缺类别或颜色歧义在绘制前解决或标为部分完成。
- 推断内容以不确定样式和文字说明呈现，不因图面清晰而升格为事实。

关系词汇和字段见 `references/specification.md`。生物机制图须同时核对原图、图注和相关正文；`figure03` 等标签只是定位信息。

### 4. 校验并生成分层 SVG

```bash
python3 "$SKILL_DIR/scripts/figure_spec.py" validate \
  --spec /app/work/figure_spec.json --input-root /input \
  --normalized /app/work/figure_spec.normalized.json \
  --report /app/work/spec_validation.json

python3 "$SKILL_DIR/scripts/figure_spec.py" build \
  --spec /app/work/figure_spec.json --input-root /input \
  --output /app/output/figure.svg \
  --normalized /app/output/figure_spec.json \
  --report /app/output/spec_validation.json
```

自动拓扑布局仅用于合适的流程/通路草图；区室、空间结构、复杂反馈或交叉较多时显式给出 `x/y/w/h` 和曲线路由。节点形状、标签、分组背景均有稳定 ID，文字保持 `<text>/<tspan>`，证据写入元素属性及 SVG metadata。校验通过不代表科学内容自动正确，仍须对照来源复核。

### 5. 编辑现有 SVG 时保留来源

不要覆盖 `/input` 原文件。先复制或读取其 ID，再编写定向操作：

```bash
python3 "$SKILL_DIR/scripts/edit_svg.py" \
  --source /input/original.svg --edits /app/work/edits.json \
  --output /app/output/edited.svg --log /app/output/change_records.json
```

每项操作包含目标 `id`、`op`、新值、`reason` 和 `evidence`。填充/描边应指向实际绘图元素，例如 `<node-id>-shape`；文本为 `<node-id>-label`。编辑器拒绝重复 ID、缺失目标、空理由/证据及无关元素变化。

若输入只有 PDF/PNG，不得宣称恢复了不存在的原始图层；按证据重绘请求内容，并在不确定性/修改记录中说明重建范围。Office 文件使用实际可用的 Office 编辑与渲染工具，不得把 SVG 文本编辑器当作 PPTX/ODG 编辑器。

### 6. 生成真实 PNG/PDF 预览

```bash
python3 "$SKILL_DIR/scripts/figure_spec.py" export \
  --svg /app/output/figure.svg --output-dir /app/output \
  --formats png,pdf --dpi 300 \
  --report /app/output/render_report.json
```

渲染器按 CairoSVG、rsvg-convert、Inkscape、ImageMagick 顺序探测。只有后端实际成功且文件签名通过时才记录 `rendered`。`partial/failed` 不得写成完成。每次修改 SVG 后重新导出；禁止用原图复制件、空白图片或文件名冒充预览。

若案例要求 EPS/TIFF、指定 ICC/CMYK、特殊字体或其他当前脚本不支持的格式，使用环境中真实可用的转换器，记录版本、命令、参数和检查；无法完成则保留 SVG/已有预览并标记 `partial`。不要将 RGB 文件仅改扩展名后宣称 CMYK。

### 7. 同时做机器检查和真实视觉检查

```bash
python3 "$SKILL_DIR/scripts/inspect_outputs.py" \
  --svg /app/output/figure.svg --png /app/output/figure.png \
  --pdf /app/output/figure.pdf --spec /app/output/figure_spec.json \
  --render-report /app/output/render_report.json --min-dpi 300 \
  --report /app/output/output_inspection.json
```

随后使用平台实际提供的图像查看/渲染工具打开 PNG 或 PDF 页面，检查：文字溢出/遮挡、节点重叠、箭头与端棒方向、引导线交叉、分组边界、图例、子图编号、坐标轴、单位和小尺寸可读性。发现科学或布局问题后修改 spec/SVG，并重新执行导出和检查。脚本无法证明科学判断，不能把“XML/PNG 存在”当作视觉或科学通过。

字体用实际 `fc-list`/字体工具检查；缺失时选择已安装替代字体并记录。`pdfinfo/pdffonts` 可用时检查页数和嵌入状态，不可用时明确写“未检查”，不得声称已认证。

### 8. 完成结构化结果并终检

更新 `/app/output/result.json`，保留初始化时的所有原合约字段。建议每个 `artifacts` 项包含 `path`、`kind`、`editable`、`sha256`，可附 `preview`、`sources` 和 `validation`；路径使用 `/app/output` 内相对路径。`sources` 保留实际定位，`uncertainty` 用数组（无剩余问题则为空数组），`change_records` 记录原值/新值/理由/证据，`validation` 引用真实检查结果。

```bash
python3 "$SKILL_DIR/scripts/case_contract.py" check \
  --case /input/case.json --result /app/output/result.json \
  --output-root /app/output --report /app/output/contract_check.json
```

只有错误清零且实际视觉复核完成后才可写 `completed`。最终答复简要报告真实状态、主要文件和剩余限制；不要报告评测分数或平台对照结果。

## 依赖与安装

- 必需：Python 3.10+；构建、校验和 SVG 编辑仅使用标准库。
- 渲染：至少需要 CairoSVG、rsvg-convert、Inkscape 或 ImageMagick 之一。PDF 输出优先 CairoSVG/rsvg-convert/Inkscape。
- 可选增强：Pillow 用于 PNG 非空像素/统计检查；Poppler 的 `pdftotext`、`pdftoppm`、`pdfinfo`、`pdffonts` 用于 PDF 提取和检查；fontconfig 的 `fc-list` 用于字体发现。
- 缺失 Python 包且环境允许安装时：

```bash
python3 -m pip install "cairosvg>=2.7" "Pillow>=10"
```

不要假定网络、权限或系统包管理器可用。安装失败时记录实际错误，尝试已安装后端；仍无后端则保留可编辑 SVG 并标记 `partial`，不得伪造预览。

## 异常处理

| 异常 | 处理 |
|---|---|
| 缺 `case_id`/合约字段无法解析 | 读取实际结构；保留全部原字段；仍不明确则 `partial/failed` 并说明 |
| 来源文件缺失或无法读取 | 不用标签/记忆补造；列出受影响元素，保存已有成果并标记限制 |
| 来源相互矛盾或关系不确定 | 同时记录定位；使用 `unknown`/推断样式；不要擅自选择更美观的解释 |
| PDF 无文本层/OCR 不清 | 渲染页面并检查；不可读标签列为未决，不猜测 |
| 数据与图例/类别不符 | 停止对应图表完成判定；以真实数据为准修正或报告冲突，不新增类别 |
| 自动布局重叠/交叉/反馈混乱 | 改用手动坐标和路由，重渲染并查看；不反转关系换取整齐 |
| 字体缺失 | 用已安装字体替代并记录；不声称嵌入缺失字体 |
| 渲染失败/无后端 | 查看真实错误，切换已安装后端；保留 SVG，`partial`，不伪造文件 |
| SVG 修改后预览陈旧 | 重新导出，确保 render report 的源哈希与当前 SVG 一致 |
| 时间不足 | 优先完整合约、证据、SVG 和一个真实预览，随后第二预览与美化；如实降级状态 |

## 最小调用示例（合成示例，不是正式案例）

`assets/minimal_example/input/` 含明确标注为 `EXAMPLE ONLY` 的任务、合成机制文本和 CSV；不包含正式案例答案。以下命令演示从输入到可编辑文件和真实预览的完整接口：

```bash
EXAMPLE="$SKILL_DIR/assets/minimal_example"
OUT=/app/work/minimal-example-output
mkdir -p "$OUT"

python3 "$SKILL_DIR/scripts/figure_spec.py" build \
  --spec "$EXAMPLE/figure_spec.json" --input-root "$EXAMPLE/input" \
  --output "$OUT/figure.svg" --normalized "$OUT/figure_spec.json" \
  --report "$OUT/spec_validation.json"

python3 "$SKILL_DIR/scripts/figure_spec.py" export \
  --svg "$OUT/figure.svg" --output-dir "$OUT" --formats png,pdf --dpi 300 \
  --report "$OUT/render_report.json"

python3 "$SKILL_DIR/scripts/inspect_outputs.py" \
  --svg "$OUT/figure.svg" --png "$OUT/figure.png" --pdf "$OUT/figure.pdf" \
  --spec "$OUT/figure_spec.json" --render-report "$OUT/render_report.json" \
  --min-dpi 300 --report "$OUT/output_inspection.json"
```

示意输出（仍属合成示例）：`figure.svg`、`figure.png`、`figure.pdf`、`figure_spec.json`、`spec_validation.json`、`render_report.json`、`output_inspection.json`。图中的 Protein A/B/C 仅用于展示激活/抑制映射，不构成生物学论断。

源保留编辑与直接数据图表示例：

```bash
python3 "$SKILL_DIR/scripts/edit_svg.py" \
  --source "$OUT/figure.svg" --edits "$EXAMPLE/edit_operations.json" \
  --output "$OUT/edited.svg" --log "$OUT/change_records.json"

python3 "$SKILL_DIR/scripts/figure_spec.py" build \
  --spec "$EXAMPLE/chart_spec.json" --input-root "$EXAMPLE/input" \
  --output "$OUT/chart.svg" --normalized "$OUT/chart_spec.json" \
  --report "$OUT/chart_validation.json"
```

编辑后仍需对 `edited.svg` 重新运行 `export` 和 `inspect_outputs.py`；`chart.svg` 亦同。

## 已知限制与维护边界

- 自动布局是通用拓扑草图算法，不理解所有生物区室或复杂空间结构；复杂图必须人工/Agent 指定布局并视觉复核。
- 内置图表仅覆盖分组柱状图、折线图、圆形点散点图的直接映射，不计算统计量、误差棒、拟合或热图。需要这些能力时使用实际可用的科学校验/绘图工具并保留可编辑源文件。
- SVG 编辑器处理基于 ID 的定向修改，不保证恢复 PDF/位图的原始图层，也不直接编辑 PPTX/ODG。
- 导出预设是参考值；期刊、案例或模板参数始终优先。色彩空间和字体合规只能由真实工具与目标规范确认。
- 更新脚本后必须重跑合成成功用例、至少一个失败用例和真实渲染检查；清除 `__pycache__`、临时输出和任何凭据后再打包。
