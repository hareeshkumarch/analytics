import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.domain.limits import DEFAULT_DATA_LIMITS


ROOT = Path(__file__).resolve().parents[2]


def dotenv(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip().removeprefix("export ").strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        name, _, value = text.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        found[name.strip()] = value
    return found


def main() -> int:
    env = {**dotenv(ROOT / ".env"), **os.environ}
    report = {
        "python_version": sys.version.split()[0],
        "docker_available": shutil.which("docker") is not None,
        "master_key_configured": bool(env.get("APP_MASTER_KEY")),
        "ingress_bind": "127.0.0.1:8080",
        "safe_limits": DEFAULT_DATA_LIMITS.to_safe_dict(),
        "providers_configured": {
            "openai": bool(env.get("OPENAI_API_KEY")),
            "anthropic": bool(env.get("ANTHROPIC_API_KEY")),
            "gemini": bool(env.get("GEMINI_API_KEY")),
            "groq": bool(env.get("GROQ_API_KEY")),
            "xai": bool(env.get("XAI_API_KEY")),
            "kimi": bool(env.get("MOONSHOT_API_KEY")),
            "nvidia_nim": bool(env.get("NVIDIA_NIM_API_KEY")),
        },
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
