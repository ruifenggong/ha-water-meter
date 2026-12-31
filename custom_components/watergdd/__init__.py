"""Home Assistant integration for water meter data."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import CONF_PASSWORD, CONF_PHONE_NUMBER, WatergddClient
from .coordinator import WatergddCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """创建客户端和协调器，等待首次取数成功后加载传感器。"""
    session = async_create_clientsession(hass, verify_ssl=True)
    client = WatergddClient(
        session,
        entry.data[CONF_PHONE_NUMBER],
        entry.data[CONF_PASSWORD],
    )
    coordinator = WatergddCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """卸载传感器。"""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        entry.runtime_data = None
    return unload_ok


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """选项变更后重新加载条目。"""
    await hass.config_entries.async_reload(entry.entry_id)
