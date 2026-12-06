import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector

from .const import CONF_API_KEY, DOMAIN
from .etd import ETDAuthError, ETDRequestError, async_fetch_etd_estimates


class BartLiveMapConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up the BART Live Map integration."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Create the single supported integration entry."""
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")

        errors = {}
        if user_input is not None:
            api_key = (user_input.get(CONF_API_KEY) or "").strip()
            if api_key:
                try:
                    await async_fetch_etd_estimates(
                        async_get_clientsession(self.hass), api_key
                    )
                except ETDAuthError:
                    errors["base"] = "invalid_api_key"
                except ETDRequestError:
                    errors["base"] = "cannot_connect"
                else:
                    return self.async_create_entry(
                        title="BART Live Map",
                        data={CONF_API_KEY: api_key},
                    )
            else:
                return self.async_create_entry(title="BART Live Map", data={})

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_API_KEY): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    )
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return BartLiveMapOptionsFlow(config_entry)


class BartLiveMapOptionsFlow(config_entries.OptionsFlow):
    """Allow configuring the optional BART API key after setup."""

    def __init__(self, config_entry):
        self.config_entry = config_entry

    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            api_key = (user_input.get(CONF_API_KEY) or "").strip()
            if api_key:
                try:
                    await async_fetch_etd_estimates(
                        async_get_clientsession(self.hass), api_key
                    )
                except ETDAuthError:
                    errors["base"] = "invalid_api_key"
                except ETDRequestError:
                    errors["base"] = "cannot_connect"
                else:
                    return self.async_create_entry(
                        title="",
                        data={CONF_API_KEY: api_key},
                    )
            else:
                return self.async_create_entry(
                    title="",
                    data={CONF_API_KEY: ""},
                )

        api_key = self.config_entry.options.get(
            CONF_API_KEY, self.config_entry.data.get(CONF_API_KEY, "")
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_API_KEY, default=api_key): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    )
                }
            ),
            errors=errors,
        )
