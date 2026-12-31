"""配置流程。"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    CONF_ARCHIVE_LABEL,
    CONF_ARCHIVE_NO,
    CONF_PASSWORD,
    CONF_PHONE_NUMBER,
    CONF_SCAN_INTERVAL,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    WatergddAuthError,
    WatergddClient,
    WatergddConnectionError,
    WatergddError,
    mask_archive_no,
)

PHONE_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.TEL))
PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def _fetch_archives(
    hass: HomeAssistant,
    phone_number: str,
    password: str,
) -> list[dict[str, str]]:
    """用独立的临时会话登录并读取用户编号列表。"""
    session = async_create_clientsession(hass, verify_ssl=True)
    client = WatergddClient(session, phone_number, password)
    try:
        await client.async_login()
        return await client.async_fetch_archives()
    finally:
        await client.async_close()


def _archive_unique_id(archive_no: str) -> str:
    digest = hashlib.sha256(archive_no.encode("utf-8")).hexdigest()[:16]
    return f"{DOMAIN}_{digest}"


def _error_key(err: WatergddError) -> str:
    if isinstance(err, WatergddAuthError):
        return "invalid_auth"
    if isinstance(err, WatergddConnectionError):
        return "cannot_connect"
    return "unknown"


class WatergddConfigFlow(ConfigFlow, domain=DOMAIN):
    """登录供水账号，必要时选择用户编号。"""

    VERSION = 1

    def __init__(self) -> None:
        self._pending: dict[str, Any] | None = None
        self._reauth_entry: ConfigEntry | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return WatergddOptionsFlow()

    async def _create_entry(
        self,
        phone_number: str,
        password: str,
        archive: Mapping[str, str],
    ) -> ConfigFlowResult:
        archive_no = archive["archive_no"]
        await self.async_set_unique_id(_archive_unique_id(archive_no))
        self._abort_if_unique_id_configured()
        label = mask_archive_no(archive_no)
        return self.async_create_entry(
            title=f"{DEFAULT_NAME} {label}",
            data={
                CONF_PHONE_NUMBER: phone_number,
                CONF_PASSWORD: password,
                CONF_ARCHIVE_NO: archive_no,
                CONF_ARCHIVE_LABEL: label,
            },
        )

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """输入网上营业厅的手机号和密码。"""
        errors: dict[str, str] = {}
        if user_input is not None:
            phone_number = str(user_input.get(CONF_PHONE_NUMBER, "")).strip()
            password = str(user_input.get(CONF_PASSWORD, ""))
            if not phone_number or not password:
                errors["base"] = "invalid_auth"
            else:
                try:
                    archives = await _fetch_archives(self.hass, phone_number, password)
                except WatergddError as err:
                    errors["base"] = _error_key(err)
                else:
                    if not archives:
                        errors["base"] = "no_archives"
                    elif len(archives) == 1:
                        return await self._create_entry(phone_number, password, archives[0])
                    else:
                        self._pending = {
                            "phone_number": phone_number,
                            "password": password,
                            "archives": archives,
                        }
                        return await self.async_step_select_archive()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PHONE_NUMBER): PHONE_SELECTOR,
                    vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
        )

    async def async_step_select_archive(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """账号下有多个用户编号时让用户选一个。"""
        if self._pending is None:
            return self.async_abort(reason="unknown")
        archives: list[dict[str, str]] = self._pending["archives"]
        if user_input is not None:
            archive_no = str(user_input.get(CONF_ARCHIVE_NO, ""))
            archive = next((a for a in archives if a["archive_no"] == archive_no), None)
            if archive is None:
                return self.async_abort(reason="unknown")
            if self._reauth_entry is not None:
                return await self._update_entry(archive)
            return await self._create_entry(
                self._pending["phone_number"],
                self._pending["password"],
                archive,
            )
        return self.async_show_form(
            step_id="select_archive",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ARCHIVE_NO): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=a["archive_no"], label=a["label"])
                                for a in archives
                            ]
                        )
                    )
                }
            ),
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """认证失败后由 HA 触发。"""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """重新输入手机号和密码，并核对用户编号是否仍在该账号下。"""
        entry = self._reauth_entry
        if entry is None:
            return self.async_abort(reason="unknown")
        errors: dict[str, str] = {}
        if user_input is not None:
            phone_number = str(user_input.get(CONF_PHONE_NUMBER, "")).strip()
            password = str(user_input.get(CONF_PASSWORD, ""))
            if not phone_number or not password:
                errors["base"] = "invalid_auth"
            else:
                try:
                    archives = await _fetch_archives(self.hass, phone_number, password)
                except WatergddError as err:
                    errors["base"] = _error_key(err)
                else:
                    if not archives:
                        errors["base"] = "no_archives"
                    else:
                        self._pending = {
                            "phone_number": phone_number,
                            "password": password,
                            "archives": archives,
                        }
                        current = entry.data.get(CONF_ARCHIVE_NO)
                        original = next(
                            (a for a in archives if a["archive_no"] == current),
                            None,
                        )
                        if original is not None:
                            return await self._update_entry(original)
                        if len(archives) == 1:
                            return await self._update_entry(archives[0])
                        return await self.async_step_select_archive()
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_PHONE_NUMBER,
                        default=entry.data.get(CONF_PHONE_NUMBER, ""),
                    ): PHONE_SELECTOR,
                    vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
            description_placeholders={
                "archive": mask_archive_no(entry.data.get(CONF_ARCHIVE_NO, ""))
            },
        )

    async def _update_entry(self, archive: Mapping[str, str]) -> ConfigFlowResult:
        entry = self._reauth_entry
        if entry is None or self._pending is None:
            return self.async_abort(reason="unknown")
        archive_no = archive["archive_no"]
        label = mask_archive_no(archive_no)
        await self.async_set_unique_id(_archive_unique_id(archive_no))
        return self.async_update_reload_and_abort(
            entry,
            unique_id=_archive_unique_id(archive_no),
            title=f"{DEFAULT_NAME} {label}",
            data={
                **entry.data,
                CONF_PHONE_NUMBER: self._pending["phone_number"],
                CONF_PASSWORD: self._pending["password"],
                CONF_ARCHIVE_NO: archive_no,
                CONF_ARCHIVE_LABEL: label,
            },
            reason="reauth_successful",
        )


class WatergddOptionsFlow(OptionsFlow):
    """调整刷新间隔。"""

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])}
            )
        current = int(
            self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    )
                }
            ),
        )
