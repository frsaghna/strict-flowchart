#!/usr/bin/env python3
"""strict-flowchart CLI: code or JSON in, ISO 5807 flowchart out.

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
        fn = next((n for n in ast.walk(tree)
                   if isinstance(n, (ast.FunctionDef,
                                     ast.AsyncFunctionDef))
                   and n.name == function), None)
        if fn is None:
            raise ValueError(f"function {function} not found")
        params = ", ".join(a.arg for a in fn.args.args)
        start = (f"Mulai {function}({params})" if language == "id"
                 else f"Start {function}({params})")
        return {"title": function, "language": language,
                "start": start, "body": fp.convert_body(fn.body, lines)}
    return {"title": Path(path).stem, "language": language,
            "body": fp.convert_body(tree.body, lines)}


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="strict-flowchart",
        description="Programming code in, strict ISO 5807 academic "
                    "flowchart out. Arrows do not cross.")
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
    crossings = fc.find_crossings(box)
    if crossings:
        for c in crossings:
            print(f"error: {c}", file=sys.stderr)
        return 2

    stem = Path(args.input).with_suffix("")
    wanted = {"svg": args.svg, "pdf": args.pdf,
              "drawio": args.drawio, "json": args.json}
    if all(v is None for v in wanted.values()):
        wanted = {k: "" for k in wanted}
    title = doc.get("title", "")
    for kind, target in wanted.items():
        if target is None:
            continue
        out = Path(target) if target else stem.with_suffix(
            {"drawio": ".drawio"}.get(kind, f".{kind}"))
        if kind == "svg":
            out.write_text(fc.render_svg(box, title))
        elif kind == "pdf":
            out.write_bytes(fc.render_pdf(box, title))
        elif kind == "drawio":
            out.write_text(fc.render_drawio(box))
        else:
            out.write_text(json.dumps(doc, indent=2,
                                      ensure_ascii=False) + "\n")
        print(f"wrote {out}")
    print(f"ok: {len(box.shapes)} symbols, 0 crossings, "
          f"{box.left + box.right + 80:.0f}x{box.height + 80:.0f}px")
    return 0


if __name__ == "__main__":
    sys.exit(main())
