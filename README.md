# strict-flowchart

[![tests](https://github.com/frsaghna/strict-flowchart/actions/workflows/test.yml/badge.svg)](https://github.com/frsaghna/strict-flowchart/actions/workflows/test.yml)

Academic flowchart out, following ISO 5807:1985 symbols and
conventions (this is not an ISO certification). Yes/No on every
decision (Indonesian Ya/Tidak available with `"language": "id"`),
black-on-white Times.

Every chart is checked before it is written: no crossing lines, and
the drawn paths match the input JSON. If the check fails, no file is
produced. Tested on 10,000 randomly generated programs; this is
strong evidence, not proof for every possible input.
Python is translated by a deterministic parser; unsupported
statements should be rejected. For other languages, an AI agent
writes the JSON, so review that it matches your source.

Built as an agent skill (works with Claude Code, Codex, Cursor,
OpenCode) on a deterministic Python engine (standard library only).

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

## How the layout avoids crossings

Structured blocks (sequence / if / while / for), each with one entry
and one exit, stacked on a main spine. Normally Yes goes straight
down and No detours right; when exactly one branch jumps
(break/continue/return/raise), the jumping branch leaves from the
side of the diamond (left for continue, right otherwise) and the
other branch stays on the spine, labels unchanged. Loop back-edges
run in a reserved left gutter and join the incoming flowline above
the diamond (one arrow into the decision), loop exits in a reserved
right channel. Then the verifier checks the drawn chart — crossings,
opposite-flow overlaps, lines touching unrelated symbols, dangling
lines, and the drawn execution-path graph against the JSON — before
any file is written.

See `references/standard.md` for the JSON format and rules.

Status: MVP. The Python parser handles if/elif/else, while, for
(incl. loop-else), try/except (each handler its own exclusive
path)/else/finally, match, with, and break/continue/return/raise.
Unsupported constructs stop with an error and line number instead
of being merged or dropped silently.

Full-feature example: `examples/full-feature.json` (switch, try/catch,
break/continue as lines, annotation, ellipsis, return).

## Checking, connectors, and known deviations

Every chart is checked before it is written: no crossing lines, and
the drawn paths match the input JSON. If the check fails, no file is
produced — the problems and the input JSON needed to reproduce them
are printed instead. Tested on 10,000 randomly generated programs;
this is strong evidence, not proof for every possible input.
Python is translated by a deterministic parser; unsupported
statements should be rejected with an error and line number (when
charting a whole file, top-level function/class definitions are
reported as skipped on stderr, not silently dropped). For other
languages, an AI agent writes the JSON, so review that it matches
your source; SKILL.md requires a line number per block and a report
for anything unmappable.

Connectors replace lines only per jump, and the reason is printed:
when a break/continue line cannot be routed without crossing or
touching something after rerouting, when it exceeds a user-set
`max_line_length` (disabled by default), or when the document sets
`"jump_style": "connector"`. Otherwise jumps are drawn as lines.

This tool follows ISO 5807:1985 symbols and conventions for program
flowcharts; it is not certified against the standard. Known
deviations and extensions:

- A constant-true loop (`while True`, `while 1`) is drawn without a
  decision diamond, since its No exit can never be taken; break is
  the only drawn exit, and unreachable code after a no-exit loop is
  omitted (with a warning).
- Each `return`/`raise` gets its own terminator, so a chart can have
  several terminators and no single End; End is omitted when flow
  cannot reach it. Unreachable statements are not drawn.
- `try`/`except`/`finally` and `switch` have no dedicated ISO 5807
  program-flowchart construct; they are represented with the dashed
  alternative line to handler columns, and a labelled branching bus
  with case columns, respectively.
- Automatic jump connectors (B/C + number) may collect several
  entries into one exit with the same identification; manually
  specified connectors must still pair exactly twice.
- A jumping if-branch leaves from the side of the diamond (see
  above) instead of always Yes-down/No-right.
- The two-part loop-limit symbol is optional
  (`"loop_style": "loop_limit"`); the default is the decision
  diamond. For-each loops draw an explicit "next item" assignment
  step, and annotations render as an open bracket with a dashed
  leader to the right of the symbol.
