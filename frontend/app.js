const $ = (s) => document.querySelector(s);
const form = $("#form");
let token = localStorage.getItem("avs_token") || "";
let recorded = null; // {blob, name}

const MODE_TEXT = {
  faceswap: { target: "Hedef video veya fotoğraf (yüzü değişecek olan)", ref: "Yeni yüz (fotoğraf veya video)" },
  character: { target: "Sürücü video (hareket ve mimikleri verecek kişi)", ref: "Karakter / avatar görseli" },
  lipsync: { target: "Konuşturulacak video veya fotoğraf", ref: "" },
};

const api = (path, opts = {}) =>
  fetch(path, { ...opts, headers: { ...(opts.headers || {}), "X-Access-Token": token } });
const withToken = (url) => (token ? `${url}?token=${encodeURIComponent(token)}` : url);

/* ---------- Giriş ---------- */
async function boot() {
  const info = await (await fetch("/api/info")).json();
  if (info.auth_required) {
    const ok = token && (await api("/api/auth")).ok;
    if (!ok) { $("#login").hidden = false; return; }
  }
  await loadInfo(info);
}
$("#login").addEventListener("submit", async (e) => {
  e.preventDefault();
  token = e.target.token.value;
  if ((await api("/api/auth")).ok) {
    localStorage.setItem("avs_token", token);
    $("#login").hidden = true;
    loadInfo(await (await fetch("/api/info")).json());
  } else $("#loginError").hidden = false;
});

async function loadInfo(info) {
  form.hidden = false;
  $("#maxSec").textContent = info.max_seconds;
  $("#consentText").textContent = info.consent_text;
  $("#mockBanner").hidden = info.mock_mode === "0";
  for (const [code, name] of Object.entries(info.languages))
    $("#language").append(new Option(`${name} (${code})`, code));
  for (const e of info.lipsync_engines)
    $("#engine").append(new Option(e, e, false, e === info.default_lipsync_engine));
  // Mikrofon kaydı yalnızca HTTPS (veya localhost) üzerinde çalışır
  if (!window.isSecureContext || !navigator.mediaDevices || !window.MediaRecorder) {
    const r = form.querySelector('input[name=speech][value=record]');
    r.disabled = true;
    r.parentElement.title = "Mikrofon kaydı için siteyi HTTPS ile açın";
  }
  refresh();
  const last = localStorage.getItem("avs_last_job");
  if (last) { showStatus(); poll(last); }
}

/* ---------- Dosya seçiciler (kamera / galeri / sürükle-bırak) ---------- */
for (const drop of document.querySelectorAll(".drop")) {
  const input = drop.querySelector("input[type=file]");
  drop.querySelectorAll("button[data-capture]").forEach((b) =>
    b.addEventListener("click", () => {
      const mode = b.dataset.capture;
      if (mode) {
        input.setAttribute("capture", input.name === "reference" ? "user" : "environment");
        input.accept = mode === "video" ? "video/*" : "image/*";
      } else {
        input.removeAttribute("capture");
        input.accept = input.dataset.accept || input.accept;
      }
      input.click();
    }));
  input.dataset.accept = input.accept;
  input.addEventListener("change", () => preview(drop, input.files[0]));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("dragover"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("dragover"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault(); drop.classList.remove("dragover");
    if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; preview(drop, input.files[0]); }
  });
}

function preview(drop, file) {
  const box = drop.querySelector(".preview");
  box.innerHTML = "";
  if (!file) return;
  const url = URL.createObjectURL(file);
  const el = file.type.startsWith("video") ? Object.assign(document.createElement("video"),
    { src: url, muted: true, playsInline: true, controls: true }) : Object.assign(document.createElement("img"), { src: url, alt: "" });
  const name = Object.assign(document.createElement("div"), { className: "name", textContent: `${file.name} · ${(file.size / 1e6).toFixed(1)} MB` });
  box.append(el, name);
}

/* ---------- Mikrofonla ses kaydı ---------- */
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
      const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
      recorded = { blob: new Blob(chunks, { type }), name: `kayit.${ext}` };
      $("#recPreview").src = URL.createObjectURL(recorded.blob); $("#recPreview").hidden = false;
      $("#recBtn").textContent = "🎙️ Yeniden kaydet"; $("#recBtn").classList.remove("rec");
    };
    rec.start();
    $("#recBtn").textContent = "⏹️ Kaydı bitir"; $("#recBtn").classList.add("rec");
    recTimer = setTimeout(() => rec.state === "recording" && rec.stop(), 20000);
  } catch (e) { $("#recInfo").textContent = "Mikrofona erişilemedi: " + e.message; }
});

/* ---------- Form ---------- */
function refresh() {
  const mode = form.mode.value;
  $("#targetLabel").textContent = MODE_TEXT[mode].target;
  $("#refLabel").textContent = MODE_TEXT[mode].ref;
  $("#refRow").hidden = mode === "lipsync";
  $("#allFacesRow").hidden = mode !== "faceswap";
  const target = form.target;
  target.dataset.accept = mode === "character" ? "video/*" : "video/*,image/*";
  target.accept = target.dataset.accept;
  document.querySelector('.drop[data-for=target] button[data-capture=photo]').hidden = mode === "character";
  const none = form.querySelector('input[name=speech][value=none]');
  none.disabled = mode === "lipsync";
  if (mode === "lipsync" && form.speech.value === "none") form.querySelector('input[name=speech][value=tts]').checked = true;
  const s = form.speech.value;
  $("#speechHint").hidden = mode === "lipsync";
  $("#speechFile").hidden = s !== "file";
  $("#speechRecord").hidden = s !== "record";
  $("#speechTts").hidden = s !== "tts";
  $("#engineRow").hidden = s === "none";
  form.text.required = s === "tts";
}
form.addEventListener("change", refresh);

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const mode = form.mode.value, s = form.speech.value;
  const err = !form.target.files.length ? "Hedef video/fotoğraf seçin."
    : mode !== "lipsync" && !form.reference.files.length ? "Referans yüz/karakter seçin."
    : s === "file" && !form.audio.files.length ? "Ses dosyası seçin."
    : s === "record" && !recorded ? "Önce ses kaydedin." : "";
  if (err) { showStatus(); return fail(err); }

  const fd = new FormData(form);
  fd.delete("speech");
  if (s !== "file") fd.delete("audio");
  if (s === "record") fd.set("audio", recorded.blob, recorded.name);
  if (s !== "tts") { fd.delete("text"); fd.delete("voice_ref"); }
  if (s === "none") fd.delete("lipsync_engine");
  if (mode === "lipsync") fd.delete("reference");
  fd.set("consent", form.consent.checked ? "true" : "false");
  fd.set("all_faces", form.all_faces.checked ? "true" : "false");

  $("#submit").disabled = true;
  showStatus();
  $("#stage").textContent = "yükleniyor… 0%";
  // XHR: yükleme ilerlemesini göstermek için (mobil veride önemli)
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/jobs");
  xhr.setRequestHeader("X-Access-Token", token);
  xhr.upload.onprogress = (e) => {
    if (e.lengthComputable) { $("#stage").textContent = `yükleniyor… ${Math.round(100 * e.loaded / e.total)}%`; $("#bar").value = 0.1 * e.loaded / e.total; }
  };
  xhr.onload = () => {
    let j = {}; try { j = JSON.parse(xhr.responseText); } catch {}
    if (xhr.status !== 200) return fail(j.detail || `Hata (${xhr.status})`);
    localStorage.setItem("avs_last_job", j.id);
    poll(j.id);
  };
  xhr.onerror = () => fail("Sunucuya ulaşılamadı. Aynı ağda olduğunuzdan emin olun.");
  xhr.send(fd);
});

function showStatus() {
  $("#status").hidden = false; $("#error").hidden = true; $("#result").hidden = true; $("#actions").hidden = true;
  $("#bgNote").hidden = false; $("#bar").value = 0;
  $("#status").scrollIntoView({ behavior: "smooth" });
}
function fail(msg) {
  $("#error").textContent = msg; $("#error").hidden = false; $("#submit").disabled = false; $("#bgNote").hidden = true;
}

let pollTimer = null;
async function poll(id) {
  clearTimeout(pollTimer);
  let j;
  try {
    const r = await api(`/api/jobs/${id}`);
    if (r.status === 404) { localStorage.removeItem("avs_last_job"); $("#status").hidden = true; return; }
    j = await r.json();
  } catch { pollTimer = setTimeout(() => poll(id), 3000); return; }
  $("#stage").textContent = j.status === "queued" ? `sırada (${j.queue_position})` : j.stage;
  $("#bar").value = j.progress || 0;
  if (j.status === "error") { localStorage.removeItem("avs_last_job"); return fail(j.error); }
  if (j.status === "done") return done(id);
  pollTimer = setTimeout(() => poll(id), document.hidden ? 5000 : 1500);
}

function done(id) {
  const url = withToken(`/api/jobs/${id}/result`);
  $("#result").src = url; $("#result").hidden = false;
  $("#download").href = url; $("#download").download = `avatar-ses-${id}.mp4`;
  $("#actions").hidden = false; $("#bgNote").hidden = true; $("#submit").disabled = false;
  $("#share").hidden = !(navigator.canShare);
  $("#share").onclick = async () => {
    try {
      const blob = await (await fetch(url)).blob();
      const file = new File([blob], `avatar-ses-${id}.mp4`, { type: "video/mp4" });
      if (navigator.canShare({ files: [file] })) await navigator.share({ files: [file], title: "avatar-ses" });
    } catch (e) { if (e.name !== "AbortError") fail("Paylaşılamadı: " + e.message); }
  };
}
$("#again").addEventListener("click", () => {
  localStorage.removeItem("avs_last_job");
  $("#status").hidden = true; window.scrollTo({ top: 0, behavior: "smooth" });
});

// Ekran tekrar açılınca durumu hemen güncelle
document.addEventListener("visibilitychange", () => {
  const last = localStorage.getItem("avs_last_job");
  if (!document.hidden && last && !$("#status").hidden && $("#actions").hidden) poll(last);
});

if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js");
boot();
