"""Logging of the application. Nothing private may be logged at any level."""

import logging


def configure_logging() -> None:
    """Show the application's own messages, which Uvicorn leaves without a handler."""
    logger = logging.getLogger("app")

    # Logging configured by whoever starts the API is respected.
    if logger.level == logging.NOTSET:
        logger.setLevel(logging.INFO)
    if not logger.hasHandlers():
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        logger.addHandler(handler)

    # Its debug messages quote malformed responses of the model server.
    logging.getLogger("httpcore").setLevel(logging.INFO)
