import itertools

import pytest

from santa import state_machine as sm
from santa.errors import InvalidPhase

ALLOWED = {
    ("REGISTRATION", "PLANNING"), ("REGISTRATION", "DISMISSED"), ("REGISTRATION", "CANCELLED"),
    ("PLANNING", "DRAW_READY"), ("PLANNING", "RESOLUTION_PENDING"), ("PLANNING", "DISMISSED"),
    ("PLANNING", "CANCELLED"),
    ("DRAW_READY", "DRAW_READY"), ("DRAW_READY", "RESOLUTION_PENDING"), ("DRAW_READY", "DISMISSED"),
    ("DRAW_READY", "FINALIZED"), ("DRAW_READY", "CANCELLED"),
    ("RESOLUTION_PENDING", "DRAW_READY"), ("RESOLUTION_PENDING", "RESOLUTION_PENDING"),
    ("RESOLUTION_PENDING", "DISMISSED"), ("RESOLUTION_PENDING", "CANCELLED"),
    ("FINALIZED", "COMPLETED"), ("FINALIZED", "CANCELLED"),
}


def exchange(status="REGISTRATION", **extra):
    base = {
        "exchangeId": "01EXCHANGE", "status": status, "version": 4,
        "registrationDeadline": "2026-12-05T00:00:00Z",
        "drawAutoStartAt": "2026-12-06T00:00:00Z",
        "planningDeadline": "2026-12-10T00:00:00Z",
        "exchangeAt": "2026-12-25T12:00:00Z",
    }
    return {**base, **extra}


@pytest.mark.parametrize("src,dst", list(itertools.product(sm.ALL_STATUSES, repeat=2)))
def test_every_transition_matches_design_table(src, dst):
    assert sm.can_transition(src, dst) == ((src, dst) in ALLOWED)


@pytest.mark.parametrize("src,dst", sorted(set(itertools.product(sm.ALL_STATUSES, repeat=2)) - ALLOWED))
def test_forbidden_transitions_raise(src, dst):
    with pytest.raises(InvalidPhase):
        sm.transition(exchange(src), dst)


def test_terminal_states_have_no_exits():
    for status in sm.TERMINAL:
        assert not sm.TRANSITIONS[status]


def _meta_update(items):
    return items[0]["Update"]


def _sets(update):
    names, values = update["ExpressionAttributeNames"], update["ExpressionAttributeValues"]
    out = {}
    for alias, attr in names.items():
        if alias.startswith("#a"):
            out[attr] = values[":a" + alias[2:]]
    return out


def test_transition_is_conditional_on_status_and_version():
    items = sm.transition(exchange("REGISTRATION"), "PLANNING", actor_user_id=None)
    upd = _meta_update(items)
    assert upd["ConditionExpression"] == "#status = :from AND #version = :v"
    assert upd["ExpressionAttributeValues"][":from"] == {"S": "REGISTRATION"}
    assert upd["ExpressionAttributeValues"][":v"] == {"N": "4"}
    assert "ADD #version :one" in upd["UpdateExpression"]
    assert "Put" in items[1] and items[1]["Put"]["Item"]["type"] == {"S": "AUDIT"}
    assert len(items) == 2  # no termination event for a non-terminal move


def test_planning_sweep_key_uses_draw_autostart_until_draw_requested():
    sets = _sets(_meta_update(sm.transition(exchange("REGISTRATION"), "PLANNING")))
    assert sets["GSI2PK"] == {"S": "SCHED#PLANNING"}
    assert sets["GSI2SK"] == {"S": "2026-12-06T00:00:00Z#01EXCHANGE"}

    ex = exchange("REGISTRATION", drawRequestedAt="2026-12-05T01:00:00Z")
    sets = _sets(_meta_update(sm.transition(ex, "PLANNING")))
    assert sets["GSI2SK"] == {"S": "2026-12-10T00:00:00Z#01EXCHANGE"}


def test_finalized_sweep_key_is_completion_time():
    sets = _sets(_meta_update(sm.transition(exchange("DRAW_READY"), "FINALIZED")))
    assert sets["GSI2PK"] == {"S": "SCHED#FINALIZED"}
    assert sets["GSI2SK"] == {"S": "2026-12-27T12:00:00Z#01EXCHANGE"}  # exchangeAt + 48 h


def test_terminal_transition_sets_purge_keys_and_emits_event():
    items = sm.transition(exchange("REGISTRATION"), "DISMISSED", reason="NOT_ENOUGH_PARTICIPANTS")
    sets = _sets(_meta_update(items))
    assert sets["GSI2PK"] == {"S": "PURGE"}
    assert sets["terminalReason"] == {"S": "NOT_ENOUGH_PARTICIPANTS"}
    assert sets["GSI2SK"]["S"].startswith("2027-03-01T10:00:00Z#")  # fixed clock + 90 days
    event = items[2]["Put"]["Item"]
    assert event["eventType"] == {"S": "EXCHANGE_TERMINATED"}
    assert event["dedupId"] == {"S": "01EXCHANGE-terminated"}


def test_on_fail_distinguishes_phase_from_version_conflict():
    from santa.errors import VersionConflict
    on_fail = sm.transition(exchange("DRAW_READY"), "FINALIZED")[0]["_on_fail"]
    assert isinstance(on_fail({"status": "PLANNING", "version": 4}), InvalidPhase)
    assert isinstance(on_fail({"status": "DRAW_READY", "version": 5}), VersionConflict)
    assert isinstance(on_fail(None), InvalidPhase)
