import logging
import os
from contextvars import ContextVar

logger = logging.getLogger(__name__)

# Request-local active workspace (never shared across concurrent users in global RAM)
_active_workspace_var: ContextVar[str | None] = ContextVar("active_workspace_id", default=None)


def get_active_workspace() -> str:
    """Retrieve the current request's active workspace ID."""
    if os.environ.get("TEST_MODE", "").lower() in ("1", "true", "yes"):
        return _active_workspace_var.get() or "TEST"
    return _active_workspace_var.get() or "ws_prod_00000001"


def set_active_workspace(workspace_id: str) -> None:
    """Set the current request's active workspace ID in a ContextVar."""
    if os.environ.get("TEST_MODE", "").lower() in ("1", "true", "yes"):
        cleaned = (workspace_id or "TEST").strip()
        if cleaned.upper() in ("PRODUCTION", "QA"):
            cleaned = "TEST"
        _active_workspace_var.set(cleaned or "TEST")
        return
    if workspace_id:
        cleaned = workspace_id.strip()
        if cleaned.upper() in ("QA", "TEST"):
            cleaned = "ws_prod_00000001"
        if cleaned:
            _active_workspace_var.set(cleaned)


