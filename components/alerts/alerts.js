import {
  APP_EVENTS,
  convertTemperature,
  currentSettings,
  MONITORING_CONFIG,
} from "../../js/config.js";

const MAX_FAULT_HISTORY = 50;
const SEVERITY_RANK = { warning: 1, critical: 2 };

function formatTimestamp(timestamp) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(timestamp));
}

function createHistoryEntry(fault, timestamp) {
  const element = document.createElement("li");
  element.className = "fault-history-item";

  const heading = document.createElement("div");
  heading.className = "fault-history-item-heading";

  const type = document.createElement("strong");
  type.className = "fault-history-type";
  type.textContent = fault.type;

  const severity = document.createElement("span");
  severity.className = "fault-history-severity";
  heading.append(type, severity);

  const reading = document.createElement("p");
  reading.className = "fault-history-reading";

  const footer = document.createElement("div");
  footer.className = "fault-history-item-footer";

  const detectedTime = document.createElement("time");
  const state = document.createElement("span");
  state.className = "fault-history-state";
  footer.append(detectedTime, state);
  element.append(heading, reading, footer);

  const entry = {
    ...fault,
    currentSeverity: fault.severity,
    currentValue: fault.value,
    detectedAt: timestamp,
    clearedAt: null,
    element,
    severityElement: severity,
    readingElement: reading,
    detectedTime,
    stateElement: state,
  };
  updateHistoryEntry(entry);
  return entry;
}

function updateHistoryEntry(entry) {
  entry.element.dataset.severity = entry.severity;
  entry.element.dataset.state = entry.clearedAt === null ? "active" : "cleared";
  entry.severityElement.textContent = entry.severity.toUpperCase();
  const displayValue = entry.sensorName === "temperature"
    ? convertTemperature(entry.value, currentSettings.preferences.temperatureUnit)
    : entry.value;
  const displayUnit = entry.sensorName === "temperature"
    ? `°${currentSettings.preferences.temperatureUnit}`
    : entry.unit;
  entry.readingElement.textContent =
    `${entry.sensorName.charAt(0).toUpperCase() + entry.sensorName.slice(1)} · ${displayValue.toFixed(2)} ${displayUnit}`;
  entry.detectedTime.dateTime = new Date(entry.detectedAt).toISOString();
  entry.detectedTime.textContent = `Detected ${formatTimestamp(entry.detectedAt)}`;
  entry.stateElement.textContent =
    entry.clearedAt === null ? "ACTIVE" : `Cleared ${formatTimestamp(entry.clearedAt)}`;
}

function trimHistory(history) {
  while (history.length > MAX_FAULT_HISTORY) {
    let oldestClearedIndex = -1;
    for (let index = history.length - 1; index >= 0; index -= 1) {
      if (history[index].clearedAt !== null) {
        oldestClearedIndex = index;
        break;
      }
    }

    const [removed] = history.splice(
      oldestClearedIndex >= 0 ? oldestClearedIndex : history.length - 1,
      1,
    );
    removed.element.remove();
  }
}

export function initializeAlerts() {
  const notification = document.querySelector("#fault-notification");
  const notificationTitle = document.querySelector("[data-fault-title]");
  const notificationTime = document.querySelector("[data-fault-time]");
  const notificationSeverity = document.querySelector("[data-fault-severity]");
  const historyList = document.querySelector("#alert-history-list");
  const historyEmpty = document.querySelector("#alert-history-empty");
  const historyCount = document.querySelector("#fault-history-count");
  const activeFaultSummary = document.querySelector("#active-fault-summary");
  const activeFaultCount = document.querySelector("#active-fault-count");
  const navigationAlertCount = document.querySelector("#nav-alert-count");
  const virtualLedStatus = document.querySelector("#virtual-led-status");
  const virtualLedLabel = document.querySelector("[data-virtual-led-label]");

  if (
    !notification ||
    !notificationTitle ||
    !notificationTime ||
    !notificationSeverity ||
    !historyList ||
    !historyEmpty ||
    !historyCount ||
    !activeFaultSummary ||
    !activeFaultCount ||
    !navigationAlertCount ||
    !virtualLedStatus ||
    !virtualLedLabel
  ) {
    throw new Error("Alert components are missing required notification or history markup.");
  }

  const activeFaults = new Map();
  const history = [];
  let hasReadings = false;

  function updateCounts() {
    const activeCount = activeFaults.size;
    historyEmpty.hidden = history.length > 0;
    historyEmpty.textContent = hasReadings
      ? "No faults detected. All live readings are within configured limits."
      : "Waiting for live sensor readings.";
    historyCount.textContent =
      `${history.length} ${history.length === 1 ? "event" : "events"}`;
    activeFaultSummary.textContent =
      activeCount === 0
        ? "No active faults"
        : `${activeCount} active ${activeCount === 1 ? "fault" : "faults"}`;
    activeFaultCount.textContent = String(activeCount).padStart(2, "0");
    navigationAlertCount.textContent = String(activeCount);
    navigationAlertCount.hidden = activeCount === 0;

    const hasFault = activeCount > 0;
    virtualLedStatus.dataset.status = hasFault ? "fault" : "normal";
    virtualLedLabel.textContent = hasFault
      ? "SENSOR STATUS · FAULT"
      : "SENSOR STATUS · NORMAL";
  }

  function renderNotification() {
    const highestPriorityFault = [...activeFaults.values()].sort(
      (first, second) =>
        SEVERITY_RANK[second.currentSeverity] - SEVERITY_RANK[first.currentSeverity] ||
        second.detectedAt - first.detectedAt,
    ).find((fault) =>
      fault.currentSeverity === "critical" ||
      currentSettings.alerts.warningNotifications,
    );

    if (!highestPriorityFault) {
      notification.hidden = true;
      return;
    }

    const sensorName =
      highestPriorityFault.sensorName.charAt(0).toUpperCase() +
      highestPriorityFault.sensorName.slice(1);
    const displayValue = highestPriorityFault.sensorName === "temperature"
      ? convertTemperature(
        highestPriorityFault.currentValue,
        currentSettings.preferences.temperatureUnit,
      )
      : highestPriorityFault.currentValue;
    const displayUnit = highestPriorityFault.sensorName === "temperature"
      ? `°${currentSettings.preferences.temperatureUnit}`
      : highestPriorityFault.unit;
    notification.dataset.severity = highestPriorityFault.currentSeverity;
    notificationTitle.textContent =
      `${highestPriorityFault.type} · ${sensorName} ${displayValue.toFixed(1)} ${displayUnit}`;
    notificationTime.dateTime = new Date(highestPriorityFault.detectedAt).toISOString();
    notificationTime.textContent =
      `Detected ${formatTimestamp(highestPriorityFault.detectedAt)}`;
    notificationSeverity.textContent =
      `${highestPriorityFault.currentSeverity.toUpperCase()} FAULT`;
    notification.hidden = false;
  }

  function getFault(sensorName, value, severity) {
    if (severity === "normal") {
      return null;
    }

    if (!currentSettings.alerts[sensorName]) {
      return null;
    }

    const sensor = MONITORING_CONFIG.sensors[sensorName];
    if (!sensor) {
      throw new RangeError(`Unknown sensor: ${sensorName}`);
    }

    let type;
    if (sensorName === "voltage") {
      type = value < sensor.thresholds.min ? "Undervoltage" : "Overvoltage";
    } else if (sensorName === "current") {
      type = "Overcurrent";
    } else if (sensorName === "temperature") {
      type = "Overtemperature";
    } else {
      throw new RangeError(`No fault type is configured for the ${sensorName} sensor.`);
    }

    return { sensorName, type, severity, value, unit: sensor.unit };
  }

  function updateActiveFaults(detectedFaults, timestamp) {
    const currentFaults = new Map(detectedFaults.map((fault) => [fault.type, fault]));
    let notificationChanged = false;

    activeFaults.forEach((entry, faultType) => {
      if (!currentFaults.has(faultType)) {
        entry.clearedAt = timestamp;
        activeFaults.delete(faultType);
        updateHistoryEntry(entry);
        notificationChanged = true;
      }
    });

    currentFaults.forEach((fault, faultType) => {
      const activeEntry = activeFaults.get(faultType);
      if (activeEntry) {
        const severityChanged = activeEntry.currentSeverity !== fault.severity;
        activeEntry.currentSeverity = fault.severity;
        activeEntry.currentValue = fault.value;

        if (severityChanged) {
          activeEntry.severity = fault.severity;
          activeEntry.value = fault.value;
          updateHistoryEntry(activeEntry);
        }
        notificationChanged ||= severityChanged;
        return;
      }

      const entry = createHistoryEntry(fault, timestamp);
      activeFaults.set(faultType, entry);
      history.unshift(entry);
      historyList.prepend(entry.element);
      trimHistory(history);
      notificationChanged = true;
    });

    updateCounts();
    if (notificationChanged) {
      renderNotification();
    }
  }

  document.addEventListener(APP_EVENTS.READINGS_UPDATED, (event) => {
    const { timestamp, readings, statuses } = event.detail;
    hasReadings = true;
    const detectedFaults = Object.entries(statuses)
      .map(([sensorName, severity]) =>
        getFault(sensorName, readings[sensorName], severity),
      )
      .filter((fault) => fault !== null);
    updateActiveFaults(detectedFaults, timestamp);
  });

  document.addEventListener(APP_EVENTS.SETTINGS_UPDATED, () => {
    history.forEach(updateHistoryEntry);
    renderNotification();
  });
}
