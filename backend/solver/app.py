"""fn-solver: Secret Santa matching (design §6.1, §5.2). Container image, no database access.

Input  {"mode": "initial" | "min_change", "participants": [pid, ...],
        "forbiddenEdges": [[giver, recipient], ...], "previous": {giver: recipient}?, "seed": int?}
Output {"status": "OPTIMAL", "assignment": {giver: recipient}, "changed": n, "solveMs": ms}
    or {"status": "INFEASIBLE", "solveMs": ms}
    or {"status": "ERROR", "error": "..."}   (bad input; never a guess)

The assignment is a permutation of the participants with no fixed point and no forbidden edge;
this is re-checked before returning. Inputs and outputs are never logged (only counts and timings).
"""

import json
import random
import time

import numpy as np
from scipy.optimize import linear_sum_assignment

MAX_PARTICIPANTS = 500


class BadInput(ValueError):
    pass


def _parse(event: dict) -> tuple[str, list[str], set[tuple[str, str]], dict[str, str], int | None]:
    mode = event.get("mode", "initial")
    if mode not in ("initial", "min_change"):
        raise BadInput("mode must be initial, min_change or relax")
    people = event.get("participants")
    if not isinstance(people, list) or not all(isinstance(p, str) and p for p in people):
        raise BadInput("participants must be a list of ids")
    if len(set(people)) != len(people) or len(people) > MAX_PARTICIPANTS:
        raise BadInput("participants must be unique and at most 500")
    known = set(people)
    forbidden = set()
    for edge in event.get("forbiddenEdges") or []:
        if not (isinstance(edge, (list, tuple)) and len(edge) == 2):
            raise BadInput("forbiddenEdges must be [giver, recipient] pairs")
        g, r = edge
        if g in known and r in known:  # edges involving non-participants are irrelevant
            forbidden.add((g, r))
    previous = event.get("previous") or {}
    if not isinstance(previous, dict):
        raise BadInput("previous must be an object")
    seed = event.get("seed")
    return mode, people, forbidden, previous, seed if isinstance(seed, int) else None


def is_valid(assignment: dict[str, str], people: list[str], forbidden: set[tuple[str, str]]) -> bool:
    return (set(assignment) == set(people) and sorted(assignment.values()) == sorted(people)
            and all(g != r and (g, r) not in forbidden for g, r in assignment.items()))


def solve(event: dict) -> dict:
    start = time.perf_counter()
    mode, people, forbidden, previous, seed = _parse(event)
    n = len(people)
    if n < 3:
        raise BadInput("at least 3 participants are needed")
    # a seed is only passed by tests; real draws use the OS CSPRNG
    rng = random.Random(seed) if seed is not None else random.SystemRandom()  # noqa: S311

    cost = np.empty((n, n))
    for i, g in enumerate(people):
        for j, r in enumerate(people):
            if i == j or (g, r) in forbidden:
                cost[i, j] = np.inf
            elif mode == "min_change":
                cost[i, j] = 0.0 if previous.get(g) == r else 1.0 + rng.random() * 0.01
            else:
                cost[i, j] = rng.random()

    def done(result: dict) -> dict:
        result["solveMs"] = int((time.perf_counter() - start) * 1000)
        return result

    try:
        rows, cols = linear_sum_assignment(cost)
    except ValueError:  # scipy: "cost matrix is infeasible" -> no perfect matching exists
        return done({"status": "INFEASIBLE"})
    if np.isinf(cost[rows, cols]).any():
        return done({"status": "INFEASIBLE"})

    assignment = {people[i]: people[j] for i, j in zip(rows, cols, strict=True)}
    if not is_valid(assignment, people, forbidden):  # defensive self-check; should never fail
        raise RuntimeError("solver produced an invalid assignment")
    changed = sum(1 for g, r in assignment.items() if previous.get(g) != r)
    return done({"status": "OPTIMAL", "assignment": assignment, "changed": changed})


def handler(event, context):
    try:
        event = event if isinstance(event, dict) else json.loads(event)
        if event.get("mode") == "relax":
            import relax  # CP-SAT is only loaded when needed (cold start)

            try:
                result = relax.solve(event)
            except relax.BadInput as exc:
                raise BadInput(str(exc)) from None
        else:
            result = solve(event)
    except BadInput as exc:
        result = {"status": "ERROR", "error": str(exc)}
    print(json.dumps({"level": "INFO", "message": "solve done", "status": result["status"],
                      "participants": len(event.get("participants") or []) if isinstance(event, dict) else None,
                      "solveMs": result.get("solveMs")}))
    return result
