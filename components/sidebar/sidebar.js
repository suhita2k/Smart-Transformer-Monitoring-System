import { APP_EVENTS, currentSettings } from "../../js/config.js";

export function initializeSidebar(root) {
  const navigation = root?.querySelector("#primary-navigation");
  const menuToggle = document.querySelector(".menu-toggle");
  const backdrop = root?.querySelector(".sidebar-backdrop");
  const deviceName = root?.querySelector("[data-sidebar-device-name]");
  const deviceId = root?.querySelector("[data-sidebar-device-id]");

  if (!navigation || !menuToggle || !backdrop || !deviceName || !deviceId) {
    throw new Error("Sidebar markup is missing its navigation controls.");
  }

  function updateDeviceLabel(settings) {
    deviceName.textContent = settings.device.name;
    deviceId.textContent = settings.device.id;
  }

  function setNavigationOpen(isOpen) {
    navigation.classList.toggle("is-open", isOpen);
    document.body.classList.toggle("navigation-open", isOpen);
    menuToggle.setAttribute("aria-expanded", String(isOpen));
    menuToggle.setAttribute("aria-label", isOpen ? "Close navigation" : "Open navigation");
  }

  menuToggle.addEventListener("click", () => {
    setNavigationOpen(menuToggle.getAttribute("aria-expanded") !== "true");
  });

  navigation.querySelectorAll(".nav-link").forEach((link) => {
    link.addEventListener("click", () => setNavigationOpen(false));
  });

  backdrop.addEventListener("click", () => setNavigationOpen(false));

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      setNavigationOpen(false);
    }
  });

  updateDeviceLabel(currentSettings);
  document.addEventListener(APP_EVENTS.SETTINGS_UPDATED, (event) => {
    updateDeviceLabel(event.detail.settings);
  });
}
