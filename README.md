# BART Live Map for Home Assistant

This project adds a Home Assistant integration and Lovelace card for a live BART map. Train markers are **estimated from realtime stop predictions** and follow route paths traced to BART's map; they animate along those tracks between 30-second feed updates and are not GPS positions.

## Install

1. Copy `custom_components/bart_live_map` into your Home Assistant `config/custom_components/` directory, or install this repository through HACS as a custom integration repository.
2. Restart Home Assistant, then add **BART Live Map** under **Settings → Devices & services → Add integration**.
   A BART API key is optional; enter one during setup or later through the integration's **Configure** option to enable train car counts. Get a key from the [BART API portal](https://api.bart.gov/).
3. Add the card JavaScript as a dashboard resource at `/bart_live_map/bart-live-map-card.js?v=0.1.2` with resource type **JavaScript module**. The version query ensures Home Assistant browsers fetch updated card code; the integration serves the card and its map assets directly, so no files need to be copied to `config/www/`.
4. Add a **Manual** dashboard card with:

   ```yaml
   type: custom:bart-live-map-card
   entity: sensor.bart_live_map_live_trains
   ```

The integration downloads BART's current GTFS schedule and polls its trip updates and service alerts every 30 seconds. It requires Home Assistant to have internet access.

## Preview

To see the card without a Home Assistant instance, run `python3 -m http.server 8765` from the repository root and open <http://localhost:8765/preview.html>. The preview shows three simulated trains on each of BART's five lines and a sample advisory; it is not connected to the live feed.

## Notes

- BART does not publish precise train GPS locations in these feeds; markers are estimates between scheduled stations.
- Some realtime trip IDs do not match the published schedule, and BART documents gaps in realtime coverage, including the Oakland Airport Connector.
- The card shows every uniquely matched trip update for which a position can be estimated; repeated updates for the same trip are deduplicated. Hover or keyboard-focus a train marker for its line, destination, estimated station segment, and trip ID.
- Train tooltips include the predicted next stop and approximate ETA. Train positions are estimated from stop predictions, not GPS.
- In the card's visual editor, choose a favorite station to show up to five realtime-predicted arrivals there. The optional YAML setting is `favorite_station`, using the station ID from the sensor's `stations` attribute.
- When a BART API key is configured, the card adds car counts from the legacy ETD API only when an estimate can be matched unambiguously to a trip; otherwise the count is omitted.
- ETD lookups are cached for two minutes; the card reports whether car counts are disabled, unavailable, or matched to trains.
- The background and traced route geometry are based on BART's [App Map](https://www.bart.gov/schedules/developers/maps), adapted from Trucy Phan and licensed under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The included map copy is resized to JPEG and train estimates are overlaid. Attribution and modification notice are shown in the card.
- BART open data is subject to its [Developer License Agreement](https://www.bart.gov/dla).
- If feed requests fail, Home Assistant reports the coordinator error and the train sensor becomes unavailable rather than showing stale data as current.
