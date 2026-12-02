"""Initialize PostgreSQL schema and seed synthetic blocklist entries."""

import sys

from src.database.connection import apply_schema, check_db_health, create_pool
from src.database.repository import VendorRepository
from src.settings import get_settings, load_blocklist
from src.utils.logger import get_logger


def main() -> int:
    settings = get_settings()
    logger = get_logger("init_db", settings.log_level)

    pool = create_pool(
        settings.database_url,
        min_size=settings.database_pool_min_size,
        max_size=settings.database_pool_max_size,
    )
    try:
        if not check_db_health(pool):
            logger.error("Database health check failed")
            return 1
        apply_schema(pool)
        blocklist = load_blocklist()
        repo = VendorRepository(pool)
        repo.seed_blocklist(blocklist.entries)
        logger.info(
            "Database initialized successfully",
            extra={"context": {"blocklist_entries": len(blocklist.entries)}},
        )
        return 0
    finally:
        pool.close()


if __name__ == "__main__":
    sys.exit(main())
