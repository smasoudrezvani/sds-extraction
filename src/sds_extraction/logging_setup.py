"""Configure logging once per run: console INFO, UTF-8 file DEBUG."""

import logging
import sys
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)s %(module)s %(message)s"
# example line: 2026-12-12 14:03:11,402 INFO cli run_id=20261212T130311Z-a1b2c3


def setup_logging(run_id: str, log_dir: Path) -> Path:
    """Send logs to the console (INFO) and to logs/run_<run_id>.log (DEBUG, UTF-8).

    Args:
        run_id: Identifier of this run; it names the log file.
        log_dir: Folder for the log file; created if missing.

    Returns:
        Path of the log file.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"run_{run_id}.log"
    formatter = logging.Formatter(LOG_FORMAT)

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    # A Windows console may not encode "≥": escape such characters instead of crashing.
    sys.stderr.reconfigure(errors="backslashreplace")
    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    root = logging.getLogger()
    for handler in root.handlers[:]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(logging.DEBUG)
    root.addHandler(file_handler)
    root.addHandler(console_handler)
    return log_path
