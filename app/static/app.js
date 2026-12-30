const state = {
  meta: null,
  jobs: [],
  selectedJobId: null,
  selectedMediaMode: "video",
  pollHandle: null,
};

const qs = (sel) => document.querySelector(sel);
const qsa = (sel) => Array.from(document.querySelectorAll(sel));

function showToast(msg) {
  const el = qs("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 3400);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return res.json();
}

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function populateSelectOptions(meta) {
  const nicheEntries = Object.entries(meta.niches || {});
  ["#select-niche", "#radar-niche", "#cfg-niche"].forEach((sel) => {
    const el = qs(sel);
    el.innerHTML = nicheEntries
      .map(([id, item]) => `<option value="${escapeHtml(id)}">${escapeHtml(item.name)}</option>`)
      .join("");
  });

  const voices = meta.voices || [];
  ["#select-voice", "#cfg-voice"].forEach((sel) => {
    const el = qs(sel);
    el.innerHTML = voices
      .map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.label)}</option>`)
      .join("");
  });
}

function applyMetaToUI(meta) {
  state.meta = meta;
  const s = meta.settings || {};

  qs("#channel-heading").textContent = s.channel_name || "ShortsFlow Studio";
  qs("#select-niche").value = s.niche || "tech_ai";
  qs("#radar-niche").value = s.niche || "tech_ai";
  qs("#select-voice").value = s.voice || "en-US-AndrewNeural";
  qs("#select-privacy").value = s.privacy || "scheduled";
  qs("#check-auto-upload").checked = s.auto_upload !== "false";

  qs("#cfg-channel-name").value = s.channel_name || "ShortsFlow Studio";
  qs("#cfg-niche").value = s.niche || "tech_ai";
  qs("#cfg-voice").value = s.voice || "en-US-AndrewNeural";
  qs("#cfg-privacy").value = s.privacy || "scheduled";
  qs("#cfg-caption-style").value = s.caption_style || "bold_pop";
  qs("#cfg-duration").value = s.target_duration_sec || "42";
  qs("#toggle-schedule").checked = s.schedule_enabled === "true";
  qs("#cfg-auto-upload").checked = s.auto_upload !== "false";
  qs("#input-cron").value = s.schedule_cron || "0 13,21 * * *";
  qs("#input-timezone").value = s.schedule_timezone || "UTC";
  qs("#cfg-notes").value = s.custom_prompt_notes || "";

  // YouTube Status Badge
  const ytBadge = qs("#badge-youtube");
  const ytText = qs("#badge-youtube-text");
  if (meta.youtube_channel?.connected) {
    ytBadge.className = "status-chip chip-ok";
    ytText.textContent = `YouTube: ${meta.youtube_channel.title}`;
  } else {
    ytBadge.className = "status-chip chip-warn";
    ytText.textContent = "YouTube: Local Queue Mode";
  }

  // Scheduler Status Badge
  const schBadge = qs("#badge-scheduler");
  const schText = qs("#badge-scheduler-text");
  if (meta.scheduler?.enabled) {
    schBadge.className = "status-chip chip-ok";
    schText.textContent = `Autopilot: ${meta.scheduler.cron}`;
  } else {
    schBadge.className = "status-chip chip-muted";
    schText.textContent = "Scheduler Paused";
  }

  // Next Run Metric
  const nextEl = qs("#stat-next-run");
  if (meta.scheduler?.enabled && meta.scheduler?.next_run_time) {
    const dt = new Date(meta.scheduler.next_run_time);
    nextEl.textContent = dt.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  } else {
    nextEl.textContent = meta.scheduler?.enabled ? meta.scheduler.cron : "Manual only";
  }

  renderIntegrations(meta);
}

function renderIntegrations(meta) {
  const integ = meta.integrations || {};
  const yt = meta.youtube_channel || {};
  const rows = [
    {
      name: "FFmpeg 9:16 Video Renderer",
      ok: integ.ffmpeg_ready,
      detail: integ.ffmpeg_ready ? "Installed (1080x1920 + ASS captions)" : "Missing FFmpeg",
    },
    {
      name: "Edge-TTS Neural Voiceover",
      ok: integ.edge_tts_ready,
      detail: "Free Microsoft Neural Voices + Word Timestamps",
    },
    {
      name: "Script & SEO Intelligence",
      ok: true,
      detail: integ.llm_provider || "smart_template",
    },
    {
      name: "Stock Visuals (Pexels / Pixabay)",
      ok: integ.has_pexels_key || integ.has_pixabay_key,
      detail:
        integ.has_pexels_key || integ.has_pixabay_key
          ? "Stock Video API Connected"
          : "Using Built-in Editorial Motion Graphics (Optional API key)",
    },
    {
      name: "YouTube Data API v3 OAuth2",
      ok: yt.connected,
      detail: yt.connected
        ? `Connected to ${yt.title} (${yt.subscribers || "0"} subs)`
        : "Not connected yet — renders saved ready in queue",
    },
  ];

  qs("#integrations-list").innerHTML = rows
    .map(
      (r) => `
      <div class="integration-row">
        <div>
          <strong>${escapeHtml(r.name)}</strong>
          <div class="panel-sub">${escapeHtml(r.detail)}</div>
        </div>
        <span class="pill ${r.ok ? "pill-uploaded" : "pill-running"}">${r.ok ? "READY" : "OPTIONAL / SETUP"}</span>
      </div>`
    )
    .join("");
}

function renderStats(stats) {
  if (!stats) return;
  qs("#stat-total").textContent = stats.total_jobs ?? 0;
  qs("#stat-completed").textContent = stats.completed_jobs ?? 0;
  qs("#stat-uploaded").textContent = stats.uploaded_videos ?? 0;
  qs("#stat-active").textContent = stats.active_jobs ?? 0;
}

function pillClass(status) {
  if (status === "uploaded") return "pill-uploaded";
  if (status === "completed") return "pill-completed";
  if (status === "failed") return "pill-failed";
  return "pill-running";
}

function renderJobsList(jobs) {
  const listEl = qs("#jobs-list");
  if (!jobs.length) {
    listEl.innerHTML = `<div class="empty-state">No Shorts generated yet. Click "Generate New Short" to launch your first automated pipeline run.</div>`;
    return;
  }

  listEl.innerHTML = jobs
    .map((j) => {
      const selected = j.id === state.selectedJobId ? "selected" : "";
      const thumbHtml = j.cover_path
        ? `<img class="job-thumb" src="/api/jobs/${encodeURIComponent(j.id)}/cover" alt="" />`
        : `<div class="job-thumb">9:16</div>`;
      const durText = j.duration_sec ? `${j.duration_sec}s` : `${j.progress}%`;
      return `
        <div class="job-card ${selected}" data-job-id="${escapeHtml(j.id)}">
          ${thumbHtml}
          <div class="job-info">
            <div class="job-title">${escapeHtml(j.title || j.topic || "Discovering trending topic...")}</div>
            <div class="job-meta-row">
              <span class="pill ${pillClass(j.status)}">${escapeHtml(j.status)}</span>
              <span>${escapeHtml(j.niche)}</span>
              <span>•</span>
              <span>${escapeHtml(durText)}</span>
            </div>
          </div>
        </div>`;
    })
    .join("");

  qsa(".job-card").forEach((card) => {
    card.addEventListener("click", () => {
      selectJob(card.dataset.jobId);
    });
  });

  // Update live pipeline banner
  const active = jobs.find((j) => j.status === "queued" || j.status === "running");
  const banner = qs("#live-banner");
  if (active) {
    banner.classList.remove("hidden");
    qs("#live-job-title").textContent = active.title || active.topic || active.id;
    qs("#live-job-percent").textContent = `${active.progress || 0}%`;
    qs("#live-progress-fill").style.width = `${active.progress || 5}%`;
    qs("#live-stage-text").textContent = `Current stage: ${active.stage}`;
  } else {
    banner.classList.add("hidden");
  }
}

async function selectJob(jobId) {
  state.selectedJobId = jobId;
  renderJobsList(state.jobs);

  const data = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
  const job = data.job;
  const logs = data.logs || [];

  qs("#inspector-empty").classList.add("hidden");
  qs("#inspector-body").classList.remove("hidden");

  // Header actions
  const actionsEl = qs("#inspector-actions");
  const actionButtons = [];
  if (job.video_path && job.status !== "uploaded") {
    actionButtons.push(`<button id="btn-upload-job" class="btn-secondary" type="button">Upload to YouTube</button>`);
  }
  if (job.youtube_url) {
    actionButtons.push(`<a class="btn-ghost" href="${escapeHtml(job.youtube_url)}" target="_blank" rel="noopener">Open on YouTube ↗</a>`);
  }
  if (job.captions_path) {
    actionButtons.push(`<a class="btn-ghost" href="/api/jobs/${encodeURIComponent(job.id)}/captions" download>Download .SRT</a>`);
  }
  actionButtons.push(`<button id="btn-delete-job" class="btn-danger" type="button">Delete</button>`);
  actionsEl.innerHTML = actionButtons.join("");

  if (qs("#btn-upload-job")) {
    qs("#btn-upload-job").addEventListener("click", async () => {
      try {
        const privacy = qs("#select-privacy").value;
        const res = await api(`/api/jobs/${encodeURIComponent(job.id)}/upload`, {
          method: "POST",
          body: JSON.stringify({ privacy }),
        });
        showToast(res.job.youtube_url ? "Uploaded to YouTube!" : "YouTube OAuth not configured yet — check Setup tab.");
        await refreshJobs();
        await selectJob(job.id);
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  qs("#btn-delete-job").addEventListener("click", async () => {
    await api(`/api/jobs/${encodeURIComponent(job.id)}`, { method: "DELETE" });
    state.selectedJobId = null;
    qs("#inspector-body").classList.add("hidden");
    qs("#inspector-empty").classList.remove("hidden");
    showToast("Short deleted.");
    await refreshJobs();
  });

  // Details
  qs("#detail-title").textContent = job.title || job.topic || job.id;
  qs("#detail-description").textContent = job.description || job.error_message || "Generating metadata...";

  const badges = [
    `Status: ${job.status}`,
    `Voice: ${job.voice}`,
    `Privacy: ${job.privacy}`,
    job.duration_sec ? `Length: ${job.duration_sec}s` : null,
    job.topic_source ? `Source: ${job.topic_source}` : null,
    job.scheduled_publish_at ? `Publish At: ${job.scheduled_publish_at}` : null,
  ].filter(Boolean);

  qs("#detail-badges").innerHTML = badges
    .map((b) => `<span class="tag-chip">${escapeHtml(b)}</span>`)
    .join("");

  qs("#detail-tags").innerHTML = (job.tags || [])
    .map((t) => `<span class="tag-chip">#${escapeHtml(t)}</span>`)
    .join("");

  // Scene Breakdown
  const scenes = job.script?.scenes || [];
  qs("#subtab-scenes").innerHTML = scenes.length
    ? scenes
        .map(
          (sc) => `
        <div class="scene-row">
          <div class="scene-head">
            <span>SCENE ${sc.scene_number} • ${escapeHtml(sc.visual_caption || "")}</span>
            <span>B-Roll: "${escapeHtml(sc.visual_query)}"</span>
          </div>
          <div>${escapeHtml(sc.narration)}</div>
        </div>`
        )
        .join("")
    : `<div class="empty-state">Script scenes not available yet.</div>`;

  // Logs
  qs("#subtab-logs").innerHTML = logs.length
    ? logs
        .map(
          (l) => `
        <div class="log-row">
          <span>${escapeHtml(l.stage)}</span>
          <span>${escapeHtml(l.message)}</span>
        </div>`
        )
        .join("")
    : `<div class="empty-state">No logs recorded yet.</div>`;

  updateMediaPreview(job);
}

function updateMediaPreview(job) {
  const videoEl = qs("#preview-video");
  const imgEl = qs("#preview-image");
  const placeEl = qs("#preview-placeholder");
  const frameEl = qs(".viewport-frame");

  frameEl.classList.toggle("landscape", state.selectedMediaMode === "thumbnail");
  videoEl.classList.add("hidden");
  imgEl.classList.add("hidden");
  placeEl.classList.add("hidden");

  if (state.selectedMediaMode === "video") {
    if (job.video_path) {
      const targetSrc = `/api/jobs/${encodeURIComponent(job.id)}/video?t=${encodeURIComponent(job.updated_at)}`;
      if (videoEl.getAttribute("src") !== targetSrc) {
        videoEl.setAttribute("src", targetSrc);
      }
      videoEl.classList.remove("hidden");
    } else {
      placeEl.textContent = job.status === "failed" ? "Render failed — check Pipeline Logs." : "Rendering 9:16 MP4...";
      placeEl.classList.remove("hidden");
    }
  } else if (state.selectedMediaMode === "thumbnail") {
    if (job.thumbnail_path) {
      imgEl.src = `/api/jobs/${encodeURIComponent(job.id)}/thumbnail?t=${encodeURIComponent(job.updated_at)}`;
      imgEl.classList.remove("hidden");
    } else {
      placeEl.textContent = "Thumbnail not generated yet.";
      placeEl.classList.remove("hidden");
    }
  } else {
    if (job.cover_path) {
      imgEl.src = `/api/jobs/${encodeURIComponent(job.id)}/cover?t=${encodeURIComponent(job.updated_at)}`;
      imgEl.classList.remove("hidden");
    } else {
      placeEl.textContent = "Shorts cover not generated yet.";
      placeEl.classList.remove("hidden");
    }
  }
}

async function refreshJobs() {
  const data = await api("/api/jobs");
  state.jobs = data.jobs || [];
  renderStats(data.stats);
  renderJobsList(state.jobs);

  if (!state.selectedJobId && state.jobs.length > 0) {
    await selectJob(state.jobs[0].id);
  } else if (state.selectedJobId) {
    const active = state.jobs.find((j) => j.id === state.selectedJobId);
    if (active && (active.status === "running" || active.status === "queued")) {
      await selectJob(active.id);
    }
  }

  const anyRunning = state.jobs.some((j) => j.status === "running" || j.status === "queued");
  if (anyRunning && !state.pollHandle) {
    state.pollHandle = setInterval(async () => {
      await refreshJobs();
      if (state.selectedJobId) {
        await selectJob(state.selectedJobId);
      }
      if (!state.jobs.some((j) => j.status === "running" || j.status === "queued")) {
        clearInterval(state.pollHandle);
        state.pollHandle = null;
        showToast("Short generation pipeline finished!");
      }
    }, 2000);
  }
}

async function triggerRun(customTopicOverride = null) {
  const btn = qs("#btn-run-short");
  btn.disabled = true;
  try {
    const payload = {
      niche: qs("#select-niche").value,
      voice: qs("#select-voice").value,
      privacy: qs("#select-privacy").value,
      custom_topic: customTopicOverride ?? (qs("#input-custom-topic").value.trim() || null),
      auto_upload: qs("#check-auto-upload").checked,
    };
    const res = await api("/api/jobs/run", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    qs("#input-custom-topic").value = "";
    state.selectedJobId = res.job.id;
    showToast("Pipeline started! Generating script, voiceover, and 9:16 video...");
    await refreshJobs();
    await selectJob(res.job.id);
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
  }
}

async function discoverTopics() {
  const btn = qs("#btn-discover-topics");
  btn.disabled = true;
  btn.textContent = "Scanning...";
  try {
    const niche = qs("#radar-niche").value;
    const res = await api("/api/topics/discover", {
      method: "POST",
      body: JSON.stringify({ niche, limit: 8 }),
    });
    const topics = res.topics || [];
    qs("#topics-grid").innerHTML = topics
      .map(
        (t) => `
        <article class="topic-card">
          <div>
            <span class="meta-label">${escapeHtml(t.source)} • Score ${t.score}</span>
            <h3>${escapeHtml(t.title)}</h3>
          </div>
          <p>${escapeHtml(t.summary)}</p>
          <div class="topic-foot">
            <button class="btn-primary topic-use-btn" data-topic="${escapeHtml(t.title)}" type="button">Generate Short</button>
          </div>
        </article>`
      )
      .join("");

    qsa(".topic-use-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        switchTab("queue");
        qs("#select-niche").value = qs("#radar-niche").value;
        await triggerRun(b.dataset.topic);
      });
    });
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Scan Live Trends";
  }
}

function switchTab(tabId) {
  qsa(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
  qsa(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabId}`));
}

function bindEvents() {
  qsa(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  qsa(".switch-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedMediaMode = btn.dataset.media;
      qsa(".switch-btn").forEach((b) => b.classList.toggle("active", b === btn));
      const job = state.jobs.find((j) => j.id === state.selectedJobId);
      if (job) updateMediaPreview(job);
    });
  });

  qsa(".subtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.subtab;
      qsa(".subtab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      qsa(".subtab-content").forEach((c) => c.classList.toggle("active", c.id === `subtab-${target}`));
    });
  });

  qs("#btn-run-short").addEventListener("click", () => triggerRun());
  qs("#btn-refresh-jobs").addEventListener("click", refreshJobs);
  qs("#btn-discover-topics").addEventListener("click", discoverTopics);

  qsa(".cron-preset").forEach((btn) => {
    btn.addEventListener("click", () => {
      qs("#input-cron").value = btn.dataset.cron;
    });
  });

  qs("#settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msgEl = qs("#settings-feedback");
    msgEl.classList.add("hidden");
    try {
      const payload = {
        channel_name: qs("#cfg-channel-name").value.trim(),
        niche: qs("#cfg-niche").value,
        voice: qs("#cfg-voice").value,
        privacy: qs("#cfg-privacy").value,
        caption_style: qs("#cfg-caption-style").value,
        target_duration_sec: Number(qs("#cfg-duration").value || 42),
        schedule_enabled: qs("#toggle-schedule").checked,
        auto_upload: qs("#cfg-auto-upload").checked,
        schedule_cron: qs("#input-cron").value.trim(),
        schedule_timezone: qs("#input-timezone").value.trim() || "UTC",
        custom_prompt_notes: qs("#cfg-notes").value.trim(),
      };
      await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
      const meta = await api("/api/meta");
      applyMetaToUI(meta);
      msgEl.textContent = "Configuration saved and scheduler synced.";
      msgEl.classList.remove("hidden");
      showToast("Autopilot settings saved!");
    } catch (err) {
      showToast(err.message);
    }
  });
}

async function init() {
  bindEvents();
  const meta = await api("/api/meta");
  populateSelectOptions(meta);
  applyMetaToUI(meta);
  await refreshJobs();
}

init().catch((err) => {
  console.error(err);
  showToast("Failed to load studio metadata");
});
