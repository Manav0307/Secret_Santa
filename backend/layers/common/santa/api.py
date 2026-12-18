"""Shared HTTP plumbing for API Lambdas: router factory, JSON body parsing, error responses."""

import json

from aws_lambda_powertools.event_handler import APIGatewayHttpResolver, Response, content_types
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from santa import db
from santa.errors import NotFound, SantaError, ValidationError
from santa.log import get_logger

MAX_BODY_BYTES = 64 * 1024


def _serialize(obj) -> str:
    return json.dumps(db.from_dynamo(obj), separators=(",", ":"))


def error_response(err: SantaError) -> Response:
    return Response(status_code=err.status, content_type=content_types.APPLICATION_JSON,
                    body=_serialize(err.body()))


def create_app() -> APIGatewayHttpResolver:
    """A router with the standard error handling. The '/v1' stage prefix is stripped."""
    app = APIGatewayHttpResolver(serializer=_serialize, strip_prefixes=["/v1"])
    logger = get_logger()

    @app.exception_handler(SantaError)
    def _santa_error(err: SantaError):
        if err.status >= 500:
            logger.exception("request failed", extra={"errorCode": err.code})
        else:
            logger.info("request rejected", extra={"errorCode": err.code, "status": err.status})
        return error_response(err)

    @app.exception_handler(Exception)
    def _unexpected(err: Exception):
        logger.exception("unhandled error")
        return error_response(SantaError())

    @app.not_found
    def _not_found(_exc):
        return error_response(NotFound("No such route."))

    return app


def parse_body[M: BaseModel](app: APIGatewayHttpResolver, model: type[M]) -> M:
    """Parse and validate the JSON body. Unknown fields -> 400. Never echoes input values."""
    raw = app.current_event.decoded_body or ""
    if len(raw.encode()) > MAX_BODY_BYTES:
        raise ValidationError("Request body is too large.")
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        raise ValidationError("Request body must be valid JSON.") from None
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    try:
        return model.model_validate(data)
    except PydanticValidationError as exc:
        details = [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()]
        raise ValidationError(details=details) from None


def header(app: APIGatewayHttpResolver, name: str) -> str | None:
    """Case-insensitive request header lookup."""
    name = name.lower()
    for k, v in (app.current_event.headers or {}).items():
        if k.lower() == name:
            return v
    return None


def query_param(app: APIGatewayHttpResolver, name: str) -> str | None:
    return (app.current_event.query_string_parameters or {}).get(name)


def json_response(body: dict, status: int = 200, headers: dict | None = None) -> Response:
    return Response(status_code=status, content_type=content_types.APPLICATION_JSON,
                    body=_serialize(body), headers=headers or {})
