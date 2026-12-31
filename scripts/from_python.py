#!/usr/bin/env python3
"""Deterministic Python -> strict-flowchart IR, using ast only.

Usage: python3 scripts/from_python.py code.py [--function name]
       [--language id|en] > flowchart.json
No AI guessing: every block carries its source line range.
"""
import argparse
import ast
import json
import sys
from pathlib import Path


LANG = "en"


def src(node, lines):
    return ast.get_source_segment("\n".join(lines), node) or ast.unparse(node)


def convert_body(stmts, lines):
    blocks = []
    for stmt in stmts:
        blocks.extend(convert(stmt, lines))
    return blocks


def convert(stmt, lines):
    ref = {"source": f"line {stmt.lineno}-{stmt.end_lineno}"}
    if isinstance(stmt, ast.If):
        blk = {"type": "if", "condition": src(stmt.test, lines),
               "then": convert_body(stmt.body, lines), **ref}
        if stmt.orelse:
            blk["else"] = convert_body(stmt.orelse, lines)
        return [blk]
    if isinstance(stmt, ast.While):
        blk = {"type": "while", "condition": src(stmt.test, lines),
               "body": convert_body(stmt.body, lines), **ref}
        if stmt.orelse:
            blk["else"] = convert_body(stmt.orelse, lines)
        return [blk]
    if isinstance(stmt, ast.For):
        blk = {"type": "for",
                 "variable": src(stmt.target, lines),
                 "init": f"{src(stmt.target, lines)} in "
                         f"{src(stmt.iter, lines)}",
                 "condition": ("masih ada item" if LANG == "id"
                             else "more items?"),
                 "body": convert_body(stmt.body, lines), **ref}
        if stmt.orelse:
            blk["else"] = convert_body(stmt.orelse, lines)
        return [blk]
    if isinstance(stmt, ast.Raise):
        label = "Raise"
        if stmt.exc is not None:
            label += " " + src(stmt.exc, lines)
        return [{"type": "raise", "label": label, **ref}]
    if isinstance(stmt, ast.Break):
        return [{"type": "break", **ref}]
    if isinstance(stmt, ast.Continue):
        return [{"type": "continue", **ref}]
    if isinstance(stmt, ast.Return):
        label = "Return"
        if stmt.value is not None:
            label += " " + src(stmt.value, lines)
        return [{"type": "return", "label": label, **ref}]
    if isinstance(stmt, ast.Try):
        handlers = []
        for handler in stmt.handlers:
            label = "except"
            if handler.type is not None:
                label += " " + src(handler.type, lines)
            if handler.name:
                label += f" as {handler.name}"
            handlers.append({"label": label,
                             "body": convert_body(handler.body, lines)})
        blk = {"type": "try", "try": convert_body(stmt.body, lines),
               "handlers": handlers, **ref}
        if stmt.orelse:
            blk["else"] = convert_body(stmt.orelse, lines)
        if stmt.finalbody:
            blk["finally"] = convert_body(stmt.finalbody, lines)
        return [blk]
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        items = ", ".join(src(i, lines) for i in stmt.items)
        return [{"type": "process", "label": f"with {items}", **ref}] + \
            convert_body(stmt.body, lines)
    if isinstance(stmt, ast.Match):
        cases, default = [], None
        for case in stmt.cases:
            body = convert_body(case.body, lines)
            if isinstance(case.pattern, ast.MatchAs) and \
                    case.pattern.pattern is None:
                default = body
            else:
                label = src(case.pattern, lines)
                if case.guard is not None:
                    label += f" if {src(case.guard, lines)}"
                cases.append({"label": label, "body": body})
        blk = {"type": "switch", "expression": src(stmt.subject, lines),
               "cases": cases, **ref}
        if default is not None:
            blk["default"] = default
        return [blk]
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        call = stmt.value
        name = src(call.func, lines)
        parts = [src(a, lines) for a in call.args]
        parts += [(f"{kw.arg}={src(kw.value, lines)}" if kw.arg
                   else f"**{src(kw.value, lines)}")
                  for kw in call.keywords]
        args = ", ".join(parts)
        if name == "print":
            return [{"type": "io", "label": f"Output {args}", **ref}]
        return [{"type": "predefined", "label": f"{name}({args})", **ref}]
    if isinstance(stmt, ast.Pass):
        return [{"type": "process", "label": "pass", **ref}]
    if isinstance(stmt, ast.Assign) and any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id == "input" for n in ast.walk(stmt.value)):
        target = ", ".join(src(t, lines) for t in stmt.targets)
        return [{"type": "io", "label": f"Input {target}", **ref}]
    if isinstance(stmt, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
        return [{"type": "process", "label": src(stmt, lines), **ref}]
    raise ValueError(
        f"unsupported construct {type(stmt).__name__} "
        f"at line {stmt.lineno}: {src(stmt, lines).splitlines()[0]}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", help="Python source file")
    ap.add_argument("--function", help="chart only this function")
    ap.add_argument("--language", default="en", choices=["id", "en"])
    args = ap.parse_args(argv)
    try:
        return _run(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _run(args):
    global LANG
    LANG = args.language
    text = Path(args.input).read_text()
    lines = text.splitlines()
    tree = ast.parse(text)
    if args.function:
        fn = next((n for n in ast.walk(tree)
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and n.name == args.function), None)
        if fn is None:
            print(f"error: function {args.function} not found",
                  file=sys.stderr)
            return 2
        body = convert_body(fn.body, lines)
        params = ", ".join(a.arg for a in fn.args.args)
        doc = {"title": args.function, "language": args.language,
               "start": (f"Mulai {args.function}({params})"
                         if args.language == "id"
                         else f"Start {args.function}({params})"),
               "body": body}
    else:
        doc = {"title": Path(args.input).stem, "language": args.language,
               "body": convert_body(tree.body, lines)}
    print(json.dumps(doc, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
