from sqlalchemy import text


SLA_COLUMN_TYPE_QUERY = text(
    """
    SELECT data_type
    FROM information_schema.columns
    WHERE table_schema = current_schema()
      AND table_name = 'issues'
      AND column_name = 'sla_remaining_ms'
    """
)
ALTER_SLA_COLUMN_TO_BIGINT = text(
    "ALTER TABLE issues ALTER COLUMN sla_remaining_ms TYPE BIGINT"
)


async def upgrade_schema(conn) -> None:
    """Apply idempotent database upgrades required by the current model."""
    dialect_name = getattr(getattr(conn, "dialect", None), "name", None)
    if dialect_name != "postgresql":
        return

    result = await conn.execute(SLA_COLUMN_TYPE_QUERY)
    if result.scalar_one_or_none() == "integer":
        await conn.execute(ALTER_SLA_COLUMN_TO_BIGINT)
