"""Phase 8.4 (B2): CORS origins come from a per-stage SSM StringList, never a wildcard."""

import re
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def _template() -> str:
    return (BACKEND / "template.yaml").read_text(encoding="utf-8")


def test_cors_origins_come_from_the_ssm_string_list():
    text = _template()
    assert re.search(r"CorsOrigins:\n\s+Type: AWS::SSM::Parameter::Value<List<String>>\n\s+Default: /secretsanta/dev/cors-origins", text)
    assert "AllowOrigins: !Ref CorsOrigins" in text


def test_cors_never_allows_any_origin_or_credentials():
    text = _template()
    assert not re.search(r"AllowOrigins:.*['\"]\*['\"]", text)
    assert "AllowCredentials" not in text  # the JWT travels in a header, no cookies


def test_prod_reads_its_own_parameters():
    config = tomllib.loads((BACKEND / "samconfig.toml").read_text(encoding="utf-8"))
    overrides = config["prod"]["deploy"]["parameters"]["parameter_overrides"]
    assert "AppBaseUrl=/secretsanta/prod/app-base-url" in overrides
    assert "CorsOrigins=/secretsanta/prod/cors-origins" in overrides
    assert "dev" not in config["dev"]["deploy"]["parameters"]["parameter_overrides"].replace("Stage=dev", "")
