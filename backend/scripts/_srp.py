"""Cognito SRP sign-in (USER_SRP_AUTH) without extra dependencies.

The web client only allows SRP, like the real frontend, so the prod smoke test signs in the same
way instead of enabling a password flow on prod. The password never leaves this process.
"""

import base64
import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime

# RFC 3526 3072-bit MODP group, as used by Cognito
N_HEX = (
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
    "15728E5A8AAAC42DAD33170D04507A33A85521ABDF1CBA64ECFB850458DBEF0A8AEA71575D060C7DB3970F85A6E1E4C7"
    "ABF5AE8CDB0933D71E8C94E04A25619DCEE3D2261AD2EE6BF12FFA06D98A0864D87602733EC86A64521F2B18177B200C"
    "BBE117577A615D6C770988C0BAD946E208E24FA074E5AB3143DB5BFCE0FD108E4B82D120A93AD2CAFFFFFFFFFFFFFFFF"
)
G_HEX = "2"
N, G = int(N_HEX, 16), int(G_HEX, 16)
INFO = b"Caldera Derived Key"


def _pad_hex(value: int | str) -> str:
    h = value if isinstance(value, str) else f"{value:x}"
    if len(h) % 2:
        return "0" + h
    return "00" + h if h[0] in "89ABCDEFabcdef" else h


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().rjust(64, "0")


def _hex_hash(hex_str: str) -> str:
    return _hash(bytes.fromhex(hex_str))


K = int(_hex_hash("00" + N_HEX + "0" + G_HEX), 16)


def _hkdf(ikm: bytes, salt: bytes) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, INFO + b"\x01", hashlib.sha256).digest()[:16]


def id_token(cognito, pool_id: str, client_id: str, username: str, password: str) -> str:
    a = secrets.randbelow(N - 2) + 1
    big_a = pow(G, a, N)
    resp = cognito.initiate_auth(ClientId=client_id, AuthFlow="USER_SRP_AUTH",
                                 AuthParameters={"USERNAME": username, "SRP_A": f"{big_a:x}"})
    if resp.get("ChallengeName") != "PASSWORD_VERIFIER":
        raise RuntimeError(f"unexpected challenge {resp.get('ChallengeName')}")
    p = resp["ChallengeParameters"]
    big_b, salt, user_id = int(p["SRP_B"], 16), p["SALT"], p["USER_ID_FOR_SRP"]
    if big_b % N == 0:
        raise RuntimeError("bad server value")
    u = int(_hex_hash(_pad_hex(big_a) + _pad_hex(big_b)), 16)
    pool = pool_id.split("_", 1)[1]
    x = int(_hex_hash(_pad_hex(salt) + _hash(f"{pool}{user_id}:{password}".encode())), 16)
    s = pow(big_b - K * pow(G, x, N), a + u * x, N)
    key = _hkdf(bytes.fromhex(_pad_hex(s)), bytes.fromhex(_pad_hex(u)))
    ts = re.sub(r" 0(\d) ", r" \1 ", datetime.now(UTC).strftime("%a %b %d %H:%M:%S UTC %Y"))
    msg = pool.encode() + user_id.encode() + base64.b64decode(p["SECRET_BLOCK"]) + ts.encode()
    sig = base64.b64encode(hmac.new(key, msg, hashlib.sha256).digest()).decode()
    out = cognito.respond_to_auth_challenge(
        ClientId=client_id, ChallengeName="PASSWORD_VERIFIER",
        ChallengeResponses={"USERNAME": user_id, "TIMESTAMP": ts, "PASSWORD_CLAIM_SECRET_BLOCK": p["SECRET_BLOCK"],
                            "PASSWORD_CLAIM_SIGNATURE": sig})
    return out["AuthenticationResult"]["IdToken"]
