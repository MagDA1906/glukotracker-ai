import pytest
from sqlalchemy import make_url

from tests.database_guard import ensure_test_database


@pytest.mark.parametrize("database", ["glukotracker", "glukotracker_test_copy"])
def test_other_databases_are_rejected(database: str):
    url = make_url(f"postgresql+psycopg://app:hidden@localhost/{database}")

    with pytest.raises(RuntimeError, match=f"'{database}'") as error:
        ensure_test_database(url)

    assert "hidden" not in str(error.value)


def test_test_database_is_accepted():
    ensure_test_database(make_url("postgresql+psycopg://localhost/glukotracker_test"))
