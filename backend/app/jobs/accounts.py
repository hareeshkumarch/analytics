import argparse
import getpass
import sys

from fastapi import HTTPException

from app.adapters.persistence.database import create_session_factory
from app.adapters.persistence.repositories.accounts import PgAccountRepository
from app.api.routes.auth import FIRST_WORKSPACE, email_of
from app.application.services.passwords import hash_password, password_problem


def read_password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    password = getpass.getpass("Password: ")
    if getpass.getpass("Same password again: ") != password:
        raise SystemExit("The two passwords are different. Nothing was changed.")
    return password


def create_owner(accounts: PgAccountRepository, email: str, password: str) -> str:
    if accounts.create_first_owner(email, hash_password(password), FIRST_WORKSPACE) is None:
        raise SystemExit("Stitch already has an account. Sign in and add people under Settings, People.")
    return f"{email} now owns this Stitch. Sign in with that email."


def reset_password(accounts: PgAccountRepository, email: str, password: str) -> str:
    if not accounts.replace_password(email, hash_password(password)):
        raise SystemExit(f"No account uses {email}.")
    return f"The password for {email} is changed, and every open session of that account is signed out."


ACTIONS = {"owner": create_owner, "password": reset_password}


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.jobs.accounts")
    parser.add_argument("action", choices=sorted(ACTIONS))
    parser.add_argument("email")
    chosen = parser.parse_args(arguments)
    try:
        email = email_of(chosen.email)
    except HTTPException as exc:
        raise SystemExit(str(exc.detail)) from exc
    password = read_password()
    problem = password_problem(password)
    if problem:
        raise SystemExit(problem)
    print(ACTIONS[chosen.action](PgAccountRepository(create_session_factory()), email, password))


if __name__ == "__main__":
    main()
