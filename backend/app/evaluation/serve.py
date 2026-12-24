import argparse
from pathlib import Path

import uvicorn

from app.evaluation.cases import build_cases
from app.evaluation.players import ScriptedSeat
from app.evaluation.plays import scripted_plays
from app.evaluation.suite import seated_app
from app.evaluation.warehouse import SEED, build_warehouse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.serve",
        description="Serve Stitch with the scripted seat in the model's place, so a browser can walk the real app without a model key.",
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--warehouse", type=Path, required=True, help="Where to write the trap warehouse file that the browser uploads")
    parser.add_argument("--artifacts", type=Path, required=True)
    args = parser.parse_args(argv)
    warehouse = build_warehouse(SEED)
    warehouse.write_duckdb(args.warehouse)
    app = seated_app(ScriptedSeat(scripted_plays(build_cases(warehouse))), args.artifacts)
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
