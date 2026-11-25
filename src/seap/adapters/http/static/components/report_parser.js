import { badgeClassFor, clearNode, createEl } from "../api_client.js";
import { formatProposalRationale, reviewerStatusLabel } from "../lib/formatters.js";

const META_LABEL_MAP = Object.freeze({
  student: "Mã sinh viên",
  "submission id": "Mã bài nộp",
  "assessment run": "Lượt đánh giá",
  "report version": "Phiên bản báo cáo",
});

function safeText(node) {
  return node ? node.textContent.trim() : "";
}

function findSectionByHeading(doc, keyword) {
  const target = String(keyword || "").toLowerCase();
  return (
    [...doc.querySelectorAll("section")].find((sec) =>
      safeText(sec.querySelector("h2")).toLowerCase().includes(target),
    ) || null
  );
}

function localizeMetaLabel(rawLabel) {
  const key = String(rawLabel || "").trim().toLowerCase();
  return META_LABEL_MAP[key] || rawLabel || "Thông tin";
}

function localizeCitationText(rawText) {
  const text = String(rawText || "").trim();
  if (!text) return "—";
  if (text.startsWith("SPAN_DIRECT [")) {
    return text.replace("SPAN_DIRECT [", "Trích đoạn [");
  }
  if (text.startsWith("ABSENCE_OBSERVED (")) {
    return text.replace("ABSENCE_OBSERVED (", "Quan sát vắng mặt (");
  }
  return text;
}

function extractHeaderSubtitle(doc, row) {
  const version = row?.report_version ?? row?.version;
  const isLatest = row?.is_latest === true;
  const mutedText = safeText(doc.querySelector(".sheet header .muted"));
  const versionMatch = mutedText.match(/v(\d+)/i);
  const resolvedVersion = version !== undefined && version !== null ? version : versionMatch?.[1] || "1";
  const latestTagText = isLatest ? "IS_LATEST" : "ARCHIVED (Not Latest)";
  const latestClass = isLatest ? "b-verified" : "b-abstained";

  return createEl(
    "p",
    { className: "report-subtitle" },
    createEl("span", { text: `Hồ sơ đánh giá bất biến · Phiên bản v${resolvedVersion}` }),
    createEl("span", {
      className: `pill ${latestClass}`,
      text: latestTagText,
    }),
  );
}

function renderMetaSection(doc, target) {
  const source = doc.querySelector(".meta");
  const section = createEl("section", { className: "snapshot-meta" });
  section.append(createEl("h2", { text: "Thông tin bài nộp" }));

  if (!source) {
    section.append(createEl("p", { className: "muted", text: "Không có thông tin bài nộp trong bản chụp." }));
    target.append(section);
    return;
  }

  const grid = createEl("dl", { className: "meta-grid" });
  for (const item of source.querySelectorAll(":scope > div")) {
    const rawLabel = safeText(item.querySelector("strong"));
    const textValue =
      [...item.childNodes]
        .filter((n) => n.nodeType === Node.TEXT_NODE)
        .map((n) => n.textContent.trim())
        .filter(Boolean)
        .join(" ") ||
      [...item.querySelectorAll(":scope > :not(strong)")].map(safeText).filter(Boolean).join(" ") ||
      safeText(item).replace(rawLabel, "").trim();

    const localizedLabel = localizeMetaLabel(rawLabel);
    const formattedValue =
      rawLabel.toLowerCase() === "report version" && textValue && !textValue.toLowerCase().startsWith("v")
        ? `v${textValue}`
        : textValue || "—";

    grid.append(
      createEl("dt", { text: localizedLabel }),
      createEl("dd", {
        className: rawLabel.toLowerCase().includes("id") || rawLabel.toLowerCase().includes("run") ? "mono" : "",
        text: formattedValue,
      }),
    );
  }
  section.append(grid);
  target.append(section);
}

function renderNoticeSection(doc, target) {
  const notice = doc.querySelector(".notice");
  if (!notice) return;
  const rawNotice = safeText(notice);
  const isBr15 = rawNotice.includes("BR-15") || rawNotice.toLowerCase().includes("pronunciation");
  const box = createEl("aside", {
    className: "notice",
    attrs: { "aria-label": isBr15 ? "Thông báo BR-15" : "Thông báo" },
  });
  if (isBr15) {
    box.append(
      createEl("p", {}, createEl("strong", { text: "BR-15 — Miễn trừ chấm phát âm: " }), "Pronunciation V0B không thuộc phạm vi chấm điểm rubric và không đóng góp vào điểm đánh giá chính thức."),
    );
  } else {
    box.append(createEl("p", { text: rawNotice || "—" }));
  }
  target.append(box);
}

function renderRationaleCell(sourceCell, targetCell) {
  if (!sourceCell) {
    targetCell.textContent = "—";
    return;
  }

  const mainChunks = [];
  const reviewerComments = [];

  for (const child of sourceCell.childNodes) {
    if (child.nodeType === Node.TEXT_NODE) {
      const txt = child.textContent.trim();
      if (txt) mainChunks.push(txt);
    } else if (child.nodeType === Node.ELEMENT_NODE) {
      const el = child;
      const txt = safeText(el);
      if (!txt) continue;
      if (el.classList?.contains("muted") || /^reviewer\s*:/i.test(txt)) {
        reviewerComments.push(txt.replace(/^reviewer\s*:\s*/i, "").trim());
      } else {
        mainChunks.push(txt);
      }
    }
  }

  if (mainChunks.length) {
    const formatted = formatProposalRationale(mainChunks.join(" ")) || mainChunks.join(" ");
    targetCell.append(createEl("p", { className: "rationale-text", text: formatted }));
  }
  for (const comment of reviewerComments) {
    targetCell.append(
      createEl(
        "p",
        { className: "reviewer-note" },
        createEl("strong", { text: "Nhận xét giảng viên: " }),
        comment || "—",
      ),
    );
  }
  if (!mainChunks.length && !reviewerComments.length) {
    targetCell.textContent = "—";
  }
}

function renderCitationsCell(sourceCell, targetCell) {
  if (!sourceCell) {
    targetCell.textContent = "—";
    return;
  }
  const liItems = [...sourceCell.querySelectorAll("li")];
  if (liItems.length) {
    const ul = createEl("ul");
    for (const li of liItems) {
      ul.append(createEl("li", { text: localizeCitationText(safeText(li)) }));
    }
    targetCell.append(ul);
    return;
  }
  const fallbackText = localizeCitationText(safeText(sourceCell));
  targetCell.textContent = fallbackText || "—";
}

function renderCriteriaSection(doc, target) {
  const section = findSectionByHeading(doc, "criteria") || doc.querySelector("main table")?.closest("section");
  const sourceTable = section?.querySelector("table") || doc.querySelector(".sheet table");
  const out = createEl("section", { className: "criteria-section" });
  out.append(createEl("h2", { text: "Đánh giá theo tiêu chí" }));

  const table = createEl("table", { className: "criteria-table" });
  const headers = [
    "Tiêu chí",
    "Điểm cuối",
    "Đề xuất AI",
    "Trạng thái",
    "Lý do / Ghi chú giảng viên",
    "Minh chứng trích dẫn",
  ];
  const thead = createEl("thead");
  const headRow = createEl("tr");
  for (const label of headers) {
    headRow.append(createEl("th", { text: label }));
  }
  thead.append(headRow);

  const tbody = createEl("tbody");
  const sourceRows = sourceTable ? [...sourceTable.querySelectorAll("tbody tr")] : [];
  const dataRows = sourceRows.filter((tr) => tr.querySelectorAll("th, td").length >= 2);

  if (!dataRows.length) {
    const emptyRow = createEl("tr");
    const emptyCell = createEl("td", {
      text: "Không có dữ liệu tiêu chí.",
      attrs: { colspan: "6" },
    });
    emptyRow.append(emptyCell);
    tbody.append(emptyRow);
  } else {
    for (const sourceRow of dataRows) {
      const cells = [...sourceRow.querySelectorAll("th, td")];
      const tr = createEl("tr");

      for (let i = 0; i < 6; i++) {
        const sourceCell = cells[i];
        const td = createEl("td");

        if (i === 1 || i === 2) {
          td.className = "mono score-value";
          td.textContent = safeText(sourceCell) || "—";
        } else if (i === 3) {
          const rawStatus = safeText(sourceCell).toUpperCase();
          const label = rawStatus ? reviewerStatusLabel(rawStatus) : "—";
          td.append(
            createEl("span", {
              className: `badge ${badgeClassFor(rawStatus.toLowerCase())}`,
              text: rawStatus ? `${label} (${rawStatus})` : "—",
              title: rawStatus || "",
            }),
          );
        } else if (i === 4) {
          renderRationaleCell(sourceCell, td);
        } else if (i === 5) {
          renderCitationsCell(sourceCell, td);
        } else {
          td.textContent = safeText(sourceCell) || "—";
        }
        tr.append(td);
      }
      tbody.append(tr);
    }
  }

  table.append(thead, tbody);
  out.append(table);
  target.append(out);
}

function renderTranscriptSection(doc, target) {
  const source = doc.querySelector(".transcript") || findSectionByHeading(doc, "transcript");
  if (!source) return;

  const out = createEl("section", { className: "transcript-section" });
  out.append(createEl("h2", { text: "Bản ghi nhận dạng (Transcript)" }));
  const content = source.classList?.contains("transcript")
    ? safeText(source)
    : safeText(source.querySelector(".transcript, p, pre, div"));
  out.append(
    createEl("div", {
      className: "transcript transcript-prose",
      text: content || safeText(source) || "—",
    }),
  );
  target.append(out);
}

export function renderLocalizedReportSnapshot(sheetEl, html, row = null) {
  if (!sheetEl) return null;
  const parsed = new DOMParser().parseFromString(String(html || ""), "text/html");
  clearNode(sheetEl);

  const header = createEl("header", { className: "report-header" });
  header.append(
    createEl("h1", { text: "Báo cáo Đánh giá Thuyết trình" }),
    extractHeaderSubtitle(parsed, row),
  );
  sheetEl.append(header);

  renderMetaSection(parsed, sheetEl);
  renderNoticeSection(parsed, sheetEl);
  renderCriteriaSection(parsed, sheetEl);
  renderTranscriptSection(parsed, sheetEl);

  const sourceFooter = parsed.querySelector(".sheet footer, footer");
  if (sourceFooter) {
    sheetEl.append(
      createEl("footer", {
        className: "muted",
        text: "Xuất từ bản chụp đánh giá bất biến · SEAP",
      }),
    );
  }

  return {
    hasMeta: Boolean(parsed.querySelector(".meta")),
    hasCriteria: Boolean(parsed.querySelector("table")),
    hasTranscript: Boolean(parsed.querySelector(".transcript")),
  };
}

export async function verifySnapshotSha256(htmlText, expectedHex) {
  const expected = String(expectedHex || "").trim().toLowerCase();
  const hasCrypto = Boolean(globalThis.crypto?.subtle) && typeof TextEncoder !== "undefined";
  if (!expected || !htmlText || !hasCrypto) {
    return {
      verified: false,
      supported: hasCrypto,
      actualHex: null,
      expectedHex: expected || null,
    };
  }
  const bytes = new TextEncoder().encode(String(htmlText));
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const actualHex = Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
  return {
    verified: actualHex === expected,
    supported: true,
    actualHex,
    expectedHex: expected,
  };
}
