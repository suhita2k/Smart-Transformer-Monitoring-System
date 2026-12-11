import {
  APP_EVENTS,
  convertTemperature,
  convertTemperatureToCelsius,
  createDefaultSettings,
  currentSettings,
  saveSettings,
  syncSettingsToBackend,
  validateNumericValue,
  validateSettings,
} from "../../js/config.js";

function getField(form, id) {
  const field = form.querySelector(`#${id}`);
  if (!field) {
    throw new Error(`Settings form is missing the ${id} field.`);
  }
  return field;
}

function readNumber(form, id, label, minimum, maximum, errors) {
  const field = getField(form, id);
  const error = validateNumericValue(field.value, label, minimum, maximum);
  field.setAttribute("aria-invalid", String(Boolean(error)));
  if (error) {
    errors.push(error);
    return null;
  }
  return Number(field.value);
}

function setNumericField(form, id, value) {
  const number = Number(value);
  getField(form, id).value = Number.isFinite(number)
    ? (Number(number.toFixed(1)) === number ? number.toFixed(1) : String(number))
    : "";
}

function setTemperatureUnitLabels(root, unit) {
  root.querySelectorAll("[data-temperature-unit-label]").forEach((label) => {
    label.textContent = `°${unit}`;
  });
}

function populateForm(form, root, settings) {
  const unit = settings.preferences.temperatureUnit;
  const displayTemperature = (value) => convertTemperature(value, unit);

  setNumericField(form, "voltage-warning-min", settings.thresholds.voltage.warningMin);
  setNumericField(form, "voltage-warning-max", settings.thresholds.voltage.warningMax);
  setNumericField(form, "voltage-critical-min", settings.thresholds.voltage.criticalMin);
  setNumericField(form, "voltage-critical-max", settings.thresholds.voltage.criticalMax);
  setNumericField(form, "current-warning-max", settings.thresholds.current.warningMax);
  setNumericField(form, "current-critical-max", settings.thresholds.current.criticalMax);
  setNumericField(
    form,
    "temperature-warning-max",
    displayTemperature(settings.thresholds.temperature.warningMax),
  );
  setNumericField(
    form,
    "temperature-critical-max",
    displayTemperature(settings.thresholds.temperature.criticalMax),
  );

  getField(form, "temperature-unit").value = unit;
  getField(form, "voltage-alerts").checked = settings.alerts.voltage;
  getField(form, "current-alerts").checked = settings.alerts.current;
  getField(form, "temperature-alerts").checked = settings.alerts.temperature;
  getField(form, "warning-notifications").checked =
    settings.alerts.warningNotifications;
  getField(form, "device-name").value = settings.device.name;
  getField(form, "device-id").value = settings.device.id;
  form.dataset.temperatureUnit = unit;
  setTemperatureUnitLabels(root, unit);
}

function collectSettings(form) {
  const errors = [];
  const temperatureUnit = getField(form, "temperature-unit").value;
  const temperatureMinimum = temperatureUnit === "F" ? -40 : -40;
  const temperatureMaximum = temperatureUnit === "F" ? 302 : 150;
  const read = (id, label, minimum, maximum) =>
    readNumber(form, id, label, minimum, maximum, errors);
  const toCelsius = (value) => {
    if (value === null) {
      return null;
    }
    if (temperatureUnit === "C") {
      return value;
    }
    return Number(convertTemperatureToCelsius(value, temperatureUnit).toFixed(2));
  };

  const settings = {
    thresholds: {
      voltage: {
        warningMin: read("voltage-warning-min", "Voltage warning minimum", 0, 30),
        warningMax: read("voltage-warning-max", "Voltage warning maximum", 0, 30),
        criticalMin: read("voltage-critical-min", "Voltage critical minimum", 0, 30),
        criticalMax: read("voltage-critical-max", "Voltage critical maximum", 0, 30),
      },
      current: {
        warningMax: read("current-warning-max", "Current warning limit", 0, 100),
        criticalMax: read("current-critical-max", "Current critical limit", 0, 100),
      },
      temperature: {
        warningMax: toCelsius(
          read(
            "temperature-warning-max",
            "Temperature warning limit",
            temperatureMinimum,
            temperatureMaximum,
          ),
        ),
        criticalMax: toCelsius(
          read(
            "temperature-critical-max",
            "Temperature critical limit",
            temperatureMinimum,
            temperatureMaximum,
          ),
        ),
      },
    },
    preferences: {
      temperatureUnit,
    },
    alerts: {
      voltage: getField(form, "voltage-alerts").checked,
      current: getField(form, "current-alerts").checked,
      temperature: getField(form, "temperature-alerts").checked,
      warningNotifications: getField(form, "warning-notifications").checked,
    },
    device: {
      name: getField(form, "device-name").value.trim(),
      id: getField(form, "device-id").value.trim(),
    },
  };

  return { settings, errors: [...new Set([...errors, ...validateSettings(settings)])] };
}

function showFeedback(feedback, message, state = "error") {
  feedback.textContent = message;
  feedback.dataset.state = state;
  feedback.hidden = false;
  feedback.setAttribute("role", state === "success" ? "status" : "alert");
  feedback.setAttribute("aria-live", state === "success" ? "polite" : "assertive");
}

function clearInvalidState(form) {
  form.querySelectorAll('[aria-invalid="true"]').forEach((field) => {
    field.removeAttribute("aria-invalid");
  });
}

export function initializeSettings(root) {
  const form = root?.querySelector("#settings-form");
  const feedback = root?.querySelector("#settings-feedback");
  const resetButton = root?.querySelector("#reset-settings");
  const temperatureUnitField = root?.querySelector("#temperature-unit");
  if (!form || !feedback || !resetButton || !temperatureUnitField) {
    throw new Error("Settings markup is missing its form controls.");
  }

  let isSavingLocally = false;

  populateForm(form, root, currentSettings);

  document.addEventListener(APP_EVENTS.SETTINGS_UPDATED, (event) => {
    if (isSavingLocally || !event.detail?.settings) {
      return;
    }
    clearInvalidState(form);
    populateForm(form, root, event.detail.settings);
  });

  temperatureUnitField.addEventListener("change", () => {
    const previousUnit = form.dataset.temperatureUnit;
    const nextUnit = temperatureUnitField.value;
    if (previousUnit === nextUnit) {
      return;
    }

    ["temperature-warning-max", "temperature-critical-max"].forEach((id) => {
      const field = getField(form, id);
      if (field.value.trim() === "" || !Number.isFinite(Number(field.value))) {
        return;
      }

      const celsiusValue = convertTemperatureToCelsius(
        Number(field.value),
        previousUnit,
      );
      const converted = convertTemperature(celsiusValue, nextUnit);
      field.value = Number(converted.toFixed(1)) === converted
        ? converted.toFixed(1)
        : converted.toFixed(2);
    });

    form.dataset.temperatureUnit = nextUnit;
    setTemperatureUnitLabels(root, nextUnit);
  });

  form.addEventListener("input", (event) => {
    event.target.removeAttribute("aria-invalid");
    feedback.hidden = true;
  });

  async function persistAndSync(nextSettings, successMessage) {
    let saved;
    isSavingLocally = true;
    try {
      saved = saveSettings(nextSettings);
      populateForm(form, root, saved);
    } finally {
      isSavingLocally = false;
    }

    try {
      await syncSettingsToBackend(saved);
      showFeedback(feedback, successMessage, "success");
    } catch (error) {
      const reason = error instanceof Error ? error.message : String(error);
      showFeedback(
        feedback,
        `${successMessage} Backend sync failed (${reason}).`,
      );
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearInvalidState(form);
    const { settings, errors } = collectSettings(form);
    if (errors.length > 0) {
      showFeedback(feedback, errors.join(" "));
      return;
    }

    try {
      await persistAndSync(settings, "Settings saved and applied.");
    } catch (error) {
      showFeedback(
        feedback,
        error instanceof Error ? error.message : String(error),
      );
    }
  });

  resetButton.addEventListener("click", async () => {
    clearInvalidState(form);
    try {
      await persistAndSync(
        createDefaultSettings(),
        "Settings restored to defaults.",
      );
    } catch (error) {
      showFeedback(
        feedback,
        error instanceof Error ? error.message : String(error),
      );
    }
  });
}
