import pytest

from santa import errors, keys


def test_keys_follow_catalogue():
    assert keys.user_pk("u1") == "USER#u1"
    assert keys.ex_pk("E1") == "EX#E1"
    assert keys.member_sk("u1") == "MEMBER#u1"
    assert keys.part_sk("P1") == "PART#P1"
    assert keys.restr_sk("P1", "P2", "P1") == "RESTR#P1#P2#P1"
    assert keys.restr_prefix("P1") == "RESTR#P1#"
    assert keys.assign_pk("E1", "P2") == "ASSIGN#E1#P2"
    assert keys.plan_sk("P3") == "PLAN#P3"
    assert keys.notif_sk("2026-12-01T10:00:00Z", "N1") == "NOTIF#2026-12-01T10:00:00Z#N1"


def test_numbers_are_zero_padded_and_sort_as_strings():
    assert keys.draw_sk(3) == "DRAW#000003"
    assert keys.round_sk(1, 12) == "ROUND#0001#0012"
    assert keys.prop_prefix(1, 2, "P1") == "PROP#0001#0002#P1#"
    assert sorted([keys.draw_sk(10), keys.draw_sk(9)]) == [keys.draw_sk(9), keys.draw_sk(10)]


def test_gsi_keys():
    assert keys.gsi1_organizer("u1", "2026-12-01T10:00:00Z", "E1") == {
        "GSI1PK": "USER#u1", "GSI1SK": "ORG#2026-12-01T10:00:00Z#E1"}
    assert keys.gsi2_sched("REGISTRATION", "2026-12-05T00:00:00Z", "E1") == {
        "GSI2PK": "SCHED#REGISTRATION", "GSI2SK": "2026-12-05T00:00:00Z#E1"}
    assert keys.gsi2_purge("2027-03-01T00:00:00Z", "E1")["GSI2PK"] == "PURGE"


@pytest.mark.parametrize("bad", ["", "a#b", None, 5])
def test_key_components_cannot_forge_other_keys(bad):
    with pytest.raises(ValueError):
        keys.ex_pk(bad)


def test_error_body_shape_and_status():
    err = errors.RestrictionLimit()
    assert err.status == 409
    assert err.body() == {"error": {"code": "RESTRICTION_LIMIT",
                                    "message": "You can have at most 3 restrictions.", "details": {}}}
    assert errors.NotFound().status == 404
    assert errors.InviteExpired().status == 410
    assert errors.ValidationError(details=[{"field": "x"}]).body()["error"]["details"] == [{"field": "x"}]
