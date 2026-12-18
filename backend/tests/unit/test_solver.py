"""Solver properties (design §9.1): valid perfect matchings, honest infeasibility, minimum change."""

import importlib.util
import random

import pytest

from tests.conftest import BACKEND

_spec = importlib.util.spec_from_file_location("solver_app", BACKEND / "solver" / "app.py")
solver = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(solver)


def has_perfect_matching(people: list[str], forbidden: set) -> bool:
    """Independent check (Kuhn's augmenting paths) that some valid assignment exists."""
    match_of_recipient: dict[str, str] = {}

    def try_assign(giver: str, seen: set) -> bool:
        for r in people:
            if r == giver or (giver, r) in forbidden or r in seen:
                continue
            seen.add(r)
            if r not in match_of_recipient or try_assign(match_of_recipient[r], seen):
                match_of_recipient[r] = giver
                return True
        return False

    return all(try_assign(g, set()) for g in people)


def random_instance(rng: random.Random, n: int, density: float):
    people = [f"p{i:03d}" for i in range(n)]
    forbidden = {(g, r) for g in people for r in people if g != r and rng.random() < density}
    return people, forbidden


@pytest.mark.parametrize("seed", range(120))
def test_random_instances_are_valid_or_truly_infeasible(seed):
    rng = random.Random(seed)
    n = rng.randint(3, 60)
    density = rng.choice([0.0, 0.05, 0.2, 0.5, 0.8, 0.95])
    people, forbidden = random_instance(rng, n, density)
    out = solver.solve({"mode": "initial", "participants": people, "forbiddenEdges": [list(e) for e in forbidden],
                        "seed": seed})
    if out["status"] == "OPTIMAL":
        assert solver.is_valid(out["assignment"], people, forbidden)
    else:
        assert out["status"] == "INFEASIBLE"
        assert not has_perfect_matching(people, forbidden), "solver claimed infeasible but a matching exists"


def test_known_infeasible_instance():
    # with three people, everyone refusing to give to "c" leaves "c" without a giver
    out = solver.solve({"participants": ["a", "b", "c"], "forbiddenEdges": [["a", "c"], ["b", "c"]]})
    assert out["status"] == "INFEASIBLE" and "assignment" not in out


def test_draws_are_random_without_a_seed():
    people = [f"p{i}" for i in range(8)]
    seen = {tuple(sorted(solver.solve({"participants": people})["assignment"].items())) for _ in range(30)}
    assert len(seen) > 5


def _withdraw_case(seed: int, n: int, density: float):
    rng = random.Random(seed)
    people, forbidden = random_instance(rng, n, density)
    first = solver.solve({"participants": people, "forbiddenEdges": [list(e) for e in forbidden], "seed": seed})
    if first["status"] != "OPTIMAL":
        return None
    previous = first["assignment"]
    gone = rng.choice(people)
    remaining = [p for p in people if p != gone]
    return previous, gone, remaining, forbidden


@pytest.mark.parametrize("seed", range(60))
def test_min_change_keeps_every_unaffected_pair_when_possible(seed):
    case = _withdraw_case(seed, n=random.Random(seed).randint(4, 60), density=0.1)
    if case is None:
        pytest.skip("random instance infeasible")
    previous, gone, remaining, forbidden = case
    giver_of_gone = next(g for g, r in previous.items() if r == gone)
    recipient_of_gone = previous[gone]
    out = solver.solve({"mode": "min_change", "participants": remaining, "previous": previous,
                        "forbiddenEdges": [list(e) for e in forbidden], "seed": seed})
    assert out["status"] == "OPTIMAL"
    assert solver.is_valid(out["assignment"], remaining, forbidden)
    if giver_of_gone != recipient_of_gone and (giver_of_gone, recipient_of_gone) not in forbidden:
        # the giver who lost a recipient takes over the withdrawn person's recipient; nobody else changes
        assert out["changed"] == 1
        assert out["assignment"][giver_of_gone] == recipient_of_gone
        assert all(out["assignment"][g] == previous[g] for g in remaining if g != giver_of_gone)


def test_min_change_with_a_two_cycle_changes_as_little_as_possible():
    previous = {"a": "b", "b": "a", "c": "d", "d": "e", "e": "c"}  # a<->b is a 2-cycle
    out = solver.solve({"mode": "min_change", "participants": ["a", "c", "d", "e"], "previous": previous})
    assert out["status"] == "OPTIMAL" and solver.is_valid(out["assignment"], ["a", "c", "d", "e"], set())
    assert out["changed"] == 2  # a needs a new recipient and someone must give to a


@pytest.mark.parametrize("event", [
    {"participants": ["a", "b"]},
    {"participants": ["a", "a", "b"]},
    {"participants": "abc"},
    {"mode": "weird", "participants": ["a", "b", "c"]},
    {"participants": ["a", "b", "c"], "forbiddenEdges": [["a"]]},
])
def test_bad_input_is_an_error_not_a_guess(event):
    assert solver.handler(event, None)["status"] == "ERROR"


def test_edges_outside_the_group_are_ignored():
    out = solver.solve({"participants": ["a", "b", "c"], "forbiddenEdges": [["a", "zz"], ["zz", "a"]]})
    assert out["status"] == "OPTIMAL"
