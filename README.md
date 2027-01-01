# strict-flowchart

[![tests](https://github.com/frsaghna/strict-flowchart/actions/workflows/test.yml/badge.svg)](https://github.com/frsaghna/strict-flowchart/actions/workflows/test.yml)

Programming code in, strict academic flowchart out. ISO 5807 symbols,
Yes/No on every decision
(Indonesian Ya/Tidak available with `"language": "id"`), black-on-white Times, and a hard guarantee
PlantUML never gave me: **arrows do not cross**. The renderer checks every
arrow segment and refuses to output a chart with a crossing.

Built as an agent skill (works with Claude Code, Codex, Cursor, OpenCode):
the agent translates code into structured JSON blocks, deterministic Python
(standard library only, zero install) validates, lays out, and renders.

## Install

```sh
pipx install git+https://github.com/frsaghna/strict-flowchart
strict-flowchart code.py --function process --pdf chart.pdf
strict-flowchart chart.json --svg chart.svg --drawio chart.drawio
strict-flowchart code.py   # writes code.svg/.pdf/.drawio/.json
```

Indonesian labels: `--language id` (Mulai/Selesai, Ya/Tidak).

## Try it from a clone

```sh
python3 scripts/from_python.py examples/kaf/process.py \
  --function process > /tmp/process.json
python3 scripts/flowchart.py /tmp/process.json \
  --svg out/process.svg --pdf out/process.pdf --drawio out/process.drawio
python3 scripts/flowchart.py examples/login.json \
  --svg out/login.svg --drawio out/login.drawio
python3 scripts/flowchart.py examples/loop-sum.json \
  --svg out/loop-sum.svg --drawio out/loop-sum.drawio
python3 -m unittest discover -s tests
```

Output: SVG and vector PDF for Word/LaTeX, editable draw.io for
revision notes, and the
JSON source so a fix is an edit, not a redraw.

## How zero crossings works

Structured blocks (sequence / if / while / for), each with one entry and one
exit, stacked on a main spine. Ya goes straight down, Tidak detours right,
loop back-edges run in a reserved left gutter and join the incoming
flowline above the diamond (one arrow into the decision), loop exits
in a reserved
right channel. Nested blocks physically cannot draw outside their parent,
so their arrows cannot cross the parent's. Then a checker verifies it.

See `references/standard.md` for the JSON format and rules.

Status: MVP. The Python parser handles if/elif/else, while, for
(incl. loop-else), try/except (each handler its own exclusive
path)/else/finally, match, with, and break/continue/return/raise.
Unsupported constructs stop with an error and line number instead
of being merged or dropped silently.

Full-feature example: `examples/full-feature.json` (switch, try/catch,
break/continue as lines, annotation, ellipsis, return).

## Guarantees

Guaranteed by the engine, for every valid flowchart JSON: the chart
renders (never refused), arrows do not cross, opposite-flow lines never
share a segment, lines do not touch unrelated symbols, every decision
has one entry and labelled exits, and no line dangles. The verifier
(`scripts/verify.py`) also rebuilds the drawn execution-path graph from
the geometry alone and requires it to match the control-flow graph of
the JSON, Yes/No labels included; CI runs it over 10,000 seeded random
programs on every push. A jump that
cannot be routed as a line uses a connector pair for that jump only.
The Python parser never drops or merges code silently: unsupported
constructs error with a line number, skipped functions/classes are
reported.

Depends on the agent: for languages other than Python, the agent maps
statements to JSON blocks (SKILL.md requires a line number per block
and a report for anything unmappable). The engine guarantees the
drawing; the mapping's faithfulness is the agent's responsibility.
