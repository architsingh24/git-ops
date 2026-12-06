// Draggable, resizable pop-up windows (Tools, Analytics, Settings, Profile)
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md).

// =========================================================================
// RESIZABLE & DRAGGABLE FLOATING MODALS
// =========================================================================
const navPairs = [
  { btn: navBtnTools, modal: modalTools },
  { btn: navBtnTokens, modal: modalTokens },
  { btn: navBtnSettings, modal: modalSettings },
  { btn: navBtnProfile, modal: modalProfile }
];

navPairs.forEach(({ btn, modal }) => {
  btn.addEventListener("click", () => {
    openModal(modal);
    closeSidebar();
  });
});

function openModal(modal) {
  if (!modal) return;
  modal.classList.remove("hidden");
  modal.style.display = "flex";
  focusModal(modal);

  if (!modal.dataset.positioned) {
    const w = 540;
    const h = 450;
    const left = Math.max(20, Math.round((window.innerWidth - w) / 2));
    const top = Math.max(30, Math.round((window.innerHeight - h) / 2));
    modal.style.width = `${w}px`;
    modal.style.height = `${h}px`;
    modal.style.left = `${left}px`;
    modal.style.top = `${top}px`;
    modal.dataset.positioned = "true";
  }

  if (modal === modalTokens) {
    renderTokenActivityChart();
    loadModelLimits();
  }
}

function closeModal(modal) {
  if (!modal) return;
  modal.classList.add("hidden");
  modal.style.display = "none";
}

function focusModal(modal) {
  allFloatingModals.forEach(m => m.classList.remove("focused"));
  modal.classList.add("focused");
  topZIndex += 2;
  modal.style.zIndex = topZIndex;
}

allFloatingModals.forEach(win => {
  if (!win) return;
  win.addEventListener("pointerdown", () => focusModal(win));

  const titlebar = win.querySelector(".window-titlebar");
  const btnClose = win.querySelector(".win-btn-close");
  const btnMax = win.querySelector(".win-btn-maximize");
  const btnMin = win.querySelector(".win-btn-minimize");

  if (btnClose) btnClose.addEventListener("click", (e) => { e.stopPropagation(); closeModal(win); });

  if (btnMax) {
    btnMax.addEventListener("click", (e) => {
      e.stopPropagation();
      win.classList.toggle("maximized");
    });
  }

  if (btnMin) {
    btnMin.addEventListener("click", (e) => {
      e.stopPropagation();
      closeModal(win);
    });
  }

  // Modal Titlebar Dragging
  if (titlebar) {
    let isDraggingWin = false;
    let startX = 0, startY = 0, initLeft = 0, initTop = 0;

    titlebar.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button") || win.classList.contains("maximized")) return;
      isDraggingWin = true;
      startX = e.clientX;
      startY = e.clientY;
      initLeft = parseInt(win.style.left, 10) || win.offsetLeft;
      initTop = parseInt(win.style.top, 10) || win.offsetTop;
      titlebar.setPointerCapture(e.pointerId);
    });

    titlebar.addEventListener("pointermove", (e) => {
      if (!isDraggingWin) return;
      const dx = e.clientX - startX;
      const dy = e.clientY - startY;
      const newLeft = Math.max(10, Math.min(window.innerWidth - win.offsetWidth - 10, initLeft + dx));
      const newTop = Math.max(10, Math.min(window.innerHeight - win.offsetHeight - 10, initTop + dy));
      win.style.left = `${newLeft}px`;
      win.style.top = `${newTop}px`;
    });

    const stopDragWin = (e) => {
      if (isDraggingWin) {
        isDraggingWin = false;
        try { titlebar.releasePointerCapture(e.pointerId); } catch {}
      }
    };
    titlebar.addEventListener("pointerup", stopDragWin);
    titlebar.addEventListener("pointercancel", stopDragWin);
  }

  // Custom Corner / Edge Resizing
  const rhBR = win.querySelector(".rh-bottom-right");
  const rhR = win.querySelector(".rh-right");
  const rhB = win.querySelector(".rh-bottom");

  function attachResize(handle, allowX, allowY) {
    if (!handle) return;
    let isResizing = false;
    let startX = 0, startY = 0, initW = 0, initH = 0;

    handle.addEventListener("pointerdown", (e) => {
      if (win.classList.contains("maximized")) return;
      e.stopPropagation();
      isResizing = true;
      startX = e.clientX;
      startY = e.clientY;
      initW = win.offsetWidth;
      initH = win.offsetHeight;
      handle.setPointerCapture(e.pointerId);
    });

    handle.addEventListener("pointermove", (e) => {
      if (!isResizing) return;
      if (allowX) {
        const newW = Math.max(380, Math.min(window.innerWidth - win.offsetLeft - 10, initW + (e.clientX - startX)));
        win.style.width = `${newW}px`;
      }
      if (allowY) {
        const newH = Math.max(300, Math.min(window.innerHeight - win.offsetTop - 10, initH + (e.clientY - startY)));
        win.style.height = `${newH}px`;
      }
    });

    const stopResize = (e) => {
      if (isResizing) {
        isResizing = false;
        try { handle.releasePointerCapture(e.pointerId); } catch {}
      }
    };
    handle.addEventListener("pointerup", stopResize);
    handle.addEventListener("pointercancel", stopResize);
  }

  attachResize(rhBR, true, true);
  attachResize(rhR, true, false);
  attachResize(rhB, false, true);
});
