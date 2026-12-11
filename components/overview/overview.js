import { APP_EVENTS } from "../../js/config.js";

const HEALTH_LABELS = {
  normal: ["HEALTHY", "All sensor readings are within configured limits."],
  warning: ["WARNING", "One or more readings are outside the normal range."],
  critical: ["CRITICAL", "A critical threshold has been exceeded. Check sensor readings."],
};
const HEALTH_PENALTIES = { normal: 0, warning: 20, critical: 60 };

function getOverallStatus(statuses) {
  const sensorStatuses = Object.values(statuses);
  if (sensorStatuses.length === 0) {
    throw new Error("At least one sensor status is required to calculate system health.");
  }

  return sensorStatuses.includes("critical")
    ? "critical"
    : sensorStatuses.includes("warning")
      ? "warning"
      : "normal";
}

export function initializeOverview(root) {
  if (!root) {
    throw new Error("Overview health mount point is missing.");
  }

  const healthPanel = root.querySelector(".health-panel");
  const healthStatus = root.querySelector("#health-status");
  const healthScore = root.querySelector("[data-health-score]");
  const healthSummary = root.querySelector("[data-health-summary]");
  const healthMeter = root.querySelector(".health-meter");
  if (!healthPanel || !healthStatus || !healthScore || !healthSummary || !healthMeter) {
    throw new Error("Overview markup is missing system health indicators.");
  }

  document.addEventListener(APP_EVENTS.READINGS_UPDATED, (event) => {
    const { statuses } = event.detail;
    const sensorStatuses = Object.values(statuses);
    const overallStatus = getOverallStatus(statuses);
    const score = Math.max(
      0,
      Math.round(
        100 -
          sensorStatuses.reduce(
            (total, status) => total + HEALTH_PENALTIES[status],
            0,
          ) /
            sensorStatuses.length,
      ),
    );
    const [healthLabel, summary] = HEALTH_LABELS[overallStatus];

    root.querySelectorAll("[data-health-sensor]").forEach((item) => {
      const sensorStatus = statuses[item.dataset.healthSensor];
      const statusLabel = item.querySelector("[data-health-sensor-label]");
      if (!sensorStatus || !statusLabel) {
        throw new Error(`Missing health breakdown status for ${item.dataset.healthSensor}.`);
      }

      item.dataset.status = sensorStatus;
      statusLabel.textContent =
        sensorStatus.charAt(0).toUpperCase() + sensorStatus.slice(1);
    });

    healthPanel.dataset.status = overallStatus;
    healthStatus.dataset.status = overallStatus;
    healthStatus.querySelector("[data-health-label]").textContent = healthLabel;
    healthScore.dataset.status = overallStatus;
    healthScore.textContent = String(score);
    healthSummary.textContent = summary;
    healthMeter.dataset.status = overallStatus;
    healthMeter.setAttribute("aria-valuenow", String(score));
    healthMeter.firstElementChild.style.width = `${score}%`;
  });
}
