"""Config flow: add any number of routers, edit credentials, reauth, options."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow, OptionsFlowWithReload
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import (
    CradlepointApi,
    CradlepointAuthError,
    CradlepointConnectionError,
    CradlepointError,
    DemoCradlepointApi,
)
from .const import (
    CONF_DEMO_MODE,
    CONF_DEMO_MODEL,
    CONF_SCAN_INTERVAL,
    CONF_TIMEOUT,
    CONF_USE_HTTPS,
    CONF_VERIFY_SSL,
    DEFAULT_DEMO_MODEL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMEOUT,
    DEFAULT_USERNAME,
    DEMO_MODELS,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD_FIELD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
PORT_FIELD = vol.All(vol.Coerce(int), vol.Range(0, 65535))


def _options_fields(o: Mapping[str, Any]) -> dict[Any, Any]:
    return {
        vol.Optional(CONF_SCAN_INTERVAL, default=o.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)):
            vol.All(vol.Coerce(int), vol.Range(5, 3600)),
        vol.Optional(CONF_TIMEOUT, default=o.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)):
            vol.All(vol.Coerce(int), vol.Range(3, 120)),
    }


def _user_schema(d: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema({
        vol.Required(CONF_HOST, default=d.get(CONF_HOST, "192.168.0.1")): str,
        vol.Required(CONF_USERNAME, default=d.get(CONF_USERNAME, DEFAULT_USERNAME)): str,
        vol.Optional(CONF_PASSWORD, default=d.get(CONF_PASSWORD, "")): PASSWORD_FIELD,
        vol.Optional(CONF_NAME, default=d.get(CONF_NAME, "")): str,
        vol.Optional(CONF_PORT, default=d.get(CONF_PORT, 0)): PORT_FIELD,
        vol.Optional(CONF_USE_HTTPS, default=d.get(CONF_USE_HTTPS, True)): bool,
        vol.Optional(CONF_VERIFY_SSL, default=d.get(CONF_VERIFY_SSL, False)): bool,
        vol.Optional(CONF_DEMO_MODE, default=d.get(CONF_DEMO_MODE, False)): bool,
        vol.Optional(CONF_DEMO_MODEL, default=d.get(CONF_DEMO_MODEL, DEFAULT_DEMO_MODEL)): vol.In(DEMO_MODELS),
    })


class CradlepointConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _probe(self, data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """Return (product_info, possibly-adjusted data). Tries the other scheme on connect errors."""
        if data.get(CONF_DEMO_MODE):
            api = DemoCradlepointApi(data[CONF_HOST], data.get(CONF_DEMO_MODEL, DEFAULT_DEMO_MODEL),
                                     data.get(CONF_NAME) or data[CONF_HOST])
            return await api.get("status/product_info"), data
        session = async_get_clientsession(self.hass)
        last: Exception | None = None
        https_first = data.get(CONF_USE_HTTPS, True)
        # Never downgrade to plain HTTP when the user asked for a verified certificate
        schemes = (True,) if https_first and data.get(CONF_VERIFY_SSL) else (https_first, not https_first)
        for https in schemes:
            api = CradlepointApi(session, data[CONF_HOST], data[CONF_USERNAME], data[CONF_PASSWORD],
                                 port=data.get(CONF_PORT) or None, use_https=https,
                                 verify_ssl=data.get(CONF_VERIFY_SSL, False), timeout=DEFAULT_TIMEOUT)
            try:
                info = await api.get("status/product_info")
                try:
                    sid = await api.get("config/system/system_id")
                except CradlepointError:
                    sid = None
                info = dict(info or {}, system_id=sid)
                return info, {**data, CONF_USE_HTTPS: https}
            except CradlepointConnectionError as err:
                last = err
        raise last or CradlepointConnectionError("unreachable")

    async def _validate(self, data: dict[str, Any], errors: dict[str, str]):
        try:
            return await self._probe(data)
        except CradlepointAuthError:
            errors["base"] = "invalid_auth"
        except CradlepointConnectionError:
            errors["base"] = "cannot_connect"
        except CradlepointError as err:
            _LOGGER.warning("Cradlepoint probe failed: %s", err)
            errors["base"] = "not_cradlepoint"
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error probing Cradlepoint")
            errors["base"] = "unknown"
        return None, data

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = user_input[CONF_HOST].strip()
            info, data = await self._validate(user_input, errors)
            if info is not None:
                uid = info.get("mac0") or data[CONF_HOST]
                if data.get(CONF_DEMO_MODE):
                    uid = f"demo_{uid}"
                await self.async_set_unique_id(uid.lower())
                self._abort_if_unique_id_configured(updates={CONF_HOST: data[CONF_HOST]})
                title = data.get(CONF_NAME) or info.get("system_id") or info.get("product_name") or data[CONF_HOST]
                return self.async_create_entry(title=title, data=data)
        return self.async_show_form(step_id="user", data_schema=_user_schema(user_input or {}), errors=errors)

    @staticmethod
    def _is_other_router(entry: ConfigEntry, info: Mapping[str, Any]) -> bool:
        """True when the probed router is not the one this entry was made for."""
        mac = info.get("mac0")
        return bool(mac and not entry.data.get(CONF_DEMO_MODE) and entry.unique_id
                    and ":" in entry.unique_id and mac.lower() != entry.unique_id)

    # ---------------------------------------- edit name, connection, polling
    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        demo = entry.data.get(CONF_DEMO_MODE, False)
        errors: dict[str, str] = {}
        if user_input is not None:
            changes = dict(user_input)
            title = changes.pop(CONF_NAME, "").strip() or entry.title
            options = {**entry.options, CONF_SCAN_INTERVAL: changes.pop(CONF_SCAN_INTERVAL),
                       CONF_TIMEOUT: changes.pop(CONF_TIMEOUT)}
            if CONF_HOST in changes:
                changes[CONF_HOST] = changes[CONF_HOST].strip()
            if not changes.get(CONF_PASSWORD):
                changes.pop(CONF_PASSWORD, None)  # blank = keep the stored one
            info, data = await self._validate({**entry.data, **changes}, errors)
            if info is not None:
                if self._is_other_router(entry, info):
                    errors["base"] = "wrong_router"
                else:
                    return self.async_update_reload_and_abort(entry, title=title, data=data, options=options)
        d = {**entry.data, **entry.options, CONF_NAME: entry.title, **(user_input or {})}
        fields: dict[Any, Any] = {vol.Optional(CONF_NAME, default=d[CONF_NAME]): str}
        if demo:
            fields[vol.Optional(CONF_DEMO_MODEL, default=d.get(CONF_DEMO_MODEL, DEFAULT_DEMO_MODEL))] = \
                vol.In(DEMO_MODELS)
        else:
            fields |= {
                vol.Required(CONF_HOST, default=d.get(CONF_HOST, "")): str,
                vol.Required(CONF_USERNAME, default=d.get(CONF_USERNAME, DEFAULT_USERNAME)): str,
                # No default: the stored password is never sent to the browser
                vol.Optional(CONF_PASSWORD): PASSWORD_FIELD,
                vol.Optional(CONF_PORT, default=d.get(CONF_PORT, 0)): PORT_FIELD,
                vol.Optional(CONF_USE_HTTPS, default=d.get(CONF_USE_HTTPS, True)): bool,
                vol.Optional(CONF_VERIFY_SSL, default=d.get(CONF_VERIFY_SSL, False)): bool,
            }
        fields |= _options_fields(d)
        return self.async_show_form(step_id="reconfigure", data_schema=vol.Schema(fields), errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            info, data = await self._validate({**entry.data, **user_input}, errors)
            if info is not None:
                if self._is_other_router(entry, info):
                    errors["base"] = "wrong_router"
                else:
                    return self.async_update_reload_and_abort(entry, data=data)
        schema = vol.Schema({
            vol.Required(CONF_USERNAME, default=entry.data.get(CONF_USERNAME, DEFAULT_USERNAME)): str,
            vol.Required(CONF_PASSWORD): PASSWORD_FIELD,
        })
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors,
                                    description_placeholders={"host": entry.data.get(CONF_HOST, "")})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return CradlepointOptionsFlow()


class CradlepointOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(step_id="init",
                                    data_schema=vol.Schema(_options_fields(self.config_entry.options)))
