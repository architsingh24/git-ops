// Settings: API keys, model list, account, MCP server
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md).

// =========================================================================
// SETTINGS & MCP LIFECYCLE
// =========================================================================
// The model picker lists every model the router knows. Models without a
// saved key stay visible but disabled, so it's clear what a key unlocks.
async function loadModelCatalog() {
  try {
    const res = await fetch("/api/models");
    if (!res.ok) return;
    const { models } = await res.json();
    const previous = activeModelSelect.value || "auto";
    const tierName = { 0: "Tier 0 · local", 1: "Tier 1 · fast", 2: "Tier 2 · reasoning" };
    activeModelSelect.innerHTML = `<option value="auto">Auto (router picks)</option>` + [0, 1, 2].map(t => {
      const opts = models.filter(m => m.tier === t).map(m =>
        `<option value="${escapeHtml(m.id)}" ${m.available ? "" : "disabled"}>${escapeHtml(m.label)}${m.available ? "" : " (no key)"}</option>`
      ).join("");
      return opts ? `<optgroup label="${tierName[t]}">${opts}</optgroup>` : "";
    }).join("");
    const stillValid = [...activeModelSelect.options].some(o => o.value === previous && !o.disabled);
    activeModelSelect.value = stillValid ? previous : "auto";
  } catch (err) {
    console.warn("Could not load models", err);
  }
}

// API keys live server-side, encrypted with the login password. The page
// never receives saved keys back; it only learns which ones are set.
const KEY_INPUTS = {
  gemini: cfgKeyGemini,
  openai: cfgKeyOpenAI,
  anthropic: cfgKeyAnthropic,
  groq: cfgKeyGroq,
};

function renderSavedKeys(keys) {
  Object.entries(KEY_INPUTS).forEach(([provider, input]) => {
    const info = keys[provider] || {};
    const tag = document.querySelector(`[data-saved-for="${provider}"]`);
    const removeBtn = document.querySelector(`[data-remove="${provider}"]`);
    input.value = "";
    input.placeholder = info.saved ? `Saved key ${info.hint || ""} · type to replace` : input.dataset.defaultPlaceholder;
    if (tag) { tag.hidden = !info.saved; tag.textContent = "Saved"; }
    if (removeBtn) removeBtn.hidden = !info.saved;
  });
  cfgKeyOllama.value = keys.ollama_url || "http://localhost:11434";
}

async function putKeys(changes) {
  const res = await fetch("/api/settings/keys", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || "Could not save settings");
  renderSavedKeys(body.keys);
  loadModelCatalog();
  return body.keys;
}

function flashSaveStatus(text) {
  saveStatusMsg.textContent = text;
  setTimeout(() => { saveStatusMsg.textContent = ""; }, 2500);
}

async function loadSettings() {
  try {
    const res = await fetch("/api/settings/keys");
    if (!res.ok) return;
    renderSavedKeys((await res.json()).keys);

    // One-time move of keys that older versions kept in browser storage.
    const legacy = {};
    Object.keys(KEY_INPUTS).forEach((p) => {
      const v = localStorage.getItem(`key_${p}`);
      if (v) legacy[p] = v;
    });
    const legacyOllama = localStorage.getItem("key_ollama");
    if (legacyOllama) legacy.ollama_url = legacyOllama;
    if (Object.keys(legacy).length) {
      await putKeys(legacy);
      ["gemini", "openai", "anthropic", "groq", "ollama"].forEach((p) => localStorage.removeItem(`key_${p}`));
    }
  } catch (err) {
    console.warn("Could not load saved keys", err);
  }
}

// Only keys typed into the form right now are sent; the server fills in
// the saved ones.
function getApiKeysPayload() {
  const payload = {};
  Object.entries(KEY_INPUTS).forEach(([provider, input]) => {
    const v = input.value.trim();
    if (v) payload[provider] = v;
  });
  const ollama = cfgKeyOllama.value.trim();
  if (ollama) payload.ollama_url = ollama;
  return payload;
}

btnSaveSettings.addEventListener("click", async () => {
  btnSaveSettings.disabled = true;
  try {
    await putKeys(getApiKeysPayload());
    flashSaveStatus("✓ Saved and encrypted");
  } catch (err) {
    flashSaveStatus(`✕ ${err.message}`);
  } finally {
    btnSaveSettings.disabled = false;
  }
});

document.querySelectorAll("[data-remove]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const provider = btn.dataset.remove;
    try {
      await putKeys({ [provider]: "" });
      flashSaveStatus("✓ Key removed");
    } catch (err) {
      flashSaveStatus(`✕ ${err.message}`);
    }
  });
});

async function loadCurrentUser() {
  try {
    const state = await (await fetch("/api/auth/state")).json();
    if (!state.authenticated) { window.location.replace("/login"); return; }
    const name = state.username || "User";
    const initials = name.split(/[\s._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "U";
    document.querySelectorAll("[data-user-name]").forEach((el) => { el.textContent = name; });
    document.querySelectorAll("[data-user-initials]").forEach((el) => { el.textContent = initials; });
  } catch (err) {
    console.warn("Could not load user", err);
  }
}

document.getElementById("btn-sign-out")?.addEventListener("click", async () => {
  await fetch("/api/auth/logout", { method: "POST" });
  window.location.replace("/login");
});

btnMcpRestartWin.addEventListener("click", async () => {
  btnMcpRestartWin.disabled = true;
  btnMcpRestartWin.textContent = "Restarting...";
  try {
    await fetch("/api/mcp/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "restart" })
    });
    setTimeout(refreshSystemStats, 1000);
  } finally {
    btnMcpRestartWin.disabled = false;
    btnMcpRestartWin.textContent = "Restart";
  }
});

btnMcpToggleWin.addEventListener("click", async () => {
  const action = btnMcpToggleWin.textContent.trim().toLowerCase() === "start" ? "start" : "stop";
  await fetch("/api/mcp/action", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action: action })
  });
  setTimeout(refreshSystemStats, 800);
});

// Desktop AI clients connecting over HTTP must send this token
// ("Authorization: Bearer <token>"). A new one is made each time it starts.
btnMcpCopyToken.addEventListener("click", async () => {
  try {
    const res = await fetch("/api/mcp/token");
    if (!res.ok) throw new Error("Start the MCP server first");
    const { token } = await res.json();
    await navigator.clipboard.writeText(token);
    btnMcpCopyToken.textContent = "Copied";
  } catch (err) {
    btnMcpCopyToken.textContent = "Couldn't copy";
    console.warn(err);
  }
  setTimeout(() => { btnMcpCopyToken.textContent = "Copy token"; }, 2000);
});
