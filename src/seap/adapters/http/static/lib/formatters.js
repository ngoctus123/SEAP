import { formatMs } from "../api_client.js";

const REVIEWER_STATUS_LABELS = Object.freeze({
  READY_FOR_REVIEW: "Chờ chấm",
  IN_REVIEW: "Đang chấm",
  NEEDS_MANUAL_ALIGNMENT: "Cần căn chỉnh thủ công",
  FINALIZED: "Đã công bố",
  PROCESSING: "Đang xử lý",
  FAILED: "Xử lý lỗi",
  DEAD_LETTERED: "Lỗi dừng xử lý",
  VERIFYING: "Đang kiểm tra âm thanh",
  VERIFIED: "Đã kiểm tra",
  UPLOADING: "Đang tải lên",
  UPLOAD_INVALID: "Tệp không hợp lệ",
  ARCHIVED: "Lưu trữ",
  PROPOSED: "AI đề xuất",
  ACCEPTED: "Đã chấp nhận",
  OVERRIDDEN: "Đã ghi đè",
  REJECTED: "Đã từ chối",
  STALE: "Cần chạy lại (STALE)",
  ABSTAINED: "AI chưa đủ căn cứ",
  ACCEPT: "Chấp nhận",
  OVERRIDE: "Ghi đè",
  REJECT: "Từ chối",
  RAW: "Chưa rà soát",
  REVIEWED: "Đã rà soát",
  ADJUDICATED: "Đã thẩm định",
  EXCLUDED: "Đã loại trừ",
});

const STUDENT_STATUS_LABELS = Object.freeze({
  READY_FOR_REVIEW: "Đã xử lý · Chờ giảng viên xem xét",
  IN_REVIEW: "Đang được giảng viên xem xét",
  NEEDS_MANUAL_ALIGNMENT: "Chờ đối chiếu thủ công",
  FINALIZED: "Đã có báo cáo",
  PROCESSING: "Đang xử lý bài nói…",
  FAILED: "Chưa hoàn tất kiểm tra âm thanh",
  DEAD_LETTERED: "Chưa hoàn tất kiểm tra âm thanh",
  VERIFYING: "Đang kiểm tra âm thanh",
  VERIFIED: "Âm thanh hợp lệ",
  UPLOADING: "Đang tải tệp lên",
  UPLOAD_INVALID: "Tệp âm thanh chưa hợp lệ",
  ARCHIVED: "Đã lưu trữ",
});

const FEATURE_TYPE_LABELS = Object.freeze({
  speech_rate_global: "Tốc độ nói tổng thể",
  speech_rate_window_30s: "Nhịp độ cửa sổ 30s",
  waveform_pause: "Khoảng lặng âm thanh",
  contextual_filler: "Từ đệm theo ngữ cảnh",
  structure_opening: "Dấu hiệu mở đầu",
  structure_transition: "Liên kết chuyển đoạn",
  structure_conclusion: "Dấu hiệu kết luận",
  it_keyword_coverage: "Mật độ thuật ngữ CNTT",
  speech_rate_cv: "Độ biến thiên tốc độ (CV)",
  speech_rate_rank: "Mức tốc độ nói",
  speech_rate_window_anomaly_count: "Số đoạn biến động tốc độ",
  pause_count: "Số khoảng lặng",
  severe_pause_count: "Số khoảng lặng kéo dài",
  pause_rank: "Mức ngắt nghỉ",
  fillers_per_min: "Tần suất từ đệm",
  filler_rank: "Mức sử dụng từ đệm",
  opening_found: "Có dấu hiệu mở đầu",
  conclusion_found: "Có dấu hiệu kết luận",
  transition_count: "Số cụm chuyển đoạn",
  structure_rank: "Mức cấu trúc bài nói",
  keyword_coverage_ratio: "Tỷ lệ thuật ngữ CNTT",
  keyword_rank: "Mức thuật ngữ chuyên ngành",
  indicator_ranks: "Mức thành phần",
  indicator_average: "Mức trung bình",
  indicator_minimum: "Mức tối thiểu",
  absence_observed_scopes: "Phạm vi ghi nhận vắng mặt",
  rule_codes: "Quy tắc minh chứng",
  global_abstention: "Lý do tạm dừng đề xuất",
  valid_evidence_count: "Minh chứng hợp lệ",
  dropped_evidence_count: "Minh chứng bị loại",
  unsupported_criterion_key: "Mã tiêu chí chưa hỗ trợ",
});

export const FEEDBACK_STAGES = Object.freeze([
  Object.freeze({ value: "AUDIO_QA", label: "Chất lượng âm thanh (AUDIO_QA)" }),
  Object.freeze({ value: "ASR", label: "Nhận dạng giọng nói (ASR)" }),
  Object.freeze({ value: "ALIGNMENT", label: "Căn chỉnh thời gian (ALIGNMENT)" }),
  Object.freeze({ value: "EVIDENCE", label: "Trích xuất minh chứng (EVIDENCE)" }),
  Object.freeze({ value: "RETRIEVAL", label: "Truy xuất ngữ cảnh (RETRIEVAL)" }),
  Object.freeze({ value: "RUBRIC_CONTEXT", label: "Ngữ cảnh rubric (RUBRIC_CONTEXT)" }),
  Object.freeze({ value: "SCORING", label: "Chấm điểm đề xuất (SCORING)" }),
  Object.freeze({ value: "CONFIDENCE", label: "Ước lượng độ tin cậy (CONFIDENCE)" }),
  Object.freeze({ value: "SYSTEM", label: "Lỗi hệ thống (SYSTEM)" }),
  Object.freeze({ value: "UNKNOWN", label: "Chưa xác định (UNKNOWN)" }),
]);

export const FEEDBACK_ERROR_TYPES = Object.freeze([
  Object.freeze({ value: "FALSE_POSITIVE", label: "Dương tính giả (FALSE_POSITIVE)" }),
  Object.freeze({ value: "FALSE_NEGATIVE", label: "Âm tính giả / Bỏ sót (FALSE_NEGATIVE)" }),
  Object.freeze({ value: "WRONG_VALUE", label: "Sai điểm đề xuất (WRONG_VALUE)" }),
  Object.freeze({ value: "WRONG_SPAN", label: "Sai khoảng trích đoạn (WRONG_SPAN)" }),
  Object.freeze({ value: "WRONG_CRITERION", label: "Gán nhầm tiêu chí (WRONG_CRITERION)" }),
  Object.freeze({ value: "MISSING_CONTEXT", label: "Thiếu ngữ cảnh (MISSING_CONTEXT)" }),
  Object.freeze({ value: "STALE_CONTEXT", label: "Ngữ cảnh cũ / STALE (STALE_CONTEXT)" }),
  Object.freeze({ value: "UNSUPPORTED_GROUNDING", label: "Thiếu căn cứ minh chứng (UNSUPPORTED_GROUNDING)" }),
  Object.freeze({ value: "CALIBRATION_ERROR", label: "Lỗi hiệu chỉnh độ tin cậy (CALIBRATION_ERROR)" }),
  Object.freeze({ value: "OTHER", label: "Khác — cần ghi nhận xét (OTHER)" }),
]);

export const ABSTENTION_REASON_LABELS = Object.freeze({
  AUDIO_QA_FAILED: "Chất lượng âm thanh chưa đạt ngưỡng kiểm tra (AUDIO_QA_FAILED)",
  NEEDS_MANUAL_ALIGNMENT: "Chưa thể căn chỉnh thời gian tự động (NEEDS_MANUAL_ALIGNMENT)",
  LOW_ASR_CONFIDENCE: "Độ tin cậy nhận dạng giọng nói thấp (LOW_ASR_CONFIDENCE)",
  INSUFFICIENT_EVIDENCE: "Chưa đủ minh chứng định lượng để đề xuất điểm (INSUFFICIENT_EVIDENCE)",
  SPEECH_TOO_SHORT: "Thời lượng hoặc số từ trình bày quá ngắn (SPEECH_TOO_SHORT)",
  KEYWORDS_NOT_CONFIGURED: "Chưa cấu hình từ khóa chuyên ngành cho tiêu chí (KEYWORDS_NOT_CONFIGURED)",
  RUBRIC_REVISION_MISMATCH: "Phiên bản rubric không khớp lượt đánh giá (RUBRIC_REVISION_MISMATCH)",
  STALE_OR_INVALID_EVIDENCE: "Minh chứng đầu vào bị cũ hoặc không hợp lệ (STALE_OR_INVALID_EVIDENCE)",
  UNSUPPORTED_CRITERION: "Tiêu chí chưa được hỗ trợ đánh giá tự động (UNSUPPORTED_CRITERION)",
});

const STUDENT_STAGE_LABELS = Object.freeze({
  VERIFY: "Kiểm tra âm thanh",
  NORMALIZE: "Chuẩn hóa âm thanh",
  ASR: "Nhận dạng giọng nói",
  FEATURES: "Phân tích diễn đạt",
  PROPOSALS: "Hoàn tất chuẩn bị",
});

const REVIEWER_STAGE_LABELS = Object.freeze({
  VERIFY: "Kiểm tra âm thanh (VERIFY)",
  NORMALIZE: "Chuẩn hóa 16kHz (NORMALIZE)",
  ASR: "Nhận dạng giọng nói (ASR)",
  FEATURES: "Trích xuất đặc trưng (FEATURES)",
  PROPOSALS: "Sinh đề xuất rubric (PROPOSALS)",
});

export function reviewerStatusLabel(status) {
  const key = String(status || "").trim().toUpperCase();
  return REVIEWER_STATUS_LABELS[key] || (status ? String(status) : "Chưa xác định");
}

export function studentStatusLabel(status) {
  const key = String(status || "").trim().toUpperCase();
  return STUDENT_STATUS_LABELS[key] || "Đang cập nhật";
}

export function timingModeLabel(mode, audience = "reviewer") {
  const resolvedAudience = typeof audience === "object" && audience !== null
    ? audience.audience || "reviewer"
    : audience;
  const key = String(mode || "").trim().toUpperCase();
  if (resolvedAudience === "student") {
    if (key === "WORD_TIMING") return "Đồng bộ từng từ";
    if (key === "SEGMENT_ONLY") return "Đồng bộ theo đoạn";
    if (key === "NEEDS_MANUAL_ALIGNMENT") return "Chờ căn chỉnh thủ công";
    return "Đang cập nhật";
  }
  if (key === "WORD_TIMING") return "Đồng bộ từng từ (WORD_TIMING)";
  if (key === "SEGMENT_ONLY") return "Đồng bộ theo đoạn (SEGMENT_ONLY)";
  if (key === "NEEDS_MANUAL_ALIGNMENT") return "Cần căn chỉnh thủ công (NEEDS_MANUAL_ALIGNMENT)";
  return mode ? String(mode) : "NEEDS_MANUAL_ALIGNMENT";
}

export function displayDate(value, opts = {}) {
  if (!value) return "Thời gian chưa cập nhật";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  if (opts?.dateOnly) {
    return date.toLocaleDateString("vi-VN", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
    });
  }
  if (opts?.compact) {
    const day = String(date.getDate()).padStart(2, "0");
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const hours = String(date.getHours()).padStart(2, "0");
    const mins = String(date.getMinutes()).padStart(2, "0");
    return `${day}/${month} ${hours}:${mins}`;
  }
  return date.toLocaleString("vi-VN");
}

export function normalizeWeight(weight) {
  const num = Number(weight);
  if (!Number.isFinite(num) || num < 0) return 0;
  return num <= 1 ? num : num / 100;
}

export function formatWeightPercent(weight) {
  const num = Number(weight);
  if (!Number.isFinite(num) || num < 0) return "—";
  const pct = num <= 1 ? Math.round(num * 100) : Math.round(num);
  return `${pct}%`;
}

export function formatDurationMs(ms, opts = {}) {
  const num = Number(ms);
  const allowZero = Boolean(opts?.allowZero);
  if (ms === null || ms === undefined || !Number.isFinite(num) || num < 0 || (!allowZero && num === 0)) {
    return opts?.fallback || "Thời lượng chưa xác định";
  }
  return formatMs(num);
}

export function formatConfidence(confidence) {
  if (confidence === null || confidence === undefined || confidence === "") {
    return "—";
  }
  const num = Number(confidence);
  if (!Number.isFinite(num)) return "—";
  const pct = num <= 1 ? Math.round(num * 100) : Math.round(num);
  return `${pct}%`;
}

export function formatObservableRule(rule) {
  if (!rule || typeof rule !== "object") return "Quy tắc quan sát";
  const code = rule.rule_code || rule.code || rule.name || "";
  const featKey = String(rule.feature_type || "").trim();
  const featLabel = FEATURE_TYPE_LABELS[featKey] || featKey;
  const condition = rule.threshold_condition || rule.description || "";
  const parts = [code, featLabel, condition].filter((p) => String(p || "").trim().length > 0);
  return parts.length ? parts.join(" · ") : String(rule.id || rule.rule_id || "Quy tắc quan sát");
}

function findCriterion(criteriaLookup, criterionId) {
  if (!criterionId || !criteriaLookup) return null;
  const key = String(criterionId);
  if (criteriaLookup instanceof Map) {
    return criteriaLookup.get(key) || null;
  }
  if (Array.isArray(criteriaLookup)) {
    return (
      criteriaLookup.find((c) => String(c?.id || c?.criterion_id || "") === key) || null
    );
  }
  if (typeof criteriaLookup === "object") {
    return criteriaLookup[key] || null;
  }
  return null;
}

export function formatFeedbackEventLabel(event, criteriaLookup) {
  if (!event || typeof event !== "object") return "Sự kiện phản hồi";
  const criterion = findCriterion(criteriaLookup, event.criterion_id);
  const criterionLabel =
    criterion?.title ||
    criterion?.name ||
    criterion?.criterion_key ||
    (event.criterion_id ? `Tiêu chí ${String(event.criterion_id).slice(0, 6)}` : "Tiêu chí");
  const actionLabel = reviewerStatusLabel(event.review_action || event.action || "");
  const aiVal = event.ai_value !== undefined && event.ai_value !== null ? String(event.ai_value) : "—";
  const humanVal = event.human_value !== undefined && event.human_value !== null ? String(event.human_value) : "—";
  const rev = event.decision_revision !== undefined && event.decision_revision !== null
    ? ` · r${event.decision_revision}`
    : "";
  return `${criterionLabel} · ${actionLabel} (AI: ${aiVal} → GV: ${humanVal})${rev}`;
}

export function stageLabelForStudent(stageName) {
  const key = String(stageName || "").trim().toUpperCase();
  return STUDENT_STAGE_LABELS[key] || "Đang xử lý";
}

export function stageLabelForReviewer(stageName) {
  const key = String(stageName || "").trim().toUpperCase();
  return REVIEWER_STAGE_LABELS[key] || (stageName ? String(stageName) : "Giai đoạn xử lý");
}

function parsePythonLiteralAt(src, startIdx) {
  let pos = startIdx;
  const len = src.length;

  function skipWs() {
    while (pos < len && /\s/.test(src[pos])) pos += 1;
  }

  function parseString() {
    const quote = src[pos];
    pos += 1;
    let out = "";
    while (pos < len) {
      const ch = src[pos];
      if (ch === "\\") {
        pos += 1;
        if (pos >= len) return null;
        const esc = src[pos];
        if (esc === "n") out += "\n";
        else if (esc === "t") out += "\t";
        else if (esc === "r") out += "\r";
        else out += esc;
        pos += 1;
        continue;
      }
      if (ch === quote) {
        pos += 1;
        return out;
      }
      out += ch;
      pos += 1;
    }
    return null;
  }

  function parseArray(closeChar) {
    pos += 1;
    const items = [];
    skipWs();
    if (pos < len && src[pos] === closeChar) {
      pos += 1;
      return items;
    }
    while (pos < len) {
      const val = parseValue();
      if (val === undefined) return undefined;
      items.push(val);
      skipWs();
      if (src[pos] === ",") {
        pos += 1;
        skipWs();
        if (src[pos] === closeChar) {
          pos += 1;
          return items;
        }
        continue;
      }
      if (src[pos] === closeChar) {
        pos += 1;
        return items;
      }
      return undefined;
    }
    return undefined;
  }

  function parseDict() {
    pos += 1;
    const obj = {};
    skipWs();
    if (pos < len && src[pos] === "}") {
      pos += 1;
      return obj;
    }
    while (pos < len) {
      const key = parseValue();
      if (key === undefined || key === null || typeof key === "object") return undefined;
      skipWs();
      if (src[pos] !== ":") return undefined;
      pos += 1;
      const val = parseValue();
      if (val === undefined) return undefined;
      obj[String(key)] = val;
      skipWs();
      if (src[pos] === ",") {
        pos += 1;
        skipWs();
        if (src[pos] === "}") {
          pos += 1;
          return obj;
        }
        continue;
      }
      if (src[pos] === "}") {
        pos += 1;
        return obj;
      }
      return undefined;
    }
    return undefined;
  }

  function parseValue() {
    skipWs();
    if (pos >= len) return undefined;
    const ch = src[pos];
    if (ch === "'" || ch === "\"") {
      const parsedStr = parseString();
      return parsedStr === null ? undefined : parsedStr;
    }
    if (ch === "{") return parseDict();
    if (ch === "[") return parseArray("]");
    if (ch === "(") return parseArray(")");

    const rest = src.slice(pos);
    if (/^True(?![A-Za-z0-9_])/.test(rest)) {
      pos += 4;
      return true;
    }
    if (/^False(?![A-Za-z0-9_])/.test(rest)) {
      pos += 5;
      return false;
    }
    if (/^None(?![A-Za-z0-9_])/.test(rest)) {
      pos += 4;
      return null;
    }
    if (/^true(?![A-Za-z0-9_])/.test(rest)) {
      pos += 4;
      return true;
    }
    if (/^false(?![A-Za-z0-9_])/.test(rest)) {
      pos += 5;
      return false;
    }
    if (/^null(?![A-Za-z0-9_])/.test(rest)) {
      pos += 4;
      return null;
    }
    const numMatch = rest.match(/^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/);
    if (numMatch) {
      pos += numMatch[0].length;
      return Number(numMatch[0]);
    }
    return undefined;
  }

  const parsed = parseValue();
  if (parsed === undefined) return null;
  return { value: parsed, endIdx: pos };
}

function formatMetricNumber(num) {
  if (!Number.isFinite(num)) return String(num);
  if (Number.isInteger(num)) return String(num);
  return String(Number(num.toFixed(2)));
}

function formatMetricValue(key, value) {
  if (value === null || value === undefined) return "Không có";
  if (typeof value === "boolean") return value ? "Có" : "Không";
  if (typeof value === "number") {
    if (key === "keyword_coverage_ratio" && value >= 0 && value <= 1) {
      return `${formatMetricNumber(value * 100)}%`;
    }
    if (key === "speech_rate_global") {
      return `${formatMetricNumber(value)} âm tiết/phút`;
    }
    if (key === "fillers_per_min") {
      return `${formatMetricNumber(value)}/phút`;
    }
    return formatMetricNumber(value);
  }
  if (Array.isArray(value)) {
    if (!value.length) return "Không có";
    return value.map((item) => formatMetricValue("", item)).join(", ");
  }
  if (typeof value === "object") {
    return Object.entries(value)
      .map(([k, v]) => `${formatRationaleKey(k)}: ${formatMetricValue(k, v)}`)
      .join("; ");
  }
  const str = String(value).trim();
  if (str === "True") return "Có";
  if (str === "False") return "Không";
  if (str === "None") return "Không có";
  return str || "—";
}

function formatRationaleKey(rawKey) {
  const key = String(rawKey || "").trim();
  if (FEATURE_TYPE_LABELS[key]) return FEATURE_TYPE_LABELS[key];
  return key.replace(/_/g, " ");
}

function formatParsedDict(dictObj, outerText) {
  const entries = Object.entries(dictObj);
  if (!entries.length) return "Không có";
  const hasRuleClause = /Quy tắc minh chứng\s*:/i.test(outerText);
  const hasAbsenceClause = /ABSENCE_OBSERVED\s*:/i.test(outerText);
  const parts = [];
  for (const [k, v] of entries) {
    if (k === "rule_codes" && hasRuleClause) continue;
    if (k === "absence_observed_scopes" && hasAbsenceClause) continue;
    parts.push(`${formatRationaleKey(k)}: ${formatMetricValue(k, v)}`);
  }
  return parts.length
    ? parts.join("; ")
    : entries.map(([k, v]) => `${formatRationaleKey(k)}: ${formatMetricValue(k, v)}`).join("; ");
}

export function formatProposalRationale(rawText) {
  if (rawText === null || rawText === undefined) return "";
  const source = String(rawText).trim();
  if (!source) return "";

  let out = "";
  let idx = 0;
  while (idx < source.length) {
    if (source[idx] === "{") {
      const result = parsePythonLiteralAt(source, idx);
      if (result && result.value && typeof result.value === "object" && !Array.isArray(result.value)) {
        out += formatParsedDict(result.value, source);
        idx = result.endIdx;
        continue;
      }
    }
    out += source[idx];
    idx += 1;
  }

  out = out.replace(/Evidence IDs\s*:\s*(\[[^\]]*\])/gi, (match, listRaw) => {
    const parsed = parsePythonLiteralAt(listRaw, 0);
    if (!parsed || !Array.isArray(parsed.value)) return match;
    const count = parsed.value.length;
    return count > 0
      ? `Dựa trên ${count} minh chứng đã xác minh`
      : "Chưa có minh chứng trích dẫn";
  });

  out = out.replace(/Quy tắc minh chứng\s*:\s*(\[[^\]]*\])/gi, (match, listRaw) => {
    const parsed = parsePythonLiteralAt(listRaw, 0);
    if (!parsed || !Array.isArray(parsed.value)) return match;
    return `Quy tắc minh chứng: ${parsed.value.length ? parsed.value.join(", ") : "Không có"}`;
  });

  out = out.replace(/ABSENCE_OBSERVED\s*:\s*(\[[^\]]*\])/gi, (match, listRaw) => {
    const parsed = parsePythonLiteralAt(listRaw, 0);
    if (!parsed || !Array.isArray(parsed.value)) return match;
    return `Quan sát vắng mặt: ${parsed.value.length ? parsed.value.join(", ") : "không có"}`;
  });

  out = out.replace(/\bABSENCE_OBSERVED\s*:/g, "Quan sát vắng mặt:");
  return out.replace(/\s{2,}/g, " ").trim();
}
