(() => {
  "use strict";

  /**
   * Предпросмотр и обрезка аватара прямо в браузере.
   *
   * Файл из <input type="file" name="avatar"> не отправляется как есть:
   * пользователь двигает/масштабирует/поворачивает картинку в квадратном
   * холсте, а при отправке формы мы рисуем выбранную область в квадрат
   * data-avatar-output-size и подменяем файл в input на полученный PNG.
   * Сервер по-прежнему конвертирует его в WebP и проверяет размер.
   */
  function setupAvatarCrop(root) {
    const form = root.closest("form");
    const input = root.querySelector("[data-avatar-input]");
    const editor = root.querySelector("[data-avatar-editor]");
    const canvas = root.querySelector("[data-avatar-canvas]");
    const zoomInput = root.querySelector("[data-avatar-zoom]");
    const rotateButton = root.querySelector("[data-avatar-rotate]");
    const resetButton = root.querySelector("[data-avatar-reset]");
    const errorEl = root.querySelector("[data-avatar-error]");

    if (!form || !input || !editor || !canvas) return;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const outputSize = Math.max(
      64,
      Number.parseInt(root.dataset.avatarOutputSize || "512", 10) || 512,
    );
    const MIN_ZOOM = 1;
    const MAX_ZOOM = 4;

    const state = {
      img: null,
      objectUrl: null,
      rotation: 0,
      zoom: 1,
      baseScale: 1,
      scale: 1,
      x: 0,
      y: 0,
      dragging: false,
      pointerId: null,
      lastX: 0,
      lastY: 0,
      processing: false,
      skipNextSubmit: false,
    };

    function showError(message) {
      if (!errorEl) return;
      errorEl.textContent = message;
      errorEl.hidden = !message;
    }

    function clearObjectUrl() {
      if (state.objectUrl) {
        URL.revokeObjectURL(state.objectUrl);
        state.objectUrl = null;
      }
    }

    function imageSize() {
      const img = state.img;
      return {
        width: img.naturalWidth || img.width,
        height: img.naturalHeight || img.height,
      };
    }

    function renderedSize() {
      const { width, height } = imageSize();
      const quarterTurn = Math.abs(Math.sin(state.rotation)) > 0.5;
      const rotatedWidth = quarterTurn ? height : width;
      const rotatedHeight = quarterTurn ? width : height;
      return {
        width: rotatedWidth * state.scale,
        height: rotatedHeight * state.scale,
      };
    }

    function clampOffsets() {
      if (!state.img) return;
      const rendered = renderedSize();
      const maxX = Math.max(0, (rendered.width - canvas.width) / 2);
      const maxY = Math.max(0, (rendered.height - canvas.height) / 2);
      state.x = Math.min(maxX, Math.max(-maxX, state.x));
      state.y = Math.min(maxY, Math.max(-maxY, state.y));
    }

    function updateScale() {
      if (!state.img) return;
      const { width, height } = imageSize();
      const quarterTurn = Math.abs(Math.sin(state.rotation)) > 0.5;
      const rotatedWidth = quarterTurn ? height : width;
      const rotatedHeight = quarterTurn ? width : height;
      const base = Math.max(
        canvas.width / Math.max(1, rotatedWidth),
        canvas.height / Math.max(1, rotatedHeight),
      );
      state.baseScale = base;
      state.scale = base * state.zoom;
      clampOffsets();
    }

    function drawInto(targetCtx, size) {
      const img = state.img;
      if (!img) return;
      const { width, height } = imageSize();
      const k = size / canvas.width;

      targetCtx.save();
      targetCtx.clearRect(0, 0, size, size);
      targetCtx.imageSmoothingEnabled = true;
      targetCtx.imageSmoothingQuality = "high";
      targetCtx.translate(
        size / 2 + state.x * k,
        size / 2 + state.y * k,
      );
      targetCtx.rotate(state.rotation);
      targetCtx.scale(state.scale * k, state.scale * k);
      targetCtx.drawImage(img, -width / 2, -height / 2, width, height);
      targetCtx.restore();
    }

    function redraw() {
      if (!state.img) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        return;
      }
      updateScale();
      drawInto(ctx, canvas.width);
    }

    function resetTransform() {
      state.rotation = 0;
      state.zoom = MIN_ZOOM;
      state.x = 0;
      state.y = 0;
      if (zoomInput) zoomInput.value = String(MIN_ZOOM);
      redraw();
    }

    function loadFile(file) {
      showError("");
      clearObjectUrl();
      state.img = null;
      editor.hidden = true;

      if (!file) {
        input.value = "";
        return;
      }
      if (file.type && (!file.type.startsWith("image/") || file.type === "image/svg+xml")) {
        input.value = "";
        showError("Выберите изображение PNG, JPEG, WebP или GIF.");
        return;
      }

      const url = URL.createObjectURL(file);
      state.objectUrl = url;
      const img = new Image();
      img.onload = () => {
        if (state.objectUrl !== url) return;
        if (!img.naturalWidth || !img.naturalHeight) {
          clearObjectUrl();
          input.value = "";
          showError("Не удалось прочитать изображение.");
          return;
        }
        state.img = img;
        state.rotation = 0;
        state.zoom = MIN_ZOOM;
        state.x = 0;
        state.y = 0;
        if (zoomInput) zoomInput.value = String(MIN_ZOOM);
        editor.hidden = false;
        redraw();
      };
      img.onerror = () => {
        if (state.objectUrl !== url) return;
        clearObjectUrl();
        input.value = "";
        state.img = null;
        editor.hidden = true;
        showError("Не удалось открыть изображение. Попробуйте другой файл.");
      };
      img.src = url;
    }

    input.addEventListener("change", () => {
      const file = input.files && input.files[0];
      loadFile(file || null);
    });

    if (zoomInput) {
      zoomInput.addEventListener("input", () => {
        state.zoom = Math.min(
          MAX_ZOOM,
          Math.max(MIN_ZOOM, Number.parseFloat(zoomInput.value) || MIN_ZOOM),
        );
        redraw();
      });
    }

    if (rotateButton) {
      rotateButton.addEventListener("click", () => {
        if (!state.img) return;
        state.rotation = (state.rotation + Math.PI / 2) % (Math.PI * 2);
        state.x = 0;
        state.y = 0;
        redraw();
      });
    }

    if (resetButton) {
      resetButton.addEventListener("click", () => {
        if (!state.img) return;
        resetTransform();
      });
    }

    function eventDelta(event) {
      const rect = canvas.getBoundingClientRect();
      const scaleX = rect.width > 0 ? canvas.width / rect.width : 1;
      const scaleY = rect.height > 0 ? canvas.height / rect.height : 1;
      return {
        dx: (event.clientX - state.lastX) * scaleX,
        dy: (event.clientY - state.lastY) * scaleY,
      };
    }

    canvas.addEventListener("pointerdown", (event) => {
      if (!state.img || event.button !== 0) return;
      event.preventDefault();
      state.dragging = true;
      state.pointerId = event.pointerId;
      state.lastX = event.clientX;
      state.lastY = event.clientY;
      if (canvas.setPointerCapture) {
        try {
          canvas.setPointerCapture(event.pointerId);
        } catch {
          /* ignore */
        }
      }
      canvas.classList.add("is-dragging");
    });

    canvas.addEventListener("pointermove", (event) => {
      if (!state.dragging || event.pointerId !== state.pointerId) return;
      const { dx, dy } = eventDelta(event);
      state.lastX = event.clientX;
      state.lastY = event.clientY;
      state.x += dx;
      state.y += dy;
      redraw();
    });

    function endDrag(event) {
      if (!state.dragging) return;
      if (
        event &&
        state.pointerId !== null &&
        event.pointerId !== undefined &&
        event.pointerId !== state.pointerId
      ) {
        return;
      }
      if (canvas.releasePointerCapture && state.pointerId !== null) {
        try {
          canvas.releasePointerCapture(state.pointerId);
        } catch {
          /* ignore */
        }
      }
      state.dragging = false;
      state.pointerId = null;
      canvas.classList.remove("is-dragging");
    }

    canvas.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointercancel", endDrag);
    canvas.addEventListener("lostpointercapture", () => {
      state.dragging = false;
      state.pointerId = null;
      canvas.classList.remove("is-dragging");
    });

    canvas.addEventListener(
      "wheel",
      (event) => {
        if (!state.img) return;
        event.preventDefault();
        const factor = Math.exp(-event.deltaY * 0.0015);
        state.zoom = Math.min(
          MAX_ZOOM,
          Math.max(MIN_ZOOM, state.zoom * factor),
        );
        if (zoomInput) zoomInput.value = state.zoom.toFixed(2);
        redraw();
      },
      { passive: false },
    );

    function renderOutput() {
      const output = document.createElement("canvas");
      output.width = outputSize;
      output.height = outputSize;
      const outputCtx = output.getContext("2d");
      if (!outputCtx) {
        return Promise.reject(new Error("canvas"));
      }
      drawInto(outputCtx, outputSize);
      return new Promise((resolve, reject) => {
        output.toBlob((blob) => {
          if (blob) resolve(blob);
          else reject(new Error("blob"));
        }, "image/png");
      });
    }

    function croppedFile(blob) {
      const original = input.files && input.files[0];
      const baseName = original && original.name
        ? original.name.replace(/\.[^.]+$/, "")
        : "avatar";
      const name = `${baseName}-cropped.png`;
      try {
        return new File([blob], name, { type: "image/png" });
      } catch {
        return new Blob([blob], { type: "image/png" });
      }
    }

    function replaceInputFile(blob) {
      const file = croppedFile(blob);
      if (typeof DataTransfer === "undefined") {
        // Очень старый браузер: отправляем исходный файл как есть,
        // сервер всё равно обрежет его по центру.
        return false;
      }
      const transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
      return true;
    }

    form.addEventListener("submit", async (event) => {
      if (state.skipNextSubmit) {
        state.skipNextSubmit = false;
        return;
      }
      if (!state.img) return;

      event.preventDefault();
      if (state.processing) return;
      state.processing = true;
      showError("");
      try {
        const blob = await renderOutput();
        if (replaceInputFile(blob)) {
          state.skipNextSubmit = true;
          if (typeof form.requestSubmit === "function") {
            form.requestSubmit();
          } else {
            form.submit();
          }
          window.setTimeout(() => {
            state.skipNextSubmit = false;
            state.processing = false;
          }, 0);
        } else {
          state.processing = false;
          form.submit();
        }
      } catch {
        showError("Не удалось подготовить аватар. Попробуйте другое изображение.");
        state.processing = false;
      }
    });
  }

  function init() {
    document.querySelectorAll("[data-avatar-crop]").forEach(setupAvatarCrop);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
