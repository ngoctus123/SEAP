import {
  DEV_PRESETS,
  apiRequest,
  clearSession,
  extractApiError,
  saveSession,
} from "./api_client.js";

const $ = (id) => document.getElementById(id);

const form = $("loginForm");
const roleSelect = $("roleSelect");
const tenantInput = $("tenantInput");
const subjectInput = $("subjectInput");
const emailInput = $("emailInput");
const userIdInput = $("userIdInput");
const submitBtn = $("loginSubmitBtn");
const errorBox = $("loginError");
const reasonNotice = $("loginReasonNotice");
const advancedDetails = $("advancedAuthDetails");

const presetButtons = [
  { key: "student", btn: $("fillStudentBtn"), preset: DEV_PRESETS.student },
  { key: "instructor", btn: $("fillInstructorBtn"), preset: DEV_PRESETS.instructor },
  { key: "admin", btn: $("fillAdminBtn"), preset: DEV_PRESETS.admin },
];

const IDENTITY_INPUTS = [tenantInput, subjectInput, emailInput, userIdInput];

function clearError() {
  errorBox.hidden = true;
  errorBox.textContent = "";
  for (const input of IDENTITY_INPUTS) {
    input?.removeAttribute("aria-invalid");
  }
}

function showError(message, { openAdvanced = false, invalidInputs = [] } = {}) {
  errorBox.textContent = String(message || "Đăng nhập thất bại.");
  errorBox.hidden = false;
  for (const input of invalidInputs) {
    if (input) {
      input.setAttribute("aria-invalid", "true");
    }
  }
  if (openAdvanced && advancedDetails) {
    advancedDetails.open = true;
  }
  const firstInvalid = invalidInputs.find(Boolean);
  if (firstInvalid) {
    firstInvalid.focus();
  }
}

function syncPresetPressedState() {
  const currentRole = String(roleSelect.value || "").trim().toUpperCase();
  const currentTenant = tenantInput.value.trim();
  const currentSubject = subjectInput.value.trim();
  const currentEmail = emailInput.value.trim();
  const currentUserId = userIdInput.value.trim();

  for (const { btn, preset } of presetButtons) {
    if (!btn) continue;
    const isMatch =
      currentRole === preset.role &&
      currentTenant === DEV_PRESETS.tenantId &&
      currentSubject === preset.subject &&
      currentEmail === preset.email &&
      currentUserId === preset.user_id;
    btn.setAttribute("aria-pressed", String(isMatch));
  }
}

function fillPreset(preset) {
  roleSelect.value = preset.role;
  tenantInput.value = DEV_PRESETS.tenantId;
  subjectInput.value = preset.subject;
  emailInput.value = preset.email;
  userIdInput.value = preset.user_id;
  clearError();
  syncPresetPressedState();
}

function applyUrlParams() {
  const params = new URLSearchParams(window.location.search);

  if (params.get("reason") === "expired") {
    clearSession();
    if (reasonNotice) {
      reasonNotice.textContent =
        "Phiên làm việc đã hết hạn hoặc không còn hợp lệ. Vui lòng đăng nhập lại để tiếp tục.";
      reasonNotice.hidden = false;
    }
  }

  const requestedRole = String(params.get("role") || "").trim().toUpperCase();
  if (requestedRole === "STUDENT") {
    fillPreset(DEV_PRESETS.student);
  } else if (requestedRole === "INSTRUCTOR") {
    fillPreset(DEV_PRESETS.instructor);
  } else if (requestedRole === "ADMIN") {
    fillPreset(DEV_PRESETS.admin);
  }

  const manualKeys = ["tenant_id", "tenant", "subject", "email", "user_id"];
  const hasManualParams = manualKeys.some((key) => params.has(key));
  if (hasManualParams) {
    if (params.has("tenant_id") || params.has("tenant")) {
      tenantInput.value = (params.get("tenant_id") ?? params.get("tenant") ?? "").trim();
    }
    if (params.has("subject")) {
      subjectInput.value = (params.get("subject") ?? "").trim();
    }
    if (params.has("email")) {
      emailInput.value = (params.get("email") ?? "").trim();
    }
    if (params.has("user_id")) {
      userIdInput.value = (params.get("user_id") ?? "").trim();
    }
    if (advancedDetails) {
      advancedDetails.open = true;
    }
    syncPresetPressedState();
  }
}

for (const { btn, preset } of presetButtons) {
  btn?.addEventListener("click", () => fillPreset(preset));
}

roleSelect.addEventListener("change", () => {
  clearError();
  syncPresetPressedState();
});

for (const input of IDENTITY_INPUTS) {
  input?.addEventListener("input", () => {
    input.removeAttribute("aria-invalid");
    errorBox.hidden = true;
    syncPresetPressedState();
  });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();

  const payload = {
    role: roleSelect.value,
    tenant_id: tenantInput.value.trim(),
    subject: subjectInput.value.trim(),
    email: emailInput.value.trim() || null,
    user_id: userIdInput.value.trim() || null,
  };

  const missingInputs = [];
  if (!payload.tenant_id) missingInputs.push(tenantInput);
  if (!payload.subject) missingInputs.push(subjectInput);
  if (missingInputs.length) {
    showError("Vui lòng nhập đầy đủ Tenant ID và Subject.", {
      openAdvanced: true,
      invalidInputs: missingInputs,
    });
    return;
  }

  if (payload.email && !emailInput.checkValidity()) {
    showError("Địa chỉ email không đúng định dạng.", {
      openAdvanced: true,
      invalidInputs: [emailInput],
    });
    return;
  }

  submitBtn.disabled = true;
  submitBtn.setAttribute("aria-busy", "true");
  submitBtn.textContent = "Đang xác thực…";

  try {
    const tokenResult = await apiRequest("/api/v1/auth/dev-token", {
      method: "POST",
      body: payload,
    });

    if (!tokenResult.ok) {
      if (tokenResult.status === 404) {
        showError("Môi trường hiện tại đang tắt dev-token authentication (404).");
        return;
      }
      if (tokenResult.status === 400 || tokenResult.status === 422) {
        showError(
          typeof tokenResult.error === "string"
            ? tokenResult.error
            : "Thông tin định danh không hợp lệ.",
          { openAdvanced: true },
        );
        return;
      }
      if (tokenResult.status === 0) {
        showError("Không thể kết nối tới máy chủ xác thực. Vui lòng thử lại.");
        return;
      }
      showError(
        typeof tokenResult.error === "string"
          ? tokenResult.error
          : `Không thể tạo dev token (HTTP ${tokenResult.status}).`,
      );
      return;
    }

    const token = tokenResult.data?.access_token;
    if (!token) {
      showError("API không trả về access_token hợp lệ.");
      return;
    }

    const meResponse = await fetch("/api/v1/auth/me", {
      headers: { Authorization: `Bearer ${token}` },
      credentials: "same-origin",
    });
    const raw = await meResponse.text();
    let me = null;
    try {
      me = JSON.parse(raw);
    } catch {
      me = null;
    }

    if (!meResponse.ok) {
      showError(
        extractApiError(me, raw, `Không thể xác thực phiên (HTTP ${meResponse.status}).`),
      );
      return;
    }

    saveSession({
      access_token: token,
      expires_in: tokenResult.data.expires_in,
      me,
    });
    window.location.assign(me.role === "STUDENT" ? "/student" : "/reviewer");
  } catch (err) {
    showError(err?.message || "Đã xảy ra lỗi không xác định.");
  } finally {
    submitBtn.disabled = false;
    submitBtn.removeAttribute("aria-busy");
    submitBtn.textContent = "Đăng nhập hệ thống";
  }
});

fillPreset(DEV_PRESETS.student);
applyUrlParams();
