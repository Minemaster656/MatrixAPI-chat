"""matrixapibot — лёгкая async-библиотека для ботов MatrixAPI."""

from .bot import Bot
from .types import (
    Account,
    Disconnect,
    Exit,
    Location,
    Me,
    Message,
    Moved,
    Notice,
    Presence,
    Room,
    ServerError,
    Turn,
)

__version__ = "0.1.0"

__all__ = [
    "Account",
    "Bot",
    "Disconnect",
    "Exit",
    "Location",
    "Me",
    "Message",
    "Moved",
    "Notice",
    "Presence",
    "Room",
    "ServerError",
    "Turn",
    "__version__",
]
