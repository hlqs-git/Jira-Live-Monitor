from types import SimpleNamespace

import pytest

from app.schema import upgrade_schema


class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class PostgresSchemaConnection:
    dialect = SimpleNamespace(name="postgresql")

    def __init__(self):
        self.sla_column_type = "integer"
        self.alter_count = 0

    async def execute(self, statement):
        sql = " ".join(str(statement).split())
        if sql.startswith("SELECT data_type"):
            return ScalarResult(self.sla_column_type)
        if sql == "ALTER TABLE issues ALTER COLUMN sla_remaining_ms TYPE BIGINT":
            self.sla_column_type = "bigint"
            self.alter_count += 1
            return ScalarResult(None)
        raise AssertionError(f"unexpected schema statement: {sql}")


@pytest.mark.asyncio
async def test_upgrade_schema_converts_existing_int32_column_once():
    connection = PostgresSchemaConnection()

    await upgrade_schema(connection)
    await upgrade_schema(connection)

    assert connection.sla_column_type == "bigint"
    assert connection.alter_count == 1
