from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY, DOMAIN, PLATFORMS
from .coordinator import BartLiveMapCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up BART feed polling for a config entry."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if not domain_data.get("assets_registered"):
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    f"/{DOMAIN}",
                    str(Path(__file__).parent / "www"),
                    cache_headers=False,
                )
            ]
        )
        domain_data["assets_registered"] = True

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    api_key = entry.options.get(CONF_API_KEY, entry.data.get(CONF_API_KEY))
    coordinator = BartLiveMapCoordinator(hass, api_key)
    await coordinator.async_config_entry_first_refresh()

    domain_data[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the integration."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False

    hass.data[DOMAIN].pop(entry.entry_id)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
