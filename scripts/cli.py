#!/usr/bin/env python3
"""strict-flowchart CLI: Python code or JSON in, flowchart out,
following ISO 5807:1985 symbols and conventions (not a certification).
Every chart is verified before any file is written.

  strict-flowchart code.py --function process --pdf chart.pdf
  strict-flowchart chart.json --svg chart.svg --drawio chart.drawio
  strict-flowchart code.py            # writes code.svg/.pdf/.drawio/.json
"""
import argparse
import ast
import json
import sys
from pathlib import Path

try:
    from . import flowchart as fc
    from . import from_python as fp
except ImportError:  # run as a plain script from the repo
    sys.path.insert(0, str(Path(__file__).parent))
    import flowchart as fc
    import from_python as fp


def load_doc(path, function, language):
    text = Path(path).read_text()
    if path.endswith(".json"):
        return json.loads(text)
    if not path.endswith(".py"):
        raise ValueError("input must be a .py or .json file")
    fp.LANG = language
    lines = text.splitlines()
    tree = ast.parse(text)
    if function:
        return fp.function_doc(tree, lines, function, language)
    body, skipped = fp.convert_module(tree, lines)
    for note in skipped:
        print(f"note: skipped {note} "
              "(use --function to chart a function)", file=sys.stderr)
    return {"title": Path(path).stem, "language": language,
            "body": body}


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="strict-flowchart",
        description="Programming code in, strict ISO 5807 academic "
                    "flowchart out. Every chart is checked before it is "
                    "written; if the check fails, no file is produced.")
    ap.add_argument("input", help="Python source (.py) or flowchart "
                                  "JSON (.json)")
    ap.add_argument("--function", help="chart only this function (.py)")
    ap.add_argument("--language", default="en", choices=["id", "en"],
                    help="labels: en (Yes/No) or id (Ya/Tidak)")
    ap.add_argument("--svg", nargs="?", const="", metavar="PATH",
                    help="write SVG (default: <input>.svg)")
    ap.add_argument("--pdf", nargs="?", const="", metavar="PATH",
                    help="write vector PDF (default: <input>.pdf)")
    ap.add_argument("--drawio", nargs="?", const="", metavar="PATH",
                    help="write draw.io (default: <input>.drawio)")
    ap.add_argument("--json", nargs="?", const="", metavar="PATH",
                    help="write flowchart JSON IR (default: <input>.json)")
    args = ap.parse_args(argv)

    try:
        doc = load_doc(args.input, args.function, args.language)
    except (ValueError, SyntaxError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    errors, warnings = fc.validate(doc)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        return 2
    box = fc.build(doc)
    for reason in box.connector_reasons:
        print(f"connector pair used: {reason}", file=sys.stderr)
    if not fc.verify_or_report(doc, box):
        return 2

    stem = Path(args.input).with_suffix("")
    wanted = {"svg": args.svg, "pdf": args.pdf,
              "drawio": args.drawio, "json": args.json}
    if all(v is None for v in wanted.values()):
        wanted = {k: "" for k in wanted}
    title = doc.get("title", "")
    # Render everything in memory first; write only after the
    # verification gate above and successful rendering of all formats.
    outputs = []
    for kind, target in wanted.items():
        if target is None:
            continue
        out = Path(target) if target else stem.with_suffix(
            {"drawio": ".drawio"}.get(kind, f".{kind}"))
        if kind == "svg":
            data = fc.render_svg(box, title).encode()
        elif kind == "pdf":
            data = fc.render_pdf(box, title)
        elif kind == "drawio":
            data = fc.render_drawio(box).encode()
        else:
            data = (json.dumps(doc, indent=2, ensure_ascii=False)
                    + "\n").encode()
        outputs.append((out, data))
    for out, data in outputs:
        out.write_bytes(data)
        print(f"wrote {out}")
    print(f"ok: {len(box.shapes)} symbols, verified, 0 crossings, "
          f"{box.left + box.right + 80:.0f}x{box.height + 80:.0f}px")
    return 0


if __name__ == "__main__":
    sys.exit(main())
