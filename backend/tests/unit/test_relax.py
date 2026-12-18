"""CP-SAT relaxation (design §6.2, test plan §9.1): optimal, edge-aware, respects locks."""

import itertools
import random

import pytest
import relax

from tests.unit.test_solver import has_perfect_matching


def restriction(owner, giver, recipient):
    return {"rkey": f"{owner}#{giver}#{recipient}", "owner": owner, "giver": giver, "recipient": recipient}


def random_instance(rng: random.Random, n: int):
    people = [f"p{i}" for i in range(n)]
    rs = {}
    for owner in people:
        for _ in range(rng.randint(0, 3)):  # at most 3 per participant (fixed rule)
            other = rng.choice([p for p in people if p != owner])
            g, r = (owner, other) if rng.random() < 0.5 else (other, owner)
            rs[f"{owner}#{g}#{r}"] = restriction(owner, g, r)
    return people, list(rs.values())


def feasible_after(people, restrictions, relaxed: set[str]) -> bool:
    forbidden = {(r["giver"], r["recipient"]) for r in restrictions if r["rkey"] not in relaxed}
    return has_perfect_matching(people, forbidden)


def brute_force(people, restrictions, locked: set[str]):
    """(minimum restrictions to relax, minimum owners affected at that size) or None if impossible."""
    free = [r["rkey"] for r in restrictions if r["rkey"] not in locked]
    owner = {r["rkey"]: r["owner"] for r in restrictions}
    for k in range(len(free) + 1):
        best = None
        for subset in itertools.combinations(free, k):
            if feasible_after(people, restrictions, set(subset)):
                a = len({owner[x] for x in subset})
                best = a if best is None else min(best, a)
        if best is not None:
            return k, best
    return None


@pytest.mark.parametrize("seed", range(80))
def test_minimum_matches_brute_force(seed):
    rng = random.Random(seed)
    people, restrictions = random_instance(rng, rng.randint(3, 7))
    restrictions = restrictions[:10]  # keep brute force small
    locked = {r["rkey"] for r in restrictions if rng.random() < 0.2}
    out = relax.solve({"participants": people, "restrictions": restrictions, "locked": sorted(locked),
                       "timeLimitSeconds": 10})
    expected = brute_force(people, restrictions, locked)
    if expected is None:
        assert out["status"] == "INFEASIBLE"
        return
    assert out["status"] == "OPTIMAL"
    assert (out["minimumChanges"], out["minimumAffected"]) == expected
    seen = set()
    for sol in out["solutions"]:
        assert sol["changes"] == expected[0] and sol["affected"] == expected[1]
        assert not set(sol["rkeys"]) & locked, "a locked restriction was proposed"
        assert feasible_after(people, restrictions, set(sol["rkeys"])), "relaxation doesn't make a draw possible"
        key = tuple(sol["rkeys"])
        assert key not in seen
        seen.add(key)


def test_two_restrictions_on_the_same_edge_are_relaxed_together():
    # a, b, c: "c won't receive from a" and "a won't give to c" both forbid a -> c;
    # "a won't give to b" forbids a -> b, so a has no recipient.
    rs = [restriction("c", "a", "c"), restriction("a", "a", "c"), restriction("a", "a", "b")]
    out = relax.solve({"participants": ["a", "b", "c"], "restrictions": rs})
    assert out["status"] == "OPTIMAL" and out["minimumChanges"] == 1
    assert out["solutions"] == [{"rkeys": ["a#a#b"], "changes": 1, "affected": 1}]
    # lock the single restriction: now the double edge must go, both owners together
    out = relax.solve({"participants": ["a", "b", "c"], "restrictions": rs, "locked": ["a#a#b"]})
    assert out["status"] == "OPTIMAL"
    assert out["solutions"] == [{"rkeys": ["a#a#c", "c#a#c"], "changes": 2, "affected": 2}]


def test_everything_locked_is_proven_infeasible():
    rs = [restriction("a", "a", "b"), restriction("a", "a", "c")]
    out = relax.solve({"participants": ["a", "b", "c"], "restrictions": rs, "locked": ["a#a#b", "a#a#c"]})
    assert out["status"] == "INFEASIBLE"


def test_several_optimal_sets_are_enumerated():
    rs = [restriction("a", "a", "b"), restriction("a", "a", "c"), restriction("a", "a", "d")]  # a blocks all
    out = relax.solve({"participants": ["a", "b", "c", "d"], "restrictions": rs})
    assert out["status"] == "OPTIMAL" and len(out["solutions"]) == 3
    assert sorted(s["rkeys"][0] for s in out["solutions"]) == ["a#a#b", "a#a#c", "a#a#d"]


def test_restrictions_of_non_participants_are_ignored_and_bad_input_rejected():
    out = relax.solve({"participants": ["a", "b", "c"], "restrictions": [restriction("z", "a", "z")]})
    assert out["status"] == "OPTIMAL" and out["minimumChanges"] == 0
    with pytest.raises(relax.BadInput):
        relax.solve({"participants": ["a", "b"]})
