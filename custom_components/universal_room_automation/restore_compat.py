"""Version-tolerant read of a RestoreEntity stored state.

RESTORE-STATE-HA2026-11-COMPAT-1. HA 2026.11 removed
``RestoreStateData.last_states`` (dict keyed by entity_id) and replaced it
with ``last_states_by_entity_id`` / ``last_states_by_entity_registry_id`` plus
``async_get_stored_state(entity_id)``, which resolves the registry id first.
Older HA (2026.2, the test venv) has only ``last_states``. Every URA read of a
stored state goes through ``get_stored_state`` so both shapes work.

No Home Assistant imports here on purpose: callers already hold the
``RestoreStateData`` instance, and the extracted-function tests run this with
a faked ``homeassistant.helpers`` package.
"""

from __future__ import annotations

from typing import Any


def get_stored_state(restore_data: Any, entity_id: str) -> Any | None:
    """Return the ``StoredState`` for ``entity_id``, or None.

    Uses ``async_get_stored_state`` when the instance has it (HA 2026.11+),
    else ``last_states.get`` (older HA). Neither present -> None.
    """
    if restore_data is None or not entity_id:
        return None
    getter = getattr(restore_data, "async_get_stored_state", None)
    if callable(getter):
        return getter(entity_id)
    return (getattr(restore_data, "last_states", None) or {}).get(entity_id)
