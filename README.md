# BART Live Map for Home Assistant

This project adds a Home Assistant integration and Lovelace card for a live BART map. Train markers are **estimated from realtime stop predictions** and follow route paths traced to BART's map; they animate along those tracks between 30-second feed updates and are not GPS positions.

## Install

1. Copy `custom_components/bart_live_map` into your Home Assistant `config/custom_components/` directory, or install this repository through HACS as a custom integration repository.
2. Copy `custom_components/bart_live_map/www/bart-live-map-card.js`, `custom_components/bart_live_map/www/bart_app_map.jpg`, and `custom_components/bart_live_map/www/bart_map_routes.json` to `config/www/`.
3. Restart Home Assistant, then add **BART Live Map** under **Settings → Devices & services → Add integration**.
4. Add the card JavaScript as a dashboard resource at `/local/bart-live-map-card.js` with resource type **JavaScript module**.
5. Add a **Manual** dashboard card with:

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
- The background and traced route geometry are based on BART's [App Map](https://www.bart.gov/schedules/developers/maps), adapted from Trucy Phan and licensed under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The included map copy is resized to JPEG and train estimates are overlaid. Attribution and modification notice are shown in the card.
- BART open data is subject to its [Developer License Agreement](https://www.bart.gov/dla).
- If feed requests fail, Home Assistant reports the coordinator error and the train sensor becomes unavailable rather than showing stale data as current.
