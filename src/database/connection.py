"""PostgreSQL connection pool and schema initialization helpers."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def create_pool(
    database_url: str,
    min_size: int = 1,
    max_size: int = 5,
) -> ConnectionPool:
    """Create and open a psycopg ConnectionPool (resilient to Neon idle timeouts)."""
    pool = ConnectionPool(
        conninfo=database_url,
        min_size=min_size,
        max_size=max_size,
        max_idle=240,
        check=ConnectionPool.check_connection,
        kwargs={"row_factory": dict_row},
        open=True,
    )
    return pool


@contextmanager
def get_connection(pool: ConnectionPool) -> Iterator[Connection]:
    """Yield a connection from the pool."""
    with pool.connection() as conn:
        yield conn


def check_db_health(pool: ConnectionPool) -> bool:
    """Execute a lightweight query to verify PostgreSQL connectivity."""
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 AS ok;")
        row = cur.fetchone()
        return bool(row and row.get("ok") == 1)


def apply_schema(pool: ConnectionPool, schema_path: Path = SCHEMA_PATH) -> None:
    """Apply the idempotent SQL schema to PostgreSQL."""
    sql = schema_path.read_text(encoding="utf-8")
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
