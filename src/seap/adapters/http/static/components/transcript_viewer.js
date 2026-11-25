import { clearNode, createEl, formatMs } from "../api_client.js";

const containerStateMap = new WeakMap();

function getContainerState(container) {
  let state = containerStateMap.get(container);
  if (!state) {
    state = {
      lastTokenIndex: null,
      dragJustCompleted: false,
      activePlayheadEl: null,
      boundEvents: false,
      tokenSelectHandler: null,
      rangeSelectHandler: null,
      evidenceHoverHandler: null,
      evidences: [],
      timingMode: "NEEDS_MANUAL_ALIGNMENT",
    };
    containerStateMap.set(container, state);
  }
  return state;
}

function wordStartMs(item) {
  if (!item || typeof item !== "object") return null;
  if (item.start_ms != null && Number.isFinite(Number(item.start_ms))) return Math.round(Number(item.start_ms));
  if (item.start_sec != null && Number.isFinite(Number(item.start_sec))) return Math.round(Number(item.start_sec) * 1000);
  if (item.start != null && Number.isFinite(Number(item.start))) return Math.round(Number(item.start) * 1000);
  return null;
}

function wordEndMs(item) {
  if (!item || typeof item !== "object") return null;
  if (item.end_ms != null && Number.isFinite(Number(item.end_ms))) return Math.round(Number(item.end_ms));
  if (item.end_sec != null && Number.isFinite(Number(item.end_sec))) return Math.round(Number(item.end_sec) * 1000);
  if (item.end != null && Number.isFinite(Number(item.end))) return Math.round(Number(item.end) * 1000);
  return null;
}

function wordText(word) {
  if (!word || typeof word !== "object") return "";
  return String(word.word ?? word.text ?? "").trim();
}

function scrollElementIntoView(el) {
  if (!el || typeof el.scrollIntoView !== "function") return;
  const reduced =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  el.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
}

export function deriveTimingMode(transcript) {
  if (!transcript || typeof transcript !== "object") return "NEEDS_MANUAL_ALIGNMENT";
  const explicit = String(transcript.timing_mode || transcript.alignment_mode || "").toUpperCase();
  if (explicit === "WORD_TIMING" || explicit === "SEGMENT_ONLY" || explicit === "NEEDS_MANUAL_ALIGNMENT") {
    return explicit;
  }
  const words = Array.isArray(transcript.words) ? transcript.words : [];
  if (
    words.some((w) => {
      const s = wordStartMs(w);
      const e = wordEndMs(w);
      return s !== null && e !== null && e > s;
    })
  ) {
    return "WORD_TIMING";
  }
  const segments = Array.isArray(transcript.segments) ? transcript.segments : [];
  if (
    segments.some((seg) => {
      const s = wordStartMs(seg);
      const e = wordEndMs(seg);
      return s !== null && e !== null && e >= s;
    })
  ) {
    return "SEGMENT_ONLY";
  }
  return "NEEDS_MANUAL_ALIGNMENT";
}

export function deriveEvidenceExcerpt(words, startMs, endMs) {
  if (!Array.isArray(words) || !words.length) return "";
  const s = Number(startMs);
  const e = Number(endMs);
  if (!Number.isFinite(s) || !Number.isFinite(e) || e <= s) return "";

  const matched = [];
  for (const w of words) {
    const ws = wordStartMs(w);
    const we = wordEndMs(w);
    if (ws === null || we === null) continue;
    if (we > s && ws < e) {
      const text = wordText(w);
      if (text) matched.push(text);
    }
  }
  return matched.join(" ").trim();
}

export function clearEvidenceHighlight(container) {
  if (!container) return;
  for (const el of container.querySelectorAll(".is-evidence-highlight, .is-selected-span")) {
    el.classList.remove("is-evidence-highlight", "is-selected-span");
  }
}

export function highlightEvidenceOverlap(container, startMs, endMs) {
  if (!container) return [];
  for (const el of container.querySelectorAll(".is-evidence-highlight")) {
    el.classList.remove("is-evidence-highlight");
  }
  if (startMs === null || startMs === undefined || endMs === null || endMs === undefined) {
    return [];
  }
  const s = Number(startMs);
  const e = Number(endMs);
  if (!Number.isFinite(s) || !Number.isFinite(e)) return [];

  const targets = [
    ...container.querySelectorAll(".transcript-token[data-start-ms][data-end-ms]"),
    ...container.querySelectorAll(".transcript-segment[data-start-ms][data-end-ms]"),
  ];
  const matched = [];
  for (const el of targets) {
    const es = Number(el.dataset.startMs);
    const ee = Number(el.dataset.endMs);
    if (!Number.isFinite(es) || !Number.isFinite(ee)) continue;
    const overlaps = ee > es ? ee > s && es < e : es >= s && es <= e;
    if (overlaps) {
      el.classList.add("is-evidence-highlight");
      matched.push(el);
    }
  }
  if (matched.length) {
    scrollElementIntoView(matched[0]);
  }
  return matched;
}

export function updatePlayheadToken(container, ms, timingMode = "WORD_TIMING") {
  if (!container) return null;
  const state = getContainerState(container);
  const tMs = Number(ms);

  if (timingMode === "NEEDS_MANUAL_ALIGNMENT" || !Number.isFinite(tMs)) {
    for (const el of container.querySelectorAll(".active-token, .active-segment")) {
      el.classList.remove("active-token", "active-segment");
    }
    state.activePlayheadEl = null;
    return null;
  }

  const selector =
    timingMode === "SEGMENT_ONLY"
      ? ".transcript-segment[data-start-ms][data-end-ms]"
      : ".transcript-token[data-start-ms][data-end-ms]";
  const activeClass = timingMode === "SEGMENT_ONLY" ? "active-segment" : "active-token";

  let active = null;
  for (const el of container.querySelectorAll(selector)) {
    const s = Number(el.dataset.startMs);
    const e = Number(el.dataset.endMs);
    const isHit =
      el.dataset.startMs !== "" &&
      el.dataset.endMs !== "" &&
      Number.isFinite(s) &&
      Number.isFinite(e) &&
      tMs >= s &&
      tMs <= e;
    el.classList.toggle(activeClass, isHit);
    if (isHit && !active) {
      active = el;
    }
  }

  if (active && active !== state.activePlayheadEl) {
    state.activePlayheadEl = active;
    scrollElementIntoView(active);
  } else if (!active) {
    state.activePlayheadEl = null;
  }
  return active;
}

function overlappingEvidences(evidences, startMs, endMs) {
  if (!Array.isArray(evidences) || startMs === null || endMs === null) return [];
  return evidences.filter((ev) => {
    const s = wordStartMs(ev);
    const e = wordEndMs(ev);
    if (s === null || e === null) return false;
    return e > s ? e > startMs && s < endMs : s >= startMs && s <= endMs;
  });
}

function matchingUncertainty(uncertainties, idx, startMs, endMs) {
  if (!Array.isArray(uncertainties)) return null;
  return (
    uncertainties.find((u) => {
      if (u?.token_index !== undefined && u?.token_index !== null && Number(u.token_index) === idx) {
        return true;
      }
      const us = wordStartMs(u);
      const ue = wordEndMs(u);
      if (us === null || ue === null || startMs === null || endMs === null) return false;
      return ue > us ? ue > startMs && us < endMs : us >= startMs && us <= endMs;
    }) || null
  );
}

function setRovingFocus(container, targetToken) {
  for (const el of container.querySelectorAll(".transcript-token[data-index]")) {
    el.setAttribute("tabindex", el === targetToken ? "0" : "-1");
  }
}

function bindContainerListeners(container) {
  const state = getContainerState(container);
  if (state.boundEvents) return;
  state.boundEvents = true;

  container.addEventListener("mouseup", () => {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount || !sel.toString().trim()) {
      return;
    }
    const range = sel.getRangeAt(0);
    if (!container.contains(range.commonAncestorContainer) && !range.intersectsNode(container)) {
      return;
    }

    const tokens = [...container.querySelectorAll(".transcript-token[data-index]")];
    const intersected = tokens.filter((tokenEl) => {
      try {
        return range.intersectsNode(tokenEl);
      } catch {
        return false;
      }
    });
    if (!intersected.length) return;

    const timed = intersected.filter(
      (el) => el.dataset.startMs !== "" && el.dataset.endMs !== "",
    );
    if (!timed.length) return;

    const minIdx = Number(timed[0].dataset.index);
    const maxIdx = Number(timed[timed.length - 1].dataset.index);
    const spanTokens = tokens.filter((el) => {
      const idx = Number(el.dataset.index);
      return idx >= minIdx && idx <= maxIdx;
    });

    for (const el of tokens) {
      el.classList.toggle("is-selected-span", spanTokens.includes(el));
    }

    const first = spanTokens[0];
    const last = spanTokens[spanTokens.length - 1];
    const startMs = Number(first.dataset.startMs);
    const endMs = Number(last.dataset.endMs);
    if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return;

    const text = spanTokens.map((el) => el.textContent).join(" ").trim();
    const wordIndices = spanTokens.map((el) => Number(el.dataset.index));
    state.lastTokenIndex = maxIdx;
    state.dragJustCompleted = true;
    setTimeout(() => {
      state.dragJustCompleted = false;
    }, 0);

    if (typeof state.rangeSelectHandler === "function") {
      state.rangeSelectHandler({ startMs, endMs, text, wordIndices, shiftKey: false });
    } else if (typeof state.tokenSelectHandler === "function") {
      state.tokenSelectHandler({ startMs, endMs, text, wordIndices, shiftKey: false });
    }
  });

  container.addEventListener("keydown", (event) => {
    const active = event.target?.closest?.(".transcript-token[data-index]");
    if (!active || !container.contains(active)) return;
    const tokens = [...container.querySelectorAll(".transcript-token[data-index]")];
    const currentPos = tokens.indexOf(active);
    if (currentPos < 0) return;

    if (event.key === "ArrowRight") {
      event.preventDefault();
      const next = tokens[Math.min(tokens.length - 1, currentPos + 1)];
      if (next) {
        setRovingFocus(container, next);
        next.focus();
      }
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      const prev = tokens[Math.max(0, currentPos - 1)];
      if (prev) {
        setRovingFocus(container, prev);
        prev.focus();
      }
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      active.click();
    }
  });
}

function buildCorrectionSpans(text, corrections) {
  const valid = (Array.isArray(corrections) ? corrections : [])
    .map((c) => {
      const target = String(c?.suggested || c?.original || "").trim();
      const alt = String(c?.original || "").trim();
      return { raw: c, target, alt };
    })
    .filter((item) => item.target || item.alt);

  if (!valid.length) {
    return [document.createTextNode(text)];
  }

  const lowerText = text.toLowerCase();
  const spans = [];
  let cursor = 0;

  for (const item of valid) {
    let idx = item.target ? lowerText.indexOf(item.target.toLowerCase(), cursor) : -1;
    let matchedLen = item.target.length;
    if (idx < 0 && item.alt) {
      idx = lowerText.indexOf(item.alt.toLowerCase(), cursor);
      matchedLen = item.alt.length;
    }
    if (idx < 0 || matchedLen <= 0) continue;
    if (idx > cursor) {
      spans.push(document.createTextNode(text.slice(cursor, idx)));
    }
    const matchedText = text.slice(idx, idx + matchedLen);
    const c = item.raw;
    const startMs = wordStartMs(c);
    const endMs = wordEndMs(c);
    const mark = createEl("mark", {
      className: "transcript-token is-corrected-word",
      text: matchedText,
      title: `${c.category || "Hiệu chỉnh"}: ${c.original || ""} → ${c.suggested || ""}${
        c.status ? ` (${c.status})` : ""
      }${startMs !== null ? ` · ${formatMs(startMs)}` : ""}`,
      dataset: {
        startMs: startMs !== null ? startMs : "",
        endMs: endMs !== null ? endMs : "",
      },
      attrs: { tabindex: "0", role: "button" },
    });
    spans.push(mark);
    cursor = idx + matchedLen;
  }

  if (cursor < text.length) {
    spans.push(document.createTextNode(text.slice(cursor)));
  }
  return spans.length ? spans : [document.createTextNode(text)];
}

function groupWordsIntoParagraphs(words, segments) {
  const validSegs = (Array.isArray(segments) ? segments : [])
    .map((seg, idx) => ({
      index: idx,
      startMs: wordStartMs(seg),
      endMs: wordEndMs(seg),
    }))
    .filter((s) => s.startMs !== null && s.endMs !== null);

  if (!validSegs.length) {
    return [{ segIndex: 0, startMs: null, endMs: null, items: words.map((w, i) => ({ word: w, index: i })) }];
  }

  const buckets = new Map();
  const orphanBucket = [];
  for (let i = 0; i < words.length; i++) {
    const w = words[i];
    const ws = wordStartMs(w);
    const seg =
      ws !== null
        ? validSegs.find((s) => ws >= s.startMs && ws <= s.endMs) ||
          validSegs.find((s) => ws < s.endMs) ||
          validSegs[validSegs.length - 1]
        : null;
    if (seg) {
      if (!buckets.has(seg.index)) {
        buckets.set(seg.index, {
          segIndex: seg.index,
          startMs: seg.startMs,
          endMs: seg.endMs,
          items: [],
        });
      }
      buckets.get(seg.index).items.push({ word: w, index: i });
    } else {
      orphanBucket.push({ word: w, index: i });
    }
  }

  const groups = [...buckets.values()].sort((a, b) => a.segIndex - b.segIndex);
  if (orphanBucket.length) {
    groups.push({ segIndex: groups.length, startMs: null, endMs: null, items: orphanBucket });
  }
  return groups;
}

export function renderTranscriptProse(container, options = {}) {
  if (!container) return { timingMode: "NEEDS_MANUAL_ALIGNMENT" };
  clearNode(container);
  bindContainerListeners(container);

  const state = getContainerState(container);
  const transcript = options.transcript || {};
  const mode = options.mode === "corrected" ? "corrected" : "raw";
  const timingMode = options.timingMode || deriveTimingMode(transcript);
  const evidences = Array.isArray(options.evidences) ? options.evidences : [];
  const words = Array.isArray(transcript.words) ? transcript.words : [];
  const segments = Array.isArray(transcript.segments) ? transcript.segments : [];
  const uncertainties = Array.isArray(transcript.uncertainty) ? transcript.uncertainty : [];
  const corrections = Array.isArray(transcript.corrections) ? transcript.corrections : [];
  const rawText = String(transcript.raw_text || transcript.text || "");
  const correctedText = String(transcript.corrected_text ?? rawText);

  state.lastTokenIndex = null;
  state.dragJustCompleted = false;
  state.activePlayheadEl = null;
  state.evidences = evidences;
  state.timingMode = timingMode;
  const rawTokenHandler = options["onTokenSelect"];
  const rawRangeHandler = options["onRangeSelect"];
  const rawHoverHandler = options["onEvidenceHover"];
  state.tokenSelectHandler = typeof rawTokenHandler === "function" ? rawTokenHandler : null;
  state.rangeSelectHandler = typeof rawRangeHandler === "function" ? rawRangeHandler : null;
  state.evidenceHoverHandler = typeof rawHoverHandler === "function" ? rawHoverHandler : null;

  const proseRoot = createEl("div", { className: "transcript-prose" });

  if (mode === "corrected") {
    if (!correctedText.trim()) {
      container.append(createEl("p", { className: "empty-state", text: "Chưa có bản hiệu chỉnh." }));
      return { timingMode };
    }

    const canMatchSegmentsInText =
      segments.length > 0 &&
      correctedText.trim() === rawText.trim() &&
      segments.every((seg) => Boolean(String(seg?.text || "").trim()));

    if (canMatchSegmentsInText) {
      for (const seg of segments) {
        const sMs = wordStartMs(seg);
        const eMs = wordEndMs(seg);
        const segText = String(seg.text || "").trim();
        const segBlock = createEl("div", {
          className: "transcript-segment",
          dataset: {
            startMs: sMs !== null ? sMs : "",
            endMs: eMs !== null ? eMs : "",
          },
          attrs: { tabindex: "0", role: "button" },
          on: {
            click: (event) => {
              if (event.target?.closest?.(".is-corrected-word")) return;
              if (sMs !== null && state.tokenSelectHandler) {
                state.tokenSelectHandler({
                  startMs: sMs,
                  endMs: eMs,
                  text: segText,
                  wordIndices: [],
                  shiftKey: false,
                  isSegment: true,
                });
              }
            },
          },
        });
        segBlock.append(
          createEl("span", {
            className: "transcript-segment-time",
            text: sMs !== null ? formatMs(sMs) : "—",
          }),
          createEl("p", { className: "transcript-paragraph" }, ...buildCorrectionSpans(segText, corrections)),
        );
        proseRoot.append(segBlock);
      }
    } else {
      const p = createEl("p", { className: "transcript-paragraph" }, ...buildCorrectionSpans(correctedText, corrections));
      proseRoot.append(p);

      if (segments.length) {
        const segSyncBar = createEl("div", {
          className: "timeline-chips",
          attrs: { role: "group", "aria-label": "Mốc đoạn âm thanh gốc" },
        });
        segSyncBar.append(createEl("span", { className: "hint", text: "Đồng bộ đoạn gốc:" }));
        for (const seg of segments) {
          const sMs = wordStartMs(seg);
          const eMs = wordEndMs(seg);
          if (sMs === null) continue;
          segSyncBar.append(
            createEl("button", {
              className: "btn btn-sm timeline-chip mono",
              type: "button",
              text: `${formatMs(sMs)}${eMs !== null ? `–${formatMs(eMs)}` : ""}`,
              title: String(seg.text || "").slice(0, 120),
              dataset: { startMs: sMs, endMs: eMs !== null ? eMs : sMs },
              on: {
                click: () => {
                  if (state.tokenSelectHandler) {
                    state.tokenSelectHandler({
                      startMs: sMs,
                      endMs: eMs,
                      text: String(seg.text || ""),
                      wordIndices: [],
                      shiftKey: false,
                      isSegment: true,
                    });
                  }
                },
              },
            }),
          );
        }
        proseRoot.append(segSyncBar);
      }
    }

    for (const markEl of proseRoot.querySelectorAll(".is-corrected-word")) {
      markEl.addEventListener("click", (event) => {
        event.stopPropagation();
        const sMs = markEl.dataset.startMs !== "" ? Number(markEl.dataset.startMs) : null;
        const eMs = markEl.dataset.endMs !== "" ? Number(markEl.dataset.endMs) : null;
        if (sMs !== null && state.tokenSelectHandler) {
          state.tokenSelectHandler({
            startMs: sMs,
            endMs: eMs,
            text: markEl.textContent,
            wordIndices: [],
            shiftKey: false,
            isCorrection: true,
          });
        }
      });
    }

    if (corrections.length) {
      const list = createEl("div", {
        className: "correction-list",
        attrs: { role: "group", "aria-label": "Danh sách điểm hiệu chỉnh gợi ý" },
      });
      list.append(createEl("span", { className: "hint", text: `Gợi ý hiệu chỉnh (${corrections.length}):` }));
      for (const c of corrections) {
        const sMs = wordStartMs(c);
        const eMs = wordEndMs(c);
        const label = `${c.original || "?"} → ${c.suggested || "?"}${sMs !== null ? ` · ${formatMs(sMs)}` : ""}`;
        list.append(
          createEl("button", {
            className: "btn btn-sm timeline-chip",
            type: "button",
            text: label,
            title: `${c.category || "Hiệu chỉnh"} · ${c.status || "UNVERIFIED"}`,
            on: {
              click: () => {
                if (sMs !== null && state.tokenSelectHandler) {
                  state.tokenSelectHandler({
                    startMs: sMs,
                    endMs: eMs,
                    text: c.suggested || c.original || "",
                    wordIndices: [],
                    shiftKey: false,
                    isCorrection: true,
                  });
                }
              },
            },
          }),
        );
      }
      proseRoot.append(list);
    }

    container.append(proseRoot);
    return { timingMode };
  }

  // Raw Mode
  if (timingMode === "WORD_TIMING" && words.length) {
    const groups = groupWordsIntoParagraphs(words, segments);
    let firstTokenAssigned = false;

    for (const group of groups) {
      const para = createEl("p", {
        className: "transcript-paragraph",
        dataset: { segmentIndex: group.segIndex },
      });

      if (group.startMs !== null) {
        para.append(
          createEl("span", {
            className: "transcript-segment-time",
            text: `[${formatMs(group.startMs)}] `,
          }),
        );
      }

      group.items.forEach((entry, offset) => {
        const w = entry.word;
        const idx = entry.index;
        const label = wordText(w);
        const startMs = wordStartMs(w);
        const endMs = wordEndMs(w);
        const evHits = overlappingEvidences(evidences, startMs, endMs);
        const uncHit = matchingUncertainty(uncertainties, idx, startMs, endMs);

        let className = "transcript-token";
        if (evHits.length) className += " has-evidence";
        if (uncHit) className += " has-uncertainty";

        const titleParts = [];
        if (startMs !== null) titleParts.push(formatMs(startMs));
        if (uncHit) {
          titleParts.push(`Chưa rõ: ${uncHit.uncertainty_type || "ASR"}`);
        }
        if (evHits.length) {
          titleParts.push(`${evHits.length} minh chứng liên kết`);
        }

        const isFirst = !firstTokenAssigned;
        firstTokenAssigned = true;

        const tokenEl = createEl("span", {
          className,
          text: label,
          title: titleParts.join(" · "),
          dataset: {
            index: idx,
            startMs: startMs !== null ? startMs : "",
            endMs: endMs !== null ? endMs : "",
          },
          attrs: {
            tabindex: isFirst ? "0" : "-1",
            role: "button",
            "aria-label": startMs !== null ? `${label}, mốc ${formatMs(startMs)}` : label,
          },
          on: {
            mouseenter: () => {
              if (state.evidenceHoverHandler) {
                state.evidenceHoverHandler(evHits, { index: idx, startMs, endMs, text: label });
              }
            },
            mouseleave: () => {
              if (state.evidenceHoverHandler) {
                state.evidenceHoverHandler([], null);
              }
            },
            click: (event) => {
              const sel = window.getSelection();
              if ((sel && !sel.isCollapsed && sel.toString().trim().length > 0) || state.dragJustCompleted) {
                state.dragJustCompleted = false;
                return;
              }
              setRovingFocus(container, tokenEl);

              if (event.shiftKey && state.lastTokenIndex !== null) {
                sel?.removeAllRanges?.();
                const lo = Math.min(state.lastTokenIndex, idx);
                const hi = Math.max(state.lastTokenIndex, idx);
                const allTokens = [...container.querySelectorAll(".transcript-token[data-index]")];
                const rangeTokens = allTokens.filter((el) => {
                  const n = Number(el.dataset.index);
                  return n >= lo && n <= hi;
                });
                for (const el of allTokens) {
                  el.classList.toggle("is-selected-span", rangeTokens.includes(el));
                }
                const first = rangeTokens[0];
                const last = rangeTokens[rangeTokens.length - 1];
                const rangeStartMs = first?.dataset.startMs !== "" ? Number(first.dataset.startMs) : startMs;
                const rangeEndMs = last?.dataset.endMs !== "" ? Number(last.dataset.endMs) : endMs;
                const rangeText = rangeTokens.map((el) => el.textContent).join(" ").trim();
                const wordIndices = rangeTokens.map((el) => Number(el.dataset.index));

                if (typeof state.rangeSelectHandler === "function") {
                  state.rangeSelectHandler({
                    startMs: rangeStartMs,
                    endMs: rangeEndMs,
                    text: rangeText,
                    wordIndices,
                    shiftKey: true,
                  });
                } else if (typeof state.tokenSelectHandler === "function") {
                  state.tokenSelectHandler({
                    startMs: rangeStartMs,
                    endMs: rangeEndMs,
                    text: rangeText,
                    wordIndices,
                    shiftKey: true,
                  });
                }
                return;
              }

              for (const el of container.querySelectorAll(".transcript-token.is-selected-span")) {
                el.classList.remove("is-selected-span");
              }
              tokenEl.classList.add("is-selected-span");
              state.lastTokenIndex = idx;

              if (typeof state.tokenSelectHandler === "function") {
                state.tokenSelectHandler({
                  startMs,
                  endMs,
                  text: label,
                  wordIndices: [idx],
                  shiftKey: false,
                  element: tokenEl,
                });
              }
            },
          },
        });

        para.append(tokenEl);
        if (offset < group.items.length - 1) {
          para.append(document.createTextNode(" "));
        }
      });

      proseRoot.append(para);
    }
    container.append(proseRoot);
    return { timingMode };
  }

  if (timingMode === "SEGMENT_ONLY" && segments.length) {
    for (let i = 0; i < segments.length; i++) {
      const seg = segments[i];
      const sMs = wordStartMs(seg);
      const eMs = wordEndMs(seg);
      const text = String(seg?.text || "").trim();
      if (!text) continue;
      const segEl = createEl("div", {
        className: "transcript-segment",
        dataset: {
          segmentIndex: i,
          startMs: sMs !== null ? sMs : "",
          endMs: eMs !== null ? eMs : "",
        },
        attrs: { tabindex: "0", role: "button" },
        on: {
          click: () => {
            if (typeof state.tokenSelectHandler === "function") {
              state.tokenSelectHandler({
                startMs: sMs,
                endMs: eMs,
                text,
                wordIndices: [],
                shiftKey: false,
                isSegment: true,
                element: segEl,
              });
            }
          },
          keydown: (event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              segEl.click();
            }
          },
        },
      });
      segEl.append(
        createEl("span", {
          className: "transcript-segment-time",
          text: sMs !== null ? `${formatMs(sMs)}${eMs !== null ? `–${formatMs(eMs)}` : ""}` : "—",
        }),
        createEl("span", { text }),
      );
      proseRoot.append(segEl);
    }
    container.append(proseRoot);
    return { timingMode };
  }

  if (!rawText.trim()) {
    container.append(createEl("p", { className: "empty-state", text: "Chưa có transcript." }));
    return { timingMode };
  }

  proseRoot.append(createEl("p", { className: "transcript-paragraph", text: rawText }));
  container.append(proseRoot);
  return { timingMode };
}
