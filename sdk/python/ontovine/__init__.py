"""Read-only, loopback-only client for authorized OntoVine projects."""
from .client import Client, OntoVineError

__all__ = ["Client", "OntoVineError"]
