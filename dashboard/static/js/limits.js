// Model limits: per-model usage, the provider's limits, what's left and when it resets
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md). Data: GET /api/limits (dashboard/limits.py).

const limitsList = document.getElementById("model-limits-list");
const limitsUpdated = document.getElementById("limits-updated");
let limitsClockOffset = 0;   // server time minus browser time, in seconds
let limitsLoading = false;

async function loadModelLimits() {
  if (!limitsList || limitsLoading) return;
  limitsLoading = true;
  try {
    const res = await fetch("/api/limits");
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || "failed");
    limitsClockOffset = data.now - Date.now() / 1000;
    renderModelLimits(data.models || []);
    limitsUpdated.textContent = `Updated ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
  } catch (e) {
    limitsUpdated.textContent = "Couldn't load limits";
  } finally {
    limitsLoading = false;
  }
}

function fmtNum(n) {
  if (n === null || n === undefined) return "–";
  if (n >= 1e6) return `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M`;
  if (n >= 1e4) return `${(n / 1e3).toFixed(0)}k`;
  return n.toLocaleString();
}

function fmtWait(seconds) {
  if (seconds <= 0) return "now";
  if (seconds < 60) return `${Math.ceil(seconds)}s`;
  const m = Math.floor(seconds / 60), s = Math.floor(seconds % 60);
  if (m < 60) return s ? `${m}m ${s}s` : `${m}m`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

function resetText(resetAt) {
  return resetAt ? `<span class="limit-countdown" data-reset-at="${resetAt}"></span>` : "";
}

function renderMeter(m) {
  const hasLimit = m.limit !== null && m.limit !== undefined;
  const left = hasLimit ? Math.max(0, m.remaining ?? m.limit) : null;
  const pct = hasLimit && m.limit > 0 ? Math.round((left / m.limit) * 100) : 0;
  const level = pct <= 10 ? "low" : pct <= 35 ? "mid" : "ok";
  const amount = hasLimit
    ? `<b>${fmtNum(left)}</b> of ${fmtNum(m.limit)} left`
    : `${fmtNum(m.used ?? 0)} used · limit not known yet`;
  const isFull = hasLimit && left >= m.limit;
  const when = m.reset_at && !isFull
    ? ` · ${m.key.endsWith("_day") ? "resets in" : "full again in"} ${resetText(m.reset_at)}`
    : "";
  return `
    <div class="limit-meter" title="${escapeHtml(m.source)}">
      <div class="limit-meter-top">
        <span>${escapeHtml(m.label)}</span>
        <span class="limit-meter-amount">${amount}${when}</span>
      </div>
      ${hasLimit ? `<div class="limit-bar"><div class="limit-bar-fill level-${level}" style="width:${pct}%"></div></div>` : ""}
    </div>`;
}

function renderModelLimits(models) {
  if (!models.length) {
    limitsList.innerHTML = `<div class="limits-empty">No AI models set up yet. Add an API key in <b>Settings</b>; the free Smart Agent has no limits.</div>`;
    return;
  }
  limitsList.innerHTML = models.map(m => {
    const u = m.usage;
    const headline = m.blocked
      ? `<span class="limit-badge badge-blocked">Paused: ${escapeHtml(m.blocked.reason)}${m.blocked.until ? ` · try again in ${resetText(m.blocked.until)}` : ""}</span>`
      : m.messages_left !== null && m.messages_left !== undefined
        ? `<span class="limit-badge ${m.messages_left < 5 ? "badge-low" : ""}" title="Estimated from this model's average use per message; the tightest limit is ${escapeHtml(m.limited_by || "")}">≈ ${fmtNum(m.messages_left)} more message${m.messages_left === 1 ? "" : "s"} now</span>`
        : m.provider === "ollama" ? `<span class="limit-badge">Unlimited</span>` : "";
    const meters = m.meters.length
      ? m.meters.map(renderMeter).join("")
      : m.waiting_for_first_reply
        ? `<div class="limits-empty">${escapeHtml(m.vendor)} reports this model's limits with each reply; they'll appear after its first answer.</div>`
        : "";
    const editor = m.editable_limits ? `
      <details class="limit-edit">
        <summary>Set this model's limits from Google AI Studio</summary>
        <div class="limit-edit-row">
          <label>RPM <input type="number" min="0" data-k="rpm" value="${m.user_limits.rpm || ""}"></label>
          <label>TPM <input type="number" min="0" data-k="tpm" value="${m.user_limits.tpm || ""}"></label>
          <label>RPD <input type="number" min="0" data-k="rpd" value="${m.user_limits.rpd || ""}"></label>
          <button class="btn-try-tool" onclick="saveModelLimits('${m.id}', this)">Save</button>
        </div>
        <div class="limit-note">Find them at <a href="https://aistudio.google.com/rate-limit" target="_blank" rel="noopener noreferrer">aistudio.google.com/rate-limit</a> (they depend on your project's tier). Leave a box empty to clear it.</div>
      </details>` : "";
    return `
      <div class="limit-card ${m.available ? "" : "limit-card-off"}">
        <div class="limit-card-head">
          <div>
            <span class="limit-model">${escapeHtml(m.label)}</span>
            <span class="limit-vendor">${escapeHtml(m.vendor)} · Tier ${m.tier}${m.available ? "" : " · no key saved"}</span>
          </div>
          ${headline}
        </div>
        ${meters}
        <div class="limit-usage">
          Today: ${u.today.calls} call${u.today.calls === 1 ? "" : "s"} · ${fmtNum(u.today.tokens)} tokens · $${u.today.cost_usd.toFixed(4)}
          <span class="limit-sep">|</span> This month: $${u.month.cost_usd.toFixed(4)}
        </div>
        <div class="limit-note">${escapeHtml(m.note)}</div>
        ${editor}
      </div>`;
  }).join("");
  tickLimitCountdowns();
}

window.saveModelLimits = async function (modelId, btn) {
  const body = {};
  btn.closest(".limit-edit-row").querySelectorAll("input[data-k]").forEach(i => {
    body[i.dataset.k] = i.value === "" ? null : Number(i.value);
  });
  btn.disabled = true;
  try {
    const res = await fetch(`/api/limits/${encodeURIComponent(modelId)}`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error((await res.json()).detail || "failed");
    await loadModelLimits();
  } catch (e) {
    alert(`Couldn't save the limits: ${e.message}`);
  } finally {
    btn.disabled = false;
  }
};

// Countdowns tick every second; when one reaches zero the numbers are reloaded.
function tickLimitCountdowns() {
  const now = Date.now() / 1000 + limitsClockOffset;
  let expired = false;
  document.querySelectorAll(".limit-countdown").forEach(el => {
    const wait = Number(el.dataset.resetAt) - now;
    el.textContent = fmtWait(wait);
    if (wait <= 0 && !el.dataset.done) {
      el.dataset.done = "1";
      expired = true;
    }
  });
  if (expired && modalTokens && !modalTokens.classList.contains("hidden")) loadModelLimits();
}
setInterval(tickLimitCountdowns, 1000);
// Keep the numbers fresh while the Analytics window is open.
setInterval(() => {
  if (modalTokens && !modalTokens.classList.contains("hidden")) loadModelLimits();
}, 15000);
