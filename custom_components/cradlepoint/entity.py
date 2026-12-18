"""Base entity for Cradlepoint."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import CradlepointCoordinator


class CradlepointEntity(CoordinatorEntity[CradlepointCoordinator]):
    """Common base. ``cp_role`` / ``cp_key`` attributes let the Lovelace card
    discover entities without relying on entity_id naming."""

    _attr_has_entity_name = True
    cp_role: str = ""
    cp_key: Any = None

    def __init__(self, coordinator: CradlepointCoordinator, key: str, name: str) -> None:
        super().__init__(coordinator)
        base = coordinator.config_entry.unique_id or coordinator.config_entry.entry_id
        self._attr_unique_id = f"{base}_{key}"
        self._attr_name = name
        self._attr_device_info = coordinator.device_info

    def cp_attrs(self) -> dict[str, Any]:
        return {}

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {"cp_role": self.cp_role}
        if self.cp_key is not None:
            attrs["cp_key"] = self.cp_key
        if self.coordinator.data is not None:
            attrs.update(self.cp_attrs())
        return attrs
