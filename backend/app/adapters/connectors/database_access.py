import os
from dataclasses import dataclass

from app.adapters.connectors.destination_policy import DestinationPolicy

ANY_PRIVATE_HOST = "any"
HIGHEST_PORT = 65535
POSTGRES_PORT = 5432
MYSQL_PORT = 3306


def _listed(name: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in os.environ.get(name, "").split(",") if part.strip())


def _ports(name: str, usual: int) -> tuple[int, ...]:
    listed = _listed(name)
    if not listed:
        return (usual,)
    if not all(part.isascii() and part.isdecimal() and 1 <= int(part) <= HIGHEST_PORT for part in listed):
        raise ValueError(f"{name} must list port numbers from 1 to {HIGHEST_PORT}, separated by commas, such as {usual},6543")
    return tuple(dict.fromkeys(int(part) for part in listed))


@dataclass(frozen=True, slots=True)
class DatabaseAccess:
    postgres_ports: tuple[int, ...] = (POSTGRES_PORT,)
    mysql_ports: tuple[int, ...] = (MYSQL_PORT,)
    private_hosts: tuple[str, ...] = (ANY_PRIVATE_HOST,)

    def policy(self, ports: tuple[int, ...]) -> DestinationPolicy:
        return DestinationPolicy(
            allowed_ports=ports,
            allow_private_local_for_tests=ANY_PRIVATE_HOST in self.private_hosts,
            require_https=False,
            private_hosts=self.private_hosts,
        )


def database_access() -> DatabaseAccess:
    hosts = os.environ.get("PRIVATE_DATABASE_HOSTS")
    return DatabaseAccess(
        postgres_ports=_ports("POSTGRES_PORTS", POSTGRES_PORT),
        mysql_ports=_ports("MYSQL_PORTS", MYSQL_PORT),
        private_hosts=(ANY_PRIVATE_HOST,) if hosts is None else tuple(host.lower() for host in _listed("PRIVATE_DATABASE_HOSTS")),
    )
