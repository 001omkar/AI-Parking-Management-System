const $ = (selector) => document.querySelector(selector);
const elements = {
  total: $("#total-spaces"),
  available: $("#available-spaces"),
  occupied: $("#occupied-spaces"),
  percent: $("#occupancy-percent"),
  capacityLabel: $("#capacity-label"),
  capacityFraction: $("#capacity-fraction"),
  capacityBar: $("#capacity-bar"),
  capacityAlert: $("#capacity-alert"),
  videoState: $("#video-state"),
  videoBadge: $(".live-badge"),
  source: $("#source-name"),
  frames: $("#frame-count"),
  error: $("#video-error"),
  detections: $("#detection-list"),
  detectionCount: $("#detected-count"),
  slots: $("#slot-grid"),
  portalSlots: $("#portal-slot-grid"),
  slotSummary: $("#slot-summary"),
  portalSlotSummary: $("#portal-slot-summary"),
  entryGate: $("#entry-gate"),
  exitGate: $("#exit-gate"),
  entries: $("#entry-list"),
  exits: $("#exit-list"),
  activity: $("#activity-list"),
  toast: $("#toast"),
  dialog: $("#booking-dialog"),
  bookingForm: $("#booking-form"),
  pass: $("#parking-pass"),
};
let uploadedFilename = null;
let defaultVideo = null;
let toastTimer;
let occupancyChart;
let vehicleChart;

async function api(url, options = {}) {
  const response = await fetch(url, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `Request failed (${response.status}).`);
  return payload;
}

function showToast(message, isError = false) {
  elements.toast.textContent = message;
  elements.toast.classList.toggle("error", isError);
  elements.toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => elements.toast.classList.remove("show"), 3800);
}

function setGate(element, status) {
  element.textContent = status || "—";
  element.classList.toggle("closed", status === "CLOSED");
}

function timeLabel(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
  })[character]);
}

function activateView(viewId) {
  const adminActive = viewId === "admin-view";
  $("#admin-view").classList.toggle("hidden", !adminActive);
  $("#portal-view").classList.toggle("hidden", adminActive);
  $("#admin-tab").classList.toggle("active", adminActive);
  $("#driver-tab").classList.toggle("active", !adminActive);
  $("#admin-tab").setAttribute("aria-selected", String(adminActive));
  $("#driver-tab").setAttribute("aria-selected", String(!adminActive));
  if (occupancyChart) occupancyChart.resize();
  if (vehicleChart) vehicleChart.resize();
}

function renderSlots(slots) {
  const occupied = slots.filter((slot) => slot.status === "occupied").length;
  const reserved = slots.filter((slot) => slot.status === "reserved").length;
  const available = slots.length - occupied - reserved;
  elements.slots.innerHTML = slots.map((slot) => `
    <div class="slot-card ${escapeHtml(slot.status)}" title="${escapeHtml(slot.status)}">
      <strong>${escapeHtml(slot.slot_id)}</strong><span>${escapeHtml(slot.status)}</span>
    </div>`).join("");
  elements.slotSummary.textContent = `${occupied} occupied · ${reserved} reserved · ${available} available`;

  elements.portalSlots.innerHTML = slots.map((slot) => {
    const status = slot.status || (slot.occupied ? "occupied" : "available");
    const label = status.charAt(0).toUpperCase() + status.slice(1);
    return `<button type="button" class="slot-card ${escapeHtml(status)}" data-slot-id="${escapeHtml(slot.slot_id)}" ${status !== "available" ? "disabled" : ""} aria-label="Slot ${escapeHtml(slot.slot_id)}: ${escapeHtml(label)}">
      <strong>${escapeHtml(slot.slot_id)}</strong><span>${escapeHtml(label)}</span>
    </button>`;
  }).join("");
  elements.portalSlotSummary.textContent = `${available} available · ${occupied} occupied · ${reserved} reserved`;
}

function renderDetections(detections, records) {
  elements.detectionCount.textContent = detections.length;
  const visible = detections.length ? detections : records.slice(0, 5);
  elements.detections.innerHTML = visible.length ? visible.slice(0, 8).map((item) => `
    <div class="detection-row">
      <span class="vehicle-icon">▰</span>
      <div class="detection-info"><strong>${escapeHtml(item.class)}</strong>
        <small>${item.detected_at ? timeLabel(item.detected_at) : "Detected in current frame"}</small></div>
      <span class="confidence">${Math.round(Number(item.confidence) * 100)}%</span>
    </div>`).join("") : '<div class="empty-state">No vehicles in the current frame.<br>Detections will appear when vehicles enter the camera view.</div>';
}

function renderRecords(element, records, type) {
  element.innerHTML = records.length ? records.map((record) => {
    const title = record.slot_id
      ? `${type === "entry" ? "Vehicle entered" : "Slot available"} · ${escapeHtml(record.slot_id)}`
      : escapeHtml(record.message || record.event_type || "System event");
    const detail = record.vehicle_class ? escapeHtml(record.vehicle_class) : escapeHtml(record.event_type || "");
    return `<div class="record-row"><strong>${title}</strong>${detail ? ` · ${detail}` : ""}<small>${timeLabel(record.occurred_at)}</small></div>`;
  }).join("") : '<div class="record-empty">No records yet</div>';
}

function renderBookings(bookings) {
  $("#booking-count").textContent = bookings.length;
  $("#booking-list").innerHTML = bookings.length ? bookings.map((booking) => `
    <div class="booking-row">
      <div class="booking-row-top"><strong>Slot ${escapeHtml(booking.slot_id)}</strong><span class="booking-vehicle">${escapeHtml(booking.vehicle_number)}</span></div>
      <small>${escapeHtml(booking.driver_name)} · ${escapeHtml(booking.vehicle_type)}<br>${timeLabel(booking.entry_time)}</small>
      <button class="button button-secondary" type="button" data-checkout="${escapeHtml(booking.booking_id)}">Checkout &amp; Billing</button>
    </div>`).join("") : '<div class="record-empty">No active bookings. Choose an available slot to get started.</div>';
}

function updateControls(video) {
  const active = video.state === "running" || video.state === "paused";
  $("#start-button").disabled = active;
  $("#sample-button").disabled = active || !defaultVideo;
  $("#pause-button").disabled = !active;
  $("#pause-button span").textContent = video.state === "paused" ? "Resume" : "Pause";
  $("#stop-button").disabled = !active;
  elements.videoState.textContent = String(video.state || "stopped").toUpperCase();
  elements.videoBadge.classList.toggle("running", video.state === "running");
  elements.source.textContent = video.source || "No video selected";
  elements.frames.textContent = `${video.frame_number || 0} frames processed`;
  elements.error.textContent = video.error || "";
  elements.error.classList.toggle("hidden", !video.error);
}

function updateCharts(data) {
  $("#chart-available").textContent = data.available_spaces;
  $("#chart-occupied").textContent = data.occupied_spaces;
  $("#chart-reserved").textContent = data.reserved_spaces;
  const breakdown = data.vehicle_breakdown || {};
  const vehicleValues = ["car", "motorcycle", "bus", "truck"].map((kind) => breakdown[kind] || 0);
  if (typeof Chart === "undefined") return;
  if (!occupancyChart) {
    occupancyChart = new Chart($("#occupancy-chart"), {
      type: "doughnut",
      data: {
        labels: ["Available", "Occupied", "Reserved"],
        datasets: [{
          data: [data.available_spaces, data.occupied_spaces, data.reserved_spaces],
          backgroundColor: ["#39cb8b", "#ff6d79", "#f0b84d"],
          borderColor: "#111b2c",
          borderWidth: 4,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "72%",
        plugins: {
          legend: { display: false },
          tooltip: { backgroundColor: "#0b1220", titleColor: "#e8edf5", bodyColor: "#b9c5d4" },
        },
      },
    });
    vehicleChart = new Chart($("#vehicle-chart"), {
      type: "bar",
      data: {
        labels: ["Cars", "Motorcycles", "Buses", "Trucks"],
        datasets: [{
          data: vehicleValues,
          backgroundColor: ["#5c9dff", "#ad8bff", "#39cb8b", "#f0b84d"],
          borderRadius: 5,
          barThickness: 15,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { beginAtZero: true, ticks: { color: "#8797ad", precision: 0 }, grid: { color: "#25334a" } },
          y: { ticks: { color: "#b4c0d0" }, grid: { display: false } },
        },
      },
    });
  } else {
    occupancyChart.data.datasets[0].data = [
      data.available_spaces, data.occupied_spaces, data.reserved_spaces,
    ];
    occupancyChart.update("none");
    vehicleChart.data.datasets[0].data = vehicleValues;
    vehicleChart.update("none");
  }
}

function renderPass(booking, checkedOut = false) {
  elements.pass.classList.remove("hidden");
  $("#pass-title").textContent = checkedOut ? "Checkout complete" : "Booking confirmed";
  $("#pass-status").textContent = checkedOut ? "CHECKED OUT" : "ACTIVE";
  $("#pass-status").classList.toggle("checked-out", checkedOut);
  $("#pass-booking-id").textContent = booking.booking_id;
  $("#pass-slot").textContent = booking.slot_id;
  $("#pass-entry").textContent = timeLabel(booking.entry_time);
  $("#pass-vehicle").textContent = `${booking.vehicle_number} · ${booking.vehicle_type}`;
  $("#pass-fee-wrap").classList.toggle("hidden", !checkedOut);
  $("#pass-fee").textContent = `Rs ${booking.amount} · ${booking.hours} hr${booking.hours === 1 ? "" : "s"}`;
  drawPassCode(booking.booking_id);
}

function drawPassCode(value) {
  const canvas = $("#pass-code");
  const context = canvas.getContext("2d");
  if (!context) return;
  const size = 21;
  const cell = canvas.width / size;
  let seed = Array.from(value).reduce((total, character) => total + character.charCodeAt(0), 0);
  context.fillStyle = "#f4f6f7";
  context.fillRect(0, 0, canvas.width, canvas.height);
  const finder = (x, y, left, top) => {
    const dx = x - left;
    const dy = y - top;
    if (dx < 0 || dy < 0 || dx > 6 || dy > 6) return null;
    return dx === 0 || dx === 6 || dy === 0 || dy === 6
      || (dx >= 2 && dx <= 4 && dy >= 2 && dy <= 4);
  };
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      seed = (seed * 9301 + 49297) % 233280;
      const finderValue = finder(x, y, 0, 0) ?? finder(x, y, 14, 0) ?? finder(x, y, 0, 14);
      if (finderValue === true || (finderValue === null && seed % 3 !== 0)) {
        context.fillStyle = "#172337";
        context.fillRect(Math.floor(x * cell), Math.floor(y * cell), Math.ceil(cell), Math.ceil(cell));
      }
    }
  }
}

async function refreshDashboard() {
  try {
    const data = await api("/api/dashboard");
    defaultVideo = data.default_video;
    elements.total.textContent = data.total_spaces;
    elements.available.textContent = data.available_spaces;
    elements.occupied.textContent = data.occupied_spaces;
    elements.percent.textContent = `${data.occupancy_percent}%`;
    elements.capacityFraction.textContent = `${data.occupied_spaces + data.reserved_spaces} / ${data.total_spaces}`;
    elements.capacityBar.style.width = `${Math.min(data.occupancy_percent, 100)}%`;
    elements.capacityLabel.textContent = data.is_full ? "Full" : "Available";
    elements.capacityAlert.classList.toggle("hidden", !data.gates.capacity_alert);
    setGate(elements.entryGate, data.gates.entry_gate);
    setGate(elements.exitGate, data.gates.exit_gate);
    updateControls(data.video);
    renderSlots(data.slots);
    renderBookings(data.active_bookings);
    updateCharts(data);
    renderDetections(data.detections, []);
    renderRecords(elements.entries, data.recent_entries, "entry");
    renderRecords(elements.exits, data.recent_exits, "exit");
    renderRecords(elements.activity, data.recent_activity, "activity");
  } catch (error) {
    showToast(`Dashboard update failed: ${error.message}`, true);
  }
}

async function startVideo(filename) {
  await api("/api/video/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(filename ? { filename } : {}),
  });
  uploadedFilename = null;
  showToast("Processing started. The first YOLO run may take longer while the model loads.");
  await refreshDashboard();
}

$("#video-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  const body = new FormData();
  body.append("video", file);
  try {
    const result = await api("/api/video/upload", { method: "POST", body });
    uploadedFilename = result.filename;
    showToast("Video uploaded and validated. Start processing when ready.");
    await refreshDashboard();
  } catch (error) {
    showToast(error.message, true);
  } finally {
    event.target.value = "";
  }
});

$("#sample-button").addEventListener("click", async () => {
  if (!defaultVideo) {
    showToast("No MP4 sample video was found in the videos folder.", true);
    return;
  }
  try {
    await startVideo(defaultVideo);
  } catch (error) {
    showToast(error.message, true);
  }
});

$("#start-button").addEventListener("click", async () => {
  try {
    await startVideo(uploadedFilename);
  } catch (error) {
    showToast(error.message, true);
  }
});

$("#pause-button").addEventListener("click", async () => {
  const state = elements.videoState.textContent.toLowerCase();
  try {
    await api(`/api/video/control/${state === "paused" ? "resume" : "pause"}`, { method: "POST" });
    await refreshDashboard();
  } catch (error) {
    showToast(error.message, true);
  }
});

$("#stop-button").addEventListener("click", async () => {
  try {
    await api("/api/video/control/stop", { method: "POST" });
    showToast("Stop requested.");
    await refreshDashboard();
  } catch (error) {
    showToast(error.message, true);
  }
});

document.querySelectorAll(".workspace-tab").forEach((tab) => {
  tab.addEventListener("click", () => activateView(tab.dataset.view));
});
document.querySelectorAll(".nav-link").forEach((link) => {
  link.addEventListener("click", () => activateView("admin-view"));
});

elements.portalSlots.addEventListener("click", (event) => {
  const slot = event.target.closest("button[data-slot-id]");
  if (!slot || slot.disabled) return;
  elements.bookingForm.reset();
  $("#booking-slot-id").value = slot.dataset.slotId;
  $("#booking-slot-label").textContent = slot.dataset.slotId;
  elements.dialog.showModal();
});

$("#dialog-close").addEventListener("click", () => elements.dialog.close());
$("#dialog-cancel").addEventListener("click", () => elements.dialog.close());
elements.dialog.addEventListener("click", (event) => {
  if (event.target === elements.dialog) elements.dialog.close();
});

elements.bookingForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitButton = elements.bookingForm.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  try {
    const booking = Object.fromEntries(new FormData(elements.bookingForm));
    const result = await api("/api/bookings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(booking),
    });
    elements.dialog.close();
    renderPass(result.booking);
    showToast(`Slot ${result.booking.slot_id} reserved. Your digital pass is ready.`);
    await refreshDashboard();
  } catch (error) {
    showToast(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

$("#booking-list").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-checkout]");
  if (!button) return;
  button.disabled = true;
  try {
    const result = await api(`/api/bookings/${encodeURIComponent(button.dataset.checkout)}/checkout`, {
      method: "POST",
    });
    renderPass(result.booking, true);
    showToast(`Checkout complete. Parking fee: Rs ${result.booking.amount}.`);
    await refreshDashboard();
  } catch (error) {
    showToast(error.message, true);
    button.disabled = false;
  }
});

function updateCameraClock() {
  $("#camera-clock").textContent = new Intl.DateTimeFormat([], {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  }).format(new Date());
}

updateCameraClock();
setInterval(updateCameraClock, 1000);
refreshDashboard();
setInterval(refreshDashboard, 2000);
