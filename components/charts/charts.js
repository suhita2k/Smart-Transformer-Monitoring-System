import {
  APP_EVENTS,
  convertTemperature,
  currentSettings,
  SENSOR_HISTORY_API_URL,
  SENSOR_POLL_INTERVAL_MS,
} from "../../js/config.js";

const HISTORY_PAGE_SIZE = 1000;
const HISTORY_REQUEST_TIMEOUT_MS = 15_000;
const TIME_RANGES = [
  { minutes: 1, label: "1 minute" },
  { minutes: 5, label: "5 minutes" },
  { minutes: 15, label: "15 minutes" },
  { minutes: 60, label: "1 hour" },
  { minutes: 1440, label: "24 hours" },
];
const DEFAULT_TIME_RANGE_MINUTES = 1440;
const CHART_DEFINITIONS = {
  voltage: {
    canvasId: "voltage-chart",
    label: "Voltage",
    unit: "V",
    color: "#2563eb",
    fill: "rgba(37, 99, 235, 0.12)",
  },
  current: {
    canvasId: "current-chart",
    label: "Current",
    unit: "A",
    color: "#38bdf8",
    fill: "rgba(56, 189, 248, 0.12)",
  },
  temperature: {
    canvasId: "temperature-chart",
    label: "Temperature",
    unit: "°C",
    color: "#60a5fa",
    fill: "rgba(96, 165, 250, 0.12)",
  },
};

function formatChartTimestamp(timestamp, includeDate = false) {
  const options = {
    hour: "2-digit",
    minute: "2-digit",
  };
  if (includeDate) {
    options.month = "short";
    options.day = "numeric";
  } else {
    options.second = "2-digit";
  }
  return new Intl.DateTimeFormat(undefined, options).format(new Date(timestamp));
}

function getTimeRangeLabel(minutes) {
  const range = TIME_RANGES.find((candidate) => candidate.minutes === minutes);
  if (!range) {
    throw new RangeError(`Unsupported analytics time range: ${minutes}`);
  }
  return range.label;
}

function compareReadingIds(first, second) {
  if (typeof first === "number" && typeof second === "number") {
    return first - second;
  }
  return String(first).localeCompare(String(second), undefined, {
    numeric: true,
  });
}

export function initializeCharts(root) {
  if (!root) {
    throw new Error("Charts mount point is missing.");
  }

  const history = [];
  const charts = {};
  const chartRangeSelector = root.querySelector("#chart-time-range");
  const chartError = root.querySelector("#chart-error");
  const analyticsFootnote = root.querySelector("#analytics-footnote");
  const sensorStreamStatus = root.querySelector("[data-sensor-stream-status]");
  const sensorStreamStatusLabel = root.querySelector(
    "[data-sensor-stream-status-label]",
  );
  const chartStreamLabels = Array.from(
    root.querySelectorAll("[data-chart-stream-status-label]"),
  );
  if (
    !chartRangeSelector ||
    !chartError ||
    !analyticsFootnote ||
    !sensorStreamStatus ||
    !sensorStreamStatusLabel ||
    chartStreamLabels.length !== Object.keys(CHART_DEFINITIONS).length
  ) {
    throw new Error("Charts markup is missing its controls or status text.");
  }

  chartRangeSelector.value = String(DEFAULT_TIME_RANGE_MINUTES);
  let selectedRangeMinutes = DEFAULT_TIME_RANGE_MINUTES;
  let chartLibraryError = null;
  let historyLoaded = false;
  let totalRowsInRange = 0;
  let invalidTimestampRows = 0;
  let invalidSensorValues = Object.fromEntries(
    Object.keys(CHART_DEFINITIONS).map((sensorName) => [sensorName, 0]),
  );
  let activeRequestController = null;

  function getUnit(sensorName, definition) {
    return sensorName === "temperature"
      ? `°${currentSettings.preferences.temperatureUnit}`
      : definition.unit;
  }

  function displayValue(sensorName, value) {
    return sensorName === "temperature"
      ? convertTemperature(value, currentSettings.preferences.temperatureUnit)
      : value;
  }

  function updateCharts(now = Date.now()) {
    const rangeStart = now - selectedRangeMinutes * 60_000;
    const recentReadings = history.filter(
      (reading) => reading.timestamp >= rangeStart && reading.timestamp <= now,
    );
    const graphPointCounts = {};

    Object.entries(charts).forEach(([sensorName, chart]) => {
      const points = recentReadings
        .filter((reading) => Number.isFinite(reading.values[sensorName]))
        .map((reading) => ({
          x: reading.timestamp,
          y: displayValue(sensorName, reading.values[sensorName]),
        }));
      chart.data.datasets[0].data = points;
      graphPointCounts[sensorName] = points.length;
      chart.options.scales.x.min = rangeStart;
      chart.options.scales.x.max = now;
      chart.options.scales.y.title.text =
        `${CHART_DEFINITIONS[sensorName].label} (${getUnit(sensorName, CHART_DEFINITIONS[sensorName])})`;
      chart.update("none");
    });

    const rangeLabel = getTimeRangeLabel(selectedRangeMinutes);
    if (!historyLoaded) {
      analyticsFootnote.textContent = "Loading historical Supabase readings…";
    } else if (totalRowsInRange === 0) {
      analyticsFootnote.textContent =
        `No Supabase readings in the last ${rangeLabel}.`;
    } else {
      analyticsFootnote.textContent =
        `Retrieved ${totalRowsInRange} Supabase records · ${recentReadings.length} with valid timestamps · Temperature ${graphPointCounts.temperature} · Voltage ${graphPointCounts.voltage} · Current ${graphPointCounts.current} · Last ${rangeLabel}`;
    }
  }

  function updateSensorStreamStatus(status) {
    const statusLabels = {
      loading: ["CHECKING SENSOR", "WAITING"],
      online: ["LIVE SENSOR DATA", "LIVE"],
      disconnected: ["SENSOR DISCONNECTED", "DISCONNECTED"],
    };
    const labels = statusLabels[status];
    if (!labels) {
      throw new RangeError(`Unknown sensor connection status: ${status}`);
    }

    root.querySelectorAll("[data-sensor-stream-status]").forEach((indicator) => {
      indicator.dataset.sensorStreamStatus = status;
    });
    sensorStreamStatusLabel.textContent = labels[0];
    chartStreamLabels.forEach((label) => {
      label.textContent = labels[1];
    });
  }

  function parseHistoryRows(rows, counts) {
    const readings = [];
    rows.forEach((record, rowIndex) => {
      if (!record || typeof record !== "object" || Array.isArray(record)) {
        counts.invalidTimestampRows += 1;
        return;
      }

      const timestampValue = record.timestamp ?? record.created_at;
      const timestamp = typeof timestampValue === "string"
        ? Date.parse(timestampValue)
        : Number.NaN;
      if (!Number.isFinite(timestamp)) {
        counts.invalidTimestampRows += 1;
        return;
      }

      const values = {};
      Object.keys(CHART_DEFINITIONS).forEach((sensorName) => {
        const value = record[sensorName];
        if (Number.isFinite(value)) {
          values[sensorName] = value;
        } else {
          values[sensorName] = null;
          counts.invalidSensorValues[sensorName] += 1;
        }
      });

      readings.push({
        id: record.id ?? rowIndex,
        timestamp,
        values,
      });
    });
    return readings;
  }

  async function fetchHistoricalReadings({ replaceCurrent = false } = {}) {
    if (activeRequestController) {
      if (!replaceCurrent) {
        return;
      }
      activeRequestController.abort();
    }

    const controller = new AbortController();
    activeRequestController = controller;
    const timeoutId = window.setTimeout(
      () => controller.abort(),
      HISTORY_REQUEST_TIMEOUT_MS,
    );
    try {
      const endTimestamp = Date.now();
      const startTimestamp = endTimestamp - selectedRangeMinutes * 60_000;
      const pageUrl = new URL(SENSOR_HISTORY_API_URL, window.location.origin);
      pageUrl.searchParams.set("limit", String(HISTORY_PAGE_SIZE));
      pageUrl.searchParams.set("start_time", new Date(startTimestamp).toISOString());
      pageUrl.searchParams.set("end_time", new Date(endTimestamp).toISOString());

      let offset = 0;
      let totalCount = 0;
      const readings = [];
      const counts = {
        invalidTimestampRows: 0,
        invalidSensorValues: Object.fromEntries(
          Object.keys(CHART_DEFINITIONS).map((sensorName) => [sensorName, 0]),
        ),
      };

      while (true) {
        const url = new URL(pageUrl);
        url.searchParams.set("offset", String(offset));
        const response = await fetch(url, {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) {
          throw new Error(`Sensor history API returned HTTP ${response.status}.`);
        }

        const payload = await response.json();
        if (
          payload?.status !== "success" ||
          !Array.isArray(payload.data) ||
          !Number.isInteger(payload.total_count) ||
          payload.total_count < 0 ||
          payload.offset !== offset ||
          typeof payload.has_more !== "boolean"
        ) {
          throw new Error("The sensor history API returned an invalid response.");
        }
        if (payload.data.length > HISTORY_PAGE_SIZE) {
          throw new Error("The sensor history API returned an oversized page.");
        }

        totalCount = payload.total_count;
        readings.push(...parseHistoryRows(payload.data, counts));
        if (!payload.has_more) {
          break;
        }
        if (payload.data.length === 0) {
          throw new Error("The sensor history API returned an empty page with more data.");
        }
        offset += payload.data.length;
      }

      if (controller.signal.aborted || activeRequestController !== controller) {
        return;
      }

      readings.sort(
        (first, second) =>
          first.timestamp - second.timestamp ||
          compareReadingIds(first.id, second.id),
      );
      history.splice(0, history.length, ...readings);
      totalRowsInRange = totalCount;
      invalidTimestampRows = counts.invalidTimestampRows;
      invalidSensorValues = counts.invalidSensorValues;
      historyLoaded = true;
      updateCharts(endTimestamp);

      const invalidFields = Object.entries(invalidSensorValues)
        .filter(([, count]) => count > 0)
        .map(([sensorName, count]) => `${count} invalid ${sensorName} value(s)`);
      if (invalidTimestampRows > 0 || invalidFields.length > 0) {
        const invalidTimestamps = invalidTimestampRows > 0
          ? `${invalidTimestampRows} row(s) had invalid timestamps`
          : "";
        chartError.textContent = [
          invalidTimestamps,
          ...invalidFields,
        ].filter(Boolean).join("; ") + ". Invalid values were omitted only from affected graphs.";
        chartError.hidden = false;
      } else if (!chartLibraryError) {
        chartError.hidden = true;
      }
    } catch (error) {
      if (controller.signal.aborted && activeRequestController !== controller) {
        return;
      }
      console.error("Failed to load sensor history.", error);
      if (!chartLibraryError) {
        const message = error?.name === "AbortError"
          ? "The sensor history request timed out."
          : error instanceof Error
            ? error.message
            : String(error);
        chartError.textContent = `Could not load Supabase history: ${message}`;
        chartError.hidden = false;
      }
    } finally {
      window.clearTimeout(timeoutId);
      if (activeRequestController === controller) {
        activeRequestController = null;
      }
    }
  }

  analyticsFootnote.textContent = "Loading historical Supabase readings…";

  if (!window.Chart) {
    chartLibraryError =
      "Chart.js could not be loaded. Check your connection and reload to view analytics.";
    chartError.textContent = chartLibraryError;
    chartError.hidden = false;
  } else {
    Object.entries(CHART_DEFINITIONS).forEach(([sensorName, definition]) => {
      const canvas = root.querySelector(`#${definition.canvasId}`);
      if (!canvas) {
        throw new Error(`Missing canvas for the ${sensorName} analytics chart.`);
      }

      const context = canvas.getContext("2d");
      if (!context) {
        throw new Error(`Unable to create a drawing context for the ${sensorName} chart.`);
      }

      charts[sensorName] = new window.Chart(context, {
        type: "line",
        data: {
          datasets: [
            {
              label: definition.label,
              data: [],
              borderColor: definition.color,
              backgroundColor: definition.fill,
              borderWidth: 2,
              pointRadius: 2,
              pointHoverRadius: 4,
              pointHitRadius: 8,
              pointHoverBackgroundColor: definition.color,
              pointHoverBorderColor: "#f8fafc",
              tension: 0.28,
              fill: true,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          parsing: false,
          interaction: { mode: "nearest", intersect: false },
          plugins: {
            legend: { display: false },
            tooltip: {
              backgroundColor: "rgba(5, 11, 24, 0.96)",
              titleColor: "#94a3b8",
              bodyColor: "#f8fafc",
              borderColor: "rgba(56, 189, 248, 0.3)",
              borderWidth: 1,
              padding: 10,
              displayColors: false,
              callbacks: {
                title: (items) =>
                  items.length
                    ? `Time: ${formatChartTimestamp(
                        items[0].parsed.x,
                        selectedRangeMinutes >= 60,
                      )}`
                    : "",
                label: (context) =>
                  `${definition.label}: ${context.parsed.y.toFixed(2)} ${getUnit(sensorName, definition)}`,
              },
            },
          },
          scales: {
            x: {
              type: "linear",
              title: {
                display: true,
                text: "Timestamp",
                color: "#94a3b8",
                font: { size: 9 },
              },
              grid: { color: "rgba(148, 163, 184, 0.08)" },
              ticks: {
                color: "#94a3b8",
                maxTicksLimit: 5,
                maxRotation: 0,
                autoSkip: true,
                font: { size: 8 },
                callback: (value) =>
                  formatChartTimestamp(
                    Number(value),
                    selectedRangeMinutes >= 60,
                  ),
              },
              border: { color: "rgba(148, 163, 184, 0.14)" },
            },
            y: {
              title: {
                display: true,
                text: `${definition.label} (${getUnit(sensorName, definition)})`,
                color: "#94a3b8",
                font: { size: 9 },
              },
              grid: { color: "rgba(148, 163, 184, 0.08)" },
              ticks: {
                color: "#94a3b8",
                maxTicksLimit: 5,
                font: { size: 8 },
                callback: (value) => Number(value).toFixed(2),
              },
              grace: "8%",
              border: { color: "rgba(148, 163, 184, 0.14)" },
            },
          },
        },
      });
    });
  }

  chartRangeSelector.addEventListener("change", () => {
    const range = Number(chartRangeSelector.value);
    if (!TIME_RANGES.some((option) => option.minutes === range)) {
      throw new RangeError(
        `Unsupported analytics time range: ${chartRangeSelector.value}`,
      );
    }

    selectedRangeMinutes = range;
    updateCharts();
    void fetchHistoricalReadings({ replaceCurrent: true });
  });

  document.addEventListener(APP_EVENTS.SETTINGS_UPDATED, () => updateCharts());
  document.addEventListener(APP_EVENTS.CONNECTION_UPDATED, (event) => {
    updateSensorStreamStatus(event.detail.status);
  });
  updateSensorStreamStatus("loading");
  void fetchHistoricalReadings();
  window.setInterval(
    () => void fetchHistoricalReadings(),
    SENSOR_POLL_INTERVAL_MS,
  );
}
