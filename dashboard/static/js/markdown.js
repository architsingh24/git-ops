// Safe Markdown rendering and HTML escaping
// Part of the chat page; files load in order from index.html and share
// top-level names (see dashboard/README.md).

// =========================================================================
// SAFE MARKDOWN RENDERING
// =========================================================================
function renderMarkdownSafe(md) {
  if (!md) return "";
  let html = escapeHtml(md).replace(/\r\n/g, "\n");

  // Code is set aside first so nothing below (bold, lists, ...) touches it.
  const code = [];
  const keep = (h) => `\u0000${code.push(h) - 1}\u0000`;
  html = html.replace(/```([a-zA-Z0-9_\-\.]*)\n([\s\S]*?)```/g, (_, lang, body) =>
    keep(`<pre><code class="language-${lang}">${body.trim()}</code></pre>`));
  html = html.replace(/`([^`\n]+)`/g, (_, body) => keep(`<code>${body}</code>`));

  // Headers
  html = html.replace(/^#### (.*$)/gim, '<h4>$1</h4>');
  html = html.replace(/^### (.*$)/gim, '<h3>$1</h3>');
  html = html.replace(/^## (.*$)/gim, '<h2>$1</h2>');
  html = html.replace(/^# (.*$)/gim, '<h1>$1</h1>');

  // Horizontal rules (---, ***, ___)
  html = html.replace(/^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$/gm, '<hr>');

  // Bullets ("- ", "* " or "+ ") become list items before any * is read as
  // italics, so "*   *Description:* text" keeps its italics.
  html = html.replace(/^[ \t]*[-*+][ \t]+(.*$)/gm, '<li>$1</li>');

  // Bold & italics, never across lines
  html = html.replace(/\*\*\*(?=\S)([^*\n]+?)\*\*\*/g, '<strong><em>$1</em></strong>');
  html = html.replace(/\*\*(?=\S)([^*\n]+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/(^|[^\w*])\*(?=\S)([^*\n]*?\S)\*(?![\w*])/gm, '$1<em>$2</em>');

  // Links
  // Only http(s) links become clickable; anything else stays plain text.
  html = html.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, text, url) =>
    /^https?:\/\//i.test(url)
      ? `<a href="${url}" target="_blank" rel="noopener noreferrer" style="color: var(--color-cipher); text-decoration: underline;">${text}</a>`
      : text);

  // Tables
  html = html.replace(/((?:\|[^\n]+\|\r?\n)+)/g, (tableMatch) => {
    const lines = tableMatch.trim().split("\n");
    if (lines.length < 2) return tableMatch;
    let tHtml = "<table>";
    let isH = true;
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (line.includes("---")) {
        isH = false;
        continue;
      }
      const cells = line.split("|").filter((_, idx, arr) => idx > 0 && idx < arr.length - 1);
      tHtml += "<tr>";
      for (const c of cells) {
        const tag = isH ? "th" : "td";
        tHtml += `<${tag}>${c.trim()}</${tag}>`;
      }
      tHtml += "</tr>";
    }
    tHtml += "</table>";
    return tHtml;
  });

  // Blockquotes (e.g. repo descriptions: > description)
  html = html.replace(/^\s*(&gt;|>)\s*(.*$)/gim, '<blockquote style="border-left: 2px solid var(--border-hover); padding-left: 10px; margin: 4px 0 8px; color: var(--text-secondary); font-size: 13px;">$2</blockquote>');

  // Ordered Lists (e.g. 1. Item)
  html = html.replace(/^[ \t]*(\d+)\.[ \t]+(.*$)/gim, '<div style="margin: 6px 0 4px;"><span style="color: var(--color-cipher); font-weight: 600; font-family: var(--font-mono);">$1.</span> $2</div>');

  // Unordered lists
  // Each run of consecutive items becomes its own list.
  html = html.replace(/(?:^<li>.*<\/li>$\n?)+/gm, run => `<ul style="margin: 6px 0 6px 20px;">${run.replace(/\n/g, "")}</ul>\n`);

  // Paragraphs
  const paragraphs = html.split(/\n\n+/).map(p => p.trim()).filter(Boolean);
  const restore = (h) => h.replace(/\u0000(\d+)\u0000/g, (_, i) => code[+i]);
  return restore(paragraphs.map(p => {
    if (/^\u0000\d+\u0000$/.test(p) && code[+p.slice(1, -1)].startsWith('<pre')) return p;
    if (p.startsWith('<pre') || p.startsWith('<table') || p.startsWith('<h') || p.startsWith('<ul') || p.startsWith('<blockquote') || p.startsWith('<div')) {
      return p;
    }
    return `<p style="margin-bottom: 8px;">${p.replace(/\n/g, '<br>')}</p>`;
  }).join(""));
}

function escapeHtml(str) {
  if (!str) return "";
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}
