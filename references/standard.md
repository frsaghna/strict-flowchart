# strict-flowchart IR and standard

## Document

```json
{
  "title": "Flowchart login",
  "language": "id",
  "body": [ ...blocks... ]
}
```

`language`: `id` (Mulai/Selesai/Ya/Tidak) or `en` (Start/End/Yes/No).
Start/end terminators are added automatically.

## Blocks

| type | fields | symbol (ISO 5807) |
|---|---|---|
| `process` | `label` | rectangle — assignment, computation |
| `io` | `label` | parallelogram — input/output |
| `predefined` | `label` | double-bar rectangle — subroutine call (9.2.2.1) |
| `preparation` | `label` | hexagon — initialization / index modification (9.2.2.3) |
| `terminator` | `label` | rounded rectangle — explicit stop/return point |
| `connector` | `label` (one letter) | circle — jump to matching connector |
| `if` | `condition`, `then` [blocks], `else` [blocks, optional] | diamond |
| `while` | `condition`, `body` [blocks] | diamond + left-gutter back-edge |
| `do_while` | `condition`, `body` [blocks] | body first, diamond below |
| `for` | `init`, `condition`, `update`, `body` [blocks] | init process + while |
| `parallel` | `branches` [list of block lists] | double-line bars synchronising parallel branches (9.2.2.5) |

Any block may carry an optional `source` field (e.g. `"auth.py:12-18"`)
recording which code lines it came from. The renderer ignores it; it exists
so a human can audit the translation.

## Layout rules (checked before writing)

- Structured blocks only: every block has one entry (top center) and one
  exit (bottom center). Nested blocks cannot draw outside their parent.
- Loop-back lines join the incoming flowline above the diamond at a
  junction, so exactly one arrow enters the decision symbol.
- Ya straight down the main spine; Tidak detours right and merges at a
  junction. Loop back-edges use a reserved left gutter; loop exits use
  a reserved right channel. Each nesting level reserves its own channels.
- Orthogonal arrows only. No diagonals, no colors, Times, black on white.
- Before any file is written, `scripts/verify.py` checks the built chart:
  crossings, opposite-flow overlaps, lines through symbols, dangling
  lines, decision entries/labels, and that the drawn execution-path
  graph matches the JSON control flow. A problem means no file is
  written and a non-zero exit, with the input JSON printed to reproduce.
  Tested on 10,000 randomly generated programs; strong evidence, not
  proof for every possible input.
- Messy flow (early return, deep break, goto) is expressed with connector
  pairs or a chart split — never by drawing a crossing line.

## Validation

Errors: unknown type, empty label/condition, `if` without `then`,
loop without `body`, bad language.
Warnings: nesting deeper than 4, more than 25 blocks, label over 90 chars.
Warnings mean the chart is probably too big for one paper figure: split it
or collapse a subroutine into `predefined`.

## Not in scope

Kerangka pikiran, business-process/swimlane diagrams, UML, architecture
diagrams. Programming control flow only.

## ISO 5807-1985 audit (program flowchart only)

Audited against the full standard, section 5 (program flowchart) and the
consolidated table (section 11): the program-flowchart symbol set is Data,
Process, Predefined process, Preparation, Decision, Parallel mode, Loop
limit, Line, Dashed line, Connector, Terminator, Annotation, Ellipsis.
Data-media symbols (document, display, manual input, storage...) belong to
data/system charts and are deliberately not block types here.

Conventions implemented, by clause:
- 9.2.2.4 Decision has a single entry; exits carry condition values
  (10.3.1.2) — Ya/Tidak labels on every decision exit.
- 9.2.2.6 Loop limit is available as `"loop_style": "loop_limit"`:
  two-part symbol, same identifier on both parts, test conditions inside
  the part where the test happens. Default stays the decision-diamond form
  Indonesian academic charts expect.
- 9.4.1 Connector pairs must contain the same unique identification —
  the validator requires each manually specified connector label exactly
  twice. Auto jump connectors may collect several entries into one exit.
- 10.1.2 Symbols are uniform width per kind; text wraps, height grows.
- 10.1.4/10.1.5 Optional `id` renders above-left, `descriptor` above-right.
- 10.2.1.1 Flow is top-to-bottom; 10.2.1.3 crossing of lines is avoided —
  here, refused: the checker fails the render on any proper crossing.
- 10.2.1.4 Joining lines carry an arrowhead at the junction showing flow
  direction (loop-back, branch merges, loop exit). No junction dots.
- 10.2.1.5 Lines enter at the top, leave at the right or bottom, directed
  toward the symbol centre. The loop-back joins the incoming flowline
  above the diamond so one arrow enters the decision.
- 10.2.2 Lines are broken with connectors to avoid crossings/long lines.

Also implemented: annotation symbol (9.4.3, `annotation` field on a block),
ellipsis (9.4.4, `ellipsis` block), dashed alternative line (9.3.2.3, used
for try/catch), switch/multiple exits (10.3.1, `switch` with labelled case
columns on a branching bus, optional `default`, `fallthrough` per case),
try/catch/finally, break/continue/return. Jump lines are drawn directly
when they cross nothing; when they would cross, the chart is rebuilt with
ISO connector pairs (10.2.2.1) — B<n> for break, C<n> for continue. A
for-loop continue lands above the update step, never skipping it.
Outputs: SVG, draw.io, and vector PDF (`--pdf`). Deterministic Python
input: `scripts/from_python.py` (ast, source line refs on every block).

Constant-true loops (`while True`, `while 1`): no decision diamond
(known deviation, since the No branch could never be taken). Flow enters
the body directly; the loop-back joins the incoming flowline above the
entry so one line enters it; continue returns to that entry; break is
the only drawn exit. Lines by default, connector pairs only under the
routing rules below.
No break means code after the loop is reported unreachable and no
flowline is drawn to it. All flowlines share one stroke width.

Routing (project rules): loop-backs, continue, break and loop exits
are lines by default, orthogonal, left lanes for returns and right
lanes for exits, inner loops on inner lanes. Lines to the same target
share its lane and join before the target. No arrowhead where a single
line merely changes segment (pass-through merge). Connector pairs only
when no collision-free route exists after rerouting lane offsets, or a
jump line exceeds a user-set `max_line_length` (disabled by default),
or `"jump_style": "connector"` is set; per jump only, and the reason
is reported. Continue/break are never process
boxes. Function start terminators show parameters.
