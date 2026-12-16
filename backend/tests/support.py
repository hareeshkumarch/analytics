from typing import Any


async def _never_start(_run: dict[str, Any]) -> None:
    return None


def hold_runs_in_queue(app: Any) -> Any:
    app.state.api_context.execute_run_record = _never_start
    return app
