"""Minimum relaxation of restrictions with CP-SAT (design §6.2).

Works on forbidden *edges* (giver -> recipient). Several restrictions can forbid the same edge
("A won't receive from C" and "C won't give to A"); relaxing that edge means relaxing all of
them, so it costs the number of restrictions on it. An edge with any locked restriction stays
forbidden: it gets no variable at all.

Input  {"mode": "relax", "participants": [pid...],
        "restrictions": [{"rkey", "owner", "giver", "recipient"}...], "locked": [rkey...],
        "timeLimitSeconds": 20, "maxSolutions": 20}
Output {"status": "OPTIMAL", "solutions": [{"rkeys": [...], "changes": n, "affected": m}...]}
     | {"status": "INFEASIBLE"}   proven: no valid draw even when relaxing everything allowed
     | {"status": "UNKNOWN"}      time limit hit; NEVER to be treated as infeasible
"""

import time
from collections import defaultdict

from ortools.sat.python import cp_model

MAX_SOLUTIONS = 20


class BadInput(ValueError):
    pass


def _parse(event: dict):
    people = event.get("participants")
    if not isinstance(people, list) or len(set(people)) != len(people) or len(people) < 3:
        raise BadInput("participants must be a list of at least 3 unique ids")
    known = set(people)
    locked = set(event.get("locked") or [])
    edges: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in event.get("restrictions") or []:
        fields = ("rkey", "owner", "giver", "recipient")
        if not isinstance(r, dict) or not all(isinstance(r.get(k), str) for k in fields):
            raise BadInput("restrictions need rkey, owner, giver and recipient")
        if {r["owner"], r["giver"], r["recipient"]} <= known and r["giver"] != r["recipient"]:
            edges[(r["giver"], r["recipient"])].append(r)
    limit = float(event.get("timeLimitSeconds") or 20)
    max_solutions = min(int(event.get("maxSolutions") or MAX_SOLUTIONS), MAX_SOLUTIONS)
    return people, edges, locked, limit, max_solutions


def solve(event: dict) -> dict:
    start = time.perf_counter()
    people, edges, locked, limit, max_solutions = _parse(event)
    deadline = start + limit

    def remaining() -> float:
        return max(0.05, deadline - time.perf_counter())

    def done(result: dict) -> dict:
        result["solveMs"] = int((time.perf_counter() - start) * 1000)
        return result

    hard = {e for e, rs in edges.items() if any(r["rkey"] in locked for r in rs)}
    relaxable = {e: rs for e, rs in edges.items() if e not in hard}

    m = cp_model.CpModel()
    x = {(g, r): m.new_bool_var(f"x_{i}_{j}")
         for i, g in enumerate(people) for j, r in enumerate(people)
         if g != r and (g, r) not in hard}
    for p in people:
        m.add_exactly_one(v for (g, _), v in x.items() if g == p)
        m.add_exactly_one(v for (_, r), v in x.items() if r == p)
    z = {e: m.new_bool_var(f"z_{k}") for k, e in enumerate(relaxable)}
    for e, ze in z.items():
        m.add_implication(x[e], ze)  # using a forbidden edge means relaxing it
    owners = sorted({r["owner"] for rs in relaxable.values() for r in rs})
    y = {p: m.new_bool_var(f"y_{k}") for k, p in enumerate(owners)}
    for e, ze in z.items():
        for p in {r["owner"] for r in relaxable[e]}:
            m.add_implication(ze, y[p])
    cost = sum(len(relaxable[e]) * ze for e, ze in z.items())
    affected = sum(y.values())

    def run(objective=None):
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = remaining()
        solver.parameters.num_workers = 8
        if objective is not None:
            m.minimize(objective)
        else:
            m.clear_objective()
        return solver, solver.solve(m)

    # pass 1: fewest restrictions relaxed
    s1, st1 = run(cost)
    if st1 == cp_model.INFEASIBLE:
        return done({"status": "INFEASIBLE"})
    if st1 != cp_model.OPTIMAL:
        return done({"status": "UNKNOWN"})
    c_star = int(round(s1.objective_value))
    m.add(cost == c_star)

    # pass 2: with that fixed, fewest distinct participants affected
    s2, st2 = run(affected)
    if st2 != cp_model.OPTIMAL:
        return done({"status": "UNKNOWN"})
    a_star = int(round(s2.objective_value))
    m.add(affected == a_star)

    # enumerate equally optimal relaxation sets with no-good cuts on z
    solutions, solver, status = [], s2, st2
    while True:
        chosen = [e for e, ze in z.items() if solver.value(ze)]
        rkeys = sorted(r["rkey"] for e in chosen for r in relaxable[e])
        solutions.append({"rkeys": rkeys, "changes": len(rkeys),
                          "affected": len({r["owner"] for e in chosen for r in relaxable[e]})})
        if len(solutions) >= max_solutions or not chosen:
            break
        m.add(sum(z[e] for e in chosen) <= len(chosen) - 1)
        solver, status = run()
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break  # no more (or out of time: the ones found are still optimal)
    return done({"status": "OPTIMAL", "solutions": solutions, "minimumChanges": c_star, "minimumAffected": a_star})
