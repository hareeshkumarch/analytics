import base64
import tempfile

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.bootstrap.container import build_container

CSV = b"order_id,amount\n1,10\n2,20\n"


def _extract(client: TestClient, config: dict[str, str]) -> tuple[str, int]:
    response = client.post(
        "/api/v1/workspaces/ws1/connectors/extract",
        json={"family": "uploaded_file", "config": config, "selected_tables": [config["table_name"]]},
    )
    assert response.status_code == 201, response.text
    snapshot = response.json()["snapshot"]
    return snapshot["source_id"], snapshot["version"]


def _upload(client: TestClient) -> str:
    return client.post("/api/v1/workspaces/ws1/uploads", content=CSV, headers={"content-type": "text/csv"}).json()["upload_id"]


def test_importing_the_same_source_again_adds_a_version_without_the_browser_remembering_it() -> None:
    with tempfile.TemporaryDirectory() as td:
        client = TestClient(create_app(build_container(artifact_root=td)))
        first = _extract(client, {"format": "csv", "upload_id": _upload(client), "table_name": "orders"})
        again = _extract(client, {"format": "csv", "upload_id": _upload(client), "table_name": "orders"})
        assert again == (first[0], first[1] + 1)

        pasted = base64.b64encode(CSV).decode("ascii")
        p1 = _extract(client, {"format": "csv", "raw_base64": pasted, "table_name": "pasted"})
        p2 = _extract(client, {"format": "csv", "raw_base64": pasted, "table_name": "pasted"})
        assert p2 == (p1[0], p1[1] + 1)

        other = _extract(client, {"format": "csv", "upload_id": _upload(client), "table_name": "refunds"})
        assert other[0] != first[0] and other[1] == 1
