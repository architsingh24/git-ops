// Start-up: load data and draw the page
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md).

// =========================================================================
// INITIALIZATION
// =========================================================================
loadCurrentUser();
loadSettings();

// Fresh account: open Settings so the keys can be saved right away.
if (new URLSearchParams(window.location.search).get("welcome")) {
  history.replaceState(null, "", "/");
  openModal(modalSettings);
}
loadToolsCatalog();
refreshSystemStats();
loadModelCatalog();
setViewMode("landing");

// Load chat history from the server, then reopen the last chat if any.
loadConversations().then(() => {
  renderPastConversations();
  const savedConvoId = localStorage.getItem(STORAGE_KEY_ACTIVE_CONV);
  if (savedConvoId && conversations.some(c => c.id === savedConvoId)) {
    loadConversationById(savedConvoId);
  }
});

// Periodic status poll
setInterval(refreshSystemStats, 8000);
