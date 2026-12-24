.PHONY: doctor dev stop migrate test lint lock openapi rotate-keys build smoke eval eval-faults backup-dev restore-dev

COMPOSE=docker compose

doctor:
	python3 scripts/local_runner/doctor.py

dev:
	$(COMPOSE) up -d --build

stop:
	$(COMPOSE) down

migrate:
	$(COMPOSE) exec api alembic upgrade head

test:
	cd backend && python3 -m pytest -v

lint:
	cd backend && ruff check app tests && mypy app

lock:
	cd backend && uv pip compile pyproject.toml --universal --generate-hashes -q -o requirements.lock
	cd backend && uv pip compile pyproject.toml --extra dev --universal --generate-hashes -q -o requirements-dev.lock
	cd frontend && npm install --package-lock-only

openapi:
	cd backend && TESTING=1 python3 -m app.api.openapi_export
	cd frontend && npm run gen:api

rotate-keys:
	$(COMPOSE) exec api python -m app.jobs.rotate_credentials

build:
	$(COMPOSE) build

eval:
	cd backend && python3 -m app.evaluation $(EVAL_ARGS)

eval-faults:
	cd backend && python3 -m app.evaluation faults $(EVAL_ARGS)

smoke:
	curl -sf http://127.0.0.1:8080/api/v1/ready | python3 -m json.tool

backup-dev:
	bash scripts/local_runner/backup_dev.sh

restore-dev:
	bash scripts/local_runner/restore_dev.sh $(BACKUP_DIR)
