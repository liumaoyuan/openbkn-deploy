#!/usr/bin/env python3
"""Provision the platform-internal MariaDB control database.

Standard deployments keep the control database inside the bundled MariaDB. The
application creates its schema and platform metadata on startup; Studio does not
expose an external control-database setup flow.
"""

from __future__ import annotations

import os
import re
import time
from urllib.parse import quote

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main() -> None:
    value = os.getenv("DATA_INGESTION_DATABASE_URL", "").strip()
    internal_enabled = os.getenv(
        "DATA_INGESTION_INTERNAL_CONTROL_DATABASE",
        "false",
    ).strip().lower() in {"1", "true", "yes"}
    if internal_enabled:
        password = os.getenv("MARIADB_PASSWORD", "").strip()
        if not password:
            raise RuntimeError("内部控制库缺少 MARIADB_PASSWORD")
        host = os.getenv("MARIADB_HOST", "mariadb").strip() or "mariadb"
        port = os.getenv("MARIADB_PORT", "3306").strip() or "3306"
        user = os.getenv("MARIADB_USER", "jiuge-bkn").strip() or "jiuge-bkn"
        database = (
            os.getenv("DATA_INGESTION_CONTROL_DATABASE_NAME", "adp").strip()
            or "adp"
        )
        value = (
            f"mysql+pymysql://{quote(user, safe='')}:{quote(password, safe='')}"
            f"@{host}:{port}/{database}?charset=utf8mb4"
        )
    if not value:
        print(
            "Internal control database is disabled and no control database URL "
            "was provided."
        )
        return

    url = make_url(value)
    backend = url.get_backend_name()
    if backend not in {"mysql", "mariadb", "postgresql"}:
        raise RuntimeError("数据入库控制库必须使用 MySQL/MariaDB/PostgreSQL")

    database = (url.database or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", database):
        raise RuntimeError("DATA_INGESTION_DATABASE_URL 必须包含合法的数据库名")

    engine = None
    last_error: Exception | None = None
    for _ in range(30):
        try:
            server_url = (
                url.set(database="postgres")
                if backend == "postgresql"
                else url.set(database=None)
            )
            engine = create_engine(
                server_url,
                pool_pre_ping=True,
                connect_args={"connect_timeout": 10},
            )
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            break
        except Exception as error:
            last_error = error
            if engine is not None:
                engine.dispose()
                engine = None
            time.sleep(2)
    if engine is None:
        raise RuntimeError(f"内部控制库 MariaDB 连接失败: {last_error}")
    try:
        with engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            if backend == "postgresql":
                exists = connection.scalar(
                    text(
                        "SELECT 1 FROM pg_database "
                        "WHERE datname = :database"
                    ),
                    {"database": database},
                )
            else:
                exists = connection.scalar(
                    text("SHOW DATABASES LIKE :database"),
                    {"database": database},
                )
            if exists is None:
                if backend == "postgresql":
                    create_sql = f'CREATE DATABASE "{database}"'
                else:
                    create_sql = (
                        f"CREATE DATABASE `{database}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )
                connection.execute(
                    text(create_sql)
                )
                print(f"database created: {database}")
            else:
                print(f"database exists: {database}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
