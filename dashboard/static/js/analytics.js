// Tools catalog and token analytics
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md).

// =========================================================================
// TOOLS CATALOG & LIVE ANALYTICS
// =========================================================================
async function loadToolsCatalog() {
  try {
    const res = await fetch("/api/tools");
    const data = await res.json();
    if (data.ok) {
      toolsCatalog = data.tools || [];
      renderToolsGrid(toolsCatalog);
      sidebarToolCount.textContent = `${toolsCatalog.length}`;
      toolsModalBadge.textContent = `${toolsCatalog.length} Connected`;
    }
  } catch (e) {
    console.warn("Failed loading tools:", e);
  }
}

function renderToolsGrid(tools) {
  if (!toolsGridList) return;
  if (!tools.length) {
    toolsGridList.innerHTML = `<div style="grid-column: 1/-1; padding: 20px; text-align: center; color: var(--text-tertiary);">No tools found.</div>`;
    return;
  }

  toolsGridList.innerHTML = tools.map(t => {
    const isEnabled = !disabledToolNames.has(t.name);
    return `
      <div class="tool-grid-card">
        <div class="tool-card-top">
          <span class="tool-name-tag">${escapeHtml(t.name)}</span>
          <label class="switch-wrap">
            <input type="checkbox" ${isEnabled ? 'checked' : ''} onchange="toggleToolStatus('${t.name}', this.checked)">
            <span class="switch-slider"></span>
          </label>
        </div>
        <div class="tool-desc-text">${escapeHtml(t.description)}</div>
        <div class="tool-card-bottom">
          <span class="tool-cat-pill">${escapeHtml(t.category)}</span>
          <button class="btn-try-tool" onclick="insertPromptAndClose('${escapeHtml(t.sample_query)}')">Try Sample</button>
        </div>
      </div>
    `;
  }).join("");
}

window.toggleToolStatus = function(toolName, enabled) {
  if (enabled) disabledToolNames.delete(toolName);
  else disabledToolNames.add(toolName);
  localStorage.setItem(STORAGE_KEY_DISABLED_TOOLS, JSON.stringify([...disabledToolNames]));
  const activeCount = toolsCatalog.length - disabledToolNames.size;
  sidebarToolCount.textContent = `${activeCount}`;
  toolsModalBadge.textContent = `${activeCount} Connected`;
};

window.insertPromptAndClose = function(sampleQuery) {
  if (!sampleQuery) return;
  chatTextarea.value = sampleQuery;
  adjustTextareaHeight();
  updateTokenEstimate();
  closeModal(modalTools);
  chatTextarea.focus();
};

toolsSearchInput.addEventListener("input", (e) => {
  const q = e.target.value.toLowerCase().trim();
  if (!q) {
    renderToolsGrid(toolsCatalog);
    return;
  }
  const filtered = toolsCatalog.filter(t => 
    t.name.toLowerCase().includes(q) ||
    t.category.toLowerCase().includes(q) ||
    t.description.toLowerCase().includes(q)
  );
  renderToolsGrid(filtered);
});

// --- TOKEN METRICS & TIMELINE CANVAS ---
async function refreshSystemStats() {
  try {
    const res = await fetch("/api/status");
    const data = await res.json();
    if (!data.ok) return;

    const mcp = data.mcp_server || {};
    const tokens = data.tokens || {};

    const costStr = `$${(tokens.total_cost_usd || 0).toFixed(4)}`;
    sidebarCostPill.textContent = costStr;

    if (mcp.is_running) {
      sidebarMcpStatusTag.style.background = "#10B981";
      mcpStatusHeadline.textContent = `MCP Server Online (PID ${mcp.pid})`;
      mcpStatusSub.textContent = `${mcp.endpoint} · token required · up ${mcp.uptime_seconds || 0}s`;
      btnMcpCopyToken.hidden = false;
      mcpLiveDot.style.background = "#10B981";
      btnMcpToggleWin.textContent = "Stop";
    } else {
      sidebarMcpStatusTag.style.background = "#F43F5E";
      mcpStatusHeadline.textContent = "MCP Server Stopped";
      mcpStatusSub.textContent = "Only needed for desktop AI clients; the chat works without it";
      btnMcpCopyToken.hidden = true;
      mcpLiveDot.style.background = "#F43F5E";
      btnMcpToggleWin.textContent = "Start";
    }

    metricTotalTokensVal.textContent = (tokens.total_tokens || 0).toLocaleString();
    metricCostVal.textContent = costStr;
    metricPromptTokensVal.textContent = (tokens.total_prompt_tokens || 0).toLocaleString();
    metricCompletionTokensVal.textContent = (tokens.total_completion_tokens || 0).toLocaleString();
    metricAvgTokensVal.textContent = `Avg ${(tokens.avg_tokens_per_request || 0).toFixed(0)} / req`;
    analyticsToolCallsCount.textContent = `${tokens.total_tool_calls || 0} Tool Calls`;

    const sum = (tokens.total_prompt_tokens || 0) + (tokens.total_completion_tokens || 0);
    if (sum > 0) {
      const pPct = Math.round((tokens.total_prompt_tokens / sum) * 100);
      analyticsBarPrompt.style.width = `${pPct}%`;
      analyticsBarCompletion.style.width = `${100 - pPct}%`;
      lblPromptPct.textContent = `${pPct}%`;
      lblCompletionPct.textContent = `${100 - pPct}%`;
    }

    const profileReposCount = document.getElementById("profile-repos-count");
    if (profileReposCount && mcp.cloned_repos) {
      profileReposCount.textContent = `${mcp.cloned_repos.length} Cloned`;
    }

  } catch (e) {
    console.warn("Status error:", e);
  }
}

function recordActivityPoint(tokens) {
  activityHistoryPoints.push(tokens);
  if (activityHistoryPoints.length > 25) activityHistoryPoints.shift();
  renderTokenActivityChart();
}

function renderTokenActivityChart() {
  if (!tokenActivityCanvas) return;
  const ctx = tokenActivityCanvas.getContext("2d");
  const w = tokenActivityCanvas.width = tokenActivityCanvas.parentElement.clientWidth || 400;
  const h = tokenActivityCanvas.height = 90;

  ctx.clearRect(0, 0, w, h);

  if (activityHistoryPoints.length < 2) {
    ctx.fillStyle = "rgba(255, 255, 255, 0.2)";
    ctx.font = "11px Inter, sans-serif";
    ctx.fillText("Awaiting activity data points...", 14, 48);
    return;
  }

  const maxVal = Math.max(...activityHistoryPoints, 500);
  const step = w / (activityHistoryPoints.length - 1);

  ctx.beginPath();
  ctx.moveTo(0, h);

  activityHistoryPoints.forEach((val, i) => {
    const cx = i * step;
    const cy = h - (val / maxVal) * (h - 20) - 10;
    if (i === 0) ctx.lineTo(cx, cy);
    else ctx.lineTo(cx, cy);
  });

  ctx.lineTo(w, h);
  ctx.closePath();

  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, "rgba(99, 102, 241, 0.4)");
  grad.addColorStop(1, "rgba(99, 102, 241, 0.0)");
  ctx.fillStyle = grad;
  ctx.fill();

  // Line stroke
  ctx.beginPath();
  activityHistoryPoints.forEach((val, i) => {
    const cx = i * step;
    const cy = h - (val / maxVal) * (h - 20) - 10;
    if (i === 0) ctx.moveTo(cx, cy);
    else ctx.lineTo(cx, cy);
  });
  ctx.strokeStyle = "#6366F1";
  ctx.lineWidth = 2;
  ctx.stroke();
}

btnResetAnalytics.addEventListener("click", async () => {
  if (confirm("Reset token analytics and conversation history counters?")) {
    await fetch("/api/tokens/reset", { method: "POST" });
    activityHistoryPoints = [];
    refreshSystemStats();
    renderTokenActivityChart();
  }
});
