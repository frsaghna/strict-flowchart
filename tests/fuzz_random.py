"""Seeded random-program property test (stdlib only).
Usage: python3 tests/fuzz_random.py [cases] [workers]
Nests every block type to depth 4; verifier is scripts/verify.py,
independent of layout internals."""
import json
import random
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import flowchart as fc
from verify import verify


def gen(rng, depth, ctx, n):
    n[0] += 1
    i = n[0]
    kinds = ["process", "io", "predefined", "preparation", "return"]
    if depth < 4 and rng.random() < 0.55:
        kinds = ["if", "while", "for", "switch", "try", "parallel",
                 "do_while"]
    if "loop" in ctx:
        kinds += ["break", "continue"]
    if "switch" in ctx:
        kinds += ["break"]
    t = rng.choice(kinds)
    if t in ("process", "io", "predefined", "preparation"):
        return {"type": t, "label": f"s{i}"}
    if t == "return":
        return {"type": "return", "label": f"Return {i}"}
    if t in ("break", "continue"):
        return {"type": t}
    if t == "if":
        b = {"type": "if", "condition": f"c{i}?",
             "then": seq(rng, depth + 1, ctx, n)}
        if rng.random() < 0.5:
            b["else"] = seq(rng, depth + 1, ctx, n)
        return b
    if t == "while":
        b = {"type": "while", "condition": f"w{i}?",
             "body": seq(rng, depth + 1, ctx + ("loop",), n)}
        if rng.random() < 0.3:
            b["else"] = seq(rng, depth + 1, ctx, n)
        return b
    if t == "do_while":
        return {"type": "do_while", "condition": f"d{i}?",
                "body": seq(rng, depth + 1, ctx + ("loop",), n)}
    if t == "for":
        if rng.random() < 0.5:
            b = {"type": "for", "variable": f"v{i}",
                 "init": f"v{i} in xs", "condition": "more items?",
                 "body": seq(rng, depth + 1, ctx + ("loop",), n)}
        else:
            b = {"type": "for", "init": f"i{i}=0",
                 "condition": f"i{i}<3", "update": f"i{i}+=1",
                 "body": seq(rng, depth + 1, ctx + ("loop",), n)}
        if rng.random() < 0.3:
            b["else"] = seq(rng, depth + 1, ctx, n)
        return b
    if t == "switch":
        cases = [{"label": str(k),
                  "body": seq(rng, depth + 1, ctx + ("switch",), n)}
                 for k in range(rng.randint(1, 3))]
        b = {"type": "switch", "expression": f"x{i}", "cases": cases}
        if rng.random() < 0.5:
            b["default"] = seq(rng, depth + 1, ctx + ("switch",), n)
        return b
    if t == "try":
        b = {"type": "try", "try": seq(rng, depth + 1, ctx, n),
             "handlers": [{"label": "except E",
                           "body": seq(rng, depth + 1, ctx, n)}
                          for _ in range(rng.randint(1, 2))]}
        if rng.random() < 0.4:
            b["else"] = seq(rng, depth + 1, ctx, n)
        if rng.random() < 0.4:
            b["finally"] = seq(rng, depth + 1, ctx, n)
        return b
    return {"type": "parallel",
            "branches": [seq(rng, depth + 1, ctx, n) for _ in range(2)]}


def seq(rng, depth, ctx, n):
    return [gen(rng, depth, ctx, n) for _ in range(rng.randint(1, 2))]


def check(seed):
    rng = random.Random(seed)
    doc = {"body": seq(rng, 0, (), [0])}
    try:
        box = fc.build(doc)
        probs = verify(doc, box)
    except Exception as exc:  # valid input must never crash
        probs = [f"crash {type(exc).__name__}: {exc}"]
    return seed, probs, doc if probs else None


def shrink(doc):
    """Greedy: drop top-level statements while failure persists."""
    def fails(d):
        try:
            return bool(verify(d, fc.build(d)))
        except Exception:
            return True
    changed = True
    while changed and len(doc["body"]) > 1:
        changed = False
        for i in range(len(doc["body"])):
            cand = {"body": doc["body"][:i] + doc["body"][i + 1:]}
            if fails(cand):
                doc, changed = cand, True
                break
    return doc


if __name__ == "__main__":
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 10000
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    with Pool(workers) as pool:
        results = pool.map(check, range(cases), chunksize=50)
    fails = [(s, p, d) for s, p, d in results if p]
    print(f"{cases - len(fails)}/{cases} passed, {len(fails)} failures")
    for seed, probs, doc in fails[:5]:
        print(seed, probs[:3])
        Path(f"/tmp/fuzz-fail-{seed}.json").write_text(
            json.dumps(shrink(doc), indent=1))
        print(f"  shrunk: /tmp/fuzz-fail-{seed}.json")
    sys.exit(1 if fails else 0)
