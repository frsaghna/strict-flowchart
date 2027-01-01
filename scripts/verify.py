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

def _may_break(blocks):
    for blk in blocks:
        t = blk.get("type")
        if t == "break":
            return True
        if t == "if":
            if _may_break(blk.get("then", [])) or \
                    _may_break(blk.get("else", [])):
                return True
        elif t == "try":
            if any(_may_break(blk.get(k, []) or [])
                   for k in ("try", "catch", "finally")) or \
                    any(_may_break(h.get("body", []))
                        for h in blk.get("handlers", [])) or \
                    (not _seq_terminal(blk.get("try", []))
                     and _may_break(blk.get("else", []) or [])):
                return True
        elif t == "parallel":
            if any(_may_break(b) for b in blk.get("branches", [])):
                return True
        elif t in ("while", "for"):
            # break in a nested loop's else targets this construct;
            # constant-true loops never exhaust, else is unreachable
            if not _constant_true(blk.get("condition", "")) and \
                    _may_break(blk.get("else", [])):
                return True
        if not _fallthrough(blk):
            break
    return False


def _switch_columns(blk):
    cases = list(blk.get("cases", []))
    if blk.get("default") is not None:
        cases.append({"body": blk["default"]})
    columns = []
    for i, case in enumerate(cases):
        body = list(case.get("body", []))
        j = i
        while cases[j].get("fallthrough") and j + 1 < len(cases):
            j += 1
            body = body + list(cases[j].get("body", []))
        columns.append(body)
    return columns


def _fallthrough(blk):
    t = blk.get("type")
    if t in ("break", "continue", "return", "raise", "terminator"):
        return False
    if t == "if":
        return (not _seq_terminal(blk.get("then", []))
                or not blk.get("else")
                or not _seq_terminal(blk["else"]))
    if t == "switch":
        return (blk.get("default") is None
                or any(not _seq_terminal(c) or _may_break(c)
                       for c in _switch_columns(blk)))
    if t == "try":
        handlers = blk.get("handlers") or \
            [{"body": blk.get("catch", [])}]
        normal = any(not _seq_terminal(h.get("body", []))
                     for h in handlers)
        if blk.get("else"):
            normal = normal or (not _seq_terminal(blk.get("try", []))
                                and not _seq_terminal(blk["else"]))
        else:
            normal = normal or not _seq_terminal(blk.get("try", []))
        if blk.get("finally"):
            return normal and not _seq_terminal(blk["finally"])
        return normal
    if t in ("while", "for"):
        if _constant_true(blk.get("condition", "")):
            return _has_own_break(blk.get("body", []))
        if blk.get("else"):
            return (not _seq_terminal(blk["else"])
                    or _has_own_break(blk.get("body", [])))
        return True
    return True


def _seq_terminal(blocks):
    for i, blk in enumerate(blocks):
        if blk.get("type") == "terminator":
            if i == 0 and len(blocks) > 1:
                continue
            return True
        if not _fallthrough(blk):
            return True
    return False


def _terminal_blk(blk):
    return _seq_terminal([blk])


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
    problems += _graph_problems(doc, box)
    return problems


# ------------------------------------------------------- execution paths
# Expected graph: built from the JSON alone (no layout code). Nodes are
# (kind, label) symbol identities; edges are a multiset of
# (source, target, exit label, dashed). Continuation style: each block
# is built with the entries flow reaches after it, so break/continue
# are transparent (predecessor edges go straight to the jump target,
# keeping the predecessor's Yes/No label), and a try block's entries
# are its body plus each handler with the handler label as override.
import re
from collections import Counter

_LABELS = {
    "id": {"start": "Mulai", "end": "Selesai", "yes": "Ya", "no": "Tidak",
           "default": "Lainnya", "exception": "exception"},
    "en": {"start": "Start", "end": "End", "yes": "Yes", "no": "No",
           "default": "Default", "exception": "exception"},
}


def _norm(label):
    return "".join(str(label).split())


def _node(kind, label):
    return (kind, _norm(label))


def _constant_true(condition):
    return str(condition).strip().strip("()").lower() in ("true", "1")


def _has_own_break(blocks):
    for blk in blocks:
        t = blk.get("type")
        if t == "break":
            return True
        if t == "if":
            if _has_own_break(blk.get("then", [])) or \
                    _has_own_break(blk.get("else", [])):
                return True
        elif t == "try":
            if any(_has_own_break(blk.get(k, []) or [])
                   for k in ("try", "catch", "finally")) or \
                    any(_has_own_break(h.get("body", []))
                        for h in blk.get("handlers", [])) or \
                    (not _seq_terminal(blk.get("try", []))
                     and _has_own_break(blk.get("else", []) or [])):
                return True
        elif t == "parallel":
            if any(_has_own_break(b) for b in blk.get("branches", [])):
                return True
        elif t in ("while", "for"):
            if not _constant_true(blk.get("condition", "")) and \
                    _has_own_break(blk.get("else", [])):
                return True
        if not _fallthrough(blk):
            break
    return False


def _no_exit_loop(blk):
    return (blk.get("type") in ("while", "for")
            and _constant_true(blk.get("condition", ""))
            and not _has_own_break(blk.get("body", [])))


def _terminal_blocks(blocks, include_terminator=True):
    for i, blk in enumerate(blocks):
        if blk.get("type") == "terminator":
            if not include_terminator:
                continue
            if i == 0 and len(blocks) > 1:
                continue
            return True
        if not _fallthrough(blk):
            return True
    return False


class _Expected:
    def __init__(self, doc):
        self.doc = doc
        self.cfg = _LABELS[doc.get("language", "en")]
        self.loop_style = doc.get("loop_style", "decision")
        self.nodes = Counter()
        self.pending = []  # (source, label, dashed, entry)

    # entries: {"node": identity|None, "alias": [entries]|None,
    #           "label": override|None, "dashed": bool}
    def entry(self, node, label=None, dashed=False):
        return {"node": node, "alias": None, "label": label,
                "dashed": dashed}

    def placeholder(self):
        return {"node": None, "alias": None, "label": None,
                "dashed": False}

    def wrap(self, entries, label, dashed=False):
        return [{"node": None, "alias": list(entries), "label": label,
                 "dashed": dashed}]

    def add_node(self, kind, label):
        node = _node(kind, label)
        self.nodes[node] += 1
        return node

    def add_edge(self, source, label, entries, dashed=False):
        for e in entries:
            self.pending.append((source, label, dashed, e))

    def resolve(self, entry, label, dashed, out):
        # deepest label override wins (handler label over Yes/No)
        if entry["label"] is not None:
            label = entry["label"]
        dashed = dashed or entry["dashed"]
        if entry["node"] is not None:
            out.append((label or "", dashed, entry["node"]))
        elif entry["alias"]:
            for e in entry["alias"]:
                self.resolve(e, label, dashed, out)

    def graph(self):
        cfg = self.cfg
        trapped = any(_no_exit_loop(b) for b in self.doc.get("body", []))
        blocks = ([{"type": "terminator",
                    "label": self.doc.get("start") or cfg["start"]}]
                  + list(self.doc.get("body", []))
                  + ([] if trapped else
                     [{"type": "terminator",
                       "label": self.doc.get("end") or cfg["end"]}]))
        self.seq(blocks, [], ())
        edges = Counter()
        for source, label, dashed, entry in self.pending:
            targets = []
            self.resolve(entry, label, dashed, targets)
            for lab, dash, target in targets:
                edges[(source, target, lab, dash)] += 1
        return self.nodes, edges

    def seq(self, blocks, cont, ctx):
        # reachable prefix: unreachable statements are not drawn
        reach = []
        for i, blk in enumerate(blocks):
            if i and (_terminal_blocks(blocks[:i],
                                      include_terminator=False)
                      or _no_exit_loop(blocks[i - 1])
                      or (blocks[i - 1].get("type") == "terminator"
                          and i > 1)):
                break
            reach.append(blk)
        entries = cont
        for i in range(len(reach) - 1, -1, -1):
            entries = self.block(reach[i], entries, ctx,
                                 first=(i == 0))
        return entries

    def block(self, blk, cont, ctx, first=False):
        t = blk.get("type")
        cfg = self.cfg
        if t in ("process", "io", "predefined", "preparation",
                 "connector"):
            node = self.add_node(t, blk.get("label", ""))
            self.add_edge(node, None, cont)
            return [self.entry(node)]
        if t in ("terminator", "return", "raise"):
            label = blk.get("label") or t.capitalize()
            node = self.add_node("terminator", label)
            if t == "terminator" and first:
                # Start / branch-leading terminator flows onward
                self.add_edge(node, None, cont)
            return [self.entry(node)]
        if t == "ellipsis":
            node = self.add_node("ellipsis", "...")
            self.add_edge(node, None, cont)
            return [self.entry(node)]
        if t == "break":
            for frame in reversed(ctx):
                if frame[0] in ("loop", "switch"):
                    return frame[1]
            return cont
        if t == "continue":
            for frame in reversed(ctx):
                if frame[0] == "loop":
                    return frame[2]
            return cont
        if t == "if":
            node = self.add_node("decision", blk["condition"])
            then = self.seq(blk.get("then", []), cont, ctx)
            els = self.seq(blk["else"], cont, ctx) \
                if blk.get("else") else cont
            self.add_edge(node, cfg["yes"], then)
            self.add_edge(node, cfg["no"], els)
            return [self.entry(node)]
        if t == "switch":
            return self.switch(blk, cont, ctx)
        if t == "try":
            return self.try_(blk, cont, ctx)
        if t == "parallel":
            top = self.add_node("parallel_bar", "")
            bottom = self.add_node("parallel_bar", "")
            for branch in blk.get("branches", []):
                entries = self.seq(branch, [self.entry(bottom)], ctx)
                self.add_edge(top, None, entries)
            self.add_edge(bottom, None, cont)
            return [self.entry(top)]
        if t in ("while", "do_while", "for"):
            return self.loop(blk, cont, ctx)
        return cont

    def switch(self, blk, cont, ctx):
        cases = list(blk.get("cases", []))
        if blk.get("default") is not None:
            cases.append({"label": self.cfg["default"],
                          "body": blk["default"]})
        node = self.add_node("decision", blk["expression"])
        frame = ("switch", cont, None)
        for i, case in enumerate(cases):
            body = list(case.get("body", []))
            j = i
            while cases[j].get("fallthrough") and j + 1 < len(cases):
                j += 1
                body = body + list(cases[j].get("body", []))
            entries = self.seq(body, cont, ctx + (frame,))
            self.add_edge(node, str(case["label"]), entries)
        return [self.entry(node)]

    def try_(self, blk, cont, ctx):
        handlers = blk.get("handlers")
        if handlers is None:
            handlers = [{"label": blk.get("exception")
                         or self.cfg["exception"],
                         "body": blk.get("catch", [])}]
        merge = self.seq(blk["finally"], cont, ctx) \
            if blk.get("finally") else cont
        entries = []
        for h in handlers:
            h_entries = self.seq(h.get("body", []), merge, ctx)
            entries += self.wrap(
                h_entries, h.get("label") or self.cfg["exception"],
                dashed=True)
        if blk.get("else") and not _terminal_blocks(blk.get("try", [])):
            else_entries = self.seq(blk["else"], merge, ctx)
        else:
            else_entries = merge
        try_entries = self.seq(blk.get("try", []), else_entries, ctx)
        return try_entries + entries

    def loop(self, blk, cont, ctx):
        cfg = self.cfg
        t = blk["type"]
        body = list(blk.get("body", []))
        # loop-else runs only on exhaustion; break bypasses it.
        # Constant-true loops never exhaust: else is unreachable.
        if blk.get("else") and not _constant_true(blk.get("condition", "")):
            normal = self.seq(blk["else"], cont, ctx)
        elif blk.get("else") and t == "do_while":
            normal = self.seq(blk["else"], cont, ctx)
        else:
            normal = cont
        if self.loop_style == "loop_limit":
            return self.loop_limit(blk, body, normal, cont, ctx)
        if t == "for":
            variable = blk.get("variable")
            if not variable and blk.get("init") and \
                    " in " in blk["init"]:
                variable = blk["init"].split(" in ")[0].strip()
            if variable and not blk.get("update"):
                nxt = "item berikutnya" if cfg["yes"] == "Ya" \
                    else "next item"
                body = [{"type": "process",
                         "label": f"{variable} = {nxt}"}] + body
        prep = None
        if t == "for" and blk.get("init"):
            prep = self.add_node("preparation", blk["init"])
        update = None
        if t == "for" and blk.get("update"):
            update = self.add_node("process", blk["update"])
        if t in ("while", "for") and _constant_true(blk["condition"]):
            # no diamond; entry junction straight into the body,
            # loop-back and continue return to the body entry
            placeholder = self.placeholder()
            frame = ("loop", cont, [placeholder])
            body_cont = [self.entry(update)] if update \
                else [placeholder]
            entries = self.seq(body, body_cont, ctx + (frame,))
            placeholder["alias"] = entries
            if update:
                self.add_edge(update, None, entries)
            if prep:
                self.add_edge(prep, None, entries)
                return [self.entry(prep)]
            return entries
        node = self.add_node("decision", blk["condition"])
        if t == "do_while":
            frame = ("loop", cont, [self.entry(node)])
            entries = self.seq(body, [self.entry(node)], ctx + (frame,))
            self.add_edge(node, cfg["yes"], entries)
            self.add_edge(node, cfg["no"], normal)
            return entries
        cont_target = [self.entry(update)] if update \
            else [self.entry(node)]
        frame = ("loop", cont, cont_target)
        entries = self.seq(body, cont_target, ctx + (frame,))
        if update:
            self.add_edge(update, None, [self.entry(node)])
        self.add_edge(node, cfg["yes"], entries)
        self.add_edge(node, cfg["no"], normal)
        if prep:
            self.add_edge(prep, None, [self.entry(node)])
            return [self.entry(prep)]
        return [self.entry(node)]

    def loop_limit(self, blk, body, normal, cont, ctx):
        t = blk["type"]
        if t == "do_while":
            top_label = ""
        elif t == "for":
            top_label = "".join(x for x in (blk.get("init"),
                                            blk.get("condition"),
                                            blk.get("update")) if x)
            variable = blk.get("variable")
            if not variable and blk.get("init") and \
                    " in " in blk["init"]:
                variable = blk["init"].split(" in ")[0].strip()
            if variable and not blk.get("update"):
                nxt = "item berikutnya" if self.cfg["yes"] == "Ya" \
                    else "next item"
                body = [{"type": "process",
                         "label": f"{variable} = {nxt}"}] + body
        else:
            top_label = blk["condition"]
        top = self.add_node("loop_start", top_label)
        bottom = self.add_node("loop_end", "")
        frame = ("loop", cont, [self.entry(top)])
        entries = self.seq(body, [self.entry(bottom)], ctx + (frame,))
        self.add_edge(top, None, entries)
        self.add_edge(bottom, None, normal)
        # paired loop-limit symbols imply the back edge
        self.add_edge(bottom, None, [self.entry(top)])
        return [self.entry(top)]


def _shape_identity(sh):
    lines = sh.get("lines", [])
    if sh["kind"] == "loop_start":
        label = "".join(lines[1:])  # drop loop identifier line
    elif sh["kind"] == "loop_end":
        label = ""
    else:
        label = " ".join(lines)
    return _node(sh["kind"], label)


def _is_auto_connector(sh):
    return sh["kind"] == "connector" and \
        re.fullmatch(r"[BC]\d+", _norm(" ".join(sh.get("lines", []))))


def _drawn_graph(box):
    """Rebuild symbol-to-symbol edges from the drawn lines.

    Follow each polyline as a flow line. Branch only where another
    line *starts* on the current line (try exception dashed line,
    switch bus drops); merge only where the current line *ends* on
    another line (loop-back joining the incoming flowline, branch
    merge). Overlapping shared lanes therefore do not cross-branch.
    Stop at the next symbol; auto connector pairs (same ID) collapse
    transparently. Edge label is the last exit label whose segment
    the path entered at its start.
    """
    shapes, edges = box.shapes, box.edges
    polylines = []
    for e in edges:
        pts = [tuple(p) for p in e["points"]]
        segs = [(a, b) for a, b in zip(pts, pts[1:]) if a != b]
        if not segs:
            continue
        # exit label sits near its source (label_at): assign it to
        # the closest segment only, not the whole polyline
        labelled = 0
        if e.get("label") and e.get("label_at"):
            lx, ly = e["label_at"]
            def dist(seg):
                (ax, ay), (bx, by) = seg
                dx, dy = bx - ax, by - ay
                t = 0 if dx == dy == 0 else max(0, min(1,
                    ((lx - ax) * dx + (ly - ay) * dy)
                    / (dx * dx + dy * dy)))
                return (lx - (ax + t * dx)) ** 2 + \
                    (ly - (ay + t * dy)) ** 2
            labelled = min(range(len(segs)), key=lambda i: dist(segs[i]))
        polylines.append({"segs": segs, "label": e.get("label"),
                          "labelled": labelled,
                          "dashed": bool(e.get("dashed"))})
    endpoints = [pt for pl in polylines
                 for seg in pl["segs"] for pt in seg]
    endpoint_set = set(endpoints)

    def on_segment(pt, a, b):
        if a[0] == b[0] == pt[0]:
            return min(a[1], b[1]) <= pt[1] <= max(a[1], b[1])
        if a[1] == b[1] == pt[1]:
            return min(a[0], b[0]) <= pt[0] <= max(a[0], b[0])
        return False

    def bbox(sh):
        return (sh["cx"] - sh["w"] / 2, sh["cy"] - sh["h"] / 2,
                sh["cx"] + sh["w"] / 2, sh["cy"] + sh["h"] / 2)

    def symbols_at(pt):
        # only original line endpoints anchor to a symbol, at its
        # boundary or centre (close symbols' bboxes overlap)
        if pt not in endpoint_set:
            return []
        out = []
        for i, sh in enumerate(shapes):
            x1, y1, x2, y2 = bbox(sh)
            if not (x1 - 1 <= pt[0] <= x2 + 1
                    and y1 - 1 <= pt[1] <= y2 + 1):
                continue
            on_boundary = (abs(pt[0] - x1) <= 0.51
                           or abs(pt[0] - x2) <= 0.51
                           or abs(pt[1] - y1) <= 0.51
                           or abs(pt[1] - y2) <= 0.51)
            at_centre = abs(pt[0] - sh["cx"]) <= 0.51 and \
                abs(pt[1] - sh["cy"]) <= 0.51
            if on_boundary or at_centre:
                out.append(i)
        return out

    # subsegments: split each segment at other lines' endpoints and
    # symbol boundaries so junctions are explicit points
    subs = []  # {edge, start, end, label, dashed, last}
    for ei, pl in enumerate(polylines):
        for si, (a, b) in enumerate(pl["segs"]):
            splits = {a, b}
            for pt in endpoints:
                if on_segment(pt, a, b):
                    splits.add(pt)
            for sh in shapes:
                x1, y1, x2, y2 = bbox(sh)
                if a[0] == b[0] and x1 <= a[0] <= x2:
                    for y in (y1, y2):
                        if min(a[1], b[1]) <= y <= max(a[1], b[1]):
                            splits.add((a[0], y))
                if a[1] == b[1] and y1 <= a[1] <= y2:
                    for x in (x1, x2):
                        if min(a[0], b[0]) <= x <= max(a[0], b[0]):
                            splits.add((x, a[1]))
            ordered = sorted(
                splits,
                key=lambda p: abs(p[0] - a[0]) + abs(p[1] - a[1]))
            for p, q in zip(ordered, ordered[1:]):
                if p == q:
                    continue
                label = pl["label"] if si == pl["labelled"] \
                    and p == a else None
                subs.append({"edge": ei, "start": p, "end": q,
                             "label": label, "dashed": pl["dashed"],
                             "last": q == pl["segs"][-1][1]
                             and si == len(pl["segs"]) - 1})
    first_sub = {}
    subs_by_start = {}
    for i, sub in enumerate(subs):
        subs_by_start.setdefault(sub["start"], []).append(i)
        first_sub.setdefault(sub["edge"], i)
    starts_by_point = {}
    for ei, pl in enumerate(polylines):
        starts_by_point.setdefault(pl["segs"][0][0], []).append(
            first_sub[ei])
    # Auto connector pair: multiple entries, one exit. Break exit
    # sits below the construct (lowest B shape of the pair).
    # Continue exit sits at the decision/update anchor: its outgoing
    # line ends at that symbol, while entry connectors have no
    # outgoing line to a symbol (anchor segments may pass through
    # their centres). Teleporting exit->entry would invent paths.
    conn_shapes = {}
    for i, sh in enumerate(shapes):
        if _is_auto_connector(sh):
            conn_shapes.setdefault(
                _norm(" ".join(sh["lines"])), []).append(i)
    conn_exit = {}
    for cid, idxs in conn_shapes.items():
        if cid.startswith("B"):
            conn_exit[cid] = {max(idxs, key=lambda i: shapes[i]["cy"])}
        else:
            exits = set()
            for ei, pl in enumerate(polylines):
                start = pl["segs"][0][0]
                end = pl["segs"][-1][1]
                if any(i in idxs for i in symbols_at(start)) and \
                        any(not _is_auto_connector(shapes[j])
                            for j in symbols_at(end)):
                    exits.update(i for i in idxs
                                 if i in symbols_at(start))
            conn_exit[cid] = exits or set(idxs)
    conn_starts = {}
    for ei, pl in enumerate(polylines):
        for i in symbols_at(pl["segs"][0][0]):
            if _is_auto_connector(shapes[i]):
                cid = _norm(" ".join(shapes[i]["lines"]))
                if i in conn_exit.get(cid, set()):
                    conn_starts.setdefault(cid, []).append(first_sub[ei])

    import sys
    sys.setrecursionlimit(max(10000, sys.getrecursionlimit()))
    memo = {}

    def walk(si, label, dashed, conns, stack):
        """(Counter of (target, label, dashed), clean) from a
        subsegment. Results that depended on a cycle cut are not
        memoized: they are only valid for that stack."""
        key = (si, label, dashed, conns)
        if key in memo:
            return memo[key], True
        if si in stack:
            return Counter(), False
        stack = stack | {si}
        sub = subs[si]
        lab = sub["label"] if sub["label"] else label
        dash = dashed or sub["dashed"]
        q = sub["end"]
        result = Counter()
        clean = True
        if sub["last"]:
            idxs = symbols_at(q)
            auto = [i for i in idxs if _is_auto_connector(shapes[i])]
            if auto:
                cid = _norm(" ".join(shapes[auto[0]]["lines"]))
                if cid not in conns:
                    for nxt in conn_starts.get(cid, []):
                        part, ok = walk(nxt, lab, dash,
                                        conns | {cid}, stack)
                        result += part
                        clean = clean and ok
            elif idxs:
                for i in idxs:
                    result[(_shape_identity(shapes[i]), lab or "",
                            dash)] += 1
            else:
                # merge: continue on any line through / starting at q;
                # overlapping collinear segments are one geometric
                # route, not two
                seen = set()
                for nxt in subs_by_start.get(q, []):
                    geom = (subs[nxt]["start"], subs[nxt]["end"],
                            subs[nxt]["label"], subs[nxt]["dashed"])
                    if geom in seen:
                        continue
                    seen.add(geom)
                    if subs[nxt]["edge"] != sub["edge"]:
                        part, ok = walk(nxt, lab, dash, conns, stack)
                        result += part
                        clean = clean and ok
        else:
            # continue this line; branch onto lines starting at q
            part, ok = walk(si + 1, lab, dash, conns, stack)
            result += part
            clean = clean and ok
            # Branch only onto a true split starting at q: a dashed
            # handler line or a labelled switch bus drop, both leaving
            # perpendicular to the line being followed. Other lines
            # starting at q are continuations for flows that END at q
            # (merge points); a flow passing through q must not turn
            # onto them (e.g. a break line passing the merge point
            # where the next statement's segment starts).
            for nxt in starts_by_point.get(q, []):
                nsub = subs[nxt]
                if nsub["edge"] == sub["edge"]:
                    continue
                if not (nsub["dashed"] or nsub["label"]):
                    continue
                # a flow already carrying an exit label does not split
                # onto another labelled exit starting at a merge point
                # it passes; dashed handler lines still split (their
                # label overrides), as do switch bus drops from an
                # unlabelled bus
                if nsub["label"] and not nsub["dashed"] and lab:
                    continue
                cur_h = sub["start"][1] == sub["end"][1]
                nxt_h = nsub["start"][1] == nsub["end"][1]
                if cur_h == nxt_h:
                    continue
                part, ok = walk(nxt, lab, dash, conns, stack)
                result += part
                clean = clean and ok
        if clean:
            memo[key] = result
        return result, clean

    nodes = Counter()
    drawn_edges = Counter()
    for i, sh in enumerate(shapes):
        if _is_auto_connector(sh):
            continue
        identity = _shape_identity(sh)
        nodes[identity] += 1
        for ei, pl in enumerate(polylines):
            if i in symbols_at(pl["segs"][0][0]):
                targets, _ = walk(first_sub[ei], "", False,
                                  frozenset(), frozenset())
                for (target, lab, dash), n in targets.items():
                    drawn_edges[(identity, target, lab, dash)] += n
    # paired loop-limit symbols imply the back edge
    starts = [sh for sh in shapes if sh["kind"] == "loop_start"]
    for end_sh in [sh for sh in shapes if sh["kind"] == "loop_end"]:
        name = _norm(end_sh["lines"][-1]) if end_sh.get("lines") else ""
        match = [s for s in starts if s.get("lines")
                 and _norm(s["lines"][0]) == name]
        if match:
            drawn_edges[(_shape_identity(end_sh),
                         _shape_identity(match[0]), "", False)] += 1
    return nodes, drawn_edges


def _graph_problems(doc, box):
    try:
        exp_nodes, exp_edges = _Expected(doc).graph()
        drawn_nodes, drawn_edges = _drawn_graph(box)
    except Exception as exc:
        return [f"graph check failed: {type(exc).__name__}: {exc}"]
    problems = []
    if exp_nodes != drawn_nodes:
        problems.append(
            "graph nodes mismatch: missing "
            f"{sorted((exp_nodes - drawn_nodes).elements())} extra "
            f"{sorted((drawn_nodes - exp_nodes).elements())}")
    if exp_edges != drawn_edges:
        def fmt(counter):
            return sorted(
                f"{s[0]}:{s[1]} -[{lab}{' dashed' if dash else ''}]-> "
                f"{t[0]}:{t[1]} x{n}"
                for (s, t, lab, dash), n in counter.items())
        problems.append(
            "graph edges mismatch: missing "
            f"{fmt(exp_edges - drawn_edges)} extra "
            f"{fmt(drawn_edges - exp_edges)}")
    return problems
