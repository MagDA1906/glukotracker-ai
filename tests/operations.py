from app.main import app


def api_operations() -> set[tuple[str, str]]:
    """The method and path of every operation in the OpenAPI schema."""
    return {
        (method, path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }
