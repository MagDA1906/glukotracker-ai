from sqlalchemy import URL

TEST_DATABASE = "glukotracker_test"


def ensure_test_database(url: URL) -> None:
    """Stop the test run unless it targets the test database."""
    if url.database != TEST_DATABASE:
        raise RuntimeError(
            f"Tests must run against '{TEST_DATABASE}', "
            f"but the engine points to '{url.database}'."
        )
