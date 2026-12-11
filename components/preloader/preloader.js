import { APP_EVENTS } from "../../js/config.js";

export function createPreloaderController() {
  const overlay = document.querySelector("#app-preloader");
  const statusText = overlay?.querySelector("[data-preloader-status]");
  const fillBar = overlay?.querySelector("[data-preloader-fill]");
  const percentText = overlay?.querySelector("[data-preloader-percent]");
  const stepElements = {
    sensors: overlay?.querySelector('[data-preloader-step="sensors"]'),
    data: overlay?.querySelector('[data-preloader-step="data"]'),
    dashboard: overlay?.querySelector('[data-preloader-step="dashboard"]'),
  };

  if (!overlay || !statusText || !fillBar || !percentText) {
    document.body.classList.remove("is-preloading");
    return {
      markComponentsReady() {},
      finish() {},
    };
  }

  let currentPercent = 12;
  let componentsReady = false;
  let dataProbeSeen = false;
  let finished = false;
  let sensorConnectionOutcome = "done";

  function setProgress(percent, message) {
    currentPercent = Math.max(currentPercent, Math.min(100, Math.round(percent)));
    fillBar.style.width = `${currentPercent}%`;
    percentText.textContent = `${currentPercent}%`;
    if (message) {
      statusText.textContent = message;
    }
  }

  function setStepState(stepName, state) {
    const step = stepElements[stepName];
    if (step) {
      step.dataset.state = state;
    }
  }

  function hidePreloader() {
    if (finished) {
      return;
    }
    finished = true;
    setStepState("sensors", sensorConnectionOutcome);
    setStepState("data", dataProbeSeen ? "done" : sensorConnectionOutcome);
    setStepState("dashboard", "done");
    setProgress(100, "System Ready");

    window.setTimeout(() => {
      overlay.classList.add("is-hidden");
      document.body.classList.remove("is-preloading");
      window.setTimeout(() => {
        overlay.setAttribute("aria-hidden", "true");
        overlay.hidden = true;
      }, 480);
    }, 240);
  }

  setStepState("sensors", "active");
  setProgress(18, "Initializing System...");

  const progressTimer = window.setInterval(() => {
    if (finished) {
      window.clearInterval(progressTimer);
      return;
    }
    if (!componentsReady && currentPercent < 48) {
      setProgress(currentPercent + 6);
    } else if (componentsReady && !dataProbeSeen && currentPercent < 86) {
      setProgress(currentPercent + 5);
    }
  }, 140);

  function onConnectionUpdate(event) {
    const status = event.detail?.status;
    if (status === "loading") {
      return;
    }
    sensorConnectionOutcome = status === "online" ? "done" : "offline";
    setStepState("sensors", sensorConnectionOutcome);
    if (!dataProbeSeen) {
      dataProbeSeen = true;
      setStepState("data", status === "online" ? "done" : "offline");
      setStepState("dashboard", "active");
      setProgress(88, "Loading Dashboard...");
    }
    if (componentsReady) {
      window.clearInterval(progressTimer);
      window.setTimeout(hidePreloader, 260);
    }
  }

  function onReadingsUpdate() {
    dataProbeSeen = true;
    sensorConnectionOutcome = "done";
    setStepState("sensors", "done");
    setStepState("data", "done");
    setStepState("dashboard", "active");
    setProgress(92, "Loading Dashboard...");
    if (componentsReady) {
      window.clearInterval(progressTimer);
      window.setTimeout(hidePreloader, 220);
    }
  }

  document.addEventListener(APP_EVENTS.CONNECTION_UPDATED, onConnectionUpdate);
  document.addEventListener(APP_EVENTS.READINGS_UPDATED, onReadingsUpdate);

  // Never trap the user on the preloader if the backend is offline or slow.
  const fallbackTimer = window.setTimeout(() => {
    window.clearInterval(progressTimer);
    hidePreloader();
  }, 2200);

  return {
    markComponentsReady() {
      componentsReady = true;
      setStepState("sensors", sensorConnectionOutcome === "offline" ? "offline" : "done");
      setStepState("data", dataProbeSeen ? "done" : "active");
      setProgress(62, "Reading Sensor Data...");
      if (dataProbeSeen) {
        window.clearInterval(progressTimer);
        window.clearTimeout(fallbackTimer);
        window.setTimeout(hidePreloader, 260);
      }
    },
    finish() {
      window.clearInterval(progressTimer);
      window.clearTimeout(fallbackTimer);
      document.removeEventListener(APP_EVENTS.CONNECTION_UPDATED, onConnectionUpdate);
      document.removeEventListener(APP_EVENTS.READINGS_UPDATED, onReadingsUpdate);
      hidePreloader();
    },
  };
}
