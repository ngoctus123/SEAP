import {
  apiRequest,
  badgeClassFor,
  clearNode,
  clearSession,
  createEl,
  fetchAudioBlobUrl,
  formatMs,
  makeIdempotencyKey,
  requireRole,
} from "./api_client.js";
import { createAudioDock } from "./components/audio_dock.js";
import {
  clearEvidenceHighlight,
  deriveEvidenceExcerpt,
  deriveTimingMode,
  highlightEvidenceOverlap,
  renderTranscriptProse,
  updatePlayheadToken,
} from "./components/transcript_viewer.js";
import {
  ABSTENTION_REASON_LABELS,
  displayDate,
  FEEDBACK_ERROR_TYPES,
  FEEDBACK_STAGES,
  formatConfidence,
  formatFeedbackEventLabel,
  formatProposalRationale,
  formatWeightPercent,
  normalizeWeight,
  reviewerStatusLabel,
  stageLabelForReviewer,
  timingModeLabel,
} from "./lib/formatters.js";

const session = requireRole(["INSTRUCTOR", "ADMIN"]);
if (!session) throw new Error("Reviewer access required");

const $ = (id) => document.getElementById(id);
const RAIL_STORAGE_KEY = "seap_reviewer_rail_collapsed";
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const COMPACT_VIEWPORT_MQ = window.matchMedia("(max-width: 1279px)");
const TABLET_DRAWER_MQ = window.matchMedia("(max-width: 1024px)");

const state = {
  queue: [],
  queueLoading: false,
  queueMetaCache: new Map(),
  selected: null,
  workspace: null,
  run: null,
  transcript: null,
  timingMode: "NEEDS_MANUAL_ALIGNMENT",
  transcriptMode: "raw",
  evidenceFilterOnly: false,
  stale: false,
  proposal: null,
  activeRightTab: "rubric",
  railCollapsed: false,
  drawerOpen: false,
  currentSelection: null,
  submissionDrafts: new Map(),
  conflictBaseline: null,
  loadedAudioSubmissionId: null,
  pendingPublishKey: null,
  lastDisclosureTrigger: null,
  lastDrawerTrigger: null,
  rationaleExpanded: new Set(),
};

const val = (x) => (x == null ? "" : String(x));
const arr = (x) => (Array.isArray(x) ? x : []);
const pick = (obj, ...keys) => {
  for (const key of keys) {
    if (obj?.[key] !== undefined && obj[key] !== null) return obj[key];
  }
  return null;
};

function getId(obj) {
  return pick(obj, "id", "submission_id", "submissionId");
}

function getRunId() {
  return pick(state.run, "run_id", "id");
}

function getSubmissionStatus(sub = state.workspace?.submission || state.selected) {
  return String(pick(sub, "status", "submission_status") || "").toUpperCase();
}

function isSubmissionReviewable(sub) {
  return ["READY_FOR_REVIEW", "IN_REVIEW"].includes(getSubmissionStatus(sub));
}

function isSubmissionLocked(sub) {
  return ["FINALIZED", "PROCESSING", "VERIFYING", "UPLOADING"].includes(getSubmissionStatus(sub));
}

function msg(text, kind = "") {
  const node = $("workspaceMessage");
  if (!node) return;
  node.textContent = text || "";
  node.className = kind ? `workspace-message ${kind}` : "workspace-message";
}

function setText(id, value) {
  const el = $(id);
  if (el) el.textContent = val(value);
}

function show(id, visible) {
  const el = $(id);
  if (el) el.hidden = !visible;
}

function numberOrNull(raw) {
  if (raw === "" || raw === null || raw === undefined) return null;
  const num = Number(raw);
  return Number.isFinite(num) ? num : null;
}

function optionList(selectEl, items, labelFn, valueFn, placeholderLabel = null) {
  clearNode(selectEl);
  if (placeholderLabel !== null) {
    selectEl.append(createEl("option", { value: "", text: placeholderLabel }));
  }
  for (const item of items) {
    selectEl.append(createEl("option", { value: valueFn(item), text: labelFn(item) }));
  }
}

function getDraftBucket(submissionId = getId(state.selected)) {
  const key = submissionId ? String(submissionId) : "";
  if (!key) return null;
  let bucket = state.submissionDrafts.get(key);
  if (!bucket) {
    bucket = {
      proposals: {},
      transcript: null,
      evidence: null,
      feedback: null,
    };
    state.submissionDrafts.set(key, bucket);
  }
  return bucket;
}

function hasDirtyDraftsFor(submissionId = getId(state.selected)) {
  const bucket = submissionId ? state.submissionDrafts.get(String(submissionId)) : null;
  if (!bucket) return false;
  if (bucket.transcript?.dirty) return true;
  if (bucket.evidence?.dirty) return true;
  if (bucket.feedback?.dirty) return true;
  return Object.values(bucket.proposals).some((d) => Boolean(d?.dirty));
}

function rememberCurrentDrafts() {
  const sid = getId(state.selected);
  if (!sid) return;
  const bucket = getDraftBucket(sid);
  if (!bucket) return;

  const t = state.transcript || {};
  const baselineText = val(pick(t, "corrected_text") ?? pick(t, "raw_text"));
  const editedText = $("correctedTextInput").value;
  if (editedText !== baselineText) {
    bucket.transcript = { correctedText: editedText, dirty: true };
  }

  const pid = $("decisionForm").dataset.proposalId;
  if (pid && state.proposal) {
    const existing = bucket.proposals[pid];
    const dec = latestDecision(state.proposal);
    const isAbst = String(pick(state.proposal, "status", "result") || "").toUpperCase() === "ABSTAINED";
    const defaultAction = dec
      ? String(pick(dec, "action", "status") || "").toUpperCase()
      : isAbst
        ? "OVERRIDE"
        : "ACCEPT";
    const serverFinal = dec?.final_value != null ? String(dec.final_value) : "";
    const serverReason = dec?.reason ? String(dec.reason) : "";
    const currAction = $("decisionAction").value;
    const currFinal = $("finalValueInput").value;
    const currReason = $("decisionReason").value;
    const changed =
      currAction !== defaultAction ||
      currFinal !== serverFinal ||
      currReason !== serverReason ||
      Boolean(existing?.dirty);
    if (changed) {
      bucket.proposals[pid] = {
        action: currAction,
        finalValue: currFinal,
        reason: currReason,
        dirty: true,
      };
    }
  }

  if (!$("evidenceForm").hidden) {
    bucket.evidence = {
      open: true,
      type: $("evidenceTypeSelect").value,
      criterionId: $("evidenceCriterionSelect").value,
      startMs: $("evidenceStartMs").value,
      endMs: $("evidenceEndMs").value,
      coverageScope: $("evidenceCoverageScope").value,
      previewText: $("evidenceSelectionPreview").textContent || "",
      dirty: Boolean(
        $("evidenceStartMs").value ||
          $("evidenceEndMs").value ||
          $("evidenceCoverageScope").value.trim(),
      ),
    };
  }

  const fComment = $("feedbackComment").value;
  const fReason = $("feedbackReasonCode").value;
  if (fComment.trim() || fReason.trim() || $("feedbackStage").value || $("feedbackErrorType").value) {
    bucket.feedback = {
      eventId: $("feedbackEventSelect").value,
      status: $("feedbackStatus").value,
      stage: $("feedbackStage").value,
      errorType: $("feedbackErrorType").value,
      reasonCode: fReason,
      comment: fComment,
      dirty: true,
    };
  }
}

function captureConflictBaseline() {
  const pid = $("decisionForm").dataset.proposalId || "";
  const bucket = getDraftBucket();
  state.conflictBaseline = {
    proposalId: pid,
    decisionDraft: pid && bucket?.proposals?.[pid] ? { ...bucket.proposals[pid] } : null,
    transcriptDraft: bucket?.transcript ? { ...bucket.transcript } : null,
  };
}

async function request(path, opts) {
  const res = await apiRequest(path, opts);
  if (res.status === 409) {
    rememberCurrentDrafts();
    captureConflictBaseline();
    show("conflictBanner", true);
    msg("Xung đột phiên bản (409). Bản nháp chưa lưu vẫn được giữ lại để đối chiếu.", "error");
    throw Object.assign(new Error(res.error || "Conflict"), { conflict: true });
  }
  if (!res.ok) {
    throw new Error(res.error || `HTTP ${res.status}`);
  }
  return res.data;
}

/* --------------------------------------------------------------------------
 * Audio Dock Integration
 * -------------------------------------------------------------------------- */
const audioDock = createAudioDock({
  audioEl: $("reviewerAudio"),
  playPauseBtn: $("audioPlayBtn"),
  playheadEl: $("playheadText"),
  scrubRangeEl: $("audioScrubRange"),
  markersEl: $("waveformMarkers"),
  speedButtons: document.querySelectorAll("[data-speed]"),
  skipBackBtn: $("audioSkipBackBtn"),
  skipForwardBtn: $("audioSkipForwardBtn"),
  durationFallbackEl: $("audioDurationFallback"),
  volumeToggleBtn: $("audioMuteBtn"),
  onTimeUpdate(ms) {
    updatePlayheadToken($("transcriptContainer"), ms, state.timingMode);
  },
  onMarkerSelect(marker) {
    if (!marker) return;
    if (marker.kind === "absence") {
      const scope = marker.evidence?.coverage_scope || "toàn phạm vi";
      msg(`Minh chứng vắng mặt: quan sát trên phạm vi ${scope} — không có đoạn trích âm thanh cụ thể.`);
      if (marker.evidence?.criterion_id) {
        selectCriterionById(marker.evidence.criterion_id);
      }
      highlightEvidenceCard(marker.evidence?.id || "");
      return;
    }
    if (marker.startMs !== null && marker.endMs !== null) {
      highlightEvidenceOverlap($("transcriptContainer"), marker.startMs, marker.endMs);
      audioDock.highlightInterval(marker.startMs, marker.endMs);
    }
    if (marker.evidence) {
      if (marker.evidence.criterion_id) {
        selectCriterionById(marker.evidence.criterion_id);
      }
      highlightEvidenceCard(marker.evidence.id);
    }
  },
  onError(err) {
    msg(err?.message || "Không thể phát tệp âm thanh.", "error");
  },
});

$("reviewerAudio").addEventListener("loadedmetadata", () => {
  updateAudioDurationWarning();
  validateEvidenceForm();
});
$("reviewerAudio").addEventListener("durationchange", () => {
  updateAudioDurationWarning();
  validateEvidenceForm();
});
window.addEventListener("beforeunload", () => {
  audioDock.destroy();
});

async function openAudioForSubmission(submissionId) {
  if (!submissionId) return;
  const sid = String(submissionId);
  if (state.loadedAudioSubmissionId === sid && ($("reviewerAudio").getAttribute("src") || $("reviewerAudio").src)) {
    audioDock.setMarkers({
      evidences: arr(state.workspace?.evidences),
      transcript: state.transcript,
      criteria: arr(state.workspace?.criteria),
    });
    return;
  }
  try {
    state.loadedAudioSubmissionId = sid;
    const result = await audioDock.loadSubmissionAudio(sid);
    if (result?.ok) {
      audioDock.setMarkers({
        evidences: arr(state.workspace?.evidences),
        transcript: state.transcript,
        criteria: arr(state.workspace?.criteria),
      });
    }
  } catch (err) {
    state.loadedAudioSubmissionId = null;
    msg(`Không tải được bản ghi âm: ${err.message}`, "error");
  }
}

/* --------------------------------------------------------------------------
 * Collapsible Queue Rail & Responsive Drawer (Layout A1)
 * -------------------------------------------------------------------------- */
function readSavedRailCollapsed() {
  try {
    return localStorage.getItem(RAIL_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function writeSavedRailCollapsed(collapsed) {
  try {
    localStorage.setItem(RAIL_STORAGE_KEY, collapsed ? "1" : "0");
  } catch {
    // Ignore storage quota/private mode errors.
  }
}

function syncRailUi() {
  const grid = $("workspaceGrid");
  const isCompactViewport = COMPACT_VIEWPORT_MQ.matches;
  const isTabletDrawer = TABLET_DRAWER_MQ.matches;
  $("mobileQueueToggleBtn").hidden = !isCompactViewport;
  $("toggleQueueRailBtn").hidden = isTabletDrawer;

  if (isCompactViewport) {
    grid.dataset.railCollapsed = "false";
    grid.dataset.drawerOpen = state.drawerOpen ? "true" : "false";
    $("drawerScrim").hidden = !state.drawerOpen;
    $("toggleQueueRailBtn").setAttribute("aria-expanded", String(state.drawerOpen));
    $("mobileQueueToggleBtn").setAttribute("aria-expanded", String(state.drawerOpen));
    $("toggleQueueRailBtn").textContent = state.drawerOpen ? "«" : "»";
    $("toggleQueueRailBtn").setAttribute(
      "aria-label",
      state.drawerOpen ? "Đóng ngăn hàng đợi" : "Mở ngăn hàng đợi",
    );
  } else {
    state.drawerOpen = false;
    grid.dataset.drawerOpen = "false";
    $("drawerScrim").hidden = true;
    grid.dataset.railCollapsed = state.railCollapsed ? "true" : "false";
    $("toggleQueueRailBtn").setAttribute("aria-expanded", String(!state.railCollapsed));
    $("mobileQueueToggleBtn").setAttribute("aria-expanded", "false");
    $("toggleQueueRailBtn").textContent = state.railCollapsed ? "»" : "«";
    $("toggleQueueRailBtn").setAttribute(
      "aria-label",
      state.railCollapsed ? "Mở rộng thanh hàng đợi" : "Thu gọn thanh hàng đợi",
    );
  }
}

function toggleQueueRail() {
  if (COMPACT_VIEWPORT_MQ.matches) {
    state.drawerOpen = !state.drawerOpen;
  } else {
    state.railCollapsed = !state.railCollapsed;
    writeSavedRailCollapsed(state.railCollapsed);
  }
  syncRailUi();
}

function closeDrawerIfCompact(restoreFocus = false) {
  if (COMPACT_VIEWPORT_MQ.matches && state.drawerOpen) {
    state.drawerOpen = false;
    syncRailUi();
    if (restoreFocus) {
      const returnTarget =
        state.lastDrawerTrigger && !state.lastDrawerTrigger.hidden
          ? state.lastDrawerTrigger
          : $("mobileQueueToggleBtn") && !$("mobileQueueToggleBtn").hidden
            ? $("mobileQueueToggleBtn")
            : $("toggleQueueRailBtn");
      returnTarget?.focus();
    }
  }
}

state.railCollapsed = readSavedRailCollapsed();
syncRailUi();
if (typeof COMPACT_VIEWPORT_MQ.addEventListener === "function") {
  COMPACT_VIEWPORT_MQ.addEventListener("change", syncRailUi);
}
if (typeof TABLET_DRAWER_MQ.addEventListener === "function") {
  TABLET_DRAWER_MQ.addEventListener("change", syncRailUi);
}

/* --------------------------------------------------------------------------
 * Queue Rail Rendering & Data
 * -------------------------------------------------------------------------- */
function renderQueueSkeleton() {
  const list = $("queueList");
  clearNode(list);
  for (let i = 0; i < 3; i++) {
    list.append(createEl("div", { className: "skeleton-rail-row", attrs: { "aria-hidden": "true" } }));
  }
  setText("queueSummaryStrip", "Đang tải hàng đợi…");
}

function updateQueueMetaFromWorkspace(submissionId, workspaceData) {
  if (!submissionId || !workspaceData) return;
  const criteria = arr(workspaceData.criteria);
  const proposals = arr(workspaceData.proposals);
  const decisions = arr(workspaceData.decisions);
  const hasStale = proposals.some(
    (p) => Boolean(p?.is_stale) || String(pick(p, "status") || "").toUpperCase() === "STALE",
  );
  const hasAbstained = proposals.some(
    (p) => String(pick(p, "status") || "").toUpperCase() === "ABSTAINED",
  );

  let decidedCount = 0;
  for (const cr of criteria) {
    const cid = String(getId(cr) || pick(cr, "criterion_id"));
    const p = proposals.find((x) => String(pick(x, "criterion_id")) === cid);
    if (!p) continue;
    const pid = String(getId(p) || pick(p, "proposal_id"));
    const dec = decisions
      .filter((d) => String(pick(d, "proposal_id")) === pid)
      .sort((a, b) => Number(pick(b, "decision_revision", "revision") || 0) - Number(pick(a, "decision_revision", "revision") || 0))[0];
    const act = String(pick(dec, "action", "status") || "").toUpperCase();
    const abst = String(pick(p, "status") || "").toUpperCase() === "ABSTAINED";
    if (!hasStale && (act === "ACCEPT" || act === "OVERRIDE") && (!abst || act === "OVERRIDE")) {
      decidedCount += 1;
    }
  }

  state.queueMetaCache.set(String(submissionId), {
    decidedCount,
    totalCriteria: criteria.length,
    hasStale,
    hasAbstained,
  });
}

function getFilteredQueue() {
  const query = $("queueSearchInput").value.trim().toLowerCase();
  const statusFilter = $("queueStatusFilter").value;
  return state.queue.filter((item) => {
    const itemStatus = val(pick(item, "status", "submission_status")).toUpperCase();
    if (statusFilter && itemStatus !== statusFilter) return false;
    if (!query) return true;
    return [pick(item, "student_id", "student_code", "student_name", "name"), getId(item)].some((v) =>
      val(v).toLowerCase().includes(query),
    );
  });
}

function renderQueue() {
  const list = $("queueList");
  const compactList = $("queueCompactList");
  clearNode(list);
  clearNode(compactList);

  const pendingCount = state.queue.filter(
    (x) => String(pick(x, "status", "submission_status") || "").toUpperCase() === "READY_FOR_REVIEW",
  ).length;
  setText("queueSummaryStrip", `${state.queue.length} bài · ${pendingCount} chờ chấm`);
  setText("compactQueueCount", String(state.queue.length));

  if (state.queueLoading && !state.queue.length) {
    renderQueueSkeleton();
    return;
  }

  const rows = getFilteredQueue();
  if (!state.queue.length) {
    list.append(createEl("p", { className: "empty-state", text: "Chưa có bài nộp nào trong hàng đợi." }));
    return;
  }

  if (!rows.length) {
    const emptyBox = createEl("div", { className: "empty-state" });
    emptyBox.append(
      createEl("p", { text: "Không tìm thấy bài nộp khớp bộ lọc." }),
      createEl("button", {
        className: "btn btn-sm",
        type: "button",
        text: "Xóa bộ lọc",
        on: {
          click: () => {
            $("queueSearchInput").value = "";
            $("queueStatusFilter").value = "";
            renderQueue();
          },
        },
      }),
    );
    list.append(emptyBox);
    return;
  }

  const activeId = String(getId(state.selected) || "");

  for (const item of rows) {
    const id = String(getId(item) || "");
    const active = Boolean(id && id === activeId);
    const student = pick(item, "student_id", "student_code", "student_name", "name") || "Sinh viên";
    const status = String(pick(item, "status", "submission_status") || "").toUpperCase();
    const statusText = reviewerStatusLabel(status);
    const dateText = displayDate(pick(item, "updated_at", "created_at"), { compact: true });
    const cachedMeta = state.queueMetaCache.get(id);

    let progressText = "Chưa mở bài";
    if (cachedMeta && cachedMeta.totalCriteria > 0) {
      progressText = `${cachedMeta.decidedCount}/${cachedMeta.totalCriteria} tiêu chí`;
      if (cachedMeta.hasStale) progressText += " · STALE";
      else if (cachedMeta.hasAbstained) progressText += " · ABSTAINED";
    } else if (status === "FINALIZED") {
      progressText = "Đã hoàn tất";
    } else if (status === "FAILED") {
      progressText = "Cần kiểm tra lỗi";
    }

    const rowBtn = createEl("button", {
      className: `queue-item${active ? " is-active" : ""}`,
      type: "button",
      dataset: { submissionId: id },
      attrs: { role: "listitem", "aria-current": active ? "true" : "false" },
      on: {
        click: () => selectQueueSubmission(id),
      },
    });
    rowBtn.append(
      createEl(
        "div",
        { className: "queue-item-head" },
        createEl("strong", { text: student }),
        createEl("span", { className: `badge ${badgeClassFor(status)}`, text: statusText }),
      ),
      createEl(
        "div",
        { className: "queue-item-meta" },
        createEl("span", { text: progressText }),
        createEl("span", { className: "mono", text: dateText }),
      ),
    );
    list.append(rowBtn);

    const compactBtn = createEl("button", {
      className: `queue-item-compact${active ? " is-active" : ""}`,
      type: "button",
      title: `${student} · ${statusText} · ${dateText}`,
      dataset: { submissionId: id },
      attrs: { "aria-current": active ? "true" : "false" },
      on: {
        click: () => selectQueueSubmission(id),
      },
    });
    compactBtn.append(
      createEl("span", { className: "status-dot", attrs: { "aria-hidden": "true" } }),
      createEl("span", { text: String(student).slice(0, 4) }),
    );
    compactList.append(compactBtn);
  }
}

async function selectQueueSubmission(id) {
  if (!id) return;
  const previousSid = getId(state.selected);
  const switching = Boolean(previousSid && String(previousSid) !== String(id));
  if (switching && hasDirtyDraftsFor(previousSid)) {
    rememberCurrentDrafts();
    msg("Đã chuyển bài nộp; bản nháp chưa lưu của bài trước vẫn được giữ trong phiên.");
  }
  closeDrawerIfCompact();
  await loadWorkspace(id, { clean: false });
}

async function loadQueue() {
  state.queueLoading = true;
  renderQueue();
  try {
    const data = await request("/api/v1/submissions");
    state.queue = arr(pick(data, "items", "submissions") || data);
  } catch (err) {
    if (!err.conflict) {
      msg(`Không tải được hàng đợi: ${err.message}`, "error");
    }
  } finally {
    state.queueLoading = false;
    renderQueue();
  }
}

/* --------------------------------------------------------------------------
 * Workspace Load & Top-Level Render
 * -------------------------------------------------------------------------- */
async function loadWorkspace(id, { clean = false, preserveConflictDrafts = false } = {}) {
  if (!id) return;
  const prevSid = getId(state.selected);
  if (!clean && prevSid) {
    rememberCurrentDrafts();
  }
  if (clean) {
    state.submissionDrafts.delete(String(id));
  }

  try {
    const data = await request(`/api/v1/submissions/${encodeURIComponent(id)}/workspace`);
    state.selected =
      data.submission ||
      state.queue.find((x) => String(getId(x)) === String(id)) || { id };
    state.workspace = data;
    state.run = data.latest_run || null;
    state.transcript = data.transcript || null;
    state.stale = arr(data.proposals).some(
      (p) => Boolean(p?.is_stale) || String(pick(p, "status") || "").toUpperCase() === "STALE",
    );
    state.currentSelection = null;
    updateQueueMetaFromWorkspace(id, data);

    if (!preserveConflictDrafts) {
      state.conflictBaseline = null;
      show("conflictBanner", false);
    }

    renderWorkspace({ preserveConflictDrafts });
    if (!preserveConflictDrafts) {
      msg("Đã tải không gian đánh giá.");
    } else {
      msg("Đã tải dữ liệu mới từ máy chủ; bản nháp của bạn vẫn được giữ để đối chiếu.");
    }
    await openAudioForSubmission(id);
  } catch (err) {
    if (!err.conflict) {
      msg(`Không tải được không gian đánh giá: ${err.message}`, "error");
    }
  }
}

function renderWorkspace({ preserveConflictDrafts = false } = {}) {
  const w = state.workspace || {};
  const s = w.submission || state.selected || {};
  const run = state.run || {};
  const t = state.transcript || {};
  const sid = getId(s);
  const bucket = getDraftBucket(sid);

  const studentLabel = pick(s, "student_id", "student_code", "student_name") || "Bài nộp";
  setText("activeStudentCode", studentLabel);

  const status = getSubmissionStatus(s);
  const qaOrStatus = pick(s, "qa_status", "status") || "—";
  setText("qaStatusBadge", reviewerStatusLabel(qaOrStatus));
  $("qaStatusBadge").className = `badge ${badgeClassFor(qaOrStatus)}`;

  setText("pronSimulationBadge", "Pronunciation V0B: UNVERIFIED (Không tính điểm)");
  $("pronSimulationBadge").className = "pill b-abstained";

  const isSimulatedAsr =
    w.asr_mode === "dev-fixture" ||
    t.asr_mode === "dev-fixture" ||
    t.is_simulated === true;
  $("asrModeBadge").hidden = !isSimulatedAsr;

  const revValue = pick(run, "input_revision") ?? t.revision ?? "—";
  setText("inputRevisionLabel", `Rev ${val(revValue)}`);
  setText("reviewerIdentity", pick(session.me, "email", "subject") || "Giảng viên");

  state.timingMode = deriveTimingMode(t);
  setText("timingModeBadge", timingModeLabel(state.timingMode, "reviewer"));
  $("timingModeBadge").className = `badge ${
    state.timingMode === "WORD_TIMING"
      ? "b-verified"
      : state.timingMode === "SEGMENT_ONLY"
        ? "b-proposed"
        : "b-overridden"
  }`;

  const timingNotice = $("timingModeNotice");
  if (state.timingMode === "SEGMENT_ONLY") {
    timingNotice.textContent = "Chỉ có mốc theo đoạn (SEGMENT_ONLY) — không nội suy thời gian từng từ.";
    timingNotice.hidden = false;
  } else if (state.timingMode === "NEEDS_MANUAL_ALIGNMENT") {
    timingNotice.textContent =
      "Chưa có căn chỉnh thời gian tự động (NEEDS_MANUAL_ALIGNMENT). Dùng thanh tua hoặc nhập mốc ms thủ công khi tạo minh chứng.";
    timingNotice.hidden = false;
  } else {
    timingNotice.hidden = true;
    timingNotice.textContent = "";
  }

  setText("transcriptRevisionText", `Rev ${val(t.revision ?? pick(run, "input_revision") ?? "—")}`);

  $("staleWarning").hidden = !state.stale;
  $("staleActionsRow").hidden = !state.stale;
  $("reprocessRunBtn").hidden = !state.stale;
  if (!state.stale) {
    show("reprocessProgressPanel", false);
  }

  show("reopenSubmissionBtn", status === "FINALIZED");
  show("reopenConfirmPanel", false);
  show("finalizeConfirmPanel", false);

  const reports = arr(w.reports);
  if (reports.length) {
    const latest = reports.find((r) => r.is_latest === true) || reports[reports.length - 1];
    $("openReportLink").href =
      `/report?submission_id=${encodeURIComponent(sid)}&version=${encodeURIComponent(
        pick(latest, "report_version", "version") || 1,
      )}`;
    show("openReportLink", true);
  } else {
    show("openReportLink", false);
  }

  renderQueue();
  renderTranscript();
  renderTranscriptEditState(bucket);
  renderEvidenceOptions(bucket);
  renderRubric({ preserveConflictDrafts });
  renderFeedback(bucket);
  audioDock.setMarkers({
    evidences: arr(w.evidences),
    transcript: state.transcript,
    criteria: arr(w.criteria),
  });
  validatePublish();
}

/* --------------------------------------------------------------------------
 * Transcript Workspace & Selection Toolbar
 * -------------------------------------------------------------------------- */
function hideSelectionToolbar() {
  state.currentSelection = null;
  show("selectionToolbar", false);
  setText("selectionSummaryText", "");
  clearEvidenceHighlight($("transcriptContainer"));
  audioDock.highlightInterval(null, null);
}

function handleTokenOrRangeSelection(info, isRange) {
  if (!info) return;
  if (info.startMs !== null && info.startMs !== undefined && (!isRange || info.shiftKey)) {
    audioDock.seekTo(info.startMs, { autoPlay: false, reason: "transcript-click" });
  }

  const startMs = numberOrNull(info.startMs);
  const endMs = numberOrNull(info.endMs);
  const text = val(info.text).trim();

  if (startMs !== null && endMs !== null) {
    audioDock.highlightInterval(startMs, endMs);
    highlightMatchingEvidenceCards(startMs, endMs);
  }

  if (startMs !== null && endMs !== null && endMs > startMs) {
    state.currentSelection = { startMs, endMs, text };
    const snippet = text.length > 56 ? `${text.slice(0, 56)}…` : text;
    setText(
      "selectionSummaryText",
      `Đang chọn: “${snippet || "đoạn âm thanh"}” (${formatMs(startMs)}–${formatMs(endMs)})`,
    );
    show("selectionToolbar", true);

    if (!$("evidenceForm").hidden && $("evidenceTypeSelect").value === "SPAN_DIRECT") {
      populateEvidenceSpanFields(startMs, endMs, text);
    }
  } else {
    state.currentSelection = null;
    show("selectionToolbar", false);
  }
}

function applyEvidenceOnlyFilter(container) {
  if (!state.evidenceFilterOnly) return;
  const blocks = [...container.querySelectorAll(".transcript-paragraph, .transcript-segment")];
  let visibleCount = 0;

  for (const block of blocks) {
    let hasEv = Boolean(block.querySelector(".has-evidence"));
    if (!hasEv && block.classList.contains("transcript-segment")) {
      const sMs = numberOrNull(block.dataset.startMs);
      const eMs = numberOrNull(block.dataset.endMs);
      if (sMs !== null && eMs !== null) {
        hasEv = arr(state.workspace?.evidences).some((ev) => {
          const es = numberOrNull(pick(ev, "audio_start_ms", "start_ms"));
          const ee = numberOrNull(pick(ev, "audio_end_ms", "end_ms"));
          return es !== null && ee !== null && ee > sMs && es < eMs;
        });
      }
    }
    block.hidden = !hasEv;
    if (hasEv) visibleCount += 1;
  }

  if (visibleCount === 0) {
    const emptyBox = createEl("div", { className: "empty-state" });
    emptyBox.append(
      createEl("p", { text: "Chưa có đoạn văn bản nào khớp minh chứng trích đoạn trong chế độ lọc hiện tại." }),
      createEl("button", {
        className: "btn btn-sm",
        type: "button",
        text: "Hiển thị toàn bộ",
        on: {
          click: () => {
            state.evidenceFilterOnly = false;
            $("toggleEvidenceOnlyBtn").setAttribute("aria-pressed", "false");
            renderTranscript();
          },
        },
      }),
    );
    container.append(emptyBox);
  }
}

function renderTranscript() {
  const container = $("transcriptContainer");
  const isRaw = state.transcriptMode === "raw";
  $("tabRawTranscript").setAttribute("aria-pressed", String(isRaw));
  $("tabRawTranscript").setAttribute("aria-selected", String(isRaw));
  $("tabCorrectedTranscript").setAttribute("aria-pressed", String(!isRaw));
  $("tabCorrectedTranscript").setAttribute("aria-selected", String(!isRaw));
  $("toggleEvidenceOnlyBtn").setAttribute("aria-pressed", String(state.evidenceFilterOnly));

  renderTranscriptProse(container, {
    transcript: state.transcript || {},
    mode: state.transcriptMode,
    timingMode: state.timingMode,
    evidences: arr(state.workspace?.evidences),
    onTokenSelect(info) {
      handleTokenOrRangeSelection(info, false);
    },
    onRangeSelect(info) {
      handleTokenOrRangeSelection(info, true);
    },
    onEvidenceHover(evHits) {
      clearEvidenceCardHighlight();
      if (!Array.isArray(evHits) || !evHits.length) {
        audioDock.highlightInterval(null, null);
        return;
      }
      for (const ev of evHits) {
        highlightEvidenceCard(ev?.id || "", true);
      }
      const first = evHits[0];
      const sMs = numberOrNull(pick(first, "audio_start_ms", "start_ms"));
      const eMs = numberOrNull(pick(first, "audio_end_ms", "end_ms"));
      audioDock.highlightInterval(sMs, eMs);
    },
  });

  applyEvidenceOnlyFilter(container);
  updatePlayheadToken(container, audioDock.getCurrentMs(), state.timingMode);
}

/* --------------------------------------------------------------------------
 * Transcript Editing (BR-11) & Pipeline Reprocess
 * -------------------------------------------------------------------------- */
function renderTranscriptEditState(bucket) {
  const t = state.transcript || {};
  const rawText = val(pick(t, "raw_text"));
  const baseCorrected = val(pick(t, "corrected_text") ?? rawText);
  setText("rawReferenceText", rawText || "Chưa có bản gốc.");
  $("correctedTextInput").value = bucket?.transcript?.dirty
    ? bucket.transcript.correctedText
    : baseCorrected;
  validateTranscriptEdit();
}

function validateTranscriptEdit() {
  const t = state.transcript || {};
  const baseCorrected = val(pick(t, "corrected_text") ?? pick(t, "raw_text"));
  const currentVal = $("correctedTextInput").value;
  const changed = currentVal.trim().length > 0 && currentVal !== baseCorrected;
  const canEdit = Boolean(getRunId()) && !isSubmissionLocked();
  $("saveTranscriptCorrectionBtn").disabled = !(changed && canEdit);
}

async function saveTranscriptCorrection() {
  validateTranscriptEdit();
  if ($("saveTranscriptCorrectionBtn").disabled) return;
  const sid = getId(state.selected);
  const bucket = getDraftBucket(sid);
  const runId = getRunId();
  const expectedRevision = Number(pick(state.run, "input_revision") || state.transcript?.revision || 1);

  try {
    $("saveTranscriptCorrectionBtn").disabled = true;
    const result = await request(`/api/v1/runs/${encodeURIComponent(runId)}/transcript/corrections`, {
      method: "POST",
      body: {
        expected_revision: expectedRevision,
        corrected_text: $("correctedTextInput").value,
        edits: [],
      },
    });
    if (bucket) bucket.transcript = null;
    show("transcriptEditPanel", false);
    $("toggleEditTranscriptBtn").setAttribute("aria-expanded", "false");
    msg(`Đã lưu hiệu chỉnh transcript (revision ${val(result.revision)}). Đề xuất cũ đã chuyển sang STALE.`);
    await loadWorkspace(sid, { clean: false });
  } catch (err) {
    if (!err.conflict) {
      msg(`Không lưu được hiệu chỉnh transcript: ${err.message}`, "error");
    }
    validateTranscriptEdit();
  }
}

function renderReprocessStages(stages, inputRevision) {
  const container = $("reprocessStagesList");
  clearNode(container);
  const stageOrder = ["VERIFY", "NORMALIZE", "ASR", "FEATURES", "PROPOSALS"];
  const matching = arr(stages).filter(
    (st) => inputRevision == null || Number(st.input_revision ?? inputRevision) === Number(inputRevision),
  );
  const byName = new Map(matching.map((st) => [String(st.stage || st.stage_name || "").toUpperCase(), st]));

  for (const name of stageOrder) {
    const rec = byName.get(name);
    const stStatus = String(rec?.status || "PENDING").toUpperCase();
    let stepClass = "stage-step";
    if (stStatus === "SUCCEEDED" || stStatus === "COMPLETED" || stStatus === "DONE") {
      stepClass += " is-done";
    } else if (stStatus === "RUNNING" || stStatus === "PROCESSING") {
      stepClass += " is-active";
    } else if (stStatus === "FAILED" || stStatus === "DEAD_LETTERED") {
      stepClass += " is-failed";
    }
    container.append(
      createEl(
        "div",
        { className: stepClass },
        createEl("strong", { text: stageLabelForReviewer(name) }),
        createEl("span", { className: "mono", text: stStatus }),
      ),
    );
  }
}

async function reprocessRun() {
  const sid = getId(state.selected);
  const runId = getRunId();
  if (!runId) return;
  try {
    $("reprocessRunBtn").disabled = true;
    show("reprocessProgressPanel", true);
    renderReprocessStages([], pick(state.run, "input_revision"));
    const res = await request(`/api/v1/runs/${encodeURIComponent(runId)}/reprocess`, {
      method: "POST",
      body: {},
      idempotencyKey: makeIdempotencyKey(),
    });
    msg("Đã gửi yêu cầu chạy lại pipeline…");
    const targetRunId = pick(res, "run_id") || runId;
    let tries = 0;
    while (tries < 45) {
      tries += 1;
      await new Promise((resolve) => setTimeout(resolve, 1000));
      const runInfo = await request(`/api/v1/runs/${encodeURIComponent(targetRunId)}`);
      const runStatus = String(pick(runInfo, "status") || "").toUpperCase();
      const inputRev = pick(runInfo, "input_revision");
      renderReprocessStages(runInfo.stages, inputRev);
      const deadLettered = arr(runInfo.stages).some(
        (x) =>
          Number(x.input_revision ?? inputRev) === Number(inputRev) &&
          String(x.status || "").toUpperCase() === "DEAD_LETTERED",
      );
      if (runStatus !== "PROCESSING" || deadLettered) {
        await loadQueue();
        await loadWorkspace(sid, { clean: false });
        return;
      }
    }
    msg("Pipeline vẫn đang PROCESSING sau 45 giây; hãy làm mới để kiểm tra lại.");
  } catch (err) {
    if (!err.conflict) {
      msg(`Chạy lại pipeline thất bại: ${err.message}`, "error");
    }
  } finally {
    $("reprocessRunBtn").disabled = false;
  }
}

/* --------------------------------------------------------------------------
 * Evidence Composer (Zero Deferred Fields — ChatGPT Condition #2)
 * -------------------------------------------------------------------------- */
function populateEvidenceSpanFields(startMs, endMs, previewText = "") {
  $("evidenceStartMs").value = startMs !== null && startMs !== undefined ? String(startMs) : "";
  $("evidenceEndMs").value = endMs !== null && endMs !== undefined ? String(endMs) : "";
  const preview = $("evidenceSelectionPreview");
  if (previewText) {
    preview.textContent = `Đoạn trích đang chọn: “${previewText}” (${formatMs(startMs)}–${formatMs(endMs)})`;
    preview.hidden = false;
  } else if (startMs !== null && endMs !== null) {
    preview.textContent = `Khoảng thời gian đã chọn: ${formatMs(startMs)}–${formatMs(endMs)}`;
    preview.hidden = false;
  } else {
    preview.textContent = "";
    preview.hidden = true;
  }
  validateEvidenceForm();
}

function updateAudioDurationWarning() {
  const warnEl = $("evidenceDurationWarning");
  const isAbsence = $("evidenceTypeSelect").value === "ABSENCE_OBSERVED";
  if (isAbsence) {
    warnEl.hidden = true;
    warnEl.textContent = "";
    return;
  }
  const asset = state.workspace?.audio_asset;
  const assetDur = Number(asset?.duration_ms ?? 0);
  const browserDur = audioDock.getDurationMs();

  if (asset && assetDur <= 0) {
    warnEl.textContent =
      "Cảnh báo AUDIO_DURATION_UNKNOWN: Tệp âm thanh chưa có thời lượng xác minh trên máy chủ (duration_ms <= 0). Lưu SPAN_DIRECT có thể bị từ chối (422).";
    warnEl.hidden = false;
    return;
  }
  if (asset && assetDur === 1000 && browserDur && browserDur > 1500) {
    warnEl.textContent =
      "Lưu ý thời lượng máy chủ đang là 1000ms trong khi audio dài hơn; minh chứng có end_ms > 1000ms có thể bị từ chối (422).";
    warnEl.hidden = false;
    return;
  }
  warnEl.hidden = true;
  warnEl.textContent = "";
}

function syncEvidenceTypeMode() {
  const isAbsence = $("evidenceTypeSelect").value === "ABSENCE_OBSERVED";
  $("evidenceStartMs").disabled = isAbsence;
  $("evidenceEndMs").disabled = isAbsence;
  $("evidenceStartMs").required = !isAbsence;
  $("evidenceEndMs").required = !isAbsence;
  $("evidenceCoverageScope").required = isAbsence;
  $("evidenceSpanFields").hidden = isAbsence;
  $("evidenceScopePresets").hidden = !isAbsence;
  if (isAbsence) {
    $("evidenceStartMs").value = "";
    $("evidenceEndMs").value = "";
    $("evidenceSelectionPreview").textContent = "";
    $("evidenceSelectionPreview").hidden = true;
  } else if (state.currentSelection) {
    populateEvidenceSpanFields(
      state.currentSelection.startMs,
      state.currentSelection.endMs,
      state.currentSelection.text,
    );
  }
  updateAudioDurationWarning();
  validateEvidenceForm();
}

function validateEvidenceForm() {
  const hint = $("evidenceValidationHint");
  const type = $("evidenceTypeSelect").value;
  const criterionId = $("evidenceCriterionSelect").value.trim();
  const isAbsence = type === "ABSENCE_OBSERVED";
  const hasRun = Boolean(getRunId());
  const locked = isSubmissionLocked();

  let reason = "";
  if (!hasRun) {
    reason = "Chưa có lượt chạy phân tích (run) để gắn minh chứng.";
  } else if (locked) {
    reason = "Bài nộp đang khoá hoặc đã công bố; cần mở lại trước khi thêm minh chứng.";
  } else if (!criterionId || !UUID_RE.test(criterionId)) {
    reason = "Vui lòng chọn một tiêu chí rubric hợp lệ.";
  } else if (isAbsence) {
    if (!$("evidenceCoverageScope").value.trim()) {
      reason = "Ghi nhận vắng mặt (ABSENCE_OBSERVED) bắt buộc nhập phạm vi quan sát.";
    }
  } else {
    const startRaw = $("evidenceStartMs").value;
    const endRaw = $("evidenceEndMs").value;
    const startMs = numberOrNull(startRaw);
    const endMs = numberOrNull(endRaw);
    const durMs = audioDock.getDurationMs();
    if (startRaw === "" || endRaw === "" || startMs === null || endMs === null) {
      reason = "Nhập đủ mốc bắt đầu và kết thúc (ms), hoặc bôi đen đoạn transcript.";
    } else if (startMs < 0 || endMs <= startMs) {
      reason = "Mốc kết thúc (ms) phải lớn hơn mốc bắt đầu (>= 0).";
    } else if (durMs !== null && durMs > 0 && endMs > durMs) {
      reason = `Mốc kết thúc (${endMs} ms) vượt quá thời lượng âm thanh (${durMs} ms).`;
    }
  }

  hint.textContent = reason;
  $("saveEvidenceBtn").disabled = Boolean(reason);
}

function renderEvidenceOptions(bucket) {
  const w = state.workspace || {};
  const criteria = arr(w.criteria);
  optionList(
    $("evidenceCriterionSelect"),
    criteria,
    (cr) => pick(cr, "title", "name", "criterion_key", "code") || "Tiêu chí",
    (cr) => getId(cr) || pick(cr, "criterion_id"),
    "-- Chọn tiêu chí rubric --",
  );

  const savedEv = bucket?.evidence;
  if (savedEv?.open) {
    $("evidenceTypeSelect").value = savedEv.type || "SPAN_DIRECT";
    if (savedEv.criterionId) $("evidenceCriterionSelect").value = savedEv.criterionId;
    $("evidenceStartMs").value = savedEv.startMs || "";
    $("evidenceEndMs").value = savedEv.endMs || "";
    $("evidenceCoverageScope").value = savedEv.coverageScope || "";
    if (savedEv.previewText) {
      $("evidenceSelectionPreview").textContent = savedEv.previewText;
      $("evidenceSelectionPreview").hidden = false;
    }
    show("evidenceForm", true);
    $("toggleEvidenceFormBtn").setAttribute("aria-expanded", "true");
  } else {
    show("evidenceForm", false);
    $("toggleEvidenceFormBtn").setAttribute("aria-expanded", "false");
    $("evidenceSelectionPreview").textContent = "";
    $("evidenceSelectionPreview").hidden = true;
    const selectedCriterionId = state.proposal ? pick(state.proposal, "criterion_id") : "";
    if (selectedCriterionId) {
      $("evidenceCriterionSelect").value = String(selectedCriterionId);
    }
  }
  syncEvidenceTypeMode();
}

function openEvidenceComposer({ type = "SPAN_DIRECT", selection = null, triggerEl = null } = {}) {
  state.lastDisclosureTrigger = triggerEl || $("toggleEvidenceFormBtn");
  $("evidenceTypeSelect").value = type;
  if (!$("evidenceCriterionSelect").value && state.proposal?.criterion_id) {
    $("evidenceCriterionSelect").value = String(state.proposal.criterion_id);
  }
  show("evidenceForm", true);
  $("toggleEvidenceFormBtn").setAttribute("aria-expanded", "true");
  syncEvidenceTypeMode();

  if (type === "SPAN_DIRECT" && selection) {
    populateEvidenceSpanFields(selection.startMs, selection.endMs, selection.text);
  }
  $("evidenceCriterionSelect").focus();
}

function closeEvidenceComposer() {
  const bucket = getDraftBucket();
  if (bucket) bucket.evidence = null;
  show("evidenceForm", false);
  $("toggleEvidenceFormBtn").setAttribute("aria-expanded", "false");
  if (state.lastDisclosureTrigger && typeof state.lastDisclosureTrigger.focus === "function") {
    state.lastDisclosureTrigger.focus();
  }
}

async function saveEvidence(event) {
  event.preventDefault();
  validateEvidenceForm();
  if ($("saveEvidenceBtn").disabled) return;

  const sid = getId(state.selected);
  const runId = getRunId();
  const isAbsence = $("evidenceTypeSelect").value === "ABSENCE_OBSERVED";
  const scopeRaw = $("evidenceCoverageScope").value.trim();

  const body = {
    evidence_type: $("evidenceTypeSelect").value,
    criterion_id: $("evidenceCriterionSelect").value,
    source_revision: Number(pick(state.run, "input_revision") || 1),
    word_ids: [],
    start_ms: isAbsence ? null : numberOrNull($("evidenceStartMs").value),
    end_ms: isAbsence ? null : numberOrNull($("evidenceEndMs").value),
    coverage_scope: scopeRaw || null,
  };

  try {
    $("saveEvidenceBtn").disabled = true;
    await request(`/api/v1/runs/${encodeURIComponent(runId)}/evidence`, {
      method: "POST",
      body,
    });
    const bucket = getDraftBucket(sid);
    if (bucket) bucket.evidence = null;
    hideSelectionToolbar();
    show("evidenceForm", false);
    $("toggleEvidenceFormBtn").setAttribute("aria-expanded", "false");
    msg("Đã lưu minh chứng vào lượt đánh giá.");
    await loadWorkspace(sid, { clean: false });
  } catch (err) {
    if (!err.conflict) {
      msg(`Không lưu được minh chứng: ${err.message}`, "error");
    }
    validateEvidenceForm();
  }
}

/* --------------------------------------------------------------------------
 * Rubric Rows, Evidence Excerpts, Inline Decision Controls & Publish Gate
 * -------------------------------------------------------------------------- */
function latestDecision(proposal) {
  if (!proposal) return null;
  const pid = String(getId(proposal) || pick(proposal, "proposal_id"));
  return (
    arr(state.workspace?.decisions)
      .filter((d) => String(pick(d, "proposal_id")) === pid)
      .sort(
        (a, b) =>
          Number(pick(b, "decision_revision", "revision") || 0) -
          Number(pick(a, "decision_revision", "revision") || 0),
      )[0] || null
  );
}

function proposalIsStale(proposal) {
  return (
    Boolean(proposal?.is_stale) ||
    String(pick(proposal, "status") || "").toUpperCase() === "STALE" ||
    state.stale
  );
}

function clearEvidenceCardHighlight() {
  for (const el of $("rubricCardsContainer").querySelectorAll(".evidence-item.is-evidence-highlight")) {
    el.classList.remove("is-evidence-highlight");
  }
}

function highlightEvidenceCard(evidenceId, append = false) {
  if (!append) clearEvidenceCardHighlight();
  if (!evidenceId) return;
  for (const el of $("rubricCardsContainer").querySelectorAll(
    `.evidence-item[data-evidence-id="${CSS.escape(String(evidenceId))}"]`,
  )) {
    el.classList.add("is-evidence-highlight");
  }
}

function highlightMatchingEvidenceCards(startMs, endMs) {
  clearEvidenceCardHighlight();
  if (startMs === null || endMs === null) return;
  for (const el of $("rubricCardsContainer").querySelectorAll(".evidence-item[data-start-ms][data-end-ms]")) {
    const es = numberOrNull(el.dataset.startMs);
    const ee = numberOrNull(el.dataset.endMs);
    if (es !== null && ee !== null && ee > startMs && es < endMs) {
      el.classList.add("is-evidence-highlight");
    }
  }
}

function selectCriterionById(criterionId) {
  const target = arr(state.workspace?.proposals).find(
    (p) => String(pick(p, "criterion_id")) === String(criterionId),
  );
  if (target) {
    selectProposal(target);
  }
}

function getCriterionBounds(criterion) {
  const minVal = numberOrNull(criterion?.min_value);
  const maxVal = numberOrNull(criterion?.max_value);
  return {
    min: minVal !== null ? minVal : 0,
    max: maxVal !== null ? maxVal : 10,
  };
}

function formatEvidenceItemLabel(ev, words, timingMode) {
  const type = String(pick(ev, "evidence_type") || "").toUpperCase();
  const st = numberOrNull(pick(ev, "audio_start_ms", "start_ms"));
  const en = numberOrNull(pick(ev, "audio_end_ms", "end_ms"));
  const isStale = Boolean(ev?.is_stale) || String(ev?.effective_status || "").toUpperCase() === "STALE";

  if (type === "ABSENCE_OBSERVED" || st === null) {
    const scope = val(pick(ev, "coverage_scope")).trim() || "Toàn phạm vi";
    return {
      prefix: "[Vắng mặt]",
      detail: scope,
      excerpt: "Quan sát vắng mặt — không có đoạn âm thanh",
      isStale,
      startMs: null,
      endMs: null,
      isAbsence: true,
    };
  }

  const timeRange = `${formatMs(st)}–${formatMs(en ?? st)}`;
  let excerpt = "";
  if (timingMode === "WORD_TIMING") {
    excerpt = deriveEvidenceExcerpt(words, st, en ?? st);
  }
  return {
    prefix: "[Trích đoạn]",
    detail: timeRange,
    excerpt: excerpt ? `“${excerpt}”` : `Khoảng âm thanh ${timeRange}`,
    isStale,
    startMs: st,
    endMs: en ?? st,
    isAbsence: false,
  };
}

function buildRationaleNode(proposal) {
  const status = String(pick(proposal, "status", "result") || "PROPOSED").toUpperCase();
  const rawRationale = val(pick(proposal, "rationale", "explanation")).trim();
  const pid = String(getId(proposal) || pick(proposal, "proposal_id") || "");

  if (status === "ABSTAINED") {
    const humanized = rawRationale ? formatProposalRationale(rawRationale) : "";
    const mapped = ABSTENTION_REASON_LABELS[rawRationale] || humanized || rawRationale;
    return createEl("p", {
      className: "rubric-level",
      text: mapped ? `Lý do từ chối đề xuất: ${mapped}` : "Hệ thống chưa đủ dữ liệu tin cậy để chấm tự động.",
    });
  }

  if (!rawRationale) return null;

  const formattedRationale = formatProposalRationale(rawRationale) || rawRationale;
  const limit = 165;
  const isLong = formattedRationale.length > limit;
  const expanded = state.rationaleExpanded.has(pid);
  const shownText = isLong && !expanded ? `${formattedRationale.slice(0, limit)}…` : formattedRationale;

  const wrap = createEl("div", { className: "rubric-level" });
  wrap.append(createEl("span", { text: `Lý do AI: ${shownText}` }));
  if (isLong) {
    wrap.append(
      document.createTextNode(" "),
      createEl("button", {
        className: "btn btn-sm btn-ghost",
        type: "button",
        text: expanded ? "Thu gọn" : "Xem thêm",
        on: {
          click: (event) => {
            event.stopPropagation();
            if (expanded) state.rationaleExpanded.delete(pid);
            else state.rationaleExpanded.add(pid);
            renderRubric();
          },
        },
      }),
    );
  }
  return wrap;
}

function applyInlineAction(proposal, action) {
  if (!proposal) return;
  selectProposal(proposal, { skipRender: true });
  const pid = String(getId(proposal) || pick(proposal, "proposal_id"));
  const bucket = getDraftBucket();
  $("decisionAction").value = action;
  if (bucket) {
    bucket.proposals[pid] = {
      action,
      finalValue: $("finalValueInput").value,
      reason: $("decisionReason").value,
      dirty: true,
    };
  }
  validateDecision();
  renderRubric();
  if (action === "OVERRIDE") {
    $("finalValueInput").focus();
  } else if (action === "REJECT") {
    $("decisionReason").focus();
  } else {
    $("saveDecisionBtn").focus();
  }
}

function renderRubric({ preserveConflictDrafts = false } = {}) {
  const container = $("rubricCardsContainer");
  clearNode(container);

  const w = state.workspace || {};
  const criteria = [...arr(w.criteria)].sort(
    (a, b) => Number(a.ordinal_position || 0) - Number(b.ordinal_position || 0),
  );
  const proposals = arr(w.proposals);
  const levels = arr(w.levels);
  const evidences = arr(w.evidences);
  const words = arr(state.transcript?.words);
  const reviewable = isSubmissionReviewable();

  const cachedMeta = state.queueMetaCache.get(String(getId(state.selected) || ""));
  const decided = cachedMeta ? cachedMeta.decidedCount : 0;
  setText(
    "rubricProgressSummary",
    `Tiến độ: ${decided}/${criteria.length} tiêu chí đã chốt · Rev ${val(pick(state.run, "input_revision") ?? "—")}`,
  );
  setText("tabRubricPanel", `Đánh giá Rubric (${criteria.length})`);

  if (!criteria.length) {
    container.append(createEl("p", { className: "empty-state", text: "Chưa có tiêu chí rubric cho bài nộp này." }));
    state.proposal = null;
    $("decisionForm").dataset.proposalId = "";
    validateDecision();
    return;
  }

  const currentPid = state.proposal ? String(getId(state.proposal) || pick(state.proposal, "proposal_id")) : "";
  const activeProposal =
    (currentPid && proposals.find((p) => String(getId(p) || pick(p, "proposal_id")) === currentPid)) ||
    proposals[0] ||
    null;
  const activePid = activeProposal ? String(getId(activeProposal) || pick(activeProposal, "proposal_id")) : "";

  for (const cr of criteria) {
    const cid = String(getId(cr) || pick(cr, "criterion_id"));
    const p = proposals.find((x) => String(pick(x, "criterion_id")) === cid) || null;
    const pid = p ? String(getId(p) || pick(p, "proposal_id")) : "";
    const isSelected = Boolean(pid && pid === activePid);
    const bounds = getCriterionBounds(cr);

    const status = String(pick(p, "status", "result") || "PROPOSED").toUpperCase();
    const isStale = p ? proposalIsStale(p) : false;
    const dec = p ? latestDecision(p) : null;
    const decAction = String(pick(dec, "action", "status") || "").toUpperCase();

    let displayStatus = p ? (isStale ? "STALE" : status) : "ABSTAINED";
    if (!isStale && decAction === "ACCEPT") displayStatus = "ACCEPTED";
    else if (!isStale && decAction === "OVERRIDE") displayStatus = "OVERRIDDEN";
    else if (!isStale && decAction === "REJECT") displayStatus = "REJECTED";

    const row = createEl("article", {
      className: `rubric-row${isSelected ? " is-selected" : ""}`,
      dataset: { criterionId: cid, proposalId: pid },
      attrs: { "aria-selected": isSelected ? "true" : "false" },
      on: {
        click: () => {
          if (p && !isSelected) {
            selectProposal(p);
          }
        },
      },
    });

    const critKey = pick(cr, "criterion_key", "code") || "";
    const weightPct = formatWeightPercent(pick(cr, "weight"));
    const headLeft = createEl(
      "div",
      {},
      createEl("span", {
        className: "hint mono",
        text: `${critKey ? `${critKey} · ` : ""}Trọng số ${weightPct}`,
      }),
      createEl("h3", { text: pick(cr, "title", "name", "criterion_key") || "Tiêu chí" }),
    );
    const badge = createEl("span", {
      className: `badge ${badgeClassFor(displayStatus)}`,
      text: reviewerStatusLabel(displayStatus),
      title: displayStatus,
    });
    row.append(createEl("div", { className: "rubric-row-head" }, headLeft, badge));

    const descText = val(pick(cr, "description")).trim();
    if (descText) {
      row.append(createEl("p", { className: "hint", text: descText }));
    }

    if (p) {
      const abst = status === "ABSTAINED";
      const proposedVal = pick(p, "proposed_value", "proposed_score", "score", "suggested_score");
      if (abst || proposedVal === null || proposedVal === undefined) {
        row.append(
          createEl("p", {
            className: "proposal-score",
            text: "AI chưa đủ căn cứ để đề xuất điểm (ABSTAINED)",
          }),
        );
      } else {
        row.append(
          createEl(
            "p",
            { className: "proposal-score" },
            "Đề xuất AI: ",
            createEl("strong", { className: "score-value", text: `${val(proposedVal)} / ${bounds.max}` }),
            " · Tin cậy: ",
            createEl("span", { className: "mono", text: formatConfidence(p.confidence) }),
            " · ",
            createEl("span", { className: "hint mono", text: `r${val(p.proposal_revision ?? 1)}` }),
          ),
        );
      }

      const rationaleNode = buildRationaleNode(p);
      if (rationaleNode) row.append(rationaleNode);
    } else {
      row.append(createEl("p", { className: "hint", text: "Chưa có đề xuất AI cho tiêu chí này." }));
    }

    const crLevels = levels
      .filter((lv) => String(pick(lv, "criterion_id")) === cid)
      .sort((a, b) => Number(a.ordinal_position || 0) - Number(b.ordinal_position || 0));
    if (crLevels.length) {
      const details = createEl("details", {
        className: "disclosure",
        on: { click: (e) => e.stopPropagation() },
      });
      details.append(
        createEl("summary", {
          text: `Thang điểm ${crLevels.length} mức (${bounds.min}–${bounds.max})`,
        }),
      );
      for (const lv of crLevels) {
        const descriptor = pick(lv, "descriptor", "description") || "Chưa có mô tả chi tiết.";
        details.append(
          createEl(
            "p",
            { className: "rubric-level" },
            createEl("strong", {
              text: `${val(pick(lv, "level_name", "level", "label"))} (${val(lv.score_min)}–${val(lv.score_max)}, mốc ${val(lv.score_points)})`,
            }),
            ` — ${descriptor}`,
          ),
        );
      }
      row.append(details);
    }

    const crEvidences = evidences.filter((ev) => String(pick(ev, "criterion_id")) === cid);
    const evWrap = createEl("div", { className: "evidence-list" });
    if (crEvidences.length) {
      for (const ev of crEvidences) {
        const info = formatEvidenceItemLabel(ev, words, state.timingMode);
        const evBtn = createEl("button", {
          className: "evidence-item",
          type: "button",
          dataset: {
            evidenceId: val(ev.id || ev.evidence_id),
            startMs: info.startMs !== null ? info.startMs : "",
            endMs: info.endMs !== null ? info.endMs : "",
          },
          on: {
            mouseenter: () => {
              if (!info.isAbsence) {
                highlightEvidenceOverlap($("transcriptContainer"), info.startMs, info.endMs);
                audioDock.highlightEvidence(ev.id || "");
              }
            },
            mouseleave: () => {
              clearEvidenceHighlight($("transcriptContainer"));
              audioDock.highlightEvidence("");
            },
            click: (event) => {
              event.stopPropagation();
              if (p) selectProposal(p);
              highlightEvidenceCard(ev.id || "");
              if (info.isAbsence) {
                msg(`Minh chứng vắng mặt: quan sát trên phạm vi ${info.detail} — không có đoạn trích âm thanh cụ thể.`);
              } else {
                highlightEvidenceOverlap($("transcriptContainer"), info.startMs, info.endMs);
                audioDock.highlightEvidence(ev.id || "");
                audioDock.seekTo(info.startMs, { autoPlay: false, reason: "evidence-item" });
              }
            },
          },
        });
        evBtn.append(
          createEl("span", { className: "mono", text: `${info.prefix} ${info.detail}` }),
          info.isStale ? createEl("span", { className: "pill b-stale", text: "STALE" }) : null,
          createEl("span", { text: `· ${info.excerpt}` }),
        );
        evWrap.append(evBtn);
      }
    } else {
      evWrap.append(
        createEl("span", {
          className: "hint",
          text: "Chưa có minh chứng — bôi chọn transcript hoặc bấm + Tạo minh chứng.",
        }),
      );
    }
    row.append(evWrap);

    if (dec) {
      const parts = [`Quyết định: ${reviewerStatusLabel(decAction)} (${decAction})`];
      if (dec.final_value !== null && dec.final_value !== undefined && dec.final_value !== "") {
        parts.push(`Điểm cuối: ${val(dec.final_value)}`);
      }
      if (val(dec.reason).trim()) {
        parts.push(val(dec.reason).trim());
      }
      row.append(createEl("p", { className: "decision-summary", text: parts.join(" · ") }));
    } else {
      row.append(createEl("p", { className: "decision-summary", text: "Chưa có quyết định của giảng viên." }));
    }

    if (p) {
      const abst = status === "ABSTAINED";
      const bucket = getDraftBucket();
      const draftAction = isSelected
        ? $("decisionAction").value
        : bucket?.proposals?.[pid]?.action || decAction || (abst ? "OVERRIDE" : "ACCEPT");

      const inlineActions = createEl("div", {
        className: "actions-row",
        attrs: { role: "group", "aria-label": `Chọn nhanh quyết định cho ${pick(cr, "title") || "tiêu chí"}` },
      });

      const actionSpecs = [
        { code: "ACCEPT", label: "Chấp nhận", disabled: abst || isStale || !reviewable },
        { code: "OVERRIDE", label: "Ghi đè", disabled: isStale || !reviewable },
        { code: "REJECT", label: "Từ chối", disabled: isStale || !reviewable },
      ];
      for (const spec of actionSpecs) {
        inlineActions.append(
          createEl("button", {
            className: "btn btn-sm",
            type: "button",
            text: spec.label,
            disabled: spec.disabled,
            dataset: { inlineAction: spec.code },
            attrs: { "aria-pressed": String(isSelected && draftAction === spec.code) },
            on: {
              click: (event) => {
                event.stopPropagation();
                applyInlineAction(p, spec.code);
              },
            },
          }),
        );
      }
      row.append(inlineActions);
    }

    container.append(row);
  }

  if (activeProposal) {
    selectProposal(activeProposal, { skipRender: true, preserveConflictDrafts });
  } else {
    state.proposal = null;
    $("decisionForm").dataset.proposalId = "";
    validateDecision();
  }
}

function selectProposal(proposal, { skipRender = false, preserveConflictDrafts = false } = {}) {
  state.proposal = proposal;
  const pid = proposal ? String(getId(proposal) || pick(proposal, "proposal_id")) : "";
  const form = $("decisionForm");
  form.dataset.proposalId = pid;

  const decisions = arr(state.workspace?.decisions).filter(
    (d) => String(pick(d, "proposal_id")) === pid,
  );
  const expectedRevision = decisions.reduce(
    (maxRev, d) => Math.max(maxRev, Number(pick(d, "decision_revision", "revision") || 0)),
    0,
  );
  form.dataset.expectedRevision = String(expectedRevision);

  const cr = arr(state.workspace?.criteria).find(
    (x) => String(getId(x) || pick(x, "criterion_id")) === String(pick(proposal, "criterion_id")),
  );
  const crTitle = pick(cr, "title", "name", "criterion_key") || "Tiêu chí";
  const bounds = getCriterionBounds(cr);
  $("finalValueInput").min = String(bounds.min);
  $("finalValueInput").max = String(bounds.max);
  $("finalValueInput").step = "0.01";
  setText("finalValueLabel", `Điểm cuối (${bounds.min}–${bounds.max})`);
  setText("selectedProposalHint", `Đang chọn: ${crTitle} · Đề xuất r${val(proposal?.proposal_revision ?? 1)}`);

  const dec = latestDecision(proposal);
  const bucket = getDraftBucket();
  const draft = bucket?.proposals?.[pid];
  const isAbstained = String(pick(proposal, "status", "result") || "").toUpperCase() === "ABSTAINED";

  if (draft) {
    $("decisionAction").value = draft.action || (isAbstained ? "OVERRIDE" : "ACCEPT");
    $("finalValueInput").value = val(draft.finalValue);
    $("decisionReason").value = val(draft.reason);
  } else if (dec) {
    $("decisionAction").value = String(pick(dec, "action", "status") || "ACCEPT").toUpperCase();
    $("finalValueInput").value = dec.final_value != null ? String(dec.final_value) : "";
    $("decisionReason").value = val(dec.reason);
  } else {
    $("decisionAction").value = isAbstained ? "OVERRIDE" : "ACCEPT";
    $("finalValueInput").value = "";
    $("decisionReason").value = "";
  }

  const compareEl = $("decisionConflictComparison");
  if (preserveConflictDrafts && state.conflictBaseline?.proposalId === pid && draft?.dirty) {
    const serverDesc = dec
      ? `${reviewerStatusLabel(dec.action)} (${dec.final_value ?? "—"})${dec.reason ? `: ${dec.reason}` : ""}`
      : "Chưa có quyết định";
    const draftDesc = `${reviewerStatusLabel(draft.action)} (${draft.finalValue || "—"})${draft.reason ? `: ${draft.reason}` : ""}`;
    compareEl.textContent = `Đối chiếu xung đột — Máy chủ: [${serverDesc}] · Bản nháp của bạn: [${draftDesc}]`;
    compareEl.hidden = false;
  } else {
    compareEl.hidden = true;
    compareEl.textContent = "";
  }

  validateDecision();
  validatePublish();
  if (!skipRender) {
    renderRubric({ preserveConflictDrafts });
  }
}

function validateDecision() {
  const p = state.proposal;
  const actionEl = $("decisionAction");
  const action = actionEl.value;
  const reason = $("decisionReason").value.trim();
  const fvRaw = $("finalValueInput").value;
  const fvNum = Number(fvRaw);
  const cr = p
    ? arr(state.workspace?.criteria).find(
        (x) => String(getId(x) || pick(x, "criterion_id")) === String(pick(p, "criterion_id")),
      )
    : null;
  const bounds = getCriterionBounds(cr);

  const isAbstained = String(pick(p, "status", "result") || "").toUpperCase() === "ABSTAINED";
  const isStale = p ? proposalIsStale(p) : false;
  const reviewable = isSubmissionReviewable();

  const acceptOption = actionEl.querySelector('option[value="ACCEPT"]');
  if (acceptOption) {
    acceptOption.disabled = !p || isAbstained || isStale || !reviewable;
  }
  if (isAbstained && action === "ACCEPT") {
    actionEl.value = "OVERRIDE";
  }

  const resolvedAction = actionEl.value;
  show("overrideField", resolvedAction === "OVERRIDE");

  let lockHint = "";
  if (!p || !$("decisionForm").dataset.proposalId) {
    lockHint = "Chọn một tiêu chí có đề xuất để ghi nhận quyết định.";
  } else if (!reviewable) {
    const st = getSubmissionStatus();
    lockHint =
      st === "FINALIZED"
        ? "Bài nộp đã công bố (FINALIZED). Bấm Mở lại bài nộp trước khi sửa quyết định."
        : `Trạng thái hiện tại (${reviewerStatusLabel(st)}) chưa cho phép lưu quyết định.`;
  } else if (isStale) {
    lockHint = "Đề xuất đang STALE (BR-11) — cần chạy lại pipeline trước khi quyết định.";
  } else if (resolvedAction === "ACCEPT" && isAbstained) {
    lockHint = "AI chưa đủ căn cứ (ABSTAINED) — bắt buộc Ghi đè điểm hoặc Từ chối.";
  } else if (resolvedAction === "REJECT" && !reason) {
    lockHint = "Nhập lý do bắt buộc khi Từ chối đề xuất.";
  } else if (resolvedAction === "OVERRIDE") {
    if (fvRaw === "" || !Number.isFinite(fvNum) || fvNum < bounds.min || fvNum > bounds.max) {
      lockHint = `Nhập điểm cuối hợp lệ trong khoảng ${bounds.min}–${bounds.max}.`;
    } else if (!reason) {
      lockHint = "Nhập lý do bắt buộc khi Ghi đè điểm.";
    }
  }

  setText("decisionLockHint", lockHint);
  $("saveDecisionBtn").disabled = Boolean(lockHint);

  for (const btn of $("rubricCardsContainer").querySelectorAll(".rubric-row.is-selected [data-inline-action]")) {
    btn.setAttribute("aria-pressed", String(btn.dataset.inlineAction === resolvedAction));
  }
}

async function saveDecision(event) {
  event.preventDefault();
  validateDecision();
  if ($("saveDecisionBtn").disabled) return;

  const sid = getId(state.selected);
  const pid = $("decisionForm").dataset.proposalId;
  const action = $("decisionAction").value;
  const expectedRevision = Number($("decisionForm").dataset.expectedRevision || 0);

  try {
    $("saveDecisionBtn").disabled = true;
    await request(`/api/v1/proposals/${encodeURIComponent(pid)}/reviews`, {
      method: "POST",
      body: {
        expected_revision: expectedRevision,
        action,
        reason: $("decisionReason").value.trim() || null,
        final_value: action === "OVERRIDE" ? Number($("finalValueInput").value) : null,
      },
    });
    const bucket = getDraftBucket(sid);
    if (bucket) delete bucket.proposals[pid];
    state.conflictBaseline = null;
    msg("Đã lưu quyết định của giảng viên.");
    await loadWorkspace(sid, { clean: false });
  } catch (err) {
    if (!err.conflict) {
      msg(`Không lưu được quyết định: ${err.message}`, "error");
    }
    validateDecision();
  }
}

function hasValidPublishDecision(proposal) {
  const dec = latestDecision(proposal);
  const action = String(pick(dec, "action", "status") || "").toUpperCase();
  const abst = String(pick(proposal, "status", "result") || "").toUpperCase() === "ABSTAINED";
  if (!dec || proposalIsStale(proposal)) return false;
  if (abst) {
    return action === "OVERRIDE" && dec.final_value !== null && dec.final_value !== undefined;
  }
  return action === "ACCEPT" || action === "OVERRIDE";
}

function validatePublish() {
  const s = state.workspace?.submission || state.selected || {};
  const status = getSubmissionStatus(s);
  const criteria = arr(state.workspace?.criteria);
  const proposals = arr(state.workspace?.proposals);

  const reviewableOk = ["READY_FOR_REVIEW", "IN_REVIEW"].includes(status);
  const proposalsOk =
    criteria.length > 0 &&
    proposals.length >= criteria.length &&
    criteria.every((cr) => {
      const cid = String(getId(cr) || pick(cr, "criterion_id"));
      const p = proposals.find((x) => String(pick(x, "criterion_id")) === cid);
      return Boolean(p) && !proposalIsStale(p);
    });
  const decisionsOk =
    criteria.length > 0 &&
    criteria.every((cr) => {
      const cid = String(getId(cr) || pick(cr, "criterion_id"));
      const p = proposals.find((x) => String(pick(x, "criterion_id")) === cid);
      return Boolean(p) && hasValidPublishDecision(p);
    });
  const runOk = Boolean(state.run && pick(state.run, "rubric_revision_id"));

  const list = $("publishChecklist");
  clearNode(list);
  const checks = [
    { ok: reviewableOk, text: `Trạng thái bài nộp hợp lệ (${reviewerStatusLabel(status)})` },
    { ok: proposalsOk, text: "Không có đề xuất STALE và đủ đề xuất cho mọi tiêu chí" },
    { ok: decisionsOk, text: "Mọi tiêu chí đã chốt ACCEPT hoặc OVERRIDE (ABSTAINED phải OVERRIDE)" },
  ];
  for (const item of checks) {
    list.append(createEl("li", { text: `${item.ok ? "✓" : "○"} ${item.text}` }));
  }

  $("finalizeBtn").disabled = !(reviewableOk && proposalsOk && decisionsOk && runOk);
}

function buildPublishSummary() {
  const w = state.workspace || {};
  const criteria = arr(w.criteria);
  const proposals = arr(w.proposals);
  const reports = arr(w.reports);
  const nextVersion =
    reports.reduce((maxV, r) => Math.max(maxV, Number(pick(r, "report_version", "version") || 0)), 0) + 1;

  let weightedSum = 0;
  let weightTotal = 0;
  const parts = [];

  for (const cr of criteria) {
    const cid = String(getId(cr) || pick(cr, "criterion_id"));
    const p = proposals.find((x) => String(pick(x, "criterion_id")) === cid);
    const dec = p ? latestDecision(p) : null;
    const action = String(pick(dec, "action", "status") || "");
    const score = dec?.final_value != null ? Number(dec.final_value) : numberOrNull(pick(p, "proposed_value"));
    const wNorm = normalizeWeight(pick(cr, "weight"));
    if (score !== null && Number.isFinite(score) && wNorm > 0) {
      weightedSum += score * wNorm;
      weightTotal += wNorm;
    }
    parts.push(`${pick(cr, "title", "criterion_key") || cid}: ${score ?? "—"} [${action || "—"}]`);
  }

  const weightedPreview = weightTotal > 0 ? (weightedSum / weightTotal).toFixed(2) : "—";
  const studentCode = pick(w.submission, "student_id", "student_code") || "Sinh viên";
  setText(
    "finalizeConfirmSummary",
    `Sinh viên: ${studentCode} · Phiên bản dự kiến: v${nextVersion} · Input rev: ${val(
      pick(state.run, "input_revision") ?? "—",
    )} · Điểm quy đổi tham khảo: ${weightedPreview} | ${parts.join(" ; ")}`,
  );
}

async function publishReport() {
  if ($("finalizeBtn").disabled) return;
  const sid = getId(state.selected);
  const key = state.pendingPublishKey || makeIdempotencyKey();
  state.pendingPublishKey = key;

  try {
    $("confirmPublishBtn").disabled = true;
    $("cancelPublishBtn").disabled = true;
    $("confirmPublishBtn").textContent = "Đang tạo & kiểm định báo cáo…";
    const res = await request(`/api/v1/submissions/${encodeURIComponent(sid)}/reports/publish`, {
      method: "POST",
      body: {
        expected_revision: Number(state.run.input_revision),
        run_id: getRunId(),
        rubric_revision_id: state.run.rubric_revision_id,
      },
      idempotencyKey: key,
    });
    state.pendingPublishKey = null;
    const version = pick(res, "version", "report_version") || "latest";
    window.location.assign(
      `/report?submission_id=${encodeURIComponent(sid)}&version=${encodeURIComponent(version)}`,
    );
  } catch (err) {
    if (!err.conflict) {
      msg(`Công bố báo cáo thất bại: ${err.message}`, "error");
    }
    $("confirmPublishBtn").disabled = false;
    $("cancelPublishBtn").disabled = false;
    $("confirmPublishBtn").textContent = "Xác nhận công bố";
  }
}

async function reopenSubmission() {
  const sid = getId(state.selected);
  if (!sid) return;
  try {
    $("confirmReopenBtn").disabled = true;
    await request(`/api/v1/submissions/${encodeURIComponent(sid)}/reopen`, {
      method: "POST",
      body: {},
    });
    show("reopenConfirmPanel", false);
    msg("Đã mở lại bài nộp sang trạng thái Đang chấm (IN_REVIEW).");
    await loadQueue();
    await loadWorkspace(sid, { clean: false });
  } catch (err) {
    msg(`Không mở lại được bài nộp: ${err.message}`, "error");
  } finally {
    $("confirmReopenBtn").disabled = false;
  }
}

/* --------------------------------------------------------------------------
 * Secondary QA Feedback Tab
 * -------------------------------------------------------------------------- */
function switchRightTab(tabName) {
  state.activeRightTab = tabName === "qa" ? "qa" : "rubric";
  const isRubric = state.activeRightTab === "rubric";
  $("tabRubricPanel").setAttribute("aria-pressed", String(isRubric));
  $("tabRubricPanel").setAttribute("aria-selected", String(isRubric));
  $("tabQaPanel").setAttribute("aria-pressed", String(!isRubric));
  $("tabQaPanel").setAttribute("aria-selected", String(!isRubric));
  $("rubricTabPanel").hidden = !isRubric;
  $("qaTabPanel").hidden = isRubric;
}

function populateFeedbackEnums() {
  optionList(
    $("feedbackStage"),
    FEEDBACK_STAGES,
    (x) => x.label,
    (x) => x.value,
    "— Chọn giai đoạn —",
  );
  optionList(
    $("feedbackErrorType"),
    FEEDBACK_ERROR_TYPES,
    (x) => x.label,
    (x) => x.value,
    "— Chọn loại sai lệch —",
  );

  const isAdmin = session.me.role === "ADMIN";
  for (const opt of $("feedbackStatus").options) {
    if (opt.value === "ADJUDICATED" || opt.value === "EXCLUDED") {
      opt.disabled = !isAdmin;
    }
  }
  if (!isAdmin) {
    $("feedbackStatus").value = "REVIEWED";
    show("feedbackRoleHint", true);
  } else {
    show("feedbackRoleHint", false);
  }
}

function renderFeedback(bucket) {
  const w = state.workspace || {};
  const events = arr(w.feedback_events);
  const annotations = arr(w.feedback_annotations);
  const criteria = arr(w.criteria);

  const annotatedIds = new Set(
    annotations
      .filter((a) => String(pick(a, "verification_status") || "").toUpperCase() !== "RAW")
      .map((a) => String(pick(a, "feedback_event_id", "event_id"))),
  );
  const unreviewedCount = events.filter((ev) => !annotatedIds.has(String(getId(ev) || pick(ev, "event_id")))).length;
  setText("tabQaPanel", unreviewedCount > 0 ? `Hậu kiểm QA (${unreviewedCount})` : "Hậu kiểm QA");

  const list = $("feedbackList");
  clearNode(list);
  if (!annotations.length) {
    list.append(createEl("p", { className: "empty-state", text: "Chưa có ghi nhận hậu kiểm nào." }));
  } else {
    for (const ann of annotations) {
      const status = String(pick(ann, "verification_status") || "").toUpperCase();
      const stage = val(pick(ann, "stage"));
      const errType = val(pick(ann, "error_type"));
      const rev = pick(ann, "annotation_revision", "revision");
      const card = createEl("div", { className: "band-well" });
      card.append(
        createEl(
          "div",
          { className: "queue-item-head" },
          createEl("span", { className: `badge ${badgeClassFor(status)}`, text: reviewerStatusLabel(status) }),
          createEl("span", { className: "hint mono", text: rev != null ? `r${rev}` : "" }),
        ),
        stage || errType
          ? createEl("p", {
              className: "hint",
              text: [stage, errType, val(pick(ann, "reason_code"))].filter(Boolean).join(" · "),
            })
          : null,
        createEl("p", {
          className: "decision-summary",
          text: val(pick(ann, "reviewer_comment")) || "Không có nhận xét thêm.",
        }),
      );
      list.append(card);
    }
  }

  optionList(
    $("feedbackEventSelect"),
    events,
    (ev) => formatFeedbackEventLabel(ev, criteria),
    (ev) => getId(ev) || pick(ev, "event_id"),
    events.length ? null : "Chưa có sự kiện phản hồi AI/GV",
  );

  if (bucket?.feedback) {
    if (bucket.feedback.eventId) $("feedbackEventSelect").value = bucket.feedback.eventId;
    if (bucket.feedback.status && (session.me.role === "ADMIN" || bucket.feedback.status === "REVIEWED")) {
      $("feedbackStatus").value = bucket.feedback.status;
    }
    $("feedbackStage").value = bucket.feedback.stage || "";
    $("feedbackErrorType").value = bucket.feedback.errorType || "";
    $("feedbackReasonCode").value = bucket.feedback.reasonCode || "";
    $("feedbackComment").value = bucket.feedback.comment || "";
  } else {
    $("feedbackReasonCode").value = "";
    $("feedbackComment").value = "";
  }

  syncFeedbackExpectedRevision();
  validateFeedbackForm();
}

function syncFeedbackExpectedRevision() {
  const eventId = $("feedbackEventSelect").value;
  const annotations = arr(state.workspace?.feedback_annotations).filter(
    (a) => String(pick(a, "feedback_event_id", "event_id")) === String(eventId),
  );
  const maxRev = annotations.reduce(
    (m, a) => Math.max(m, Number(pick(a, "revision", "annotation_revision") || 0)),
    0,
  );
  $("feedbackForm").dataset.expectedRevision = String(maxRev);
}

function validateFeedbackForm() {
  const eventId = $("feedbackEventSelect").value;
  const status = $("feedbackStatus").value;
  const errorType = $("feedbackErrorType").value;
  const comment = $("feedbackComment").value.trim();
  const isAdmin = session.me.role === "ADMIN";
  const needsComment = status === "EXCLUDED" || errorType === "OTHER";

  setText(
    "feedbackCommentLabel",
    needsComment ? "Nhận xét hậu kiểm (Bắt buộc)" : "Nhận xét hậu kiểm",
  );

  let reason = "";
  if (!eventId) {
    reason = "Chưa có sự kiện phản hồi để hậu kiểm.";
  } else if (!isAdmin && (status === "ADJUDICATED" || status === "EXCLUDED")) {
    reason = "Chỉ Quản trị viên (ADMIN) mới có quyền xác nhận ADJUDICATED hoặc EXCLUDED.";
  } else if (needsComment && !comment) {
    reason = "Bắt buộc nhập nhận xét khi chọn EXCLUDED hoặc loại sai lệch OTHER.";
  }

  setText("feedbackValidationHint", reason);
  $("saveFeedbackBtn").disabled = Boolean(reason);
}

async function saveFeedback(event) {
  event.preventDefault();
  validateFeedbackForm();
  if ($("saveFeedbackBtn").disabled) return;

  const sid = getId(state.selected);
  const eventId = $("feedbackEventSelect").value;
  const expectedRevision = Number($("feedbackForm").dataset.expectedRevision || 0);

  try {
    $("saveFeedbackBtn").disabled = true;
    await request(`/api/v1/feedback-events/${encodeURIComponent(eventId)}/annotations`, {
      method: "POST",
      body: {
        expected_revision: expectedRevision,
        verification_status: $("feedbackStatus").value,
        stage: $("feedbackStage").value || null,
        error_type: $("feedbackErrorType").value || null,
        reason_code: $("feedbackReasonCode").value.trim() || null,
        reviewer_comment: $("feedbackComment").value.trim() || null,
      },
    });
    const bucket = getDraftBucket(sid);
    if (bucket) bucket.feedback = null;
    msg("Đã lưu ghi nhận hậu kiểm QA.");
    await loadWorkspace(sid, { clean: false });
  } catch (err) {
    if (!err.conflict) {
      msg(`Không lưu được hậu kiểm QA: ${err.message}`, "error");
    }
    validateFeedbackForm();
  }
}

/* --------------------------------------------------------------------------
 * Event Listeners & Keyboard Shortcuts
 * -------------------------------------------------------------------------- */
function isEditableTarget(el) {
  if (!el) return false;
  const tag = String(el.tagName || "").toUpperCase();
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

function isInteractiveControl(el) {
  if (!el) return false;
  if (isEditableTarget(el)) return true;
  const tag = String(el.tagName || "").toUpperCase();
  if (tag === "BUTTON" || tag === "A" || tag === "SUMMARY") return true;
  return Boolean(el.closest?.(".transcript-token, .transcript-segment, button, a, summary"));
}

function moveQueueSelection(delta) {
  const rows = getFilteredQueue();
  if (!rows.length) return;
  const activeId = String(getId(state.selected) || "");
  const idx = rows.findIndex((item) => String(getId(item)) === activeId);
  const nextIdx = idx < 0 ? 0 : Math.max(0, Math.min(rows.length - 1, idx + delta));
  const targetId = String(getId(rows[nextIdx]) || "");
  if (targetId && targetId !== activeId) {
    selectQueueSubmission(targetId);
    const btn = $("queueList").querySelector(`.queue-item[data-submission-id="${CSS.escape(targetId)}"]`);
    btn?.focus();
  }
}

function setupListeners() {
  if (session.me.role === "ADMIN") {
    $("adminStudentLink").hidden = false;
  } else {
    $("adminStudentLink")?.remove();
  }
  setText("reviewerIdentity", pick(session.me, "email", "subject") || "Giảng viên");

  $("logoutBtn").addEventListener("click", () => {
    audioDock.destroy();
    clearSession();
    window.location.assign("/login");
  });

  $("toggleQueueRailBtn")?.addEventListener("click", () => {
    state.lastDrawerTrigger = $("toggleQueueRailBtn");
    toggleQueueRail();
  });
  $("mobileQueueToggleBtn")?.addEventListener("click", () => {
    state.lastDrawerTrigger = $("mobileQueueToggleBtn");
    toggleQueueRail();
  });
  $("closeQueueDrawerBtn")?.addEventListener("click", () => {
    if (state.drawerOpen) {
      closeDrawerIfCompact(true);
    } else {
      $("toggleQueueRailBtn")?.focus();
    }
  });
  $("drawerScrim").addEventListener("click", () => closeDrawerIfCompact(false));

  $("queueSearchInput").addEventListener("input", renderQueue);
  $("queueStatusFilter").addEventListener("change", renderQueue);
  $("refreshQueueBtn").addEventListener("click", loadQueue);

  $("reloadLatestBtn").addEventListener("click", () => {
    const sid = getId(state.selected);
    if (sid) {
      loadWorkspace(sid, { clean: false, preserveConflictDrafts: true });
    } else {
      loadQueue();
    }
  });
  $("dismissConflictBtn").addEventListener("click", () => show("conflictBanner", false));

  $("tabRawTranscript").addEventListener("click", () => {
    state.transcriptMode = "raw";
    renderTranscript();
  });
  $("tabCorrectedTranscript").addEventListener("click", () => {
    state.transcriptMode = "corrected";
    renderTranscript();
  });
  $("toggleEvidenceOnlyBtn").addEventListener("click", () => {
    state.evidenceFilterOnly = !state.evidenceFilterOnly;
    renderTranscript();
  });

  $("toggleEditTranscriptBtn").addEventListener("click", () => {
    const nextOpen = $("transcriptEditPanel").hidden;
    state.lastDisclosureTrigger = $("toggleEditTranscriptBtn");
    show("transcriptEditPanel", nextOpen);
    $("toggleEditTranscriptBtn").setAttribute("aria-expanded", String(nextOpen));
    if (nextOpen) $("correctedTextInput").focus();
  });
  $("cancelEditTranscriptBtn").addEventListener("click", () => {
    show("transcriptEditPanel", false);
    $("toggleEditTranscriptBtn").setAttribute("aria-expanded", "false");
    $("toggleEditTranscriptBtn").focus();
  });
  $("correctedTextInput").addEventListener("input", () => {
    rememberCurrentDrafts();
    validateTranscriptEdit();
  });
  $("saveTranscriptCorrectionBtn").addEventListener("click", saveTranscriptCorrection);
  $("reprocessRunBtn").addEventListener("click", reprocessRun);

  $("toggleEvidenceFormBtn").addEventListener("click", () => {
    if ($("evidenceForm").hidden) {
      openEvidenceComposer({
        type: "SPAN_DIRECT",
        selection: state.currentSelection,
        triggerEl: $("toggleEvidenceFormBtn"),
      });
    } else {
      closeEvidenceComposer();
    }
  });
  $("attachSelectionEvidenceBtn").addEventListener("click", () => {
    openEvidenceComposer({
      type: "SPAN_DIRECT",
      selection: state.currentSelection,
      triggerEl: $("attachSelectionEvidenceBtn"),
    });
  });
  $("clearSelectionBtn").addEventListener("click", hideSelectionToolbar);
  $("cancelEvidenceBtn").addEventListener("click", closeEvidenceComposer);

  $("evidenceTypeSelect").addEventListener("change", () => {
    syncEvidenceTypeMode();
    rememberCurrentDrafts();
  });
  $("evidenceCriterionSelect").addEventListener("change", () => {
    validateEvidenceForm();
    rememberCurrentDrafts();
  });
  $("evidenceStartMs").addEventListener("input", () => {
    validateEvidenceForm();
    rememberCurrentDrafts();
  });
  $("evidenceEndMs").addEventListener("input", () => {
    validateEvidenceForm();
    rememberCurrentDrafts();
  });
  $("evidenceCoverageScope").addEventListener("input", () => {
    validateEvidenceForm();
    rememberCurrentDrafts();
  });
  for (const presetBtn of document.querySelectorAll("[data-scope-preset]")) {
    presetBtn.addEventListener("click", () => {
      $("evidenceCoverageScope").value = presetBtn.dataset.scopePreset || "";
      validateEvidenceForm();
      rememberCurrentDrafts();
    });
  }
  $("evidenceForm").addEventListener("submit", saveEvidence);

  $("tabRubricPanel").addEventListener("click", () => switchRightTab("rubric"));
  $("tabQaPanel").addEventListener("click", () => switchRightTab("qa"));

  $("decisionAction").addEventListener("change", () => {
    validateDecision();
    rememberCurrentDrafts();
  });
  $("finalValueInput").addEventListener("input", () => {
    validateDecision();
    rememberCurrentDrafts();
  });
  $("decisionReason").addEventListener("input", () => {
    validateDecision();
    rememberCurrentDrafts();
  });
  $("decisionForm").addEventListener("submit", saveDecision);

  $("finalizeBtn").addEventListener("click", () => {
    if ($("finalizeBtn").disabled) return;
    state.lastDisclosureTrigger = $("finalizeBtn");
    state.pendingPublishKey = makeIdempotencyKey();
    buildPublishSummary();
    show("finalizeConfirmPanel", true);
    $("confirmPublishBtn").focus();
  });
  $("cancelPublishBtn").addEventListener("click", () => {
    state.pendingPublishKey = null;
    show("finalizeConfirmPanel", false);
    $("finalizeBtn").focus();
  });
  $("confirmPublishBtn").addEventListener("click", publishReport);

  $("reopenSubmissionBtn").addEventListener("click", () => {
    state.lastDisclosureTrigger = $("reopenSubmissionBtn");
    show("reopenConfirmPanel", true);
    $("confirmReopenBtn").focus();
  });
  $("cancelReopenBtn").addEventListener("click", () => {
    show("reopenConfirmPanel", false);
    $("reopenSubmissionBtn").focus();
  });
  $("confirmReopenBtn").addEventListener("click", reopenSubmission);

  $("feedbackEventSelect").addEventListener("change", () => {
    syncFeedbackExpectedRevision();
    validateFeedbackForm();
  });
  $("feedbackStatus").addEventListener("change", () => {
    validateFeedbackForm();
    rememberCurrentDrafts();
  });
  $("feedbackStage").addEventListener("change", rememberCurrentDrafts);
  $("feedbackErrorType").addEventListener("change", () => {
    validateFeedbackForm();
    rememberCurrentDrafts();
  });
  $("feedbackReasonCode").addEventListener("input", rememberCurrentDrafts);
  $("feedbackComment").addEventListener("input", () => {
    validateFeedbackForm();
    rememberCurrentDrafts();
  });
  $("feedbackForm").addEventListener("submit", saveFeedback);

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (state.drawerOpen) {
        closeDrawerIfCompact(true);
        return;
      }
      if (!$("finalizeConfirmPanel").hidden) {
        state.pendingPublishKey = null;
        show("finalizeConfirmPanel", false);
        $("finalizeBtn").focus();
        return;
      }
      if (!$("reopenConfirmPanel").hidden) {
        show("reopenConfirmPanel", false);
        $("reopenSubmissionBtn").focus();
        return;
      }
      if (!$("evidenceForm").hidden) {
        closeEvidenceComposer();
        return;
      }
      if (!$("transcriptEditPanel").hidden) {
        show("transcriptEditPanel", false);
        $("toggleEditTranscriptBtn").setAttribute("aria-expanded", "false");
        $("toggleEditTranscriptBtn").focus();
        return;
      }
      if (!$("selectionToolbar").hidden) {
        hideSelectionToolbar();
      }
      return;
    }

    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "b") {
      event.preventDefault();
      toggleQueueRail();
      return;
    }

    if (event.altKey && event.key === "ArrowLeft" && !isEditableTarget(event.target)) {
      event.preventDefault();
      audioDock.nudge(-5000);
      return;
    }
    if (event.altKey && event.key === "ArrowRight" && !isEditableTarget(event.target)) {
      event.preventDefault();
      audioDock.nudge(5000);
      return;
    }

    if (isEditableTarget(event.target) || event.ctrlKey || event.metaKey || event.altKey) {
      return;
    }

    if (
      (event.key === "ArrowUp" || event.key === "ArrowDown") &&
      $("queueRail").contains(event.target)
    ) {
      event.preventDefault();
      moveQueueSelection(event.key === "ArrowDown" ? 1 : -1);
      return;
    }

    const lower = event.key.toLowerCase();
    if (event.key === "[") {
      event.preventDefault();
      toggleQueueRail();
    } else if (lower === "k" || (event.key === " " && !isInteractiveControl(event.target))) {
      event.preventDefault();
      const nowPlaying = audioDock.togglePlay();
      msg(nowPlaying ? "Đang phát âm thanh." : "Đã tạm dừng âm thanh.");
    } else if (lower === "j") {
      event.preventDefault();
      audioDock.nudge(-5000);
    } else if (lower === "l") {
      event.preventDefault();
      audioDock.nudge(5000);
    } else if (lower === "r") {
      event.preventDefault();
      state.transcriptMode = state.transcriptMode === "raw" ? "corrected" : "raw";
      renderTranscript();
    } else if (lower === "e" && state.currentSelection) {
      event.preventDefault();
      openEvidenceComposer({
        type: "SPAN_DIRECT",
        selection: state.currentSelection,
        triggerEl: $("attachSelectionEvidenceBtn"),
      });
    }
  });
}

populateFeedbackEnums();
setupListeners();

(async () => {
  await loadQueue();
  const params = new URLSearchParams(window.location.search);
  const requestedId = params.get("submission_id");
  if (requestedId) {
    await loadWorkspace(requestedId, { clean: false });
  } else if (state.queue[0]) {
    await loadWorkspace(getId(state.queue[0]), { clean: false });
  } else {
    renderTranscript();
    renderRubric();
    validatePublish();
    msg("Chưa có bài nộp nào trong hàng đợi.");
  }
})();
