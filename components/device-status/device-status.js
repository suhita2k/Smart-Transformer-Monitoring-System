import { APP_EVENTS, currentSettings } from "../../js/config.js";

export function initializeDeviceStatus(root) {
  const panel = root?.querySelector("#device-status");
  const name = panel?.querySelector("[data-device-name]");
  const id = panel?.querySelector("[data-device-id]");
  const connectionStatus = panel?.querySelector("[data-device-connection-status]");
  const connectionIndicator = panel?.querySelector(".device-online");
  if (!panel || !name || !id || !connectionStatus || !connectionIndicator) {
    throw new Error("Device status markup is missing.");
  }

  function updateDeviceConfiguration(settings) {
    name.textContent = settings.device.name;
    id.textContent = settings.device.id;
  }

  updateDeviceConfiguration(currentSettings);
  document.addEventListener(APP_EVENTS.SETTINGS_UPDATED, (event) => {
    updateDeviceConfiguration(event.detail.settings);
  });

  document.addEventListener(APP_EVENTS.CONNECTION_UPDATED, (event) => {
    const { status } = event.detail;
    connectionStatus.textContent = {
      loading: "Loading…",
      online: "Online",
      disconnected: "Disconnected",
      offline: "Offline",
    }[status];
    connectionIndicator.dataset.status = status;
  });
}
