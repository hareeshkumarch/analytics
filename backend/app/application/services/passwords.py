import base64
import hashlib
import hmac
import secrets

SCHEME = "scrypt"
COST, BLOCK, PARALLEL = 2**14, 8, 1
SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_CHARS = 12
MAX_PASSWORD_CHARS = 256


def _derive(password: str, salt: bytes, cost: int, block: int, parallel: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=cost, r=block, p=parallel, dklen=KEY_BYTES, maxmem=2**26)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    key = _derive(password, salt, COST, BLOCK, PARALLEL)
    encoded = (base64.b64encode(part).decode("ascii") for part in (salt, key))
    return "$".join((SCHEME, str(COST), str(BLOCK), str(PARALLEL), *encoded))


def password_matches(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != SCHEME or not all(p.isdecimal() for p in parts[1:4]):
        return False
    cost, block, parallel = (int(p) for p in parts[1:4])
    try:
        salt, key = base64.b64decode(parts[4], validate=True), base64.b64decode(parts[5], validate=True)
    except ValueError:
        return False
    return hmac.compare_digest(_derive(password, salt, cost, block, parallel), key)


def password_problem(password: str) -> str | None:
    if len(password) < MIN_PASSWORD_CHARS:
        return f"Use at least {MIN_PASSWORD_CHARS} characters."
    if len(password) > MAX_PASSWORD_CHARS:
        return f"Use at most {MAX_PASSWORD_CHARS} characters."
    if password.strip() != password or not password.strip():
        return "Leave out spaces at the start and end."
    return None


def session_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
