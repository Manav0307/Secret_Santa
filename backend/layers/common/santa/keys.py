"""The only place DynamoDB key strings are built (design §7.1, §7.2).

Every component is checked so a value containing '#' can never forge another key.
Version, cycle and round numbers are zero-padded so they sort as strings.
"""

PROFILE = "PROFILE"
META = "META"
INVITE = "INVITE"
PURGE = "PURGE"


def _c(value: str) -> str:
    """Validate one key component."""
    if not isinstance(value, str) or not value or "#" in value:
        raise ValueError("invalid key component")
    return value


# ---- user partition ---------------------------------------------------------
def user_pk(user_id: str) -> str:
    return f"USER#{_c(user_id)}"


def notif_sk(created_at: str, notif_id: str) -> str:
    return f"NOTIF#{_c(created_at)}#{_c(notif_id)}"


def idemp_sk(key: str) -> str:
    return f"IDEMP#{_c(key)}"


def evt_sk(created_at: str, event_id: str) -> str:
    return f"EVT#{_c(created_at)}#{_c(event_id)}"


# ---- invite guard -----------------------------------------------------------
def invite_pk(code: str) -> str:
    return f"INVITE#{_c(code)}"


# ---- exchange partition -----------------------------------------------------
def ex_pk(exchange_id: str) -> str:
    return f"EX#{_c(exchange_id)}"


def member_sk(user_id: str) -> str:
    return f"MEMBER#{_c(user_id)}"


def part_sk(participant_id: str) -> str:
    return f"PART#{_c(participant_id)}"


def wish_sk(participant_id: str) -> str:
    return f"WISH#{_c(participant_id)}"


def rkey(owner_pid: str, giver_pid: str, recipient_pid: str) -> str:
    return f"{_c(owner_pid)}#{_c(giver_pid)}#{_c(recipient_pid)}"


def restr_sk(owner_pid: str, giver_pid: str, recipient_pid: str) -> str:
    return f"RESTR#{rkey(owner_pid, giver_pid, recipient_pid)}"


def restr_prefix(owner_pid: str | None = None) -> str:
    return f"RESTR#{_c(owner_pid)}#" if owner_pid else "RESTR#"


def draw_sk(version: int) -> str:
    return f"DRAW#{int(version):06d}"


def cycle_sk(cycle: int) -> str:
    return f"CYCLE#{int(cycle):04d}"


def round_sk(cycle: int, rnd: int) -> str:
    return f"ROUND#{int(cycle):04d}#{int(rnd):04d}"


def prop_prefix(cycle: int, rnd: int, owner_pid: str | None = None) -> str:
    base = f"PROP#{int(cycle):04d}#{int(rnd):04d}#"
    return f"{base}{_c(owner_pid)}#" if owner_pid else base


def prop_sk(cycle: int, rnd: int, restriction_key: str) -> str:
    return f"PROP#{int(cycle):04d}#{int(rnd):04d}#{restriction_key}"


def lock_sk(cycle: int, restriction_key: str) -> str:
    return f"LOCK#{int(cycle):04d}#{restriction_key}"


def consent_sk(cycle: int, restriction_key: str) -> str:
    return f"CONSENT#{int(cycle):04d}#{restriction_key}"


def inc_sk(created_at: str, incident_id: str) -> str:
    return f"INC#{_c(created_at)}#{_c(incident_id)}"


def audit_sk(created_at: str, audit_id: str) -> str:
    return f"AUDIT#{_c(created_at)}#{_c(audit_id)}"


# ---- assignment partition (IAM-fenced, design §7.6) -------------------------
def assign_pk(exchange_id: str, giver_pid: str) -> str:
    return f"ASSIGN#{_c(exchange_id)}#{_c(giver_pid)}"


def plan_sk(recipient_pid: str) -> str:
    return f"PLAN#{_c(recipient_pid)}"


# ---- GSI keys ---------------------------------------------------------------
def gsi1_organizer(user_id: str, created_at: str, exchange_id: str) -> dict:
    return {"GSI1PK": user_pk(user_id), "GSI1SK": f"ORG#{_c(created_at)}#{_c(exchange_id)}"}


def gsi1_participant(user_id: str, joined_at: str, exchange_id: str) -> dict:
    return {"GSI1PK": user_pk(user_id), "GSI1SK": f"PART#{_c(joined_at)}#{_c(exchange_id)}"}


def gsi2_sched(status: str, deadline: str, exchange_id: str) -> dict:
    return {"GSI2PK": f"SCHED#{_c(status)}", "GSI2SK": f"{_c(deadline)}#{_c(exchange_id)}"}


def gsi2_purge(purge_at: str, exchange_id: str) -> dict:
    return {"GSI2PK": PURGE, "GSI2SK": f"{_c(purge_at)}#{_c(exchange_id)}"}
