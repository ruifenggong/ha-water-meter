"""诊断信息：手机号、密码和用户编号均已脱敏。"""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .api import CONF_ARCHIVE_NO, CONF_PASSWORD, CONF_PHONE_NUMBER

TO_REDACT = {CONF_PHONE_NUMBER, CONF_PASSWORD, CONF_ARCHIVE_NO}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    exception = coordinator.last_exception
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "title": entry.title,
        "options": dict(entry.options),
        "last_update_success": coordinator.last_update_success,
        "data": coordinator.data,
        "last_exception": type(exception).__name__ if exception else None,
    }
