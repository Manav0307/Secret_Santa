"""fn-api-resolution: consent rounds when restrictions make a draw impossible (design §3.7, §7.5).

* The organizer sees aggregates only (no names, restriction ids or edges) and can't change anything.
* A participant sees and answers only their own pending proposals. Proposal keys are built from
  the caller's own participant id; the token in the URL only carries cycle, round and the edge.
"""

import hashlib
from typing import Literal

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths

from santa import api, auth, clock, db, events, keys, metrics, resolution
from santa import state_machine as sm
from santa.errors import InvalidPhase, NotFound
from santa.log import get_logger
from santa.models import StrictModel

logger = get_logger()
tracer = Tracer()
metrics_ = metrics.get_metrics()
app = api.create_app()


class RespondBody(StrictModel):
    decision: Literal["ACCEPT", "DECLINE"]


def _uid() -> str:
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return uid


def _correlation_id() -> str | None:
    try:
        return app.current_event.request_context.request_id
    except AttributeError:
        return None


@app.get("/exchanges/<exchange_id>/resolution")
def organizer_summary(exchange_id: str):
    access = auth.load_exchange(exchange_id, _uid())
    auth.require_organizer(access)
    return resolution.summary(access.exchange)


@app.get("/exchanges/<exchange_id>/resolution/my-proposals")
def my_proposals(exchange_id: str):
    access = auth.load_exchange(exchange_id, _uid())
    me = auth.require_member(access)
    meta = access.exchange
    c, r = int(meta.get("activeCycle") or 0), int(meta.get("activeRound") or 0)
    if meta["status"] != sm.RESOLUTION_PENDING or not (c and r):
        return {"proposals": []}
    pk = keys.ex_pk(exchange_id)
    mine, _ = db.query_prefix(pk, keys.prop_prefix(c, r, me), consistent=True)  # prefix = my own pid
    mine = [p for p in mine if p["status"] == "pending" and p["expiresAt"] > clock.now_iso()]
    if not mine:
        return {"proposals": []}
    wanted = []
    for p in mine:
        wanted += [(pk, keys.restr_sk(me, p["giverPid"], p["recipientPid"]))]
        other = p["giverPid"] if p["recipientPid"] == me else p["recipientPid"]
        wanted += [(pk, keys.part_sk(other))]
    found = db.batch_get(wanted)
    out = []
    for p in mine:
        restr = found.get((pk, keys.restr_sk(me, p["giverPid"], p["recipientPid"]))) or {}
        other = p["giverPid"] if p["recipientPid"] == me else p["recipientPid"]
        out.append({
            "proposalId": resolution.proposal_id(c, r, p["giverPid"], p["recipientPid"]),
            "restriction": {"id": resolution.restriction_id(p["giverPid"], p["recipientPid"]),
                            "direction": restr.get("direction"),
                            "otherDisplayName": (found.get((pk, keys.part_sk(other))) or {}).get("displayName")},
            "message": resolution.NEUTRAL_MESSAGE,
            "expiresAt": p["expiresAt"],
        })
    return {"proposals": out}


@app.post("/exchanges/<exchange_id>/resolution/proposals/<proposal_id>/respond")
def respond(exchange_id: str, proposal_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    me = auth.require_member(access)
    body = api.parse_body(app, RespondBody)
    c, r, giver, recipient = resolution.decode_proposal_id(proposal_id)
    pk, now = keys.ex_pk(exchange_id), clock.now_iso()
    try:
        prop_sk = keys.prop_sk(c, r, keys.rkey(me, giver, recipient))  # owner part = the caller, always
    except ValueError:
        raise NotFound("Proposal not found.") from None
    status = "accepted" if body.decision == "ACCEPT" else "rejected"

    def prop_fail(old):
        if old is None:
            return NotFound("Proposal not found.")
        if old.get("status") != "pending":
            return InvalidPhase("You've already answered this proposal.")
        return InvalidPhase("This proposal has expired.")

    dedup = hashlib.sha256(f"{prop_sk}|{status}".encode()).hexdigest()[:40]
    db.transact([
        db.update(pk, prop_sk, "SET #s = :st, respondedAt = :now",
                  condition="attribute_exists(PK) AND #s = :pending AND expiresAt > :now",
                  names={"#s": "status"}, values={":st": status, ":pending": "pending", ":now": now},
                  on_fail=prop_fail),
        db.condition_check(pk, keys.round_sk(c, r), "#s = :open", names={"#s": "status"},
                           values={":open": resolution.OPEN},
                           on_fail=InvalidPhase("This consent round has closed.")),
        db.condition_check(pk, keys.META, "#s = :rp AND activeCycle = :c AND activeRound = :r",
                           names={"#s": "status"}, values={":rp": sm.RESOLUTION_PENDING, ":c": c, ":r": r},
                           on_fail=InvalidPhase("This consent round has closed.")),
        db.put(events.engine_event(exchange_id, "ROUND_RESPONSE", {"cycle": c, "round": r},
                                   correlation_id=_correlation_id(), dedup_id=f"{exchange_id}-resp-{dedup}")),
    ])
    metrics.count("ProposalsAccepted" if status == "accepted" else "ProposalsDeclined")
    logger.info("proposal answered", extra={"exchangeId": exchange_id, "decision": body.decision})
    return {"proposalId": proposal_id, "status": status}


@metrics_.log_metrics
@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
