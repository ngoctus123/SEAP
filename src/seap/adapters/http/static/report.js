import { apiRequest, clearNode, createEl, requireRole } from "./api_client.js";
import { renderLocalizedReportSnapshot, verifySnapshotSha256 } from "./components/report_parser.js";
import { displayDate } from "./lib/formatters.js";

const session = requireRole(["STUDENT", "INSTRUCTOR", "ADMIN"]);
if (!session) throw new Error("Authentication required");

const $ = (id) => document.getElementById(id);
const picker = $("submissionPicker");
const switcher = $("versionSwitcher");
const sheet = $("reportSheet");
const errorBox = $("reportError");
const latestBadge = $("latestStatusBadge");
const hashBadge = $("hashVerifiedBadge");
const provenanceDetails = $("provenanceDetails");

let reportRows = [];
let activeSnapshot = "";
let activeRow = null;
let latestVersionTarget = null;

function setError(message) {
  errorBox.textContent = message || "";
  errorBox.hidden = !message;
}

function setPill(el, text, className) {
  el.textContent = text;
  el.className = `pill ${className}`;
}

function updateBackLink(submissionId) {
  if (session.me.role === "STUDENT") {
    $("backWorkspaceLink").href = "/student";
  } else if (submissionId) {
    $("backWorkspaceLink").href = `/reviewer?submission_id=${encodeURIComponent(submissionId)}`;
  } else {
    $("backWorkspaceLink").href = "/reviewer";
  }
}

function formatSubmissionOptionLabel(item, fallbackId = "") {
  const student = item?.student_id || item?.student_code || item?.student_name || "Sinh viên";
  const created = item?.created_at || item?.updated_at;
  if (created) {
    return `${student} · ${displayDate(created, { dateOnly: true })}`;
  }
  return student || fallbackId || "Bài nộp";
}

function provenanceValue(row, key, fallback = "—") {
  const direct = row?.[key];
  if (direct !== undefined && direct !== null && direct !== "") return String(direct);
  const prov = row?.provenance_json;
  if (prov && typeof prov === "object" && prov[key] != null && prov[key] !== "") {
    return String(prov[key]);
  }
  if (typeof prov === "string") {
    try {
      const parsed = JSON.parse(prov);
      if (parsed[key] != null && parsed[key] !== "") return String(parsed[key]);
    } catch {
      // Ignore malformed JSON string.
    }
  }
  return fallback;
}

function renderProvenance(row) {
  clearNode(provenanceDetails);
  const fields = [
    ["content_sha256", provenanceValue(row, "content_sha256")],
    ["run_id", provenanceValue(row, "run_id")],
    ["rubric_revision_id", provenanceValue(row, "rubric_revision_id")],
    ["input_revision", provenanceValue(row, "input_revision")],
    ["storage_ref", provenanceValue(row, "storage_ref")],
    ["published_by", provenanceValue(row, "published_by")],
    ["published_at", provenanceValue(row, "published_at")],
  ];
  for (const [key, value] of fields) {
    const isCodeField = key === "content_sha256" || key.endsWith("_id") || key === "storage_ref" || key === "published_by";
    provenanceDetails.append(
      createEl("dt", { text: key }),
      createEl("dd", { className: isCodeField ? "mono" : "", text: value }),
    );
  }
  $("copyShaBtn").disabled = !row?.content_sha256;
  $("copyShaStatus").textContent = "";
}

function renderLoadingSheet() {
  clearNode(sheet);
  sheet.append(
    createEl("h1", { text: "Báo cáo Đánh giá Thuyết trình" }),
    createEl("p", { className: "muted", text: "Đang tải bản chụp báo cáo bất biến…" }),
    createEl("div", { className: "skeleton-line", attrs: { "aria-hidden": "true" } }),
    createEl("div", { className: "skeleton-line", attrs: { "aria-hidden": "true" } }),
    createEl("div", { className: "skeleton-rubric", attrs: { "aria-hidden": "true" } }),
  );
}

function renderEmptySheet(messageText) {
  clearNode(sheet);
  sheet.append(
    createEl("h1", { text: "Báo cáo Đánh giá Thuyết trình" }),
    createEl("p", { className: "empty-state", text: messageText }),
  );
}

function updateArchiveBanner(row) {
  const banner = $("archiveNoticeBanner");
  const textEl = $("archiveNoticeText");
  const jumpBtn = $("jumpLatestBtn");
  const latestRow = reportRows.find((item) => item.is_latest === true) || null;

  if (!row || row.is_latest === true) {
    banner.hidden = true;
    jumpBtn.hidden = true;
    latestVersionTarget = null;
    return;
  }

  latestVersionTarget = latestRow ? Number(latestRow.report_version) : null;
  textEl.textContent = latestVersionTarget
    ? `Đây là phiên bản lưu trữ cũ (ARCHIVED (Not Latest)). Phiên bản mới nhất hiện tại là v${latestVersionTarget}.`
    : "Đây là phiên bản lưu trữ cũ (ARCHIVED (Not Latest)).";
  jumpBtn.hidden = !latestVersionTarget;
  banner.hidden = false;
}

function updateVersionButtons(selectedVersion) {
  clearNode(switcher);
  for (const row of reportRows) {
    const version = Number(row.report_version);
    const active = version === Number(selectedVersion);
    const isLatest = row.is_latest === true;
    const label = isLatest ? `Phiên bản v${version} · Mới nhất` : `Phiên bản v${version}`;
    switcher.append(
      createEl("button", {
        text: label,
        className: active ? "btn btn-sm btn-primary" : "btn btn-sm",
        type: "button",
        attrs: { "aria-pressed": String(active) },
        on: {
          click: () => loadReport(version),
        },
      }),
    );
  }
}

async function loadReport(version) {
  const sid = picker.value;
  if (!sid) return;
  const row = reportRows.find((item) => Number(item.report_version) === Number(version));
  if (!row) {
    setError("Phiên bản báo cáo được chọn không tồn tại.");
    return;
  }

  setError("");
  updateBackLink(sid);
  $("downloadHtmlBtn").disabled = true;
  setPill(
    latestBadge,
    row.is_latest === true ? "IS_LATEST" : "ARCHIVED (Not Latest)",
    row.is_latest === true ? "b-verified" : "b-abstained",
  );
  setPill(hashBadge, "Đang kiểm tra…", "b-abstained");
  updateArchiveBanner(row);
  renderLoadingSheet();

  try {
    const res = await apiRequest(
      `/api/v1/submissions/${encodeURIComponent(sid)}/reports/${encodeURIComponent(version)}`,
      { expectHtml: true },
    );
    if (!res.ok) {
      throw new Error(res.error || "Không tải được bản chụp báo cáo.");
    }

    const expected = String(row.content_sha256 || "").trim().toLowerCase();
    const received = String(res.headers?.get("x-report-sha256") || "").trim().toLowerCase();
    const headerMatch = Boolean(expected && received && received === expected);
    const digestResult = await verifySnapshotSha256(res.text, expected);
    const payloadValid = !digestResult.supported || digestResult.verified;
    const verified = headerMatch && payloadValid;

    if (verified) {
      setPill(hashBadge, "Hash verified", "b-verified");
    } else if (expected && ((received && received !== expected) || (digestResult.supported && !digestResult.verified))) {
      setPill(hashBadge, "Sai lệch mã băm", "b-stale");
      setError("Cảnh báo toàn vẹn dữ liệu: mã băm SHA-256 của báo cáo không khớp với hồ sơ lưu trữ.");
    } else {
      setPill(hashBadge, "Chưa xác minh", "b-abstained");
    }

    if (typeof window.DOMParser !== "function") {
      throw new Error("Trình duyệt không hỗ trợ DOMParser để hiển thị báo cáo an toàn.");
    }

    activeSnapshot = res.text;
    activeRow = row;
    $("downloadHtmlBtn").disabled = !activeSnapshot;

    renderLocalizedReportSnapshot(sheet, res.text, row);
    renderProvenance(row);
    updateVersionButtons(version);

    const url = new URL(window.location.href);
    url.searchParams.set("submission_id", sid);
    url.searchParams.set("version", String(version));
    window.history.replaceState({}, "", url);
  } catch (err) {
    activeSnapshot = "";
    activeRow = null;
    $("downloadHtmlBtn").disabled = true;
    renderEmptySheet("Không thể hiển thị bản chụp báo cáo.");
    setError(err?.message || "Yêu cầu tải báo cáo thất bại.");
  }
}

async function loadReports(sid, preferredVersion) {
  updateBackLink(sid);
  const res = await apiRequest(`/api/v1/submissions/${encodeURIComponent(sid)}/reports`);
  if (!res.ok) {
    throw new Error(res.error || "Không tải được danh sách phiên bản báo cáo.");
  }

  reportRows = Array.isArray(res.data?.items) ? res.data.items : [];
  reportRows.sort((a, b) => Number(a.report_version) - Number(b.report_version));

  if (!reportRows.length) {
    activeSnapshot = "";
    activeRow = null;
    $("downloadHtmlBtn").disabled = true;
    clearNode(switcher);
    clearNode(provenanceDetails);
    $("copyShaBtn").disabled = true;
    $("archiveNoticeBanner").hidden = true;
    renderEmptySheet("Bài nộp này chưa có báo cáo đánh giá nào được công bố.");
    setPill(latestBadge, "ARCHIVED (Not Latest)", "b-abstained");
    setPill(hashBadge, "Chưa xác minh", "b-abstained");
    return;
  }

  const requested = reportRows.find((r) => Number(r.report_version) === Number(preferredVersion));
  const latest = reportRows.find((r) => r.is_latest === true);
  const selected = requested || latest || reportRows[reportRows.length - 1];
  await loadReport(selected.report_version);
}

async function loadSubmissions(requestedSid = null) {
  const res = await apiRequest("/api/v1/submissions");
  if (!res.ok && !requestedSid) {
    throw new Error(res.error || "Không tải được danh sách bài nộp.");
  }
  const items = res.ok && Array.isArray(res.data?.items) ? [...res.data.items] : [];

  if (requestedSid && !items.some((item) => String(item.id || item.submission_id) === String(requestedSid))) {
    const singleRes = await apiRequest(`/api/v1/submissions/${encodeURIComponent(requestedSid)}`);
    if (singleRes.ok && singleRes.data) {
      items.unshift(singleRes.data);
    } else {
      items.unshift({ id: requestedSid, student_id: "Bài nộp được chọn" });
    }
  }

  clearNode(picker);
  for (const item of items) {
    const id = item.id || item.submission_id;
    if (!id) continue;
    picker.append(
      createEl("option", {
        value: id,
        text: formatSubmissionOptionLabel(item, id),
      }),
    );
  }
  return items;
}

updateBackLink("");

$("copyShaBtn").addEventListener("click", async () => {
  const hash = activeRow?.content_sha256;
  if (!hash) return;
  try {
    if (!navigator.clipboard?.writeText) {
      throw new Error("Trình duyệt không hỗ trợ clipboard");
    }
    await navigator.clipboard.writeText(String(hash));
    $("copyShaStatus").textContent = "Đã sao chép mã SHA-256.";
  } catch {
    setError("Không sao chép được mã SHA-256 vào bộ nhớ tạm.");
  }
});

$("jumpLatestBtn").addEventListener("click", () => {
  if (latestVersionTarget !== null) {
    loadReport(latestVersionTarget);
  }
});

picker.addEventListener("change", () => {
  loadReports(picker.value).catch((err) => setError(err.message));
});

$("downloadHtmlBtn").addEventListener("click", () => {
  if (!activeSnapshot) return;
  const blob = new Blob([activeSnapshot], { type: "text/html;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = createEl("a", {
    attrs: {
      href: url,
      download: `seap-report-v${activeRow?.report_version || "snapshot"}.html`,
    },
  });
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
});

$("printReportBtn").addEventListener("click", () => window.print());

(async function init() {
  try {
    const params = new URLSearchParams(window.location.search);
    const sid = params.get("submission_id");
    const version = params.get("version");
    const items = await loadSubmissions(sid);

    if (!items.length || !picker.options.length) {
      renderEmptySheet("Chưa có bài nộp nào khả dụng.");
      return;
    }

    picker.value = sid || picker.options[0].value;
    if (!picker.value) {
      picker.value = picker.options[0].value;
    }
    await loadReports(picker.value, version);
  } catch (err) {
    setError(err?.message || "Không thể khởi tạo trình xem báo cáo.");
    renderEmptySheet("Khởi tạo trình xem báo cáo thất bại.");
  }
})();
