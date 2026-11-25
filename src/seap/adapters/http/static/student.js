import {
  apiRequest,
  badgeClassFor,
  clearNode,
  clearSession,
  createEl,
  fetchAudioBlobUrl,
  makeIdempotencyKey,
  requireRole,
} from "./api_client.js";
import { createAudioDock } from "./components/audio_dock.js";
import {
  deriveTimingMode,
  renderTranscriptProse,
  updatePlayheadToken,
} from "./components/transcript_viewer.js";
import {
  displayDate,
  stageLabelForStudent,
  studentStatusLabel,
  timingModeLabel,
} from "./lib/formatters.js";

const MAX_UPLOAD_BYTES = 104857600;
const PIPELINE_STAGES = ["VERIFY", "NORMALIZE", "ASR", "FEATURES", "PROPOSALS"];
const ALLOWED_EXTENSIONS = new Set(["wav", "mp3", "m4a", "ogg", "webm"]);
const MIME_BY_EXTENSION = Object.freeze({
  wav: "audio/wav",
  mp3: "audio/mpeg",
  m4a: "audio/mp4",
  ogg: "audio/ogg",
  webm: "audio/webm",
});
const ALLOWED_UPLOAD_MIMES = new Set([
  "audio/wav",
  "audio/x-wav",
  "audio/mpeg",
  "audio/mp4",
  "audio/ogg",
  "audio/webm",
  "application/octet-stream",
]);

const $ = (id) => document.getElementById(id);

const session = requireRole(["STUDENT", "ADMIN"]);

const state = {
  file: null,
  previewUrl: null,
  isSubmitting: false,
  isRecording: false,
  recorder: null,
  recordingStream: null,
  recordedChunks: [],
  recordingTimerId: null,
  recordingStartedAt: 0,
  selectedId: null,
  activeTimingMode: "NEEDS_MANUAL_ALIGNMENT",
  hasDetailAudio: false,
  pollToken: 0,
  listToken: 0,
  detailToken: 0,
};

const audioDock = $("studentAudio")
  ? createAudioDock({
      audioEl: $("studentAudio"),
      playPauseBtn: $("studentPlayPauseBtn"),
      playheadEl: $("studentPlayhead"),
      scrubRangeEl: $("studentScrubRange"),
      skipBackBtn: $("studentSkipBackBtn"),
      skipForwardBtn: $("studentSkipForwardBtn"),
      speedButtons: Array.from(document.querySelectorAll("[data-student-audio-speed]")),
      durationFallbackEl: $("studentDurationFallback"),
      volumeToggleBtn: $("studentVolumeBtn"),
      fetchAudioBlobUrl,
      onTimeUpdate: (ms) => {
        updatePlayheadToken($("rawTranscriptText"), ms, state.activeTimingMode);
      },
      onError: () => {
        setDetailAudioAlert("Không thể phát tệp âm thanh của bài nộp này.");
      },
    })
  : null;

function message(text, mode = "info") {
  const node = $("submissionMessage");
  if (!node) return;
  const isError = mode === true || mode === "error";
  const isSuccess = mode === "success";
  node.textContent = text;
  if (isError) {
    node.className = "notice error";
    node.setAttribute("role", "alert");
  } else if (isSuccess) {
    node.className = "notice success-message";
    node.setAttribute("role", "status");
  } else {
    node.className = "notice";
    node.setAttribute("role", "status");
  }
}

function setDetailAudioAlert(text = "") {
  const alertEl = $("detailAudioAlert");
  if (!alertEl) return;
  if (!text) {
    alertEl.hidden = true;
    alertEl.textContent = "";
  } else {
    alertEl.textContent = text;
    alertEl.hidden = false;
  }
}

function setAudioControlsEnabled(enabled) {
  const disabled = !enabled;
  for (const id of [
    "studentPlayPauseBtn",
    "studentSkipBackBtn",
    "studentSkipForwardBtn",
    "studentVolumeBtn",
  ]) {
    const btn = $(id);
    if (btn) btn.disabled = disabled;
  }
  for (const btn of document.querySelectorAll("[data-student-audio-speed]")) {
    btn.disabled = disabled;
  }
  if (disabled && $("studentScrubRange")) {
    $("studentScrubRange").disabled = true;
  }
}

function formatTimer(totalSeconds) {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const mins = String(Math.floor(safe / 60)).padStart(2, "0");
  const secs = String(safe % 60).padStart(2, "0");
  return `${mins}:${secs}`;
}

function stopRecordingTimer() {
  if (state.recordingTimerId !== null) {
    clearInterval(state.recordingTimerId);
    state.recordingTimerId = null;
  }
  const timerEl = $("recordingTimer");
  if (timerEl) {
    timerEl.hidden = true;
    timerEl.textContent = "00:00";
  }
}

function startRecordingTimer() {
  stopRecordingTimer();
  state.recordingStartedAt = Date.now();
  const timerEl = $("recordingTimer");
  if (timerEl) {
    timerEl.textContent = "00:00";
    timerEl.hidden = false;
  }
  state.recordingTimerId = window.setInterval(() => {
    const elapsedSec = Math.floor((Date.now() - state.recordingStartedAt) / 1000);
    if (timerEl) {
      timerEl.textContent = formatTimer(elapsedSec);
    }
  }, 500);
}

function revokePreviewAudio() {
  const preview = $("previewAudio");
  const wrap = $("previewAudioWrap");
  if (preview) {
    try {
      preview.pause();
    } catch {
      // Ignore pause errors on uninitialized elements.
    }
    preview.removeAttribute("src");
    preview.load();
    preview.hidden = true;
  }
  if (wrap) {
    wrap.hidden = true;
  }
  if (state.previewUrl) {
    URL.revokeObjectURL(state.previewUrl);
    state.previewUrl = null;
  }
}

function setPreviewAudio(file) {
  revokePreviewAudio();
  if (!file) return;
  const preview = $("previewAudio");
  const wrap = $("previewAudioWrap");
  if (!preview || !wrap) return;
  state.previewUrl = URL.createObjectURL(file);
  preview.src = state.previewUrl;
  preview.hidden = false;
  wrap.hidden = false;
}

function updateSubmitControls() {
  const hasFile = Boolean(state.file);
  const hasConsent = Boolean($("consentCheckbox")?.checked);
  const submitBtn = $("submitAudioBtn");
  const clearBtn = $("clearAudioBtn");
  const recordBtn = $("recordToggleBtn");
  const fileInput = $("audioFileInput");
  const actionHint = $("submitActionHint");

  if (submitBtn) {
    submitBtn.disabled = state.isSubmitting || state.isRecording || !hasFile || !hasConsent;
    submitBtn.setAttribute("aria-busy", String(state.isSubmitting));
  }
  if (clearBtn) {
    clearBtn.disabled = state.isSubmitting || state.isRecording || !hasFile;
  }
  if (recordBtn) {
    recordBtn.disabled = state.isSubmitting;
  }
  if (fileInput) {
    fileInput.disabled = state.isSubmitting || state.isRecording;
  }

  if (actionHint) {
    if (state.isSubmitting) {
      actionHint.textContent = "Đang gửi và xử lý bài nộp…";
    } else if (state.isRecording) {
      actionHint.textContent = "Hãy dừng ghi âm trước khi gửi bài.";
    } else if (!hasFile && !hasConsent) {
      actionHint.textContent = "Cần chọn hoặc ghi âm tệp và tích ô đồng ý ở trên.";
    } else if (!hasFile) {
      actionHint.textContent = "Hãy chọn hoặc ghi âm tệp âm thanh để tiếp tục.";
    } else if (!hasConsent) {
      actionHint.textContent = "Cần tích ô đồng ý xử lý âm thanh để mở nút Gửi bài nộp.";
    } else {
      actionHint.textContent = "Sẵn sàng gửi bài nộp.";
    }
  }
}

function updateFileMeta() {
  const file = state.file;
  const metaEl = $("fileMeta");
  if (metaEl) {
    metaEl.textContent = file
      ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(2)} MB. Tệp nguồn gốc bất biến sẽ được giữ riêng với Bản chuẩn hóa 16kHz Mono PCM WAV.`
      : "Chưa chọn tệp. Tệp nguồn gốc bất biến sẽ được giữ riêng với Bản chuẩn hóa 16kHz Mono PCM WAV.";
  }
  updateSubmitControls();
}

function resolveExtension(file) {
  const name = String(file?.name || "");
  if (name.includes(".")) {
    const ext = name.split(".").pop().trim().toLowerCase();
    if (ALLOWED_EXTENSIONS.has(ext)) return ext;
  }
  const baseMime = String(file?.type || "").split(";")[0].trim().toLowerCase();
  for (const [ext, mime] of Object.entries(MIME_BY_EXTENSION)) {
    if (baseMime === mime) return ext;
  }
  if (baseMime === "audio/x-wav") return "wav";
  return "";
}

function resolveUploadContentType(file, ext) {
  const baseMime = String(file?.type || "").split(";")[0].trim().toLowerCase();
  if (ALLOWED_UPLOAD_MIMES.has(baseMime)) {
    return baseMime;
  }
  return MIME_BY_EXTENSION[ext] || "application/octet-stream";
}

function setFile(file) {
  if (!file) {
    state.file = null;
    if ($("audioFileInput")) {
      $("audioFileInput").value = "";
    }
    revokePreviewAudio();
    updateFileMeta();
    return;
  }
  const ext = resolveExtension(file);
  if (!ext || !ALLOWED_EXTENSIONS.has(ext)) {
    message("Định dạng tệp chưa được hỗ trợ. Hãy chọn WAV, MP3, M4A, OGG hoặc WEBM.", "error");
    return;
  }
  if (!file.size) {
    message("Tệp âm thanh đang trống. Hãy chọn tệp khác.", "error");
    return;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    message("Tệp vượt quá giới hạn tối đa 100 MB.", "error");
    return;
  }
  state.file = file;
  setPreviewAudio(file);
  updateFileMeta();
  message("Đã chọn tệp. Bạn có thể nghe thử và xác nhận đồng ý để tiếp tục.");
}

function unwrap(result, label) {
  if (!result.ok) {
    throw new Error(result.error || label);
  }
  return result.data || {};
}

function responseId(data) {
  return data.submission_id || data.id || data.submission?.id;
}

function getRunId(data) {
  return data.run_id || data.latest_run?.id || data.run?.id;
}

function selectStageRows(stages, targetRevision) {
  const rows = Array.isArray(stages) ? stages : [];
  const filtered =
    targetRevision !== undefined && targetRevision !== null
      ? rows.filter((s) => Number(s.input_revision) === Number(targetRevision))
      : [];
  const pool = filtered.length ? filtered : rows;
  const byStage = new Map();
  for (const row of pool) {
    const key = String(row?.stage_name || "").trim().toUpperCase();
    if (key) {
      byStage.set(key, row);
    }
  }
  return byStage;
}

function renderStageProgress({ stages = [], inputRevision = null, runStatus = "PROCESSING", uploadPhaseText = "" } = {}) {
  const wrap = $("stageProgressWrap");
  const container = $("stageProgress");
  if (!wrap || !container) return;

  wrap.hidden = false;
  clearNode(container);

  const stageMap = selectStageRows(stages, inputRevision);
  const normalizedRunStatus = String(runStatus || "").toUpperCase();

  for (let i = 0; i < PIPELINE_STAGES.length; i++) {
    const stageKey = PIPELINE_STAGES[i];
    const row = stageMap.get(stageKey);
    const rawStatus = String(row?.status || "").toUpperCase();

    let stepClass = "stage-step";
    let statusLabel = "Chờ";

    if (uploadPhaseText && i === 0) {
      stepClass += " is-active";
      statusLabel = uploadPhaseText;
    } else if (rawStatus === "SUCCEEDED" || rawStatus === "SKIPPED") {
      stepClass += " is-done";
      statusLabel = "Hoàn tất";
    } else if (rawStatus === "RUNNING" || rawStatus === "RETRY_WAIT") {
      stepClass += " is-active";
      statusLabel = "Đang xử lý";
    } else if (rawStatus === "FAILED" || rawStatus === "DEAD_LETTERED") {
      stepClass += " is-failed";
      statusLabel = "Chưa đạt";
    } else if (
      normalizedRunStatus &&
      normalizedRunStatus !== "PROCESSING" &&
      normalizedRunStatus !== "FAILED" &&
      normalizedRunStatus !== "UPLOADING"
    ) {
      stepClass += " is-done";
      statusLabel = "Hoàn tất";
    }

    container.append(
      createEl(
        "div",
        {
          className: stepClass,
          attrs: { role: "listitem" },
        },
        createEl("strong", { text: `${i + 1}. ${stageLabelForStudent(stageKey)}` }),
        createEl("span", { text: statusLabel }),
      ),
    );
  }
}

async function submitAudio() {
  if (state.isSubmitting || state.isRecording || !state.file || !$("consentCheckbox")?.checked) {
    return;
  }

  state.isSubmitting = true;
  updateSubmitControls();
  message("Đang tạo bài nộp…");
  renderStageProgress({ runStatus: "UPLOADING", uploadPhaseText: "Đang tạo bài" });

  try {
    const file = state.file;
    const ext = resolveExtension(file);
    const contentType = resolveUploadContentType(file, ext);

    const created = unwrap(
      await apiRequest("/api/v1/submissions", { method: "POST", body: {} }),
      "Không thể tạo bài nộp",
    );
    const sid = responseId(created);
    if (!sid) {
      throw new Error("Phản hồi tạo bài nộp thiếu mã bài nộp.");
    }

    message("Đang khởi tạo phiên tải lên…");
    renderStageProgress({ runStatus: "UPLOADING", uploadPhaseText: "Khởi tạo tải" });
    const init = unwrap(
      await apiRequest(`/api/v1/submissions/${encodeURIComponent(sid)}/upload`, {
        method: "POST",
        idempotencyKey: makeIdempotencyKey(),
        body: {
          filename: file.name,
          content_type: contentType,
          size_bytes: file.size,
        },
      }),
      "Không thể khởi tạo tải lên",
    );
    const uploadId = init.upload_session_id;
    if (!uploadId) {
      throw new Error("Phản hồi tải lên thiếu mã phiên.");
    }

    message("Đang tải tệp âm thanh lên…");
    renderStageProgress({ runStatus: "UPLOADING", uploadPhaseText: "Đang tải tệp" });
    const put = unwrap(
      await apiRequest(
        `/api/v1/submissions/${encodeURIComponent(sid)}/upload/${encodeURIComponent(uploadId)}`,
        {
          method: "PUT",
          rawBody: await file.arrayBuffer(),
          contentType: "application/octet-stream",
        },
      ),
      "Tải tệp lên thất bại",
    );
    if (!put.sha256) {
      throw new Error("Máy chủ không trả về mã kiểm tra tệp.");
    }

    message("Đang xác nhận bài nộp…");
    renderStageProgress({ runStatus: "UPLOADING", uploadPhaseText: "Đang xác nhận" });
    const complete = unwrap(
      await apiRequest(`/api/v1/submissions/${encodeURIComponent(sid)}/complete`, {
        method: "POST",
        idempotencyKey: makeIdempotencyKey(),
        body: {
          upload_session_id: uploadId,
          consent_granted: true,
          consent_version: "v1.0",
          sha256: put.sha256,
        },
      }),
      "Không thể hoàn tất bài nộp",
    );

    const runId = getRunId(complete);
    setFile(null);
    if ($("consentCheckbox")) {
      $("consentCheckbox").checked = false;
    }
    updateFileMeta();

    if (runId) {
      message("Bài nộp đã được tiếp nhận. Đang kiểm tra âm thanh…");
      renderStageProgress({ runStatus: "PROCESSING" });
      await pollRun(runId);
    } else {
      message("Bài nộp đã được tiếp nhận thành công.", "success");
    }

    await loadSubmissions();
    await loadWorkspace(sid);
  } catch (error) {
    message(error?.message || "Có lỗi khi gửi bài nộp.", "error");
    renderStageProgress({
      runStatus: "FAILED",
      stages: [{ stage_name: "VERIFY", status: "FAILED" }],
    });
  } finally {
    state.isSubmitting = false;
    updateFileMeta();
  }
}

async function pollRun(runId) {
  const token = ++state.pollToken;
  for (let attempt = 0; attempt < 90; attempt++) {
    if (token !== state.pollToken) return;
    await new Promise((resolve) => setTimeout(resolve, attempt === 0 ? 800 : 1800));
    if (token !== state.pollToken) return;

    const data = unwrap(
      await apiRequest(`/api/v1/runs/${encodeURIComponent(runId)}`),
      "Không thể kiểm tra tiến trình",
    );
    const status = String(data.status || data.run?.status || "").toUpperCase();
    const stages = Array.isArray(data.stages) ? data.stages : [];
    const inputRevision = data.input_revision ?? data.run?.input_revision ?? null;
    const stageMap = selectStageRows(stages, inputRevision);

    renderStageProgress({ stages, inputRevision, runStatus: status });

    const failedStageEntry = [...stageMap.entries()].find(([, row]) => {
      const s = String(row?.status || "").toUpperCase();
      return s === "FAILED" || s === "DEAD_LETTERED";
    });
    const deadLettered = Boolean(failedStageEntry);

    if (status !== "PROCESSING" || deadLettered) {
      if (status === "FAILED" || deadLettered) {
        const failedStageName = failedStageEntry?.[0] || "";
        const failedLabel = failedStageName ? stageLabelForStudent(failedStageName) : "";
        const reason = failedLabel
          ? `Quá trình xử lý chưa hoàn tất ở bước "${failedLabel}". Bạn có thể mở lại bài nộp để xem chi tiết.`
          : "Quá trình xử lý chưa hoàn tất. Bạn có thể mở lại bài nộp để xem trạng thái.";
        message(reason, "error");
      } else {
        message("Đã xử lý xong bài nộp. Bạn có thể xem nội dung bên dưới.", "success");
      }
      return;
    }

    const activeEntry = [...stageMap.entries()].find(([, row]) => {
      const s = String(row?.status || "").toUpperCase();
      return s === "RUNNING" || s === "RETRY_WAIT";
    });
    if (activeEntry) {
      message(`Đang xử lý: ${stageLabelForStudent(activeEntry[0])}…`);
    }
  }
  message("Bài nộp vẫn đang được xử lý. Bạn có thể bấm Làm mới để kiểm tra lại sau.");
}

function renderSubmissionsSkeleton(list) {
  clearNode(list);
  list.append(
    createEl("span", { className: "sr-only", text: "Đang tải danh sách bài nộp…" }),
    createEl("div", { className: "skeleton-field", attrs: { "aria-hidden": "true" } }),
    createEl("div", { className: "skeleton-field", attrs: { "aria-hidden": "true" } }),
    createEl("div", { className: "skeleton-field", attrs: { "aria-hidden": "true" } }),
  );
}

async function loadSubmissions() {
  const list = $("studentSubmissionsList");
  if (!list) return;
  const token = ++state.listToken;
  renderSubmissionsSkeleton(list);

  try {
    const data = unwrap(
      await apiRequest("/api/v1/submissions"),
      "Không thể tải danh sách bài nộp",
    );
    if (token !== state.listToken) return;

    const items = Array.isArray(data) ? data : data.items || [];
    clearNode(list);

    if (!items.length) {
      list.append(
        createEl("div", {
          className: "empty-state",
          text: "Bạn chưa có bài nộp nào. Chọn tệp âm thanh hoặc ghi âm ở khung bên trái để gửi bài đầu tiên.",
        }),
      );
      return;
    }

    for (const item of items) {
      const id = item.submission_id || item.id;
      if (!id) continue;
      const rawStatus = item.status || "";
      const timeLabel = displayDate(item.created_at || item.submitted_at, { compact: true });
      const statusLabel = studentStatusLabel(rawStatus);
      const isSelected = String(state.selectedId) === String(id);

      const button = createEl(
        "button",
        {
          className: "submission-item",
          type: "button",
          dataset: { submissionId: id },
          attrs: { "aria-current": String(isSelected) },
          on: { click: () => loadWorkspace(id) },
        },
        createEl("strong", { text: `Bài nộp · ${timeLabel}` }),
        createEl(
          "div",
          {},
          createEl("span", {
            className: `pill ${badgeClassFor(rawStatus)}`,
            text: statusLabel,
          }),
        ),
      );
      list.append(button);
    }
  } catch (error) {
    if (token !== state.listToken) return;
    clearNode(list);
    list.append(
      createEl(
        "div",
        { className: "error-message", attrs: { role: "alert" } },
        createEl("p", { text: error?.message || "Không thể tải danh sách bài nộp." }),
        createEl("button", {
          className: "btn btn-sm",
          type: "button",
          text: "Thử lại",
          on: { click: loadSubmissions },
        }),
      ),
    );
  }
}

function resolveTranscriptText(transcript, keys) {
  for (const key of keys) {
    const value = transcript?.[key];
    if (typeof value === "string") return value;
  }
  return "";
}

function renderReportLinks(reports, sid) {
  const host = $("studentReportLinks");
  if (!host) return;
  clearNode(host);

  const sorted = [...(reports || [])].sort((a, b) => {
    const va = Number(a?.version ?? a?.report_version ?? a?.version_number ?? 0);
    const vb = Number(b?.version ?? b?.report_version ?? b?.version_number ?? 0);
    return va - vb;
  });

  for (const report of sorted) {
    const version = report.version ?? report.report_version ?? report.version_number;
    if (version === undefined || version === null) continue;
    const isLatest = Boolean(report.is_latest);
    host.append(
      createEl("a", {
        className: `btn btn-sm${isLatest ? " btn-primary" : ""}`,
        href: `/report?submission_id=${encodeURIComponent(sid)}&version=${encodeURIComponent(version)}`,
        text: `Mở báo cáo phiên bản ${version}${isLatest ? " (Mới nhất)" : ""}`,
      }),
    );
  }

  if (!host.childNodes.length) {
    host.append(
      createEl("span", {
        className: "hint",
        text: "Chưa có báo cáo được công bố. Báo cáo sẽ hiển thị tại đây sau khi hoàn tất xem xét.",
      }),
    );
  }
}

function renderTranscriptSkeleton(container) {
  if (!container) return;
  clearNode(container);
  container.append(
    createEl("div", { className: "skeleton-line", attrs: { "aria-hidden": "true" } }),
    createEl("div", { className: "skeleton-line", attrs: { "aria-hidden": "true" } }),
    createEl("div", { className: "skeleton-line", attrs: { "aria-hidden": "true" } }),
  );
}

function updateSubmissionSelectionAria(selectedId) {
  const list = $("studentSubmissionsList");
  if (!list) return;
  for (const btn of list.querySelectorAll(".submission-item")) {
    btn.setAttribute("aria-current", String(btn.dataset.submissionId === String(selectedId)));
  }
}

function updateTimingModeHint(mode) {
  const hintEl = $("timingModeHint");
  if (!hintEl) return;
  if (mode === "WORD_TIMING") {
    hintEl.textContent = "Nhấn vào từng từ ở bản nhận dạng ban đầu để nghe lại đúng đoạn âm thanh tương ứng.";
  } else if (mode === "SEGMENT_ONLY") {
    hintEl.textContent = "Bài nói có mốc đồng bộ theo từng đoạn; nhấn vào một đoạn để phát từ đầu đoạn đó.";
  } else {
    hintEl.textContent = "Chưa có mốc đồng bộ theo từ; bạn vẫn có thể nghe toàn bộ bản ghi âm bằng trình phát bên dưới.";
  }
}

async function loadWorkspace(id) {
  state.selectedId = id;
  const token = ++state.detailToken;
  updateSubmissionSelectionAria(id);

  const detailSection = $("submissionDetail");
  if (detailSection) {
    detailSection.hidden = false;
  }
  setDetailAudioAlert("");
  setAudioControlsEnabled(false);
  state.hasDetailAudio = false;

  const statusBadge = $("detailStatus");
  if (statusBadge) {
    statusBadge.textContent = "Đang tải chi tiết…";
    statusBadge.className = "pill b-uncertain";
  }
  renderTranscriptSkeleton($("rawTranscriptText"));
  renderTranscriptSkeleton($("correctedTranscriptText"));

  try {
    const workspace = unwrap(
      await apiRequest(`/api/v1/submissions/${encodeURIComponent(id)}/workspace`),
      "Không thể tải chi tiết bài nộp",
    );
    if (token !== state.detailToken) return;

    const submission = workspace.submission || {};
    const rawStatus = submission.status || workspace.latest_run?.status || "";
    if (statusBadge) {
      statusBadge.textContent = studentStatusLabel(rawStatus);
      statusBadge.className = `pill ${badgeClassFor(rawStatus)}`;
    }
    const detailMeta = $("detailMeta");
    if (detailMeta) {
      detailMeta.textContent = submission.created_at || submission.submitted_at
        ? `Gửi lúc ${displayDate(submission.created_at || submission.submitted_at)}`
        : "";
    }

    const rawTranscript = workspace.transcript || {};
    const rawText = resolveTranscriptText(rawTranscript, [
      "raw_text",
      "raw_transcript",
      "verbatim",
      "text",
    ]);
    const correctedText = resolveTranscriptText(rawTranscript, [
      "corrected_text",
      "corrected_transcript",
      "normalized_text",
    ]);
    const explicitMode =
      rawTranscript.timing_mode ||
      rawTranscript.alignment_mode ||
      workspace.latest_run?.timing_mode;

    const normalizedTranscript = {
      ...rawTranscript,
      timing_mode: explicitMode,
      raw_text: rawText,
      corrected_text: correctedText,
    };

    const mode = deriveTimingMode(normalizedTranscript);
    state.activeTimingMode = mode;

    const timingBadge = $("timingModeBadge");
    if (timingBadge) {
      timingBadge.textContent = timingModeLabel(mode, "student");
      timingBadge.className =
        mode === "WORD_TIMING"
          ? "pill b-verified"
          : mode === "SEGMENT_ONLY"
            ? "pill b-proposed"
            : "pill b-overridden";
    }
    updateTimingModeHint(mode);

    const handleSeekRequest = ({ startMs }) => {
      if (startMs === null || startMs === undefined || !Number.isFinite(Number(startMs))) {
        return;
      }
      if (!state.hasDetailAudio || !audioDock) {
        setDetailAudioAlert("Không có bản ghi âm khả dụng để phát đoạn này.");
        return;
      }
      audioDock.seekTo(Number(startMs), { autoPlay: true, reason: "transcript" });
    };

    const rawContainer = $("rawTranscriptText");
    if (
      rawText.trim() ||
      (Array.isArray(rawTranscript.words) && rawTranscript.words.length) ||
      (Array.isArray(rawTranscript.segments) && rawTranscript.segments.length)
    ) {
      renderTranscriptProse(rawContainer, {
        transcript: normalizedTranscript,
        mode: "raw",
        timingMode: mode,
        evidences: [],
        onTokenSelect: handleSeekRequest,
        onRangeSelect: handleSeekRequest,
      });
    } else if (rawContainer) {
      clearNode(rawContainer);
      rawContainer.append(createEl("p", { className: "hint", text: "Chưa có nội dung nhận dạng." }));
    }

    const correctedContainer = $("correctedTranscriptText");
    if (correctedText.trim()) {
      renderTranscriptProse(correctedContainer, {
        transcript: normalizedTranscript,
        mode: "corrected",
        timingMode: mode,
        evidences: [],
        onTokenSelect: handleSeekRequest,
      });
    } else if (correctedContainer) {
      clearNode(correctedContainer);
      correctedContainer.append(
        createEl("p", { className: "hint", text: "Chưa có nội dung đã chỉnh sửa." }),
      );
    }

    renderReportLinks(workspace.reports, id);

    if (audioDock) {
      audioDock.clear();
      if (workspace.audio_asset) {
        try {
          const loadResult = await audioDock.loadSubmissionAudio(id);
          if (token !== state.detailToken) return;
          if (loadResult?.ok) {
            state.hasDetailAudio = true;
            setAudioControlsEnabled(true);
          }
        } catch {
          if (token !== state.detailToken) return;
          state.hasDetailAudio = false;
          setAudioControlsEnabled(false);
          setDetailAudioAlert("Không thể tải tệp âm thanh từ máy chủ.");
        }
      } else {
        setDetailAudioAlert("Bài nộp này chưa có tệp âm thanh đính kèm.");
      }
    }
  } catch (error) {
    if (token !== state.detailToken) return;
    message(error?.message || "Không thể mở chi tiết bài nộp.", "error");
    if (statusBadge) {
      statusBadge.textContent = "Không tải được";
      statusBadge.className = "pill b-failed";
    }
  }
}

function bindDragAndDrop() {
  const dropzone = $("uploadDropzone");
  if (!dropzone) return;

  const preventDefaults = (event) => {
    event.preventDefault();
    event.stopPropagation();
  };

  for (const eventName of ["dragenter", "dragover"]) {
    dropzone.addEventListener(eventName, (event) => {
      preventDefaults(event);
      if (!state.isSubmitting && !state.isRecording) {
        dropzone.classList.add("is-dragover");
      }
    });
  }

  for (const eventName of ["dragleave", "dragend"]) {
    dropzone.addEventListener(eventName, (event) => {
      preventDefaults(event);
      dropzone.classList.remove("is-dragover");
    });
  }

  dropzone.addEventListener("drop", (event) => {
    preventDefaults(event);
    dropzone.classList.remove("is-dragover");
    if (state.isSubmitting || state.isRecording) return;
    const droppedFile = event.dataTransfer?.files?.[0] || null;
    if (droppedFile) {
      setFile(droppedFile);
    }
  });
}

function stopMediaStreamTracks(stream) {
  if (!stream) return;
  for (const track of stream.getTracks()) {
    track.stop();
  }
}

async function toggleRecording() {
  const btn = $("recordToggleBtn");
  if (state.recorder?.state === "recording") {
    state.recorder.stop();
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
    message("Trình duyệt này chưa hỗ trợ ghi âm trực tiếp.", "error");
    return;
  }

  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const recorder = new MediaRecorder(stream);
    state.recordingStream = stream;
    state.recordedChunks = [];
    state.recorder = recorder;
    state.isRecording = true;

    recorder.addEventListener("dataavailable", (event) => {
      if (event.data && event.data.size > 0) {
        state.recordedChunks.push(event.data);
      }
    });

    recorder.addEventListener("stop", () => {
      state.isRecording = false;
      stopRecordingTimer();
      stopMediaStreamTracks(state.recordingStream);
      state.recordingStream = null;
      if (btn) {
        btn.textContent = "Bắt đầu ghi âm";
        btn.setAttribute("aria-pressed", "false");
      }

      const rawMime = String(recorder.mimeType || "audio/webm").split(";")[0].trim().toLowerCase();
      const baseMime = ALLOWED_UPLOAD_MIMES.has(rawMime) ? rawMime : "audio/webm";
      const ext = baseMime.includes("ogg") ? "ogg" : baseMime.includes("mp4") ? "m4a" : "webm";

      if (!state.recordedChunks.length) {
        updateSubmitControls();
        message("Bản ghi âm quá ngắn hoặc trống. Vui lòng ghi âm lại.", "error");
        return;
      }

      const file = new File(state.recordedChunks, `recording-${Date.now()}.${ext}`, {
        type: baseMime,
      });
      setFile(file);
    });

    recorder.addEventListener("error", () => {
      state.isRecording = false;
      stopRecordingTimer();
      stopMediaStreamTracks(state.recordingStream);
      state.recordingStream = null;
      if (btn) {
        btn.textContent = "Bắt đầu ghi âm";
        btn.setAttribute("aria-pressed", "false");
      }
      updateSubmitControls();
      message("Đã xảy ra lỗi khi ghi âm.", "error");
    });

    recorder.start();
    startRecordingTimer();
    if (btn) {
      btn.textContent = "Dừng ghi âm";
      btn.setAttribute("aria-pressed", "true");
    }
    updateSubmitControls();
    message("Đang ghi âm. Nhấn Dừng ghi âm khi hoàn tất.");
  } catch (error) {
    state.isRecording = false;
    stopRecordingTimer();
    updateSubmitControls();
    message(error?.message || "Không thể truy cập micro.", "error");
  }
}

if (session) {
  const subjectEl = $("studentSubject");
  if (subjectEl) {
    subjectEl.textContent = session.me?.subject || session.me?.email || "Tài khoản";
  }

  $("audioFileInput")?.addEventListener("change", (event) => {
    setFile(event.target.files?.[0] || null);
  });
  $("consentCheckbox")?.addEventListener("change", updateFileMeta);
  $("submitAudioBtn")?.addEventListener("click", submitAudio);
  $("declineConsentBtn")?.addEventListener("click", () => {
    if ($("consentCheckbox")) {
      $("consentCheckbox").checked = false;
    }
    updateFileMeta();
    message(
      "Bạn chưa đồng ý. Hệ thống không gửi bản ghi âm lên đám mây và tệp vẫn được giữ an toàn trên máy.",
    );
  });
  $("clearAudioBtn")?.addEventListener("click", () => {
    setFile(null);
    message("Đã bỏ tệp đã chọn.");
  });
  $("refreshSubmissionsBtn")?.addEventListener("click", loadSubmissions);
  $("logoutBtn")?.addEventListener("click", () => {
    clearSession();
    window.location.assign("/login");
  });
  $("recordToggleBtn")?.addEventListener("click", toggleRecording);

  bindDragAndDrop();
  updateFileMeta();
  setAudioControlsEnabled(false);

  window.addEventListener("beforeunload", () => {
    state.pollToken += 1;
    state.listToken += 1;
    state.detailToken += 1;
    stopRecordingTimer();
    revokePreviewAudio();
    if (state.recorder?.state === "recording") {
      try {
        state.recorder.stop();
      } catch {
        // Ignore stop error on unload.
      }
    }
    stopMediaStreamTracks(state.recordingStream);
    audioDock?.destroy();
  });

  loadSubmissions();
}
