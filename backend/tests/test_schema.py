from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.models import Issue


def test_issue_sla_remaining_supports_values_outside_int32():
    ddl = str(CreateTable(Issue.__table__).compile(dialect=postgresql.dialect()))

    assert "sla_remaining_ms BIGINT" in ddl
