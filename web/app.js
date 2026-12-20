// PoW 新币监控雷达 Frontend Controller

const state = {
  data: null,
  activeTab: "overview",
  sortKey: "smart",
  sortDir: "asc",
  lastSeenAlertId: 0,
};

const SOURCE_LABELS = {
  rplant: "RPlant 矿池",
  zpool: "Zpool 矿池",
  whattomine: "WhatToMine",
  bitcointalk: "Bitcointalk ANN",
  github: "GitHub 新仓",
};

function esc(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// Only allow http(s) links coming from external data sources (blocks javascript:, data:, etc.)
function safeUrl(url) {
  if (!url) return "#";
  const u = String(url).trim();
  return /^https?:\/\//i.test(u) ? esc(u) : "#";
}

function fmtNum(val, digits = 0) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "-";
  return Number(val).toLocaleString("en-US", { maximumFractionDigits: digits });
}

function fmtHashrate(h) {
  if (h === null || h === undefined || h === 0) return "-";
  const units = ["H/s", "KH/s", "MH/s", "GH/s", "TH/s", "PH/s", "EH/s"];
  let v = Number(h);
  let i = 0;
  while (v >= 1000 && i < units.length - 1) {
    v /= 1000;
    i++;
  }
  return `${v.toFixed(v >= 100 ? 1 : 2)} ${units[i]}`;
}

function fmtTime(ts) {
  if (!ts) return "-";
  const d = new Date(ts * 1000);
  return d.toLocaleString("zh-CN", { hour12: false });
}

function hwBadge(hw) {
  const cls =
    hw === "CPU" ? "tag-cpu" : hw === "GPU" ? "tag-gpu" : hw === "ASIC" ? "tag-asic" : "tag-other";
  return `<span class="tag ${cls}">${esc(hw || "Other")}</span>`;
}

function playAlertChime() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(660, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(990, ctx.currentTime + 0.14);
    gain.gain.setValueAtTime(0.12, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.32);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.35);
  } catch {
    // Ignore audio context autoplay blocks
  }
}

function showToast(title, body = "") {
  const stack = document.getElementById("toastStack");
  const el = document.createElement("div");
  el.className = "toast";
  el.innerHTML = `<strong>${esc(title)}</strong>${body ? `<div class="muted" style="margin-top:3px;font-size:12px;">${esc(body)}</div>` : ""}`;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 5500);
}

function notifyDesktop(title, body) {
  if (!("Notification" in window)) return;
  if (Notification.permission === "granted") {
    new Notification(title, { body });
  }
}

function getFilters() {
  return {
    q: document.getElementById("searchInput").value.trim().toLowerCase(),
    hw: document.getElementById("hwFilter").value,
    source: document.getElementById("sourceFilter").value,
    earlyOnly: document.getElementById("chkEarlyOnly").checked,
    newOnly: document.getElementById("chkNewOnly").checked,
    powOnly: document.getElementById("chkPowOnly").checked,
  };
}

function filterPoolCoins(list) {
  const f = getFilters();
  const filtered = list.filter((c) => {
    if (f.hw !== "ALL" && c.hw_type !== f.hw) return false;
    if (f.source !== "ALL" && c.source !== f.source) return false;
    if (f.earlyOnly && !c.is_early) return false;
    if (f.newOnly && !c.is_new) return false;
    if (f.q) {
      const hay = `${c.symbol} ${c.name} ${c.algo} ${c.source}`.toLowerCase();
      if (!hay.includes(f.q)) return false;
    }
    return true;
  });

  if (state.sortKey !== "smart") {
    const k = state.sortKey;
    const dir = state.sortDir === "asc" ? 1 : -1;
    filtered.sort((a, b) => {
      const va = a[k];
      const vb = b[k];
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      if (typeof va === "string") return va.localeCompare(vb) * dir;
      return (va - vb) * dir;
    });
  }
  return filtered;
}

function renderLinks(links) {
  if (!links) return "-";
  const out = [];
  if (links.pool) out.push(`<a class="ext-link" href="${safeUrl(links.pool)}" target="_blank" rel="noopener noreferrer">矿池</a>`);
  if (links.bitcointalk) out.push(`<a class="ext-link" href="${safeUrl(links.bitcointalk)}" target="_blank" rel="noopener noreferrer">BTT</a>`);
  if (links.source) out.push(`<a class="ext-link" href="${safeUrl(links.source)}" target="_blank" rel="noopener noreferrer">源码</a>`);
  if (links.site) out.push(`<a class="ext-link" href="${safeUrl(links.site)}" target="_blank" rel="noopener noreferrer">官网</a>`);
  if (links.explorer) out.push(`<a class="ext-link" href="${safeUrl(links.explorer)}" target="_blank" rel="noopener noreferrer">浏览器</a>`);
  return out.length ? out.join("") : "-";
}

function renderPoolTable(coins, compact = false) {
  if (!coins.length) {
    return `<div class="empty-state">当前筛选条件下暂无匹配的 PoW 矿池币种</div>`;
  }
  const rows = coins
    .map((c) => {
      const tags = [];
      if (c.is_new) tags.push(`<span class="tag tag-new">NEW</span>`);
      if (c.is_early) tags.push(`<span class="tag tag-early">🔥头矿</span>`);
      if (c.matched_keywords && c.matched_keywords.length) {
        tags.push(`<span class="tag tag-watch">⭐${esc(c.matched_keywords[0])}</span>`);
      }
      return `
        <tr>
          <td><span class="tag tag-src">${esc(c.source)}</span></td>
          <td class="mono"><strong>${esc(c.symbol)}</strong> ${tags.join("")}</td>
          ${compact ? "" : `<td>${esc(c.name)}</td>`}
          <td class="mono">${esc(c.algo)}</td>
          <td>${hwBadge(c.hw_type)}</td>
          <td class="mono">${c.height !== null ? fmtNum(c.height) : "-"}</td>
          ${compact ? "" : `<td class="mono">${c.workers !== null ? fmtNum(c.workers) : "-"}</td>`}
          ${compact ? "" : `<td class="mono">${fmtHashrate(c.hashrate)}</td>`}
          ${compact ? "" : `<td class="mono">${fmtHashrate(c.network_hashrate)}</td>`}
          ${compact ? "" : `<td class="mono">${c.blocks_24h !== null ? fmtNum(c.blocks_24h) : "-"}</td>`}
          <td>${renderLinks(c.links)}</td>
        </tr>
      `;
    })
    .join("");

  return `
    <table>
      <thead>
        <tr>
          <th data-sort="source">来源</th>
          <th data-sort="symbol">代码 / 状态</th>
          ${compact ? "" : `<th data-sort="name">名称</th>`}
          <th data-sort="algo">算法</th>
          <th data-sort="hw_type">硬件</th>
          <th data-sort="height">区块高度 ↕</th>
          ${compact ? "" : `<th data-sort="workers">矿工数 ↕</th>`}
          ${compact ? "" : `<th data-sort="hashrate">池算力 ↕</th>`}
          ${compact ? "" : `<th data-sort="network_hashrate">全网算力 ↕</th>`}
          ${compact ? "" : `<th data-sort="blocks_24h">24h出块 ↕</th>`}
          <th>快捷入口</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function renderAnnCards(posts) {
  if (!posts.length) return `<div class="empty-state">暂无 Bitcointalk 新帖</div>`;
  return posts
    .map((p) => {
      const tags = [];
      if (p.is_new) tags.push(`<span class="tag tag-new">NEW</span>`);
      if (p.is_pow) tags.push(`<span class="tag tag-early">PoW</span>`);
      if (p.ticker) tags.push(`<span class="tag tag-src">${esc(p.ticker)}</span>`);
      return `
        <div class="feed-item">
          <a class="feed-item-title" href="${safeUrl(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a>
          <div class="feed-item-meta">
            ${tags.join("")}
            ${hwBadge(p.hw_type)}
            <span>作者: ${esc(p.author || "-")}</span>
            <span>回复 ${p.replies} / 浏览 ${p.views}</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderGhCards(repos) {
  if (!repos.length) return `<div class="empty-state">暂无 GitHub PoW 新仓库</div>`;
  return repos
    .map((g) => {
      const created = (g.created_at_iso || "").slice(0, 10);
      return `
        <div class="feed-item">
          <a class="feed-item-title" href="${safeUrl(g.url)}" target="_blank" rel="noopener noreferrer">
            ${g.is_new ? '<span class="tag tag-new">NEW</span>' : ""}${esc(g.full_name)}
          </a>
          <div class="muted" style="font-size:12px;margin-bottom:5px;">${esc(g.description || "暂无项目描述")}</div>
          <div class="feed-item-meta">
            ${hwBadge(g.hw_type)}
            <span>${esc(g.language || "未知语言")}</span>
            <span>★ ${g.stars}</span>
            <span>创建于 ${esc(created)}</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderAnnTable(posts) {
  const f = getFilters();
  const filtered = posts.filter((p) => {
    if (f.powOnly && !p.is_pow) return false;
    if (f.hw !== "ALL" && p.hw_type !== f.hw) return false;
    if (f.newOnly && !p.is_new) return false;
    if (f.q) {
      const hay = `${p.title} ${p.ticker} ${p.author}`.toLowerCase();
      if (!hay.includes(f.q)) return false;
    }
    return true;
  });

  if (!filtered.length) return `<div class="empty-state">暂无匹配的 Bitcointalk 创世帖</div>`;
  const rows = filtered
    .map((p) => `
      <tr>
        <td class="mono">${p.ticker ? `<span class="tag tag-src">${esc(p.ticker)}</span>` : "-"}</td>
        <td class="wrap-cell">
          ${p.is_new ? '<span class="tag tag-new">NEW</span>' : ""}
          ${p.is_pow ? '<span class="tag tag-early">PoW</span>' : ""}
          <a class="ext-link" href="${safeUrl(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a>
        </td>
        <td>${hwBadge(p.hw_type)}</td>
        <td>${esc(p.author || "-")}</td>
        <td class="mono">${p.replies} / ${p.views}</td>
        <td class="muted">${esc(p.last_post_text || "-")}</td>
      </tr>
    `)
    .join("");

  return `
    <table>
      <thead>
        <tr>
          <th>代号</th>
          <th>帖子标题 (Bitcointalk Board 159)</th>
          <th>硬件</th>
          <th>发帖人</th>
          <th>回复/浏览</th>
          <th>最后回复</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function renderGhTable(repos) {
  const f = getFilters();
  const filtered = repos.filter((g) => {
    if (f.hw !== "ALL" && g.hw_type !== f.hw) return false;
    if (f.newOnly && !g.is_new) return false;
    if (f.q) {
      const hay = `${g.full_name} ${g.description} ${g.language}`.toLowerCase();
      if (!hay.includes(f.q)) return false;
    }
    return true;
  });

  document.getElementById("ghCountText").textContent = `${filtered.length} 个仓库`;
  if (!filtered.length) return `<div class="empty-state">暂无匹配的 GitHub PoW 仓库</div>`;

  const rows = filtered
    .map((g) => `
      <tr>
        <td>
          ${g.is_new ? '<span class="tag tag-new">NEW</span>' : ""}
          <a class="ext-link" href="${safeUrl(g.url)}" target="_blank" rel="noopener noreferrer">${esc(g.full_name)}</a>
        </td>
        <td class="wrap-cell muted">${esc(g.description || "-")}</td>
        <td>${hwBadge(g.hw_type)}</td>
        <td class="mono">${esc(g.language || "-")}</td>
        <td class="mono">★ ${g.stars}</td>
        <td class="mono">${esc((g.created_at_iso || "").replace("T", " ").slice(0, 16))}</td>
      </tr>
    `)
    .join("");

  return `
    <table>
      <thead>
        <tr>
          <th>仓库名称</th>
          <th>简介</th>
          <th>硬件</th>
          <th>语言</th>
          <th>Stars</th>
          <th>创建时间 (UTC)</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function renderAlerts(alerts) {
  if (!alerts.length) {
    return `<div class="empty-state">暂无新币告警记录。首轮抓取仅建立基线，后续轮次发现新上池币种、PoW 创世帖或新建仓库时将自动在此记录并提醒。</div>`;
  }
  return alerts
    .map((a) => `
      <div class="alert-row ${a.acknowledged ? "" : "unread"}">
        <div>
          <div>
            ${a.is_watchlist_hit ? '<span class="tag tag-watch">⭐关注词命中</span>' : ""}
            ${hwBadge(a.hw_type)}
            <strong>${esc(a.title)}</strong>
          </div>
          <div class="muted" style="font-size:12px;margin-top:3px;">
            ${esc(a.detail)} · <span class="mono">${fmtTime(a.created_at)}</span>
          </div>
        </div>
        ${a.url ? `<a class="btn btn-secondary btn-sm" href="${safeUrl(a.url)}" target="_blank" rel="noopener noreferrer">查看详情</a>` : ""}
      </div>
    `)
    .join("");
}

function renderAll() {
  const d = state.data;
  if (!d) return;

  // KPIs
  document.getElementById("kpiNew").textContent = fmtNum(d.summary.new_discoveries_24h);
  document.getElementById("kpiEarly").textContent = fmtNum(d.summary.early_coins_count);
  document.getElementById("kpiEarlySub").textContent = `区块高度 ≤ ${fmtNum(d.settings.early_height_threshold)}`;
  document.getElementById("kpiPool").textContent = fmtNum(d.summary.total_pool_coins);
  document.getElementById("kpiAnn").textContent = fmtNum(d.summary.pow_ann_posts);
  document.getElementById("kpiAnnSub").textContent = `共抓取 ${fmtNum(d.summary.total_ann_posts)} 条新帖`;
  document.getElementById("kpiGh").textContent = fmtNum(d.summary.total_github_repos);

  // Alert badge
  const badge = document.getElementById("alertBadge");
  if (d.summary.unacked_alerts > 0) {
    badge.textContent = d.summary.unacked_alerts;
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }

  // Sound button visual
  const soundBtn = document.getElementById("btnSound");
  const soundOn = d.settings.sound_enabled === "1";
  soundBtn.textContent = soundOn ? "🔔" : "🔕";
  soundBtn.classList.toggle("muted-off", !soundOn);

  // Source status pills
  const strip = document.getElementById("sourceStrip");
  strip.innerHTML = Object.entries(SOURCE_LABELS)
    .map(([key, label]) => {
      const s = d.sources[key];
      if (!s) {
        return `<div class="source-pill"><span class="dot"></span><span class="src-name">${label}</span><span class="src-meta">等待扫描</span></div>`;
      }
      const dotCls = s.ok ? "dot" : "dot err";
      const countVal = s.item_count !== undefined ? s.item_count : (s.count || 0);
      const meta = s.ok ? `${countVal} 条 · ${s.duration_ms}ms` : `失败: ${s.error_msg}`;
      return `<div class="source-pill" title="${esc(s.error_msg || '')}"><span class="${dotCls}"></span><span class="src-name">${label}</span><span class="src-meta">${esc(meta)}</span></div>`;
    })
    .join("");

  // Filtered views
  const filteredPool = filterPoolCoins(d.pool_coins);
  document.getElementById("poolCountText").textContent = `${filteredPool.length} / ${d.pool_coins.length} 个币种`;
  document.getElementById("overviewPoolTable").innerHTML = renderPoolTable(filteredPool.slice(0, 18), true);
  document.getElementById("fullPoolTable").innerHTML = renderPoolTable(filteredPool, false);

  const powAnns = d.ann_posts.filter((p) => p.is_pow).slice(0, 8);
  document.getElementById("overviewAnnList").innerHTML = renderAnnCards(
    powAnns.length ? powAnns : d.ann_posts.slice(0, 8)
  );
  document.getElementById("overviewGhList").innerHTML = renderGhCards(d.github_repos.slice(0, 6));

  document.getElementById("fullAnnTable").innerHTML = renderAnnTable(d.ann_posts);
  document.getElementById("fullGhTable").innerHTML = renderGhTable(d.github_repos);
  document.getElementById("alertsList").innerHTML = renderAlerts(d.alerts);

  // Bind sort headers
  document.querySelectorAll("th[data-sort]").forEach((th) => {
    th.onclick = () => {
      const k = th.dataset.sort;
      if (state.sortKey === k) {
        state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      } else {
        state.sortKey = k;
        state.sortDir = "asc";
      }
      renderAll();
    };
  });
}

function handleNewAlerts(alerts, settings) {
  if (!alerts || !alerts.length) return;
  const maxId = alerts[0].id;
  if (state.lastSeenAlertId === 0) {
    state.lastSeenAlertId = maxId;
    return;
  }
  const fresh = alerts.filter((a) => a.id > state.lastSeenAlertId);
  if (!fresh.length) return;
  state.lastSeenAlertId = maxId;

  if (settings.sound_enabled === "1") {
    playAlertChime();
  }
  fresh.slice(0, 3).forEach((a) => {
    showToast(a.title, a.detail);
    if (settings.desktop_notify_enabled === "1") {
      notifyDesktop(a.title, a.detail);
    }
  });
}

function updatePollPill() {
  if (!state.data || !state.data.poll) return;
  const p = state.data.poll;
  const dot = document.getElementById("pollDot");
  const txt = document.getElementById("pollText");

  if (p.is_refreshing) {
    dot.className = "dot busy";
    txt.textContent = "正在扫描数据源...";
    return;
  }
  dot.className = "dot";
  if (p.next_refresh_at && p.next_refresh_at > 0) {
    const rem = Math.max(0, p.next_refresh_at - Math.floor(Date.now() / 1000));
    txt.textContent = `运行中 · ${rem}s 后自动扫描`;
  } else {
    txt.textContent = "手动模式";
  }
}

async function fetchDashboard() {
  try {
    const resp = await fetch("/api/dashboard");
    const data = await resp.json();
    state.data = data;
    handleNewAlerts(data.alerts, data.settings);
    renderAll();
    updatePollPill();
  } catch (err) {
    console.error("Dashboard fetch failed", err);
  }
}

async function triggerManualRefresh() {
  const btn = document.getElementById("btnRefresh");
  const spin = document.getElementById("refreshSpinner");
  btn.disabled = true;
  spin.classList.remove("hidden");
  document.getElementById("pollDot").className = "dot busy";
  document.getElementById("pollText").textContent = "正在扫描所有数据源...";

  try {
    const resp = await fetch("/api/refresh", { method: "POST" });
    const data = await resp.json();
    state.data = data;
    handleNewAlerts(data.alerts, data.settings);
    renderAll();
    showToast("扫描完成", "已获取各数据源最新 PoW 币种与公告");
  } catch (err) {
    showToast("扫描失败", String(err));
  } finally {
    btn.disabled = false;
    spin.classList.add("hidden");
    updatePollPill();
  }
}

function switchTab(tabId) {
  state.activeTab = tabId;
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tabId));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabId}`));
}

function openSettingsModal() {
  if (!state.data) return;
  const s = state.data.settings;
  document.getElementById("setInterval").value = s.refresh_interval_sec || "120";
  document.getElementById("setEarlyHeight").value = s.early_height_threshold || "50000";
  document.getElementById("setKeywords").value = s.watch_keywords || "";
  document.getElementById("setSound").checked = s.sound_enabled === "1";
  document.getElementById("setDesktopNotify").checked = s.desktop_notify_enabled === "1";

  const enabled = new Set((s.sources_enabled || "").split(",").map((x) => x.trim()));
  document.querySelectorAll("#setSources input[type=checkbox]").forEach((cb) => {
    cb.checked = enabled.has(cb.value);
  });

  document.getElementById("settingsModal").classList.remove("hidden");
}

function closeSettingsModal() {
  document.getElementById("settingsModal").classList.add("hidden");
}

async function saveSettings(e) {
  e.preventDefault();
  const sources = Array.from(document.querySelectorAll("#setSources input:checked")).map((c) => c.value);
  const desktopOn = document.getElementById("setDesktopNotify").checked;
  if (desktopOn && "Notification" in window && Notification.permission === "default") {
    await Notification.requestPermission();
  }
  const payload = {
    refresh_interval_sec: document.getElementById("setInterval").value,
    early_height_threshold: document.getElementById("setEarlyHeight").value,
    watch_keywords: document.getElementById("setKeywords").value,
    sources_enabled: sources.join(","),
    sound_enabled: document.getElementById("setSound").checked ? "1" : "0",
    desktop_notify_enabled: desktopOn ? "1" : "0",
  };
  await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  closeSettingsModal();
  showToast("设置已保存");
  await fetchDashboard();
}

// Event Bindings
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});
document.querySelectorAll("[data-goto]").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.goto));
});

["searchInput", "hwFilter", "sourceFilter", "chkEarlyOnly", "chkNewOnly", "chkPowOnly"].forEach((id) => {
  document.getElementById(id).addEventListener("input", renderAll);
  document.getElementById(id).addEventListener("change", renderAll);
});

document.getElementById("btnRefresh").addEventListener("click", triggerManualRefresh);
document.getElementById("btnSound").addEventListener("click", async () => {
  if (!state.data) return;
  const next = state.data.settings.sound_enabled === "1" ? "0" : "1";
  await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sound_enabled: next }),
  });
  if (next === "1") playAlertChime();
  fetchDashboard();
});

document.getElementById("btnSettings").addEventListener("click", openSettingsModal);
document.getElementById("btnCloseModal").addEventListener("click", closeSettingsModal);
document.getElementById("btnCancelSettings").addEventListener("click", closeSettingsModal);
document.getElementById("settingsForm").addEventListener("submit", saveSettings);

document.getElementById("btnAckAlerts").addEventListener("click", async () => {
  await fetch("/api/alerts/ack", { method: "POST" });
  fetchDashboard();
});
document.getElementById("btnClearAlerts").addEventListener("click", async () => {
  await fetch("/api/alerts/clear", { method: "POST" });
  fetchDashboard();
});

// Boot
fetchDashboard();
setInterval(fetchDashboard, 10000);
setInterval(updatePollPill, 1000);
