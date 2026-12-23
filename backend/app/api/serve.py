import os

import uvicorn

from app.api.main import validate_loopback_bind
from app.domain.errors import SecurityPolicyError

CONTAINER_ANY_ADDRESS = "0.0.0.0"


def bind_address() -> tuple[str, int]:
    host = os.environ.get("API_HOST", "").strip() or "127.0.0.1"
    port = int(os.environ.get("API_PORT", "").strip() or "8000")
    if host == CONTAINER_ANY_ADDRESS and os.environ.get("API_PUBLISHED_ON_LOOPBACK", "").strip() == "1":
        return host, port
    try:
        validate_loopback_bind(host)
    except SecurityPolicyError as exc:
        raise SystemExit(
            f"{exc} In a container whose port is published on 127.0.0.1 only, set API_HOST=0.0.0.0 and "
            "API_PUBLISHED_ON_LOOPBACK=1."
        ) from exc
    return host, port


def main() -> None:
    host, port = bind_address()
    uvicorn.run("app.api.main:create_app", factory=True, host=host, port=port)


if __name__ == "__main__":
    main()
