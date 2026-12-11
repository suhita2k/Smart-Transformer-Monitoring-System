import {
  APP_EVENTS,
  convertTemperature,
  currentSettings,
  MONITORING_CONFIG,
} from "../../js/config.js";

const SPARKLINE_POINTS = 24;

function buildSparklinePaths(history) {
  if (history.length < 2) {
    return null;
  }
  const minimum = Math.min(...history);
  const maximum = Math.max(...history);
  const range = maximum - minimum || 1;
  const points = history.map((reading, index) => {
    const x = (index / (history.length - 1)) * 120;
    const y = 28 - ((reading - minimum) / range) * 20;
    return `${x.toFixed(1)} ${y.toFixed(1)}`;
  });
  const linePath = `M ${points.join(" L ")}`;
  return {
    linePath,
    fillPath: `${linePath} L 120 34 L 0 34 Z`,
  };
}

export function initializeLanding(root) {
  if (!root) {
    throw new Error("Landing mount point is missing.");
  }

  const systemStatusBadge = root.querySelector("[data-landing-system-status]");
  const systemStatusLabel = root.querySelector("[data-landing-system-label]");
  const espBadge = root.querySelector("[data-landing-esp-badge]");
  const espStatusLabel = root.querySelector("[data-landing-esp-status]");
  const menuToggle = root.querySelector(".landing-menu-toggle");
  const nav = root.querySelector("#landing-navigation");

  if (!systemStatusBadge || !systemStatusLabel || !espBadge || !espStatusLabel) {
    throw new Error("Landing markup is missing status elements.");
  }

  if (menuToggle && nav) {
    menuToggle.addEventListener("click", () => {
      const nextOpen = !nav.classList.contains("is-open");
      nav.classList.toggle("is-open", nextOpen);
      menuToggle.setAttribute("aria-expanded", String(nextOpen));
    });

    nav.querySelectorAll(".landing-nav-link").forEach((link) => {
      link.addEventListener("click", () => {
        nav.classList.remove("is-open");
        menuToggle.setAttribute("aria-expanded", "false");
      });
    });
  }

  const sparkHistory = Object.fromEntries(
    Object.keys(MONITORING_CONFIG.sensors).map((sensorName) => [sensorName, []]),
  );
  let lastReadingDetail = null;
  let lastConnectionStatus = "loading";

  function renderReadings(detail, recordSparkline = false) {
    if (!detail?.readings || !detail?.statuses) {
      return;
    }

    const tempUnit = currentSettings.preferences.temperatureUnit;
    Object.entries(MONITORING_CONFIG.sensors).forEach(([sensorName, sensor]) => {
      const rawValue = detail.readings[sensorName];
      const status = detail.statuses[sensorName] || "normal";
      const card = root.querySelector(`[data-landing-sensor="${sensorName}"]`);
      const valueEl = root.querySelector(`[data-landing-value="${sensorName}"]`);
      const unitEl = root.querySelector(`[data-landing-unit="${sensorName}"]`);
      const lineEl = root.querySelector(`[data-landing-spark-line="${sensorName}"]`);
      const fillEl = root.querySelector(`[data-landing-spark-fill="${sensorName}"]`);
      if (!card || !valueEl || !unitEl || !lineEl || !fillEl) {
        return;
      }

      if (!Number.isFinite(rawValue)) {
        return;
      }

      const displayValue = sensorName === "temperature"
        ? convertTemperature(rawValue, tempUnit)
        : rawValue;

      card.dataset.status = status;
      valueEl.textContent = displayValue.toFixed(sensor.precision);
      unitEl.textContent = sensorName === "temperature" ? `°${tempUnit}` : sensor.unit;

      if (recordSparkline) {
        const history = sparkHistory[sensorName];
        history.push(rawValue);
        if (history.length > SPARKLINE_POINTS) {
          history.shift();
        }
        const paths = buildSparklinePaths(history);
        if (paths) {
          lineEl.setAttribute("d", paths.linePath);
          fillEl.setAttribute("d", paths.fillPath);
        }
      }
    });
  }

  function updateSystemPill() {
    if (lastReadingDetail?.statuses) {
      const statuses = Object.values(lastReadingDetail.statuses);
      if (statuses.includes("critical")) {
        systemStatusBadge.dataset.status = "critical";
        systemStatusLabel.textContent = "Critical Alert";
        return;
      }
      if (statuses.includes("warning")) {
        systemStatusBadge.dataset.status = "warning";
        systemStatusLabel.textContent = "Warning Active";
        return;
      }
    }

    if (lastConnectionStatus === "online") {
      systemStatusBadge.dataset.status = "normal";
      systemStatusLabel.textContent = "Live System Online";
    } else if (lastConnectionStatus === "disconnected") {
      systemStatusBadge.dataset.status = "offline";
      systemStatusLabel.textContent = "Sensor Disconnected";
    } else {
      systemStatusBadge.dataset.status = "loading";
      systemStatusLabel.textContent = "Checking System…";
    }
  }

  document.addEventListener(APP_EVENTS.READINGS_UPDATED, (event) => {
    const isNewTimestamp =
      !lastReadingDetail || lastReadingDetail.timestamp !== event.detail.timestamp;
    lastReadingDetail = event.detail;
    renderReadings(event.detail, isNewTimestamp);
    updateSystemPill();
  });

  document.addEventListener(APP_EVENTS.SETTINGS_UPDATED, () => {
    const unitEl = root.querySelector('[data-landing-unit="temperature"]');
    if (unitEl) {
      unitEl.textContent = `°${currentSettings.preferences.temperatureUnit}`;
    }
    if (lastReadingDetail) {
      renderReadings(lastReadingDetail, false);
    }
  });

  document.addEventListener(APP_EVENTS.CONNECTION_UPDATED, (event) => {
    lastConnectionStatus = event.detail?.status || "loading";
    espBadge.dataset.status = lastConnectionStatus;
    if (lastConnectionStatus === "online") {
      espStatusLabel.textContent = "Real-time Sensor Data from ESP32";
    } else if (lastConnectionStatus === "disconnected") {
      espStatusLabel.textContent = "ESP32 Disconnected (waiting for live data)";
    } else {
      espStatusLabel.textContent = "Checking ESP32 sensor stream…";
    }
    updateSystemPill();
  });
}
