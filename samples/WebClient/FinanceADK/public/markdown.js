// markdown.js — small, dependency-free, XSS-safe Markdown renderer.
// Everything is HTML-escaped first; only a fixed set of constructs is
// turned back into markup (headings, lists, tables, code, emphasis, links,
// blockquotes, rules). Links are restricted to http(s).

const esc = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const emphasis = (s) => s
  .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
  .replace(/__([^_]+)__/g, "<strong>$1</strong>")
  .replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?!\w)/g, "$1<em>$2</em>")
  .replace(/(^|[^_\w])_([^_\s][^_]*?)_(?!\w)/g, "$1<em>$2</em>")
  .replace(/~~([^~]+)~~/g, "<del>$1</del>");

function inline(text) {
  // Code spans and links are swapped out for placeholders BEFORE the emphasis
  // rules run, so those rules never touch generated markup (e.g. the "_" in
  // target="_blank" or a "**" inside a URL). Link text still gets emphasis.
  const codes = [], links = [];
  // Strip the placeholder control characters from the input so it can't forge one.
  let s = esc(text.replace(/[\u0000\u0001]/g, "")).replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`);
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, u) => `\u0001${links.push([t, u]) - 1}\u0001`);
  s = emphasis(s).replace(/\u0001(\d+)\u0001/g, (_, i) => {
    const [t, u] = links[+i];
    return `<a href="${u}" target="_blank" rel="noopener noreferrer">${emphasis(t)}</a>`;
  });
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[+i]}</code>`);
}

const NUMERIC = /^[-+−]?[$£€]?\(?[-+]?\d[\d,]*(\.\d+)?\)?\s*(%|x|bp|p|GBp)?$|^—$|^-$|^n\/a$/i;

function splitRow(line) {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
}

function table(lines) {
  const head = splitRow(lines[0]);
  const aligns = splitRow(lines[1]).map((c) => (c.endsWith(":") ? (c.startsWith(":") ? "center" : "right") : ""));
  const rows = lines.slice(2).map(splitRow);
  const numericCol = head.map((_, i) => rows.length > 0 && rows.every((r) => !r[i] || NUMERIC.test(r[i].replace(/\*/g, ""))));
  // Columns of sentences (e.g. a "Why" column) wrap; short values and numbers stay on one line.
  const proseCol = head.map((_, i) => !numericCol[i] && rows.some((r) => (r[i] || "").length > 40));
  const cell = (tag, c, i) => {
    const cls = numericCol[i] ? ' class="num"' : proseCol[i] ? ' class="wrap"' : "";
    const st = aligns[i] ? ` style="text-align:${aligns[i]}"` : "";
    return `<${tag}${cls}${st}>${inline(c || "")}</${tag}>`;
  };
  return `<div class="table-wrap"><table><thead><tr>${head.map((c, i) => cell("th", c, i)).join("")}</tr></thead><tbody>${rows
    .map((r) => `<tr>${head.map((_, i) => cell("td", r[i], i)).join("")}</tr>`)
    .join("")}</tbody></table></div>`;
}

export function renderMarkdown(src) {
  const lines = String(src || "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let i = 0;
  // Header divider: cells of dashes with optional alignment colons. One dash per cell is enough
  // (GFM allows "|-|", and models write it); a pipe or 2+ dashes keeps a lone "-" from counting.
  const isTableSep = (l) => /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(l || "")
    && (l.includes("|") || /-{2,}/.test(l));

  while (i < lines.length) {
    const line = lines[i];

    if (/^\s*```/.test(line)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`);
      continue;
    }
    if (/^\s*$/.test(line)) { i++; continue; }

    let m;
    if ((m = line.match(/^(#{1,6})\s+(.*)$/))) {
      const lvl = Math.min(m[1].length + 1, 4); // keep headings modest inside chat bubbles
      out.push(`<h${lvl}>${inline(m[2])}</h${lvl}>`);
      i++;
      continue;
    }
    if (/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(line)) { out.push("<hr>"); i++; continue; }

    if (line.includes("|") && isTableSep(lines[i + 1])) {
      const buf = [line, lines[i + 1]];
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) buf.push(lines[i++]);
      out.push(table(buf));
      continue;
    }

    if (/^\s*>/.test(line)) {
      const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push(`<blockquote>${renderMarkdown(buf.join("\n"))}</blockquote>`);
      continue;
    }

    if ((m = line.match(/^(\s*)([-*+]|\d+[.)])\s+/))) {
      const ordered = /\d/.test(m[2]);
      const items = [];
      while (i < lines.length) {
        const l = lines[i];
        const im = l.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
        if (im && im[1].length <= 1) { items.push(im[3]); i++; }
        else if (im || (/^\s{2,}\S/.test(l) && items.length)) {
          // nested / continuation line: keep as sub-text of the last item
          items[items.length - 1] += "\n" + l.trim();
          i++;
        } else break;
      }
      const tag = ordered ? "ol" : "ul";
      out.push(`<${tag}>${items
        .map((it) => {
          const [first, ...rest] = it.split("\n");
          const sub = rest.length
            ? `<ul>${rest.map((r) => `<li>${inline(r.replace(/^([-*+]|\d+[.)])\s+/, ""))}</li>`).join("")}</ul>`
            : "";
          return `<li>${inline(first)}${sub}</li>`;
        })
        .join("")}</${tag}>`);
      continue;
    }

    const buf = [line];
    i++;
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|\s*```|\s*>|\s*([-*+]|\d+[.)])\s+)/.test(lines[i]) &&
      !(lines[i].includes("|") && isTableSep(lines[i + 1]))) buf.push(lines[i++]);
    out.push(`<p>${buf.map(inline).join("<br>")}</p>`);
  }
  return out.join("\n");
}
