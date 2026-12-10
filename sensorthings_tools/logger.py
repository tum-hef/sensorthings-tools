from __future__ import annotations

import logging
import sys
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path


def get_logger(
    name: str,
    log_file: str = "logs/sta.log",
    verbose: bool = False,
) -> logging.Logger:
    """Create and return a configured logger.

    Writes DEBUG+ to a time-rotating file and, when verbose=True,
    also streams to stdout.
    """
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)

    # Avoid adding duplicate handlers when the logger is reused
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s - %(module)s - %(funcName)s - %(levelname)s - %(message)s"
    )

    file_handler = TimedRotatingFileHandler(
        log_file, when="MIDNIGHT", interval=1, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)
    logger.addHandler(file_handler)

    if verbose:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        console_handler.setLevel(logging.DEBUG)
        logger.addHandler(console_handler)

    return logger
