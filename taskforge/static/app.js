const state = { jobs: [], refreshTimer: null };
const $ = (selector) => document.querySelector(selector);

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const message = typeof body?.detail === "string" ? body.detail : "The request could not be completed.";
    throw new Error(message);
  }
  return body;
}

function escapeHtml(value) {
  const replacements = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "").replace(/[&<>"']/g, (character) => replacements[character]);
}

function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat(undefined, {
    month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  }).format(new Date(value));
}

function jobName(job) {
  if (job.task_type === "echo") return job.payload?.message || "Echo message";
  if (job.task_type === "add") return `Add ${job.payload?.numbers?.length || 0} numbers`;
  if (job.task_type === "sleep") return `Wait ${job.payload?.seconds ?? 0} seconds`;
  return job.task_type;
}

function showToast(message, isError = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.classList.add("show");
  clearTimeout(state.refreshTimer);
  state.refreshTimer = setTimeout(() => toast.classList.remove("show"), 3000);
}

function renderJobs() {
  const query = $("#job-search").value.trim().toLowerCase();
  const selectedStatus = $("#status-filter").value;
  const matches = state.jobs.filter((job) => {
    const statusMatches = !selectedStatus || job.status === selectedStatus;
    const text = `${job.id} ${job.task_type} ${jobName(job)}`.toLowerCase();
    return statusMatches && (!query || text.includes(query));
  });

  $("#nav-job-count").textContent = state.jobs.length;
  $("#jobs-caption").textContent = `${matches.length} shown · ${state.jobs.length} recent jobs`;
  if (!matches.length) {
    const message = state.jobs.length ? "No jobs match these filters." : "No jobs yet.";
    $("#jobs-body").innerHTML = `<tr><td colspan="6" class="empty-state">${message}</td></tr>`;
    return;
  }

  $("#jobs-body").innerHTML = matches.map((job) => {
    const canCancel = ["queued", "dispatched"].includes(job.status);
    return `<tr>
      <td><div class="job-main"><span class="job-label"><strong>${escapeHtml(jobName(job))}</strong><span>${escapeHtml(job.id)} · ${escapeHtml(job.task_type)}</span></span></div></td>
      <td><span class="job-status">${escapeHtml(job.status)}</span></td>
      <td><span class="priority-value">${job.priority}</span></td>
      <td><span class="attempt-count">${job.attempts} / ${job.max_attempts}</span></td>
      <td>${escapeHtml(formatDate(job.created_at))}</td>
      <td><div class="row-actions"><button class="mini-action" data-job-details="${escapeHtml(job.id)}">View</button>${canCancel ? `<button class="mini-action cancel" data-job-cancel="${escapeHtml(job.id)}">Cancel</button>` : ""}</div></td>
    </tr>`;
  }).join("");
}

function renderCounts(data) {
  const counts = data.jobs_by_status || {};
  $("#metric-queued").textContent = (counts.queued || 0) + (counts.dispatched || 0);
  $("#metric-running").textContent = counts.running || 0;
  $("#metric-completed").textContent = counts.succeeded || 0;
  $("#metric-failed").textContent = counts.failed || 0;
}

function renderWorkers(data) {
  const workers = data.workers || [];
  if (!workers.length) {
    $("#worker-list").innerHTML = '<tr><td colspan="2" class="worker-empty">No worker heartbeat yet.</td></tr>';
    return;
  }
  $("#worker-list").innerHTML = workers.map((worker) => `
    <tr><td class="worker-id" title="${escapeHtml(worker.worker_id)}">${escapeHtml(worker.worker_id)}</td>
    <td class="worker-time">${escapeHtml(formatDate(worker.last_seen_at))}</td></tr>
  `).join("");
}

async function refreshDashboard() {
  try {
    const [jobs, counts, workers] = await Promise.all([
      api("/jobs?limit=100"), api("/analytics"), api("/workers"),
    ]);
    state.jobs = jobs.items || [];
    renderJobs();
    renderCounts(counts);
    renderWorkers(workers);
    $("#last-updated").textContent = `Updated ${new Intl.DateTimeFormat(undefined, {
      hour: "numeric", minute: "2-digit",
    }).format(new Date())}`;
  } catch (error) {
    showToast(error.message || "Could not load dashboard data.", true);
  }
}

function updatePayloadFields() {
  const examples = {
    echo: '<label class="field-label" for="echo-message">Message</label><input class="field-control" id="echo-message" value="Hello from TaskForge" />',
    add: '<label class="field-label" for="add-numbers">Numbers <span class="optional">Comma separated</span></label><input class="field-control" id="add-numbers" value="4, 8, 15" />',
    sleep: '<label class="field-label" for="sleep-seconds">Wait time <span class="optional">0 to 300 seconds</span></label><input class="field-control" id="sleep-seconds" type="number" min="0" max="300" step="0.1" value="3" />',
  };
  $("#payload-fields").innerHTML = examples[$("#task-type").value] || "";
}

function selectedRunTime() {
  const value = $("#scheduled-at").value;
  return value ? new Date(value).toISOString() : undefined;
}

async function submitJob(event) {
  event.preventDefault();
  const button = $("#submit-job");
  const errorBox = $("#form-error");
  const taskType = $("#task-type").value;
  errorBox.textContent = "";
  button.disabled = true;
  button.textContent = "Creating…";

  try {
    let payload;
    if (taskType === "echo") payload = { message: $("#echo-message").value };
    if (taskType === "add") {
      const values = $("#add-numbers").value.split(",").map((value) => value.trim()).filter(Boolean);
      const numbers = values.map(Number);
      if (!numbers.length || numbers.some((number) => !Number.isFinite(number))) {
        throw new Error("Enter one or more valid numbers.");
      }
      payload = { numbers };
    }
    if (taskType === "sleep") payload = { seconds: Number($("#sleep-seconds").value) };

    const request = {
      task_type: taskType,
      payload,
      priority: Number($("[name='priority']").value),
      max_attempts: Number($("[name='max_attempts']").value),
      dependencies: $("#dependencies").value.split(",").map((value) => value.trim()).filter(Boolean),
    };
    const runAt = selectedRunTime();
    const key = $("#idempotency-key").value.trim();
    if (runAt) request.scheduled_at = runAt;
    if (key) request.idempotency_key = key;

    await api("/jobs", { method: "POST", body: JSON.stringify(request) });
    $("#job-modal").close();
    $("#job-form").reset();
    updatePayloadFields();
    showToast("Job created.");
    await refreshDashboard();
  } catch (error) {
    errorBox.textContent = error.message || "Could not create this job.";
  } finally {
    button.disabled = false;
    button.textContent = "Create job";
  }
}

async function showJobDetails(id) {
  try {
    const job = await api(`/jobs/${encodeURIComponent(id)}`);
    $("#detail-title").textContent = `${job.task_type} · ${job.id.slice(0, 8)}`;
    const fields = [
      ["Status", job.status], ["Priority", job.priority], ["Attempts", `${job.attempts} / ${job.max_attempts}`],
      ["Created", formatDate(job.created_at)], ["Scheduled", formatDate(job.scheduled_at)],
      ["Started", formatDate(job.started_at)], ["Finished", formatDate(job.finished_at)], ["ID", job.id],
    ];
    $("#job-details").innerHTML = `<div class="details-grid">${fields.map(([label, value]) => `
      <div class="detail-item"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("")}</div>
      <div class="detail-block"><span>Payload</span><pre>${escapeHtml(JSON.stringify(job.payload, null, 2))}</pre></div>
      ${job.result ? `<div class="detail-block"><span>Result</span><pre>${escapeHtml(JSON.stringify(job.result, null, 2))}</pre></div>` : ""}
      ${job.last_error ? `<div class="detail-block"><span>Latest error</span><pre class="detail-error">${escapeHtml(job.last_error)}</pre></div>` : ""}
      ${job.dependencies?.length ? `<div class="detail-block"><span>Prerequisites</span><pre>${escapeHtml(job.dependencies.join("\n"))}</pre></div>` : ""}`;
    $("#details-modal").showModal();
  } catch (error) {
    showToast(error.message || "Could not load job details.", true);
  }
}

async function cancelJob(id) {
  try {
    await api(`/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST" });
    showToast("Job cancelled.");
    await refreshDashboard();
  } catch (error) {
    showToast(error.message || "Could not cancel this job.", true);
  }
}

$("#new-job-button").addEventListener("click", () => $("#job-modal").showModal());
$("#job-form").addEventListener("submit", submitJob);
$("#task-type").addEventListener("change", updatePayloadFields);
$("#status-filter").addEventListener("change", renderJobs);
$("#job-search").addEventListener("input", renderJobs);
$("#refresh-button").addEventListener("click", refreshDashboard);
$("#show-all-button").addEventListener("click", refreshDashboard);

document.addEventListener("click", (event) => {
  const details = event.target.closest("[data-job-details]");
  const cancel = event.target.closest("[data-job-cancel]");
  const close = event.target.closest("[data-close]");
  if (details) showJobDetails(details.dataset.jobDetails);
  if (cancel) cancelJob(cancel.dataset.jobCancel);
  if (close) $(`#${close.dataset.close}`).close();
});

document.querySelectorAll(".modal").forEach((modal) => {
  modal.addEventListener("click", (event) => {
    if (event.target === modal) modal.close();
  });
});

updatePayloadFields();
refreshDashboard();
setInterval(refreshDashboard, 5000);
