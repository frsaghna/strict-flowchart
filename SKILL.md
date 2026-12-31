---
name: strict-flowchart
description: Turn programming code or pseudocode into a strict ISO 5807 academic flowchart (SVG + editable draw.io) with zero arrow crossings. Use when the user asks for a flowchart of code, an algorithm, a program flow, or a Bab III system flowchart for a paper/skripsi. Programming only — not for kerangka pikiran, business process, or org charts.
---

# strict-flowchart

You translate code into structured JSON blocks. You never draw coordinates.
`scripts/flowchart.py` validates the blocks, lays them out on a main spine
with reserved routing channels, refuses to render if any arrows cross, and
writes SVG (for Word/LaTeX) plus draw.io (editable).

## Workflow

1. Read the code/pseudocode. Identify the actual control flow: sequence,
   if/else, while, do-while, for, function calls, input/output.
   Do not invent steps that are not in the code. If the code is ambiguous,
   ask — a flowchart that invents a branch is worse than none.
2. Write `flowchart.json` using the block types in
   `references/standard.md`. Keep labels short, in the user's language
   (`"language": "id"` gives Mulai/Selesai/Ya/Tidak, `"en"` gives
   Start/End/Yes/No). Mulai/Selesai are added automatically — do not
   include them.
3. Run:
   `python3 scripts/flowchart.py flowchart.json --svg flowchart.svg --drawio flowchart.drawio`
4. If validation fails, fix the JSON — never bypass the checker.
   Warnings about size/depth mean: split the chart or collapse a
   subroutine into one `predefined` block.
5. Render/look at the SVG before delivering. Check: every decision has
   Ya/Tidak, input/output are parallelograms, no label touches a border.
6. Deliver the SVG, the draw.io, and the JSON source so revisions are edits,
   not redraws.

## Symbol mapping (programming only)

| Code | Block type | Symbol |
|---|---|---|
| assignment, computation | `process` | rectangle |
| read/input, print/output | `io` | parallelogram |
| if / while / for condition | `if` / `while` / `for` | diamond |
| function/subroutine call | `predefined` | double-bar rectangle |
| long jump / page break | `connector` | circle, paired same letter |
| initialization / index change | `preparation` | hexagon |
| parallel branches | `parallel` | double-line sync bars |

## Hard rules

- Ya goes straight down the spine, Tidak detours right. Always.
- The loop-back line joins the incoming flowline above the diamond,
  so only one arrow enters the decision symbol. Junctions carry an
  arrowhead, no dots (ISO 10.2.1.4).
- `"loop_style": "loop_limit"` switches loops to the ISO two-part
  loop-limit symbol when a dosen asks for it; default is the diamond.
- Loop back-edges run in the left gutter. Arrows never cross; if the
  checker reports a crossing, restructure with a connector pair instead
  of drawing it.
- Black on white, Times, no colors, no icons, no logos. It has to survive
  a dosen and a photocopier.
- One chart, one algorithm. Over ~25 blocks, split it.

Full block set: process, io, predefined, preparation, terminator,
connector, ellipsis, if, switch (cases/default/fallthrough), while,
do_while, for, parallel, try/catch/finally, break, continue, return.
Any block may carry `annotation`, `id`, `descriptor`, `source`.
For Python code, prefer `scripts/from_python.py code.py --function name`
over hand translation. Render with `--svg`, `--drawio`, `--pdf`.

## Other languages

For source that is not Python, map **each source statement** to exactly
one block and put its line number in the block's `source` field
(`"line 14-14"`). Never merge statements into one box or drop one
silently. If a statement cannot be mapped, stop and report it with its
line number instead of approximating.
