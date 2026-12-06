// Sidebar and conversation history
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md).

// =========================================================================
// ANIMATED SIDEBAR & HISTORY
// =========================================================================
function toggleSidebar() { body.classList.toggle("sidebar-open"); }
function closeSidebar() { body.classList.remove("sidebar-open"); }

sidebarToggleBtn.addEventListener("click", toggleSidebar);
sidebarCloseBtn.addEventListener("click", closeSidebar);
sidebarBackdrop.addEventListener("click", closeSidebar);
btnNewChat.addEventListener("click", () => {
  createNewChat();
  closeSidebar();
});

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "b") {
    e.preventDefault();
    toggleSidebar();
  }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "n") {
    e.preventDefault();
    createNewChat();
  }
});

function renderPastConversations() {
  if (!conversations.length) {
    historyContainer.innerHTML = `<div style="padding: 14px 8px; color: var(--text-tertiary); font-size: 12px;">No past conversations found.</div>`;
    return;
  }

  const now = new Date();
  const todayList = [];
  const yesterdayList = [];
  const prev7DaysList = [];
  const olderList = [];

  conversations.forEach(c => {
    const cDate = new Date(c.createdAt || Date.now());
    const diffMs = now - cDate;
    const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));

    if (diffDays === 0 && now.getDate() === cDate.getDate()) todayList.push(c);
    else if (diffDays <= 1) yesterdayList.push(c);
    else if (diffDays <= 7) prev7DaysList.push(c);
    else olderList.push(c);
  });

  let html = "";
  if (todayList.length) html += buildHistorySectionHtml("Today", todayList);
  if (yesterdayList.length) html += buildHistorySectionHtml("Yesterday", yesterdayList);
  if (prev7DaysList.length) html += buildHistorySectionHtml("Previous 7 Days", prev7DaysList);
  if (olderList.length) html += buildHistorySectionHtml("Older", olderList);

  historyContainer.innerHTML = html;

  historyContainer.querySelectorAll(".history-item-row").forEach(row => {
    row.addEventListener("click", (e) => {
      if (e.target.closest(".history-del-icon")) return;
      loadConversationById(row.dataset.id);
      closeSidebar();
    });
  });

  historyContainer.querySelectorAll(".history-del-icon").forEach(btn => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const cid = btn.dataset.id;
      conversations = conversations.filter(c => c.id !== cid);
      saveConversations();
      if (activeConversationId === cid) {
        createNewChat();
      } else {
        renderPastConversations();
      }
    });
  });
}

function buildHistorySectionHtml(title, items) {
  return `
    <div>
      <div class="history-period-title">${title}</div>
      ${items.map(item => `
        <div class="history-item-row ${item.id === activeConversationId ? 'active' : ''}" data-id="${item.id}">
          <span class="history-agent-dot" style="background: var(--color-nexus);"></span>
          <span class="history-title-text">${escapeHtml(item.title)}</span>
          <button class="history-del-icon" data-id="${item.id}" title="Delete chat">
            <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
          </button>
        </div>
      `).join("")}
    </div>
  `;
}
