import { COMPONENTS, initializeBackendSettingsSync, loadSettings } from "./config.js";
import { initializeRouter } from "./router.js";
import { createPreloaderController } from "../components/preloader/preloader.js";
import { initializeLanding } from "../components/landing/landing.js";
import { initializeSidebar } from "../components/sidebar/sidebar.js";
import { initializeNavbar } from "../components/navbar/navbar.js";
import { initializeOverview } from "../components/overview/overview.js";
import { initializeMonitoring } from "../components/monitoring/monitoring.js";
import { initializeCharts } from "../components/charts/charts.js";
import { initializeAlerts } from "../components/alerts/alerts.js";
import { initializeDeviceStatus } from "../components/device-status/device-status.js";
import { initializeSettings } from "../components/settings/settings.js";

async function loadComponent(component) {
  const response = await fetch(component.path);
  if (!response.ok) {
    throw new Error(`Could not load ${component.path} (${response.status}).`);
  }

  const template = document.createElement("template");
  template.innerHTML = await response.text();
  const parts = template.content.querySelectorAll("template[data-component-part]");

  if (parts.length > 0) {
    parts.forEach((part) => {
      const partName = part.dataset.componentPart;
      const slot = document.querySelector(
        `[data-component-slot="${component.id}:${partName}"]`,
      );
      if (!slot) {
        throw new Error(`Missing mount point for ${component.id}:${partName}.`);
      }

      slot.replaceChildren(part.content.cloneNode(true));
    });
    return;
  }

  const slot = document.querySelector(`[data-component-slot="${component.id}"]`);
  if (!slot) {
    throw new Error(`Missing mount point for ${component.id}.`);
  }

  slot.replaceChildren(template.content.cloneNode(true));
}

async function loadComponents() {
  await Promise.all(COMPONENTS.map(loadComponent));
}

const preloader = createPreloaderController();

function initializeComponents() {
  initializeLanding(document.querySelector('[data-component-slot="landing"]'));
  initializeSidebar(document.querySelector('[data-component-slot="sidebar"]'));
  initializeNavbar(document.querySelector('[data-component-slot="navbar"]'));
  initializeOverview(document.querySelector('[data-component-slot="overview:health"]'));
  initializeCharts(document.querySelector('[data-component-slot="charts"]'));
  initializeAlerts();
  initializeDeviceStatus(document.querySelector('[data-component-slot="device-status"]'));
  initializeSettings(document.querySelector('[data-component-slot="settings"]'));
  initializeRouter();
  initializeMonitoring(document.querySelector('[data-component-slot="monitoring"]'));
}

function showStartupError(error) {
  preloader.finish();
  const errorPanel = document.querySelector("#app-error");
  const message = error instanceof Error ? error.message : String(error);
  console.error("Dashboard startup failed.", error);

  if (errorPanel) {
    errorPanel.textContent = `Dashboard could not start: ${message}`;
    errorPanel.hidden = false;
  }
}

Promise.resolve()
  .then(loadSettings)
  .then(loadComponents)
  .then(initializeComponents)
  .then(() => {
    preloader.markComponentsReady();
    void initializeBackendSettingsSync();
  })
  .catch(showStartupError);
