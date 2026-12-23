import sqlalchemy as sa
from alembic import op

revision = "0025_card_captions"
down_revision = "0024_accounts"
branch_labels = None
depends_on = None

PART_SEPARATOR = "/"


def _purpose(db: sa.engine.Connection, run_id: str, part: str) -> str:
    found = db.execute(
        sa.text("SELECT evidence_json FROM run_evidence WHERE run_id = :run_id AND evidence_id = :evidence_id"),
        {"run_id": run_id, "evidence_id": part.partition(PART_SEPARATOR)[0]},
    ).first()
    evidence = found[0] if found else None
    return str(evidence.get("purpose") or "").strip() if isinstance(evidence, dict) else ""


def upgrade() -> None:
    db = op.get_bind()
    pins = db.execute(
        sa.text("SELECT p.pin_id, p.run_id, p.part FROM pins p JOIN runs r ON r.run_id = p.run_id WHERE p.part <> '' AND p.question_text = r.question")
    ).fetchall()
    for pin_id, run_id, part in pins:
        purpose = _purpose(db, run_id, part)
        if purpose:
            db.execute(sa.text("UPDATE pins SET question_text = :purpose WHERE pin_id = :pin_id"), {"purpose": purpose, "pin_id": pin_id})


def downgrade() -> None:
    db = op.get_bind()
    pins = db.execute(
        sa.text("SELECT p.pin_id, p.run_id, p.part, p.question_text, r.question FROM pins p JOIN runs r ON r.run_id = p.run_id WHERE p.part <> ''")
    ).fetchall()
    for pin_id, run_id, part, caption, question in pins:
        if caption != question and caption == _purpose(db, run_id, part):
            db.execute(sa.text("UPDATE pins SET question_text = :question WHERE pin_id = :pin_id"), {"question": question, "pin_id": pin_id})
