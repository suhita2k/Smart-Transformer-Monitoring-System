import {
  APP_EVENTS,
  convertTemperature,
  currentSettings,
  MONITORING_CONFIG,
  SENSOR_API_TIMEOUT_MS,
  SENSOR_DATA_API_URL,
  SENSOR_POLL_INTERVAL_MS,
  SENSOR_STALE_AFTER_MS,
} from "../../js/config.js";

function isOutsideThreshold(value, bounds) {
  return (
    (Number.isFinite(bounds.min) && value < bounds.min) ||
    (Number.isFinite(bounds.max) && value > bounds.max)
  );
}

function checkThreshold(value, thresholds) {
  if (!Number.isFinite(value)) {
    throw new TypeError("Sensor readings must be finite numbers.");
  }

  if (
    isOutsideThreshold(value, {
      min: thresholds.criticalMin,
      max: thresholds.criticalMax,
    })
  ) {
    return "critical";
  }

  if (
    isOutsideThreshold(value, {
      min: thresholds.min,
      max: thresholds.max,
    })
  ) {
    return "warning";
  }

  return "normal";
}

function formatThresholdHint(sensorName, sensor) {
  const { thresholds, unit } = sensor;
  const warning = [];
  const critical = [];
  const temperatureUnit = currentSettings.preferences.temperatureUnit;
  const displayUnit = sensorName === "temperature"
    ? `°${temperatureUnit}`
    : unit;
  const formatLimit = (value) => {
    const displayedValue = sensorName === "temperature"
      ? convertTemperature(value, temperatureUnit)
      : value;
    return displayedValue.toFixed(1);
  };

  if (Number.isFinite(thresholds.min)) warning.push(`<${formatLimit(thresholds.min)}`);
  if (Number.isFinite(thresholds.max)) warning.push(`>${formatLimit(thresholds.max)}`);
  if (Number.isFinite(thresholds.criticalMin)) {
    critical.push(`<${formatLimit(thresholds.criticalMin)}`);
  }
  if (Number.isFinite(thresholds.criticalMax)) {
    critical.push(`>${formatLimit(thresholds.criticalMax)}`);
  }

  if (warning.length === 2) {
    return `Warn ${warning[0]}/${warning[1]} · Critical ${critical.join("/")} ${displayUnit}`;
  }

  return `Warn ${warning[0]} · Critical ${critical[0]} ${displayUnit}`;
}

function updateSensor(root, sensorName, value) {
  const sensor = MONITORING_CONFIG.sensors[sensorName];
  if (!sensor) {
    throw new RangeError(`Unknown sensor: ${sensorName}`);
  }

  const valueElement = root.querySelector(`[data-sensor-value="${sensorName}"]`);
  const statusElement = root.querySelector(`[data-sensor-status="${sensorName}"]`);
  const thresholdElement = root.querySelector(`[data-sensor-threshold="${sensorName}"]`);
  const unitElement = root.querySelector(`[data-sensor-unit="${sensorName}"]`);
  const statusLabel = statusElement?.querySelector("[data-sensor-label]");
  if (!valueElement || !statusElement || !thresholdElement || !unitElement || !statusLabel) {
    throw new Error(`Monitoring markup is missing elements for the ${sensorName} sensor.`);
  }

  const status = checkThreshold(value, sensor.thresholds);
  const displayValue = sensorName === "temperature"
    ? convertTemperature(value, currentSettings.preferences.temperatureUnit)
    : value;
  valueElement.textContent = displayValue.toFixed(sensor.precision);
  unitElement.textContent = sensorName === "temperature"
    ? `°${currentSettings.preferences.temperatureUnit}`
    : sensor.unit;
  statusElement.dataset.status = status;
  statusLabel.textContent = status.charAt(0).toUpperCase() + status.slice(1);
  thresholdElement.textContent = formatThresholdHint(sensorName, sensor);
  return status;
}

function parseSensorResponse(payload) {
  if (
    !payload ||
    payload.status !== "success" ||
    !payload.data ||
    typeof payload.data !== "object"
  ) {
    throw new Error("The sensor API returned no valid reading.");
  }

  const { temperature, voltage, current, timestamp } = payload.data;
  if (
    !Number.isFinite(temperature) ||
    !Number.isFinite(voltage) ||
    !Number.isFinite(current) ||
    typeof timestamp !== "string"
  ) {
    throw new Error("The sensor API returned invalid sensor values.");
  }

  const timestampMs = Date.parse(timestamp);
  if (!Number.isFinite(timestampMs)) {
    throw new Error("The sensor API returned an invalid timestamp.");
  }

  return {
    timestampMs,
    readingId: payload.data.id ?? timestampMs,
    readings: { temperature, voltage, current },
  };
}

export function initializeMonitoring(root) {
  if (!root) {
    throw new Error("Monitoring mount point is missing.");
  }

  const backendConnectionStatus = root.querySelector(
    "[data-backend-connection-status]",
  );
  const sensorConnectionStatus = root.querySelector(
    "[data-sensor-connection-status]",
  );
  const readingTimestamp = root.querySelector("[data-reading-timestamp]");
  if (!backendConnectionStatus || !sensorConnectionStatus || !readingTimestamp) {
    throw new Error("Monitoring markup is missing its connection or timestamp status.");
  }

  const sparklineHistory = Object.fromEntries(
    Object.keys(MONITORING_CONFIG.sensors).map((sensorName) => [sensorName, []]),
  );
  let sensorConnectionState = null;
  let requestInFlight = false;
  let lastPublishedReadingId = null;
  let lastReadings = null;
  let lastSensorTimestampMs = null;
  let hasValidReading = false;

  function publishReadings(readings, timestamp) {
    lastReadings = { ...readings };
    const statuses = {};

    Object.entries(MONITORING_CONFIG.sensors).forEach(([sensorName, sensor]) => {
      statuses[sensorName] = updateSensor(root, sensorName, readings[sensorName]);
      updateSparkline(sensorName, readings[sensorName]);
    });

    document.dispatchEvent(
      new CustomEvent(APP_EVENTS.READINGS_UPDATED, {
        detail: { timestamp, readings, statuses },
      }),
    );
  }

  function updateSparkline(sensorName, value) {
    const history = sparklineHistory[sensorName];
    history.push(value);
    if (history.length > 24) {
      history.shift();
    }

    if (history.length < 2) {
      return;
    }

    const line = root.querySelector(`[data-sparkline-line="${sensorName}"]`);
    const fill = root.querySelector(`[data-sparkline-fill="${sensorName}"]`);
    if (!line || !fill) {
      throw new Error(`Monitoring markup is missing the ${sensorName} sparkline.`);
    }

    const minimum = Math.min(...history);
    const maximum = Math.max(...history);
    const range = maximum - minimum || 1;
    const points = history.map((reading, index) => {
      const x = (index / (history.length - 1)) * 260;
      const y = 40 - ((reading - minimum) / range) * 28;
      return `${x.toFixed(1)} ${y.toFixed(1)}`;
    });
    const linePath = `M ${points.join(" L ")}`;
    line.setAttribute("d", linePath);
    fill.setAttribute("d", `${linePath} L 260 48 L 0 48 Z`);
  }

  function setBackendConnectionState(state, message = "") {
    backendConnectionStatus.textContent = {
      loading: "Loading…",
      online: "Online",
      offline: "Offline",
      error: "Error",
    }[state];
    backendConnectionStatus.parentElement.dataset.backendConnectionState = state;
    backendConnectionStatus.title = message;
  }

  function setSensorConnectionState(state, message = "") {
    const stateChanged = sensorConnectionState !== state;
    sensorConnectionState = state;
    sensorConnectionStatus.textContent = {
      loading: "Checking…",
      online: "Online",
      disconnected: "Disconnected",
    }[state];
    sensorConnectionStatus.parentElement.dataset.sensorConnectionState = state;
    sensorConnectionStatus.title = message;
    if (stateChanged) {
      document.dispatchEvent(
        new CustomEvent(APP_EVENTS.CONNECTION_UPDATED, {
          detail: { status: state, message },
        }),
      );
    }
  }

  function showUnavailableValues(message = "DATA UNAVAILABLE") {
    if (hasValidReading) {
      const isFresh =
        lastSensorTimestampMs !== null &&
        Date.now() - lastSensorTimestampMs <= SENSOR_STALE_AFTER_MS;
      showReadingTimestamp(lastSensorTimestampMs, isFresh);
      return;
    }

    lastPublishedReadingId = null;
    Object.keys(MONITORING_CONFIG.sensors).forEach((sensorName) => {
      const valueElement = root.querySelector(
        `[data-sensor-value="${sensorName}"]`,
      );
      const statusElement = root.querySelector(
        `[data-sensor-status="${sensorName}"]`,
      );
      const statusLabel = statusElement?.querySelector("[data-sensor-label]");
      if (valueElement) {
        valueElement.textContent = "—";
      }
      if (statusElement && statusLabel) {
        statusElement.dataset.status = "unavailable";
        statusLabel.textContent = "Unavailable";
      }

      sparklineHistory[sensorName].length = 0;
      const line = root.querySelector(`[data-sparkline-line="${sensorName}"]`);
      const fill = root.querySelector(`[data-sparkline-fill="${sensorName}"]`);
      line?.setAttribute("d", "");
      fill?.setAttribute("d", "");
    });
    readingTimestamp.removeAttribute("datetime");
    readingTimestamp.textContent = `Reading timestamp: ${message}`;
  }

  function showReadingTimestamp(timestampMs, isFresh) {
    const timestamp = new Date(timestampMs);
    readingTimestamp.dateTime = timestamp.toISOString();
    readingTimestamp.textContent =
      `${isFresh ? "Latest" : "Last"} sensor reading: ${new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "medium",
      }).format(timestamp)}${isFresh ? "" : " · DISCONNECTED (stale data)"}`;
  }

  function refreshThresholdDisplays() {
    Object.entries(MONITORING_CONFIG.sensors).forEach(([sensorName, sensor]) => {
      const thresholdElement = root.querySelector(
        `[data-sensor-threshold="${sensorName}"]`,
      );
      const unitElement = root.querySelector(`[data-sensor-unit="${sensorName}"]`);
      if (unitElement) {
        unitElement.textContent = sensorName === "temperature"
          ? `°${currentSettings.preferences.temperatureUnit}`
          : sensor.unit;
      }
      if (thresholdElement) {
        thresholdElement.textContent = formatThresholdHint(sensorName, sensor);
      }
    });
  }

  document.addEventListener(APP_EVENTS.SETTINGS_UPDATED, () => {
    refreshThresholdDisplays();
    if (!hasValidReading || lastReadings === null || lastSensorTimestampMs === null) {
      return;
    }

    const statuses = {};
    Object.keys(MONITORING_CONFIG.sensors).forEach((sensorName) => {
      statuses[sensorName] = updateSensor(
        root,
        sensorName,
        lastReadings[sensorName],
      );
    });
    document.dispatchEvent(
      new CustomEvent(APP_EVENTS.READINGS_UPDATED, {
        detail: {
          timestamp: lastSensorTimestampMs,
          readings: lastReadings,
          statuses,
        },
      }),
    );
  });

  async function fetchLatestReading() {
    if (requestInFlight) {
      return;
    }

    requestInFlight = true;
    const controller = new AbortController();
    let backendResponded = false;
    const timeoutId = window.setTimeout(
      () => controller.abort(),
      SENSOR_API_TIMEOUT_MS,
    );

    try {
      const response = await fetch(SENSOR_DATA_API_URL, {
        cache: "no-store",
        signal: controller.signal,
      });
      backendResponded = true;
      if (!response.ok) {
        setBackendConnectionState(
          "error",
          `FastAPI returned HTTP ${response.status}.`,
        );
        throw new Error(`Sensor API returned HTTP ${response.status}.`);
      }

      const payload = await response.json();
      if (payload?.status === "waiting" && payload.data === null) {
        setBackendConnectionState("online", "FastAPI is reachable.");
        setSensorConnectionState(
          "disconnected",
          "FastAPI is reachable, but no sensor reading has been received.",
        );
        showUnavailableValues("no sensor reading received");
        return;
      }

      const { readingId, readings, timestampMs } = parseSensorResponse(payload);
      setBackendConnectionState("online", "FastAPI is reachable.");
      hasValidReading = true;
      lastSensorTimestampMs = timestampMs;
      const isFresh = Date.now() - timestampMs <= SENSOR_STALE_AFTER_MS;
      const staleAfterSeconds = SENSOR_STALE_AFTER_MS / 1000;
      setSensorConnectionState(
        isFresh ? "online" : "disconnected",
        isFresh
          ? `A real sensor reading was received within the last ${staleAfterSeconds} seconds.`
          : `No new real sensor reading has arrived for ${staleAfterSeconds} seconds. Showing the last valid reading.`,
      );
      showReadingTimestamp(timestampMs, isFresh);

      if (readingId !== lastPublishedReadingId) {
        lastPublishedReadingId = readingId;
        publishReadings(readings, timestampMs);
      }
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Could not reach the sensor API.";
      console.error("Failed to load the latest sensor reading.", error);
      setBackendConnectionState(
        backendResponded ? "error" : "offline",
        message,
      );
      showUnavailableValues(message);
      const sensorIsFresh =
        lastSensorTimestampMs !== null &&
        Date.now() - lastSensorTimestampMs <= SENSOR_STALE_AFTER_MS;
      setSensorConnectionState(
        sensorIsFresh ? "online" : "disconnected",
        sensorIsFresh
          ? "The latest sensor reading is recent, but FastAPI is unreachable."
          : "No recent sensor reading is available.",
      );
    } finally {
      window.clearTimeout(timeoutId);
      requestInFlight = false;
    }
  }

  refreshThresholdDisplays();
  setBackendConnectionState("loading");
  setSensorConnectionState("loading");
  void fetchLatestReading();
  const intervalId = window.setInterval(
    () => void fetchLatestReading(),
    SENSOR_POLL_INTERVAL_MS,
  );

  return () => {
    window.clearInterval(intervalId);
  };
}
