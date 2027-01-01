import json
import pathlib
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import flowchart as fc

EXAMPLES = Path(__file__).parent.parent / "examples"


def load(name):
    return json.loads((EXAMPLES / name).read_text())


class TestExamples(unittest.TestCase):
    def test_examples_valid_zero_crossings(self):
        for name in ("login.json", "loop-sum.json"):
            doc = load(name)
            errors, _ = fc.validate(doc)
            self.assertEqual(errors, [], name)
            box = fc.build(doc)
            self.assertEqual(fc.find_crossings(box), [], name)

    def test_svg_and_drawio_render(self):
        box = fc.build(load("login.json"))
        svg = fc.render_svg(box)
        self.assertIn("Mulai", svg)
        self.assertIn("Selesai", svg)
        ET.fromstring(fc.render_drawio(box))


class TestValidation(unittest.TestCase):
    def test_unknown_type_rejected(self):
        errors, _ = fc.validate({"body": [{"type": "kerangka", "label": "x"}]})
        self.assertTrue(errors)

    def test_if_without_then_rejected(self):
        errors, _ = fc.validate({"body": [{"type": "if", "condition": "x?"}]})
        self.assertTrue(errors)

    def test_empty_label_rejected(self):
        errors, _ = fc.validate({"body": [{"type": "process", "label": " "}]})
        self.assertTrue(errors)


class TestCrossingChecker(unittest.TestCase):
    def test_detects_crossing(self):
        box = fc.Box()
        box.edges = [fc.edge([(0, 0), (100, 0)]),
                     fc.edge([(50, -50), (50, 50)])]
        self.assertTrue(fc.find_crossings(box))

    def test_merge_junction_is_not_crossing(self):
        box = fc.Box()
        box.edges = [fc.edge([(0, 0), (0, 100)]),
                     fc.edge([(80, 50), (0, 50)])]
        self.assertEqual(fc.find_crossings(box), [])


class TestNested(unittest.TestCase):
    def test_nested_loops_and_ifs_no_crossing(self):
        doc = {"language": "en", "body": [
            {"type": "for", "init": "i = 0", "condition": "i < 10?",
             "update": "i = i + 1",
             "body": [
                 {"type": "while", "condition": "j < i?",
                  "body": [{"type": "if", "condition": "a[j] > x?",
                            "then": [{"type": "process", "label": "swap"}],
                            "else": [{"type": "process", "label": "skip"}]},
                           {"type": "process", "label": "j = j + 1"}]}]},
            {"type": "io", "label": "Output done"}]}
        errors, _ = fc.validate(doc)
        self.assertEqual(errors, [])
        self.assertEqual(fc.find_crossings(fc.build(doc)), [])


class TestLoopBackForm(unittest.TestCase):
    def test_one_arrow_enters_decision_from_top(self):
        doc = {"body": [{"type": "while", "condition": "i < n?",
                         "body": [{"type": "process", "label": "i = i + 1"}]}]}
        box = fc.build(doc)
        dia = next(s for s in box.shapes if s["kind"] == "decision")
        top = (dia["cx"], dia["cy"] - dia["h"] / 2)
        left_vertex = (dia["cx"] - dia["w"] / 2, dia["cy"])
        ends = [e["points"][-1] for e in box.edges]
        self.assertEqual(ends.count(top), 1)
        self.assertNotIn(left_vertex, ends)
        # loop-back joins the incoming flowline above the diamond
        joins = [e for e in box.edges
                 if len(e["points"]) > 2
                 and e["points"][-1][0] == dia["cx"]
                 and e["points"][-1][1] < top[1] - 10]
        self.assertTrue(joins and all(e["arrow"] for e in joins))


class TestIsoSymbols(unittest.TestCase):
    def test_loop_limit_style(self):
        doc = {"loop_style": "loop_limit", "body": [
            {"type": "for", "init": "i = 0", "condition": "i < n",
             "update": "i = i + 1",
             "body": [{"type": "process", "label": "total += i"}]}]}
        errors, _ = fc.validate(doc)
        self.assertEqual(errors, [])
        box = fc.build(doc)
        kinds = [s["kind"] for s in box.shapes]
        self.assertIn("loop_start", kinds)
        self.assertIn("loop_end", kinds)
        self.assertNotIn("decision", kinds)
        self.assertEqual(fc.find_crossings(box), [])
        fc.render_svg(box); fc.render_drawio(box)

    def test_parallel_and_preparation(self):
        doc = {"body": [
            {"type": "preparation", "label": "i = 0"},
            {"type": "parallel", "branches": [
                [{"type": "process", "label": "fetch A"}],
                [{"type": "process", "label": "fetch B"},
                 {"type": "io", "label": "Output B"}]]},
            {"type": "io", "label": "Output done"}]}
        errors, _ = fc.validate(doc)
        self.assertEqual(errors, [])
        box = fc.build(doc)
        self.assertEqual(fc.find_crossings(box), [])
        fc.render_svg(box); fc.render_drawio(box)

    def test_connector_must_pair(self):
        errors, _ = fc.validate({"body": [
            {"type": "connector", "label": "A"},
            {"type": "process", "label": "x"}]})
        self.assertTrue(any("connector" in e for e in errors))
        errors, _ = fc.validate({"body": [
            {"type": "connector", "label": "A"},
            {"type": "connector", "label": "A"}]})
        self.assertEqual(errors, [])


class TestFullFeature(unittest.TestCase):
    def test_switch_try_annotation_ellipsis(self):
        import json as _json
        doc = _json.loads(pathlib.Path(
            "examples/full-feature.json").read_text()) \
            if pathlib.Path("examples/full-feature.json").exists() else None
        if doc is None:
            self.skipTest("example missing")
        errors, _ = fc.validate(doc)
        self.assertEqual(errors, [])
        box = fc.build(doc)
        self.assertEqual(fc.find_crossings(box), [])
        self.assertTrue(fc.render_pdf(box).startswith(b"%PDF"))
        fc.render_svg(box); fc.render_drawio(box)

    def test_break_continue_validation(self):
        errors, _ = fc.validate({"body": [{"type": "break"}]})
        self.assertTrue(any("break outside" in e for e in errors))
        doc = {"body": [{"type": "while", "condition": "x", "body": [
            {"type": "if", "condition": "y",
             "then": [{"type": "break"}]},
            {"type": "process", "label": "z"}]}]}
        errors, _ = fc.validate(doc)
        self.assertEqual(errors, [])
        self.assertEqual(fc.find_crossings(fc.build(doc)), [])

    def test_from_python(self):
        import subprocess, sys, json as _json, tempfile, os
        code = ("def f(n):\n    total = 0\n"
                "    for i in range(n):\n"
                "        if i == 3:\n            continue\n"
                "        total += i\n"
                "    print(total)\n    return total\n")
        with tempfile.NamedTemporaryFile("w", suffix=".py",
                                         delete=False) as fh:
            fh.write(code); path = fh.name
        try:
            out = subprocess.run(
                [sys.executable, "scripts/from_python.py", path,
                 "--function", "f"], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            doc = _json.loads(out.stdout)
            errors, _ = fc.validate(doc)
            self.assertEqual(errors, [])
            self.assertEqual(fc.find_crossings(fc.build(doc)), [])
        finally:
            os.unlink(path)


class TestConstantTrueLoop(unittest.TestCase):
    def labels(self, box):
        return [" ".join(s["lines"]) for s in box.shapes]

    def test_while_true_break_no_diamond(self):
        doc = {"body": [{"type": "while", "condition": "True", "body": [
            {"type": "io", "label": "Input x"},
            {"type": "if", "condition": "x = 0?",
             "then": [{"type": "break"}]}]},
            {"type": "io", "label": "Output x"}]}
        box = fc.build(doc)
        self.assertNotIn("True", self.labels(box))
        self.assertNotIn("break", self.labels(box))
        self.assertEqual(fc.find_crossings(box), [])

    def test_while_true_break_and_continue(self):
        doc = {"body": [{"type": "while", "condition": "1", "body": [
            {"type": "if", "condition": "x < 0?",
             "then": [{"type": "continue"}]},
            {"type": "if", "condition": "x = 0?",
             "then": [{"type": "break"}]},
            {"type": "process", "label": "total += x"}]}]}
        box = fc.build(doc)
        self.assertNotIn("continue", self.labels(box))
        self.assertNotIn("break", self.labels(box))
        self.assertEqual(fc.find_crossings(box), [])

    def test_while_true_no_break_unreachable(self):
        doc = {"body": [{"type": "while", "condition": "True", "body": [
            {"type": "process", "label": "tick"}]},
            {"type": "process", "label": "after"}]}
        errors, warnings = fc.validate(doc)
        self.assertEqual(errors, [])
        self.assertTrue(any("unreachable" in w for w in warnings))
        box = fc.build(doc)
        self.assertNotIn("after", self.labels(box))  # not drawn

    def test_nested_while_true(self):
        doc = {"body": [{"type": "while", "condition": "True", "body": [
            {"type": "while", "condition": "True", "body": [
                {"type": "if", "condition": "a?",
                 "then": [{"type": "break"}]}]},
            {"type": "if", "condition": "b?",
             "then": [{"type": "break"}]}]}]}
        box = fc.build(doc)
        self.assertNotIn("break", self.labels(box))
        self.assertEqual(fc.find_crossings(box), [])

    def test_trapped_flow_omits_end_and_warns(self):
        doc = {"body": [{"type": "while", "condition": "True", "body": [
            {"type": "io", "label": "Output running"}]},
            {"type": "io", "label": "Output unreachable"}]}
        errors, warnings = fc.validate(doc)
        self.assertEqual(errors, [])
        self.assertTrue(any("infinite loop" in w for w in warnings))
        self.assertTrue(any("unreachable" in w for w in warnings))
        self.assertNotIn("Selesai", self.labels(fc.build(doc)))

    def test_for_tuple_target_assign_next(self):
        doc = {"body": [{"type": "for", "variable": "k, v",
                         "init": "k, v in data.items()",
                         "condition": "masih ada item",
                         "body": [{"type": "process",
                                   "label": "total += v"}]}]}
        box = fc.build(doc)
        self.assertIn("k, v = next item", self.labels(box))
        self.assertEqual(fc.find_crossings(box), [])

    def test_continue_inside_for_returns_to_check(self):
        doc = {"body": [{"type": "for", "variable": "i",
                         "init": "i in range(3)",
                         "condition": "masih ada item",
                         "body": [
                             {"type": "if", "condition": "i = 1?",
                              "then": [{"type": "continue"}]},
                             {"type": "io", "label": "Output i"}]}]}
        box = fc.build(doc)
        self.assertIn("i = next item", self.labels(box))
        # continue lands above the decision diamond, before assign-next
        dia = [s for s in box.shapes
               if s["lines"] == ["masih ada item"]][0]
        assign = [s for s in box.shapes
                  if s["lines"] == ["i = next item"]][0]
        self.assertLess(dia["cy"], assign["cy"])
        self.assertEqual(fc.find_crossings(box), [])

    def test_for_else_break_bypasses_else(self):
        doc = {"body": [{"type": "for", "variable": "i",
                         "init": "i in data",
                         "condition": "masih ada item",
                         "body": [{"type": "if", "condition": "i = 9?",
                                   "then": [{"type": "break"}]}],
                         "else": [{"type": "io",
                                   "label": "Output not found"}]},
                        {"type": "io", "label": "Output done"}]}
        box = fc.build(doc)
        labels = self.labels(box)
        self.assertIn("Output not found", labels)
        # break in-connector sits below the else body, above done
        els = [s for s in box.shapes
               if s["lines"] == ["Output not found"]][0]
        done = [s for s in box.shapes
                if s["lines"] == ["Output done"]][0]
        self.assertLess(els["cy"], done["cy"])
        self.assertEqual(fc.find_crossings(box), [])

    def test_no_arrowhead_on_pass_through_point(self):
        import json as _json
        doc = _json.loads(pathlib.Path(
            "examples/kaf/find.json").read_text())
        box = fc.build(doc)
        starts = {}
        for e in box.edges:
            starts.setdefault(e["points"][0], []).append(e)
        for e in box.edges:
            if not e.get("arrow", True):
                continue
            pt = e["points"][-1]
            symbol = any(abs(pt[0] - s["cx"]) <= s["w"] / 2
                         and abs(pt[1] - s["cy"]) <= s["h"] / 2
                         for s in box.shapes)
            continuing = starts.get(pt, [])
            self.assertFalse(
                len(continuing) == 1 and not symbol,
                f"arrowhead on pass-through point {pt}")
        self.assertNotIn("continue", self.labels(box))
        self.assertNotIn("break", self.labels(box))

    def test_ordinary_while_unchanged(self):
        doc = {"body": [{"type": "while", "condition": "x > 0", "body": [
            {"type": "process", "label": "x = x - 1"}]}]}
        box = fc.build(doc)
        self.assertIn("x > 0", self.labels(box))
        edge_labels = [e.get("label") for e in box.edges]
        self.assertIn("No", edge_labels)
        self.assertIn("Yes", edge_labels)
        self.assertEqual(fc.find_crossings(box), [])


class TestIsoRoutingRules(unittest.TestCase):
    def labels(self, box):
        return [" ".join(s["lines"]) for s in box.shapes]

    def test_decision_single_entry_exits_labelled(self):
        doc = {"body": [{"type": "while", "condition": "x > 0", "body": [
            {"type": "if", "condition": "x = 1?",
             "then": [{"type": "break"}]},
            {"type": "if", "condition": "x = 2?",
             "then": [{"type": "continue"}]},
            {"type": "process", "label": "x = x - 1"}]}]}
        box = fc.build(doc)
        for dia in [s for s in box.shapes if s["kind"] == "decision"]:
            top = (dia["cx"], dia["cy"] - dia["h"] / 2)
            entries = [e for e in box.edges if e["points"][-1] == top]
            self.assertEqual(len(entries), 1)
        labels = [e.get("label") for e in box.edges]
        self.assertIn("Yes", labels); self.assertIn("No", labels)
        self.assertNotIn("break", self.labels(box))
        self.assertNotIn("continue", self.labels(box))
        self.assertEqual(fc.find_crossings(box), [])

    def test_connector_ids_pair_and_reason_reported(self):
        doc = {"max_line_length": 10,
               "body": [{"type": "while", "condition": "True", "body": [
                   {"type": "if", "condition": "x?",
                    "then": [{"type": "break"}]},
                   {"type": "if", "condition": "y?",
                    "then": [{"type": "continue"}]}]}]}
        box = fc.build(doc)
        self.assertTrue(box.connector_reasons)
        for label in ("B1", "C1"):
            self.assertEqual(self.labels(box).count(label), 2)

    def test_empty_collection_path(self):
        import json as _json
        doc = _json.loads(pathlib.Path(
            "examples/kaf/find.json").read_text())
        box = fc.build(doc)
        self.assertIn("Mulai find(pairs)", self.labels(box))
        self.assertIn('Output "not found"', self.labels(box))
        tidak = [e for e in box.edges if e.get("label") == "Tidak"]
        self.assertTrue(tidak)
        self.assertEqual(fc.find_crossings(box), [])


class TestRoutingFixes(unittest.TestCase):
    def labels(self, box):
        return [" ".join(s["lines"]) for s in box.shapes]

    def test_no_merge_staircase_in_find(self):
        import json as _json
        doc = _json.loads(pathlib.Path(
            "examples/kaf/find.json").read_text())
        box = fc.build(doc)
        for e in box.edges:
            pts = e["points"]
            horizontals = [1 for a, b in zip(pts, pts[1:])
                           if a[1] == b[1] and a[0] != b[0]]
            # loop-back path: one horizontal at final level + junction
            self.assertLessEqual(len(horizontals), 2, pts)
        self.assertEqual(fc.find_crossings(box), [])

    def test_shared_lane_upward_arrow(self):
        import json as _json
        doc = _json.loads(pathlib.Path(
            "examples/kaf/find.json").read_text())
        box = fc.build(doc)
        mids = [m for e in box.edges for m in e.get("mid_arrows", [])]
        self.assertTrue(any(d == "up" for _, _, d in mids))

    def test_connector_fallback_per_jump(self):
        doc = {"max_line_length": 10,
               "body": [{"type": "while", "condition": "True", "body": [
                   {"type": "if", "condition": "x?",
                    "then": [{"type": "break"}]}]}]}
        box = fc.build(doc)
        self.assertEqual(self.labels(box).count("B1"), 2)
        self.assertEqual(len(box.connector_reasons), 1)
        self.assertIn("break", box.connector_reasons[0])

    def test_length_limit_disabled_by_default(self):
        doc = {"body": [{"type": "while", "condition": "True", "body": [
            {"type": "process", "label": "a"}] * 30 + [
            {"type": "if", "condition": "x?",
             "then": [{"type": "continue"}]}]}]}
        box = fc.build(doc)
        self.assertEqual(box.connector_reasons, [])


class TestProcessCase(unittest.TestCase):
    def test_connector_pairs_exactly_twice(self):
        import json as _json
        doc = _json.loads(pathlib.Path(
            "examples/kaf/process.json").read_text())
        box = fc.build(doc)
        labels = [" ".join(s["lines"]) for s in box.shapes]
        self.assertEqual(box.connector_reasons, [])
        self.assertFalse(any(l.startswith("B") for l in labels))
        self.assertEqual(fc.find_crossings(box), [])
        self.assertIn("Mulai process(batches, limit)", labels)


class TestGeometry(unittest.TestCase):
    def process_box(self):
        import json as _json
        doc = _json.loads(pathlib.Path(
            "examples/kaf/process.json").read_text())
        return fc.build(doc)

    def test_no_line_touches_unconnected_symbol(self):
        box = self.process_box()
        for e in box.edges:
            for a, b in zip(e["points"], e["points"][1:]):
                for sh in box.shapes:
                    x1, x2 = sh["cx"]-sh["w"]/2, sh["cx"]+sh["w"]/2
                    y1, y2 = sh["cy"]-sh["h"]/2, sh["cy"]+sh["h"]/2
                    # segment intersects closed bbox?
                    if a[0] == b[0]:
                        hit = x1 <= a[0] <= x2 and \
                            max(min(a[1], b[1]), y1) <= \
                            min(max(a[1], b[1]), y2)
                    else:
                        hit = y1 <= a[1] <= y2 and \
                            max(min(a[0], b[0]), x1) <= \
                            min(max(a[0], b[0]), x2)
                    if not hit:
                        continue
                    # connected if an endpoint lies on symbol boundary
                    def on_boundary(p):
                        return (x1 <= p[0] <= x2 and p[1] in (y1, y2)) or \
                               (y1 <= p[1] <= y2 and p[0] in (x1, x2))
                    connected = on_boundary(e["points"][0]) or \
                        on_boundary(e["points"][-1])
                    self.assertTrue(
                        connected,
                        f"line {e['points']} touches {sh['lines']}")

    def test_no_dangling_segment(self):
        box = self.process_box()
        for e in box.edges:
            pts = e["points"]
            for i in range(1, len(pts) - 1):
                # direction reversal = dangling overshoot
                d1 = (pts[i][0]-pts[i-1][0], pts[i][1]-pts[i-1][1])
                d2 = (pts[i+1][0]-pts[i][0], pts[i+1][1]-pts[i][1])
                self.assertFalse(
                    d1[0]*d2[0] < 0 or d1[1]*d2[1] < 0,
                    f"dangling reversal in {pts}")


    def test_switch_break_reaches_statement_after(self):
        # Regression seed 600: case breaks, default returns, so the
        # statement after the switch is reachable via the break.
        doc = json.loads((pathlib.Path(__file__).parent.parent /
                          "examples/regressions/seed-600.json")
                         .read_text())
        box = fc.build(doc)
        labels = [" ".join(sh["lines"]) for sh in box.shapes]
        self.assertIn("s4", labels)


if __name__ == "__main__":
    unittest.main()


class TestKafRound2(unittest.TestCase):
    def _segments(self, box):
        segs = []
        for e in box.edges:
            pts = e["points"]
            for a, b in zip(pts, pts[1:]):
                if a != b:
                    segs.append((a, b))
        return segs

    def test_no_opposite_flow_shares_segment_all_examples(self):
        docs = [json.loads(p.read_text())
                for p in sorted(EXAMPLES.rglob("*.json"))]
        docs.append({"body": [
            {"type": "for", "init": "i = 0", "condition": "i < 10",
             "update": "i += 1", "body": [
                 {"type": "if", "condition": "i == 5",
                  "then": [{"type": "continue"}]},
                 {"type": "io", "label": "Output i"}]}]})
        for doc in docs:
            box = fc.build(doc)
            segs = self._segments(box)
            for (a, b) in segs:
                for (c, d) in segs:
                    # collinear overlap, opposite direction
                    if a[0] == b[0] == c[0] == d[0] and \
                            (b[1] - a[1]) * (d[1] - c[1]) < 0:
                        lo = max(min(a[1], b[1]), min(c[1], d[1]))
                        hi = min(max(a[1], b[1]), max(c[1], d[1]))
                        self.assertLessEqual(
                            hi - lo, 0,
                            f"opposite vertical share x={a[0]} {lo}-{hi}")
                    if a[1] == b[1] == c[1] == d[1] and \
                            (b[0] - a[0]) * (d[0] - c[0]) < 0:
                        lo = max(min(a[0], b[0]), min(c[0], d[0]))
                        hi = min(max(a[0], b[0]), max(c[0], d[0]))
                        self.assertLessEqual(
                            hi - lo, 0,
                            f"opposite horizontal share y={a[1]} {lo}-{hi}")

    def test_parser_try_except_else_with(self):
        import from_python as fp
        import ast
        code = ("try:\n    x = int(s)\nexcept ValueError:\n    x = 0\n"
                "except TypeError as e:\n    x = -1\nelse:\n    print(x)\n"
                "finally:\n    print('done')\n"
                "with open('f') as fh:\n    data = fh.read()\n")
        body = fp.convert_body(ast.parse(code).body, code.splitlines())
        try_blk = body[0]
        self.assertEqual(len(try_blk["handlers"]), 2)
        self.assertIn("ValueError", try_blk["handlers"][0]["label"])
        self.assertIn("TypeError", try_blk["handlers"][1]["label"])
        self.assertTrue(try_blk.get("else"))
        labels = json.dumps(body)
        self.assertIn("data = fh.read()", labels)

    def test_parser_unsupported_errors_with_line(self):
        import from_python as fp
        import ast
        code = "x = 1\nclass Foo:\n    pass\n"
        with self.assertRaises(ValueError) as cm:
            fp.convert_body(ast.parse(code).body, code.splitlines())
        self.assertIn("line 2", str(cm.exception))

    def test_connector_entry_points_at_centre(self):
        doc = {"jump_style": "connector", "body": [
            {"type": "while", "condition": "x > 0", "body": [
                {"type": "if", "condition": "x == 1",
                 "then": [{"type": "break"}]},
                {"type": "process", "label": "x -= 1"}]}]}
        box = fc.build(doc)
        conns = [s for s in box.shapes if s["kind"] == "connector"]
        self.assertTrue(conns)
        for s in conns:
            entries = [e for e in box.edges
                       if abs(e["points"][-1][0] - s["cx"]) < 1
                       and abs(e["points"][-1][1] - s["cy"]) < 1]
            exits = [e for e in box.edges
                     if abs(e["points"][0][0] - s["cx"]) < 1
                     and abs(e["points"][0][1] - s["cy"]) < 1]
            self.assertTrue(entries or exits,
                            f"no line reaches centre of {s['lines']}")

    def test_annotation_open_bracket_and_ellipsis_no_arrow(self):
        doc = {"body": [
            {"type": "process", "label": "x = 1",
             "annotation": "note here"},
            {"type": "ellipsis"},
            {"type": "process", "label": "y = 2"}]}
        box = fc.build(doc)
        svg = fc.render_svg(box)
        self.assertIn("M", svg)
        ell = [s for s in box.shapes if s["kind"] == "ellipsis"][0]
        into = [e for e in box.edges
                if abs(e["points"][-1][1] - (ell["cy"] - ell["h"] / 2)) < 1]
        self.assertTrue(into)
        self.assertFalse(any(e.get("arrow", True) for e in into))


class TestPropertyGuarantees(unittest.TestCase):
    def test_switch_case_returns_then_statement(self):
        from verify import verify
        doc = {"body": [
            {"type": "switch", "expression": "x", "cases": [
                {"label": "1", "body": [
                    {"type": "return", "label": "Return 1"}]},
                {"label": "2", "body": [
                    {"type": "process", "label": "y = 2"}]}],
             "default": [{"type": "process", "label": "y = 0"}]},
            {"type": "process", "label": "after"}]}
        self.assertEqual(verify(doc, fc.build(doc)), [])

    def test_all_examples_verify(self):
        from verify import verify
        for path in sorted(EXAMPLES.rglob("*.json")):
            doc = json.loads(path.read_text())
            self.assertEqual(verify(doc, fc.build(doc)), [], str(path))

    def test_parser_kwargs_guard_and_skipped(self):
        import ast
        import from_python as fp
        code = ("match x:\n    case 1 if x > 0:\n        f(a, k=2, **kw)\n"
                "    case _:\n        pass\n")
        body = fp.convert_body(ast.parse(code).body, code.splitlines())
        text = json.dumps(body)
        self.assertIn("1 if x > 0", text)
        self.assertIn("k=2", text)
        self.assertIn("**kw", text)


class TestExecutionPathGraph(unittest.TestCase):
    """verify() must reject charts whose drawn execution paths do not
    match the JSON control flow, not just geometrically bad charts."""

    def assertGraphMismatch(self, doc, box):
        from verify import verify
        problems = verify(doc, box)
        self.assertTrue(
            any(p.startswith("graph") and "mismatch" in p
                for p in problems),
            problems)

    def test_swapped_branches_rejected(self):
        doc = {"body": [{"type": "if", "condition": "ok?",
                         "then": [{"type": "process", "label": "yes path"}],
                         "else": [{"type": "process", "label": "no path"}]}]}
        box = fc.build(doc)
        for e in box.edges:
            if e.get("label") == "Yes":
                e["label"] = "No"
            elif e.get("label") == "No":
                e["label"] = "Yes"
        self.assertGraphMismatch(doc, box)

    def test_redirected_loopback_rejected(self):
        doc = {"body": [{"type": "while", "condition": "again?",
                         "body": [{"type": "process", "label": "work"}]},
                        {"type": "process", "label": "done"}]}
        box = fc.build(doc)
        dia = [s for s in box.shapes if s["kind"] == "decision"][0]
        done = [s for s in box.shapes
                if s["lines"] == ["done"]][0]
        # loop-back: the edge ending on the incoming line above the
        # diamond; redirect its end onto the "done" symbol instead
        loopback = [e for e in box.edges
                    if abs(e["points"][-1][0] - dia["cx"]) < 1
                    and e["points"][-1][1] < dia["cy"] - dia["h"] / 2
                    and len(e["points"]) > 2][0]
        loopback["points"][-1] = (done["cx"], done["cy"] - done["h"] / 2)
        self.assertGraphMismatch(doc, box)

    def test_wrong_connector_id_rejected(self):
        doc = {"jump_style": "connector",
               "body": [{"type": "while", "condition": "again?",
                         "body": [{"type": "if", "condition": "stop?",
                                   "then": [{"type": "break"}]}]},
                        {"type": "process", "label": "done"}]}
        box = fc.build(doc)
        conns = [s for s in box.shapes if s["kind"] == "connector"]
        self.assertGreaterEqual(len(conns), 2)
        conns[0]["lines"] = ["BX"]
        self.assertGraphMismatch(doc, box)

    def test_missing_line_rejected_by_graph_check(self):
        doc = {"body": [{"type": "process", "label": "first"},
                        {"type": "process", "label": "second"}]}
        box = fc.build(doc)
        first = [s for s in box.shapes if s["lines"] == ["first"]][0]
        box.edges = [e for e in box.edges
                     if not (abs(e["points"][0][0] - first["cx"]) < 1
                             and abs(e["points"][0][1]
                                     - (first["cy"] + first["h"] / 2)) < 1)]
        self.assertGraphMismatch(doc, box)


class TestVerifyBeforeWrite(unittest.TestCase):
    """Fault injection: a corrupted built chart must produce no file
    (and not truncate existing outputs) at either entry point."""

    def _corrupt_build(self):
        real_build = fc.build

        def bad_build(doc):
            box = real_build(doc)
            # swap Yes/No: drawn paths no longer match the JSON
            for e in box.edges:
                if e.get("label") == "Yes":
                    e["label"] = "No"
                elif e.get("label") == "No":
                    e["label"] = "Yes"
            return box

        return real_build, bad_build

    def test_flowchart_main_writes_nothing_on_verify_failure(self):
        import contextlib
        import io
        import tempfile
        doc = {"body": [{"type": "if", "condition": "ok?",
                         "then": [{"type": "process", "label": "yes path"}],
                         "else": [{"type": "process", "label": "no path"}]}]}
        real_build, bad_build = self._corrupt_build()
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / "in.json"
            src.write_text(json.dumps(doc))
            outs = [td / n for n in ("o.svg", "o.pdf", "o.drawio")]
            for o in outs:
                o.write_text("sentinel")
            fc.build = bad_build
            try:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = fc.main([str(src), "--svg", str(outs[0]),
                                  "--pdf", str(outs[1]),
                                  "--drawio", str(outs[2])])
            finally:
                fc.build = real_build
            self.assertNotEqual(rc, 0)
            for o in outs:
                self.assertEqual(o.read_text(), "sentinel")
            self.assertIn("verification failed", err.getvalue())
            self.assertIn("yes path", err.getvalue())  # reproduce JSON

    def test_cli_main_writes_nothing_on_verify_failure(self):
        import contextlib
        import io
        import tempfile
        import cli
        real_build, bad_build = self._corrupt_build()
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / "in.py"
            src.write_text("if ok:\n    x = 1\nelse:\n    x = 2\n")
            outs = [td / n for n in ("o.svg", "o.pdf", "o.drawio",
                                     "o.json")]
            for o in outs:
                o.write_text("sentinel")
            cli.fc.build = bad_build
            try:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = cli.main([str(src), "--svg", str(outs[0]),
                                   "--pdf", str(outs[1]),
                                   "--drawio", str(outs[2]),
                                   "--json", str(outs[3])])
            finally:
                cli.fc.build = real_build
            self.assertNotEqual(rc, 0)
            for o in outs:
                self.assertEqual(o.read_text(), "sentinel")
            self.assertIn("verification failed", err.getvalue())
            self.assertIn("x = 1", err.getvalue())  # reproduce JSON


class TestParserNoSilentDrops(unittest.TestCase):
    def _body(self, code):
        import ast
        import from_python as fp
        return fp.convert_body(ast.parse(code).body, code.splitlines())

    def test_kwargs_assignment_and_print_kept(self):
        text = json.dumps(self._body(
            "x = f(a, k=2, **kw)\nprint(y, sep=',', end='!')\n"))
        self.assertIn("k=2", text)
        self.assertIn("**kw", text)
        self.assertIn("sep=','", text)
        self.assertIn("end='!'", text)

    def test_input_prompt_and_kwargs_kept(self):
        text = json.dumps(self._body(
            "x = int(input(prompt='Name? '))\ny = input('Age? ')\n"))
        self.assertIn("prompt='Name? '", text)
        self.assertIn("Age? ", text)

    def test_guarded_wildcard_case_not_dropped(self):
        body = self._body("match x:\n    case _ if x > 0:\n"
                          "        f()\n    case _:\n        g()\n")
        text = json.dumps(body)
        self.assertIn("_ if x > 0", text)
        self.assertIn("f()", text)
        self.assertIn("g()", text)

    def test_capture_guard_case_not_dropped(self):
        body = self._body("match x:\n    case y if y > 0:\n"
                          "        f(y)\n    case _:\n        g()\n")
        text = json.dumps(body)
        self.assertIn("y if y > 0", text)
        self.assertIn("f(y)", text)

    def test_module_defs_reported_skipped(self):
        import ast
        import from_python as fp
        code = "def f():\n    pass\nclass C:\n    pass\nx = 1\n"
        body, skipped = fp.convert_module(ast.parse(code),
                                          code.splitlines())
        self.assertEqual([b["label"] for b in body], ["x = 1"])
        self.assertIn("function f at line 1", skipped)
        self.assertIn("class C at line 3", skipped)

    def test_module_skip_note_on_stderr(self):
        import contextlib
        import io
        import tempfile
        import from_python as fp
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "mod.py"
            src.write_text("def f():\n    pass\nx = 1\n")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = fp.main([str(src)])
            self.assertEqual(rc, 0)
            self.assertIn("skipped function f at line 1", err.getvalue())
            self.assertIn("x = 1", out.getvalue())

    def test_nested_def_and_class_rejected_with_line(self):
        import ast
        import from_python as fp
        for code in ("def f():\n    def g():\n        pass\n",
                     "def f():\n    class C:\n        pass\n"):
            tree = ast.parse(code)
            with self.assertRaises(ValueError) as cm:
                fp.convert_body(tree.body[0].body, code.splitlines())
            self.assertIn("line 2", str(cm.exception))

    def test_function_params_rendered_in_full(self):
        import ast
        import from_python as fp
        code = "def f(a, /, b=1, *args, c, **kw):\n    pass\n"
        doc = fp.function_doc(ast.parse(code), code.splitlines(),
                              "f", "en")
        self.assertEqual(doc["start"],
                         "Start f(a, /, b=1, *args, c, **kw)")

    def test_decorated_function_rejected_with_line(self):
        import ast
        import from_python as fp
        code = "@wrap\ndef f():\n    pass\n"
        with self.assertRaises(ValueError) as cm:
            fp.function_doc(ast.parse(code), code.splitlines(), "f", "en")
        self.assertIn("line 1", str(cm.exception))
