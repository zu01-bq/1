# Scientific and rendering quality protocol

## Source extraction

1. Read `/input/case.json`, `/input/task.md`, and the actual source inventory before choosing a figure type. Case/task text is an input requirement, not proof of a scientific relation.
2. Record source path, byte size, SHA-256, version/date when present, and the exact extraction method. Do not infer file contents from a filename, discipline label, figure number, or remembered paper.
3. For a text PDF, extract page-preserving text with an available tool such as `pdftotext -layout`. Render the cited pages and inspect the relevant panels; text extraction alone does not establish arrowheads, compartments, color mappings, or panel letters.
4. For a scanned PDF, run the provided OCR tool and inspect the corresponding rendered page. Mark unreadable labels as unresolved rather than guessing. Keep OCR uncertainty separate from source uncertainty.
5. For CSV/TSV/XLSX, inspect actual rows, headers, units, missing-value markers, and sheet names. Use cell/range locators. Do not treat empty cells as zero or silently convert categorical order.
6. For an existing SVG/Office file, inspect its object ids, groups, text, layers, dimensions, and embedded images. Preserve the original and its edit history.

## Relationship review before layout

Create an entity–relation ledger in `figure_spec.json` and review it independently of visual appeal:

- Entity name, variant, capitalization, post-translational state, and units match the source.
- Upstream/downstream direction is correct; source and target are not reversed to improve layout.
- Activation uses an arrow; inhibition uses a perpendicular terminal bar. Association/binding remains undirected unless the source states direction.
- Containment, complex membership, compartment boundaries, parallel steps, temporal order, and causal regulation are distinct graphical relations.
- No gene, protein, concentration, time point, dose, unit, color category, or numerical value appears without evidence.
- Explicit statements and the agent's inferences are visually and structurally distinguishable. An uncertain relation cannot become an explicit arrow merely because it looks clearer.
- The number and order of legend categories equal the number and order of mapped data classes. A color is not reused for ambiguous classes.

For biological mechanism work, inspect the primary figure and its legend/methods together. A figure label such as `figure03` is a locator, not permission to copy an interpretation from another paper. If source panels conflict, record both locations and mark the result `partial` until the user or a definitive source resolves the conflict.

## Layout and legibility

- Arrange causal/temporal chains in the source-supported direction; keep compartments behind their members.
- Use a consistent visual hierarchy for title, group labels, entity labels, edge labels, legends, and annotations.
- Maintain clear spacing between unrelated nodes, route edges around labels, and avoid unnecessary crossings. Do not sacrifice scientific direction merely to obtain left-to-right symmetry.
- Keep text editable and within its container/canvas. Inspect long mixed Latin/CJK labels at the actual rendered size.
- Use color plus line/marker encoding where relation meaning matters. Do not rely on red/green alone.
- Check panel letters, legends, axis titles, units, scale bars, and source-required callouts in the rendered preview, not only in the JSON spec.

The scripts' geometry and schema checks do not prove scientific correctness. The agent must inspect the actual PNG/PDF rendering using the provided image/rendering tool and compare it against the evidence ledger.

## Export and edit checks

A completed diagram delivery normally contains:

- `figure.svg`: layered groups for relationships, entities, groups/compartments, annotations, and legend; unique ids; editable text; embedded evidence metadata.
- `figure.png`: actual rasterization of that exact SVG at the requested resolution.
- `figure.pdf`: actual vector-oriented PDF export of that exact SVG.
- `figure_spec.json`: normalized source specification and evidence map.
- `render_report.json`: real backend, return status, dimensions, hashes, and failures.
- `output_inspection.json`: SVG/PNG/PDF checks, font-check availability, and stale-preview detection.
- `change_records.json`: requested edits, old/new values, reasons, evidence, source/output hashes, and preservation checks.
- `result.json`: actual case id, every original `output_contract` field, status, artifacts, sources, uncertainty, changes, and validation.

The SVG and preview hashes must describe the same version. Re-render after every scientific or layout edit. Never substitute a blank PNG, a copied input image, or a filename-only report for rendering.

Font availability is checked with `fc-list` or the provided font-discovery tool. Use an installed font stack. If the requested font is unavailable, record the selected fallback and its effect; do not claim that a missing font was embedded. `pdffonts` can support an embedding check when available. RGB/CMYK conversion requires a real color-managed converter and the target ICC profile; do not relabel RGB output as CMYK.

## Partial and failed outcomes

Save honest artifacts early. Distinguish:

- `completed`: every required scientific element and export is present, source mapping is complete, rendered previews have been inspected, and no blocking uncertainty remains.
- `partial`: a usable editable source or preview exists, but identified source gaps, unresolved relations, unsupported formats, missing fonts, or failed checks remain. List each limit in `uncertainty` and `validation.errors/warnings`.
- `failed`: no usable requested figure could be produced. Keep logs and the result scaffold, explain the concrete failure, and do not list nonexistent artifacts.

Missing source material, contradictory sources, and software/export failure are different states. Report them separately with the affected entity/relation/artifact and the exact tool error. Do not convert a failed render into a scientific criticism or a scientific uncertainty into a software error.

Within the 900-second case budget, prioritize in order: valid `result.json` scaffold; actual source ledger; complete editable SVG; one real preview; required second preview; visual/scientific review; optional refinements. A complete, checkable simple figure is preferable to an elaborate figure with invented content or no preview.
