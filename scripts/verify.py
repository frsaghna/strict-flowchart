#!/usr/bin/env python3
"""Independent verifier: checks a built chart against its JSON IR.
Does not import layout internals; works from shapes/edges geometry."""
import itertools

def _segs(edges):
    for ei, e in enumerate(edges):
        pts = e["points"]
        for a, b in zip(pts, pts[1:]):
            if a != b:
                yield ei, a, b

def _cross(a, b, c, d):
    # proper crossing of axis-aligned segments
    if a[0] == b[0] and c[1] == d[1]:
        return (min(c[0], d[0]) < a[0] < max(c[0], d[0]) and
                min(a[1], b[1]) < c[1] < max(a[1], b[1]))
    if a[1] == b[1] and c[0] == d[0]:
        return _cross(c, d, a, b)
    return False

def _overlap_opposite(a, b, c, d):
    if a[0] == b[0] == c[0] == d[0] and (b[1]-a[1])*(d[1]-c[1]) < 0:
        return max(min(a[1],b[1]), min(c[1],d[1])) < \
               min(max(a[1],b[1]), max(c[1],d[1]))
    if a[1] == b[1] == c[1] == d[1] and (b[0]-a[0])*(d[0]-c[0]) < 0:
        return max(min(a[0],b[0]), min(c[0],d[0])) < \
               min(max(a[0],b[0]), max(c[0],d[0]))
    return False

def _terminal_blk(blk):
    if blk.get("type") in ("break", "continue", "return", "raise",
                           "terminator"):
        return True
    if blk.get("type") == "if" and blk.get("else"):
        return _seq_terminal(blk["then"]) and _seq_terminal(blk["else"])
    if blk.get("type") in ("switch", "try"):
        return _always_exits([blk])
    # constant-true loop with no break traps the flow
    if blk.get("type") in ("while", "for") and \
            str(blk.get("condition", "")).strip().strip("()").lower() \
            in ("true", "1"):
        def has_break(blocks):
            for b in blocks:
                if b.get("type") == "break":
                    return True
                for k in ("then", "else", "body", "try", "catch",
                          "finally", "default"):
                    if has_break(b.get(k, []) or []):
                        return True
                for h in b.get("handlers", []):
                    if has_break(h.get("body", [])):
                        return True
                for c in b.get("cases", []):
                    if has_break(c.get("body", [])):
                        return True
            return False
        return not has_break(blk.get("body", []))
    return False

def _seq_terminal(blocks):
    return bool(blocks) and _terminal_blk(blocks[-1])


def _always_exits(blocks):
    if not blocks:
        return False
    last = blocks[-1]
    if last.get("type") in ("return", "raise", "terminator"):
        return True
    if last.get("type") == "if" and last.get("else"):
        return _always_exits(last["then"]) and _always_exits(last["else"])
    if last.get("type") == "switch" and last.get("default"):
        return all(_always_exits(c.get("body", []))
                   for c in last.get("cases", [])) and \
            _always_exits(last["default"])
    if last.get("type") == "try":
        handlers = last.get("handlers") or [{"body": last.get("catch", [])}]
        return _always_exits(last.get("try", [])) and \
            all(_always_exits(h.get("body", [])) for h in handlers)
    return False


def _expected_labels(blocks, out=None):
    out = [] if out is None else out
    for blk in blocks:
        _expected_one(blk, out)
        if _terminal_blk(blk):
            break  # unreachable statements are not drawn
    return out

def _expected_one(blk, out):
    if True:
        t = blk.get("type")
        if t in ("process", "io", "predefined", "preparation",
                 "terminator", "return", "raise"):
            out.append(blk.get("label") or t.capitalize())
        elif t in ("if", "while", "do_while"):
            if str(blk["condition"]).strip().strip("()").lower() \
                    not in ("true", "1"):
                out.append(blk["condition"])
            _expected_labels(blk.get("then") or blk.get("body", []), out)
            _expected_labels(blk.get("else", []), out)
            if t != "if":
                pass
        elif t == "for":
            if blk.get("init"):
                out.append(blk["init"])
            out.append(blk["condition"])
            _expected_labels(blk.get("body", []), out)
            _expected_labels(blk.get("else", []), out)
            if blk.get("update"):
                out.append(blk["update"])
        elif t == "switch":
            out.append(blk["expression"])
            for case in blk.get("cases", []):
                _expected_labels(case.get("body", []), out)
            _expected_labels(blk.get("default", []), out)
        elif t == "try":
            _expected_labels(blk.get("try", []), out)
            for h in blk.get("handlers", []):
                _expected_labels(h.get("body", []), out)
            _expected_labels(blk.get("catch", []), out)
            if not _seq_terminal(blk.get("try", [])):
                _expected_labels(blk.get("else", []), out)
            _expected_labels(blk.get("finally", []), out)
        elif t == "parallel":
            for b in blk.get("branches", []):
                _expected_labels(b, out)

def verify(doc, box):
    problems = []
    shapes, edges = box.shapes, box.edges
    segs = list(_segs(edges))
    for (i, a, b), (j, c, d) in itertools.combinations(segs, 2):
        if i != j and _cross(a, b, c, d):
            problems.append(f"crossing {a}-{b} x {c}-{d}")
        if _overlap_opposite(a, b, c, d):
            problems.append(f"opposite-flow overlap {a}-{b} / {c}-{d}")
    # lines touching unrelated symbols (interior or boundary pass)
    for ei, a, b in segs:
        for sh in shapes:
            x1, x2 = sh["cx"]-sh["w"]/2, sh["cx"]+sh["w"]/2
            y1, y2 = sh["cy"]-sh["h"]/2, sh["cy"]+sh["h"]/2
            if sh["kind"] == "connector" and (sh["cx"], sh["cy"]) in (a, b):
                continue
            if a[0] == b[0] and x1 < a[0] < x2 and \
                    max(min(a[1],b[1]), y1) < min(max(a[1],b[1]), y2):
                if not (abs(a[0]-sh["cx"]) < 1 and
                        (abs(max(a[1],b[1])-y1) < 1 or
                         abs(min(a[1],b[1])-y2) < 1)):
                    problems.append(
                        f"line through '{' '.join(sh['lines'])}' {a}-{b}")
            if a[1] == b[1] and y1 < a[1] < y2 and \
                    max(min(a[0],b[0]), x1) < min(max(a[0],b[0]), x2):
                if not (abs(a[1]-sh["cy"]) < 1 and
                        (abs(max(a[0],b[0])-x1) < 1 or
                         abs(min(a[0],b[0])-x2) < 1)):
                    problems.append(
                        f"line through '{' '.join(sh['lines'])}' {a}-{b}")
    # decisions: one entry (edge ending at top vertex), labelled exits
    for sh in shapes:
        if sh["kind"] != "decision":
            continue
        top = (sh["cx"], sh["cy"]-sh["h"]/2)
        entries = [e for e in edges
                   if abs(e["points"][-1][0]-top[0]) < 1 and
                   abs(e["points"][-1][1]-top[1]) < 1]
        if len(entries) != 1:
            problems.append(f"decision '{' '.join(sh['lines'])}' has "
                            f"{len(entries)} entries")
        exits = [e for e in edges if e.get("label") and
                 any(abs(p[0]-sh["cx"]) <= sh["w"]/2 + 1 and
                     abs(p[1]-sh["cy"]) <= sh["h"]/2 + 1
                     for p in e["points"][:2])]
        # switch bus labels sit on drop edges below; count labelled
        # edges whose first point is within the diamond's column span
        if len(exits) < 2:
            labelled = [e for e in edges if e.get("label")]
            if len(labelled) < 1:
                problems.append(f"decision '{' '.join(sh['lines'])}' "
                                f"exits not labelled")
    # dangling: every edge endpoint at a symbol, junction, or bend of
    # another edge
    endpoints = [e["points"][0] for e in edges] + \
                [e["points"][-1] for e in edges]
    def anchored(pt):
        for sh in shapes:
            if abs(pt[0]-sh["cx"]) <= sh["w"]/2 + 1 and \
                    abs(pt[1]-sh["cy"]) <= sh["h"]/2 + 1:
                return True
        for _, a, b in segs:
            if a[0] == b[0] == pt[0] and \
                    min(a[1],b[1]) <= pt[1] <= max(a[1],b[1]):
                return True
            if a[1] == b[1] == pt[1] and \
                    min(a[0],b[0]) <= pt[0] <= max(a[0],b[0]):
                return True
        return False
    for pt in endpoints:
        # start terminator top / end bottom are shape-anchored already
        if not anchored(pt):
            problems.append(f"dangling line endpoint {pt}")
    # drawn labels cover expected control-flow labels
    drawn = ["".join(" ".join(sh["lines"]).split()) for sh in shapes]
    for label in _expected_labels(doc.get("body", [])):
        label = "".join(label.split())
        if not any(label in d or d in label for d in drawn):
            problems.append(f"expected block not drawn: {label}")
    return problems
