const $ = (s) => document.querySelector(s);
const form = $("#form");

const MODE_TEXT = {
  faceswap: { target: "Hedef video veya görsel (yüzü değişecek olan)", ref: "Referans yüz (görsel veya video)" },
  character: { target: "Sürücü video (hareket ve mimikleri verecek kişi)", ref: "Karakter / avatar görseli" },
  lipsync: { target: "Konuşturulacak video veya görsel", ref: "" },
};

async function loadInfo() {
  const info = await (await fetch("/api/info")).json();
  $("#maxSec").textContent = info.max_seconds;
  $("#consentText").textContent = info.consent_text;
  $("#mockBanner").hidden = info.mock_mode === "0";
  for (const [code, name] of Object.entries(info.languages))
    $("#language").append(new Option(`${name} (${code})`, code));
  for (const e of info.lipsync_engines)
    $("#engine").append(new Option(e, e, false, e === info.default_lipsync_engine));
}

function refresh() {
  const mode = form.mode.value, speech = form.speech.value;
  $("#targetLabel").textContent = MODE_TEXT[mode].target;
  $("#refLabel").textContent = MODE_TEXT[mode].ref;
  $("#refRow").hidden = mode === "lipsync";
  form.reference.required = mode !== "lipsync";
  $("#allFacesRow").hidden = mode !== "faceswap";
  form.target.accept = mode === "character" ? "video/*" : "video/*,image/*";
  // Sadece dudak senkronizasyonu modunda "orijinal ses" seçeneği anlamsız
  const none = form.querySelector('input[name=speech][value=none]');
  none.disabled = mode === "lipsync";
  if (mode === "lipsync" && speech === "none") form.querySelector('input[name=speech][value=tts]').checked = true;
  const s = form.speech.value;
  $("#speechHint").hidden = mode === "lipsync";
  $("#speechFile").hidden = s !== "file";
  $("#speechTts").hidden = s !== "tts";
  $("#engineRow").hidden = s === "none";
  form.audio.required = s === "file";
  form.text.required = s === "tts";
}

form.addEventListener("change", refresh);

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const fd = new FormData(form);
  const s = form.speech.value;
  fd.delete("speech");
  if (s !== "file") fd.delete("audio");
  if (s !== "tts") { fd.delete("text"); fd.delete("voice_ref"); }
  if (s === "none") fd.delete("lipsync_engine");
  if (form.mode.value === "lipsync") fd.delete("reference");
  fd.set("consent", form.consent.checked ? "true" : "false");
  fd.set("all_faces", form.all_faces.checked ? "true" : "false");

  $("#submit").disabled = true;
  $("#status").hidden = false; $("#error").hidden = true; $("#result").hidden = true; $("#download").hidden = true;
  $("#stage").textContent = "yükleniyor…"; $("#bar").value = 0;
  try {
    const r = await fetch("/api/jobs", { method: "POST", body: fd });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || "Hata");
    poll(j.id);
  } catch (e) { fail(e.message); }
});

function fail(msg) { $("#error").textContent = msg; $("#error").hidden = false; $("#submit").disabled = false; }

async function poll(id) {
  const j = await (await fetch(`/api/jobs/${id}`)).json();
  $("#stage").textContent = j.status === "queued" ? `sırada (${j.queue_position})` : j.stage;
  $("#bar").value = j.progress || 0;
  if (j.status === "error") return fail(j.error);
  if (j.status === "done") {
    const url = `/api/jobs/${id}/result`;
    $("#result").src = url; $("#result").hidden = false;
    $("#download").href = url; $("#download").download = `avatar-ses-${id}.mp4`; $("#download").hidden = false;
    $("#submit").disabled = false;
    return;
  }
  setTimeout(() => poll(id), 1500);
}

loadInfo().then(refresh);
