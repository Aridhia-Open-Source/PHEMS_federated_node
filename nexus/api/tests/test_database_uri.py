from app.database.uri import build_sql_uri


def test_build_sql_uri_escapes_credentials_and_requires_ssl():
    url = build_sql_uri(username="us@er", password="p@ss/w:rd#1", host="db", port=5432, database="fn")
    assert url.password == "p@ss/w:rd#1"
    rendered = url.render_as_string(hide_password=False)
    assert rendered == "postgresql://us%40er:p%40ss%2Fw%3Ard%231@db:5432/fn?sslmode=require"
