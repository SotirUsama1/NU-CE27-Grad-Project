import logging


def setup_logging() -> None:
    """Configure logging for the standalone agent worker."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
