import json
import socket
import ssl
import subprocess
import sys
from http.client import HTTPConnection, HTTPResponse, HTTPSConnection
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".env.production"
HOST = "stitch.localhost"
THIS_MACHINE = "127.0.0.1"
EMAIL = "owner@stitch.localhost"
PASSWORD = "a rehearsal passphrase"
NEW_PASSWORD = "a second rehearsal passphrase"
WORKSPACE = "/api/v1/workspaces/default"
SAMPLE = f"{WORKSPACE}/samples/saas_subscriptions/import"
CLOSED_PORTS = (2019, 3000, 5432, 6379, 8000, 8080)
BACKUPS = ROOT / "backups" / "server"
COMPOSE = ["docker", "compose", "--env-file", SETTINGS.name, "-f", "docker-compose.yml", "-f", "docker-compose.production.yml"]


def stitch(*arguments: str, typed: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(["./stitch", *arguments], cwd=ROOT, input=typed, capture_output=True, text=True, check=False)


def expect(what: str, passed: bool, seen: object = "") -> None:
    print(f"{'ok  ' if passed else 'FAIL'}  {what}", flush=True)
    if not passed:
        raise SystemExit(f"Seen instead: {seen}")


def succeeds(what: str, *arguments: str, typed: str = "") -> str:
    done = stitch(*arguments, typed=typed)
    expect(what, done.returncode == 0, done.stdout + done.stderr)
    return done.stdout


def certificate_authority() -> str:
    found = subprocess.run(
        [*COMPOSE, "exec", "-T", "edge", "cat", "/data/caddy/pki/authorities/local/root.crt"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return found.stdout


class Browser:
    def __init__(self, authority: str) -> None:
        self._context = ssl.create_default_context(cadata=authority)
        self.cookie = ""

    def ask(self, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> tuple[HTTPResponse, Any]:
        connection = HTTPSConnection(HOST, timeout=60)
        connection.sock = self._context.wrap_socket(socket.create_connection((THIS_MACHINE, 443), 10), server_hostname=HOST)
        sent = {"Content-Type": "application/json", "Origin": f"https://{HOST}", "Cookie": self.cookie, **(headers or {})}
        connection.request(method, path, None if body is None else json.dumps(body), sent)
        response = connection.getresponse()
        text = response.read().decode("utf-8")
        connection.close()
        is_json = (response.getheader("Content-Type") or "").startswith("application/json")
        return response, json.loads(text) if text and is_json else text

    def sign_in(self, password: str) -> HTTPResponse:
        response, _ = self.ask("POST", "/api/v1/auth/sign-in", {"email": EMAIL, "password": password})
        self.cookie = (response.getheader("Set-Cookie") or "").partition(";")[0]
        return response


def is_open(port: int) -> bool:
    try:
        socket.create_connection((THIS_MACHINE, port), 2).close()
    except OSError:
        return False
    return True


def everything_saved(browser: Browser) -> dict[str, Any]:
    _, listed = browser.ask("GET", f"{WORKSPACE}/snapshots")
    ids = sorted(snapshot["snapshot_id"] for snapshot in listed["snapshots"])
    return {
        "snapshots": sorted(listed["snapshots"], key=lambda snapshot: str(snapshot["snapshot_id"])),
        "rows": {name: browser.ask("GET", f"{WORKSPACE}/snapshots/{name}/preview?limit=5")[1] for name in ids},
        "notes": {name: browser.ask("GET", f"{WORKSPACE}/snapshots/{name}/notes")[1] for name in ids},
    }


def check_refusals() -> None:
    SETTINGS.unlink(missing_ok=True)
    expect("start is refused with no settings file", stitch("start").returncode != 0)
    succeeds("setup writes the settings", "setup", HOST)
    expect("the settings are readable by their owner only", SETTINGS.stat().st_mode & 0o077 == 0)
    expect("setup never replaces existing settings", stitch("setup", HOST).returncode != 0)
    whole = SETTINGS.read_text(encoding="utf-8")
    for name in ("STITCH_DOMAIN", "POSTGRES_PASSWORD", "REDIS_PASSWORD", "APP_MASTER_KEY", "GRAFANA_ADMIN_PASSWORD"):
        lines = [f"{name}=" if line.startswith(f"{name}=") else line for line in whole.splitlines()]
        SETTINGS.write_text("\n".join(lines) + "\n", encoding="utf-8")
        refused = stitch("start")
        expect(f"start is refused when {name} is missing", refused.returncode != 0 and name in refused.stderr, refused.stderr)
    SETTINGS.write_text(whole, encoding="utf-8")


def check_the_public_side(browser: Browser) -> None:
    plain = HTTPConnection(THIS_MACHINE, 80, timeout=10)
    plain.request("GET", "/signin", headers={"Host": HOST})
    moved = plain.getresponse()
    expect("plain HTTP moves to HTTPS", (moved.status, moved.getheader("Location")) == (308, f"https://{HOST}/signin"), moved.status)
    page, _ = browser.ask("GET", "/signin")
    expect("the sign-in page opens over HTTPS", page.status == 200, page.status)
    expect("browsers are told to stay on HTTPS", "max-age" in (page.getheader("Strict-Transport-Security") or ""))
    expect("the app is ready", browser.ask("GET", "/api/v1/ready")[0].status == 200)
    expect("metrics are hidden", browser.ask("GET", "/api/v1/metrics")[0].status == 404)
    expect("data needs a sign-in", browser.ask("GET", f"{WORKSPACE}/snapshots")[0].status == 401)
    first = {"email": EMAIL, "password": PASSWORD}
    expect("a visitor can't create the first account", browser.ask("POST", "/api/v1/auth/first-account", first)[0].status == 403)
    expect("only ports 80 and 443 are open", not [port for port in CLOSED_PORTS if is_open(port)], [port for port in CLOSED_PORTS if is_open(port)])


def check_accounts(browser: Browser) -> None:
    succeeds("the owner account is made on the server", "owner", EMAIL, typed=PASSWORD + "\n")
    signed_in = browser.sign_in(PASSWORD)
    cookie = signed_in.getheader("Set-Cookie") or ""
    expect("the owner signs in with a cookie only HTTPS can carry", signed_in.status == 200 and "Secure" in cookie and "HttpOnly" in cookie, cookie)
    foreign = browser.ask("POST", SAMPLE, {}, {"Origin": "https://elsewhere.test"})[1]
    expect("another site can't make changes", foreign["code"] == "forbidden_origin", foreign)
    forged = browser.ask("GET", "/api/v1/health", headers={"X-Forwarded-Host": "elsewhere.test"})[0]
    expect("a visitor can't forge the address", forged.status == 200, forged.status)


def check_backup_and_restore(browser: Browser) -> None:
    imported, sample = browser.ask("POST", SAMPLE, {})
    expect("sample data is imported", imported.status == 201, sample)
    notes = f"{WORKSPACE}/snapshots/{sample['snapshot']['snapshot_id']}/notes"
    noted, answer = browser.ask("POST", notes, {"text": "Kept through the restore"})
    expect("a note is saved", noted.status == 201, answer)
    saved = everything_saved(browser)
    folder = succeeds("a backup is made", "backup").split()[-1]
    expect("the backup is readable by its owner only", all(path.stat().st_mode & 0o077 == 0 for path in (ROOT / folder).iterdir()))
    changed, answer = browser.ask("DELETE", f"{WORKSPACE}/snapshots/{sample['snapshot']['snapshot_id']}")
    expect("the data is deleted", changed.status < 300 and everything_saved(browser) != saved, answer)
    succeeds("a password is changed after the backup", "password", EMAIL, typed=NEW_PASSWORD + "\n")
    succeeds("the backup is restored", "restore", folder, "--yes")
    expect("the restored password works", browser.sign_in(PASSWORD).status == 200)
    expect("every dataset, row and note is back", everything_saved(browser) == saved, everything_saved(browser))
    damaged = ROOT / folder / "db.dump"
    damaged.write_bytes(damaged.read_bytes()[:-1])
    expect("a damaged backup is refused", stitch("restore", folder, "--yes").returncode != 0)
    check_a_failed_backup()
    succeeds("Stitch stops", "stop")
    succeeds("Stitch starts again", "start")
    expect("the data outlives a stop", everything_saved(browser) == saved)


def check_a_failed_backup() -> None:
    subprocess.run([*COMPOSE, "stop", "postgres"], cwd=ROOT, capture_output=True, check=True)
    before = sorted(path.name for path in BACKUPS.iterdir())
    failed = stitch("backup")
    expect("a backup fails while the database is down", failed.returncode != 0, failed.stdout + failed.stderr)
    after = sorted(path.name for path in BACKUPS.iterdir())
    expect("a failed backup leaves no half-written folder", after == before, after)


def main() -> None:
    if SETTINGS.exists() and sys.argv[1:] != ["--replace-settings"]:
        raise SystemExit(f"{SETTINGS.name} exists. The rehearsal replaces it and its data, so run it on a machine without a real Stitch.")
    check_refusals()
    succeeds("Stitch starts", "start")
    browser = Browser(certificate_authority())
    check_the_public_side(browser)
    check_accounts(browser)
    check_backup_and_restore(browser)
    print("The whole rehearsal passed.")


if __name__ == "__main__":
    main()
