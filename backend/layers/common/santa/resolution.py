"""Infeasibility resolution rules shared by the engine and fn-api-resolution (design §3.7, §5.1, §6.3).

Vocabulary
  cycle     tied to one active-participant set (hash); locks and retained consents belong to it
  round     one consent request: the chosen minimal relaxation bundle
  proposal  one restriction of the bundle, answered by that restriction's owner
  lock      a restriction its owner declined (or let expire) in this cycle: never proposed again
  consent   a restriction its owner accepted in this cycle: auto-accepted in later rounds

Privacy: candidates, rkeys and edges are stored, but nothing here returns them to the organizer.
"""

import base64
import binascii
import hashlib
import re
from datetime import timedelta

from santa import clock, config, db, keys
from santa.errors import NotFound

NEUTRAL_MESSAGE = ("Your current restrictions are part of a set of constraints preventing a valid draw. "
                   "Please review the proposed change and choose whether you agree.")
OPEN = "awaiting_consent"
_PID = re.compile(r"^[0-9A-Za-z]{1,40}$")


# ---------------------------------------------------------------- ids
def proposal_id(cycle: int, rnd: int, giver: str, recipient: str) -> str:
    """Opaque token for PROP#c#r#<me>#giver#recipient. The owner part always comes from the caller."""
    raw = f"{int(cycle)}#{int(rnd)}#{giver}#{recipient}".encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode_proposal_id(token: str) -> tuple[int, int, str, str]:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        c, r, giver, recipient = raw.split("#")
        c, r = int(c), int(r)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise NotFound("Proposal not found.") from None
    if c < 1 or r < 1 or not (_PID.match(giver) and _PID.match(recipient)):
        raise NotFound("Proposal not found.")
    return c, r, giver, recipient


def restriction_id(giver: str, recipient: str) -> str:
    """Same token as fn-api-restrictions uses for my own restriction."""
    return base64.urlsafe_b64encode(f"{giver}#{recipient}".encode()).rstrip(b"=").decode()


# ---------------------------------------------------------------- reads
def query_all(exchange_id: str, prefix: str) -> list[dict]:
    out, start = [], None
    while True:
        page, start = db.query_prefix(keys.ex_pk(exchange_id), prefix, consistent=True, start_key=start)
        out += page
        if not start:
            return out


def active_restrictions(exchange_id: str, active_pids: set[str]) -> list[dict]:
    """Solver input: active restrictions whose owner, giver and recipient are all active."""
    out = []
    for r in query_all(exchange_id, "RESTR#"):
        if r.get("status") == "active" and {r["ownerPid"], r["giverPid"], r["recipientPid"]} <= active_pids:
            out.append({"rkey": keys.rkey(r["ownerPid"], r["giverPid"], r["recipientPid"]),
                        "owner": r["ownerPid"], "giver": r["giverPid"], "recipient": r["recipientPid"]})
    return sorted(out, key=lambda r: r["rkey"])


def rkey_of(sk: str, prefix_len: int) -> str:
    """The rkey (owner#giver#recipient) at the end of a PROP#/LOCK#/CONSENT# sort key."""
    return "#".join(sk.split("#")[prefix_len:])


def locks(exchange_id: str, cycle: int) -> set[str]:
    return {rkey_of(i["SK"], 2) for i in query_all(exchange_id, f"LOCK#{int(cycle):04d}#")}


def consents(exchange_id: str, cycle: int) -> set[str]:
    return {rkey_of(i["SK"], 2) for i in query_all(exchange_id, f"CONSENT#{int(cycle):04d}#")}


def proposals(exchange_id: str, cycle: int, rnd: int) -> list[dict]:
    return query_all(exchange_id, keys.prop_prefix(cycle, rnd))


def round_item(exchange_id: str, cycle: int, rnd: int) -> dict | None:
    return db.get(keys.ex_pk(exchange_id), keys.round_sk(cycle, rnd))


def cycle_item(exchange_id: str, cycle: int) -> dict | None:
    return db.get(keys.ex_pk(exchange_id), keys.cycle_sk(cycle)) if cycle else None


# ---------------------------------------------------------------- rules
def tie_break(exchange_id: str, cycle: int, rnd: int, solutions: list[dict]) -> list[dict]:
    """Design §6.3: sort by (changes, affected), then sha256(...) lowest first; mark the first selected."""
    candidates = []
    for s in solutions:
        h = hashlib.sha256(f"{exchange_id}|{cycle}|{rnd}|{','.join(sorted(s['rkeys']))}".encode()).hexdigest()
        candidates.append({"rkeys": sorted(s["rkeys"]), "changeCount": s["changes"],
                           "affectedCount": s["affected"], "tieBreakHash": h})
    candidates.sort(key=lambda c: (c["changeCount"], c["affectedCount"], c["tieBreakHash"]))
    for rank, c in enumerate(candidates, start=1):
        c["rank"], c["selected"] = rank, rank == 1
    return candidates


def round_expires_at(meta: dict) -> str | None:
    """Correction C6: min(now + consent window, planning deadline - buffer); None if too short to ask."""
    now = clock.now()
    window = now + timedelta(hours=float(meta.get("consentWindowHours") or 24))
    latest = clock.parse(meta["planningDeadline"]) - timedelta(hours=config.RESOLUTION_BUFFER_HOURS)
    expires = min(window, latest)
    if expires - now < timedelta(hours=config.MIN_ROUND_HOURS):
        return None
    return clock.iso(expires)


def dismissal_risk(meta: dict, cycle: dict | None) -> str:
    """HIGH: < 2 consent windows left, or >= 2 rejected rounds this cycle. MEDIUM: round open. Else LOW."""
    left = clock.parse(meta["planningDeadline"]) - clock.now()
    window = timedelta(hours=float(meta.get("consentWindowHours") or 24))
    if left < 2 * window or int((cycle or {}).get("rejectedRounds", 0)) >= 2:
        return "HIGH"
    if meta.get("activeRound"):
        return "MEDIUM"
    return "LOW"


def summary(meta: dict) -> dict:
    """Organizer view (design §3.7): aggregates only. No names, restriction ids or edges."""
    exchange_id = meta["exchangeId"]
    cycle_no = int(meta.get("activeCycle") or 0)
    round_no = int(meta.get("activeRound") or meta.get("lastRound") or 0)
    cycle = cycle_item(exchange_id, cycle_no)
    rnd = round_item(exchange_id, cycle_no, round_no) if cycle_no and round_no else None
    approvals = {"accepted": 0, "declined": 0, "pending": 0, "expired": 0}
    if rnd:
        for p in proposals(exchange_id, cycle_no, round_no):
            st = {"rejected": "declined"}.get(p["status"], p["status"])
            if st in approvals:
                approvals[st] += 1
    return {
        "status": meta["status"],
        "cycle": cycle_no or None,
        "round": round_no or None,
        "roundStatus": rnd["status"] if rnd else None,
        "optimalSolutionsFound": int(rnd["optimalSolutionCount"]) if rnd and "optimalSolutionCount" in rnd else None,
        "minimumChangesRequired": int(rnd["minimumChanges"]) if rnd and "minimumChanges" in rnd else None,
        "participantsAffected": int(rnd["affectedParticipantCount"]) if rnd and "affectedParticipantCount" in rnd
        else None,
        "approvals": approvals,
        "roundExpiresAt": rnd.get("expiresAt") if rnd else None,
        "planningDeadline": meta["planningDeadline"],
        "rejectedRoundsThisCycle": int((cycle or {}).get("rejectedRounds", 0)),
        "dismissalRisk": dismissal_risk(meta, cycle),
        "lastSolverResult": meta.get("lastSolverResult"),
    }
