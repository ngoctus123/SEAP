import { clearNode, createEl, fetchAudioBlobUrl, formatMs } from "../api_client.js";

function toMs(secOrMs, isSec = false) {
  if (secOrMs === null || secOrMs === undefined || secOrMs === "") return null;
  const num = Number(secOrMs);
  if (!Number.isFinite(num)) return null;
  return isSec ? Math.round(num * 1000) : Math.round(num);
}

function resolveStartMs(item) {
  if (!item || typeof item !== "object") return null;
  if (item.audio_start_ms != null) return toMs(item.audio_start_ms, false);
  if (item.start_ms != null) return toMs(item.start_ms, false);
  if (item.start_sec != null) return toMs(item.start_sec, true);
  if (item.start != null) return toMs(item.start, true);
  return null;
}

function resolveEndMs(item) {
  if (!item || typeof item !== "object") return null;
  if (item.audio_end_ms != null) return toMs(item.audio_end_ms, false);
  if (item.end_ms != null) return toMs(item.end_ms, false);
  if (item.end_sec != null) return toMs(item.end_sec, true);
  if (item.end != null) return toMs(item.end, true);
  return null;
}

export function createAudioDock(options = {}) {
  const audioEl = options.audioEl;
  if (!audioEl) {
    throw new Error("createAudioDock requires audioEl");
  }

  const playPauseBtn = options.playPauseBtn || null;
  const playheadEl = options.playheadEl || null;
  const scrubRangeEl = options.scrubRangeEl || null;
  const markersEl = options.markersEl || null;
  const speedButtons = Array.from(options.speedButtons || []).filter(Boolean);
  const skipBackBtn = options.skipBackBtn || null;
  const skipForwardBtn = options.skipForwardBtn || null;
  const durationFallbackEl = options.durationFallbackEl || null;
  const volumeToggleBtn = options.volumeToggleBtn || null;

  const rawSeek = options["onSeek"];
  const rawTime = options["onTimeUpdate"];
  const rawMarker = options["onMarkerSelect"];
  const rawError = options["onError"];
  const seekCallback = typeof rawSeek === "function" ? rawSeek : null;
  const timeCallback = typeof rawTime === "function" ? rawTime : null;
  const markerSelectCallback = typeof rawMarker === "function" ? rawMarker : null;
  const errorCallback = typeof rawError === "function" ? rawError : null;

  let currentBlobUrl = null;
  let loadSequence = 0;
  let pendingSeekMs = null;
  let pendingAutoPlay = false;
  let isScrubbing = false;
  let currentSpeed = 1;
  let playheadNeedle = null;
  let markerData = {
    evidences: [],
    transcript: null,
    criteriaById: new Map(),
  };

  function getDurationMs() {
    if (Number.isFinite(audioEl.duration) && audioEl.duration > 0) {
      return Math.round(audioEl.duration * 1000);
    }
    return null;
  }

  function getCurrentMs() {
    const sec = Number(audioEl.currentTime);
    return Number.isFinite(sec) && sec >= 0 ? Math.round(sec * 1000) : 0;
  }

  function updatePlayButtonState() {
    if (!playPauseBtn) return;
    const playing = !audioEl.paused && !audioEl.ended;
    playPauseBtn.setAttribute("aria-pressed", String(playing));
    playPauseBtn.setAttribute("aria-label", playing ? "Tạm dừng âm thanh" : "Phát âm thanh");
    if (!playPauseBtn.dataset.iconOnly) {
      playPauseBtn.textContent = playing ? "Tạm dừng" : "Phát";
    }
  }

  function updateVolumeButtonState() {
    if (!volumeToggleBtn) return;
    const muted = Boolean(audioEl.muted);
    volumeToggleBtn.setAttribute("aria-pressed", String(muted));
    volumeToggleBtn.setAttribute("aria-label", muted ? "Bật âm thanh" : "Tắt âm thanh");
    if (!volumeToggleBtn.dataset.iconOnly) {
      volumeToggleBtn.textContent = muted ? "Đang tắt tiếng" : "Âm thanh";
    }
  }

  function updateSpeedButtonStates() {
    for (const btn of speedButtons) {
      const speedVal = Number(btn.dataset.speed);
      const active = Number.isFinite(speedVal) && Math.abs(speedVal - currentSpeed) < 0.001;
      btn.setAttribute("aria-pressed", String(active));
    }
  }

  function updatePlayheadUi(overrideMs = null, skipRangeUpdate = false) {
    const durationMs = getDurationMs();
    const rawMs = overrideMs !== null ? Number(overrideMs) : getCurrentMs();
    const displayMs = Number.isFinite(rawMs) ? Math.max(0, rawMs) : 0;

    if (playheadEl) {
      const durationLabel = durationMs !== null ? formatMs(durationMs) : "--:--.---";
      playheadEl.textContent = `${formatMs(displayMs)} / ${durationLabel}`;
    }

    if (durationFallbackEl) {
      if (durationMs !== null) {
        durationFallbackEl.hidden = true;
        durationFallbackEl.textContent = "";
      } else {
        durationFallbackEl.hidden = false;
        durationFallbackEl.textContent = "Thời lượng chưa xác định";
      }
    }

    if (scrubRangeEl) {
      if (durationMs !== null) {
        scrubRangeEl.disabled = false;
        scrubRangeEl.min = "0";
        scrubRangeEl.max = String(durationMs);
        scrubRangeEl.setAttribute("aria-valuemin", "0");
        scrubRangeEl.setAttribute("aria-valuemax", String(durationMs));
        scrubRangeEl.setAttribute("aria-valuenow", String(Math.min(displayMs, durationMs)));
        scrubRangeEl.setAttribute("aria-valuetext", `${formatMs(displayMs)} trên ${formatMs(durationMs)}`);
        if (!skipRangeUpdate && !isScrubbing) {
          scrubRangeEl.value = String(Math.min(displayMs, durationMs));
        }
      } else {
        scrubRangeEl.disabled = true;
        scrubRangeEl.min = "0";
        scrubRangeEl.max = "0";
        scrubRangeEl.value = "0";
        scrubRangeEl.setAttribute("aria-valuenow", "0");
        scrubRangeEl.setAttribute("aria-valuetext", "Thời lượng chưa xác định");
      }
    }

    if (playheadNeedle && durationMs !== null && durationMs > 0) {
      const pct = Math.max(0, Math.min(100, (displayMs / durationMs) * 100));
      playheadNeedle.style.left = `${pct}%`;
    }
  }

  function buildCriterionLookup(criteria) {
    const map = new Map();
    if (!Array.isArray(criteria)) return map;
    for (const cr of criteria) {
      const id = cr?.id || cr?.criterion_id;
      if (id) map.set(String(id), cr);
    }
    return map;
  }

  function renderMarkers() {
    if (!markersEl) return;
    clearNode(markersEl);
    playheadNeedle = null;

    const evidences = Array.isArray(markerData.evidences) ? markerData.evidences : [];
    const transcript = markerData.transcript || {};
    const uncertainties = Array.isArray(transcript.uncertainty) ? transcript.uncertainty : [];
    const corrections = Array.isArray(transcript.corrections) ? transcript.corrections : [];
    const durationMs = getDurationMs();

    const spanItems = [];
    const absenceItems = [];

    for (const ev of evidences) {
      const type = String(ev?.evidence_type || "").toUpperCase();
      const startMs = resolveStartMs(ev);
      const endMs = resolveEndMs(ev);
      if (type === "ABSENCE_OBSERVED" || startMs === null) {
        absenceItems.push(ev);
      } else {
        const cr = markerData.criteriaById.get(String(ev?.criterion_id || ""));
        const crLabel = cr?.title || cr?.criterion_key || "Minh chứng";
        spanItems.push({
          kind: "evidence",
          id: ev?.id || "",
          criterionId: ev?.criterion_id || "",
          startMs,
          endMs: endMs !== null && endMs > startMs ? endMs : startMs,
          label: `${crLabel}: ${formatMs(startMs)}${endMs !== null ? `–${formatMs(endMs)}` : ""}`,
          raw: ev,
        });
      }
    }

    for (const item of uncertainties) {
      const startMs = resolveStartMs(item);
      if (startMs === null) continue;
      const endMs = resolveEndMs(item);
      const word = item?.baseline_text || "";
      spanItems.push({
        kind: "uncertainty",
        id: item?.span_id || "",
        startMs,
        endMs: endMs !== null && endMs > startMs ? endMs : startMs,
        label: `Chưa rõ nhận dạng${word ? ` ("${word}")` : ""}: ${formatMs(startMs)}`,
        raw: item,
      });
    }

    for (const item of corrections) {
      const startMs = resolveStartMs(item);
      if (startMs === null) continue;
      const endMs = resolveEndMs(item);
      const pair = item?.original && item?.suggested ? ` (${item.original} → ${item.suggested})` : "";
      spanItems.push({
        kind: "correction",
        id: item?.correction_id || "",
        startMs,
        endMs: endMs !== null && endMs > startMs ? endMs : startMs,
        label: `Gợi ý hiệu chỉnh${pair}: ${formatMs(startMs)}`,
        raw: item,
      });
    }

    spanItems.sort((a, b) => a.startMs - b.startMs);

    if (durationMs !== null && durationMs > 0) {
      const track = createEl("div", {
        className: "timeline-track",
        attrs: {
          role: "group",
          "aria-label": "Mốc minh chứng và điểm cần rà soát theo thời lượng âm thanh",
        },
      });
      playheadNeedle = createEl("div", {
        className: "timeline-playhead",
        attrs: { "aria-hidden": "true" },
      });
      const currentPct = Math.max(0, Math.min(100, (getCurrentMs() / durationMs) * 100));
      playheadNeedle.style.left = `${currentPct}%`;
      track.append(playheadNeedle);

      for (const item of spanItems) {
        const leftPct = Math.max(0, Math.min(99.2, (item.startMs / durationMs) * 100));
        const rawWidthPct = item.endMs > item.startMs ? ((item.endMs - item.startMs) / durationMs) * 100 : 1.2;
        const widthPct = Math.max(1.2, Math.min(100 - leftPct, rawWidthPct));
        const kindClass =
          item.kind === "uncertainty"
            ? " marker-uncertainty"
            : item.kind === "correction"
              ? " marker-correction"
              : "";
        const btn = createEl("button", {
          className: `timeline-marker${kindClass}`,
          type: "button",
          title: item.label,
          dataset: {
            markerKind: item.kind,
            evidenceId: item.id,
            startMs: item.startMs,
            endMs: item.endMs,
          },
          attrs: { "aria-label": item.label },
          on: {
            click: () => {
              seekTo(item.startMs, { autoPlay: false, reason: "marker" });
              if (markerSelectCallback) {
                markerSelectCallback({
                  kind: item.kind,
                  startMs: item.startMs,
                  endMs: item.endMs,
                  evidence: item.kind === "evidence" ? item.raw : null,
                  item: item.raw,
                });
              }
            },
          },
        });
        btn.style.left = `${leftPct}%`;
        if (item.kind === "evidence") {
          btn.style.width = `${widthPct}%`;
        }
        track.append(btn);
      }

      markersEl.append(track);
    } else {
      if (!durationFallbackEl) {
        markersEl.append(createEl("span", { className: "hint", text: "Thời lượng chưa xác định" }));
      }
      if (spanItems.length) {
        const chipRow = createEl("div", {
          className: "timeline-chips",
          attrs: { role: "group", "aria-label": "Danh sách mốc thời gian" },
        });
        for (const item of spanItems) {
          const chip = createEl("button", {
            className: "btn btn-sm timeline-chip mono",
            type: "button",
            text: formatMs(item.startMs),
            title: item.label,
            dataset: {
              markerKind: item.kind,
              evidenceId: item.id,
              startMs: item.startMs,
              endMs: item.endMs,
            },
            attrs: { "aria-label": item.label },
            on: {
              click: () => {
                seekTo(item.startMs, { autoPlay: false, reason: "marker-chip" });
                if (markerSelectCallback) {
                  markerSelectCallback({
                    kind: item.kind,
                    startMs: item.startMs,
                    endMs: item.endMs,
                    evidence: item.kind === "evidence" ? item.raw : null,
                    item: item.raw,
                  });
                }
              },
            },
          });
          chipRow.append(chip);
        }
        markersEl.append(chipRow);
      }
    }

    if (absenceItems.length) {
      const strip = createEl("div", {
        className: "timeline-absence-strip",
        attrs: { role: "group", "aria-label": "Minh chứng quan sát vắng mặt" },
      });
      strip.append(
        createEl("span", {
          className: "pill b-abstained",
          text: `Quan sát vắng mặt (${absenceItems.length})`,
        }),
      );
      for (const ev of absenceItems) {
        const cr = markerData.criteriaById.get(String(ev?.criterion_id || ""));
        const scope = ev?.coverage_scope || "Toàn phạm vi";
        const label = `${cr?.title || "Tiêu chí"}: ${scope}`;
        strip.append(
          createEl("button", {
            className: "btn btn-sm timeline-chip",
            type: "button",
            text: scope,
            title: `${label} (không có mốc phát âm thanh)`,
            dataset: {
              markerKind: "absence",
              evidenceId: ev?.id || "",
            },
            on: {
              click: () => {
                if (markerSelectCallback) {
                  markerSelectCallback({
                    kind: "absence",
                    startMs: null,
                    endMs: null,
                    evidence: ev,
                    item: ev,
                  });
                }
              },
            },
          }),
        );
      }
      markersEl.append(strip);
    }
  }

  function applyPendingSeekIfReady() {
    if (pendingSeekMs === null || audioEl.readyState < 1) return;
    const targetMs = pendingSeekMs;
    const shouldAutoPlay = pendingAutoPlay;
    pendingSeekMs = null;
    pendingAutoPlay = false;

    const durMs = getDurationMs();
    const clampedMs = durMs !== null ? Math.min(targetMs, durMs) : targetMs;
    audioEl.currentTime = clampedMs / 1000;
    updatePlayheadUi(clampedMs);
    if (seekCallback) {
      seekCallback({ ms: clampedMs, reason: "pending-metadata" });
    }
    if (shouldAutoPlay) {
      audioEl.play().catch(() => {});
    }
  }

  function seekTo(ms, seekOpts = {}) {
    if (ms === null || ms === undefined || ms === "") return false;
    const targetMs = Number(ms);
    if (!Number.isFinite(targetMs) || targetMs < 0) return false;

    const autoPlay = Boolean(seekOpts.autoPlay);
    const reason = seekOpts.reason || "seek";

    if (!audioEl.getAttribute("src") && !audioEl.src) {
      pendingSeekMs = targetMs;
      pendingAutoPlay = autoPlay;
      updatePlayheadUi(targetMs);
      return false;
    }

    if (audioEl.readyState < 1) {
      pendingSeekMs = targetMs;
      pendingAutoPlay = autoPlay;
      updatePlayheadUi(targetMs);
      if (audioEl.networkState === 0 || audioEl.preload === "none") {
        audioEl.load();
      }
      return true;
    }

    const durMs = getDurationMs();
    const clampedMs = durMs !== null ? Math.min(targetMs, durMs) : targetMs;
    pendingSeekMs = null;
    pendingAutoPlay = false;
    audioEl.currentTime = clampedMs / 1000;
    updatePlayheadUi(clampedMs);
    if (seekCallback) {
      seekCallback({ ms: clampedMs, reason });
    }
    if (autoPlay) {
      audioEl.play().catch(() => {});
    }
    return true;
  }

  function setPlaybackRate(speed) {
    const num = Number(speed);
    if (!Number.isFinite(num) || num <= 0) return;
    currentSpeed = num;
    audioEl.playbackRate = num;
    updateSpeedButtonStates();
  }

  function togglePlay() {
    if (!audioEl.getAttribute("src") && !audioEl.src) return false;
    if (audioEl.paused || audioEl.ended) {
      audioEl.play().catch((err) => {
        if (errorCallback) errorCallback(err);
      });
      return true;
    }
    audioEl.pause();
    return false;
  }

  function nudge(deltaMs) {
    const nextMs = Math.max(0, getCurrentMs() + Number(deltaMs || 0));
    return seekTo(nextMs, { autoPlay: false, reason: "nudge" });
  }

  function revokeCurrentBlob() {
    if (currentBlobUrl) {
      URL.revokeObjectURL(currentBlobUrl);
      currentBlobUrl = null;
    }
  }

  function clear() {
    loadSequence += 1;
    pendingSeekMs = null;
    pendingAutoPlay = false;
    isScrubbing = false;
    try {
      audioEl.pause();
    } catch {
      // Ignore pause errors on uninitialized elements.
    }
    audioEl.removeAttribute("src");
    audioEl.load();
    revokeCurrentBlob();
    markerData = {
      evidences: [],
      transcript: null,
      criteriaById: new Map(),
    };
    if (markersEl) clearNode(markersEl);
    playheadNeedle = null;
    updatePlayButtonState();
    updatePlayheadUi(0);
  }

  async function loadSubmissionAudio(submissionId) {
    const token = ++loadSequence;
    pendingSeekMs = null;
    pendingAutoPlay = false;
    try {
      audioEl.pause();
    } catch {
      // Ignore pause errors.
    }
    audioEl.removeAttribute("src");
    revokeCurrentBlob();
    updatePlayheadUi(0);

    if (!submissionId) {
      return { ok: false, durationMs: null };
    }

    const blobUrl = await fetchAudioBlobUrl(submissionId);
    if (token !== loadSequence) {
      URL.revokeObjectURL(blobUrl);
      return { ok: false, stale: true, durationMs: null };
    }

    currentBlobUrl = blobUrl;
    audioEl.src = blobUrl;
    audioEl.playbackRate = currentSpeed;
    audioEl.load();
    updatePlayheadUi(pendingSeekMs !== null ? pendingSeekMs : 0);
    return { ok: true, blobUrl, durationMs: getDurationMs() };
  }

  function loadBlob(blobOrFile) {
    const token = ++loadSequence;
    pendingSeekMs = null;
    pendingAutoPlay = false;
    revokeCurrentBlob();
    if (!blobOrFile) {
      clear();
      return null;
    }
    if (token !== loadSequence) return null;
    currentBlobUrl = URL.createObjectURL(blobOrFile);
    audioEl.src = currentBlobUrl;
    audioEl.playbackRate = currentSpeed;
    audioEl.load();
    updatePlayheadUi(0);
    return currentBlobUrl;
  }

  function setMarkers({ evidences = [], transcript = null, criteria = [] } = {}) {
    markerData = {
      evidences: Array.isArray(evidences) ? evidences : [],
      transcript: transcript || null,
      criteriaById: buildCriterionLookup(criteria),
    };
    renderMarkers();
    updatePlayheadUi();
  }

  function highlightInterval(startMs, endMs) {
    if (!markersEl) return;
    const hasBounds =
      startMs !== null &&
      startMs !== undefined &&
      endMs !== null &&
      endMs !== undefined &&
      Number.isFinite(Number(startMs)) &&
      Number.isFinite(Number(endMs));
    const targetStart = hasBounds ? Number(startMs) : null;
    const targetEnd = hasBounds ? Number(endMs) : null;

    for (const el of markersEl.querySelectorAll("[data-marker-kind]")) {
      if (!hasBounds || el.dataset.markerKind === "absence") {
        el.classList.remove("is-active", "is-evidence-highlight");
        continue;
      }
      const mStart = Number(el.dataset.startMs);
      const mEnd = Number(el.dataset.endMs);
      const overlaps =
        Number.isFinite(mStart) &&
        Number.isFinite(mEnd) &&
        (mEnd > mStart ? mEnd > targetStart && mStart < targetEnd : mStart >= targetStart && mStart <= targetEnd);
      el.classList.toggle("is-active", overlaps);
      el.classList.toggle("is-evidence-highlight", overlaps);
    }
  }

  function highlightEvidence(evidenceId) {
    if (!markersEl) return;
    const target = evidenceId ? String(evidenceId) : "";
    for (const el of markersEl.querySelectorAll("[data-evidence-id]")) {
      const match = Boolean(target && el.dataset.evidenceId === target);
      el.classList.toggle("is-active", match);
      el.classList.toggle("is-evidence-highlight", match);
    }
  }

  const abortController = new AbortController();
  const listenerOpts = { signal: abortController.signal };

  audioEl.addEventListener(
    "loadedmetadata",
    () => {
      applyPendingSeekIfReady();
      renderMarkers();
      updatePlayheadUi();
    },
    listenerOpts,
  );

  audioEl.addEventListener(
    "durationchange",
    () => {
      applyPendingSeekIfReady();
      renderMarkers();
      updatePlayheadUi();
    },
    listenerOpts,
  );

  audioEl.addEventListener(
    "timeupdate",
    () => {
      const ms = getCurrentMs();
      updatePlayheadUi(ms);
      if (timeCallback) {
        timeCallback(ms);
      }
    },
    listenerOpts,
  );

  audioEl.addEventListener("play", updatePlayButtonState, listenerOpts);
  audioEl.addEventListener("pause", updatePlayButtonState, listenerOpts);
  audioEl.addEventListener("ended", updatePlayButtonState, listenerOpts);
  audioEl.addEventListener("volumechange", updateVolumeButtonState, listenerOpts);
  audioEl.addEventListener(
    "error",
    () => {
      if (errorCallback && (audioEl.getAttribute("src") || audioEl.src)) {
        errorCallback(new Error("Không thể phát tệp âm thanh."));
      }
    },
    listenerOpts,
  );

  if (playPauseBtn) {
    playPauseBtn.addEventListener("click", () => togglePlay(), listenerOpts);
  }
  if (skipBackBtn) {
    skipBackBtn.addEventListener("click", () => nudge(-5000), listenerOpts);
  }
  if (skipForwardBtn) {
    skipForwardBtn.addEventListener("click", () => nudge(5000), listenerOpts);
  }
  if (volumeToggleBtn) {
    volumeToggleBtn.addEventListener(
      "click",
      () => {
        audioEl.muted = !audioEl.muted;
        updateVolumeButtonState();
      },
      listenerOpts,
    );
  }

  for (const btn of speedButtons) {
    btn.addEventListener(
      "click",
      () => {
        const speed = Number(btn.dataset.speed);
        if (Number.isFinite(speed) && speed > 0) {
          setPlaybackRate(speed);
        }
      },
      listenerOpts,
    );
  }

  if (scrubRangeEl) {
    const startScrub = () => {
      isScrubbing = true;
    };
    const endScrub = () => {
      isScrubbing = false;
    };
    scrubRangeEl.addEventListener("pointerdown", startScrub, listenerOpts);
    scrubRangeEl.addEventListener("mousedown", startScrub, listenerOpts);
    scrubRangeEl.addEventListener("touchstart", startScrub, listenerOpts);
    scrubRangeEl.addEventListener("pointerup", endScrub, listenerOpts);
    scrubRangeEl.addEventListener("mouseup", endScrub, listenerOpts);
    scrubRangeEl.addEventListener("touchend", endScrub, listenerOpts);
    scrubRangeEl.addEventListener(
      "input",
      () => {
        isScrubbing = true;
        updatePlayheadUi(Number(scrubRangeEl.value), true);
      },
      listenerOpts,
    );
    scrubRangeEl.addEventListener(
      "change",
      () => {
        isScrubbing = false;
        seekTo(Number(scrubRangeEl.value), { autoPlay: false, reason: "scrubber" });
      },
      listenerOpts,
    );
  }

  window.addEventListener("beforeunload", clear, listenerOpts);

  updatePlayButtonState();
  updateVolumeButtonState();
  updateSpeedButtonStates();
  updatePlayheadUi();

  return {
    loadSubmissionAudio,
    loadBlob,
    clear,
    destroy() {
      clear();
      abortController.abort();
    },
    seekTo,
    togglePlay,
    nudge,
    setPlaybackRate,
    setMarkers,
    highlightInterval,
    highlightEvidence,
    getDurationMs,
    getCurrentMs,
  };
}
