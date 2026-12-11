const $ = (id) => document.getElementById(id);
const state = { fileId: null, filename: "", pageCount: 0, page: 0, tool: "select", zoom: 1, drag: null, pendingPoint: null, searchMatch: null, selectedSpan: null, addTextPoint: null, addTextStyle: null, textSpans: [], moveDrag: null, moveSelected: null, textLayoutRequest: 0, canUndo: false, canRedo: false, measureMode: false, measurePoints: [], piiMatches: [] };

function setStatus(message, error = false) {
  $("statusText").textContent = message;
  $("statusText").style.color = error ? "#c33b3b" : "#8994a2";
}
function drawSearchMark() {
  layer?.querySelector(".search-mark")?.remove();
  if (!state.searchMatch || state.searchMatch.page !== state.page) return;
  const mark = document.createElement("div");
  mark.className = "search-mark";
  mark.style.left = `${state.searchMatch.x * 100}%`;
  mark.style.top = `${state.searchMatch.y * 100}%`;
  mark.style.width = `${state.searchMatch.w * 100}%`;
  mark.style.height = `${state.searchMatch.h * 100}%`;
  layer.appendChild(mark);
}
function clearDirectSelection() {
  state.selectedSpan = null;
  state.addTextPoint = null;
  state.addTextStyle = null;
  $("applyDirectEdit").textContent = "Terapkan perubahan langsung";
  $("clearDirectSelection").textContent = "Batalkan pilihan";
  $("selectedOriginal").value = "";
  $("selectedReplacement").value = "";
  $("selectedFontInfo").textContent = "Font: — · Ukuran: —";
  ["directFontFamily","directFontSize","directFontColor","directBold","directItalic","directUnderline"].forEach(id => $(id).disabled = true);
  ["directBold","directItalic","directUnderline"].forEach(id => $(id).checked = false);
  $("directFontSize").value = "";
  $("applyDirectEdit").disabled = true;
  $("clearDirectSelection").disabled = true;
  document.querySelectorAll(".text-overlay-span.selected").forEach(el => el.classList.remove("selected"));
  layer?.querySelector(".inline-edit-wrap")?.remove();
}

function fontFamilyForInlineEditor(fontName) {
  const name = String(fontName || "").toLowerCase();
  if (name.includes("times") || name.includes("serif") || name.includes("cambria") || name.includes("georgia")) {
    return '"Times New Roman", Times, serif';
  }
  if (name.includes("courier") || name.includes("mono")) return '"Courier New", Courier, monospace';
  if (name.includes("calibri")) return "Calibri, Arial, sans-serif";
  if (name.includes("verdana")) return "Verdana, Arial, sans-serif";
  return "Arial, Helvetica, sans-serif";
}

function updateInlineEditorStyle() {
  const editor = layer.querySelector("#inlineTextEditor");
  const span = state.selectedSpan || state.addTextStyle;
  if (!editor || !span) return;
  const chosenSize = Number($("directFontSize").value) || Number(span.size) || 12;
  const originalPx = Math.max(9, span.h * layer.clientHeight * 0.76);
  const fontPx = originalPx * chosenSize / Math.max(Number(span.size) || chosenSize, 1);
  editor.style.fontFamily = $("directFontFamily").value === "original"
    ? fontFamilyForInlineEditor(span.font)
    : ({
        helvetica: "Arial, Helvetica, sans-serif",
        arial: "Arial, Helvetica, sans-serif",
        times: '"Times New Roman", Times, serif',
        courier: '"Courier New", Courier, monospace',
        calibri: "Calibri, Arial, sans-serif",
        verdana: "Verdana, Arial, sans-serif"
      }[$("directFontFamily").value] || "Arial, sans-serif");
  editor.style.fontSize = `${fontPx}px`;
  editor.style.lineHeight = `${Math.max(fontPx * 1.25, 12)}px`;
  editor.style.fontWeight = $("directBold").checked ? "700" : "400";
  editor.style.fontStyle = $("directItalic").checked ? "italic" : "normal";
  editor.style.textDecoration = $("directUnderline").checked ? "underline" : "none";
  editor.style.color = $("directFontColor").value || "#000000";
  resizeInlineEditor();
}

function resizeInlineEditor() {
  const editor = layer.querySelector("#inlineTextEditor");
  const wrap = layer.querySelector(".inline-edit-wrap");
  if (!editor || !wrap) return;
  editor.style.height = "auto";
  const minHeight = Math.max(28, parseFloat(editor.style.lineHeight || "16") + 10);
  editor.style.height = `${Math.max(editor.scrollHeight, minHeight)}px`;
  const actionBar = wrap.querySelector(".inline-editor-actions");
  if (actionBar) actionBar.style.marginTop = "5px";
}

function createInlineTextEditor(span) {
  layer.querySelector(".inline-edit-wrap")?.remove();

  const wrap = document.createElement("div");
  wrap.className = "inline-edit-wrap";

  const pageWidth = Math.max(1, layer.clientWidth);
  const pageHeight = Math.max(1, layer.clientHeight);
  let left = Math.max(0, span.x * pageWidth);
  const top = Math.max(0, span.y * pageHeight - 3);
  // Give the text area enough room to continue the sentence and wrap inside
  // the remaining page/cell area instead of forcing every word into a tiny box.
  const desiredWidth = Math.max(span.w * pageWidth + 36, pageWidth * 0.42);
  const availableWidth = Math.max(115, pageWidth - left - 8);
  const editorWidth = Math.min(desiredWidth, availableWidth);
  wrap.style.left = `${left}px`;
  wrap.style.top = `${top}px`;
  wrap.style.width = `${editorWidth}px`;

  const editor = document.createElement("textarea");
  editor.id = "inlineTextEditor";
  editor.className = "inline-text-editor";
  editor.setAttribute("aria-label", "Edit teks langsung pada halaman PDF. Kursor dimulai di akhir teks; tekan Enter untuk baris baru.");
  editor.setAttribute("spellcheck", "false");
  editor.value = span.text;
  editor.rows = 1;

  const actions = document.createElement("div");
  actions.className = "inline-editor-actions";

  const hint = document.createElement("span");
  hint.className = "inline-editor-hint";
  hint.textContent = "Kursor di akhir teks · Enter = baris baru · Ctrl+Enter = terapkan";

  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "btn btn-light inline-editor-button";
  cancel.textContent = "Batal";
  cancel.addEventListener("click", event => {
    event.stopPropagation();
    clearDirectSelection();
  });

  const apply = document.createElement("button");
  apply.type = "button";
  apply.className = "btn btn-primary inline-editor-button";
  apply.textContent = "Terapkan";
  apply.addEventListener("click", event => {
    event.stopPropagation();
    applyDirectTextEdit();
  });

  actions.append(hint, cancel, apply);
  wrap.append(editor, actions);
  layer.appendChild(wrap);

  editor.addEventListener("input", () => {
    $("selectedReplacement").value = editor.value;
    resizeInlineEditor();
  });
  editor.addEventListener("click", event => event.stopPropagation());
  editor.addEventListener("pointerdown", event => event.stopPropagation());
  editor.addEventListener("pointerup", event => event.stopPropagation());
  editor.addEventListener("keydown", event => {
    // Enter is intentionally not intercepted: it inserts a real new line.
    if (event.key === "Enter" && event.ctrlKey) {
      event.preventDefault();
      applyDirectTextEdit();
    } else if (event.key === "Escape") {
      event.preventDefault();
      clearDirectSelection();
    }
  });

  updateInlineEditorStyle();
  editor.focus();
  // Start at the END of the existing text. New typing is appended instead of
  // deleting the original text. Users can still use Ctrl+A to replace it.
  const appendCaret = editor.value.length;
  editor.setSelectionRange(appendCaret, appendCaret);
  resizeInlineEditor();
}

function colorIntToHex(value) {
  const rgb = Number(value || 0);
  return "#" + [16, 8, 0].map(shift => ((rgb >> shift) & 255).toString(16).padStart(2, "0")).join("");
}

function findNearbyTextStyle(point, spans) {
  if (!spans || !spans.length) {
    return {
      font: "Helvetica", size: 12, color: 0, alpha: 255,
      flags: 0, bold: false, italic: false, underline: false,
      h: 0.018, x: point.x, y: point.y
    };
  }

  const pageAspect = Math.max(0.4, layer.clientWidth / Math.max(1, layer.clientHeight));
  let nearest = spans[0];
  let nearestScore = Infinity;
  for (const span of spans) {
    const centerX = span.x + span.w / 2;
    const centerY = span.y + span.h / 2;
    // Horizontal proximity matters more within a row/cell; vertical proximity
    // helps when the user clicks an empty line below existing text.
    const dx = Math.abs(centerX - point.x) * pageAspect;
    const dy = Math.abs(centerY - point.y);
    const score = Math.hypot(dx, dy * 1.15);
    if (score < nearestScore) {
      nearest = span;
      nearestScore = score;
    }
  }
  return nearest;
}

function enableAddTextFormatting(style) {
  state.selectedSpan = null;
  state.addTextStyle = style;
  $("selectedOriginal").value = "Tulisan baru pada area kosong";
  $("selectedReplacement").value = "";
  $("selectedFontInfo").textContent = `Format mengikuti teks terdekat: ${style.font || "Helvetica"} · ${Number(style.size || 12).toFixed(1)} pt`;
  $("directFontFamily").value = "original";
  $("directFontSize").value = String(Number(style.size) || 12);
  $("directFontSize").placeholder = "Ukuran font";
  $("directFontColor").value = style.alpha === 0 ? "#000000" : colorIntToHex(style.color);
  $("directBold").checked = !!style.bold;
  $("directItalic").checked = !!style.italic;
  $("directUnderline").checked = !!style.underline;
  ["directFontFamily","directFontSize","directFontColor","directBold","directItalic","directUnderline"].forEach(id => $(id).disabled = false);
  $("applyDirectEdit").disabled = false;
  $("applyDirectEdit").textContent = "Terapkan teks baru";
  $("clearDirectSelection").disabled = false;
  $("clearDirectSelection").textContent = "Batalkan tambah teks";
}

function createNewInlineTextEditor(point, style) {
  layer.querySelector(".inline-edit-wrap")?.remove();
  state.addTextPoint = point;
  enableAddTextFormatting(style);

  const wrap = document.createElement("div");
  wrap.className = "inline-edit-wrap inline-add-text-wrap";

  const pageWidth = Math.max(1, layer.clientWidth);
  const pageHeight = Math.max(1, layer.clientHeight);
  const desiredWidth = Math.max(180, pageWidth * 0.38);
  const availableWidth = pageWidth - point.x * pageWidth - 8;
  const width = Math.max(120, Math.min(desiredWidth, availableWidth));
  const left = Math.min(point.x * pageWidth, Math.max(0, pageWidth - width - 8));
  const top = Math.min(point.y * pageHeight, Math.max(0, pageHeight - 36));
  state.addTextPoint = { x: left / pageWidth, y: top / pageHeight };
  wrap.style.left = `${left}px`;
  wrap.style.top = `${top}px`;
  wrap.style.width = `${width}px`;

  const editor = document.createElement("textarea");
  editor.id = "inlineTextEditor";
  editor.className = "inline-text-editor";
  editor.setAttribute("aria-label", "Tambah tulisan baru pada area kosong halaman PDF");
  editor.setAttribute("spellcheck", "false");
  editor.placeholder = "Ketik tulisan baru di sini...";
  editor.value = "";
  editor.rows = 1;

  const actions = document.createElement("div");
  actions.className = "inline-editor-actions";

  const hint = document.createElement("span");
  hint.className = "inline-editor-hint";
  hint.textContent = "Tulisan baru · Enter = baris baru";

  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "btn btn-light inline-editor-button";
  cancel.textContent = "Batal";
  cancel.addEventListener("click", event => {
    event.stopPropagation();
    clearDirectSelection();
  });

  const apply = document.createElement("button");
  apply.type = "button";
  apply.className = "btn btn-primary inline-editor-button";
  apply.textContent = "Terapkan";
  apply.addEventListener("click", event => {
    event.stopPropagation();
    applyDirectTextEdit();
  });

  actions.append(hint, cancel, apply);
  wrap.append(editor, actions);
  layer.appendChild(wrap);

  editor.addEventListener("input", () => {
    $("selectedReplacement").value = editor.value;
    resizeInlineEditor();
  });
  editor.addEventListener("click", event => event.stopPropagation());
  editor.addEventListener("pointerdown", event => event.stopPropagation());
  editor.addEventListener("pointerup", event => event.stopPropagation());
  editor.addEventListener("keydown", event => {
    if (event.key === "Enter" && event.ctrlKey) {
      event.preventDefault();
      applyDirectTextEdit();
    } else if (event.key === "Escape") {
      event.preventDefault();
      clearDirectSelection();
    }
    // Plain Enter is deliberately not prevented: it adds another line and
    // keeps the cursor in this same new-text box.
  });

  updateInlineEditorStyle();
  editor.focus();
  editor.setSelectionRange(0, 0);
  resizeInlineEditor();
  setStatus("Tambah Teks aktif. Klik area kosong, ketik tulisan baru, dan tekan Enter untuk baris berikutnya.");
}

async function beginAddTextAtPoint(point) {
  const pendingEditor = layer.querySelector(".inline-add-text-wrap #inlineTextEditor");
  if (pendingEditor && pendingEditor.value.trim()) {
    setStatus("Tulisan baru belum diterapkan. Klik Terapkan atau Batal terlebih dahulu.", true);
    pendingEditor.focus();
    return;
  }
  try {
    setStatus("Membaca format teks di sekitar lokasi...");
    const layout = await api(`/api/files/${state.fileId}/pages/${state.page}/text-layout`);
    state.textSpans = layout.spans || [];
    const style = findNearbyTextStyle(point, state.textSpans);
    createNewInlineTextEditor(point, style);
  } catch (error) {
    const fallback = findNearbyTextStyle(point, []);
    createNewInlineTextEditor(point, fallback);
    setStatus(`Format teks sekitar tidak dapat dibaca; memakai Arial 12 pt. ${error.message}`, true);
  }
}

async function applyNewInlineText() {
  if (!requireDocument() || !state.addTextPoint) return;
  const editor = layer.querySelector("#inlineTextEditor");
  const text = editor ? editor.value : $("selectedReplacement").value;
  if (!text.trim()) {
    setStatus("Ketik tulisan baru terlebih dahulu.", true);
    if (editor) editor.focus();
    return;
  }
  const wrap = layer.querySelector(".inline-add-text-wrap");
  const style = state.addTextStyle || {};
  const widthRatio = editor ? editor.offsetWidth / Math.max(1, layer.clientWidth) : (wrap ? wrap.offsetWidth / Math.max(1, layer.clientWidth) : 0.38);
  const heightRatio = wrap ? wrap.offsetHeight / Math.max(1, layer.clientHeight) : 0.08;
  try {
    setStatus("Menambahkan tulisan baru ke PDF...");
    const result = await postPage("add-text-inline", {
      x: state.addTextPoint.x,
      y: state.addTextPoint.y,
      text,
      width_ratio: widthRatio,
      height_ratio: heightRatio,
      font_family: $("directFontFamily").value || "original",
      font_size: Number($("directFontSize").value) || Number(style.size) || 12,
      font_color: $("directFontColor").value || "#000000",
      font_bold: $("directBold").checked,
      font_italic: $("directItalic").checked,
      font_underline: $("directUnderline").checked,
      source_font: style.font || "Helvetica",
      source_flags: Number(style.flags) || 0,
      source_color: Number(style.color) || 0
    });
    clearDirectSelection();
    await showPage(state.page);
    setStatus(result.font_matched === false
      ? `${result.message} Font terdekat tidak dapat dipakai; font pengganti digunakan.`
      : result.message);
  } catch (error) {
    setStatus(error.message, true);
    alert(error.message);
  }
}

function selectTextSpan(spanIndex) {
  const el = layer.querySelector(`.text-overlay-span[data-span-index="${spanIndex}"]`);
  if (!el) return;
  document.querySelectorAll(".text-overlay-span.selected").forEach(node => node.classList.remove("selected"));
  el.classList.add("selected");
  const span = JSON.parse(el.dataset.span);
  state.addTextPoint = null;
  state.addTextStyle = null;
  state.selectedSpan = span;
  $("selectedOriginal").value = span.text;
  $("selectedReplacement").value = span.text;
  $("selectedFontInfo").textContent = `Font asli: ${span.font} · ${Number(span.size).toFixed(1)} pt · ${span.alpha === 0 ? "Lapisan OCR/scan" : "Teks PDF"}`;
  $("directFontFamily").value = "original";
  $("directFontSize").value = "";
  $("directFontSize").placeholder = `${Number(span.size).toFixed(1)} (asli)`;
  const rgb = Number(span.color || 0);
  const hex = "#" + [16, 8, 0].map(shift => ((rgb >> shift) & 255).toString(16).padStart(2, "0")).join("");
  $("directFontColor").value = span.alpha === 0 ? "#000000" : hex;
  $("directBold").checked = !!span.bold;
  $("directItalic").checked = !!span.italic;
  $("directUnderline").checked = !!span.underline;
  ["directFontFamily","directFontSize","directFontColor","directBold","directItalic","directUnderline"].forEach(id => $(id).disabled = false);
  $("applyDirectEdit").disabled = false;
  $("clearDirectSelection").disabled = false;
  createInlineTextEditor(span);
  setStatus("Edit langsung aktif. Kursor berada di akhir tulisan. Tambahkan teks; Enter membuat baris baru tanpa keluar dari editor.");
}

async function renderTextOverlays() {
  layer.querySelectorAll(".text-overlay-span").forEach(el => el.remove());
  if (!state.fileId || !["edit", "moveText"].includes(state.tool)) return;
  const requestId = ++state.textLayoutRequest;
  const pageIndex = state.page;
  try {
    const result = await api(`/api/files/${state.fileId}/pages/${pageIndex}/text-layout`);
    if (requestId !== state.textLayoutRequest || state.page !== pageIndex || !["edit", "moveText"].includes(state.tool)) return;
    const layerHeight = layer.clientHeight || $("pageImage").clientHeight || 1;
    result.spans.forEach(span => {
      const overlay = document.createElement("span");
      overlay.className = "text-overlay-span";
      overlay.dataset.spanIndex = String(span.index);
      overlay.dataset.blockIndex = String(span.block_index);
      overlay.dataset.span = JSON.stringify(span);
      overlay.textContent = span.text;
      overlay.title = state.tool === "moveText"
        ? `Pindahkan objek: ${span.text.slice(0, 90)}`
        : `Edit: ${span.text.slice(0, 90)}`;
      overlay.style.left = `${span.x * 100}%`;
      overlay.style.top = `${span.y * 100}%`;
      overlay.style.width = `${Math.max(span.w * 100, 0.3)}%`;
      overlay.style.height = `${Math.max(span.h * 100, 0.5)}%`;
      overlay.style.fontSize = `${Math.max(7, span.h * layerHeight * 0.76)}px`;
      overlay.style.fontFamily = fontFamilyForInlineEditor(span.font);
      layer.appendChild(overlay);
    });
    if (state.tool === "moveText") {
      if (state.moveSelected) drawMoveSelection(state.moveSelected.box, false);
      setStatus(`${result.spans.length} bagian teks terdeteksi. Klik dan seret tulisan untuk memindahkannya.`);
    } else {
      setStatus(`${result.spans.length} bagian teks terdeteksi. Klik teks untuk mengedit langsung di halaman PDF.`);
    }
  } catch (error) {
    setStatus(`Tidak dapat memuat teks untuk diedit: ${error.message}`, true);
  }
}
async function applyDirectTextEdit() {
  if (!requireDocument()) return;
  if (state.addTextPoint) {
    await applyNewInlineText();
    return;
  }
  if (!state.selectedSpan) return;
  const editor = layer.querySelector("#inlineTextEditor");
  const replacement = editor ? editor.value : $("selectedReplacement").value;
  const selected = state.selectedSpan;
  const widthRatio = editor ? editor.offsetWidth / Math.max(1, layer.clientWidth) : null;
  const heightRatio = editor ? editor.offsetHeight / Math.max(1, layer.clientHeight) : null;
  try {
    setStatus("Menerapkan perubahan teks ke PDF…");
    const result = await api(`/api/files/${state.fileId}/pages/${state.page}/edit-span`, {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({
        span_index: selected.index,
        new_text: replacement,
        font_family: $("directFontFamily").value,
        font_bold: $("directBold").checked,
        font_italic: $("directItalic").checked,
        font_underline: $("directUnderline").checked,
        font_size: $("directFontSize").value.trim() ? Number($("directFontSize").value) : null,
        font_color: $("directFontColor").value,
        edit_box_width_ratio: widthRatio,
        edit_box_height_ratio: heightRatio
      })
    });
    clearDirectSelection();
    await showPage(state.page);
    if (result.font_matched === false) {
      setStatus(`${result.message} Font asli tidak dapat digunakan untuk karakter baru; font pengganti digunakan.`);
    } else {
      setStatus(result.message);
    }
    await renderTextOverlays();
  } catch (error) {
    setStatus(error.message, true);
    alert(error.message);
  }
}
function handleNativeTextSelection() {
  if (state.tool !== "edit") return;
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || !selection.toString().trim()) return;
  const selectedElements = [...layer.querySelectorAll(".text-overlay-span")].filter(el => {
    try { return selection.containsNode(el.firstChild, true); } catch { return false; }
  });
  if (selectedElements.length === 1) {
    selectTextSpan(Number(selectedElements[0].dataset.spanIndex));
  } else if (selectedElements.length > 1) {
    setStatus("Pilihan mencakup beberapa bagian teks. Pilih satu bagian teks terlebih dahulu.", true);
  }
}

function api(path, options = {}) {
  return fetch(path, options).then(async response => {
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `Permintaan gagal (${response.status})`);
    return data;
  });
}
async function refreshHistoryControls() {
  if (!state.fileId) {
    state.canUndo = false;
    state.canRedo = false;
  } else {
    try {
      const history = await api(`/api/files/${state.fileId}/history`);
      state.canUndo = !!history.can_undo;
      state.canRedo = !!history.can_redo;
    } catch {
      state.canUndo = false;
      state.canRedo = false;
    }
  }
  $("undoButton").disabled = !state.canUndo;
  $("redoButton").disabled = !state.canRedo;
}
async function runHistoryAction(action) {
  if (!requireDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/${action}`, {method: "POST"});
    clearDirectSelection();
    await loadInfo();
    await refreshHistoryControls();
    setStatus(result.message);
  } catch (error) {
    setStatus(error.message, true);
    alert(error.message);
  }
}

function requireDocument() {
  if (!state.fileId) { setStatus("Buka PDF terlebih dahulu.", true); return false; }
  return true;
}
function updateControls() {
  const active = !!state.fileId;
  ["downloadButton","replaceButton","prevPage","nextPage","pageNumber","moveUp","moveDown",
   "extractTextButton","rotateRightButton","deletePageButton","splitButton","rotateButton","ocrButton",
   "replaceFocus"].forEach(id => { const el = $(id); if (el) el.disabled = !active; });
  $("prevPage").disabled = !active || state.page <= 0;
  $("nextPage").disabled = !active || state.page >= state.pageCount - 1;
  $("moveUp").disabled = !active || state.page <= 0;
  $("moveDown").disabled = !active || state.page >= state.pageCount - 1;
  $("pageNumber").disabled = !active;
  $("pageNumber").value = active ? state.page + 1 : 1;
  $("pageNumber").max = state.pageCount || 1;
  $("pageTotal").textContent = `/ ${state.pageCount}`;
  if (!state.selectedSpan) {
    $("applyDirectEdit").disabled = true;
    $("clearDirectSelection").disabled = true;
  }
  $("pageCountLabel").textContent = `${state.pageCount} halaman`;
  $("documentName").textContent = state.filename || "Belum ada dokumen";
  $("undoButton").disabled = !active || !state.canUndo;
  $("redoButton").disabled = !active || !state.canRedo;
}
async function loadInfo() {
  const info = await api(`/api/files/${state.fileId}/info`);
  state.pageCount = info.page_count;
  updateControls();
  renderThumbnails();
  await showPage(Math.min(state.page, state.pageCount - 1));
}
async function openPdf(file) {
  if (!file) return;
  setStatus("Mengunggah dokumen…");
  const form = new FormData();
  form.append("file", file);
  try {
    const result = await api("/api/upload", { method: "POST", body: form });
    state.fileId = result.file_id;
    state.filename = result.filename;
    state.page = 0;
    $("welcome").classList.add("hidden");
    $("pageStage").classList.remove("hidden");
    await loadInfo();
    setStatus("Dokumen berhasil dibuka.");
  } catch (error) { setStatus(error.message, true); alert(error.message); }
}
async function showPage(index) {
  if (!state.fileId || index < 0 || index >= state.pageCount) return;
  state.page = index;
  clearDirectSelection();
  state.moveDrag = null;
  state.moveSelected = null;
  removeMoveSelection();
  layer.querySelectorAll(".text-overlay-span").forEach(el => el.remove());
  $("pageImage").src = `/api/files/${state.fileId}/pages/${index}/render?scale=${1.35 * state.zoom}&t=${Date.now()}`;
  $("pageNumber").value = index + 1;
  updateControls();
  renderThumbnails();
  refreshHistoryControls();
  setStatus(`Menampilkan halaman ${index + 1} dari ${state.pageCount}.`);
}
async function renderThumbnails() {
  if (!state.fileId) return;
  const container = $("thumbnails");
  container.innerHTML = "";
  for (let i = 0; i < state.pageCount; i++) {
    const item = document.createElement("div");
    item.className = `thumb ${i === state.page ? "active" : ""}`;
    item.innerHTML = `<img alt="Thumbnail halaman ${i+1}" loading="lazy" src="/api/files/${state.fileId}/pages/${i}/render?scale=0.42"><span>Halaman ${i+1}</span>`;
    item.addEventListener("click", () => showPage(i));
    container.appendChild(item);
  }
}
function removeMoveSelection() {
  layer?.querySelector("#moveSelectionBox")?.remove();
}

function drawMoveSelection(box, moving = false) {
  if (!box) return;
  let outline = layer.querySelector("#moveSelectionBox");
  if (!outline) {
    outline = document.createElement("div");
    outline.id = "moveSelectionBox";
    outline.className = "move-selection-box";
    layer.appendChild(outline);
  }
  outline.classList.toggle("moving", !!moving);
  outline.style.left = `${box.x * 100}%`;
  outline.style.top = `${box.y * 100}%`;
  outline.style.width = `${Math.max(0.002, box.w) * 100}%`;
  outline.style.height = `${Math.max(0.002, box.h) * 100}%`;
}

async function finishMoveText(event) {
  if (!state.moveDrag) return;
  const drag = state.moveDrag;
  const point = getRatios(event);
  const dx = point.x - drag.start.x;
  const dy = point.y - drag.start.y;
  const moved = Math.hypot(dx * layer.clientWidth, dy * layer.clientHeight) >= 3;
  state.moveDrag = null;

  if (!moved) {
    state.moveSelected = { blockIndex: drag.blockIndex, box: { ...drag.box } };
    drawMoveSelection(drag.box, false);
    setStatus("Objek teks dipilih. Tahan klik kiri lalu seret untuk memindahkannya.");
    return;
  }

  removeMoveSelection();
  state.moveSelected = null;
  try {
    setStatus("Memindahkan tulisan...");
    const result = await postPage("move-text-block", {
      block_index: drag.blockIndex,
      dx_ratio: dx,
      dy_ratio: dy
    });
    await showPage(state.page);
    await renderTextOverlays();
    setStatus(result.font_matched === false
      ? `${result.message} Sebagian font khusus diganti dengan font pengganti yang mendekati.`
      : result.message);
  } catch (error) {
    setStatus(error.message, true);
    alert(error.message);
    await renderTextOverlays();
  }
}

function setTool(tool) {
  state.tool = tool;
  state.moveDrag = null;
  state.moveSelected = null;
  removeMoveSelection();
  document.querySelectorAll("[data-tool]").forEach(button => button.classList.toggle("active", button.dataset.tool === tool));
  const layer = $("interactionLayer");
  const overlayMode = ["edit", "moveText"].includes(tool);
  layer.classList.toggle("drag-mode", ["highlight","erase","rectangle"].includes(tool));
  layer.classList.toggle("edit-mode", tool === "edit");
  layer.classList.toggle("move-text-mode", tool === "moveText");
  layer.classList.toggle("add-text-mode", tool === "text");

  if (!overlayMode) {
    layer.querySelectorAll(".text-overlay-span").forEach(el => el.remove());
    clearDirectSelection();
  } else {
    if (tool === "moveText") clearDirectSelection();
    renderTextOverlays();
  }

  const help = {
    select: "Mode pilih: gunakan navigasi halaman dan panel properti untuk mengelola dokumen.",
    edit: "Mode edit langsung: klik teks pada halaman PDF untuk mengubah atau menambahkan tulisan. Enter membuat baris baru.",
    moveText: "Pindahkan Teks: klik tulisan untuk memilih satu objek teks, lalu tahan klik kiri dan seret ke posisi baru. Seluruh baris dalam satu blok teks akan ikut berpindah.",
    text: "Tambah Teks: klik area kosong di halaman atau di dalam kotak/tabel. Kotak editor muncul di lokasi tersebut; Enter membuat baris baru. Format mengikuti tulisan terdekat.",
    highlight: "Klik lalu seret pada halaman untuk memberi highlight pada area yang dipilih.",
    erase: "Klik lalu seret untuk menutup area dengan warna putih (redaksi visual).",
    rectangle: "Klik lalu seret untuk menggambar kotak pada halaman.",
    note: "Klik halaman untuk menambahkan komentar/catatan.",
    image: "Klik halaman untuk menentukan posisi gambar yang akan disisipkan.",
    signature: "Klik halaman, lalu gambar tanda tangan pada jendela yang muncul."
  };
  $("toolHelp").textContent = help[tool] || "";
}
function getRatios(event) {
  const rect = $("pageImage").getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
    y: Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))
  };
}
async function postPage(action, body) {
  return api(`/api/files/${state.fileId}/pages/${state.page}/${action}`, {
    method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(body)
  });
}
const layer = $("interactionLayer");
$("pageImage").addEventListener("load", () => {
  drawSearchMark();
  if (["edit", "moveText"].includes(state.tool)) renderTextOverlays();
});
layer.addEventListener("pointerdown", (event) => {
  if (!requireDocument()) return;
  const point = getRatios(event);

  if (state.measureMode) {
    state.measurePoints.push(point);
    if (state.measurePoints.length === 1) {
      setStatus("Titik pertama tercatat. Klik titik kedua.");
    } else {
      const [a, b] = state.measurePoints;
      state.measureMode = false;
      const unit = $("measureUnit").value;
      const defaultPointsPerInch = 72;
      const defaultScale = unit === "cm" ? defaultPointsPerInch / 2.54
        : unit === "mm" ? defaultPointsPerInch / 25.4
        : unit === "m" ? defaultPointsPerInch / 0.0254
        : defaultPointsPerInch;
      const pointsPerUnit = Math.max(.001, Number($("measureScale").value) || defaultScale);
      api(`/api/files/${state.fileId}/measure`, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({page:state.page, x1:a.x, y1:a.y, x2:b.x, y2:b.y,
          points_per_unit:pointsPerUnit, unit})
      }).then(result => {
        $("advancedDialog").showModal();
        const mode = $("measureModeSelect").value;
        showAdvancedOutput({measurement:result, note:"Pengukuran memakai asumsi skala halaman 72 pt/in atau nilai kalibrasi yang dimasukkan. Untuk gambar teknik, kalibrasikan skala berdasarkan ukuran yang diketahui sebelum mengandalkan hasil."});
        if (mode === "area") setStatus(`Luas: ${result.area_units_squared} ${unit}² · Keliling: ${result.perimeter_units} ${unit}`);
        else setStatus(`Jarak: ${result.distance_units} ${unit}`);
      }).catch(error => {
        $("advancedDialog").showModal();
        showAdvancedOutput(error.message);
      });
    }
    event.preventDefault();
    return;
  }

  if (state.tool === "moveText") {
    const target = event.target.closest(".text-overlay-span");
    if (!target) {
      state.moveSelected = null;
      removeMoveSelection();
      return;
    }
    const span = JSON.parse(target.dataset.span || "{}");
    const blockIndex = Number(span.block_index);
    if (!Number.isInteger(blockIndex) || blockIndex < 0) return;
    const box = {
      x: Number(span.block_x),
      y: Number(span.block_y),
      w: Number(span.block_w),
      h: Number(span.block_h)
    };
    state.moveDrag = { blockIndex, start: point, box };
    state.moveSelected = { blockIndex, box };
    layer.setPointerCapture(event.pointerId);
    drawMoveSelection(box, true);
    event.preventDefault();
    return;
  }

  if (["highlight","erase","rectangle"].includes(state.tool)) {
    state.drag = { start: point, current: point };
    layer.setPointerCapture(event.pointerId);
    drawSelection();
  }
});
layer.addEventListener("pointermove", (event) => {
  if (state.moveDrag) {
    const point = getRatios(event);
    const dx = point.x - state.moveDrag.start.x;
    const dy = point.y - state.moveDrag.start.y;
    drawMoveSelection({
      x: state.moveDrag.box.x + dx,
      y: state.moveDrag.box.y + dy,
      w: state.moveDrag.box.w,
      h: state.moveDrag.box.h
    }, true);
    return;
  }
  if (!state.drag) return;
  state.drag.current = getRatios(event);
  drawSelection();
});
layer.addEventListener("pointerup", async (event) => {
  if (state.moveDrag) {
    await finishMoveText(event);
    return;
  }
  if (!state.drag) return;
  state.drag.current = getRatios(event);
  const a = state.drag.start, b = state.drag.current;
  const box = { x: Math.min(a.x,b.x), y: Math.min(a.y,b.y), w: Math.abs(a.x-b.x), h: Math.abs(a.y-b.y) };
  state.drag = null;
  $("selectionBox")?.remove();
  if (box.w < 0.004 || box.h < 0.004) return;
  const action = state.tool === "highlight" ? "highlight" : state.tool === "erase" ? "erase" : "rectangle";
  try {
    const result = await postPage(action, box);
    setStatus(result.message);
    await showPage(state.page);
  } catch (error) { setStatus(error.message, true); alert(error.message); }
});
layer.addEventListener("click", async (event) => {
  const textOverlay = event.target.closest(".text-overlay-span");
  if (textOverlay && state.tool === "edit") {
    selectTextSpan(Number(textOverlay.dataset.spanIndex));
    return;
  }
  if (textOverlay && state.tool === "moveText") return;
  if (!requireDocument() || state.drag || ["highlight","erase","rectangle","select","edit","moveText"].includes(state.tool)) return;
  const point = getRatios(event);
  try {
    if (state.tool === "text") {
      await beginAddTextAtPoint(point);
      return;
    } else if (state.tool === "note") {
      const note = prompt("Tulis komentar atau catatan:");
      if (note) { const r = await postPage("note", {x:point.x,y:point.y,note}); setStatus(r.message); await showPage(state.page); }
    } else if (state.tool === "image") {
      state.pendingPoint = point; $("imageFile").click();
    } else if (state.tool === "signature") {
      state.pendingPoint = point; $("signatureDialog").showModal();
    }
  } catch (error) { setStatus(error.message, true); alert(error.message); }
});
layer.addEventListener("pointercancel", async () => {
  if (state.moveDrag) {
    state.moveDrag = null;
    removeMoveSelection();
    await renderTextOverlays();
  }
});
layer.addEventListener("pointerup", () => setTimeout(handleNativeTextSelection, 0));
layer.addEventListener("mouseup", () => setTimeout(handleNativeTextSelection, 0));

function drawSelection() {
  let box = $("selectionBox");
  if (!box) { box = document.createElement("div"); box.id = "selectionBox"; box.className = "selection-box"; layer.appendChild(box); }
  const a = state.drag.start, b = state.drag.current;
  box.style.left = `${Math.min(a.x,b.x)*100}%`;
  box.style.top = `${Math.min(a.y,b.y)*100}%`;
  box.style.width = `${Math.abs(a.x-b.x)*100}%`;
  box.style.height = `${Math.abs(a.y-b.y)*100}%`;
}
$("openFile").addEventListener("change", e => openPdf(e.target.files[0]));
$("downloadButton").addEventListener("click", () => { if (requireDocument()) window.location.href = `/api/files/${state.fileId}/download`; });
$("undoButton").addEventListener("click", () => runHistoryAction("undo"));
$("redoButton").addEventListener("click", () => runHistoryAction("redo"));
document.addEventListener("keydown", event => {
  if (!event.ctrlKey || event.altKey || event.shiftKey) return;
  const target = event.target;
  const editingField = target && (["INPUT","TEXTAREA","SELECT"].includes(target.tagName) || target.isContentEditable);
  if (editingField) return;
  const key = event.key.toLowerCase();
  if (key === "z") { event.preventDefault(); if (! $("undoButton").disabled) runHistoryAction("undo"); }
  if (key === "y") { event.preventDefault(); if (! $("redoButton").disabled) runHistoryAction("redo"); }
});
$("prevPage").addEventListener("click", () => showPage(state.page - 1));
$("nextPage").addEventListener("click", () => showPage(state.page + 1));
$("pageNumber").addEventListener("change", e => showPage(Math.max(0, Math.min(state.pageCount - 1, Number(e.target.value) - 1))));
document.querySelectorAll("[data-tool]").forEach(button => button.addEventListener("click", () => setTool(button.dataset.tool)));
$("zoomIn").addEventListener("click", () => { if (!requireDocument()) return; state.zoom = Math.min(2.2, state.zoom + .15); $("zoomLabel").textContent = `${Math.round(state.zoom*100)}%`; showPage(state.page); });
$("zoomOut").addEventListener("click", () => { if (!requireDocument()) return; state.zoom = Math.max(.55, state.zoom - .15); $("zoomLabel").textContent = `${Math.round(state.zoom*100)}%`; showPage(state.page); });
$("fitWidth").addEventListener("click", () => { state.zoom = 1; $("zoomLabel").textContent = "100%"; if (state.fileId) showPage(state.page); });
$("replaceButton").addEventListener("click", async () => {
  if (!requireDocument()) return;
  const old_text = $("oldText").value, new_text = $("newText").value;
  if (!old_text.trim()) return alert("Masukkan teks yang akan dicari.");
  try {
    setStatus("Memproses penggantian teks…");
    const result = await api(`/api/files/${state.fileId}/replace-text`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({old_text,new_text,page:$("replaceScope").value === "all" ? "all" : state.page,font_size:Number($("fontSize").value)})
    });
    alert(result.message);
    setStatus(result.message);
    await loadInfo();
  } catch (error) { setStatus(error.message, true); alert(error.message); }
});
$("replaceFocus").addEventListener("click", () => { $("oldText").focus(); $("oldText").scrollIntoView({behavior:"smooth",block:"center"}); });
$("searchButton").addEventListener("click", async () => {
  if (!requireDocument()) return;
  const query = $("searchField").value.trim();
  if (!query) return alert("Masukkan kata atau frasa yang ingin dicari.");
  try {
    const result = await api(`/api/files/${state.fileId}/search?q=${encodeURIComponent(query)}`);
    if (!result.count) {
      state.searchMatch = null;
      layer.querySelector(".search-mark")?.remove();
      alert("Teks tidak ditemukan. Jika PDF berupa hasil scan, jalankan OCR terlebih dahulu.");
      return;
    }
    state.searchMatch = result.matches[0];
    await showPage(state.searchMatch.page);
    drawSearchMark();
    setStatus(`${result.count} hasil ditemukan. Menampilkan hasil pertama.`);
  } catch (error) {
    setStatus(error.message, true);
    alert(error.message);
  }
});
$("searchField").addEventListener("keydown", event => {
  if (event.key === "Enter") $("searchButton").click();
});

$("selectedReplacement").addEventListener("input", () => {
  const editor = layer.querySelector("#inlineTextEditor");
  if (editor && editor.value !== $("selectedReplacement").value) {
    editor.value = $("selectedReplacement").value;
    resizeInlineEditor();
  }
});
["directFontFamily","directFontSize","directFontColor","directBold","directItalic","directUnderline"].forEach(id => {
  $(id).addEventListener("input", updateInlineEditorStyle);
  $(id).addEventListener("change", updateInlineEditorStyle);
});
$("applyDirectEdit").addEventListener("click", applyDirectTextEdit);
$("clearDirectSelection").addEventListener("click", clearDirectSelection);
$("ocrButton").addEventListener("click", async () => {
  if (!requireDocument()) return;
  const lang = prompt("Bahasa OCR Tesseract (contoh: eng atau eng+ind):", "eng");
  if (!lang) return;
  if (!confirm("OCR dapat memerlukan waktu, terutama untuk dokumen banyak halaman. Jalankan OCR pada seluruh dokumen?")) return;
  try {
    setStatus("OCR sedang berjalan. Mohon tunggu…");
    const result = await api(`/api/files/${state.fileId}/ocr`, {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({lang,page:"all",scale:2.5})});
    alert(`${result.message}\nHalaman: ${result.pages_processed}\nKata terindeks: ${result.words_indexed}`);
    await loadInfo();
    setStatus("OCR selesai.");
  } catch (error) { setStatus(error.message, true); alert(error.message); }
});
async function rotateCurrent() {
  if (!requireDocument()) return;
  try { const r = await postPage("rotate",{angle:90}); setStatus(r.message); await showPage(state.page); }
  catch(e){alert(e.message);}
}
$("rotateButton").addEventListener("click", rotateCurrent);
$("rotateRightButton").addEventListener("click", rotateCurrent);
$("deletePageButton").addEventListener("click", async () => {
  if (!requireDocument() || !confirm(`Hapus halaman ${state.page+1}?`)) return;
  try { const r = await api(`/api/files/${state.fileId}/pages/${state.page}/delete`,{method:"POST"}); setStatus(r.message); state.page=Math.max(0,state.page-1); await loadInfo(); }
  catch(e){alert(e.message);}
});
async function movePage(direction) {
  if (!requireDocument()) return;
  const order = Array.from({length:state.pageCount},(_,i)=>i);
  const target = state.page + direction;
  if (target < 0 || target >= state.pageCount) return;
  [order[state.page],order[target]] = [order[target],order[state.page]];
  try { await api(`/api/files/${state.fileId}/reorder`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({order})}); state.page=target; await loadInfo(); setStatus("Urutan halaman diperbarui."); }
  catch(e){alert(e.message);}
}
$("moveUp").addEventListener("click",()=>movePage(-1));
$("moveDown").addEventListener("click",()=>movePage(1));
$("extractTextButton").addEventListener("click", async () => {
  if (!requireDocument()) return;
  try { const r=await api(`/api/files/${state.fileId}/pages/${state.page}/text`); if (!r.text.trim()) alert("Tidak ditemukan teks. Jika ini dokumen scan, jalankan OCR."); else { await navigator.clipboard.writeText(r.text); alert("Teks halaman disalin ke clipboard."); } }
  catch(e){alert(e.message);}
});
$("imageFile").addEventListener("change", async e => {
  const file=e.target.files[0]; if(!file || !state.pendingPoint) return;
  const form=new FormData(); form.append("file",file);
  const p=state.pendingPoint; state.pendingPoint=null;
  try {
    const response=await fetch(`/api/files/${state.fileId}/pages/${state.page}/image?x=${p.x}&y=${p.y}`,{method:"POST",body:form});
    const data=await response.json(); if(!response.ok) throw new Error(data.detail||"Gagal menambahkan gambar.");
    setStatus(data.message); await showPage(state.page);
  } catch(err){alert(err.message);}
  e.target.value="";
});
$("mergeButton").addEventListener("click",()=>{ if(!requireDocument()) return; $("mergeFiles").click(); });
$("mergeFiles").addEventListener("change", async e => {
  const files=Array.from(e.target.files||[]); if(!files.length) return;
  try {
    const ids=[state.fileId];
    for(const file of files){
      const form=new FormData();form.append("file",file);
      const r=await api("/api/upload",{method:"POST",body:form});ids.push(r.file_id);
    }
    const result=await api("/api/merge",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({file_ids:ids})});
    state.fileId=result.file_id;state.filename=result.filename;state.page=0;await loadInfo();setStatus("Dokumen berhasil digabungkan.");
  }catch(err){alert(err.message);}
  e.target.value="";
});
$("splitButton").addEventListener("click", async () => {
  if(!requireDocument()) return;
  try {
    const r=await api(`/api/files/${state.fileId}/split`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({pages:[state.page]})});
    state.fileId=r.file_id;state.filename=r.filename;state.page=0;await loadInfo();setStatus("Halaman aktif diekspor menjadi PDF baru.");
  }catch(e){alert(e.message);}
});

// Signature canvas
const canvas=$("signatureCanvas"), ctx=canvas.getContext("2d");
let drawing=false, hasInk=false;
ctx.lineWidth=3;ctx.lineCap="round";ctx.lineJoin="round";ctx.strokeStyle="#17263a";
function canvasPoint(e){const r=canvas.getBoundingClientRect();return{x:(e.clientX-r.left)*canvas.width/r.width,y:(e.clientY-r.top)*canvas.height/r.height};}
canvas.addEventListener("pointerdown",e=>{drawing=true;const p=canvasPoint(e);ctx.beginPath();ctx.moveTo(p.x,p.y);canvas.setPointerCapture(e.pointerId);});
canvas.addEventListener("pointermove",e=>{if(!drawing)return;const p=canvasPoint(e);ctx.lineTo(p.x,p.y);ctx.stroke();hasInk=true;});
canvas.addEventListener("pointerup",()=>drawing=false);
canvas.addEventListener("pointercancel",()=>drawing=false);
$("clearSignature").addEventListener("click",()=>{ctx.clearRect(0,0,canvas.width,canvas.height);hasInk=false;});
$("closeSignature").addEventListener("click",()=> $("signatureDialog").close());
$("applySignature").addEventListener("click",async()=>{
  if(!hasInk||!state.pendingPoint)return alert("Buat tanda tangan terlebih dahulu.");
  try{
    const p=state.pendingPoint;
    const result=await postPage("signature",{data_url:canvas.toDataURL("image/png"),x:p.x,y:p.y});
    state.pendingPoint=null;$("signatureDialog").close();ctx.clearRect(0,0,canvas.width,canvas.height);hasInk=false;
    setStatus(result.message);await showPage(state.page);
  }catch(e){alert(e.message);}
});


// ---------------------------------------------------------------------------
// Advanced document tools v2.0
// ---------------------------------------------------------------------------
function showAdvancedOutput(value) {
  const output = $("advancedOutput");
  if (!output) return;
  output.textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2);
}
async function downloadApiFile(url, options = {}, fallbackName = "Nusantara_Export") {
  const response = await fetch(url, options);
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || `Unduhan gagal (${response.status})`);
  }
  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="?([^";]+)"?/i);
  const filename = match ? match[1] : fallbackName;
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
  return filename;
}
function requireAdvancedDocument() {
  if (!requireDocument()) {
    showAdvancedOutput("Buka dokumen PDF terlebih dahulu.");
    return false;
  }
  return true;
}
$("advancedButton").addEventListener("click", () => $("advancedDialog").showModal());
$("closeAdvanced").addEventListener("click", () => $("advancedDialog").close());
$("closeAdvancedBottom").addEventListener("click", () => $("advancedDialog").close());

$("advancedImportButton").addEventListener("click", async () => {
  const files = Array.from($("advancedImportFiles").files || []);
  if (!files.length) return showAdvancedOutput("Pilih file PDF, Office, gambar, HTML, RTF, TXT, atau CSV terlebih dahulu.");
  const form = new FormData();
  files.forEach(file => form.append("files", file));
  try {
    showAdvancedOutput("Mengonversi dan menggabungkan file sesuai urutan pilihan…");
    const result = await api("/api/import-convert", {method:"POST", body:form});
    state.fileId = result.file_id;
    state.filename = result.filename;
    state.page = 0;
    $("welcome").classList.add("hidden");
    $("pageStage").classList.remove("hidden");
    await loadInfo();
    showAdvancedOutput({message:"Konversi dan penggabungan selesai.", sources:result.source_files, pages:result.page_count});
    setStatus("Dokumen gabungan hasil konversi berhasil dibuka.");
  } catch (error) {
    showAdvancedOutput(error.message);
    alert(error.message);
  }
});

$("exportButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const fmt = $("exportFormat").value;
    const filename = await downloadApiFile(`/api/files/${state.fileId}/export/${fmt}`, {}, `export.${fmt}`);
    showAdvancedOutput(`Ekspor selesai: ${filename}\nCatatan: konversi ke Office mengekstrak teks dan menyusun ulang konten. Tata letak, font, tabel, dan gambar kompleks tidak selalu identik dengan PDF sumber.`);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("portfolioButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  const form = new FormData();
  Array.from($("portfolioFiles").files || []).forEach(file => form.append("files", file));
  try {
    const filename = await downloadApiFile(`/api/files/${state.fileId}/portfolio`, {method:"POST", body:form}, "Nusantara_PDF_Portfolio.zip");
    showAdvancedOutput(`Paket portofolio dibuat: ${filename}\nFile lampiran disimpan dalam format aslinya di dalam ZIP. Ini adalah paket portofolio ZIP, bukan PDF Portfolio interaktif native Acrobat.`);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("headerFooterButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/header-footer`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({header:$("headerText").value, footer:$("footerText").value,
        page_numbers:$("pageNumbers").checked, watermark:$("watermarkText").value})
    });
    await loadInfo(); showAdvancedOutput(result.message);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("batesButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/bates`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({prefix:$("batesPrefix").value, start:Number($("batesStart").value)||1,
        digits:Number($("batesDigits").value)||6})
    });
    await loadInfo(); showAdvancedOutput(result.message);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("sanitizeButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  if (!confirm("Sanitasi dapat menghapus metadata, tautan, lampiran tertanam, JavaScript, dan data tersembunyi. Lanjutkan pada dokumen aktif?")) return;
  try {
    const result = await api(`/api/files/${state.fileId}/sanitize`, {method:"POST"});
    await loadInfo(); showAdvancedOutput(result.message);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("piiScanButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/pii-scan`, {method:"POST"});
    state.piiMatches = result.matches || [];
    showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); }
});
$("piiRedactButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  if (!state.piiMatches.length) return showAdvancedOutput("Jalankan pemindaian terlebih dahulu dan periksa kandidatnya.");
  const choice = prompt(`Ada ${state.piiMatches.length} kandidat. Ketik nomor kandidat dipisahkan koma (contoh: 1,3), atau ketik ALL untuk semuanya. Batal untuk membatalkan.`, "ALL");
  if (choice === null) return;
  const indices = choice.trim().toUpperCase() === "ALL"
    ? state.piiMatches.map(item => item.candidate)
    : choice.split(",").map(value => Number(value.trim())).filter(value => Number.isInteger(value) && value > 0 && value <= state.piiMatches.length);
  if (!indices.length) return showAdvancedOutput("Tidak ada nomor kandidat yang valid.");
  if (!confirm(`Redaksi permanen kandidat ${indices.join(", ")}? Tindakan ini menghapus area teks terpilih.`)) return;
  try {
    const result = await api(`/api/files/${state.fileId}/pii-redact`, {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({indices})
    });
    state.piiMatches = [];
    await loadInfo(); showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("protectButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  const password = $("protectPassword").value;
  if (password.length < 6) return showAdvancedOutput("Kata sandi minimal 6 karakter.");
  try {
    const filename = await downloadApiFile(`/api/files/${state.fileId}/protect`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({user_password:password, owner_password:$("ownerPassword").value})
    }, "Nusantara_Protected.pdf");
    showAdvancedOutput(`File terenkripsi berhasil diunduh: ${filename}\nSimpan kata sandi dengan aman. Aplikasi tidak dapat memulihkannya jika hilang.`);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("compareButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  const file = $("compareFile").files?.[0];
  if (!file) return showAdvancedOutput("Pilih file pembanding terlebih dahulu.");
  const form = new FormData(); form.append("file", file);
  try {
    const result = await api(`/api/files/${state.fileId}/compare`, {method:"POST", body:form});
    showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("extractDataButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/extract-data`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({format:$("extractFormat").value})
    });
    if ($("extractFormat").value === "csv") {
      const rows = [["field","value"]];
      Object.entries(result.data).forEach(([field, values]) => values.forEach(value => rows.push([field,value])));
      const csv = rows.map(row => row.map(value => `"${String(value).replace(/"/g,'""')}"`).join(",")).join("\r\n");
      const blob = new Blob(["\ufeff"+csv], {type:"text/csv;charset=utf-8"});
      const url = URL.createObjectURL(blob); const a = document.createElement("a");
      a.href=url; a.download="Nusantara_Extracted_Data.csv"; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1500);
      showAdvancedOutput("CSV berhasil dibuat. Verifikasi seluruh data hasil ekstraksi.");
    } else if ($("extractFormat").value === "xlsx") {
      const filename = await downloadApiFile(`/api/files/${state.fileId}/extract-data?format=xlsx`, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({format:"xlsx"})}, "Nusantara_Extracted_Data.xlsx");
      showAdvancedOutput(`File Excel hasil ekstraksi diunduh: ${filename}. Verifikasi data sebelum digunakan.`);
    } else showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("preflightButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/preflight`, {method:"POST"});
    showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); }
});

$("enhanceScanButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  if (!confirm("Enhance Scan membuat salinan halaman yang dirasterisasi (teks/vektor menjadi gambar). Dokumen aktif tidak diubah. Lanjutkan?")) return;
  try {
    const filename = await downloadApiFile(`/api/files/${state.fileId}/enhance-scan`, {method:"POST"}, "Nusantara_Enhanced_Scan.pdf");
    showAdvancedOutput(`Salinan hasil peningkatan scan diunduh: ${filename}`);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("formFieldButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/form-field`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({page:state.page, x:.12, y:.18, w:.42, h:.045,
        name:$("formFieldName").value, label:$("formFieldLabel").value, type:$("formFieldType").value})
    });
    await loadInfo(); showAdvancedOutput(result.message);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("assistantButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/assistant`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({question:$("assistantQuestion").value})
    });
    showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); }
});

$("librarySearchButton").addEventListener("click", async () => {
  const query = $("libraryQuery").value.trim();
  if (!query) return showAdvancedOutput("Masukkan kata/frasa pencarian.");
  try {
    const result = await api(`/api/library-search?q=${encodeURIComponent(query)}`);
    showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); }
});

$("compressButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const filename = await downloadApiFile(`/api/files/${state.fileId}/compress`, {method:"POST"}, "Nusantara_Compressed.pdf");
    showAdvancedOutput(`PDF terkompresi diunduh: ${filename}. Bandingkan ukuran file sebelum dan sesudah untuk memeriksa hasil kompresi.`);
  } catch (error) { showAdvancedOutput(error.message); }
});

$("measureUnit").addEventListener("change", () => {
  const unit = $("measureUnit").value;
  $("measureScale").value = unit === "cm" ? (72/2.54).toFixed(3)
    : unit === "mm" ? (72/25.4).toFixed(4)
    : unit === "m" ? (72/0.0254).toFixed(3) : "72";
});
$("measureButton").addEventListener("click", () => {
  if (!requireAdvancedDocument()) return;
  state.measureMode = true;
  state.measurePoints = [];
  $("advancedDialog").close();
  setTool("select");
  setStatus("Ukur jarak: klik titik pertama, lalu klik titik kedua pada halaman.");
});

$("darkModeButton").addEventListener("click", () => {
  document.body.classList.toggle("dark-mode");
  showAdvancedOutput(`Dark Mode ${document.body.classList.contains("dark-mode") ? "aktif" : "nonaktif"}. Warna asli konten PDF tidak diubah.`);
});

$("actionWizardButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  const actions = Array.from(document.querySelectorAll(".wizardAction:checked")).map(el => el.value);
  if (!actions.length) return showAdvancedOutput("Pilih minimal satu aksi.");
  if (!confirm(`Jalankan ${actions.length} aksi pada dokumen aktif?`)) return;
  try {
    const result = await api(`/api/files/${state.fileId}/action-wizard`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({actions, header:$("headerText").value, footer:$("footerText").value,
        page_numbers:$("pageNumbers").checked, watermark:$("watermarkText").value,
        prefix:$("batesPrefix").value, start:Number($("batesStart").value)||1,
        digits:Number($("batesDigits").value)||6})
    });
    await loadInfo(); showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});




$("unlockButton").addEventListener("click", async () => {
  const file = $("unlockFile").files?.[0];
  const password = $("unlockPassword").value;
  if (!file) return showAdvancedOutput("Pilih PDF yang terkunci terlebih dahulu.");
  const form = new FormData(); form.append("file", file); form.append("password", password);
  try {
    showAdvancedOutput("Membuka PDF terenkripsi...");
    const result = await api("/api/upload-protected", {method:"POST", body:form});
    state.fileId = result.file_id; state.filename = result.filename; state.page = 0;
    $("welcome").classList.add("hidden"); $("pageStage").classList.remove("hidden");
    await loadInfo();
    showAdvancedOutput(`PDF berhasil dibuka: ${result.filename} (${result.page_count} halaman).`);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

$("loadImagesButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  try {
    const result = await api(`/api/files/${state.fileId}/pages/${state.page}/images`);
    const select = $("imageObjectSelect");
    select.innerHTML = "";
    result.images.forEach(image => {
      const option = document.createElement("option");
      option.value = image.index;
      option.textContent = `Gambar ${image.index+1} — ${image.width}×${image.height}px — ${image.occurrences} posisi`;
      select.appendChild(option);
    });
    if (!result.images.length) {
      const option = document.createElement("option"); option.value = ""; option.textContent = "Tidak ada objek gambar";
      select.appendChild(option);
    }
    showAdvancedOutput(result);
  } catch (error) { showAdvancedOutput(error.message); }
});

$("replaceImageButton").addEventListener("click", async () => {
  if (!requireAdvancedDocument()) return;
  const imageIndex = $("imageObjectSelect").value;
  const file = $("replacementImage").files?.[0];
  if (imageIndex === "" || !file) return showAdvancedOutput("Pilih objek gambar dan file gambar pengganti.");
  const form = new FormData(); form.append("file", file);
  try {
    const result = await api(`/api/files/${state.fileId}/pages/${state.page}/replace-image?image_index=${encodeURIComponent(imageIndex)}`, {method:"POST", body:form});
    await showPage(state.page); showAdvancedOutput(result.message);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
});

async function transformSelectedImage(operation, angle = 90) {
  if (!requireAdvancedDocument()) return;
  const imageIndex = $("imageObjectSelect").value;
  if (imageIndex === "") return showAdvancedOutput("Muat daftar gambar dan pilih objek terlebih dahulu.");
  const body = operation === "rotate"
    ? {image_index:Number(imageIndex), operation, angle}
    : {image_index:Number(imageIndex), operation,
       x:Number($("imageCropX").value)||0, y:Number($("imageCropY").value)||0,
       w:Number($("imageCropW").value)||1, h:Number($("imageCropH").value)||1};
  try {
    const result = await api(`/api/files/${state.fileId}/pages/${state.page}/transform-image`, {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
    });
    await showPage(state.page); showAdvancedOutput(result.message);
  } catch (error) { showAdvancedOutput(error.message); alert(error.message); }
}
$("rotateImageButton").addEventListener("click", () => transformSelectedImage("rotate", 90));
$("cropImageButton").addEventListener("click", () => {
  if (!confirm("Crop gambar mengganti isi objek gambar yang dipilih dan dapat memengaruhi semua kemunculannya. Lanjutkan?")) return;
  transformSelectedImage("crop");
});

setTool("select");
updateControls();
