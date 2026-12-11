import { APP_EVENTS } from "../../js/config.js";

const STATUS_LABELS = {
  normal: "Normal",
  warning: "Warning",
  critical: "Critical",
};

function updateClock(root) {
  const clock = root.querySelector("#current-time");
  const date = clock?.querySelector(".clock-date");
  const time = clock?.querySelector(".clock-time");
  if (!clock || !date || !time) {
    throw new Error("Navbar markup is missing its date and time display.");
  }

  const now = new Date();
  clock.dateTime = now.toISOString();
  date.textContent = new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
  }).format(now);
  time.textContent = new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  }).format(now);
}

export function initializeNavbar(root) {
  if (!root) {
    throw new Error("Navbar mount point is missing.");
  }

  const statusIndicator = root.querySelector("#system-status");
  const statusLabel = root.querySelector("[data-system-status-label]");
  if (!statusIndicator || !statusLabel) {
    throw new Error("Navbar markup is missing its system status indicator.");
  }

  updateClock(root);
  window.setInterval(() => updateClock(root), 60_000);

  document.addEventListener(APP_EVENTS.READINGS_UPDATED, (event) => {
    const statuses = Object.values(event.detail.statuses);
    const status = statuses.includes("critical")
      ? "critical"
      : statuses.includes("warning")
        ? "warning"
        : "normal";

    statusIndicator.dataset.status = status;
    statusLabel.textContent = STATUS_LABELS[status];
  });
}
