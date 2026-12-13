from sqlalchemy.engine import URL

from app.settings import settings

# TLS is always required, without certificate verification, for every database nexus-api
# connects to: its own (psycopg2, via sslmode in build_sql_uri) and datasets. pymssql takes
# the equivalent option as a connect argument; MySQL, MariaDB and Oracle datasets are not
# connected to.
MSSQL_TLS_ARGS = {"encryption": "require"}


def build_sql_uri(
    username=None,
    password=None,
    host=None,
    port=None,
    database=None
) -> URL:
    return URL.create(
        "postgresql",
        username=username or settings.database.user,
        password=password or settings.database.password,
        host=host or settings.database.host,
        port=int(port or settings.database.port),
        database=database or settings.database.name,
        query={"sslmode": "require"},
    )
