"""fn-api-incidents: emergencies reported after the draw is final (design §3.8).

* POST   /exchanges/{id}/incidents               active participant, FINALIZED: report; the organizer is notified
* GET    /exchanges/{id}/incidents               organizer: all; participant: only their own
* PATCH  /exchanges/{id}/incidents/{incidentId}  organizer, FINALIZED: status + note

Assignments are never changed here: the organizer decides, and may cancel the exchange.
Descriptions are free text written by the reporter: never logged.
"""

import base64
import binascii
from typing import Literal

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths
from pydantic import Field

from santa import api, audit, auth, clock, db, ids, keys, metrics, notify
from santa import state_machine as sm
from santa.errors import InvalidPhase, NotFound, ValidationError
from santa.log import get_logger
from santa.models import StrictModel

logger = get_logger()
tracer = Tracer()
metrics_ = metrics.get_metrics()
app = api.create_app()

MAX_PER_REPORTER = 10


class ReportBody(StrictModel):
    type: Literal["CANT_PARTICIPATE", "GIFT_PROBLEM", "OTHER"]
    description: str = Field(min_length=1, max_length=1000)


class PatchBody(StrictModel):
    status: Literal["acknowledged", "resolved"]
    organizerNote: str | None = Field(default=None, max_length=1000)


def _uid() -> str:
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return uid


def _incident_id(sk: str) -> str:
    return base64.urlsafe_b64encode(sk.removeprefix("INC#").encode()).rstrip(b"=").decode()


def _incident_sk(token: str) -> str:
    try:
        created, inc_id = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode().split("#")
        return keys.inc_sk(created, inc_id)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise NotFound("Incident not found.") from None


def _view(item: dict, organizer: bool) -> dict:
    out = {
        "incidentId": _incident_id(item["SK"]),
        "type": item["incidentType"],
        "description": item["description"],
        "status": item["status"],
        "organizerNote": item.get("organizerNote"),
        "createdAt": item["createdAt"],
        "updatedAt": item.get("updatedAt"),
    }
    if organizer:
        out["reporter"] = {"participantId": item["reporterPid"], "displayName": item.get("reporterName")}
    return out


def _all(exchange_id: str) -> list[dict]:
    out, start = [], None
    while True:
        page, start = db.query_prefix(keys.ex_pk(exchange_id), "INC#", consistent=True, start_key=start)
        out += page
        if not start:
            return out


@app.post("/exchanges/<exchange_id>/incidents")
def report(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    me = auth.require_member(access)
    body = api.parse_body(app, ReportBody)
    meta = access.exchange
    if meta["status"] != sm.FINALIZED:
        raise InvalidPhase("Issues can be reported once the draw is final.")
    if sum(1 for i in _all(exchange_id) if i["reporterUserId"] == uid) >= MAX_PER_REPORTER:
        raise ValidationError(f"You can report at most {MAX_PER_REPORTER} issues per exchange.")
    pk, now = keys.ex_pk(exchange_id), clock.now_iso()
    part = db.get(pk, keys.part_sk(me), consistent=True) or {}
    item = {"PK": pk, "SK": keys.inc_sk(now, ids.new_id()), "type": "INCIDENT", "exchangeId": exchange_id,
            "reporterUserId": uid, "reporterPid": me, "reporterName": part.get("displayName"),
            "incidentType": body.type, "status": "open", "createdAt": now, "updatedAt": now,
            "description": body.description}
    items = [
        db.put(item, condition="attribute_not_exists(PK)"),
        db.condition_check(pk, keys.META, "#s = :fin", names={"#s": "status"}, values={":fin": sm.FINALIZED},
                           on_fail=InvalidPhase("Issues can be reported once the draw is final.")),
        db.condition_check(pk, keys.part_sk(me), "#s = :active", names={"#s": "status"},
                           values={":active": "active"}, on_fail=InvalidPhase("You're not an active participant.")),
        db.put(audit.audit_item(exchange_id, "INCIDENT_REPORTED", uid, {"type": body.type})),
    ]
    if meta["organizerId"] != uid:
        items.append(db.put(notify.build(meta["organizerId"], "incident_reported", meta)))
    db.transact(items)
    metrics.count("IncidentsReported")
    logger.info("incident reported", extra={"exchangeId": exchange_id, "type": body.type})
    return api.json_response(_view(item, organizer=False), 201)


@app.get("/exchanges/<exchange_id>/incidents")
def list_incidents(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    if access.is_organizer:
        found = _all(exchange_id)
    else:
        auth.require_member(access)
        found = [i for i in _all(exchange_id) if i["reporterUserId"] == uid]
    found.sort(key=lambda i: i["SK"], reverse=True)
    return {"incidents": [_view(i, access.is_organizer) for i in found]}


@app.patch("/exchanges/<exchange_id>/incidents/<incident_id>")
def update_incident(exchange_id: str, incident_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    auth.require_organizer(access)
    body = api.parse_body(app, PatchBody)
    sk, pk, now = _incident_sk(incident_id), keys.ex_pk(exchange_id), clock.now_iso()
    sets = {"status": body.status, "updatedAt": now}
    if body.organizerNote is not None:
        sets["organizerNote"] = body.organizerNote
    names = {f"#a{i}": k for i, k in enumerate(sets)}
    values = {f":a{i}": v for i, v in enumerate(sets.values())}
    db.transact([
        db.update(pk, sk, "SET " + ", ".join(f"#a{i} = :a{i}" for i in range(len(sets))),
                  condition="attribute_exists(PK)", names=names, values=values,
                  on_fail=NotFound("Incident not found.")),
        db.condition_check(pk, keys.META, "#s = :fin", names={"#s": "status"}, values={":fin": sm.FINALIZED},
                           on_fail=InvalidPhase("Incidents can only be updated while the exchange is active.")),
        db.put(audit.audit_item(exchange_id, "INCIDENT_UPDATED", uid, {"status": body.status})),
    ])
    logger.info("incident updated", extra={"exchangeId": exchange_id, "status": body.status})
    return _view(db.get(pk, sk, consistent=True), organizer=True)


@metrics_.log_metrics
@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
