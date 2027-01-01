---
name: strict-flowchart
description: Turn programming code or pseudocode into an academic flowchart following ISO 5807:1985 symbols and conventions (not a certification), as SVG + editable draw.io. Every chart is checked before it is written — no crossing lines, and the drawn paths match the input JSON; if the check fails, no file is produced. Use when the user asks for a flowchart of code, an algorithm, a program flow, or a Bab III system flowchart for a paper/skripsi. Programming only — not for kerangka pikiran, business process, or org charts.
---

# strict-flowchart

For Python, prefer the deterministic parser (below); unsupported
statements should be rejected, not approximated. For other languages
you translate code into structured JSON blocks — review that the JSON
matches the source, since that mapping is yours. You never draw
coordinates. `scripts/flowchart.py` validates the blocks, lays them
out on a main spine with reserved routing channels, and checks every
chart before writing any file: no crossing lines, and the drawn
paths match the input JSON. If the check fails, no file is produced
and the problems plus the input JSON are printed. Tested on 10,000
randomly generated programs; this is strong evidence, not proof for
every possible input.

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
4. If validation or verification fails, fix the JSON — never bypass
   the checker, and do not deliver a chart from a failed run (no
   file is produced).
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

- Normally Ya/Yes goes straight down the spine and Tidak/No detours
  right. Exception: when exactly one branch jumps
  (break/continue/return/raise), the jumping branch leaves from the
  side of the diamond (left for continue, right otherwise), the
  other branch stays on the spine, and the labels stay correct.
- The loop-back line joins the incoming flowline above the diamond,
  so only one arrow enters the decision symbol. Junctions carry an
  arrowhead, no dots (ISO 10.2.1.4).
- `"loop_style": "loop_limit"` switches loops to the ISO two-part
  loop-limit symbol when a dosen asks for it; default is the diamond.
- Loop back-edges run in the left gutter. Connectors replace lines
  only per jump: when a jump cannot be routed without crossing or
  touching something after rerouting, when it exceeds a user-set
  `max_line_length` (disabled by default), or when the document sets
  `"jump_style": "connector"`; the reason is printed.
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

## Known deviations

Following ISO 5807:1985 symbols/conventions is not a certification.
Constant-true loops draw no decision diamond; each return/raise has
its own terminator and End may be omitted when unreachable;
try/except (dashed handler lines) and switch (labelled branching
bus) are extensions beyond the basic program-flowchart constructs;
automatic jump connectors may collect several entries into one
exit; a jumping if-branch leaves from the diamond side; loop-limit
symbols are optional (`"loop_style": "loop_limit"`, default
diamond); annotations render as an open bracket with dashed leader.
