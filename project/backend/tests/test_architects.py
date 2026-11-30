from pathlib import Path

from sqlalchemy import text

from app.persistence.workflow import WorkflowStore

SQL = (
    Path(__file__).resolve().parents[1]
    / "app/persistence/migrations/003_architects.sql"
)


def test_architects_come_from_the_database():
    store = WorkflowStore("sqlite:///:memory:")
    assert store.architects() == []

    insert = SQL.read_text(encoding="utf-8").split("INSERT", 1)[1]
    with store.engine.begin() as db:
        db.execute(text("INSERT" + insert.replace("ON CONFLICT (id) DO NOTHING", "")))

    found = store.architects()
    assert len(found) == 4
    assert store.architect("marco-rodriguez")["github_login"] == "marcor0311"
    assert store.architect("missing") is None
