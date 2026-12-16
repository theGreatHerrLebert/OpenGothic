"""Score the knowledge base tools against kb_eval.json (docs/plan-knowledge-base.md §8, A5).

Gates for the first slice: structured questions at precision and recall 1.0, lookups at recall@5 ≥ 0.8, every
negative case passes. Assertion questions are reported and must pass too. Deferred questions are skipped.

    python3 python/dm/kb_eval.py        # table and gates; exit code 1 when a gate fails
    python3 python/dm/kb_eval.py -v     # also what each failing question returned
"""

import json
import math
import pathlib
import sys

import kb_query

HERE = pathlib.Path(__file__).resolve().parent
EVAL = HERE / "kb_eval.json"
TOOLS = {"kb_place": kb_query.kb_place, "kb_search": kb_query.kb_search}
LOOKUP_GATE = 0.8


def bare(entity):
    return entity.split(":", 1)[1] if isinstance(entity, str) and ":" in entity else entity


def pr(found, gold):
    found, gold = set(found), set(gold)
    precision = len(found & gold) / len(found) if found else (1.0 if not gold else 0.0)
    recall = len(found & gold) / len(gold) if gold else 1.0
    return precision, recall


def object_match(found, gold):
    """Pairs of [kind, pos] that agree within 50 cm."""
    hits = 0
    for kind, pos in gold:
        if any(o["kind"] == kind and math.dist(o["pos"], pos) <= 50 for o in found):
            hits += 1
    extra = sum(1 for o in found if not any(o["kind"] == k and math.dist(o["pos"], p) <= 50 for k, p in gold))
    return (hits / (hits + extra) if hits + extra else 1.0), (hits / len(gold) if gold else 1.0)


def score_structured(q, answer):
    gold, problems, scores = q["gold"], [], {}
    sets = {"scheduled": [r["npc"] for r in answer.get("scheduled", [])],
            "possible": [(p["npc"], r["routine"]) for p in answer.get("possible", []) for r in p["routines"]],
            "unknown": [r["npc"] for r in answer.get("unknown", [])]}
    for name in ("scheduled", "possible", "unknown"):
        if name in gold:
            want = [tuple(g) if isinstance(g, list) else g for g in gold[name]]
            scores[name] = pr(sets[name], want)
    if "scheduled_includes" in gold:
        missing = set(gold["scheduled_includes"]) - set(sets["scheduled"])
        scores["scheduled_includes"] = (1.0, 0.0 if missing else 1.0)
    if "objects" in gold:
        scores["objects"] = object_match(answer.get("objects", []), gold["objects"])
    flat = [dict(r, npc=p["npc"]) for p in answer.get("possible", []) for r in p["routines"]]
    every = answer.get("scheduled", []) + flat + answer.get("unknown", [])
    settled = answer.get("scheduled", []) + answer.get("unknown", [])
    for absent in gold.get("absent", []):  # a pair: in no group; a bare id: neither scheduled nor unknown
        if isinstance(absent, list):
            appears = any(r["npc"] == absent[0] and r.get("routine") == absent[1] for r in every)
        else:
            appears = any(r["npc"] == absent for r in settled)
        if appears:
            problems.append(f"absent {absent} appears")
    for name, (p, r) in scores.items():
        if p < 1 or r < 1:
            problems.append(f"{name}: precision {p:.2f} recall {r:.2f}")
    return not problems, problems


def names_gold(result, gold_entities):
    """A gold entity as subject or object; a holder alone does not count."""
    return bool({bare(result["subject"]), bare(result["object"]) if isinstance(result["object"], str) else None}
                & set(gold_entities))


def score_lookup(q, answer):
    gold = q["gold"]
    for rank, result in enumerate(answer.get("results", [])[:5], 1):
        keys = {p.get("key") for p in result["provenance"]}
        if names_gold(result, gold["entities"]) and keys & set(gold["keys"]):
            return True, rank
    return False, None


def score_assertion(q, answer):
    gold = q["gold"]
    subject, predicate, obj = gold["relation"]
    want = {gold["assertion"]} if isinstance(gold["assertion"], str) else set(gold["assertion"])
    for result in answer.get("results", []):
        if bare(result["subject"]) == subject and result["predicate"] == predicate and \
                bare(result["object"] if isinstance(result["object"], str) else "") == obj:
            problems = []
            if result["assertion"] not in want:
                problems.append(f"assertion {result['assertion']}, want {sorted(want)}")
            if gold.get("holder") and bare(result.get("holder")) != gold["holder"]:
                problems.append(f"holder {result.get('holder')}, want {gold['holder']}")
            return not problems, problems
    return False, ["relation not among the results"]


def score_negative(q, answer):
    gold = q["gold"]
    if gold.get("abstain"):
        return not answer.get("results"), [f"{len(answer.get('results', []))} results instead of none"]
    if gold.get("not_applicable"):
        ok = answer.get("not_applicable") or not any(answer.get(k) for k in ("scheduled", "possible", "unknown"))
        return bool(ok), ["answered for the wrong world"]
    if "ambiguous" in gold:
        found = {bare(c["id"]) for c in answer.get("candidates", [])}
        missing = set(gold["ambiguous"]) - found
        return bool(answer.get("ambiguous")) and not missing, [f"ambiguous {answer.get('ambiguous')}, missing "
                                                               f"{sorted(missing)}"]
    if "no_scheduled_at" in gold:
        bad = [r for r in answer.get("results", []) if r["predicate"] == "scheduled_at" and
               bare(r["subject"]) == gold["no_scheduled_at"]]
        return not bad, ["returned as scheduled"]
    return False, ["unknown negative case"]


def run(questions=None, verbose=False, out=print, **tool_args):
    questions = questions or json.loads(EVAL.read_text(encoding="utf-8"))["questions"]
    rows, lookups, gates = [], [], {"structured": True, "lookup": True, "negative": True, "assertion": True}
    for q in questions:
        if q["kind"] == "deferred":
            rows.append((q["id"], "deferred", "skip", ""))
            continue
        answer = TOOLS[q["tool"]](**q["args"], **tool_args)
        if "error" in answer:  # an error fails its gate and counts as a lookup miss
            ok, detail = False, [answer["error"]]
            if q["kind"] == "lookup":
                lookups.append((False, None))
            else:
                gates["structured" if q["kind"] == "boundary" else q["kind"]] = False
        elif q["kind"] in ("structured", "boundary"):
            ok, detail = score_structured(q, answer)
            gates["structured"] &= ok
        elif q["kind"] == "lookup":
            ok, rank = score_lookup(q, answer)
            lookups.append((ok, rank))
            detail = [f"rank {rank}"] if ok else ["no hit in the first five"]
        elif q["kind"] == "assertion":
            ok, detail = score_assertion(q, answer)
            gates["assertion"] &= ok
        else:
            ok, detail = score_negative(q, answer)
            gates["negative"] &= ok
        rows.append((q["id"], q["kind"], "pass" if ok else "FAIL", "; ".join(detail) if not ok or q["kind"] ==
                     "lookup" else ""))
        if verbose and not ok:
            out(json.dumps(answer, ensure_ascii=False)[:1500])
    recall5 = sum(ok for ok, _ in lookups) / len(lookups) if lookups else 1.0
    mrr = sum(1 / rank for ok, rank in lookups if ok) / len(lookups) if lookups else 1.0
    gates["lookup"] = recall5 >= LOOKUP_GATE
    for row in rows:
        out(f"{row[0]:<24} {row[1]:<11} {row[2]:<5} {row[3]}")
    out(f"lookup recall@5 {recall5:.2f} (gate {LOOKUP_GATE}), MRR {mrr:.2f}")
    out("gates: " + ", ".join(f"{k} {'pass' if v else 'FAIL'}" for k, v in gates.items()))
    return gates, recall5, mrr


if __name__ == "__main__":
    gates, _, _ = run(verbose="-v" in sys.argv)
    sys.exit(0 if all(gates.values()) else 1)
