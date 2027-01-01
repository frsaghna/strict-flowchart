#!/usr/bin/env python3
"""strict-flowchart: programming flowchart following ISO 5807:1985
symbols and conventions (not a certification).

Input is a structured JSON IR (see references/standard.md). This script
validates, lays out with reserved routing channels, verifies the drawn
chart (no crossing lines; drawn paths match the input JSON) before
writing any file, and renders SVG/PDF/draw.io. Python standard library
only.
"""
import argparse
import copy
import json
import sys
import textwrap
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

try:
    from .verify import verify as _verify_chart
except ImportError:  # run as a plain script / top-level module
    sys.path.insert(0, str(Path(__file__).parent))
    from verify import verify as _verify_chart

GAP = 30          # vertical gap between stacked blocks (arrow length)
CHANNEL = 56      # reserved routing channel width
FONT = "Times New Roman, Times, serif"
LABELS = {
    "id": {"start": "Mulai", "end": "Selesai", "yes": "Ya", "no": "Tidak",
           "default": "Lainnya", "exception": "exception"},
    "en": {"start": "Start", "end": "End", "yes": "Yes", "no": "No",
           "default": "Default", "exception": "exception"},
}
LEAF_KINDS = {"process", "io", "predefined", "preparation",
              "terminator", "connector"}
BLOCK_TYPES = LEAF_KINDS | {"if", "while", "do_while", "for",
                            "parallel", "switch", "try", "break",
                            "continue", "return", "raise", "ellipsis"}


# ---------------------------------------------------------------- layout box
@dataclass
class Box:
    """A laid-out block. Entry point is (0, 0), exit is (0, height).
    left/right are extents relative to the spine (x=0)."""
    left: float = 0
    right: float = 0
    height: float = 0
    shapes: list = field(default_factory=list)   # {kind,cx,cy,w,h,lines}
    edges: list = field(default_factory=list)    # {points:[(x,y)],label,label_at}
    dots: list = field(default_factory=list)     # merge junctions (x,y)
    anchors: dict = field(default_factory=dict)  # jump target id -> (x, y)
    jumps: set = field(default_factory=set)      # jump targets used inside
    anchor_lanes: dict = field(default_factory=dict)  # target -> lane x
    connector_reasons: list = field(default_factory=list)
    deferred_breaks: set = field(default_factory=set)
    exit_point: tuple = None  # normal-exit lane end (loop-else side col)

    def shifted(self, dx, dy):
        b = copy.deepcopy(self)
        for s in b.shapes:
            s["cx"] += dx; s["cy"] += dy
        for e in b.edges:
            e["points"] = [(x + dx, y + dy) for x, y in e["points"]]
            if e.get("label_at"):
                e["label_at"] = (e["label_at"][0] + dx, e["label_at"][1] + dy)
            if e.get("mid_arrows"):
                e["mid_arrows"] = [(x + dx, y + dy, d)
                                   for x, y, d in e["mid_arrows"]]
        b.dots = [(x + dx, y + dy) for x, y in b.dots]
        b.anchors = {k: (x + dx, y + dy) for k, (x, y) in b.anchors.items()}
        b.anchor_lanes = {k: x + dx for k, x in b.anchor_lanes.items()}
        if b.exit_point:
            b.exit_point = (b.exit_point[0] + dx, b.exit_point[1] + dy)
        b.left -= dx; b.right += dx  # extents stay relative to original spine
        return b

    def absorb(self, other):
        self.shapes += other.shapes
        self.edges += other.edges
        self.dots += other.dots
        self.anchors.update(other.anchors)
        self.anchor_lanes.update(other.anchor_lanes)
        self.jumps |= other.jumps
        self.deferred_breaks |= other.deferred_breaks
        if other.exit_point:
            self.exit_point = other.exit_point
        self.left = max(self.left, other.left)
        self.right = max(self.right, other.right)
        # extents from actual geometry: nested lanes must reserve space
        # in parent columns (jump placeholders excluded; they resolve
        # to a lane owned by an ancestor)
        for sh in other.shapes:
            self.left = max(self.left, -(sh["cx"] - sh["w"] / 2))
            self.right = max(self.right, sh["cx"] + sh["w"] / 2)
        for e in other.edges:
            if e.get("target"):
                continue
            for x, _ in e["points"]:
                self.left = max(self.left, -x)
                self.right = max(self.right, x)


def wrap(label, chars):
    return textwrap.wrap(label, chars) or [label]


def leaf(kind, label, blk=None):
    # Uniform width per symbol kind; long text wraps and grows height only.
    widths = {"connector": 46, "terminator": 180, "decision": 280,
              "loop_start": 260, "loop_end": 260}
    w = widths.get(kind, 240)
    chars = {"decision": 24, "terminator": 22, "connector": 4,
             "io": 22, "predefined": 24, "preparation": 24}.get(kind, 28)
    lines = label if isinstance(label, list) else wrap(label, chars)
    if kind == "connector":
        h = 46
    elif kind == "decision":
        h = 104 + (len(lines) - 1) * 24
    elif kind in ("loop_start", "loop_end"):
        h = 64 + (len(lines) - 1) * 20
    elif kind == "terminator":
        h = 46 + (len(lines) - 1) * 20
    else:
        h = 54 + (len(lines) - 1) * 20
    shape = {"kind": kind, "cx": 0, "cy": h / 2, "w": w, "h": h,
             "lines": lines}
    if blk:
        # ISO 10.1.4 identifier above-left, 10.1.5 descriptor above-right
        shape["id"] = blk.get("id")
        shape["descriptor"] = blk.get("descriptor")
        if blk.get("annotation"):
            shape["annotation"] = wrap(str(blk["annotation"]), 24)
    box = Box(left=w / 2, right=w / 2, height=h, shapes=[shape])
    if shape.get("annotation"):
        box.right += 210  # bracket + text to the right (ISO 9.4.3)
    return box


def edge(points, label=None, label_at=None, arrow=True, anchor="start",
         dashed=False, target=None):
    return {"points": points, "label": label, "label_at": label_at,
            "arrow": arrow, "anchor": anchor, "dashed": dashed,
            "target": target}


def _switch_columns(blk):
    cases = list(blk.get("cases", []))
    if blk.get("default") is not None:
        cases.append({"label": "default", "body": blk["default"]})
    columns = []
    for i, case in enumerate(cases):
        body = list(case.get("body", []))
        j = i
        while cases[j].get("fallthrough") and j + 1 < len(cases):
            j += 1
            body = body + list(cases[j].get("body", []))
        columns.append(body)
    return columns


def _may_jump(blocks):
    """break/continue that leaves the enclosing construct (not nested
    loop/switch jumps)."""
    for blk in blocks:
        t = blk.get("type")
        if t in ("break", "continue"):
            return True
        if t == "if":
            if _may_jump(blk.get("then", [])) or \
                    _may_jump(blk.get("else", [])):
                return True
        elif t == "try":
            if any(_may_jump(blk.get(k, []) or [])
                   for k in ("try", "catch", "finally")) or \
                    any(_may_jump(h.get("body", []))
                        for h in blk.get("handlers", [])) or \
                    (not _terminal(blk.get("try", []))
                     and _may_jump(blk.get("else", []) or [])):
                return True
        elif t == "parallel":
            if any(_may_jump(b) for b in blk.get("branches", [])):
                return True
        elif t in ("while", "for"):
            # jump in a nested loop's else targets the outer loop;
            # constant-true loops never exhaust, else is unreachable
            if not _constant_true(blk.get("condition", "")) and \
                    _may_jump(blk.get("else", [])):
                return True
        elif t == "switch":
            # continue inside a switch still targets the outer loop
            if any(_may_jump(c.get("body", []))
                   for c in blk.get("cases", [])):
                return True
        if not _fallthrough(blk):
            break
    return False


def _fallthrough(blk):
    """True when flow can reach the point after this block."""
    t = blk.get("type")
    if t in ("break", "continue", "return", "raise", "terminator"):
        return False
    if t == "if":
        return (not _terminal(blk.get("then", []))
                or not blk.get("else")
                or not _terminal(blk["else"]))
    if t == "switch":
        # a case break reaches the code after the switch
        return (blk.get("default") is None
                or any(not _terminal(c) or _has_own_break(c)
                       for c in _switch_columns(blk)))
    if t == "try":
        # Normal completion only: a break/return in try, handler,
        # else or finally resumes its jump after finally, it does
        # not reach the statement after the try.
        handlers = blk.get("handlers") or \
            [{"body": blk.get("catch", [])}]
        normal = any(not _terminal(h.get("body", []))
                     for h in handlers)
        if blk.get("else"):
            normal = normal or (not _terminal(blk.get("try", []))
                                and not _terminal(blk["else"]))
        else:
            normal = normal or not _terminal(blk.get("try", []))
        if blk.get("finally"):
            return normal and not _terminal(blk["finally"])
        return normal
    if t in ("while", "for"):
        if _constant_true(blk.get("condition", "")):
            return _has_own_break(blk.get("body", []))
        if blk.get("else"):
            return (not _terminal(blk["else"])
                    or _has_own_break(blk.get("body", [])))
        return True
    return True  # leaves, do_while (No exit), parallel (bottom bar)


def _terminal(blocks, include_terminator=True):
    """True when flow never falls through past these blocks.

    Reachable-prefix aware: [return, process] is terminal even though
    the last block is not, because the process is unreachable.
    break/continue count: they leave the enclosing construct, so a
    branch ending in one never reaches its merge. But a switch/try
    whose paths end in break *does* reach the code after it, so for
    those constructs only return/raise/terminator paths count.
    """
    for i, blk in enumerate(blocks):
        if blk.get("type") == "terminator":
            if not include_terminator:
                continue
            if i == 0 and len(blocks) > 1:
                continue  # leading terminator flows onward
            return True
        if not _fallthrough(blk):
            return True
    return False


def _bottom_flow(blocks):
    """True when flow reaches the bottom point of this sequence box:
    normal fallthrough, or a try whose finally completes normally
    (finally bottom flow reaches the merge/next segment even when a
    jump is pending after it), nested inside if/switch/parallel."""
    for i, blk in enumerate(blocks):
        if blk.get("type") == "terminator":
            if i == 0 and len(blocks) > 1:
                continue
            return False
        if not _fallthrough(blk):
            return _block_bottom_flow(blk)
    return True


def _block_bottom_flow(blk):
    if _fallthrough(blk):
        return True
    t = blk.get("type")
    if t == "try":
        if blk.get("finally"):
            return _bottom_flow(blk["finally"])
        handlers = blk.get("handlers") or \
            [{"body": blk.get("catch", [])}]
        return _bottom_flow(blk.get("try", [])) or \
            any(_bottom_flow(h.get("body", [])) for h in handlers) or \
            bool(blk.get("else")) and _bottom_flow(blk["else"])
    if t == "if":
        return _bottom_flow(blk.get("then", [])) or \
            bool(blk.get("else")) and _bottom_flow(blk["else"])
    if t == "switch":
        return any(_bottom_flow(c) for c in _switch_columns(blk))
    if t == "parallel":
        return any(_bottom_flow(b) for b in blk.get("branches", []))
    if t in ("while", "for"):
        # body bottom flow loops back; only loop-else finally flow
        # reaches the point after the loop
        return bool(blk.get("else")) and _bottom_flow(blk["else"])
    return False


def _always_exits(blocks, include_terminator=True):
    """True when every path returns/raises/stops (break reaches after)."""
    for blk in blocks:
        if _always_exits_block(blk, include_terminator):
            return True
        if not _fallthrough(blk):
            return False
    return False


def _always_exits_block(blk, include_terminator=True):
    kinds = ("return", "raise")
    if include_terminator:
        kinds += ("terminator",)
    t = blk.get("type")
    if t in kinds:
        return True
    if t == "if" and blk.get("else"):
        return (_always_exits(blk["then"], include_terminator) and
                _always_exits(blk["else"], include_terminator))
    if t == "switch" and blk.get("default") is not None:
        return all(_always_exits(c, include_terminator)
                   for c in _switch_columns(blk))
    if t == "try":
        if blk.get("finally"):
            return _always_exits(blk["finally"], include_terminator)
        handlers = blk.get("handlers") or \
            [{"body": blk.get("catch", [])}]
        if not all(_always_exits(h.get("body", []), include_terminator)
                   for h in handlers):
            return False
        if _may_jump(blk.get("try", [])):
            return False
        if blk.get("else") and not _terminal(blk.get("try", [])):
            return _always_exits(blk["else"], include_terminator)
        return _always_exits(blk.get("try", []), include_terminator)
    return False


def _counter(cfg, key):
    # cfg is shallow-copied per construct; counters must be shared
    # mutable cells or sibling constructs reuse IDs and their jump
    # anchors overwrite each other
    cell = cfg.setdefault(key, [0])
    cell[0] += 1
    return cell[0]


def _next_id(cfg, prefix):
    return f"{prefix}{_counter(cfg, 'construct_count')}"


def _entry_arrow(blocks):
    """Loops draw their own entry arrow (junction -> diamond), so the
    connector into a loop is a plain flowline: one arrowhead total."""
    if not blocks:
        return True
    first = blocks[0]
    if first["type"] == "for" and first.get("init"):
        return True  # preparation symbol receives the arrowhead
    return first["type"] not in ("while", "do_while", "for",
                                 "ellipsis")


def sequence(blocks, cfg, ctx=()):
    out = Box()
    y = 0
    for i, blk in enumerate(blocks):
        if i and (_terminal(blocks[:i], include_terminator=False)
                  or _no_exit_loop(blocks[i - 1])
                  or (blocks[i - 1].get("type") == "terminator" and i > 1)):
            break  # unreachable statements are not drawn
        child = layout(blk, cfg, ctx)
        if i and (_bottom_flow(blocks[:i])
                  and not _no_exit_loop(blocks[i - 1])
                  or (i == 1 and blocks[0].get("type") == "terminator")):
            out.edges.append(edge([(0, y - GAP), (0, y)],
                                  arrow=_entry_arrow([blk])))
        out.absorb(child.shifted(0, y))
        y += child.height + GAP
    out.height = y - GAP if blocks else 0
    return out


def _jump_kind(blocks):
    """break/continue/return if branch ends in one, else None."""
    if blocks and blocks[-1].get("type") in ("break", "continue",
                                             "return", "raise"):
        return blocks[-1]["type"]
    return None


def _stagger(cfg):
    """Offset merge levels so merge lines from different constructs
    never share a horizontal level (opposite-flow overlap)."""
    return _counter(cfg, "merge_count") * 6


def layout_if(blk, cfg, ctx=()):
    dia = leaf("decision", blk["condition"])
    dh, dw = dia.height, dia.shapes[0]["w"]
    then_jump = _jump_kind(blk.get("then", []))
    else_jump = _jump_kind(blk.get("else", []))
    side = bool(then_jump) != bool(else_jump)
    then = sequence(blk.get("then", []),
                    dict(cfg, side_jump=True) if side and then_jump
                    else cfg, ctx)
    els = sequence(blk["else"],
                   dict(cfg, side_jump=True) if side and else_jump
                   else cfg, ctx) if blk.get("else") else None
    branch_y = dh + GAP
    out = Box()
    out.absorb(dia)
    # One branch jumps: it leaves from the diamond side (right for
    # break/return, left for continue); the other stays on the spine.
    if bool(then_jump) != bool(else_jump):
        jump_is_then = bool(then_jump)
        kind = then_jump or else_jump
        side = -1 if kind == "continue" else 1
        jump_box = then if jump_is_then else els
        jump_blocks = blk.get("then", []) if jump_is_then \
            else blk.get("else", [])
        spine_box = els if jump_is_then else then
        spine_blocks = blk.get("else", []) if jump_is_then \
            else blk.get("then", [])
        jump_label = cfg["yes"] if jump_is_then else cfg["no"]
        spine_label = cfg["no"] if jump_is_then else cfg["yes"]
        spine_h = spine_box.height if spine_box else 0
        merge_y = branch_y + max(spine_h, jump_box.height) + GAP + _stagger(cfg)
        if spine_box:
            out.absorb(spine_box.shifted(0, branch_y))
        out.edges.append(edge([(0, dh), (0, branch_y)], spine_label,
                              (-10, dh + GAP / 2 + 5), anchor="end",
                              arrow=_entry_arrow(spine_blocks)
                              if spine_box else False))
        if spine_box and _bottom_flow(spine_blocks):
            out.edges.append(edge([(0, branch_y + spine_h),
                                   (0, merge_y)], arrow=False))
        elif not spine_box:
            out.edges.append(edge([(0, branch_y), (0, merge_y)],
                                  arrow=False))
        extent = jump_box.left if side > 0 else jump_box.right
        jump_x = side * (max(dw / 2, spine_box.right if spine_box
                             and side > 0 else
                             spine_box.left if spine_box else 0)
                         + CHANNEL + extent)
        jump_y = dh / 2 if len(jump_blocks) == 1 and \
            kind in ("continue", "break") else branch_y
        out.absorb(jump_box.shifted(jump_x, jump_y))
        label_at = (side * (dw / 2 + 8), dh / 2 - 8)
        out.edges.append(edge(
            [(side * dw / 2, dh / 2), (jump_x, dh / 2),
             (jump_x, jump_y)], jump_label, label_at,
            anchor="start" if side > 0 else "end",
            arrow=_entry_arrow(jump_blocks)))
        if side > 0:
            out.right = max(out.right, jump_x + jump_box.right)
        else:
            out.left = max(out.left, -jump_x + jump_box.left)
        out.height = merge_y
        return out
    out.absorb(then.shifted(0, branch_y))
    out.edges.append(edge([(0, dh), (0, branch_y)], cfg["yes"],
                          (-10, dh + GAP / 2 + 5), anchor="end",
                          arrow=_entry_arrow(blk.get("then", []))))
    if els is None:
        chan = max(then.right, dw / 2) + CHANNEL
        merge_y = branch_y + then.height + GAP + _stagger(cfg)
        out.edges.append(edge([(dw / 2, dh / 2), (chan, dh / 2),
                               (chan, merge_y), (0, merge_y)],
                              cfg["no"], (dw / 2 + 8, dh / 2 - 8)))
        if _bottom_flow(blk.get("then", [])):
            out.edges.append(edge([(0, branch_y + then.height), (0, merge_y)],
                                  arrow=False))
        out.right = max(out.right, chan)
    else:
        else_x = max(then.right, dw / 2) + 64 + els.left
        out.absorb(els.shifted(else_x, branch_y))
        merge_y = branch_y + max(then.height, els.height) + GAP + _stagger(cfg)
        out.edges.append(edge([(dw / 2, dh / 2), (else_x, dh / 2),
                               (else_x, branch_y)],
                              cfg["no"], (dw / 2 + 8, dh / 2 - 8),
                              arrow=_entry_arrow(blk.get("else", []))))
        if _bottom_flow(blk.get("then", [])):
            out.edges.append(edge([(0, branch_y + then.height), (0, merge_y)],
                                  arrow=False))
        if _bottom_flow(blk.get("else", [])):
            out.edges.append(edge([(else_x, branch_y + els.height),
                                   (else_x, merge_y), (0, merge_y)]))
        out.right = max(out.right, else_x + els.right)
    out.height = merge_y
    return out



def _constant_true(condition):
    return str(condition).strip().strip("()").lower() in ("true", "1")


def _has_own_break(blocks):
    """Break that targets this loop, not a nested loop/switch."""
    for blk in blocks:
        t = blk.get("type")
        if t == "break":
            return True
        if t == "if":
            if _has_own_break(blk.get("then", [])) or \
                    _has_own_break(blk.get("else", [])):
                return True
        elif t == "try":
            if any(_has_own_break(blk.get(k, []))
                   for k in ("try", "catch", "finally")) or \
                    any(_has_own_break(h.get("body", []))
                        for h in blk.get("handlers", [])) or \
                    (not _terminal(blk.get("try", []))
                     and _has_own_break(blk.get("else", []) or [])):
                return True
        elif t == "parallel":
            if any(_has_own_break(b) for b in blk.get("branches", [])):
                return True
        elif t in ("while", "for"):
            # break in a nested loop's else targets this construct;
            # constant-true loops never exhaust, else is unreachable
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


def _is_connector(cfg, target):
    return (cfg.get("jump_style") == "connector"
            or target in cfg.get("connector_targets", ()))


def layout_constant_loop(blk, cfg, ctx=(), update=None):
    """while True / while 1: no diamond. Entry junction leads straight
    into the body; loop-back and continue share the left lane and join
    before the junction; break exits right and is the only way out.
    Connector pairs only in connector mode (see build())."""
    cid = _next_id(cfg, "loop")
    num = cid[4:]
    defer_break = cfg.get("defer_break", False)
    cont_connector = _is_connector(cfg, f"continue:{cid}")
    break_connector = _is_connector(cfg, f"break:{cid}")
    cfg = dict(cfg)
    cfg.pop("defer_break", None)
    body = sequence(blk.get("body", []), cfg, ctx + (("loop", cid),))
    junction_y = 18
    out = Box()
    if cont_connector and f"continue:{cid}" in body.jumps:
        conn = leaf("connector", "C" + num)
        conn_y = junction_y + 12
        body_y = conn_y + conn.height + GAP
        out.absorb(conn.shifted(0, conn_y))
        out.edges.append(edge([(0, 0), (0, conn_y)]))
        out.edges.append(edge([(0, conn_y + conn.height), (0, body_y)],
                              arrow=_entry_arrow(blk.get("body", []))))
    else:
        body_y = junction_y + GAP
        out.edges.append(edge([(0, 0), (0, body_y)],
                              arrow=_entry_arrow(blk.get("body", []))))
    out.absorb(body.shifted(0, body_y))
    body_end = body_y + body.height
    update_box = leaf("process", update) if update else None
    flow_end = body_end
    if update_box:
        update_y = body_end + GAP
        out.absorb(update_box.shifted(0, update_y))
        if _bottom_flow(blk.get("body", [])):
            out.edges.append(edge([(0, body_end), (0, update_y)]))
        flow_end = update_y + update_box.height
    back_y = flow_end + GAP
    left_chan = -(body.left + CHANNEL)
    right_chan = body.right + CHANNEL
    if update_box or _bottom_flow(blk.get("body", [])):
        join_x = -23 if (cont_connector and
                         f"continue:{cid}" in body.jumps) else 0
        out.edges.append(edge([(0, flow_end), (0, back_y),
                               (left_chan, back_y),
                               (left_chan, junction_y), (join_x, junction_y)]))
    out.left = max(out.left, -left_chan)
    out.right = max(out.right, right_chan)
    out.height = back_y
    out.anchors[f"continue:{cid}"] = (0, junction_y)
    out.anchor_lanes[f"continue:{cid}"] = left_chan
    if f"break:{cid}" in body.jumps:
        out.anchor_lanes[f"break:{cid}"] = right_chan
        if break_connector and not defer_break:
            bconn = leaf("connector", "B" + num)
            by = back_y + GAP
            out.absorb(bconn.shifted(0, by))
            out.height = by + bconn.height
            out.anchors[f"break:{cid}"] = (0, by + bconn.height / 2)
        elif defer_break:
            out.anchors[f"break:{cid}"] = (0, back_y)
            out.deferred_breaks.add(f"break:{cid}")
        else:
            out.anchors[f"break:{cid}"] = (0, back_y + 32)
            out.height = back_y + 32
    return out


def layout_while(blk, cfg, ctx=(), update=None):
    if _constant_true(blk.get("condition", "")):
        return layout_constant_loop(blk, cfg, ctx, update)
    cfg = dict(cfg)
    defer_break = cfg.pop("defer_break", False)
    cid = _next_id(cfg, "loop")
    dia = leaf("decision", blk["condition"], blk)
    dh, dw = dia.height, dia.shapes[0]["w"]
    body = sequence(blk.get("body", []), cfg, ctx + (("loop", cid),))
    break_t, cont_t = f"break:{cid}", f"continue:{cid}"
    cont_connector = _is_connector(cfg, cont_t)
    break_connector = _is_connector(cfg, break_t)
    # Preferred form: the loop-back line joins the incoming flowline above
    # the diamond, so exactly one arrow enters the decision symbol.
    dia_y = 96 if (cont_connector and cont_t in body.jumps
                   and not update) else GAP + 14
    dia_cy = dia_y + dh / 2
    junction_y = dia_y / 2
    body_y = dia_y + dh + GAP
    body_end = body_y + body.height
    update_box = leaf("process", update) if update else None
    update_gap = 76 if (update_box and cont_connector
                        and cont_t in body.jumps) else GAP
    update_y = body_end + update_gap
    flow_end = update_y + update_box.height if update_box else body_end
    back_y, merge_y = flow_end + GAP, flow_end + GAP + 32
    left_chan = -(max(body.left, dw / 2) + CHANNEL)
    break_lane = max(body.right, dw / 2) + CHANNEL
    right_chan = break_lane + (CHANNEL if break_t in body.jumps else 0)
    out = Box()
    out.absorb(dia.shifted(0, dia_y))
    out.absorb(body.shifted(0, body_y))
    if cont_connector and cont_t in body.jumps and not update:
        conn = leaf("connector", "C" + cid[4:])
        out.absorb(conn.shifted(0, junction_y - conn.height / 2))
        out.edges.append(edge([(0, 0), (0, junction_y - conn.height / 2)]))
        out.edges.append(edge([(0, junction_y + conn.height / 2),
                               (0, dia_y)]))
    else:
        out.edges.append(edge([(0, 0), (0, dia_y)]))
    out.edges.append(edge([(0, dia_y + dh), (0, body_y)], cfg["yes"],
                          (-10, dia_y + dh + GAP / 2 + 5), anchor="end",
                          arrow=_entry_arrow(blk.get("body", []))))
    if update_box:
        out.absorb(update_box.shifted(0, update_y))
        if cont_connector and cont_t in body.jumps:
            conn = leaf("connector", "C" + cid[4:])
            cy = body_end + update_gap / 2
            out.absorb(conn.shifted(0, cy - conn.height / 2))
            if _bottom_flow(blk.get("body", [])):
                out.edges.append(edge([(0, body_end),
                                       (0, cy - conn.height / 2)]))
            out.edges.append(edge([(0, cy + conn.height / 2),
                                   (0, update_y)]))
        elif _bottom_flow(blk.get("body", [])):
            out.edges.append(edge([(0, body_end), (0, update_y)]))
        elif cont_t in body.jumps:
            out.edges.append(edge(
                [(0, body_end + update_gap / 2), (0, update_y)]))
    if update_box or _bottom_flow(blk.get("body", [])):
        join_x = -23 if (cont_connector and cont_t in body.jumps
                         and not update_box) else 0
        out.edges.append(edge([(0, flow_end), (0, back_y),
                               (left_chan, back_y),
                               (left_chan, junction_y), (join_x, junction_y)]))
    if defer_break and _has_own_break(blk.get("body", [])):
        out.edges.append(edge([(dw / 2, dia_cy), (right_chan, dia_cy),
                               (right_chan, merge_y)],
                              cfg["no"], (dw / 2 + 8, dia_cy - 8),
                              arrow=False))
        out.exit_point = (right_chan, merge_y)
    else:
        out.edges.append(edge([(dw / 2, dia_cy), (right_chan, dia_cy),
                               (right_chan, merge_y), (0, merge_y)],
                              cfg["no"], (dw / 2 + 8, dia_cy - 8)))
    out.left = max(out.left, -left_chan)
    out.right = max(out.right, right_chan)
    out.height = merge_y
    out.anchors[cont_t] = (0, body_end + update_gap / 2) if update_box \
        else (0, junction_y)
    # continue with an update step travels down to the update, opposite
    # the loop-back travelling up: it gets its own inner lane
    out.anchor_lanes[cont_t] = left_chan + CHANNEL / 2 if update_box \
        else left_chan
    if break_t in body.jumps:
        out.anchors[break_t] = (0, merge_y)
        out.anchor_lanes[break_t] = break_lane
        if defer_break and _has_own_break(blk.get("body", [])):
            out.deferred_breaks.add(break_t)
    if break_t in body.jumps and not defer_break:
        if break_connector:
            conn = leaf("connector", "B" + cid[4:])
            cy = merge_y + GAP + conn.height / 2
            out.absorb(conn.shifted(0, cy - conn.height / 2))
            out.edges.append(edge([(0, merge_y),
                                   (0, cy - conn.height / 2)]))
            out.height = cy + conn.height / 2
            out.anchors[break_t] = (0, cy)
        else:
            out.edges.append(edge([(0, merge_y), (0, merge_y + 28)],
                                  arrow=False))
            out.anchors[break_t] = (0, merge_y + 28)
            out.height = merge_y + 28
    return out


def layout_do_while(blk, cfg, ctx=()):
    cid = _next_id(cfg, "loop")
    body = sequence(blk.get("body", []), cfg, ctx + (("loop", cid),))
    break_t, cont_t = f"break:{cid}", f"continue:{cid}"
    cont_connector = _is_connector(cfg, cont_t)
    break_connector = _is_connector(cfg, break_t)
    dia = leaf("decision", blk["condition"], blk)
    dh, dw = dia.height, dia.shapes[0]["w"]
    body_y = GAP
    dia_y = body_y + body.height + GAP
    if cont_connector and cont_t in body.jumps:
        dia_y += 52
    dia_cy = dia_y + dh / 2
    junction_y = dia_y - 22
    left_chan = -(max(body.left, dw / 2) + CHANNEL)
    out = Box()
    out.absorb(body.shifted(0, body_y))
    out.absorb(dia.shifted(0, dia_y))
    out.edges.append(edge([(0, 0), (0, body_y)],
                          arrow=_entry_arrow(blk.get("body", []))))
    if cont_connector and cont_t in body.jumps:
        conn = leaf("connector", "C" + cid[4:])
        out.absorb(conn.shifted(0, junction_y - conn.height / 2))
        if _bottom_flow(blk.get("body", [])):
            out.edges.append(edge([(0, body_y + body.height),
                                   (0, junction_y - conn.height / 2)]))
        out.edges.append(edge([(0, junction_y + conn.height / 2),
                               (0, dia_y)]))
    else:
        if _bottom_flow(blk.get("body", [])):
            out.edges.append(edge([(0, body_y + body.height),
                                   (0, junction_y)], arrow=False))
        out.edges.append(edge([(0, junction_y), (0, dia_y)]))
    out.edges.append(edge([(-dw / 2, dia_cy), (left_chan, dia_cy),
                           (left_chan, GAP / 2), (0, GAP / 2)],
                          cfg["yes"], (-dw / 2 - 8, dia_cy - 8)))
    exit_y = dia_y + dh + GAP
    out.edges.append(edge([(0, dia_y + dh), (0, exit_y)],
                          cfg["no"], (-10, dia_y + dh + GAP / 2 + 5),
                          anchor="end"))
    out.left = max(out.left, -left_chan)
    out.height = exit_y
    out.anchors[cont_t] = (0, junction_y)
    out.anchor_lanes[cont_t] = left_chan + CHANNEL / 2
    out.anchor_lanes[break_t] = max(body.right, dw / 2) + CHANNEL
    if break_t in body.jumps:
        if break_connector:
            conn = leaf("connector", "B" + cid[4:])
            cy = exit_y + GAP + conn.height / 2
            out.absorb(conn.shifted(0, cy - conn.height / 2))
            out.edges.append(edge([(0, exit_y),
                                   (0, cy - conn.height / 2)]))
            out.height = cy + conn.height / 2
            out.anchors[break_t] = (0, cy)
        else:
            out.edges.append(edge([(0, exit_y), (0, exit_y + 28)],
                                  arrow=False))
            out.anchors[break_t] = (0, exit_y + 28)
            out.height = exit_y + 28
    return out


def layout_jump(blk, cfg, ctx):
    kind = blk["type"]  # break | continue
    target = None
    for ckind, cid in reversed(ctx):
        if kind == "continue" and ckind != "loop":
            continue
        target = f"{kind}:{cid}"
        break
    if target is None:
        raise ValueError(f"{kind} outside a loop"
                         + ("" if kind == "continue" else "/switch"))
    if _is_connector(cfg, target):
        prefix = "B" if kind == "break" else "C"
        num = target.split(":")[1].replace("loop", "").replace("switch", "")
        box = leaf("connector", prefix + num, blk)
        box.jumps.add(target)
        return box
    # Line by default: leave downward, then to the target's lane
    # (left for continue, right for break); resolver joins the lane.
    box = Box()
    chan = 260 if kind == "break" else -260
    if cfg.get("side_jump"):
        box.height = 0
        box.edges.append(edge([(0, 0), (chan, 0)], target=target))
    else:
        box.height = 18
        box.edges.append(edge([(0, 0), (0, 18), (chan, 18)],
                              target=target))
    box.jumps.add(target)
    return box


def layout_switch(blk, cfg, ctx=()):
    """ISO 10.3.1 multiple exits: one line from the decision branching
    into a bus, each exit labelled with its condition value."""
    cid = _next_id(cfg, "switch")
    cases = list(blk.get("cases", []))
    if blk.get("default") is not None:
        cases.append({"label": cfg["default"], "body": blk["default"]})
    # fallthrough: the falling case also executes the next case body
    columns_raw = []
    for i, case in enumerate(cases):
        body = list(case.get("body", []))
        note = None
        j = i
        while cases[j].get("fallthrough") and j + 1 < len(cases):
            j += 1
            body = body + list(cases[j].get("body", []))
            note = "fallthrough"
        columns_raw.append((case["label"], body, note))
    columns = [sequence(body, cfg, ctx + (("switch", cid),))
               for _, body, _ in columns_raw]
    dia = leaf("decision", blk["expression"], blk)
    dh = dia.height
    bus_y = dh + GAP
    col_y = bus_y + GAP
    merge_y = col_y + max(c.height for c in columns) + GAP + _stagger(cfg)
    gap = 64
    widths = [c.left + c.right for c in columns]
    total = sum(widths) + gap * (len(columns) - 1)
    out = Box()
    out.absorb(dia)
    spines = []
    x = -total / 2
    for (label, body, note), col, w in zip(columns_raw, columns, widths):
        spine = x + col.left
        spines.append(spine)
        out.absorb(col.shifted(spine, col_y))
        out.edges.append(edge([(spine, bus_y), (spine, col_y)],
                              label, (spine + 8, bus_y + 18),
                              arrow=_entry_arrow(body)))
        if _bottom_flow(body):
            out.edges.append(edge([(spine, col_y + col.height),
                                   (spine, merge_y), (0, merge_y)]))
        x += w + gap
    out.edges.append(edge([(0, dh), (0, bus_y)], arrow=False))
    # bus in two halves from the spine: one through-segment would
    # cross the diamond's drop line
    if spines[0] < 0:
        out.edges.append(edge([(0, bus_y), (spines[0], bus_y)],
                              arrow=False))
    if spines[-1] > 0:
        out.edges.append(edge([(0, bus_y), (spines[-1], bus_y)],
                              arrow=False))
    out.left = max(out.left, total / 2)
    out.right = max(out.right, total / 2)
    out.height = merge_y
    break_t = f"break:{cid}"
    out.anchor_lanes[break_t] = total / 2 + CHANNEL
    if break_t in out.jumps:
        if _is_connector(cfg, break_t):
            conn = leaf("connector", "B" + cid[6:])
            cy = merge_y + GAP + conn.height / 2
            out.absorb(conn.shifted(0, cy - conn.height / 2))
            out.edges.append(edge([(0, merge_y),
                                   (0, cy - conn.height / 2)]))
            out.height = cy + conn.height / 2
            out.anchors[break_t] = (0, cy)
        else:
            out.edges.append(edge([(0, merge_y), (0, merge_y + 28)],
                                  arrow=False))
            out.anchors[break_t] = (0, merge_y + 28)
            out.height = merge_y + 28
    return out


def layout_try(blk, cfg, ctx=()):
    """Each except handler is its own exclusive column; try/else runs
    on the spine after the try body; finally after the merge."""
    handlers = blk.get("handlers")
    if handlers is None:  # legacy catch/exception form
        handlers = [{"label": blk.get("exception") or cfg["exception"],
                     "body": blk.get("catch", [])}]
    try_box = sequence(blk.get("try", []), cfg, ctx)
    # try/else never runs when the try body ends in return/break/etc
    else_box = sequence(blk["else"], cfg, ctx) \
        if blk.get("else") and not _terminal(blk.get("try", [])) else None
    handler_boxes = [sequence(h.get("body", []), cfg, ctx)
                     for h in handlers]
    body_y = GAP
    spine_h = try_box.height + (GAP + else_box.height if else_box else 0)
    merge_y = body_y + max([spine_h] +
                           [h.height for h in handler_boxes]) + GAP \
        + _stagger(cfg)
    out = Box()
    out.absorb(try_box.shifted(0, body_y))
    out.edges.append(edge([(0, 0), (0, body_y)],
                          arrow=_entry_arrow(blk.get("try", []))))
    if else_box:
        else_y = body_y + try_box.height + GAP
        if not _terminal(blk.get("try", [])):
            out.edges.append(edge([(0, body_y + try_box.height),
                                   (0, else_y)],
                                  arrow=_entry_arrow(blk["else"])))
        out.absorb(else_box.shifted(0, else_y))
        if _bottom_flow(blk["else"]):
            out.edges.append(edge([(0, else_y + else_box.height),
                                   (0, merge_y)], arrow=False))
    elif _bottom_flow(blk.get("try", [])):
        out.edges.append(edge([(0, body_y + try_box.height),
                               (0, merge_y)], arrow=False))
    # handler columns sit beyond the else block's extents too: the
    # else runs on the spine below the try body, and a handler's
    # merge line must not pass through it
    x = max(try_box.right, else_box.right if else_box else 0)
    for h, hbox in zip(handlers, handler_boxes):
        hx = x + 64 + hbox.left
        out.absorb(hbox.shifted(hx, body_y))
        out.edges.append(edge([(0, GAP / 2), (hx, GAP / 2),
                               (hx, body_y)],
                              h.get("label") or cfg["exception"],
                              (hx + 8, GAP / 2 - 8), dashed=True,
                              arrow=_entry_arrow(h.get("body", []))))
        if _bottom_flow(h.get("body", [])):
            out.edges.append(edge([(hx, body_y + hbox.height),
                                   (hx, merge_y), (0, merge_y)]))
        x = hx + hbox.right
    out.right = max(out.right, x)
    out.height = merge_y
    if blk.get("finally"):
        fin = sequence(blk["finally"], cfg, ctx)
        out.edges.append(edge([(0, merge_y), (0, merge_y + GAP)],
                              arrow=_entry_arrow(blk["finally"])))
        out.absorb(fin.shifted(0, merge_y + GAP))
        out.height = merge_y + GAP + fin.height
    return out


def layout_loop_else(blk, cfg, ctx):
    """for/while else: runs only when items/condition are exhausted,
    never after break. Break lands below the else body."""
    loop_blk = {k: v for k, v in blk.items() if k != "else"}
    loop = layout(loop_blk, dict(cfg, defer_break=True), ctx)
    els = sequence(blk["else"], cfg, ctx)
    out = Box()
    out.absorb(loop)
    if loop.deferred_breaks and loop.exit_point:
        # Else in a side column on the exit path; break lane inside it
        # bypasses the else block and joins below it.
        exit_x, exit_y = loop.exit_point
        else_x = exit_x + els.left + CHANNEL
        else_y = exit_y + GAP
        out.absorb(els.shifted(else_x, else_y))
        out.edges.append(edge([(exit_x, exit_y), (else_x, exit_y),
                               (else_x, else_y)],
                              arrow=_entry_arrow(blk["else"])))
        merge_y = else_y + els.height + GAP
        if _bottom_flow(blk["else"]):
            out.edges.append(edge([(else_x, else_y + els.height),
                                   (else_x, merge_y), (0, merge_y)]))
        out.height = merge_y
        out.right = max(out.right, else_x + els.right)
        for target in sorted(loop.deferred_breaks):
            out.deferred_breaks.discard(target)
            num = target.split(":")[1][4:]
            if _is_connector(cfg, target):
                conn = leaf("connector", "B" + num)
                by = merge_y + GAP
                out.absorb(conn.shifted(0, by))
                out.edges.append(edge([(0, merge_y), (0, by)]))
                out.height = by + conn.height
                out.anchors[target] = (0, by + conn.height / 2)
            else:
                out.anchors[target] = (0, merge_y)
        return out
    else_y = loop.height + GAP
    out.edges.append(edge([(0, loop.height), (0, else_y)],
                          arrow=_entry_arrow(blk["else"])))
    out.absorb(els.shifted(0, else_y))
    out.height = else_y + els.height
    break_targets = sorted(loop.deferred_breaks)
    out.deferred_breaks -= set(break_targets)
    for target in break_targets:
        num = target.split(":")[1][4:]
        if _is_connector(cfg, target):
            conn = leaf("connector", "B" + num)
            by = out.height + GAP
            out.absorb(conn.shifted(0, by))
            if _bottom_flow(blk["else"]):
                out.edges.append(edge([(0, out.height), (0, by)]))
            out.height = by + conn.height
            out.anchors[target] = (0, by + conn.height / 2)
        else:
            if _bottom_flow(blk["else"]):
                out.edges.append(edge([(0, out.height),
                                       (0, out.height + 28)],
                                      arrow=False))
            out.anchors[target] = (0, out.height + 28)
            out.height += 28
    return out


def layout(blk, cfg, ctx=()):
    t = blk["type"]
    if t in LEAF_KINDS:
        return leaf(t, blk["label"], blk)
    if t == "ellipsis":
        box = leaf("ellipsis", "...", blk)
        box.shapes[0].update(w=60, h=30, cy=15)
        box.left = box.right = 30
        box.height = 30
        return box
    if t == "return":
        return leaf("terminator", blk.get("label") or "Return", blk)
    if t == "raise":
        return leaf("terminator", blk.get("label") or "Raise", blk)
    if t in ("break", "continue"):
        return layout_jump(blk, cfg, ctx)
    if t == "if":
        return layout_if(blk, cfg, ctx)
    if t == "switch":
        return layout_switch(blk, cfg, ctx)
    if t == "try":
        return layout_try(blk, cfg, ctx)
    if t in ("while", "for") and blk.get("else"):
        return layout_loop_else(blk, cfg, ctx)
    if t == "while":
        return (layout_loop_limit(blk, cfg, ctx)
                if cfg.get("loop_style") == "loop_limit"
                else layout_while(blk, cfg, ctx))
    if t == "do_while":
        return (layout_loop_limit(blk, cfg, ctx)
                if cfg.get("loop_style") == "loop_limit"
                else layout_do_while(blk, cfg, ctx))
    if t == "for":
        variable = blk.get("variable")
        if not variable and blk.get("init") and " in " in blk["init"]:
            variable = blk["init"].split(" in ")[0].strip()
        if variable and not blk.get("update"):
            nxt = ("item berikutnya" if cfg.get("yes") == "Ya"
                   else "next item")
            blk = dict(blk, body=[{"type": "process",
                                   "label": f"{variable} = {nxt}"}]
                       + list(blk.get("body", [])))
        if cfg.get("loop_style") == "loop_limit":
            return layout_loop_limit(blk, cfg, ctx)
        parts = []
        if blk.get("init"):
            parts.append({"type": "preparation", "label": blk["init"]})
        out = sequence(parts, cfg, ctx) if parts else Box()
        loop = layout_while({"condition": blk["condition"],
                             "body": blk.get("body", [])},
                            cfg, ctx, update=blk.get("update"))
        y = out.height + GAP if parts else 0
        if parts:
            out.edges.append(edge([(0, out.height), (0, y)], arrow=False))
        out.absorb(loop.shifted(0, y))
        out.height = y + loop.height
        return out
    if t == "parallel":
        return layout_parallel(blk, cfg, ctx)
    raise ValueError(f"unknown block type: {t}")


def layout_loop_limit(blk, cfg, ctx=()):
    """ISO 9.2.2.6 loop limit: two-part symbol, same identifier on both
    parts, test conditions inside the part where the test happens."""
    cid = _next_id(cfg, "loop")
    name = blk.get("name") or f"L{_counter(cfg, 'loop_count')}"
    body = sequence(blk.get("body", []), cfg, ctx + (("loop", cid),))
    if blk["type"] == "do_while":
        top_lines = [name]
        bottom_lines = [blk["condition"], name]
    elif blk["type"] == "for":
        top_lines = [name] + [x for x in (blk.get("init"),
                                          blk["condition"],
                                          blk.get("update")) if x]
        bottom_lines = [name]
    else:
        top_lines = [name, blk["condition"]]
        bottom_lines = [name]
    top = leaf("loop_start", top_lines)
    bottom = leaf("loop_end", bottom_lines)
    out = Box()
    y = 0
    if _is_connector(cfg, f"continue:{cid}") and \
            f"continue:{cid}" in body.jumps:
        conn = leaf("connector", "C" + cid[4:])
        out.absorb(conn)
        out.edges.append(edge([(0, conn.height),
                               (0, conn.height + GAP)]))
        y = conn.height + GAP
    for part in (top, body, bottom):
        if y and part is not top and \
                not (part is bottom and _terminal(blk.get("body", []))):
            out.edges.append(edge([(0, y - GAP), (0, y)]))
        out.absorb(part.shifted(0, y))
        y += part.height + GAP
    out.height = y - GAP
    out.anchors[f"continue:{cid}"] = (0, 0)
    out.anchor_lanes[f"continue:{cid}"] = -(body.left + CHANNEL)
    out.anchor_lanes[f"break:{cid}"] = body.right + CHANNEL
    if f"break:{cid}" in body.jumps:
        if _is_connector(cfg, f"break:{cid}"):
            conn = leaf("connector", "B" + cid[4:])
            cy = out.height + GAP + conn.height / 2
            out.absorb(conn.shifted(0, cy - conn.height / 2))
            out.edges.append(edge([(0, out.height),
                                   (0, cy - conn.height / 2)]))
            out.height = cy + conn.height / 2
            out.anchors[f"break:{cid}"] = (0, cy)
        else:
            out.edges.append(edge([(0, out.height),
                                   (0, out.height + 28)], arrow=False))
            out.anchors[f"break:{cid}"] = (0, out.height + 28)
            out.height += 28
    return out


def layout_parallel(blk, cfg, ctx=()):
    """ISO 9.2.2.5 parallel mode: double-line bars synchronise branches."""
    branches = [sequence(b, cfg, ctx) for b in blk["branches"]]
    gap = 64
    widths = [b.left + b.right for b in branches]
    total = sum(widths) + gap * (len(branches) - 1)
    bar_h, drop = 8, GAP
    body_y = bar_h + drop
    body_h = max(b.height for b in branches)
    bottom_y = body_y + body_h + drop
    out = Box(left=total / 2, right=total / 2, height=bottom_y + bar_h)
    for cy in (bar_h / 2, bottom_y + bar_h / 2):
        out.shapes.append({"kind": "parallel_bar", "cx": 0, "cy": cy,
                           "w": total, "h": bar_h, "lines": []})
    x = -total / 2
    for branch, w, raw in zip(branches, widths, blk["branches"]):
        spine = x + branch.left
        out.absorb(branch.shifted(spine, body_y))
        out.edges.append(edge([(spine, bar_h), (spine, body_y)],
                              arrow=_entry_arrow(raw)))
        if _bottom_flow(raw):
            out.edges.append(edge([(spine, body_y + branch.height),
                                   (spine, bottom_y)], arrow=False))
        x += w + gap
    out.left = out.right = total / 2
    return out


def _build(doc, jump_style, lane_extra=0, connector_targets=()):
    cfg = dict(LABELS[doc.get("language", "en")])
    cfg["loop_style"] = doc.get("loop_style", "decision")
    cfg["jump_style"] = jump_style
    cfg["connector_targets"] = set(connector_targets)
    cfg["construct_count"] = [0]
    cfg["merge_count"] = [0]
    cfg["loop_count"] = [0]
    start = doc.get("start") or cfg["start"]
    end = doc.get("end") or cfg["end"]
    trapped = any(_no_exit_loop(b) for b in doc["body"])
    blocks = ([{"type": "terminator", "label": start}]
              + doc["body"]
              + ([] if trapped
                 else [{"type": "terminator", "label": end}]))
    box = sequence(blocks, cfg)
    for e in box.edges:
        if e.get("target"):
            if e["target"] not in box.anchors:
                raise ValueError(f"unresolved jump {e['target']}")
            tx, ty = box.anchors[e["target"]]
            lane = box.anchor_lanes.get(e["target"], e["points"][-1][0])
            if lane_extra:
                lane += lane_extra if lane >= 0 else -lane_extra
            e["points"][-1] = (lane, e["points"][-1][1])
            e["points"] += [(lane, ty), (tx, ty)]
    _connector_centres(box)
    box = _shared_lane_arrows(_simplify_staircases(
        _merge_pass_through(box)))
    _fix_opposite_overlaps(box)
    # extents from actual geometry (jump lanes may exceed box estimates)
    xs = [x for e in box.edges for x, _ in e["points"]]
    xs += [sh["cx"] - sh["w"] / 2 for sh in box.shapes]
    xs += [sh["cx"] + sh["w"] / 2 for sh in box.shapes]
    if xs:
        box.left = max(box.left, -min(xs))
        box.right = max(box.right, max(xs))
    return box


def _connector_centres(box):
    """Entry/exit lines run to the connector circle centre (the white
    fill covers the inside part, so the line points at the centre)."""
    for sh in box.shapes:
        if sh["kind"] != "connector":
            continue
        cx, cy, hh = sh["cx"], sh["cy"], sh["h"] / 2
        for e in box.edges:
            pts = e["points"]
            if abs(pts[-1][0] - cx) < 1 and abs(abs(pts[-1][1] - cy)
                                                - hh) < 1:
                pts[-1] = (cx, cy)
            if abs(pts[0][0] - cx) < 1 and abs(abs(pts[0][1] - cy)
                                               - hh) < 1:
                pts[0] = (cx, cy)


def _merge_pass_through(box):
    """Where exactly one edge ends and one starts at a point with no
    symbol, merge into one polyline; arrowhead from the final edge.
    True junctions (multiple edges) keep their arrowheads."""
    def symbol_at(pt):
        return any(abs(pt[0] - sh["cx"]) <= sh["w"] / 2
                   and abs(pt[1] - sh["cy"]) <= sh["h"] / 2
                   for sh in box.shapes)

    def drop_collinear(points):
        out = []
        for pt in points:
            out.append(pt)
            while len(out) >= 3:
                (x1, y1), (x2, y2), (x3, y3) = out[-3:]
                if (x2 - x1) * (y3 - y2) == (y2 - y1) * (x3 - x2):
                    out.pop(-2)
                else:
                    break
        return out

    changed = True
    while changed:
        changed = False
        ends, starts = {}, {}
        for i, e in enumerate(box.edges):
            ends.setdefault(e["points"][-1], []).append(i)
            starts.setdefault(e["points"][0], []).append(i)
        for pt, end_idx in ends.items():
            start_idx = starts.get(pt, [])
            if len(end_idx) != 1 or len(start_idx) != 1:
                continue
            a, b = box.edges[end_idx[0]], box.edges[start_idx[0]]
            if a is b or a.get("dashed") != b.get("dashed"):
                continue
            if symbol_at(pt):
                continue
            # never merge a direction reversal into one polyline
            a_dir = (pt[0] - a["points"][-2][0],
                     pt[1] - a["points"][-2][1])
            b_dir = (b["points"][1][0] - pt[0],
                     b["points"][1][1] - pt[1])
            if a_dir[0] * b_dir[0] + a_dir[1] * b_dir[1] < 0:
                continue
            merged = dict(b)
            if a.get("target") and not b.get("target"):
                merged["target"] = a["target"]
            merged["points"] = drop_collinear(a["points"] + b["points"][1:])
            if a.get("label") and not b.get("label"):
                merged["label"] = a["label"]
                merged["label_at"] = a.get("label_at")
                merged["anchor"] = a.get("anchor", "start")
            box.edges = [e for j, e in enumerate(box.edges)
                         if j not in (end_idx[0], start_idx[0])] + [merged]
            changed = True
            break
    return box


def _seg_hits_shape(a, b, shapes):
    for sh in shapes:
        x1, x2 = sh["cx"] - sh["w"] / 2, sh["cx"] + sh["w"] / 2
        y1, y2 = sh["cy"] - sh["h"] / 2, sh["cy"] + sh["h"] / 2
        if a[0] == b[0] and x1 < a[0] < x2 and \
                max(min(a[1], b[1]), y1) < min(max(a[1], b[1]), y2):
            return True
        if a[1] == b[1] and y1 < a[1] < y2 and \
                max(min(a[0], b[0]), x1) < min(max(a[0], b[0]), x2):
            return True
    return False


def _simplify_staircases(box):
    """Branch to loop-back: drop straight to final level, horizontal
    once. Only when the new segments collide with nothing."""
    for e in box.edges:
        if e.get("target"):
            continue  # jump lines keep their routed shape
        pts = e["points"]
        if len(pts) < 5:
            continue
        # find down/horizontal staircase run
        for i in range(len(pts) - 4):
            run = [pts[i]]
            j = i
            direction = None
            horizontals = 0
            while j + 1 < len(pts):
                dx = pts[j + 1][0] - pts[j][0]
                dy = pts[j + 1][1] - pts[j][1]
                if dx == 0 and dy > 0:
                    pass
                elif dy == 0 and dx != 0:
                    if direction is None:
                        direction = 1 if dx > 0 else -1
                    elif (dx > 0) != (direction > 0):
                        break
                    horizontals += 1
                else:
                    break
                run.append(pts[j + 1])
                j += 1
            reversal = (j + 1 < len(pts) and direction is not None and
                        pts[j + 1][1] == pts[j][1] and
                        (pts[j + 1][0] - pts[j][0]) * direction < 0)
            if horizontals >= 2 and len(run) >= 5 and not reversal and not (
                    j == len(pts) - 1 and any(
                        abs(run[-1][0] - sh["cx"]) < 1
                        and abs(run[-1][1] - (sh["cy"] - sh["h"] / 2)) < 1
                        for sh in box.shapes)):
                cand = (pts[:i] + [run[0], (run[0][0], run[-1][1]),
                                   run[-1]] + pts[j + 1:])
                segs = list(zip(cand, cand[1:]))
                others = [o for o in box.edges if o is not e]
                def collides():
                    for a, b in segs:
                        if _seg_hits_shape(a, b, box.shapes):
                            return True
                        for o in others:
                            for c, d in zip(o["points"], o["points"][1:]):
                                if _proper_crossing((a, b), (c, d)):
                                    return True
                    return False
                if not collides():
                    e["points"] = cand
                    pts = cand
                    break
    return box


def _shared_lane_arrows(box):
    """Arrowhead into every junction; upward flow indicated on shared
    vertical lanes by a mid-lane arrowhead pointing up."""
    ends = {}
    for e in box.edges:
        ends.setdefault(e["points"][-1], []).append(e)
    for pt, incoming in ends.items():
        if len(incoming) < 2:
            continue
        for e in incoming:
            e["arrow"] = True
            # longest upward vertical segment gets a mid arrow
            best = None
            for a, b in zip(e["points"], e["points"][1:]):
                if a[0] == b[0] and b[1] < a[1]:
                    if best is None or a[1] - b[1] > best[0][1] - best[1][1]:
                        best = (a, b)
            if best and best[0][1] - best[1][1] > 80:
                mx, my = best[0][0], (best[0][1] + best[1][1]) / 2
                e.setdefault("mid_arrows", []).append((mx, my, "up"))
            if (e.get("target") or "").startswith("break:") and \
                    len(e["points"]) >= 2:
                (x1, y1), (x2, y2) = e["points"][-2], e["points"][-1]
                if y1 == y2 and x1 != x2:
                    direction = "left" if x2 < x1 else "right"
                    e.setdefault("mid_arrows", []).append(
                        (x1, y1, direction))
    return box


def _fix_opposite_overlaps(box):
    """Shift a merge segment to a free level when it shares one with
    an opposite-flow segment. Bends only; symbols never move."""
    for _ in range(200):
        segs = []
        for ei, e in enumerate(box.edges):
            for k, (a, b) in enumerate(zip(e["points"], e["points"][1:])):
                if a[1] == b[1] and a[0] != b[0]:
                    segs.append((ei, k, a, b))
        pair = None
        for x in range(len(segs)):
            for y in range(x + 1, len(segs)):
                ei, k, a, b = segs[x]
                ej, m, c, d = segs[y]
                if ei != ej and a[1] == c[1] and \
                        (b[0] - a[0]) * (d[0] - c[0]) < 0 and \
                        max(min(a[0], b[0]), min(c[0], d[0])) < \
                        min(max(a[0], b[0]), max(c[0], d[0])):
                    pair = (segs[x], segs[y])
                    break
            if pair:
                break
        if not pair:
            return box
        (ei, k, a, b), (ej, m, c, d) = pair
        if abs(d[0] - c[0]) < abs(b[0] - a[0]):
            ei, k, a, b = ej, m, c, d
        lo, hi = min(a[0], b[0]), max(a[0], b[0])
        occupied = {s[2][1] for s in segs
                    if max(lo, min(s[2][0], s[3][0])) <
                    min(hi, max(s[2][0], s[3][0]))}
        verticals = [(x, min(y1, y2), max(y1, y2))
                     for e in box.edges
                     for (x, y1), (x2, y2) in
                     zip(e["points"], e["points"][1:]) if x == x2]
        def free(dy):
            y = a[1] + dy
            return y not in occupied and not any(
                lo < x < hi and ylo < y < yhi
                for x, ylo, yhi in verticals)
        dy = next((dy for dy in
                   [d for n in range(6, 4000, 6) for d in (n, -n)]
                   if free(dy)), None)
        if dy is None:
            return box  # connector fallback will handle the jump
        pts = box.edges[ei]["points"]
        pts[k] = (pts[k][0], pts[k][1] + dy)
        pts[k + 1] = (pts[k + 1][0], pts[k + 1][1] + dy)
    return box


def _geometry_bad_edges(box):
    """Edge indices involved in crossing / opposite-overlap / touching
    an unrelated symbol. Used to blame jumps for connector fallback."""
    bad = set()
    segs = []
    for i, e in enumerate(box.edges):
        for a, b in zip(e["points"], e["points"][1:]):
            if a != b:
                segs.append((i, a, b))
    for x in range(len(segs)):
        i, a, b = segs[x]
        for j, c, d in segs[x + 1:]:
            if _proper_crossing((a, b), (c, d)):
                bad.update((i, j))
            # opposite-flow overlap
            if a[0] == b[0] == c[0] == d[0] and \
                    (b[1] - a[1]) * (d[1] - c[1]) < 0 and \
                    max(min(a[1], b[1]), min(c[1], d[1])) < \
                    min(max(a[1], b[1]), max(c[1], d[1])):
                bad.update((i, j))
            if a[1] == b[1] == c[1] == d[1] and \
                    (b[0] - a[0]) * (d[0] - c[0]) < 0 and \
                    max(min(a[0], b[0]), min(c[0], d[0])) < \
                    min(max(a[0], b[0]), max(c[0], d[0])):
                bad.update((i, j))
    for i, a, b in segs:
        if _seg_hits_shape(a, b, box.shapes):
            bad.add(i)
    return bad


def build(doc):
    """Lines by default, per jump. Reroute lanes first; a connector
    pair only for a jump with no collision-free route, or exceeding
    a user-set max_line_length (disabled by default)."""
    style = doc.get("jump_style", "line")
    if style == "connector":
        box = _build(doc, "connector")
        box.connector_reasons = ["connector style configured in document"]
        return box
    max_len = doc.get("max_line_length")  # None = disabled
    connector_targets = set()
    reasons = []
    for _ in range(12):
        box = _build(doc, "line", 0, connector_targets)
        if _geometry_bad_edges(box):
            for lane_extra in (56, 112, 224):
                rerouted = _build(doc, "line", lane_extra,
                                  connector_targets)
                if not _geometry_bad_edges(rerouted):
                    box = rerouted
                    break
        crossings = _geometry_bad_edges(box)
        bad = {}
        if max_len is not None:
            for e in box.edges:
                if e.get("target") and sum(
                        abs(x2 - x1) + abs(y2 - y1)
                        for (x1, y1), (x2, y2)
                        in zip(e["points"], e["points"][1:])) > max_len:
                    bad[e["target"]] = (f"{e['target']}: line exceeds "
                                        f"max_line_length {max_len}px")
        if crossings:
            for e in box.edges:
                if e.get("target"):
                    bad.setdefault(
                        e["target"],
                        f"{e['target']}: no collision-free line route "
                        f"after rerouting")
            # only blame jumps actually crossing: check each jump edge
            bad = {t: r for t, r in bad.items()
                   if "max_line_length" in r or any(
                       e.get("target") == t and idx in crossings
                       for idx, e in enumerate(box.edges))}
        if not bad:
            box.connector_reasons = reasons
            return box
        new_targets = set(bad) - connector_targets
        if not new_targets:
            box.connector_reasons = reasons
            return box
        connector_targets |= new_targets
        reasons += [bad[t] for t in sorted(new_targets)]
    box.connector_reasons = reasons
    return box


def _edge_crosses(box, edge):
    for other in box.edges:
        if other is edge:
            continue
        for a, b in zip(edge["points"], edge["points"][1:]):
            for c, d in zip(other["points"], other["points"][1:]):
                if _proper_crossing((a, b), (c, d)):
                    return True
    return _seg_hits_shape(edge["points"][0], edge["points"][-1],
                           []) or any(
        _seg_hits_shape(a, b, box.shapes)
        for a, b in zip(edge["points"], edge["points"][1:]))


# ---------------------------------------------------------------- validation
def validate(doc):
    errors, warnings = [], []
    if not isinstance(doc, dict) or not isinstance(doc.get("body"), list):
        return ["document must be an object with a 'body' list"], []
    if doc.get("language", "en") not in LABELS:
        errors.append("language must be 'id' or 'en'")
    if doc.get("loop_style", "decision") not in ("decision", "loop_limit"):
        errors.append("loop_style must be 'decision' or 'loop_limit'")
    if doc.get("jump_style", "line") not in ("line", "connector"):
        errors.append("jump_style must be 'line' or 'connector'")
    connectors = []
    count = [0]

    def walk(blocks, depth, path, ctx=()):
        if depth > 4:
            warnings.append(f"{path}: nesting depth {depth}, consider "
                            "extracting a subroutine (predefined process)")
        for i, blk in enumerate(blocks):
            if i and (_terminal(blocks[:i])
                      or _no_exit_loop(blocks[i - 1])):
                src = blk.get("source")
                warnings.append(
                    f"{path}[{i}]: unreachable after "
                    f"{blocks[i-1].get('type')}"
                    + (f" ({src})" if src else ""))
            p = f"{path}[{i}]"
            if not isinstance(blk, dict) or blk.get("type") not in BLOCK_TYPES:
                errors.append(f"{p}: unknown or missing type "
                              f"{blk.get('type') if isinstance(blk, dict) else blk!r}")
                continue
            count[0] += 1
            t = blk["type"]
            if t in LEAF_KINDS:
                if not str(blk.get("label", "")).strip():
                    errors.append(f"{p}: {t} needs a non-empty label")
                elif len(blk["label"]) > 90:
                    warnings.append(f"{p}: label over 90 chars, shorten it")
            if t in ("if", "while", "do_while", "for"):
                if not str(blk.get("condition", "")).strip():
                    errors.append(f"{p}: {t} needs a condition")
            if t == "if":
                if not blk.get("then"):
                    errors.append(f"{p}: if needs a non-empty 'then'")
                else:
                    walk(blk["then"], depth + 1, p + ".then", ctx)
                if blk.get("else"):
                    walk(blk["else"], depth + 1, p + ".else", ctx)
            if t in ("while", "for") and _no_exit_loop(blk):
                warnings.append(f"{p}: infinite loop, constant-true "
                                f"condition with no break")
            if t in ("while", "do_while", "for"):
                if not blk.get("body"):
                    errors.append(f"{p}: {t} needs a non-empty 'body'")
                else:
                    walk(blk["body"], depth + 1, p + ".body",
                         ctx + ("loop",))
                if blk.get("else"):
                    walk(blk["else"], depth + 1, p + ".else", ctx)
            if t == "connector" and blk.get("label"):
                connectors.append(str(blk["label"]).strip())
            if t == "switch":
                if not str(blk.get("expression", "")).strip():
                    errors.append(f"{p}: switch needs an expression")
                cases = blk.get("cases")
                if not cases:
                    errors.append(f"{p}: switch needs cases")
                else:
                    for j, case in enumerate(cases):
                        if not str(case.get("label", "")).strip():
                            errors.append(f"{p}.cases[{j}]: needs a label")
                        if not case.get("body"):
                            errors.append(f"{p}.cases[{j}]: needs a body")
                        else:
                            walk(case["body"], depth + 1,
                                 f"{p}.cases[{j}].body", ctx + ("switch",))
                if blk.get("default") is not None:
                    if not blk["default"]:
                        errors.append(f"{p}: default needs a body")
                    else:
                        walk(blk["default"], depth + 1, p + ".default",
                             ctx + ("switch",))
            if t == "try":
                if not blk.get("try"):
                    errors.append(f"{p}: try needs a body")
                else:
                    walk(blk["try"], depth + 1, p + ".try", ctx)
                if blk.get("handlers"):
                    for i, h in enumerate(blk["handlers"]):
                        if not h.get("body"):
                            errors.append(
                                f"{p}: handler {i} needs a body")
                        else:
                            walk(h["body"], depth + 1,
                                 f"{p}.handlers[{i}]", ctx)
                elif blk.get("catch"):
                    walk(blk["catch"], depth + 1, p + ".catch", ctx)
                elif not blk.get("finally"):
                    errors.append(f"{p}: try needs a handler or finally")
                if blk.get("else"):
                    walk(blk["else"], depth + 1, p + ".else", ctx)
                if blk.get("finally"):
                    walk(blk["finally"], depth + 1, p + ".finally", ctx)
            if t == "break" and not ctx:
                errors.append(f"{p}: break outside a loop/switch")
            if t == "continue" and "loop" not in ctx:
                errors.append(f"{p}: continue outside a loop")
            if t == "parallel":
                branches = blk.get("branches")
                if not branches or len(branches) < 2:
                    errors.append(f"{p}: parallel needs 2+ branches")
                else:
                    for j, branch in enumerate(branches):
                        walk(branch, depth + 1, f"{p}.branches[{j}]", ctx)

    walk(doc["body"], 0, "body", ())
    for label in sorted(set(connectors)):
        if connectors.count(label) != 2:
            errors.append(f"connector '{label}' appears "
                          f"{connectors.count(label)}x; ISO 9.4.1 pairs "
                          "shall contain the same unique identification "
                          "(exactly one out + one in)")
    if count[0] > 25:
        warnings.append(f"{count[0]} blocks: over 25, split the chart or "
                        "collapse a subroutine")
    return errors, warnings


# ------------------------------------------------------------- crossing check
def _segments(points):
    return list(zip(points, points[1:]))


def _proper_crossing(a, b):
    (x1, y1), (x2, y2) = a
    (x3, y3), (x4, y4) = b
    if (x1 == x2) == (x3 == x4):
        return False
    if x1 == x2:
        return min(y1, y2) < y3 < max(y1, y2) and min(x3, x4) < x1 < max(x3, x4)
    return min(x1, x2) < x3 < max(x1, x2) and min(y3, y4) < y1 < max(y3, y4)


def _through_shape(seg, s):
    (x1, y1), (x2, y2) = seg
    left, right = s["cx"] - s["w"] / 2, s["cx"] + s["w"] / 2
    top, bottom = s["cy"] - s["h"] / 2, s["cy"] + s["h"] / 2
    if x1 == x2:  # vertical
        return left < x1 < right and max(min(y1, y2), top) < min(max(y1, y2), bottom)
    return top < y1 < bottom and max(min(x1, x2), left) < min(max(x1, x2), right)


def find_crossings(box):
    found = []
    for i, e1 in enumerate(box.edges):
        for e2 in box.edges[i + 1:]:
            for s1 in _segments(e1["points"]):
                for s2 in _segments(e2["points"]):
                    if _proper_crossing(s1, s2):
                        found.append(f"arrow crossing near {s1} x {s2}")
        for seg in _segments(e1["points"]):
            for s in box.shapes:
                if s["kind"] == "connector" and (s["cx"], s["cy"]) in seg:
                    continue
                if _through_shape(seg, s):
                    found.append(f"arrow through '{' '.join(s['lines'])}' at {seg}")
    return found


# ------------------------------------------------------------------- render
def _shape_svg(s):
    cx, cy, w, h, kind = s["cx"], s["cy"], s["w"], s["h"], s["kind"]
    st = 'fill="#fff" stroke="#000" stroke-width="1.5"'
    if kind == "terminator":
        body = f'<rect x="{cx-w/2}" y="{cy-h/2}" width="{w}" height="{h}" rx="{h/2}" {st}/>'
    elif kind == "decision":
        body = (f'<polygon points="{cx},{cy-h/2} {cx+w/2},{cy} '
                f'{cx},{cy+h/2} {cx-w/2},{cy}" {st}/>')
    elif kind == "io":
        o = 26
        body = (f'<polygon points="{cx-w/2+o},{cy-h/2} {cx+w/2},{cy-h/2} '
                f'{cx+w/2-o},{cy+h/2} {cx-w/2},{cy+h/2}" {st}/>')
    elif kind == "preparation":
        o = 30
        body = (f'<polygon points="{cx-w/2+o},{cy-h/2} {cx+w/2-o},{cy-h/2} '
                f'{cx+w/2},{cy} {cx+w/2-o},{cy+h/2} {cx-w/2+o},{cy+h/2} '
                f'{cx-w/2},{cy}" {st}/>')
    elif kind == "loop_start":
        o = 34
        body = (f'<polygon points="{cx-w/2+o},{cy-h/2} {cx+w/2-o},{cy-h/2} '
                f'{cx+w/2},{cy} {cx+w/2},{cy+h/2} {cx-w/2},{cy+h/2} '
                f'{cx-w/2},{cy}" {st}/>')
    elif kind == "loop_end":
        o = 34
        body = (f'<polygon points="{cx-w/2},{cy-h/2} {cx+w/2},{cy-h/2} '
                f'{cx+w/2},{cy} {cx+w/2-o},{cy+h/2} {cx-w/2+o},{cy+h/2} '
                f'{cx-w/2},{cy}" {st}/>')
    elif kind == "parallel_bar":
        body = (f'<line x1="{cx-w/2}" y1="{cy-3}" x2="{cx+w/2}" y2="{cy-3}" '
                f'stroke="#000" stroke-width="1.5"/>'
                f'<line x1="{cx-w/2}" y1="{cy+3}" x2="{cx+w/2}" y2="{cy+3}" '
                f'stroke="#000" stroke-width="1.5"/>')
    elif kind == "connector":
        body = f'<circle cx="{cx}" cy="{cy}" r="{w/2}" {st}/>'
    elif kind == "predefined":
        body = (f'<rect x="{cx-w/2}" y="{cy-h/2}" width="{w}" height="{h}" {st}/>'
                f'<line x1="{cx-w/2+14}" y1="{cy-h/2}" x2="{cx-w/2+14}" y2="{cy+h/2}" stroke="#000" stroke-width="1.5"/>'
                f'<line x1="{cx+w/2-14}" y1="{cy-h/2}" x2="{cx+w/2-14}" y2="{cy+h/2}" stroke="#000" stroke-width="1.5"/>')
    else:  # process
        body = f'<rect x="{cx-w/2}" y="{cy-h/2}" width="{w}" height="{h}" {st}/>'
    lines = s["lines"]
    y0 = cy - (len(lines) - 1) * 10 + 5
    extra = ""
    if s.get("id"):
        extra += (f'<text x="{cx-w/2}" y="{cy-h/2-6}" font-family="{FONT}" '
                  f'font-size="13">{escape(str(s["id"]))}</text>')
    if s.get("descriptor"):
        extra += (f'<text x="{cx+w/2}" y="{cy-h/2-6}" font-family="{FONT}" '
                  f'font-size="13" text-anchor="end">'
                  f'{escape(str(s["descriptor"]))}</text>')
    if s.get("annotation"):
        bx = cx + w / 2 + 70
        bh = max(h, len(s["annotation"]) * 20 + 16)
        body += (f'<line x1="{cx+w/2}" y1="{cy}" x2="{bx}" y2="{cy}" '
                 f'stroke="#000" stroke-width="1.5" stroke-dasharray="6 4"/>'
                 f'<path d="M{bx+10},{cy-bh/2} L{bx},{cy-bh/2} L{bx},{cy+bh/2} '
                 f'L{bx+10},{cy+bh/2}" fill="none" stroke="#000" '
                 f'stroke-width="1.5"/>')
        ay = cy - (len(s["annotation"]) - 1) * 10 + 5
        extra += "".join(
            f'<text x="{bx+18}" y="{ay + i * 20}" font-family="{FONT}" '
            f'font-size="13">{escape(line)}</text>'
            for i, line in enumerate(s["annotation"]))
    text = extra + "".join(
        f'<text x="{cx}" y="{y0 + i * 20}" font-family="{FONT}" font-size="15" '
        f'text-anchor="middle">{escape(line)}</text>'
        for i, line in enumerate(lines))
    return body + text


def render_svg(box, title=""):
    margin = 40
    width = box.left + box.right + margin * 2
    height = box.height + margin * 2
    placed = box.shifted(margin + box.left, margin)
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" '
         f'height="{height:.0f}" viewBox="0 0 {width:.0f} {height:.0f}">',
         '<defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="7" '
         'refY="3" orient="auto"><path d="M0,0 L8,3 L0,6 Z" fill="#000"/>'
         '</marker></defs>',
         f'<rect width="{width:.0f}" height="{height:.0f}" fill="#fff"/>']
    if title:
        p.append(f"<title>{escape(title)}</title>")
    for e in placed.edges:
        pts = " ".join(f"{x:.0f},{y:.0f}" for x, y in e["points"])
        marker = ' marker-end="url(#arrow)"' if e.get("arrow", True) else ""
        dash = ' stroke-dasharray="7 5"' if e.get("dashed") else ""
        p.append(f'<polyline points="{pts}" fill="none" stroke="#000" '
                 f'stroke-width="1.5"{dash}{marker}/>')
        for mx, my, direction in e.get("mid_arrows", []):
            if direction == "up":
                tri = f"{mx},{my-8} {mx-5},{my+6} {mx+5},{my+6}"
            elif direction == "left":
                tri = f"{mx-8},{my} {mx+6},{my-5} {mx+6},{my+5}"
            elif direction == "right":
                tri = f"{mx+8},{my} {mx-6},{my-5} {mx-6},{my+5}"
            else:
                tri = f"{mx},{my+8} {mx-5},{my-6} {mx+5},{my-6}"
            p.append(f'<polygon points="{tri}" fill="#000"/>')
        if e.get("label") and e.get("label_at"):
            x, y = e["label_at"]
            p.append(f'<text x="{x:.0f}" y="{y:.0f}" font-family="{FONT}" '
                     f'font-size="13" text-anchor="{e.get("anchor", "start")}">'
                     f'{escape(e["label"])}</text>')
    for x, y in placed.dots:
        p.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="3.5" fill="#000"/>')
    p += [_shape_svg(s) for s in placed.shapes]
    p.append("</svg>")
    return "\n".join(p)


DRAWIO_STYLE = {
    "terminator": "rounded=1;arcSize=50;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "process": "rounded=0;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "io": "shape=parallelogram;perimeter=parallelogramPerimeter;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "decision": "rhombus;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "predefined": "shape=process;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "preparation": "shape=hexagon;perimeter=hexagonPerimeter2;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "loop_start": "shape=trapezoid;perimeter=trapezoidPerimeter;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "loop_end": "shape=trapezoid;perimeter=trapezoidPerimeter;flipV=1;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "parallel_bar": "shape=line;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
    "ellipsis": "text;whiteSpace=wrap;html=1;fontFamily=Times New Roman;fontSize=15;",
    "connector": "ellipse;whiteSpace=wrap;html=1;fillColor=#ffffff;strokeColor=#000000;fontFamily=Times New Roman;fontSize=15;",
}


def render_drawio(box):
    margin = 40
    placed = box.shifted(margin + box.left, margin)
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for i, s in enumerate(placed.shapes):
        label = escape("\n".join(s["lines"]), {chr(34): '&quot;'}).replace("\n", "&#xa;")
        if s.get("annotation"):
            label += "&#xa;[" + escape(" ".join(s["annotation"])) + "]"
        cells.append(
            f'<mxCell id="n{i}" value="{label}" style="{DRAWIO_STYLE[s["kind"]]}" '
            f'vertex="1" parent="1"><mxGeometry x="{s["cx"]-s["w"]/2:.0f}" '
            f'y="{s["cy"]-s["h"]/2:.0f}" width="{s["w"]:.0f}" '
            f'height="{s["h"]:.0f}" as="geometry"/></mxCell>')
    for i, e in enumerate(placed.edges):
        pts = e["points"]
        way = "".join(f'<mxPoint x="{x:.0f}" y="{y:.0f}"/>'
                      for x, y in pts[1:-1])
        label = escape(e["label"], {chr(34): '&quot;'}) if e.get("label") else ""
        cells.append(
            f'<mxCell id="e{i}" value="{label}" style="edgeStyle=orthogonalEdgeStyle;'
            f'rounded=0;html=1;strokeColor=#000000;fontFamily=Times New Roman;'
            f'fontSize=13;endArrow={"classic" if e.get("arrow", True) else "none"};'
            f'{"dashed=1;" if e.get("dashed") else ""}" edge="1" parent="1">'
            f'<mxGeometry relative="1" as="geometry">'
            f'<mxPoint x="{pts[0][0]:.0f}" y="{pts[0][1]:.0f}" as="sourcePoint"/>'
            f'<mxPoint x="{pts[-1][0]:.0f}" y="{pts[-1][1]:.0f}" as="targetPoint"/>'
            f'<Array as="points">{way}</Array></mxGeometry></mxCell>')
    xml = ('<mxfile host="strict-flowchart"><diagram name="flowchart">'
           '<mxGraphModel><root>' + "".join(cells) +
           '</root></mxGraphModel></diagram></mxfile>')
    ET.fromstring(xml)  # fail loudly if we ever emit broken XML
    return xml


def _pdf_escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_pdf(box, title=""):
    """Vector PDF, stdlib only. Page fits the chart with margin."""
    margin = 40
    width = box.left + box.right + margin * 2
    height = box.height + margin * 2
    placed = box.shifted(margin + box.left, margin)
    ops = ["1.5 w", "0 G", "1 g"]

    def Y(y):
        return height - y

    def line(x1, y1, x2, y2, dashed=False):
        ops.append("[7 5] 0 d" if dashed else "[] 0 d")
        ops.append(f"{x1:.1f} {Y(y1):.1f} m {x2:.1f} {Y(y2):.1f} l S")

    def poly(points, fill=True, fill_color="1 g"):
        ops.append("[] 0 d")
        ops.append(fill_color)
        path = " ".join(
            f"{x:.1f} {Y(y):.1f} {'m' if i == 0 else 'l'}"
            for i, (x, y) in enumerate(points))
        ops.append(path + (" h B" if fill else " h S"))

    def ellipse(cx, cy, w, h):
        k = 0.5523
        rx, ry = w / 2, h / 2
        ops.append("[] 0 d")
        ops.append("1 g")
        ops.append(
            f"{cx+rx:.1f} {Y(cy):.1f} m "
            f"{cx+rx:.1f} {Y(cy-ry*k):.1f} {cx+rx*k:.1f} {Y(cy-ry):.1f} "
            f"{cx:.1f} {Y(cy-ry):.1f} c "
            f"{cx-rx*k:.1f} {Y(cy-ry):.1f} {cx-rx:.1f} {Y(cy-ry*k):.1f} "
            f"{cx-rx:.1f} {Y(cy):.1f} c "
            f"{cx-rx:.1f} {Y(cy+ry*k):.1f} {cx-rx*k:.1f} {Y(cy+ry):.1f} "
            f"{cx:.1f} {Y(cy+ry):.1f} c "
            f"{cx+rx*k:.1f} {Y(cy+ry):.1f} {cx+rx:.1f} {Y(cy+ry*k):.1f} "
            f"{cx+rx:.1f} {Y(cy):.1f} c h B")

    def text(x, y, value, size=15, anchor="middle"):
        approx = len(value) * size * 0.48
        if anchor == "middle":
            x -= approx / 2
        elif anchor == "end":
            x -= approx
        ops.append(f"BT /F1 {size} Tf 0 g {x:.1f} {Y(y):.1f} Td "
                   f"({_pdf_escape(value)}) Tj ET")

    for e in placed.edges:
        pts = e["points"]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            line(x1, y1, x2, y2, e.get("dashed", False))
        if e.get("arrow", True) and len(pts) >= 2:
            (x1, y1), (x2, y2) = pts[-2], pts[-1]
            dx, dy = x2 - x1, y2 - y1
            norm = max((dx * dx + dy * dy) ** 0.5, 1)
            ux, uy = dx / norm, dy / norm
            px, py = -uy, ux
            ops.append("0 g")
            poly([(x2, y2), (x2 - 11 * ux + 4 * px, y2 - 11 * uy + 4 * py),
                  (x2 - 11 * ux - 4 * px, y2 - 11 * uy - 4 * py)],
                 fill_color="0 g")
            ops.append("1 g")
        if e.get("label") and e.get("label_at"):
            text(e["label_at"][0], e["label_at"][1], e["label"], 13,
                 e.get("anchor", "start") if e.get("anchor") != "start"
                 else "left")
    for e in placed.edges:
        for mx, my, direction in e.get("mid_arrows", []):
            if direction == "up":
                poly([(mx, my - 8), (mx - 5, my + 6), (mx + 5, my + 6)],
                     fill_color="0 g")
            elif direction == "left":
                poly([(mx - 8, my), (mx + 6, my - 5), (mx + 6, my + 5)],
                     fill_color="0 g")
            elif direction == "right":
                poly([(mx + 8, my), (mx - 6, my - 5), (mx - 6, my + 5)],
                     fill_color="0 g")
            else:
                poly([(mx, my + 8), (mx - 5, my - 6), (mx + 5, my - 6)],
                     fill_color="0 g")
    for sh in placed.shapes:
        cx, cy, w, h, kind = sh["cx"], sh["cy"], sh["w"], sh["h"], sh["kind"]
        if kind == "terminator":
            r, k = h / 2, 0.5523
            lx, rx = cx - w / 2 + r, cx + w / 2 - r
            ops.append("[] 0 d")
            ops.append("1 g")
            ops.append(
                f"{lx:.1f} {Y(cy-r):.1f} m {rx:.1f} {Y(cy-r):.1f} l "
                f"{rx+r*k:.1f} {Y(cy-r):.1f} {rx+r:.1f} {Y(cy-r*k):.1f} "
                f"{rx+r:.1f} {Y(cy):.1f} c "
                f"{rx+r:.1f} {Y(cy+r*k):.1f} {rx+r*k:.1f} {Y(cy+r):.1f} "
                f"{rx:.1f} {Y(cy+r):.1f} c {lx:.1f} {Y(cy+r):.1f} l "
                f"{lx-r*k:.1f} {Y(cy+r):.1f} {lx-r:.1f} {Y(cy+r*k):.1f} "
                f"{lx-r:.1f} {Y(cy):.1f} c "
                f"{lx-r:.1f} {Y(cy-r*k):.1f} {lx-r*k:.1f} {Y(cy-r):.1f} "
                f"{lx:.1f} {Y(cy-r):.1f} c h B")
        elif kind == "decision":
            poly([(cx, cy-h/2), (cx+w/2, cy), (cx, cy+h/2), (cx-w/2, cy)])
        elif kind == "io":
            o = 26
            poly([(cx-w/2+o, cy-h/2), (cx+w/2, cy-h/2),
                  (cx+w/2-o, cy+h/2), (cx-w/2, cy+h/2)])
        elif kind == "preparation":
            o = 30
            poly([(cx-w/2+o, cy-h/2), (cx+w/2-o, cy-h/2), (cx+w/2, cy),
                  (cx+w/2-o, cy+h/2), (cx-w/2+o, cy+h/2), (cx-w/2, cy)])
        elif kind == "loop_start":
            o = 34
            poly([(cx-w/2+o, cy-h/2), (cx+w/2-o, cy-h/2), (cx+w/2, cy),
                  (cx+w/2, cy+h/2), (cx-w/2, cy+h/2), (cx-w/2, cy)])
        elif kind == "loop_end":
            o = 34
            poly([(cx-w/2, cy-h/2), (cx+w/2, cy-h/2), (cx+w/2, cy),
                  (cx+w/2-o, cy+h/2), (cx-w/2+o, cy+h/2), (cx-w/2, cy)])
        elif kind == "parallel_bar":
            line(cx-w/2, cy-3, cx+w/2, cy-3)
            line(cx-w/2, cy+3, cx+w/2, cy+3)
        elif kind == "connector":
            ellipse(cx, cy, w, h)
        elif kind == "ellipsis":
            pass
        else:
            poly([(cx-w/2, cy-h/2), (cx+w/2, cy-h/2),
                  (cx+w/2, cy+h/2), (cx-w/2, cy+h/2)])
            if kind == "predefined":
                line(cx-w/2+14, cy-h/2, cx-w/2+14, cy+h/2)
                line(cx+w/2-14, cy-h/2, cx+w/2-14, cy+h/2)
        if sh.get("annotation"):
            bx = cx + w / 2 + 70
            bh = max(h, len(sh["annotation"]) * 20 + 16)
            line(cx+w/2, cy, bx, cy, dashed=True)
            poly([(bx+10, cy-bh/2), (bx, cy-bh/2), (bx, cy+bh/2),
                  (bx+10, cy+bh/2)], fill=False)
            ay = cy - (len(sh["annotation"]) - 1) * 10 + 5
            for i, ln in enumerate(sh["annotation"]):
                text(bx+18, ay + i * 20, ln, 13, "left")
        if sh.get("id"):
            text(cx-w/2, cy-h/2-6, str(sh["id"]), 13, "left")
        if sh.get("descriptor"):
            text(cx+w/2, cy-h/2-6, str(sh["descriptor"]), 13, "end")
        y0 = cy - (len(sh["lines"]) - 1) * 10 + 5
        for i, ln in enumerate(sh["lines"]):
            text(cx, y0 + i * 20, ln, 15)
    stream = "\n".join(ops).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.0f} "
         f"{height:.0f}] /Contents 4 0 R /Resources << /Font << /F1 5 0 R "
         f">> >> >>").encode(),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
        + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects)+1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


# ---------------------------------------------------------------------- main
def verify_or_report(doc, box):
    """Gate every output on the independent verifier.

    Returns True when clean. On problems, prints each problem plus the
    input JSON needed to reproduce it, and returns False; callers must
    then write nothing and exit non-zero.
    """
    problems = _verify_chart(doc, box)
    if not problems:
        return True
    for problem in problems:
        print(f"error: verification failed: {problem}", file=sys.stderr)
    print("error: no file written. Reproduce with this input JSON:",
          file=sys.stderr)
    print(json.dumps(doc, indent=2, ensure_ascii=False), file=sys.stderr)
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", help="flowchart JSON IR")
    ap.add_argument("--svg", help="write SVG here")
    ap.add_argument("--drawio", help="write draw.io here")
    ap.add_argument("--pdf", help="write vector PDF here")
    args = ap.parse_args(argv)

    doc = json.loads(Path(args.input).read_text())
    errors, warnings = validate(doc)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        return 2
    box = build(doc)
    for reason in box.connector_reasons:
        print(f"connector pair used: {reason}", file=sys.stderr)
    if not verify_or_report(doc, box):
        return 2
    # Render everything in memory first, so a render error cannot
    # leave a partial set of outputs behind.
    outputs = []
    if args.svg:
        outputs.append((args.svg,
                        render_svg(box, doc.get("title", "")).encode()))
    if args.pdf:
        outputs.append((args.pdf, render_pdf(box, doc.get("title", ""))))
    if args.drawio:
        outputs.append((args.drawio, render_drawio(box).encode()))
    for path, data in outputs:
        Path(path).write_bytes(data)
        print(f"wrote {path}")
    print(f"ok: {len(box.shapes)} symbols, verified, 0 crossings, "
          f"{box.left + box.right + 80:.0f}x{box.height + 80:.0f}px")
    return 0


if __name__ == "__main__":
    sys.exit(main())
