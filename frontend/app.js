const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const form = $("#form");
let token = localStorage.getItem("avs_token") || "";
let recorded = null;            // mikrofon kaydı {blob, name}
const chosen = {};              // slot adı -> önceki iş id'si (zincirleme)
let picking = null;             // "Çıktılarımdan" seçimi bekleyen slot

/* ---------- Adım tanımları ---------- */
const MODES = {
  t2i:  { prompt: "Görseli tarif edin (ör. 'gün batımında sahilde yürüyen kırmızı montlu kadın, sinematik')", aspect: true },
  edit: { target: ["image", "Düzenlenecek görsel"], prompt: "Ne değişsin? (ör. 'arka planı gece İstanbul yap', 'anime stiline çevir')" },
  i2v:  { target: ["image", "Canlandırılacak görsel"], prompt: "Hareketi tarif edin (ör. 'kameraya dönüp gülümsüyor, saçları rüzgârda')", dur: "gen", aspect: "orig", res: true },
  t2v:  { prompt: "Videoyu tarif edin (sahne, hareket, kamera)", aspect: true, dur: "gen", res: true },
  v2v:  { target: ["video", "Değiştirilecek video"], prompt: "Görünüm nasıl değişsin? (ör. 'çizgi film stili', 'karlı bir ormanda')", dur: "gen", durMax: 5, aspect: "orig", res: true },
  faceswap:  { target: ["any", "Yüzü değişecek video veya fotoğraf"], reference: "Yeni yüz (fotoğraf)", speech: true, dur: "auto", aspect: "orig", res: true },
  character: { target: ["video", "Hareketi verecek video (sürücü)"], reference: "Karakter / avatar görseli", speech: true, dur: "auto", aspect: "orig", res: true },
  // Site yalnızca dudak senkronizasyonu yapar: video (ya da fotoğraf) + ses kaydı
  audio:     { target: ["any", "Konuşturulacak video (yüz net görünsün; fotoğraf da olur)"], speech: "required", lipOnly: true },
};
const LABEL = { t2i: "Görsel", edit: "Düzenleme", i2v: "Video", t2v: "Video", v2v: "Video", faceswap: "Yüz", character: "Karakter", audio: "Dudak senk." };

const currentMode = () => {
  const step = form.step.value;
  return step === "create" ? form.gen.value : step === "swap" ? form.swapmode.value : "audio";
};

const api = (path, opts = {}) =>
  fetch(path, { ...opts, headers: { ...(opts.headers || {}), "X-Access-Token": token } });
const withToken = (url) => (token ? `${url}?token=${encodeURIComponent(token)}` : url);

/* ---------- Giriş ---------- */
async function boot() {
  const info = await (await fetch("/api/info")).json();
  if (info.auth_required && !(token && (await api("/api/auth")).ok)) { $("#login").hidden = false; return; }
  loadInfo(info);
}
$("#login").addEventListener("submit", async (e) => {
  e.preventDefault();
  token = e.target.token.value;
  if ((await api("/api/auth")).ok) {
    localStorage.setItem("avs_token", token); $("#login").hidden = true;
    loadInfo(await (await fetch("/api/info")).json());
  } else $("#loginError").hidden = false;
});

function loadInfo(info) {
  form.hidden = false;
  $("#maxSec").textContent = info.max_seconds;
  MAX_SEC = info.max_seconds;
  $("#consentText").textContent = info.consent_text;
  $("#mockBanner").hidden = info.mock_mode === "0";
  for (const [code, name] of Object.entries(info.languages)) $("#language").append(new Option(`${name} (${code})`, code));
  const VNAMES = { kling: "Kling (bulut, ücretli)", wan14: "Wan 14B (kaliteli, önerilen)", wan: "Wan 5B (hızlı, düşük kalite)" };
  for (const e of info.video_engines || ["wan"])
    $("#videoEngine").append(new Option(VNAMES[e] || e, e, false, e === info.default_video_engine));
  const LNAMES = { latentsync: "LatentSync 1.5 (en net, önerilen)", wav2lip: "Wav2Lip (hızlı, daha bulanık)", musetalk: "MuseTalk 1.5" };
  for (const e of info.lipsync_engines) $("#engine").append(new Option(LNAMES[e] || e, e, false, e === info.default_lipsync_engine));
  if (!window.isSecureContext || !navigator.mediaDevices || !window.MediaRecorder) {
    const r = form.querySelector("input[name=speech][value=record]");
    r.disabled = true; r.parentElement.title = "Mikrofon kaydı için siteyi HTTPS ile açın";
  }
  refresh(); renderMine(); syncMine();
  const last = localStorage.getItem("avs_last_job");
  if (last) { showStatus(); poll(last); }
}

/* ---------- Çıktılarım (yerel geçmiş) ---------- */
const hist = () => JSON.parse(localStorage.getItem("avs_history") || "[]");
const saveHistory = (h) => localStorage.setItem("avs_history", JSON.stringify(h.slice(0, 40)));

function tile(item) {
  const b = document.createElement("button");
  b.type = "button"; b.className = "tile";
  const url = withToken(`/api/jobs/${item.id}/result`);
  const media = item.kind === "image" ? Object.assign(document.createElement("img"), { src: url, alt: "", loading: "lazy" })
    : Object.assign(document.createElement("video"), { src: url + "#t=0.5", muted: true, playsInline: true, preload: "metadata" });
  // Yükleme hatası her zaman "süresi doldu" demek değil (dosya sunucuda yeni yazılıyor olabilir):
  // önce sunucuya sor, iş yoksa listeden çıkar, varsa birkaç kez yeniden dene.
  let tries = 0;
  media.onerror = async () => {
    const r = await api(`/api/jobs/${item.id}`).catch(() => null);
    if (r && r.status === 404) { saveHistory(hist().filter((h) => h.id !== item.id)); b.remove(); return; }
    if (++tries <= 4) setTimeout(() => { media.src = `${url}${url.includes("?") ? "&" : "?"}r=${tries}${item.kind === "image" ? "" : "#t=0.5"}`; }, 3000 * tries);
  };
  b.append(media,
    Object.assign(document.createElement("span"), { className: "badge", textContent: `${item.kind === "image" ? "🖼️" : "🎬"} ${LABEL[item.mode] || ""}` }),
    Object.assign(document.createElement("div"), { className: "cap", textContent: item.prompt || item.id }));
  b.onclick = () => picking ? pickFromMine(item) : showResult(item);
  return b;
}
async function syncMine() {
  // Sunucudaki son çıktıları yerel listeye ekle (telefon listesi silinse ya da başka cihazdan üretilse bile)
  try {
    const r = await api("/api/jobs");
    if (!r.ok) return;
    const server = await r.json();
    const byId = Object.fromEntries(server.map((x) => [x.id, x]));
    const local = hist().map((h) => ({ ...h, created: h.created || byId[h.id]?.created || 0 }));
    const known = new Set(local.map((h) => h.id));
    const merged = [...local, ...server.filter((x) => !known.has(x.id))].sort((a, b) => (b.created || 0) - (a.created || 0));
    saveHistory(merged); renderMine();
  } catch { /* çevrimdışı */ }
}
function renderMine() {
  const h = hist();
  $("#mine").hidden = !h.length;
  $("#mineGrid").replaceChildren(...h.map(tile));
}
function pickFromMine(item) {
  const slot = $(`.slot[data-name=${picking}]`);
  const want = slot.dataset.want;
  if (want !== "any" && want !== item.kind) { alert(want === "image" ? "Bu adım bir görsel istiyor." : "Bu adım bir video istiyor."); return; }
  setChosen(slot, item);
  picking = null; $("#mine").classList.remove("picking"); $("#minePickNote").hidden = true;
  slot.scrollIntoView({ behavior: "smooth", block: "center" });
}
function setChosen(slot, item) {
  chosen[slot.dataset.name] = item.id;
  slot.querySelector("input[type=file]").value = "";
  const url = withToken(`/api/jobs/${item.id}/result`);
  const el = item.kind === "image" ? Object.assign(document.createElement("img"), { src: url })
    : Object.assign(document.createElement("video"), { src: url, muted: true, playsInline: true, controls: true });
  slot.querySelector(".preview").replaceChildren(el,
    Object.assign(document.createElement("div"), { className: "name", textContent: `Çıktılarımdan: ${item.prompt || item.id}` }));
}

/* ---------- Girdi yuvaları (kamera / galeri / sürükle-bırak / çıktılarım) ---------- */
for (const slot of $$(".slot")) {
  const input = slot.querySelector("input[type=file]");
  slot.querySelectorAll("button[data-capture]").forEach((b) => b.addEventListener("click", () => {
    const c = b.dataset.capture;
    if (c) { input.setAttribute("capture", slot.dataset.name === "reference" ? "user" : "environment"); input.accept = c === "video" ? "video/*" : "image/*"; }
    else { input.removeAttribute("capture"); input.accept = acceptFor(slot.dataset.want); }
    input.click();
  }));
  slot.querySelector("button[data-mine]").addEventListener("click", () => {
    if (!hist().length) return alert("Henüz bir çıktınız yok.");
    picking = slot.dataset.name; $("#mine").hidden = false; $("#mine").classList.add("picking"); $("#minePickNote").hidden = false;
    $("#mine").scrollIntoView({ behavior: "smooth" });
  });
  input.addEventListener("change", () => { delete chosen[slot.dataset.name]; preview(slot, input.files[0]); });
  slot.addEventListener("dragover", (e) => { e.preventDefault(); slot.classList.add("dragover"); });
  slot.addEventListener("dragleave", () => slot.classList.remove("dragover"));
  slot.addEventListener("drop", (e) => {
    e.preventDefault(); slot.classList.remove("dragover");
    if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; delete chosen[slot.dataset.name]; preview(slot, input.files[0]); }
  });
}
const acceptFor = (want) => want === "image" ? "image/*" : want === "video" ? "video/*" : "image/*,video/*";
function preview(slot, file) {
  const box = slot.querySelector(".preview");
  box.innerHTML = "";
  if (!file) return;
  const url = URL.createObjectURL(file);
  const el = file.type.startsWith("video") ? Object.assign(document.createElement("video"), { src: url, muted: true, playsInline: true, controls: true })
    : Object.assign(document.createElement("img"), { src: url, alt: "" });
  box.append(el, Object.assign(document.createElement("div"), { className: "name", textContent: `${file.name} · ${(file.size / 1e6).toFixed(1)} MB` }));
}
const hasInput = (name) => !!chosen[name] || form[name].files.length > 0;

/* ---------- Mikrofon ---------- */
let rec = null, recTimer = null;
$("#recBtn").addEventListener("click", async () => {
  if (rec && rec.state === "recording") return rec.stop();
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const chunks = [];
    rec = new MediaRecorder(stream);
    rec.ondataavailable = (e) => chunks.push(e.data);
    rec.onstop = () => {
      clearTimeout(recTimer); stream.getTracks().forEach((t) => t.stop());
      const type = rec.mimeType || "audio/webm";
      recorded = { blob: new Blob(chunks, { type }), name: `kayit.${type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm"}` };
      $("#recPreview").src = URL.createObjectURL(recorded.blob); $("#recPreview").hidden = false;
      $("#recBtn").textContent = "🎙️ Yeniden kaydet"; $("#recBtn").classList.remove("rec");
    };
    rec.start();
    $("#recBtn").textContent = "⏹️ Kaydı bitir"; $("#recBtn").classList.add("rec");
    recTimer = setTimeout(() => rec.state === "recording" && rec.stop(), 20000);
  } catch (e) { $("#recInfo").textContent = "Mikrofona erişilemedi: " + e.message; }
});

/* ---------- Formu moda göre ayarla ---------- */
function refresh() {
  const mode = currentMode(), m = MODES[mode];
  $$("fieldset[data-step]").forEach((f) => (f.hidden = f.dataset.step !== form.step.value));
  const t = $(".slot[data-name=target]"), r = $(".slot[data-name=reference]");
  t.hidden = !m.target; r.hidden = !m.reference;
  if (m.target) {
    t.dataset.want = m.target[0]; t.querySelector(".label").textContent = m.target[1];
    t.querySelector("[data-capture=video]").hidden = m.target[0] === "image";
    t.querySelector("[data-capture=photo]").hidden = m.target[0] === "video";
  }
  if (m.reference) { r.dataset.want = "image"; r.querySelector(".label").textContent = m.reference; }
  $("#allFacesRow").hidden = mode !== "faceswap";
  $("#inputs").hidden = !m.target && !m.prompt;
  $("#promptBox").hidden = !m.prompt;
  if (m.prompt) form.prompt.placeholder = m.prompt;
  $("#aspectRow").hidden = !m.aspect;
  $("#resRow").hidden = !m.res;
  $("#formatBox").hidden = !m.aspect && !m.res;
  // "Orijinal" yalnızca kaynağı olan adımlarda; metinden üretimde gerçek bir oran gerekir
  const orig = form.aspect.querySelector("option[value=orig]");
  orig.hidden = orig.disabled = m.aspect !== "orig";
  const defAspect = m.aspect === "orig" ? "orig" : mode === "t2i" ? "1:1" : "16:9";
  if (!form.aspect.dataset.touched || (m.aspect === true && form.aspect.value === "orig")) form.aspect.value = defAspect;
  $("#videoEngineRow").hidden = !(mode === "i2v" || mode === "t2v") || $("#videoEngine").options.length < 2;
  setupDuration(m, mode);

  $("#speechBox").hidden = !m.speech;
  const required = m.speech === "required";
  $("#speechNone").hidden = required;
  if (required && form.speech.value === "none") form.querySelector("input[name=speech][value=file]").checked = true;
  $("#speechHint").hidden = required;
  $("#speechTitle").textContent = required ? "Hangi ses eklensin?" : "Yeni ses ekle";
  const s = form.speech.value;
  $("#speechFile").hidden = s !== "file"; $("#speechRecord").hidden = s !== "record"; $("#speechTts").hidden = s !== "tts";
  $("#syncBox").hidden = s === "none" || !m.speech;
  // Yalnızca dudak senkronizasyonu: senkron hep açık, motor seçimi görünür
  if (m.lipOnly) form.sync.checked = true;
  $("#syncCheck").hidden = !!m.lipOnly;
  $("#engineBox").open = !!m.lipOnly;
  $("#fitRow").hidden = form.sync.checked || +form.seconds.value > 0;
  $("#submit").textContent = { t2i: "Görsel oluştur", edit: "Görseli düzenle", i2v: "Video oluştur", t2v: "Video oluştur",
    v2v: "Videoyu değiştir", faceswap: "Yüzü değiştir", character: "Karakteri değiştir", audio: "Dudakları senkronize et" }[mode];
}
form.addEventListener("change", refresh);
/* ---------- Süre seçici ---------- */
let MAX_SEC = 20, durMode = null;
const DUR_HINT = {
  gen: "Uzun videolar 5 sn'lik parçaların birleştirilmesiyle üretilir ve daha uzun sürer.",
  v2v: "Videoyu tarifle değiştirme şimdilik en fazla 5 sn işler.",
  auto: "Otomatik: kaynak video ya da eklenen ses kadar. Süre seçerseniz kısa video tekrarlanarak uzatılır, uzun olan kırpılır.",
};
function setupDuration(m, mode) {
  $("#durBox").hidden = !m.dur;
  if (!m.dur) return;
  const max = Math.min(m.durMax || MAX_SEC, MAX_SEC);
  const allowAuto = m.dur === "auto";
  const range = form.seconds;
  range.min = allowAuto ? 0 : 1;
  range.max = max;
  if (durMode !== mode) {           // mod değişince mantıklı varsayılan
    range.value = allowAuto ? 0 : Math.min(5, max);
    durMode = mode;
  }
  if (+range.value > max) range.value = max;
  const chips = [...(allowAuto ? [0] : []), ...[5, 10, 15, 20].filter((v) => v <= max)];
  $("#durChips").replaceChildren(...chips.map((v) => {
    const b = Object.assign(document.createElement("button"), { type: "button", textContent: v ? `${v} sn` : "Otomatik" });
    b.dataset.v = v;
    b.onclick = () => { range.value = v; showDur(); };
    return b;
  }));
  $("#durHint").textContent = mode === "v2v" ? DUR_HINT.v2v : DUR_HINT[m.dur];
  showDur();
}
function showDur() {
  const v = +form.seconds.value;
  $("#secVal").textContent = v ? `${v} sn` : "Otomatik";
  $$("#durChips button").forEach((b) => b.classList.toggle("on", +b.dataset.v === v));
}
form.seconds.addEventListener("input", showDur);
form.aspect.addEventListener("change", () => { form.aspect.dataset.touched = "1"; });

/* ---------- Gönder ---------- */
form.addEventListener("submit", (ev) => {
  ev.preventDefault();
  const mode = currentMode(), m = MODES[mode], s = form.speech.value;
  const err = m.prompt && !form.prompt.value.trim() ? "Ne istediğinizi tarif edin."
    : m.target && !hasInput("target") ? "Bir girdi seçin."
    : m.reference && !hasInput("reference") ? "Referans yüz/karakter seçin."
    : m.speech && s === "file" && !form.audio.files.length ? "Ses dosyası seçin."
    : m.speech && s === "record" && !recorded ? "Önce ses kaydedin."
    : m.speech && s === "tts" && !form.text.value.trim() ? "Seslendirilecek metni yazın."
    : !form.consent.checked ? "Devam etmek için onay kutusunu işaretleyin." : "";
  if (err) { showStatus(); return fail(err); }

  const fd = new FormData();
  fd.set("mode", mode);
  fd.set("consent", "true");
  if (m.prompt) { fd.set("prompt", form.prompt.value.trim()); fd.set("seed", form.seed.value); }
  if (m.aspect) fd.set("aspect", form.aspect.value);
  if (m.res) fd.set("resolution", form.resolution.value);
  if (m.dur) fd.set("seconds", form.seconds.value);
  if (mode === "i2v" || mode === "t2v") fd.set("video_engine", form.video_engine.value);
  for (const name of ["target", "reference"]) {
    if (!m[name]) continue;
    if (chosen[name]) fd.set(`${name}_job`, chosen[name]); else fd.set(name, form[name].files[0]);
  }
  if (mode === "faceswap") fd.set("all_faces", form.all_faces.checked ? "true" : "false");
  if (m.speech && s !== "none") {
    if (s === "file") fd.set("audio", form.audio.files[0]);
    if (s === "record") fd.set("audio", recorded.blob, recorded.name);
    if (s === "tts") { fd.set("text", form.text.value.trim()); fd.set("language", form.language.value);
      if (form.voice_ref.files[0]) fd.set("voice_ref", form.voice_ref.files[0]); }
    fd.set("sync", form.sync.checked ? "true" : "false");
    fd.set("fit", form.fit.value);
    if (form.lipsync_engine.value) fd.set("lipsync_engine", form.lipsync_engine.value);
  }

  $("#submit").disabled = true; showStatus();
  $("#stage").textContent = "gönderiliyor… 0%";
  $("#pct").textContent = "%0";
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/jobs");
  xhr.setRequestHeader("X-Access-Token", token);
  xhr.upload.onprogress = (e) => { if (e.lengthComputable) { $("#stage").textContent = `gönderiliyor… ${Math.round(100 * e.loaded / e.total)}%`; $("#bar").value = 0.1 * e.loaded / e.total; } };
  xhr.onload = () => {
    let j = {}; try { j = JSON.parse(xhr.responseText); } catch {}
    if (xhr.status !== 200) return fail(j.detail || `Hata (${xhr.status})`);
    localStorage.setItem("avs_last_job", j.id); poll(j.id);
  };
  xhr.onerror = () => fail("Sunucuya ulaşılamadı. Aynı ağda olduğunuzdan emin olun.");
  xhr.send(fd);
});

function showStatus() {
  $("#status").hidden = false; $("#error").hidden = true; $("#actions").hidden = true; $("#next").hidden = true;
  $("#resultBox").replaceChildren(); $("#bgNote").hidden = false; $("#bar").value = 0;
  $("#status").scrollIntoView({ behavior: "smooth" });
}
function fail(msg) { $("#error").textContent = msg; $("#error").hidden = false; $("#submit").disabled = false; $("#bgNote").hidden = true; }

let pollTimer = null;
async function poll(id) {
  clearTimeout(pollTimer);
  let j;
  try {
    const r = await api(`/api/jobs/${id}`);
    if (r.status === 404) { localStorage.removeItem("avs_last_job"); $("#status").hidden = true; return; }
    j = await r.json();
  } catch { pollTimer = setTimeout(() => poll(id), 3000); return; }
  const mins = j.waited != null ? ` · ${Math.floor(j.waited / 60)} dk ${j.waited % 60} sn` : "";
  const pct = "";  // yüzde artık çubuğun üzerinde
  $("#stage").textContent = (j.status === "queued" && j.queue_position > 0
    ? `sırada (önünüzde ${j.queue_position} iş)` : (j.stage || "sırada")) + pct + mins
    + (j.prompt_en ? `\nModele giden tarif: ${j.prompt_en}` : "");
  $("#bar").value = j.progress || 0;
  $("#pct").textContent = j.status === "done" ? "%100" : `%${Math.floor((j.progress || 0) * 100)}`;
  if (j.status === "error") { localStorage.removeItem("avs_last_job"); return fail(j.error); }
  if (j.status === "done") {
    localStorage.removeItem("avs_last_job");
    const item = { id, kind: j.output_kind, mode: j.mode, prompt: j.prompt, created: Date.now() / 1000 };
    saveHistory([item, ...hist().filter((h) => h.id !== id)]); renderMine();
    $("#submit").disabled = false;
    return showResult(item);
  }
  pollTimer = setTimeout(() => poll(id), document.hidden ? 5000 : 1500);
}

/* ---------- Sonuç + sonraki adım ---------- */
const NEXT = {
  image: [["✏️ Düzenle", "create", "edit"], ["🎬 Canlandır", "create", "i2v"], ["🎭 Yüz değiştir", "swap", "faceswap"],
          ["🧑‍🎤 Karakter olarak kullan", "swap", "character", "reference"], ["🔊 Konuştur", "audio", "audio"]],
  video: [["🎭 Yüz değiştir", "swap", "faceswap"], ["🧑‍🎤 Karakter değiştir", "swap", "character"],
          ["🎨 Videoyu değiştir", "create", "v2v"], ["🔊 Ses ekle", "audio", "audio"]],
};
function showResult(item) {
  $("#status").hidden = false; $("#error").hidden = true; $("#bgNote").hidden = true; $("#bar").value = 1;
  $("#stage").textContent = "tamamlandı";
  const url = withToken(`/api/jobs/${item.id}/result`);
  const el = item.kind === "image" ? Object.assign(document.createElement("img"), { src: url, alt: item.prompt || "" })
    : Object.assign(document.createElement("video"), { src: url, controls: true, playsInline: true });
  let tries = 0;  // dosya sunucuda henüz görünmüyorsa birkaç kez yeniden dene
  el.onerror = () => { if (++tries <= 5) setTimeout(() => { el.src = `${url}${url.includes("?") ? "&" : "?"}r=${tries}`; }, 2000 * tries); };
  $("#resultBox").replaceChildren(el);
  $("#download").href = url; $("#download").download = `avatar-ses-${item.id}.${item.kind === "image" ? "png" : "mp4"}`;
  $("#actions").hidden = false;
  $("#share").hidden = !navigator.canShare;
  $("#share").onclick = async () => {
    try {
      const blob = await (await fetch(url)).blob();
      const file = new File([blob], $("#download").download, { type: blob.type });
      if (navigator.canShare({ files: [file] })) await navigator.share({ files: [file], title: "avatar-ses" });
    } catch (e) { if (e.name !== "AbortError") fail("Paylaşılamadı: " + e.message); }
  };
  $("#nextBtns").replaceChildren(...(NEXT[item.kind] || []).map(([label, step, mode, slotName = "target"]) => {
    const b = Object.assign(document.createElement("button"), { type: "button", className: "ghost", textContent: label });
    b.onclick = () => useAsInput(item, step, mode, slotName);
    return b;
  }));
  $("#next").hidden = !!MODES[currentMode()].lipOnly;
  $("#status").scrollIntoView({ behavior: "smooth" });
}
function useAsInput(item, step, mode, slotName) {
  form.querySelector(`input[name=step][value=${step}]`).checked = true;
  if (step === "create") form.querySelector(`input[name=gen][value=${mode}]`).checked = true;
  if (step === "swap") form.querySelector(`input[name=swapmode][value=${mode}]`).checked = true;
  refresh();
  if (step === "create") form.prompt.value = "";
  setChosen($(`.slot[data-name=${slotName}]`), item);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

document.addEventListener("visibilitychange", () => {
  const last = localStorage.getItem("avs_last_job");
  if (!document.hidden && last) poll(last);
});
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js");
boot();
