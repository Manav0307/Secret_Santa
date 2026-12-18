"""fn-api-draw: draw lifecycle for the organizer (design §3.6).

There is deliberately no route that returns the mapping, and this function's role is denied
every ASSIGN# key by IAM. Finalize revalidates through the draw's fingerprints (santa.draws).
"""

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths

from santa import api, auth, clock, db, draws, metrics
from santa import state_machine as sm
from santa.errors import DrawInvalid, InvalidPhase
from santa.log import get_logger

logger = get_logger()
tracer = Tracer()
metrics_ = metrics.get_metrics()
app = api.create_app()


def _uid() -> str:
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return uid


def _correlation_id() -> str | None:
    try:
        return app.current_event.request_context.request_id
    except AttributeError:
        return None


def _organizer_exchange(exchange_id: str) -> tuple[str, dict]:
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    auth.require_organizer(access)
    return uid, access.exchange


def _draw_view(meta: dict) -> dict:
    draw = draws.current_draw(meta)
    if draw:
        state = "recalculating" if meta.get("drawStale") else draw["status"]
    elif meta["status"] == sm.RESOLUTION_PENDING:
        state = "needs_consent"   # see GET /resolution
    elif meta.get("lastSolverResult") == "UNKNOWN":
        state = "undetermined"    # solver timed out; a retry runs automatically
    elif meta.get("drawRequestedAt"):
        state = "queued"
    else:
        state = "not_started"
    return {
        "exchangeId": meta["exchangeId"],
        "exchangeStatus": meta["status"],
        "state": state,
        "version": int(draw["drawVersion"]) if draw else None,
        "status": draw["status"] if draw else None,
        "createdAt": draw["createdAt"] if draw else None,
        "finalizedAt": draw.get("finalizedAt") if draw else None,
        "participantCount": int(draw["participantCount"]) if draw else None,
        "recalculating": bool(meta.get("drawStale")),
        "drawRequestedAt": meta.get("drawRequestedAt"),
        "lastDrawOutcome": meta.get("lastDrawOutcome"),
        "lastSolverResult": meta.get("lastSolverResult"),
    }


@app.post("/exchanges/<exchange_id>/draw")
def start_draw(exchange_id: str):
    uid, meta = _organizer_exchange(exchange_id)
    if meta["status"] != sm.PLANNING:
        raise InvalidPhase("The draw can only be started during planning, after registration closes.")
    if meta.get("drawRequestedAt"):
        raise InvalidPhase("The draw has already been started.")
    db.transact(draws.request_draw_items(meta, requested_by="organizer", actor_user_id=uid,
                                         correlation_id=_correlation_id()))
    logger.info("draw requested", extra={"exchangeId": exchange_id})
    return api.json_response({"status": "queued"}, 202)


@app.get("/exchanges/<exchange_id>/draw")
def get_draw(exchange_id: str):
    _, meta = _organizer_exchange(exchange_id)
    return _draw_view(meta)


@app.post("/exchanges/<exchange_id>/finalize")
def finalize(exchange_id: str):
    uid, meta = _organizer_exchange(exchange_id)
    try:
        items = draws.finalize_items(meta, actor_user_id=uid, reason="FINALIZED_BY_ORGANIZER",
                                     correlation_id=_correlation_id())
    except DrawInvalid:
        logger.warning("finalize refused: draw not valid for the current participants",
                       extra={"exchangeId": exchange_id})
        raise
    db.transact(items)  # version condition: a withdrawal since our read -> 409 VERSION_CONFLICT
    metrics.count("DrawsFinalized")
    logger.info("draw finalized", extra={"exchangeId": exchange_id})
    fresh = auth.load_exchange(exchange_id, uid).exchange
    return {
        **_draw_view(fresh),
        "warning": "Assignments are now locked. Participants can no longer withdraw, and everyone may buy gifts.",
    }


@app.post("/exchanges/<exchange_id>/complete")
def complete(exchange_id: str):
    uid, meta = _organizer_exchange(exchange_id)
    if meta["status"] != sm.FINALIZED:
        raise InvalidPhase("Only a locked exchange can be marked complete.")
    if meta["exchangeAt"] > clock.now_iso():
        raise InvalidPhase("The exchange can be marked complete after the gift exchange date.")
    db.transact(draws.complete_items(meta, actor_user_id=uid, reason="COMPLETED_BY_ORGANIZER",
                                     correlation_id=_correlation_id()))
    logger.info("exchange completed", extra={"exchangeId": exchange_id})
    return {"exchangeId": exchange_id, "status": sm.COMPLETED}


@metrics_.log_metrics
@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
