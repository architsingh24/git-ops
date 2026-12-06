// Chat: sending messages and drawing replies
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md).

// =========================================================================
// CENTRAL CHAT VIEWPORT & CONVERSATIONS
// =========================================================================
function setViewMode(mode) {
  if (mode === "landing") {
    body.classList.remove("state-active");
    body.classList.add("state-landing");
  } else {
    body.classList.remove("state-landing");
    body.classList.add("state-active");
  }
}

function createNewChat() {
  activeConversationId = null;
  localStorage.removeItem(STORAGE_KEY_ACTIVE_CONV);
  messagesStream.innerHTML = "";
  chatTextarea.value = "";
  adjustTextareaHeight();
  updateTokenEstimate();
  setViewMode("landing");
  renderPastConversations();
  chatTextarea.focus();
}

function loadConversationById(id) {
  const convo = conversations.find(c => c.id === id);
  if (!convo) return;

  activeConversationId = id;
  localStorage.setItem(STORAGE_KEY_ACTIVE_CONV, id);
  messagesStream.innerHTML = "";

  convo.messages.forEach(msg => {
    if (msg.role === "user") {
      renderUserBubble(msg.content, msg.timestamp);
    } else {
      renderAssistantBubble(msg);
    }
  });

  setViewMode(convo.messages.length > 0 ? "active" : "landing");
  renderPastConversations();
  scrollToBottom();
}

function adjustTextareaHeight() {
  chatTextarea.style.height = "auto";
  const newHeight = Math.min(chatTextarea.scrollHeight, 160);
  chatTextarea.style.height = `${newHeight}px`;
  btnSendMessage.disabled = !chatTextarea.value.trim() || isSending;
}

function updateTokenEstimate() {}

chatTextarea.addEventListener("input", () => {
  adjustTextareaHeight();
  updateTokenEstimate();
});

chatTextarea.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    if (!btnSendMessage.disabled) {
      handleUserSubmit();
    }
  }
});

btnSendMessage.addEventListener("click", () => {
  if (!btnSendMessage.disabled) {
    handleUserSubmit();
  }
});

document.querySelectorAll(".suggestion-chip").forEach(chip => {
  chip.addEventListener("click", () => {
    chatTextarea.value = chip.dataset.query;
    adjustTextareaHeight();
    updateTokenEstimate();
    handleUserSubmit();
  });
});

async function handleUserSubmit() {
  const text = chatTextarea.value.trim();
  if (!text || isSending) return;

  isSending = true;
  btnSendMessage.disabled = true;
  setViewMode("active");

  const timeStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

  if (!activeConversationId) {
    const newId = "convo_" + Date.now();
    const title = text.length > 36 ? text.slice(0, 34) + "..." : text;
    conversations.unshift({
      id: newId,
      title: title,
      createdAt: Date.now(),
      messages: []
    });
    activeConversationId = newId;
    localStorage.setItem(STORAGE_KEY_ACTIVE_CONV, newId);
  }

  const currentConvo = getActiveConversation();
  const userMsgObj = { role: "user", content: text, timestamp: timeStr };
  currentConvo.messages.push(userMsgObj);
  saveConversations();
  renderUserBubble(text, timeStr);

  chatTextarea.value = "";
  adjustTextareaHeight();
  updateTokenEstimate();

  const loadingId = renderLoadingBubble();
  scrollToBottom();

  const selectedModel = activeModelSelect.value;
  const apiKeys = getApiKeysPayload();
  // Recent turns give the model context for follow-ups ("now show its branches").
  const history = currentConvo.messages.slice(0, -1).slice(-6)
    .filter(m => m.role === "user" || (m.role === "assistant" && !m.isError))
    .map(m => ({ role: m.role, content: String(m.content || "").slice(0, 2000) }));

  try {
    const data = await streamChat({ prompt: text, model: selectedModel, api_keys: apiKeys, history },
                                  status => setLoadingStatus(loadingId, status));
    removeElementById(loadingId);

    // "From now on use Claude" / "go back to auto": move the model picker too.
    const directive = data.route && data.route.directive;
    if (directive && directive.sticky) {
      const option = [...activeModelSelect.options].find(o => o.value === directive.model && !o.disabled);
      if (option) activeModelSelect.value = directive.model;
    }

    const failed = data.ok === false;
    const assistantMsgObj = {
      role: "assistant",
      content: failed ? `Error: ${data.detail || data.error || "Failed to process query."}` : (data.content || ""),
      isError: failed,
      model_name: data.model_name || data.model || selectedModel,
      route: data.route || null,
      fallbacks: data.fallbacks || [],
      usage: data.usage || { total_tokens: 0, cost_usd: 0 },
      latency_ms: data.latency_ms || 0,
      tool_calls: data.tool_calls || (data.tool_call ? [data.tool_call] : []),
      harness: data.harness || null,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };


    currentConvo.messages.push(assistantMsgObj);
    saveConversations();
    renderAssistantBubble(assistantMsgObj);

    recordActivityPoint(assistantMsgObj.usage.total_tokens || 120);
    refreshSystemStats();
    loadModelLimits();

  } catch (err) {
    removeElementById(loadingId);
    const errorMsgObj = {
      role: "assistant",
      content: `❌ Server communication error: ${err.message}`,
      isError: true,
      model_name: "Error",
      usage: { total_tokens: 0, cost_usd: 0 },
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };
    currentConvo.messages.push(errorMsgObj);
    saveConversations();
    renderAssistantBubble(errorMsgObj);
  } finally {
    isSending = false;
    btnSendMessage.disabled = false;
    chatTextarea.focus();
    renderPastConversations();
    scrollToBottom();
  }
}

function renderUserBubble(text, timeStr) {
  const wrap = document.createElement("div");
  wrap.className = "msg-bubble-wrap user";
  wrap.innerHTML = `<div class="msg-bubble" title="${escapeHtml(timeStr || "")}">${escapeHtml(text)}</div>`;
  messagesStream.appendChild(wrap);
}

function formatMs(ms) {
  if (!ms) return "";
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`;
}

function renderToolCall(call) {
  const result = call.result || {};
  const ok = result.ok !== false;
  return `
    <details class="detail-tool">
      <summary>
        <span class="detail-tool-name">${escapeHtml(call.name)}</span>
        <span class="tool-status ${ok ? "ok" : "err"}">${ok ? "ok" : "failed"}</span>
        <span class="detail-muted">${formatMs(result.execution_ms)}</span>
      </summary>
      <div class="detail-label">Arguments</div>
      <pre>${escapeHtml(JSON.stringify(call.arguments || {}, null, 2))}</pre>
      <div class="detail-label">Result</div>
      <pre>${escapeHtml(JSON.stringify(result, null, 2))}</pre>
    </details>`;
}

// Answer first. How it was produced (model, tier, tools, tokens, cost)
// sits behind one quiet "Details" toggle under the answer.
function renderAssistantBubble(data) {
  const wrap = document.createElement("div");
  wrap.className = "msg-bubble-wrap assistant" + (data.isError ? " is-error" : "");
  const usage = data.usage || {};
  const route = data.route;
  const calls = (data.tool_calls || (data.tool_call ? [data.tool_call] : [])).filter(c => c && c.name);
  const fallbacks = data.fallbacks || [];

  const summaryParts = [escapeHtml(data.model_name || "Smart Agent")];
  if (calls.length) summaryParts.push(`${calls.length} tool${calls.length > 1 ? "s" : ""}`);
  if (data.latency_ms) summaryParts.push(formatMs(data.latency_ms));
  if (fallbacks.length) summaryParts.push(`<span class="detail-warn">fallback used</span>`);

  const tokens = usage.total_tokens || 0;
  const rows = [];
  if (route) {
    const tier = route.used_tier ?? route.tier;
    rows.push(`<div class="detail-row"><span class="detail-label">Route</span><span>Tier ${tier} · ${escapeHtml(route.reason || "")}</span></div>`);
  }
  const steps = (data.harness && data.harness.steps) || [];
  if (steps.length > 1 || steps.some(st => st.repairs && st.repairs.length)) {
    const items = steps.map((st, i) => {
      const how = st.how === "local" ? "free, local" : st.how === "model" ? escapeHtml(st.source) : escapeHtml(st.how);
      const fix = st.repairs && st.repairs.length ? ` · repaired: ${escapeHtml(st.repairs.join(", "))}` : "";
      return `<li>${escapeHtml(st.text)} → ${escapeHtml(st.tool || "no tool")} (${how})${fix}</li>`;
    }).join("");
    rows.push(`<div class="detail-row"><span class="detail-label">Steps</span><ol class="detail-steps">${items}</ol></div>`);
  }
  fallbacks.forEach(f => {
    rows.push(`<div class="detail-row"><span class="detail-label">Fallback</span><span class="detail-warn">${escapeHtml(f.model)} failed: ${escapeHtml(f.error)}</span></div>`);
  });
  rows.push(`<div class="detail-row"><span class="detail-label">Usage</span><span>${usage.estimated ? "~" : ""}${tokens.toLocaleString()} tokens · $${(usage.cost_usd || 0).toFixed(4)}${usage.estimated ? " (estimated)" : ""}</span></div>`);
  if (data.timestamp) rows.push(`<div class="detail-row"><span class="detail-label">Time</span><span>${escapeHtml(data.timestamp)}</span></div>`);

  const footer = data.isError ? "" : `
    <details class="msg-details">
      <summary>${summaryParts.join(" · ")}<span class="msg-details-toggle">Details</span></summary>
      <div class="msg-details-body">
        ${rows.join("")}
        ${calls.map(renderToolCall).join("")}
      </div>
    </details>`;

  wrap.innerHTML = `
    <div class="msg-bubble">
      <div class="markdown-body">${renderMarkdownSafe(data.content || "")}</div>
    </div>
    ${footer}
  `;
  messagesStream.appendChild(wrap);
}

function renderLoadingBubble() {
  const id = "loading_" + Date.now();
  const wrap = document.createElement("div");
  wrap.id = id;
  wrap.className = "msg-bubble-wrap assistant";
  wrap.innerHTML = `
    <div class="msg-bubble">
      <div class="msg-progress">
        <div class="msg-thinking"><span></span><span></span><span></span></div>
        <span class="msg-progress-text" aria-live="polite">Thinking…</span>
      </div>
    </div>
  `;
  messagesStream.appendChild(wrap);
  return id;
}

function setLoadingStatus(loadingId, text) {
  const el = document.querySelector(`#${loadingId} .msg-progress-text`);
  if (el) el.textContent = text;
}

// Turn a progress event from /api/chat/stream into a short status line.
function describeProgress(event) {
  switch (event.type) {
    case "model": return `Asking ${event.label}…`;
    case "tool_start": return `Running ${event.name}…`;
    case "tool_end": return event.ok === false ? `${event.name} failed, continuing…` : `${event.name} done`;
    case "thinking": return "Reading the results…";
    case "fallback": return `${event.model} didn't answer, trying the next model…`;
    case "plan": return event.steps && event.steps.length > 1 ? `Split into ${event.steps.length} steps…` : null;
    case "step": return event.total > 1 ? `Step ${event.index} of ${event.total}: ${event.text}` : null;
    case "repair": return `Fixing: ${event.action}…`;
    default: return null;
  }
}

// POST to the streaming endpoint and report progress until the final result.
async function streamChat(payload, onStatus) {
  const response = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => ({}));
    return { ok: false, error: body.detail || body.error || `Request failed (${response.status})` };
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let newline;
    while ((newline = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, newline).trim();
      buffer = buffer.slice(newline + 1);
      if (!line) continue;
      const event = JSON.parse(line);
      if (event.type === "done") return event.result;
      if (event.type === "error") return { ok: false, error: event.error };
      const status = describeProgress(event);
      if (status) onStatus(status);
    }
  }
  return { ok: false, error: "The connection closed before the answer arrived." };
}

function removeElementById(id) {
  const el = document.getElementById(id);
  if (el) el.remove();
}

function scrollToBottom() {
  requestAnimationFrame(() => {
    messagesFlowContainer.scrollTop = messagesFlowContainer.scrollHeight;
  });
}
