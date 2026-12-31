"""水表数据更新协调器。"""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    CONF_ARCHIVE_NO,
    CONF_SCAN_INTERVAL,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    WatergddAuthError,
    WatergddClient,
    WatergddError,
)

_LOGGER = logging.getLogger(__name__)


class WatergddCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """定时拉取抄表数据；登录失效时重新登录一次，凭据错误交给重新认证流程。"""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: WatergddClient,
    ) -> None:
        self.client = client
        self.archive_no = entry.data[CONF_ARCHIVE_NO]
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DEFAULT_NAME,
            update_interval=timedelta(
                seconds=int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
            ),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.client.async_fetch_reading(self.archive_no)
        except WatergddAuthError:
            # 令牌只在内存里保存，过期或 HA 长时间运行后可能失效：重新登录一次。
            self.client.invalidate_token()
            try:
                await self.client.async_login()
                return await self.client.async_fetch_reading(self.archive_no)
            except WatergddAuthError as err:
                raise ConfigEntryAuthFailed("供水账号认证失败，请重新认证") from err
            except WatergddError as err:
                raise UpdateFailed(f"水表数据更新失败：{err}") from err
        except WatergddError as err:
            raise UpdateFailed(f"水表数据更新失败：{err}") from err
