"""
Who this board is.

A board answers with a serial, not a nickname: `JetsonNano` followed by eight
hexadecimal digits in uppercase. The serial is assigned once, on the first
boot, and kept in the board's own data directory, so the same board keeps the
same name for the rest of its life and the desk can tell two boards apart.

The board says what it is and nothing more: the operator reads a serial and a
hardware model, never a promise about what the board can do.
"""

import os
import re
import secrets

from app.config import settings

BOARD_ID_PATTERN = re.compile(r"^JetsonNano[0-9A-F]{8}$")

# What this board is, in the words the operator reads.
HARDWARE_TYPE = "NVIDIA Jetson Nano Developer Kit (4GB)"
CONNECTION_TYPE = "Direct Edge Link"


def _generate_board_id() -> str:
    return f"JetsonNano{secrets.token_hex(4).upper()}"


def board_id() -> str:
    """
    The serial of this board.

    Priority: the environment (the board runtime assigns it), then the serial
    kept on disk, and only then a new one. A board that restarts keeps its
    serial; a board that is replaced gets a new one.
    """
    configured = (os.getenv("NEARDESK_BOARD_ID") or "").strip()
    if BOARD_ID_PATTERN.match(configured):
        return configured

    serial_file = settings.DATA_DIR / "board_id"
    try:
        if serial_file.exists():
            stored = serial_file.read_text(encoding="utf-8").strip()
            if BOARD_ID_PATTERN.match(stored):
                return stored
        serial = _generate_board_id()
        serial_file.parent.mkdir(parents=True, exist_ok=True)
        serial_file.write_text(serial, encoding="utf-8")
        return serial
    except OSError:
        return _generate_board_id()
