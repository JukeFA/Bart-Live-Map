from homeassistant import config_entries

from .const import DOMAIN


class BartLiveMapConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up the BART Live Map integration."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Create the single supported integration entry."""
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")

        return self.async_create_entry(title="BART Live Map", data={})
