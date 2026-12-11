export const APP_EVENTS = Object.freeze({
  READINGS_UPDATED: "transformer:readings-updated",
  SETTINGS_UPDATED: "transformer:settings-updated",
  CONNECTION_UPDATED: "transformer:connection-updated",
});

export const SETTINGS_STORAGE_KEY = "smart-transformer-settings-v1";

export const SENSOR_DATA_API_URL =
  "https://127.0.0.1:8002/api/sensor-data/latest";
export const SENSOR_HISTORY_API_URL =
  "https://127.0.0.1:8002/api/sensor-data/history";
export const SETTINGS_API_URL = "https://127.0.0.1:8002/api/settings";
export const SENSOR_POLL_INTERVAL_MS = 2000;
export const SENSOR_API_TIMEOUT_MS = 5000;
export const SENSOR_STALE_AFTER_MS = 30_000;

export const MONITORING_CONFIG = {
  sensors: {
    voltage: {
      unit: "V",
      precision: 2,
      thresholds: { min: 11.4, max: 12.6, criticalMin: 10.8, criticalMax: 13.2 },
    },
    current: {
      unit: "A",
      precision: 2,
      thresholds: { max: 5, criticalMax: 8 },
    },
    temperature: {
      unit: "°C",
      precision: 2,
      thresholds: { max: 50, criticalMax: 65 },
    },
  },
};

export const DEFAULT_SETTINGS = {
  thresholds: {
    voltage: {
      warningMin: 11.4,
      warningMax: 12.6,
      criticalMin: 10.8,
      criticalMax: 13.2,
    },
    current: { warningMax: 5, criticalMax: 8 },
    temperature: { warningMax: 50, criticalMax: 65 },
  },
  preferences: {
    temperatureUnit: "C",
  },
  alerts: {
    voltage: true,
    current: true,
    temperature: true,
    warningNotifications: true,
  },
  device: {
    name: "ESP32 sensor gateway",
    id: "ESP32-SENSOR-01",
  },
};

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function cloneSettings(settings) {
  return JSON.parse(JSON.stringify(settings));
}

export function createDefaultSettings() {
  return cloneSettings(DEFAULT_SETTINGS);
}

export function validateNumericValue(value, label, minimum, maximum) {
  if (value === null || value === undefined || String(value).trim() === "") {
    return `${label} is required.`;
  }

  const number = Number(value);
  if (!Number.isFinite(number)) {
    return `${label} must be a finite number.`;
  }
  if (number < minimum || number > maximum) {
    return `${label} must be between ${minimum} and ${maximum}.`;
  }
  return null;
}

export function validateSettings(settings) {
  if (!isRecord(settings)) {
    return ["Settings data is invalid."];
  }

  const errors = [];
  const thresholds = isRecord(settings.thresholds) ? settings.thresholds : {};
  const voltage = isRecord(thresholds.voltage) ? thresholds.voltage : {};
  const current = isRecord(thresholds.current) ? thresholds.current : {};
  const temperature = isRecord(thresholds.temperature) ? thresholds.temperature : {};
  const preferences = isRecord(settings.preferences) ? settings.preferences : {};
  const alerts = isRecord(settings.alerts) ? settings.alerts : {};
  const device = isRecord(settings.device) ? settings.device : {};
  const numericValues = {};

  const validateNumber = (key, value, label, minimum, maximum) => {
    const error = validateNumericValue(value, label, minimum, maximum);
    if (error) {
      errors.push(error);
      return;
    }
    numericValues[key] = Number(value);
  };

  validateNumber("voltageWarningMin", voltage.warningMin, "Voltage warning minimum", 0, 30);
  validateNumber("voltageWarningMax", voltage.warningMax, "Voltage warning maximum", 0, 30);
  validateNumber("voltageCriticalMin", voltage.criticalMin, "Voltage critical minimum", 0, 30);
  validateNumber("voltageCriticalMax", voltage.criticalMax, "Voltage critical maximum", 0, 30);
  validateNumber("currentWarningMax", current.warningMax, "Current warning limit", 0, 100);
  validateNumber("currentCriticalMax", current.criticalMax, "Current critical limit", 0, 100);
  validateNumber(
    "temperatureWarningMax",
    temperature.warningMax,
    "Temperature warning limit",
    -40,
    150,
  );
  validateNumber(
    "temperatureCriticalMax",
    temperature.criticalMax,
    "Temperature critical limit",
    -40,
    150,
  );

  if (
    Number.isFinite(numericValues.voltageCriticalMin) &&
    Number.isFinite(numericValues.voltageWarningMin) &&
    Number.isFinite(numericValues.voltageWarningMax) &&
    Number.isFinite(numericValues.voltageCriticalMax) &&
    !(
      numericValues.voltageCriticalMin < numericValues.voltageWarningMin &&
      numericValues.voltageWarningMin < numericValues.voltageWarningMax &&
      numericValues.voltageWarningMax < numericValues.voltageCriticalMax
    )
  ) {
    errors.push("Voltage critical limits must surround the warning range.");
  }
  if (
    Number.isFinite(numericValues.currentWarningMax) &&
    Number.isFinite(numericValues.currentCriticalMax) &&
    numericValues.currentWarningMax >= numericValues.currentCriticalMax
  ) {
    errors.push("The current critical limit must exceed its warning limit.");
  }
  if (
    Number.isFinite(numericValues.temperatureWarningMax) &&
    Number.isFinite(numericValues.temperatureCriticalMax) &&
    numericValues.temperatureWarningMax >= numericValues.temperatureCriticalMax
  ) {
    errors.push("The temperature critical limit must exceed its warning limit.");
  }

  if (!["C", "F"].includes(preferences.temperatureUnit)) {
    errors.push("Choose Celsius or Fahrenheit for the temperature unit.");
  }
  ["voltage", "current", "temperature", "warningNotifications"].forEach((key) => {
    if (typeof alerts[key] !== "boolean") {
      errors.push(`The ${key} alert preference must be enabled or disabled.`);
    }
  });

  if (typeof device.name !== "string" || device.name.trim().length < 2 || device.name.trim().length > 40) {
    errors.push("Device name must be between 2 and 40 characters.");
  }
  if (
    typeof device.id !== "string" ||
    !/^[A-Za-z0-9._-]{3,32}$/.test(device.id.trim())
  ) {
    errors.push("Device ID must be 3–32 characters using letters, numbers, dots, underscores or hyphens.");
  }

  return errors;
}

function mergeSettingsWithDefaults(settings) {
  const defaults = createDefaultSettings();
  if (!isRecord(settings)) {
    return settings;
  }

  const mergeSection = (sectionName, childKeys) => {
    const source = isRecord(settings[sectionName]) ? settings[sectionName] : {};
    return Object.fromEntries(
      childKeys.map((key) => {
        const defaultValue = defaults[sectionName][key];
        const sourceValue = source[key];
        return [
          key,
          isRecord(defaultValue) && isRecord(sourceValue)
            ? { ...defaultValue, ...sourceValue }
            : sourceValue ?? defaultValue,
        ];
      }),
    );
  };

  return {
    thresholds: mergeSection("thresholds", ["voltage", "current", "temperature"]),
    preferences: mergeSection("preferences", ["temperatureUnit"]),
    alerts: mergeSection("alerts", [
      "voltage",
      "current",
      "temperature",
      "warningNotifications",
    ]),
    device: mergeSection("device", ["name", "id"]),
  };
}

export function applySettings(settings) {
  MONITORING_CONFIG.sensors.voltage.thresholds = {
    min: settings.thresholds.voltage.warningMin,
    max: settings.thresholds.voltage.warningMax,
    criticalMin: settings.thresholds.voltage.criticalMin,
    criticalMax: settings.thresholds.voltage.criticalMax,
  };
  MONITORING_CONFIG.sensors.current.thresholds = {
    max: settings.thresholds.current.warningMax,
    criticalMax: settings.thresholds.current.criticalMax,
  };
  MONITORING_CONFIG.sensors.temperature.thresholds = {
    max: settings.thresholds.temperature.warningMax,
    criticalMax: settings.thresholds.temperature.criticalMax,
  };
}

export let currentSettings = createDefaultSettings();

function parseValidSavedSettings(serialized) {
  if (serialized === null) {
    return null;
  }
  const parsed = JSON.parse(serialized);
  const candidate = mergeSettingsWithDefaults(parsed);
  const errors = validateSettings(candidate);
  if (errors.length > 0) {
    throw new Error(errors.join(" "));
  }
  return candidate;
}

function hasSavedSettings() {
  try {
    return parseValidSavedSettings(localStorage.getItem(SETTINGS_STORAGE_KEY)) !== null;
  } catch {
    return false;
  }
}

export function loadSettings() {
  let settings = createDefaultSettings();

  try {
    const serialized = localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (serialized !== null) {
      const saved = parseValidSavedSettings(serialized);
      if (saved !== null) {
        settings = saved;
      }
    }
  } catch (error) {
    console.warn(
      "Could not load saved settings from localStorage; using defaults.",
      error,
    );
  }

  currentSettings = settings;
  applySettings(currentSettings);
  return currentSettings;
}

export function saveSettings(settings) {
  const errors = validateSettings(settings);
  if (errors.length > 0) {
    throw new Error(errors.join(" "));
  }

  const normalizedSettings = mergeSettingsWithDefaults(settings);
  localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(normalizedSettings));
  currentSettings = normalizedSettings;
  applySettings(currentSettings);
  document.dispatchEvent(
    new CustomEvent(APP_EVENTS.SETTINGS_UPDATED, {
      detail: { settings: cloneSettings(currentSettings) },
    }),
  );
  return currentSettings;
}

export async function syncSettingsToBackend(settings) {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(
    () => controller.abort(),
    SENSOR_API_TIMEOUT_MS,
  );

  try {
    const response = await fetch(SETTINGS_API_URL, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
      signal: controller.signal,
    });
    if (!response.ok) {
      let detail = `Backend returned HTTP ${response.status}.`;
      try {
        const errorBody = await response.json();
        if (typeof errorBody?.detail === "string") {
          detail = errorBody.detail;
        }
      } catch {
        // Keep HTTP status fallback detail.
      }
      throw new Error(detail);
    }
    return await response.json();
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export async function initializeBackendSettingsSync() {
  if (hasSavedSettings()) {
    try {
      await syncSettingsToBackend(currentSettings);
    } catch (error) {
      console.warn("Could not sync saved browser settings to backend.", error);
    }
    return currentSettings;
  }

  const controller = new AbortController();
  const timeoutId = window.setTimeout(
    () => controller.abort(),
    SENSOR_API_TIMEOUT_MS,
  );

  try {
    const response = await fetch(SETTINGS_API_URL, {
      cache: "no-store",
      signal: controller.signal,
    });
    if (!response.ok) {
      return currentSettings;
    }

    const payload = await response.json();
    if (payload?.status !== "success" || !payload.has_saved || !payload.data) {
      return currentSettings;
    }

    const candidate = mergeSettingsWithDefaults(payload.data);
    if (validateSettings(candidate).length > 0) {
      return currentSettings;
    }

    localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(candidate));
    currentSettings = candidate;
    applySettings(currentSettings);
    document.dispatchEvent(
      new CustomEvent(APP_EVENTS.SETTINGS_UPDATED, {
        detail: { settings: cloneSettings(currentSettings) },
      }),
    );
    return currentSettings;
  } catch (error) {
    console.warn("Could not load settings from backend.", error);
    return currentSettings;
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export function convertTemperature(value, targetUnit) {
  return targetUnit === "F" ? (value * 9) / 5 + 32 : value;
}

export function convertTemperatureToCelsius(value, sourceUnit) {
  return sourceUnit === "F" ? ((value - 32) * 5) / 9 : value;
}

export const COMPONENTS = [
  { id: "landing", path: "components/landing/landing.html" },
  { id: "sidebar", path: "components/sidebar/sidebar.html" },
  { id: "navbar", path: "components/navbar/navbar.html" },
  { id: "overview", path: "components/overview/overview.html" },
  { id: "monitoring", path: "components/monitoring/monitoring.html" },
  { id: "charts", path: "components/charts/charts.html" },
  { id: "alerts", path: "components/alerts/alerts.html" },
  { id: "device-status", path: "components/device-status/device-status.html" },
  { id: "settings", path: "components/settings/settings.html" },
];
