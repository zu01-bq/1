# Figure specification and command reference

## 1. Evidence records

Every scientific entity, relation, containment/group, annotation, chart series, and data point must resolve to one or more entries in the top-level `evidence` list. Layout-only panel labels may use `"role": "panel_label"`; decorative example labels may use `"role": "decorative"`. Do not use these roles to bypass scientific provenance.

```json
{
  "id": "ev-activation",
  "source": "paper.pdf",
  "locator": "page 7, Fig. 3A, upper left",
  "quote": "verbatim source text when text is the basis",
  "observation": "visual observation when a figure is the basis",
  "data": {"row": 4, "column": "treated", "value": 2.5, "unit": "source unit"},
  "kind": "explicit"
}
```

- `source`: actual input file, relative to `--input-root`, or an absolute path under that root. URLs do not replace the provided source files.
- `locator`: page plus figure/panel/region, table row/column, CSV line/cell, or SVG element id. A filename alone is insufficient.
- Include at least one of `quote`, `observation`, or `data`. Keep quotations verbatim and numerical values/units unchanged.
- `kind`: `explicit`, `inferred`, or `user_request`. An `inferred` record requires an `uncertainty` string. Render uncertain scientific content as uncertain rather than promoting it to fact.

## 2. Schematic fields

Top-level fields:

| Field | Requirement |
|---|---|
| `schema_version` | Use `1.0`. |
| `case_id` | Copy the actual case identifier; examples must be marked `EXAMPLE-ONLY`. |
| `title`, `description` | Source-bound title and an honest description. |
| `width`, `height` | Integer SVG canvas dimensions, at least 200 px each. Use the case canvas when supplied. |
| `font_family`, `background` | Font stack and six-digit background color. |
| `evidence` | Evidence records described above. |
| `nodes`, `edges`, `groups`, `annotations` | Scientific figure elements. |
| `legend` | Optional visual-encoding key; the script derives its symbol from `relation`. |
| `chart` | Use instead of, or alongside, a schematic when direct source-data mapping is requested. |

Node:

```json
{
  "id": "protein-a",
  "label": "Protein A",
  "x": 80, "y": 120, "w": 190, "h": 84,
  "shape": "rounded_rect",
  "fill": "#D6EAF8", "stroke": "#2E86C1",
  "font_size": 20,
  "evidence": ["ev-entity-a"]
}
```

`shape` is `rounded_rect`, `rect`, `ellipse`, or `diamond`. Coordinates are optional: when any node lacks `x/y`, the builder assigns a left-to-right topological layout. Supply manual coordinates for compartment diagrams, spatial structures, feedback-heavy pathways, or whenever the automatic layout misrepresents the science. `w/h` default to 190/84. Text remains SVG `<text>/<tspan>`, not outlines or a raster screenshot. The builder gives the addressable drawing primitives deterministic ids: node shape `<node-id>-shape`, node label `<node-id>-label`, and group background `<group-id>-background`. Target the primitive id for fill/stroke edits rather than relying on inheritance from its parent group.

Edge:

```json
{
  "id": "a-regulates-b",
  "source": "protein-a",
  "target": "protein-b",
  "relation": "activation",
  "label": "source-supported optional label",
  "bend": 60,
  "evidence": ["ev-activation"]
}
```

The controlled relation vocabulary prevents accidental semantic inversion:

| `relation` | Direction and endpoint | Typical use |
|---|---|---|
| `activation` | source → target, filled arrow | Positive regulation/upstream activation |
| `inhibition` | source ⊣ target, perpendicular bar | Negative regulation/inhibition |
| `transition` | source → target, filled arrow | Process or state transition |
| `expression` | source → target, filled arrow | Source-supported expression relation |
| `translocation` | source → target, dashed filled arrow | Movement between compartments |
| `modification` | source → target, open arrow | Source-supported molecular modification |
| `association` | undirected line | Non-directional association |
| `binding` | undirected line | Binding without a stated direction |
| `unknown` | dashed open arrow | Unresolved relation; requires `uncertainty` on the edge |

Do not encode containment as an activation/transition edge. Use a group:

```json
{
  "id": "nucleus",
  "label": "Nucleus",
  "contains": ["entity-1", "entity-2"],
  "evidence": ["ev-compartment"],
  "fill": "#F8F9F9", "stroke": "#85929E"
}
```

A group may supply `x/y/w/h`; otherwise the builder derives its bounds from members. Review these bounds after rendering. Feedback cycles are allowed scientifically, but manual routing and a rendered-preview check are required.

Annotations use `id`, `text`, `x`, `y`, `w`, optional `font_size`, `anchor`, `color`, and `evidence`. Panel letters with no scientific claim can use `role: panel_label`.

## 3. Direct source-data chart fields

The chart renderer performs coordinate mapping only. It does not select statistical methods, impute missing observations, calculate uncertainty, or transform values. Preserve source values and units in evidence records.

```json
{
  "chart": {
    "type": "bar",
    "x_label": "Condition",
    "y_label": "Response",
    "y_unit": "source unit",
    "y_min": 0,
    "show_values": true,
    "evidence": ["ev-axis"],
    "series": [
      {
        "name": "control",
        "color": "#2874A6",
        "evidence": ["ev-control-column"],
        "points": [
          {"x": "Before", "y": 1.0, "evidence": ["ev-row2-control"]}
        ]
      }
    ]
  }
}
```

- `type`: `bar`, `line`, or `scatter`. Bar `x` values are categories; line/scatter `x` values must be numeric.
- Series names and colors must be unique. The visible legend is generated from the same series objects as the marks, preventing a detached legend/data mapping.
- Every point requires cell-level evidence. Missing source cells are not zero; omit them and disclose the gap, or return `partial` when completeness is required.
- Axis labels, units, limits, and tick mapping must follow the case/source. The default bar baseline is zero; a nonzero baseline produces a warning and needs explicit justification.
- `x_min/x_max/y_min/y_max` are optional finite numbers. Automatically derived limits are coordinate scales, not new scientific results.
- The current builder supports grouped bars, polylines, and circular scatter markers. Use another documented editable-vector workflow for heat maps, error bars, statistical fits, or specialized plots rather than approximating them incorrectly.

## 4. Commands

Resolve `SKILL_DIR` to the installed Skill folder; do not copy a development-machine path.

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

python3 "$SKILL_DIR/scripts/figure_spec.py" export \
  --svg /app/output/figure.svg --output-dir /app/output \
  --formats png,pdf --dpi 300 --report /app/output/render_report.json

python3 "$SKILL_DIR/scripts/inspect_outputs.py" \
  --svg /app/output/figure.svg --png /app/output/figure.png \
  --pdf /app/output/figure.pdf --spec /app/output/figure_spec.json \
  --render-report /app/output/render_report.json --min-dpi 300 \
  --report /app/output/output_inspection.json
```

Renderer selection is `cairosvg` → `rsvg-convert` → `inkscape` → ImageMagick `convert`. A render is recorded as `rendered` only after the backend succeeds and the PNG/PDF signature is verified. `partial` and `failed` reports must not be described as complete exports. ImageMagick may be blocked by local PDF security policy; use CairoSVG, rsvg-convert, or Inkscape for reliable PDF output.

## 5. Source-preserving SVG edits

Edit operations support `set_text`, `set_attribute`, `remove_attribute`, and `set_style_property`. Each operation targets an existing `id`, states a `reason`, and cites an evidence id. The editor refuses to overwrite the source, changes no ids, and compares unrelated id-bearing elements before/after.

```json
{
  "case_id": "actual-case-id",
  "operations": [
    {
      "id": "protein-a-shape",
      "op": "set_attribute",
      "attribute": "fill",
      "value": "#FDEBD0",
      "reason": "Requested color revision; no scientific relation changes.",
      "evidence": ["ev-task"]
    }
  ]
}
```

```bash
python3 "$SKILL_DIR/scripts/edit_svg.py" \
  --source /input/original.svg --edits /app/work/edits.json \
  --output /app/output/edited.svg --log /app/output/change_records.json
```

For a PDF/PNG-only source, do not claim that hidden vector layers were recovered. Redraw only the requested content from actual evidence and record the reconstruction limit. For PPTX/ODG or another editable Office source, preserve the original and use the available Office renderer/editing workflow; this SVG text editor is not an Office-file editor.
