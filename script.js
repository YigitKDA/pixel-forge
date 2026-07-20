(() => {
  "use strict";

  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("fileInput");
  const pickFileBtn = document.getElementById("pickFileBtn");
  const canvas = document.getElementById("canvas");
  const ctx = canvas.getContext("2d");
  const flicker = document.getElementById("flicker");
  const fileCaption = document.getElementById("fileCaption");

  const resetBtn = document.getElementById("resetBtn");
  const downloadBtn = document.getElementById("downloadBtn");
  const downloadBtnBig = document.getElementById("downloadBtnBig");

  const pixelSize = document.getElementById("pixelSize");
  const pixelSizeOut = document.getElementById("pixelSizeOut");
  const palette = document.getElementById("palette");
  const levelsControl = document.getElementById("levelsControl");
  const levels = document.getElementById("levels");
  const levelsOut = document.getElementById("levelsOut");
  const dither = document.getElementById("dither");
  const brightness = document.getElementById("brightness");
  const brightnessOut = document.getElementById("brightnessOut");
  const contrast = document.getElementById("contrast");
  const contrastOut = document.getElementById("contrastOut");
  const saturation = document.getElementById("saturation");
  const saturationOut = document.getElementById("saturationOut");
  const grid = document.getElementById("grid");

  const MAX_UPLOAD_DIM = 1024;
  const API_URL = "/api/pixelate";
  const DEBOUNCE_MS = 300;

  let sourceBlob = null;
  let resultBlob = null;
  let debounceTimer = null;
  let inFlightController = null;
  let requestId = 0;

  function setCaption(text) {
    fileCaption.textContent = text;
  }

  function playFlicker() {
    flicker.classList.remove("is-playing");
    void flicker.offsetWidth;
    flicker.classList.add("is-playing");
  }

  function enableDownload(enabled) {
    downloadBtn.disabled = !enabled;
    downloadBtnBig.disabled = !enabled;
  }

  function updateOutputs() {
    pixelSizeOut.textContent = pixelSize.value + " px";
    levelsOut.textContent = levels.value;
    brightnessOut.textContent = brightness.value;
    contrastOut.textContent = contrast.value;
    saturationOut.textContent = saturation.value;
  }

  function syncLevelsVisibility() {
    const needsLevels = palette.value === "reduced" || palette.value === "grayscale";
    levelsControl.style.display = needsLevels ? "flex" : "none";
  }

  function handleFile(file) {
    if (!file || !file.type.startsWith("image/")) {
      setCaption("Geçersiz dosya — lütfen bir görsel seç");
      return;
    }

    // Bazı telefon görselleri (özellikle HEIC) tarayıcıda image/* olarak
    // görünse bile canvas'a çözülemez. Bu kontrol, boş bir istek atılmasını
    // önler ve kullanıcıya anlaşılır bir hata verir.
    const img = new Image();
    const url = URL.createObjectURL(file);

    img.onload = () => {
      const scale = Math.min(1, MAX_UPLOAD_DIM / Math.max(img.width, img.height));
      const w = Math.round(img.width * scale);
      const h = Math.round(img.height * scale);

      const off = document.createElement("canvas");
      off.width = w;
      off.height = h;
      const octx = off.getContext("2d");
      octx.drawImage(img, 0, 0, w, h);

      off.toBlob(
        (blob) => {
          if (!blob) {
            setCaption("Görsel dönüştürülemedi — JPEG veya PNG deneyin");
            URL.revokeObjectURL(url);
            return;
          }
          sourceBlob = blob;
          dropzone.classList.add("is-hidden");
          setCaption(file.name + " — " + w + "×" + h);
          URL.revokeObjectURL(url);
          process();
        },
        "image/jpeg",
        0.85
      );
    };

    img.onerror = () => {
      setCaption("Görsel okunamadı, tekrar dener misin?");
      URL.revokeObjectURL(url);
    };

    img.src = url;
  }

  function scheduleProcess() {
    if (!sourceBlob) return;
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(process, DEBOUNCE_MS);
  }

  async function process() {
    if (!sourceBlob) return;

    if (inFlightController) inFlightController.abort();
    inFlightController = new AbortController();
    const controller = inFlightController;
    const thisRequestId = ++requestId;

    enableDownload(false);
    setCaption("İşleniyor…");

    const form = new FormData();
    form.append("image", sourceBlob, "source.jpg");
    form.append("block_size", pixelSize.value);
    form.append("palette", palette.value);
    form.append("levels", levels.value);
    form.append("dither", dither.checked ? "true" : "false");
    form.append("brightness", brightness.value);
    form.append("contrast", contrast.value);
    form.append("saturation", saturation.value);
    form.append("grid", grid.checked ? "true" : "false");

    try {
      const res = await fetch(API_URL, {
        method: "POST",
        body: form,
        signal: controller.signal,
      });

      if (!res.ok) {
        throw new Error("Sunucu hatası (" + res.status + ")");
      }

      resultBlob = await res.blob();
      if (!resultBlob.type.startsWith("image/")) {
        throw new Error("Sunucu geçerli bir görsel döndürmedi");
      }
      const bitmap = await createImageBitmap(resultBlob);
      // Önceki bir isteğin geç gelen sonucu yeni fotoğrafın üzerine çizilmesin.
      if (thisRequestId !== requestId) {
        bitmap.close();
        return;
      }
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      bitmap.close();

      playFlicker();
      enableDownload(true);
      setCaption("Hazır — indirebilirsin");
    } catch (err) {
      if (err.name === "AbortError" || thisRequestId !== requestId) return;
      console.error(err);
      setCaption("İşlenemedi — " + err.message);
      enableDownload(false);
    }
  }

  function downloadResult() {
    if (!resultBlob) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(resultBlob);
    a.download = "pixel-art.png";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function resetAll() {
    sourceBlob = null;
    resultBlob = null;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    dropzone.classList.remove("is-hidden");
    enableDownload(false);
    setCaption("Henüz görsel yüklenmedi");
    fileInput.value = "";
  }

  pickFileBtn.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("click", () => fileInput.click());

  fileInput.addEventListener("change", (e) => {
    if (e.target.files && e.target.files[0]) handleFile(e.target.files[0]);
  });

  ["dragenter", "dragover"].forEach(function (evt) {
    dropzone.addEventListener(evt, function (e) {
      e.preventDefault();
      dropzone.classList.add("is-dragover");
    });
  });
  ["dragleave", "drop"].forEach(function (evt) {
    dropzone.addEventListener(evt, function (e) {
      e.preventDefault();
      dropzone.classList.remove("is-dragover");
    });
  });
  dropzone.addEventListener("drop", function (e) {
    const file = e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) handleFile(file);
  });

  [pixelSize, levels, brightness, contrast, saturation].forEach(function (el) {
    el.addEventListener("input", function () {
      updateOutputs();
      scheduleProcess();
    });
  });

  [palette, dither, grid].forEach(function (el) {
    el.addEventListener("change", function () {
      syncLevelsVisibility();
      scheduleProcess();
    });
  });

  resetBtn.addEventListener("click", resetAll);
  downloadBtn.addEventListener("click", downloadResult);
  downloadBtnBig.addEventListener("click", downloadResult);

  updateOutputs();
  syncLevelsVisibility();
})();
