const MAP_BOUNDS = {
  minLon: -122.58,
  maxLon: -121.72,
  minLat: 37.35,
  maxLat: 38.12,
};
const VIEW_WIDTH = 1000;
const VIEW_HEIGHT = 760;
const LATITUDE_SCALE = Math.cos((MAP_BOUNDS.minLat + MAP_BOUNDS.maxLat) / 2 * Math.PI / 180);
const BART_MAP_SIZE = 1275;

class BartLiveMapCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("bart-live-map-card-editor");
  }

  static getStubConfig() {
    return { entity: "sensor.bart_live_map_live_trains" };
  }

  setConfig(config) {
    this._config = {
      entity: "sensor.bart_live_map_live_trains",
      mapImage: "/bart_live_map/bart_app_map.jpg",
      mapRoutes: "/bart_live_map/bart_map_routes.json?v=0.1.2",
      ...config,
    };
    if (!this._config.entity) {
      throw new Error("Set the BART Live Map sensor entity.");
    }
    this._loadMapRoutes();
    this._render();
  }

  _loadMapRoutes() {
    if (this._mapRoutesUrl === this._config.mapRoutes) return;
    this._mapRoutesUrl = this._config.mapRoutes;
    this._mapRoutes = null;
    this._mapRoutesError = null;
    const url = this._mapRoutesUrl;
    fetch(url)
      .then((response) => {
        if (!response.ok) {
          throw new Error(`HTTP ${response.status} loading ${url}`);
        }
        return response.json();
      })
      .then((routes) => {
        if (!routes?.routes) {
          throw new Error("The BART map route data is missing route geometry.");
        }
        if (this._mapRoutesUrl !== url) return;
        this._mapRoutes = routes;
        this._render();
      })
      .catch((error) => {
        if (this._mapRoutesUrl !== url) return;
        this._mapRoutesError = error;
        console.error("Unable to load BART map route geometry.", error);
        this._render();
      });
  }

  set hass(hass) {
    const entity = this._config && hass.states[this._config.entity];
    const updatedAt = entity?.attributes?.last_updated;
    if (updatedAt && updatedAt !== this._snapshotTimestamp) {
      this._previousPositions = this._currentPositions;
      this._animationStartedAt = Date.now();
      this._snapshotTimestamp = updatedAt;
    }
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 7;
  }

  _point({ lat, lon }) {
    if (this._config.mapImage) {
      // Fallback for positions without station anchors on the schematic map.
      const x =
        (1532.7 * (lon + 122.19115) + 189.34 * (lat - 37.73519) + 587.35) /
        BART_MAP_SIZE *
        VIEW_WIDTH;
      const y =
        (-69.61 * (lon + 122.19115) - 1730.99 * (lat - 37.73519) + 589.73) /
        BART_MAP_SIZE *
        VIEW_WIDTH;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }

    const minX = MAP_BOUNDS.minLon * LATITUDE_SCALE;
    const maxX = MAP_BOUNDS.maxLon * LATITUDE_SCALE;
    const x = ((lon * LATITUDE_SCALE - minX) / (maxX - minX)) * VIEW_WIDTH;
    const y = ((MAP_BOUNDS.maxLat - lat) / (MAP_BOUNDS.maxLat - MAP_BOUNDS.minLat)) * VIEW_HEIGHT;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }

  _trainRoute(train) {
    const family = String(train.line ?? "").split("-", 1)[0];
    const [fromId, toId] = train.between_station_ids ?? [];
    const route = this._mapRoutes?.routes[family];
    if (!Array.isArray(route?.path) || route.path.length < 2) {
      return null;
    }

    const from = route.stations[fromId]?.progress;
    const to = route.stations[toId]?.progress;
    if (!Number.isFinite(from) || !Number.isFinite(to)) return null;
    const segmentProgress = train.segment_progress ?? 1;
    return {
      key: this._segmentKey(family, fromId, toId),
      points: route.path,
      progress: from + (to - from) * segmentProgress,
    };
  }

  _segmentKey(family, fromId, toId) {
    return `${family}|${fromId}|${toId}`;
  }

  _positionOnPath(points, progress) {
    const lengths = points.slice(1).map((point, index) => {
      const previous = points[index];
      return Math.hypot(point[0] - previous[0], point[1] - previous[1]);
    });
    const total = lengths.reduce((sum, length) => sum + length, 0);
    if (!total) return points[0];
    let remaining = Math.min(1, Math.max(0, progress ?? 1)) * total;
    for (let index = 0; index < lengths.length; index += 1) {
      if (remaining <= lengths[index]) {
        const fraction = lengths[index] ? remaining / lengths[index] : 0;
        return [
          points[index][0] + (points[index + 1][0] - points[index][0]) * fraction,
          points[index][1] + (points[index + 1][1] - points[index][1]) * fraction,
        ];
      }
      remaining -= lengths[index];
    }
    return points.at(-1);
  }

  _pathSlice(points, fromProgress, toProgress) {
    const lengths = points.slice(1).map((point, index) =>
      Math.hypot(point[0] - points[index][0], point[1] - points[index][1]),
    );
    const total = lengths.reduce((sum, length) => sum + length, 0);
    if (!total) return points;
    if (fromProgress > toProgress) {
      return this._pathSlice(points, toProgress, fromProgress).reverse();
    }

    const start = fromProgress * total;
    const end = toProgress * total;
    const result = [this._positionOnPath(points, fromProgress)];
    let travelled = 0;
    for (let index = 0; index < lengths.length; index += 1) {
      travelled += lengths[index];
      if (travelled > start && travelled < end) result.push(points[index + 1]);
    }
    result.push(this._positionOnPath(points, toProgress));
    return result;
  }

  _motionPath(previous, current) {
    if (!previous?.route || !current.route) return null;
    if (previous.route.key !== current.route.key) return null;
    return this._pathSlice(
      current.route.points,
      previous.progress,
      current.progress,
    );
  }

  _trainPoint(train) {
    const route = this._trainRoute(train);
    if (route) {
      const [x, y] = this._positionOnPath(route.points, route.progress);
      return {
        point: `${x.toFixed(1)},${y.toFixed(1)}`,
        route,
        progress: route.progress,
      };
    }

    const family = String(train.line ?? "").split("-", 1)[0];
    const mapRoute = this._mapRoutes?.routes[family];
    const stationId =
      (train.segment_progress ?? 1) < 0.5
        ? train.between_station_ids?.[0]
        : train.between_station_ids?.[1];
    const stationProgress = mapRoute?.stations[stationId]?.progress;
    if (Number.isFinite(stationProgress) && mapRoute.path.length >= 2) {
      const [x, y] = this._positionOnPath(mapRoute.path, stationProgress);
      return {
        point: `${x.toFixed(1)},${y.toFixed(1)}`,
        route: {
          key: this._segmentKey(
            family,
            train.between_station_ids?.[0],
            train.between_station_ids?.[1],
          ),
          points: mapRoute.path,
        },
        progress: stationProgress,
      };
    }

    const lat = Number(train.lat);
    const lon = Number(train.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
    return {
      point: this._point({ lat, lon }),
      route: null,
      progress: train.segment_progress ?? 1,
    };
  }

  _render() {
    if (!this._hass || !this._config) return;
    const entity = this._hass.states[this._config.entity];
    const data = entity?.attributes;
    const card = document.createElement("ha-card");
    const content = document.createElement("div");
    content.className = "content";

    const title = document.createElement("div");
    title.className = "heading";
    title.textContent = "BART live train estimates";
    content.append(title);

    if (!entity || entity.state === "unavailable" || !data?.stations) {
      const message = document.createElement("p");
      message.textContent = "Waiting for BART schedule and realtime data.";
      content.append(message);
      card.append(content);
      this.replaceChildren(this._style(), card);
      return;
    }

    const status = document.createElement("div");
    status.className = "status";
    const feedTime = data.feed_timestamp ? data.feed_timestamp * 1000 : 0;
    const isStale = !feedTime || Date.now() - feedTime > 120_000;
    status.classList.toggle("stale", isStale);
    status.textContent = this._mapRoutesError
      ? `Track alignment unavailable: ${this._mapRoutesError.message}`
      : isStale
        ? `BART feed is stale · Last feed update ${this._formatTime(feedTime)}`
        : `${data.trains?.length ?? 0} estimated trains · Feed updated ${this._formatTime(feedTime)}`;
    status.classList.toggle("stale", isStale || Boolean(this._mapRoutesError));
    content.append(status);

    const carCountStatus = document.createElement("div");
    const countStatus = data.car_count_status ?? { state: "not_configured" };
    carCountStatus.className = "status car-count-status";
    if (countStatus.state === "not_configured") {
      carCountStatus.textContent = "Car counts disabled · API key not configured";
    } else if (countStatus.state === "error") {
      carCountStatus.classList.add("stale");
      carCountStatus.textContent = `Car counts unavailable · ${countStatus.error || "ETD request failed"}`;
    } else if (countStatus.total === 0) {
      carCountStatus.textContent = "Car counts available · no estimated trains to match";
    } else if (countStatus.matched === 0) {
      carCountStatus.textContent = "Car counts available · no unambiguous train matches";
    } else {
      carCountStatus.textContent = `Car counts matched for ${countStatus.matched} of ${countStatus.total} estimated trains`;
    }
    content.append(carCountStatus);

    const note = document.createElement("p");
    note.className = "disclaimer";
    note.textContent = this._mapRoutesError
      ? "Train locations are estimates from live stop predictions, not GPS. Install the BART map route data file to align markers to tracks."
      : "Train locations are estimates from live stop predictions, not GPS. Markers follow BART's map track paths; some trips may not match BART's published schedule.";
    content.append(note);
    this._renderFavoriteArrivals(data, content);

    const map = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const mapHeight = this._config.mapImage ? VIEW_WIDTH : VIEW_HEIGHT;
    map.setAttribute("viewBox", `0 0 ${VIEW_WIDTH} ${mapHeight}`);
    map.setAttribute("role", "img");
    map.setAttribute("aria-label", "Map of BART tracks with estimated train locations");
    map.classList.add("map");
    const currentPositions = new Map();
    const mapFrame = document.createElement("div");
    mapFrame.className = "map-frame";
    const tooltip = document.createElement("div");
    tooltip.className = "train-tooltip";
    tooltip.hidden = true;
    mapFrame.addEventListener("pointerleave", () => {
      tooltip.hidden = true;
    });

    if (this._config.mapImage) {
      const background = document.createElementNS(map.namespaceURI, "image");
      background.setAttribute("href", this._config.mapImage);
      background.setAttribute("width", String(VIEW_WIDTH));
      background.setAttribute("height", String(VIEW_WIDTH));
      background.setAttribute("preserveAspectRatio", "xMidYMid meet");
      map.append(background);
    } else {
      for (const line of data.lines ?? []) {
        const path = document.createElementNS(map.namespaceURI, "polyline");
        path.setAttribute("points", line.points.map((point) => this._point(point)).join(" "));
        path.setAttribute("stroke", line.color);
        path.setAttribute("aria-label", line.long_name || line.name);
        path.classList.add("track");
        map.append(path);
      }

      for (const station of data.stations ?? []) {
        const circle = document.createElementNS(map.namespaceURI, "circle");
        const [cx, cy] = this._point(station).split(",");
        circle.setAttribute("cx", cx);
        circle.setAttribute("cy", cy);
        circle.setAttribute("r", "3");
        circle.classList.add("station");
        const label = document.createElementNS(map.namespaceURI, "title");
        label.textContent = station.name;
        circle.append(label);
        map.append(circle);
      }
    }

    for (const train of data.trains ?? []) {
      const position = this._trainPoint(train);
      if (!position) continue;
      const group = document.createElementNS(map.namespaceURI, "g");
      const [cx, cy] = position.point.split(",");
      const currentPosition = {
        point: `${cx} ${cy}`,
        route: position.route,
        progress: position.progress,
      };
      currentPositions.set(train.id, currentPosition);
      const previousPosition = this._previousPositions?.get(train.id);
      const animationElapsed = Date.now() - (this._animationStartedAt ?? 0);
      const motionPath =
        previousPosition && animationElapsed < 30_000
          ? this._motionPath(previousPosition, currentPosition)
          : null;
      group.setAttribute(
        "transform",
        motionPath ? "translate(0 0)" : `translate(${cx} ${cy})`,
      );
      group.classList.add("train");
      group.setAttribute("tabindex", "0");
      group.setAttribute("role", "img");
      if (motionPath?.length > 1 && currentPosition.point !== previousPosition.point) {
        const movement = document.createElementNS(map.namespaceURI, "animateMotion");
        movement.setAttribute(
          "path",
          motionPath.map(([x, y], index) => `${index ? "L" : "M"} ${x} ${y}`).join(" "),
        );
        movement.setAttribute("begin", `-${animationElapsed}ms`);
        movement.setAttribute("dur", "30s");
        movement.setAttribute("fill", "freeze");
        group.append(movement);
      }
      const marker = document.createElementNS(map.namespaceURI, "circle");
      marker.setAttribute("r", "9");
      marker.setAttribute("fill", train.color);
      group.append(marker);
      const label = document.createElementNS(map.namespaceURI, "text");
      label.setAttribute("y", "4");
      label.setAttribute(
        "fill",
        train.line.toLowerCase().startsWith("yellow") ? "#222" : "#fff",
      );
      label.textContent = train.line[0];
      group.append(label);
      const tooltipLines = [
        `Between: ${train.between?.filter(Boolean).join(" and ") || "station estimates unavailable"}`,
      ];
      const nextStop = train.next_stop || train.between?.[1];
      if (nextStop) {
        const etaMinutes = train.next_stop_eta_minutes;
        const etaLabel = Number.isFinite(etaMinutes) && etaMinutes >= 0
          ? etaMinutes < 1
            ? "less than 1 min"
            : `about ${Math.ceil(etaMinutes)} min`
          : "unavailable";
        tooltipLines.push(`Next stop: ${nextStop} · ETA ${etaLabel}`);
      }
      tooltipLines.push(`Destination: ${train.destination || "Unknown"}`);
      tooltipLines.push(`Trip ${train.id}`);
      if (Number.isInteger(train.car_count) && train.car_count > 0) {
        tooltipLines.push(`${train.car_count}-car train`);
      }
      const tooltipText = tooltipLines.join("\n");
      group.setAttribute("aria-label", tooltipText.replaceAll("\n", ". "));
      const showTooltip = (event) => {
        const bounds = mapFrame.getBoundingClientRect();
        const markerBounds = group.getBoundingClientRect();
        const pointerX = event.clientX ?? markerBounds.left + markerBounds.width / 2;
        const pointerY = event.clientY ?? markerBounds.top;
        tooltip.textContent = tooltipText;
        tooltip.hidden = false;
        tooltip.style.left = `${Math.max(8, Math.min(pointerX - bounds.left + 12, bounds.width - 230))}px`;
        tooltip.style.top = `${Math.min(Math.max(8, pointerY - bounds.top - 72), Math.max(8, bounds.height - 100))}px`;
      };
      group.addEventListener("pointerenter", showTooltip);
      group.addEventListener("pointermove", showTooltip);
      group.addEventListener("focus", showTooltip);
      group.addEventListener("blur", () => { tooltip.hidden = true; });
      map.append(group);
    }
    this._currentPositions = currentPositions;
    mapFrame.append(map);
    mapFrame.append(tooltip);
    content.append(mapFrame);

    const attribution = document.createElement("a");
    attribution.href = "https://www.bart.gov/schedules/developers/maps";
    attribution.target = "_blank";
    attribution.rel = "noopener noreferrer";
    attribution.textContent =
      "Map: BART App Map © BART (adapted from Trucy Phan), CC BY 3.0; resized with train estimates overlaid";
    attribution.className = "attribution";
    content.append(attribution);
    const license = document.createElement("a");
    license.href = "https://creativecommons.org/licenses/by/3.0/";
    license.target = "_blank";
    license.rel = "noopener noreferrer";
    license.textContent = " · License";
    license.className = "attribution";
    content.append(license);

    if (data.alerts?.length) {
      const alerts = document.createElement("section");
      alerts.className = "alerts";
      for (const alert of data.alerts) {
        const item = document.createElement("div");
        const heading = document.createElement("strong");
        heading.textContent = alert.title;
        item.append(heading);
        if (alert.description) {
          const description = document.createElement("p");
          description.textContent = alert.description;
          item.append(description);
        }
        alerts.append(item);
      }
      content.append(alerts);
    }

    card.append(content);
    this.replaceChildren(this._style(), card);
  }

  _renderFavoriteArrivals(data, content) {
    const stationId = this._config.favorite_station;
    if (!stationId) return;

    const station = data.stations.find((item) => item.id === stationId);
    const section = document.createElement("section");
    section.className = "arrivals";
    const heading = document.createElement("h2");
    heading.textContent = `Upcoming trains at ${station?.name || stationId}`;
    section.append(heading);

    const arrivals = (data.trains ?? [])
      .flatMap((train) =>
        (train.upcoming_stops ?? [])
          .filter((stop) => stop.station_id === stationId)
          .map((stop) => ({ train, etaMinutes: stop.eta_minutes })),
      )
      .filter(({ etaMinutes }) => Number.isFinite(etaMinutes) && etaMinutes >= 0)
      .sort((first, second) => first.etaMinutes - second.etaMinutes)
      .slice(0, 5);

    if (arrivals.length === 0) {
      const empty = document.createElement("p");
      empty.textContent = "No upcoming realtime arrival predictions for this station.";
      section.append(empty);
    } else {
      for (const { train, etaMinutes } of arrivals) {
        const row = document.createElement("div");
        row.className = "arrival";
        const route = document.createElement("span");
        route.className = "arrival-route";
        const carCount =
          Number.isInteger(train.car_count) && train.car_count > 0
            ? ` · ${train.car_count}-car train`
            : "";
        route.textContent = `${train.line} Line to ${train.destination || "Unknown"}${carCount}`;
        const eta = document.createElement("span");
        eta.className = "arrival-eta";
        eta.textContent =
          etaMinutes < 1 ? "Arriving now" : `About ${Math.ceil(etaMinutes)} min`;
        row.append(route, eta);
        section.append(row);
      }
    }

    content.append(section);
  }

  _formatTime(value) {
    if (!value) return "unknown";
    const date = new Date(value);
    return Number.isNaN(date.valueOf()) ? "unknown" : date.toLocaleTimeString();
  }

  _style() {
    const style = document.createElement("style");
    style.textContent = `
      .content { padding: 16px; }
      .heading { font-size: 1.2rem; font-weight: 500; }
      .status, .disclaimer { color: var(--secondary-text-color); font-size: 0.9rem; }
      .disclaimer { margin: 8px 0; padding: 8px 10px; border-left: 3px solid var(--primary-color); background: var(--secondary-background-color); }
      .status.stale { color: var(--error-color); font-weight: 500; }
      .attribution { color: var(--secondary-text-color); font-size: 0.8rem; }
      .map { display: block; width: 100%; max-height: 75vh; margin: 8px 0; }
      .map-frame { position: relative; }
      .arrivals { margin: 12px 0; padding: 8px 0; border-top: 1px solid var(--divider-color); }
      .arrivals h2 { margin: 4px 0 8px; font-size: 1rem; font-weight: 500; }
      .arrival { display: flex; justify-content: space-between; gap: 12px; padding: 6px 0; border-top: 1px solid var(--divider-color); }
      .arrival-route { min-width: 0; overflow-wrap: anywhere; }
      .arrival-eta { flex: 0 0 auto; font-weight: 500; }
      .track { fill: none; stroke-width: 5; stroke-linecap: round; stroke-linejoin: round; opacity: 0.8; }
      .station { fill: var(--card-background-color); stroke: var(--primary-text-color); stroke-width: 1.5; }
      .train circle { stroke: white; stroke-width: 2; }
      .train text { font: bold 11px sans-serif; text-anchor: middle; pointer-events: none; }
      .train { cursor: pointer; outline: none; }
      .train-tooltip { position: absolute; z-index: 3; max-width: 280px; padding: 9px 11px; border: 1px solid var(--divider-color); border-radius: 8px; background: var(--card-background-color); color: var(--primary-text-color); box-shadow: 0 4px 16px #0008; font-size: 0.82rem; line-height: 1.45; white-space: pre-line; pointer-events: none; }
      .alerts { border-top: 1px solid var(--divider-color); padding-top: 8px; }
      .alerts p { margin: 4px 0 12px; }
    `;
    return style;
  }
}

class BartLiveMapCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  setConfig(config) {
    this._config = {
      entity: "sensor.bart_live_map_live_trains",
      ...config,
    };
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;

    const stations =
      this._hass.states[this._config.entity]?.attributes?.stations ?? [];
    const entityPicker = document.createElement("ha-entity-picker");
    entityPicker.hass = this._hass;
    entityPicker.value = this._config.entity;
    entityPicker.label = "BART Live Map sensor";
    entityPicker.includeDomains = ["sensor"];
    entityPicker.addEventListener("value-changed", (event) => {
      if (!event.detail.value || event.detail.value === this._config.entity) return;
      this._config = {
        ...this._config,
        entity: event.detail.value,
        favorite_station: "",
      };
      this._emitConfigChanged();
      this._render();
    });

    const select = document.createElement("select");
    select.id = "favorite-station";
    const emptyOption = document.createElement("option");
    emptyOption.value = "";
    emptyOption.textContent = stations.length
      ? "No favorite station"
      : "Waiting for station data";
    select.append(emptyOption);

    const favoriteStation = this._config.favorite_station ?? "";
    if (
      favoriteStation &&
      !stations.some((station) => station.id === favoriteStation)
    ) {
      const missingOption = document.createElement("option");
      missingOption.value = favoriteStation;
      missingOption.textContent = `Selected station (${favoriteStation})`;
      select.append(missingOption);
    }
    for (const station of [...stations].sort((first, second) =>
      first.name.localeCompare(second.name),
    )) {
      const option = document.createElement("option");
      option.value = station.id;
      option.textContent = station.name;
      select.append(option);
    }
    select.value = favoriteStation;
    select.disabled = stations.length === 0;
    select.addEventListener("change", () => {
      this._config = {
        ...this._config,
        favorite_station: select.value,
      };
      this._emitConfigChanged();
    });

    const label = document.createElement("label");
    label.htmlFor = select.id;
    label.textContent = "Favorite BART station";
    const help = document.createElement("p");
    help.textContent = "Show up to five realtime-predicted arrivals for this station.";
    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; padding: 12px; }
      ha-entity-picker { display: block; width: 100%; margin-bottom: 16px; }
      label { display: block; margin-bottom: 6px; font-weight: 500; }
      select { width: 100%; min-height: 40px; padding: 8px; color: var(--primary-text-color); background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 4px; }
      p { color: var(--secondary-text-color); font-size: 0.9rem; }
    `;
    this.shadowRoot.replaceChildren(style, entityPicker, label, select, help);
  }

  _emitConfigChanged() {
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        bubbles: true,
        composed: true,
        detail: { config: this._config },
      }),
    );
  }
}

customElements.define("bart-live-map-card", BartLiveMapCard);
customElements.define("bart-live-map-card-editor", BartLiveMapCardEditor);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "bart-live-map-card",
  name: "BART Live Map",
  description: "BART system map with estimated live train locations and service alerts.",
});
