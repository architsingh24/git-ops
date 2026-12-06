// Session handling, page references and shared state
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md).

// Any API call that comes back 401 means the session ended: go sign in again.
(() => {
  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const res = await nativeFetch(...args);
    const url = typeof args[0] === "string" ? args[0] : args[0]?.url || "";
    if (res.status === 401 && url.includes("/api/") && !url.includes("/api/auth/")) {
      window.location.replace("/login");
    }
    return res;
  };
})();

// =========================================================================
// DOM REFERENCES
// =========================================================================
const body = document.body;
const sidebar = document.getElementById("app-sidebar");
const sidebarToggleBtn = document.getElementById("sidebar-toggle-btn");
const sidebarCloseBtn = document.getElementById("sidebar-close-btn");
const sidebarBackdrop = document.getElementById("sidebar-backdrop");
const btnNewChat = document.getElementById("btn-new-chat");
const historyContainer = document.getElementById("history-container");

// Main Chat Stream & Composer
const messagesFlowContainer = document.getElementById("messages-flow-container");
const messagesStream = document.getElementById("messages-stream");
const chatTextarea = document.getElementById("chat-textarea");
const btnSendMessage = document.getElementById("btn-send-message");
const activeModelSelect = document.getElementById("active-model-select");

// Pinned Bottom Nav Buttons & Floating Modals
const navBtnTools = document.getElementById("nav-btn-tools");
const navBtnTokens = document.getElementById("nav-btn-tokens");
const navBtnSettings = document.getElementById("nav-btn-settings");
const navBtnProfile = document.getElementById("nav-btn-profile");

const sidebarToolCount = document.getElementById("sidebar-tool-count");
const sidebarCostPill = document.getElementById("sidebar-cost-pill");
const sidebarMcpStatusTag = document.getElementById("sidebar-mcp-status-tag");

const modalTools = document.getElementById("modal-tools");
const modalTokens = document.getElementById("modal-tokens");
const modalSettings = document.getElementById("modal-settings");
const modalProfile = document.getElementById("modal-profile");
const allFloatingModals = [modalTools, modalTokens, modalSettings, modalProfile];

// Tools Modal
const toolsSearchInput = document.getElementById("tools-search-input");
const toolsGridList = document.getElementById("tools-grid-list");
const toolsModalBadge = document.getElementById("tools-modal-badge");

// Analytics Modal
const metricTotalTokensVal = document.getElementById("metric-total-tokens-val");
const metricAvgTokensVal = document.getElementById("metric-avg-tokens-val");
const metricCostVal = document.getElementById("metric-cost-val");
const metricPromptTokensVal = document.getElementById("metric-prompt-tokens-val");
const metricCompletionTokensVal = document.getElementById("metric-completion-tokens-val");
const analyticsBarPrompt = document.getElementById("analytics-bar-prompt");
const analyticsBarCompletion = document.getElementById("analytics-bar-completion");
const lblPromptPct = document.getElementById("lbl-prompt-pct");
const lblCompletionPct = document.getElementById("lbl-completion-pct");
const analyticsToolCallsCount = document.getElementById("analytics-tool-calls-count");
const tokenActivityCanvas = document.getElementById("token-activity-canvas");
const btnResetAnalytics = document.getElementById("btn-reset-analytics");

// Settings Modal
const cfgKeyGemini = document.getElementById("cfg-key-gemini");
const cfgKeyOpenAI = document.getElementById("cfg-key-openai");
const cfgKeyAnthropic = document.getElementById("cfg-key-anthropic");
const cfgKeyGroq = document.getElementById("cfg-key-groq");
const cfgKeyOllama = document.getElementById("cfg-key-ollama");
const btnSaveSettings = document.getElementById("btn-save-settings");
const saveStatusMsg = document.getElementById("save-status-msg");
const btnMcpRestartWin = document.getElementById("btn-mcp-restart-win");
const btnMcpToggleWin = document.getElementById("btn-mcp-toggle-win");
const btnMcpCopyToken = document.getElementById("btn-mcp-copy-token");
const mcpStatusHeadline = document.getElementById("mcp-status-headline");
const mcpStatusSub = document.getElementById("mcp-status-sub");
const mcpLiveDot = document.getElementById("mcp-live-dot");

// =========================================================================
// STORAGE & STATE
// =========================================================================
const STORAGE_KEY_CONVOS = "gitops_agent_convos_v5";
const STORAGE_KEY_ACTIVE_CONV = "gitops_active_convo_id_v5";
const STORAGE_KEY_DISABLED_TOOLS = "gitops_disabled_tools";

let conversations = [];
let activeConversationId = null;
let toolsCatalog = [];
let disabledToolNames = new Set(JSON.parse(localStorage.getItem(STORAGE_KEY_DISABLED_TOOLS) || "[]"));
let isSending = false;
let activityHistoryPoints = [];
let topZIndex = 500;  // stacking order for pop-up windows

// Chat history lives on the server, encrypted for this account, so it
// follows you to any browser. Older versions kept it in browser storage;
// that copy is moved to the server once and then removed.
async function loadConversations() {
  try {
    const res = await fetch("/api/conversations");
    conversations = res.ok ? (await res.json()).conversations : [];
  } catch {
    conversations = [];
  }

  let legacy = [];
  try { legacy = JSON.parse(localStorage.getItem(STORAGE_KEY_CONVOS) || "[]"); } catch { legacy = []; }
  if (legacy.length) {
    const known = new Set(conversations.map(c => c.id));
    const merged = [...conversations, ...legacy.filter(c => !known.has(c.id))]
      .sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0));
    if (merged.length !== conversations.length) {
      conversations = merged;
      if (await pushConversations()) localStorage.removeItem(STORAGE_KEY_CONVOS);
    } else {
      localStorage.removeItem(STORAGE_KEY_CONVOS);
    }
  }
}

let saveTimer = null;

async function pushConversations(keepalive = false) {
  try {
    const res = await fetch("/api/conversations", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ conversations }),
      keepalive,
    });
    return res.ok;
  } catch (err) {
    console.warn("Could not save chat history", err);
    return false;
  }
}

// Saves are batched: several changes in quick succession send one request.
function saveConversations() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => { saveTimer = null; pushConversations(); }, 300);
}

// Don't lose a pending save when the tab closes.
window.addEventListener("pagehide", () => {
  if (saveTimer) {
    clearTimeout(saveTimer);
    saveTimer = null;
    pushConversations(true);
  }
});

function getActiveConversation() {
  return conversations.find(c => c.id === activeConversationId);
}
