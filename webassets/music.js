const state = {
  tracks: [],
  artists: [],
  albums: [],
  summary: null,
  ffm: null,
  musicDlRunning: false,
  currentView: "all",
  statusFilter: "all",
  artistFilter: "",
  albumFilter: "",
  searchQuery: "",
  sortBy: "created_desc",
  timelineGrain: "day",
  rankingMode: "saved",
  // Player state
  playlist: [],
  currentIndex: -1,
  currentTrackId: null,
  currentVersion: "src", // "src" | "dst"
  playMode: "repeat", // "repeat" | "repeat-one" | "shuffle"
  // Upload
  selectedFiles: [],
  // Polling timer
  ffmPollTimer: null,
};

const audioEl = document.getElementById("audioElement");

// ==================== 工具函数 ====================

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val.toFixed(idx === 0 ? 0 : 2)} ${units[idx]}`;
}

function formatDuration(sec) {
  if (!sec || !isFinite(sec) || sec <= 0) return "--:--";
  const total = Math.floor(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

function formatDate(ts) {
  if (!ts) return "-";
  const d = new Date(ts * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatDateKey(ts, grain) {
  if (!ts) return "未知日期";
  const d = new Date(ts * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  if (grain === "month") return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function coverUrl(folder, filename) {
  return `/music/cover/${encodeURIComponent(folder)}/${encodeURIComponent(filename)}`;
}

function streamUrl(folder, filename) {
  return `/music/stream/${encodeURIComponent(folder)}/${encodeURIComponent(filename)}`;
}

function downloadUrl(folder, filename) {
  return `/music/download/${encodeURIComponent(folder)}/${encodeURIComponent(filename)}`;
}

function showToast(msg, type = "ok") {
  const container = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    setTimeout(() => el.remove(), 220);
  }, 3200);
}

// ==================== 数据加载 ====================

async function loadLibrary(forceRefresh = false) {
  try {
    const url = forceRefresh ? "/music/list?refresh=1" : "/music/list";
    const resp = await fetch(url);
    const data = await resp.json();
    if (data.status !== "ok") {
      throw new Error(data.message || "加载音乐库失败");
    }

    state.tracks = data.tracks || [];
    state.artists = data.artists || [];
    state.albums = data.albums || [];
    state.summary = data.summary || {};
    state.ffm = data.ffm || {};

    renderHeaderAndKpi();
    populateFilterSelects();
    renderCurrentView();
    updateFfmStatusUI(state.ffm);

    if (forceRefresh) {
      showToast(`已重新扫描 ${state.tracks.length} 首曲目`);
    }
  } catch (err) {
    showToast(`加载失败: ${err.message}`, "err");
    document.getElementById("trackListContainer").innerHTML =
      `<div class="empty-state">加载音乐库失败：${escapeHtml(err.message)}</div>`;
  }
}

async function fetchMusicDlStatus() {
  try {
    const resp = await fetch("/music/dl/status");
    if (!resp.ok) return;
    const data = await resp.json();
    state.musicDlRunning = !!data.running;
    const pill = document.getElementById("musicDlStatusPill");
    const btn = document.getElementById("btnMusicDlToggle");
    if (state.musicDlRunning) {
      pill.textContent = `MusicDL: 运行中 (:${data.port})`;
      pill.className = "status-pill online";
      btn.textContent = "⏹️ 停止 MusicDL";
      btn.className = "btn btn-danger btn-sm";
    } else {
      pill.textContent = "MusicDL: 未运行";
      pill.className = "status-pill";
      btn.textContent = "🎵 启动 MusicDL";
      btn.className = "btn btn-success btn-sm";
    }
  } catch {
    // musicdl_bp 未启用时静默忽略
  }
}

async function toggleMusicDL() {
  const endpoint = state.musicDlRunning ? "/music/stop" : "/music/start";
  try {
    const resp = await fetch(endpoint, { method: "POST" });
    const data = await resp.json();
    showToast(data.message || "操作已发送", data.status === "ok" ? "ok" : "err");
    setTimeout(fetchMusicDlStatus, 1200);
  } catch (err) {
    showToast(`操作失败: ${err.message}`, "err");
  }
}

function updateFfmStatusUI(ffm) {
  const pill = document.getElementById("ffmStatusPill");
  const btn = document.getElementById("btnBatchFfm");
  if (!ffm) return;

  if (ffm.running) {
    pill.textContent = "FFMPEG: 压缩中...";
    pill.className = "status-pill running";
    btn.disabled = true;
    startFfmPolling();
  } else {
    pill.textContent = ffm.last_status === "error" ? "FFMPEG: 上次失败" : "FFMPEG: 空闲";
    pill.className = ffm.last_status === "ok" ? "status-pill online" : "status-pill";
    btn.disabled = false;
  }
}

function startFfmPolling() {
  if (state.ffmPollTimer) return;
  state.ffmPollTimer = setInterval(async () => {
    try {
      const resp = await fetch("/music/ffm/status");
      const data = await resp.json();
      if (data.status === "ok" && data.ffm) {
        updateFfmStatusUI(data.ffm);
        if (!data.ffm.running) {
          clearInterval(state.ffmPollTimer);
          state.ffmPollTimer = null;
          showToast(data.ffm.last_message || "FFMPEG 处理结束", data.ffm.last_status === "error" ? "err" : "ok");
          loadLibrary(false);
        }
      }
    } catch {
      clearInterval(state.ffmPollTimer);
      state.ffmPollTimer = null;
    }
  }, 2000);
}

async function runBatchFfm() {
  try {
    const resp = await fetch("/music/ffm", { method: "POST" });
    const data = await resp.json();
    showToast(data.message || "已触发批量压缩", data.status === "error" ? "err" : "ok");
    updateFfmStatusUI({ running: true });
  } catch (err) {
    showToast(`启动 FFMPEG 失败: ${err.message}`, "err");
  }
}

async function compressSingleTrack(srcFilename, overwrite = false) {
  showToast(`正在压缩: ${srcFilename} ...`);
  try {
    const resp = await fetch("/music/ffm/single", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: srcFilename, overwrite }),
    });
    const data = await resp.json();
    if (data.status !== "ok") {
      throw new Error(data.message || "压缩失败");
    }
    showToast(data.message || "压缩完成");
    await loadLibrary(false);
  } catch (err) {
    showToast(`压缩失败: ${err.message}`, "err");
  }
}

// ==================== 顶部与 KPI 渲染 ====================

function renderHeaderAndKpi() {
  const s = state.summary || {};
  const srcChip = document.getElementById("srcDirChip");
  const dstChip = document.getElementById("dstDirChip");
  srcChip.textContent = `📥 源目录: ${s.src_dir || "未配置"}${s.src_exists ? "" : " (不存在)"}`;
  srcChip.title = s.src_dir || "";
  dstChip.textContent = `📤 导出目录: ${s.dst_dir || "未配置"}${s.dst_exists ? "" : " (不存在)"}`;
  dstChip.title = s.dst_dir || "";

  document.getElementById("kpiTotalTracks").textContent = s.total_tracks ?? 0;
  document.getElementById("kpiTrackBreakdown").textContent =
    `已配对 ${s.paired_count ?? 0} · 待压缩 ${s.src_only_count ?? 0} · 仅压缩 ${s.dst_only_count ?? 0}`;

  document.getElementById("kpiSizes").textContent =
    `${formatBytes(s.total_src_size)} / ${formatBytes(s.total_dst_size)}`;
  document.getElementById("kpiBitrateInfo").textContent = `FFMPEG 目标码率: ${s.bitrate || "64k"}`;

  document.getElementById("kpiSaved").textContent = formatBytes(s.total_saved_bytes);
  document.getElementById("kpiRatio").textContent =
    `已配对曲目平均压缩率 ${s.overall_compression_ratio ?? 0}%`;

  document.getElementById("kpiMetaCount").textContent =
    `${s.unique_artists ?? 0} 歌手 / ${s.unique_albums ?? 0} 专辑`;

  const totalSec = state.tracks.reduce((acc, t) => acc + (t.duration || 0), 0);
  document.getElementById("kpiDurationTotal").textContent = `音乐库总时长 ${formatDuration(totalSec)}`;
}

function populateFilterSelects() {
  const artistSel = document.getElementById("artistFilter");
  const albumSel = document.getElementById("albumFilter");
  const prevArtist = state.artistFilter;
  const prevAlbum = state.albumFilter;

  artistSel.innerHTML = `<option value="">全部歌手 (${state.artists.length})</option>` +
    state.artists.map((a) => `<option value="${escapeHtml(a.name)}">${escapeHtml(a.name)} (${a.count})</option>`).join("");
  albumSel.innerHTML = `<option value="">全部专辑 (${state.albums.length})</option>` +
    state.albums.map((a) => `<option value="${escapeHtml(a.name)}">${escapeHtml(a.name)} (${a.count})</option>`).join("");

  artistSel.value = prevArtist;
  albumSel.value = prevAlbum;
}

// ==================== 筛选与排序 ====================

function getFilteredAndSortedTracks() {
  const q = state.searchQuery.trim().toLowerCase();
  let list = state.tracks.filter((t) => {
    if (state.statusFilter !== "all" && t.status !== state.statusFilter) return false;
    if (state.artistFilter && t.artist !== state.artistFilter) return false;
    if (state.albumFilter && t.album !== state.albumFilter) return false;
    if (q) {
      const hay = [
        t.title,
        t.artist,
        t.album,
        t.key,
        t.src ? t.src.filename : "",
        t.dst ? t.dst.filename : "",
      ].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const cmpStr = (a, b) => (a || "").localeCompare(b || "", "zh-Hans-CN");
  list.sort((a, b) => {
    switch (state.sortBy) {
      case "created_desc": return (b.created_at || 0) - (a.created_at || 0);
      case "created_asc": return (a.created_at || 0) - (b.created_at || 0);
      case "saved_desc": return (b.saved_bytes || 0) - (a.saved_bytes || 0);
      case "saved_asc": return (a.saved_bytes || 0) - (b.saved_bytes || 0);
      case "ratio_desc": return (b.compression_ratio || 0) - (a.compression_ratio || 0);
      case "ratio_asc": return (a.compression_ratio || 0) - (b.compression_ratio || 0);
      case "src_size_desc": return ((b.src && b.src.size) || 0) - ((a.src && a.src.size) || 0);
      case "src_size_asc": return ((a.src && a.src.size) || 0) - ((b.src && b.src.size) || 0);
      case "dst_size_desc": return ((b.dst && b.dst.size) || 0) - ((a.dst && a.dst.size) || 0);
      case "dst_size_asc": return ((a.dst && a.dst.size) || 0) - ((b.dst && b.dst.size) || 0);
      case "title_asc": return cmpStr(a.title, b.title);
      case "title_desc": return cmpStr(b.title, a.title);
      case "artist_asc": return cmpStr(a.artist, b.artist) || cmpStr(a.title, b.title);
      case "album_asc": return cmpStr(a.album, b.album) || cmpStr(a.title, b.title);
      case "duration_desc": return (b.duration || 0) - (a.duration || 0);
      case "duration_asc": return (a.duration || 0) - (b.duration || 0);
      default: return 0;
    }
  });

  return list;
}

function updateActiveFilterBanner() {
  const banner = document.getElementById("activeFilterBanner");
  const text = document.getElementById("activeFilterText");
  const parts = [];
  if (state.artistFilter) parts.push(`歌手: ${state.artistFilter}`);
  if (state.albumFilter) parts.push(`专辑: ${state.albumFilter}`);
  if (state.statusFilter !== "all") {
    const map = { paired: "已配对", src_only: "待压缩(仅源)", dst_only: "仅压缩" };
    parts.push(`状态: ${map[state.statusFilter] || state.statusFilter}`);
  }
  if (state.searchQuery.trim()) parts.push(`关键词: "${state.searchQuery.trim()}"`);

  if (parts.length > 0) {
    text.textContent = `当前筛选：${parts.join(" · ")}`;
    banner.classList.remove("hidden");
  } else {
    banner.classList.add("hidden");
  }
}

function resetFilters() {
  state.statusFilter = "all";
  state.artistFilter = "";
  state.albumFilter = "";
  state.searchQuery = "";
  document.getElementById("searchInput").value = "";
  document.getElementById("btnClearSearch").classList.add("hidden");
  document.getElementById("artistFilter").value = "";
  document.getElementById("albumFilter").value = "";
  document.querySelectorAll("#statusFilterPills .pill").forEach((p) => {
    p.classList.toggle("active", p.dataset.status === "all");
  });
  renderCurrentView();
}

function clearSearch() {
  state.searchQuery = "";
  document.getElementById("searchInput").value = "";
  document.getElementById("btnClearSearch").classList.add("hidden");
  renderCurrentView();
}

function filterByArtist(artist) {
  state.artistFilter = artist;
  document.getElementById("artistFilter").value = artist;
  switchView("all");
}

function filterByAlbum(album) {
  state.albumFilter = album;
  document.getElementById("albumFilter").value = album;
  switchView("all");
}

// ==================== 视图渲染 ====================

function switchView(viewName) {
  state.currentView = viewName;
  document.querySelectorAll("#viewTabs .tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });
  document.getElementById("viewAll").classList.toggle("hidden", viewName !== "all");
  document.getElementById("viewAlbums").classList.toggle("hidden", viewName !== "albums");
  document.getElementById("viewArtists").classList.toggle("hidden", viewName !== "artists");
  document.getElementById("viewTimeline").classList.toggle("hidden", viewName !== "timeline");
  document.getElementById("viewRanking").classList.toggle("hidden", viewName !== "ranking");
  renderCurrentView();
}

function renderCurrentView() {
  updateActiveFilterBanner();
  if (state.currentView === "all") renderAllTracks();
  else if (state.currentView === "albums") renderAlbumsView();
  else if (state.currentView === "artists") renderArtistsView();
  else if (state.currentView === "timeline") renderTimelineView();
  else if (state.currentView === "ranking") renderRankingView();
}

function renderTrackCardHtml(t) {
  const isPlaying = state.currentTrackId === t.id;
  const badgeMap = {
    paired: `<span class="status-badge badge-paired">已配对</span>`,
    src_only: `<span class="status-badge badge-src">待压缩</span>`,
    dst_only: `<span class="status-badge badge-dst">仅压缩</span>`,
  };

  const coverHtml = t.has_cover && t.cover_folder && t.cover_filename
    ? `<img src="${coverUrl(t.cover_folder, t.cover_filename)}" loading="lazy" alt="cover" onerror="this.remove();this.parentNode.textContent='🎵'">`
    : "🎵";

  const srcRow = t.src
    ? `<div class="file-row">
         <span><span class="file-tag tag-src">源</span> ${escapeHtml(t.src.ext.toUpperCase())}</span>
         <span class="file-stats">
           <span>${formatBytes(t.src.size)}</span>
           ${t.src.bitrate ? `<span>${t.src.bitrate} kbps</span>` : ""}
         </span>
       </div>`
    : `<div class="file-row"><span class="text-sub"><span class="file-tag tag-src">源</span> 无源文件</span></div>`;

  const dstRow = t.dst
    ? `<div class="file-row">
         <span><span class="file-tag tag-dst">压</span> ${escapeHtml(t.dst.ext.toUpperCase())}</span>
         <span class="file-stats">
           <span>${formatBytes(t.dst.size)}</span>
           ${t.dst.bitrate ? `<span>${t.dst.bitrate} kbps</span>` : ""}
         </span>
       </div>`
    : `<div class="file-row"><span class="text-sub"><span class="file-tag tag-dst">压</span> 尚未压缩</span></div>`;

  const compBar = t.status === "paired"
    ? `<div class="compression-chip">
         <span>省 ${formatBytes(t.saved_bytes)} (${t.compression_ratio}%)</span>
         <div class="mini-bar"><div class="mini-bar-fill" style="width:${Math.max(0, Math.min(100, t.compression_ratio))}%"></div></div>
       </div>`
    : "";

  const defaultPlayVer = t.src ? "src" : "dst";

  return `
    <div class="track-card ${isPlaying ? "playing" : ""}" data-track-id="${t.id}">
      <div class="track-cover" onclick="playTrackById('${t.id}', '${defaultPlayVer}')" title="点击播放">
        ${coverHtml}
      </div>
      <div class="track-main">
        <div class="track-title-row">
          <span class="track-title" title="${escapeHtml(t.title)}">${escapeHtml(t.title)}</span>
          ${badgeMap[t.status] || ""}
        </div>
        <div class="track-meta-row">
          <span>🎤 <a class="meta-link" onclick="filterByArtist('${escapeHtml(t.artist).replace(/'/g, "\\'")}')">${escapeHtml(t.artist)}</a></span>
          <span>💿 <a class="meta-link" onclick="filterByAlbum('${escapeHtml(t.album).replace(/'/g, "\\'")}')">${escapeHtml(t.album)}</a></span>
          <span>⏱️ ${formatDuration(t.duration)}</span>
          <span>📅 ${formatDate(t.created_at)}</span>
        </div>
      </div>
      <div class="track-files-col">
        ${srcRow}
        ${dstRow}
        ${compBar}
      </div>
      <div class="track-actions-col">
        ${t.src ? `<button class="btn btn-primary btn-xs" onclick="playTrackById('${t.id}', 'src')" title="播放源文件">▶ 源</button>` : ""}
        ${t.dst ? `<button class="btn btn-accent btn-xs" onclick="playTrackById('${t.id}', 'dst')" title="播放压缩文件">▶ 压</button>` : ""}
        ${t.src ? `<a class="btn btn-ghost btn-xs" href="${downloadUrl("src", t.src.filename)}" title="下载源文件">⬇ 源</a>` : ""}
        ${t.dst ? `<a class="btn btn-ghost btn-xs" href="${downloadUrl("dst", t.dst.filename)}" title="下载压缩文件">⬇ 压</a>` : ""}
        ${t.src && t.src.ext === "mp3" ? `<button class="btn btn-success btn-xs" onclick="compressSingleTrack('${escapeHtml(t.src.filename).replace(/'/g, "\\'")}', ${t.dst ? "true" : "false"})" title="${t.dst ? "重新压缩此曲" : "压缩此曲"}">${t.dst ? "♻ 重压" : "⚡ 压缩"}</button>` : ""}
        <button class="btn btn-ghost btn-xs" onclick="openDeleteModal('${t.id}')" title="删除文件">🗑️</button>
      </div>
    </div>
  `;
}

function renderAllTracks() {
  const list = getFilteredAndSortedTracks();
  document.getElementById("resultCountLabel").textContent = `显示 ${list.length} / ${state.tracks.length} 首曲目`;
  const container = document.getElementById("trackListContainer");
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">没有符合条件的音乐文件</div>`;
    return;
  }
  container.innerHTML = list.map(renderTrackCardHtml).join("");
}

function renderAlbumsView() {
  const q = state.searchQuery.trim().toLowerCase();
  const albums = state.albums.filter((a) => !q || a.name.toLowerCase().includes(q) || (a.artist || "").toLowerCase().includes(q));
  const grid = document.getElementById("albumsGrid");
  if (!albums.length) {
    grid.innerHTML = `<div class="empty-state">暂无匹配的专辑</div>`;
    return;
  }
  grid.innerHTML = albums.map((alb) => {
    const coverHtml = alb.cover_folder && alb.cover_filename
      ? `<img src="${coverUrl(alb.cover_folder, alb.cover_filename)}" loading="lazy" alt="album cover" onerror="this.remove();this.parentNode.textContent='💿'">`
      : "💿";
    return `
      <div class="group-card" onclick="filterByAlbum('${escapeHtml(alb.name).replace(/'/g, "\\'")}')">
        <div class="group-cover">${coverHtml}</div>
        <div class="group-name" title="${escapeHtml(alb.name)}">${escapeHtml(alb.name)}</div>
        <div class="group-sub">
          <span>${escapeHtml(alb.artist || "群星")}</span>
          <span>${alb.count} 首</span>
        </div>
        <div class="group-sub">
          <span>源 ${formatBytes(alb.src_size)}</span>
          <span>压 ${formatBytes(alb.dst_size)}</span>
        </div>
      </div>
    `;
  }).join("");
}

function renderArtistsView() {
  const q = state.searchQuery.trim().toLowerCase();
  const artists = state.artists.filter((a) => !q || a.name.toLowerCase().includes(q));
  const grid = document.getElementById("artistsGrid");
  if (!artists.length) {
    grid.innerHTML = `<div class="empty-state">暂无匹配的歌手</div>`;
    return;
  }
  grid.innerHTML = artists.map((ar) => {
    const sample = state.tracks.find((t) => t.artist === ar.name && t.has_cover);
    const coverHtml = sample
      ? `<img src="${coverUrl(sample.cover_folder, sample.cover_filename)}" loading="lazy" alt="artist cover" onerror="this.remove();this.parentNode.textContent='🎤'">`
      : "🎤";
    return `
      <div class="group-card" onclick="filterByArtist('${escapeHtml(ar.name).replace(/'/g, "\\'")}')">
        <div class="group-cover">${coverHtml}</div>
        <div class="group-name" title="${escapeHtml(ar.name)}">${escapeHtml(ar.name)}</div>
        <div class="group-sub">
          <span>共 ${ar.count} 首曲目</span>
          <span>源 ${formatBytes(ar.src_size)}</span>
        </div>
        <div class="group-sub">
          <span>压缩后 ${formatBytes(ar.dst_size)}</span>
        </div>
      </div>
    `;
  }).join("");
}

function setTimelineGrain(grain) {
  state.timelineGrain = grain;
  document.querySelectorAll("#viewTimeline .pill").forEach((p) => {
    p.classList.toggle("active", p.dataset.grain === grain);
  });
  renderTimelineView();
}

function renderTimelineView() {
  const list = getFilteredAndSortedTracks().slice().sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
  const container = document.getElementById("timelineContainer");
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">暂无符合条件的音乐记录</div>`;
    return;
  }
  const groups = new Map();
  for (const t of list) {
    const key = formatDateKey(t.created_at, state.timelineGrain);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(t);
  }

  let html = "";
  for (const [dateKey, items] of groups.entries()) {
    const srcTotal = items.reduce((s, x) => s + ((x.src && x.src.size) || 0), 0);
    const dstTotal = items.reduce((s, x) => s + ((x.dst && x.dst.size) || 0), 0);
    html += `
      <div class="timeline-group">
        <div class="timeline-group-header">
          <span>📅 ${escapeHtml(dateKey)}</span>
          <span class="text-sub">${items.length} 首 · 源 ${formatBytes(srcTotal)} · 压 ${formatBytes(dstTotal)}</span>
        </div>
        <div class="track-list">${items.map(renderTrackCardHtml).join("")}</div>
      </div>
    `;
  }
  container.innerHTML = html;
}

function setRankingMode(mode) {
  state.rankingMode = mode;
  document.getElementById("rankBySaved").classList.toggle("active", mode === "saved");
  document.getElementById("rankByRatio").classList.toggle("active", mode === "ratio");
  renderRankingView();
}

function renderRankingView() {
  const paired = getFilteredAndSortedTracks().filter((t) => t.status === "paired" && t.src && t.dst);
  const container = document.getElementById("rankingContainer");
  if (!paired.length) {
    container.innerHTML = `<div class="empty-state">暂无同时包含源文件与压缩文件的曲目，无法生成压缩排行</div>`;
    return;
  }

  const mode = state.rankingMode;
  paired.sort((a, b) =>
    mode === "saved"
      ? (b.saved_bytes - a.saved_bytes) || (b.compression_ratio - a.compression_ratio)
      : (b.compression_ratio - a.compression_ratio) || (b.saved_bytes - a.saved_bytes)
  );

  const maxMetric = mode === "saved"
    ? Math.max(1, ...paired.map((x) => x.saved_bytes))
    : 100;

  container.innerHTML = paired.map((t, idx) => {
    const rank = idx + 1;
    const rankCls = rank === 1 ? "top1" : rank === 2 ? "top2" : rank === 3 ? "top3" : "";
    const pct = mode === "saved"
      ? Math.max(2, Math.round((t.saved_bytes / maxMetric) * 100))
      : Math.max(2, Math.min(100, Math.round(t.compression_ratio)));
    return `
      <div class="rank-item">
        <div class="rank-num ${rankCls}">#${rank}</div>
        <div class="track-main">
          <div class="track-title" title="${escapeHtml(t.title)}">${escapeHtml(t.title)}</div>
          <div class="track-meta-row">
            <span>🎤 ${escapeHtml(t.artist)}</span>
            <span>💿 ${escapeHtml(t.album)}</span>
          </div>
        </div>
        <div class="rank-bar-col">
          <div class="rank-metrics">
            <span>${formatBytes(t.src.size)} → ${formatBytes(t.dst.size)}</span>
            <strong>节省 ${formatBytes(t.saved_bytes)} (${t.compression_ratio}% · ${t.size_ratio}x)</strong>
          </div>
          <div class="rank-progress-track">
            <div class="rank-progress-fill" style="width:${pct}%"></div>
          </div>
        </div>
        <div class="rank-actions">
          <button class="btn btn-primary btn-xs" onclick="playTrackById('${t.id}', 'src')">▶ 源</button>
          <button class="btn btn-accent btn-xs" onclick="playTrackById('${t.id}', 'dst')">▶ 压</button>
        </div>
      </div>
    `;
  }).join("");
}

// ==================== 简易播放器 ====================

function playFilteredList(preferredVersion) {
  const list = getFilteredAndSortedTracks().filter((t) => (preferredVersion === "src" ? t.src : t.dst) || t.src || t.dst);
  if (!list.length) {
    showToast("当前列表没有可播放的音频", "err");
    return;
  }
  state.playlist = list;
  const first = list[0];
  const ver = preferredVersion === "src" ? (first.src ? "src" : "dst") : (first.dst ? "dst" : "src");
  playTrackAt(0, ver);
}

function playTrackById(trackId, version) {
  const list = getFilteredAndSortedTracks();
  let idx = list.findIndex((t) => t.id === trackId);
  if (idx === -1) {
    state.playlist = state.tracks;
    idx = state.tracks.findIndex((t) => t.id === trackId);
  } else {
    state.playlist = list;
  }
  if (idx === -1) return;
  playTrackAt(idx, version);
}

function playTrackAt(index, version, resumeTime = 0) {
  const track = state.playlist[index];
  if (!track) return;

  let ver = version;
  if (ver === "src" && !track.src) ver = "dst";
  if (ver === "dst" && !track.dst) ver = "src";
  const fileInfo = ver === "src" ? track.src : track.dst;
  if (!fileInfo) return;

  state.currentIndex = index;
  state.currentTrackId = track.id;
  state.currentVersion = ver;

  const url = streamUrl(ver, fileInfo.filename);
  audioEl.src = url;
  if (resumeTime > 0) {
    audioEl.addEventListener("loadedmetadata", function onMeta() {
      audioEl.removeEventListener("loadedmetadata", onMeta);
      audioEl.currentTime = Math.min(resumeTime, audioEl.duration || resumeTime);
    });
  }
  audioEl.play().catch((err) => showToast(`播放失败: ${err.message}`, "err"));

  // 更新播放器 UI
  document.getElementById("playerBar").classList.remove("hidden");
  document.getElementById("playerTitle").textContent = track.title;
  document.getElementById("playerSub").textContent =
    `${track.artist} · ${track.album} · ${formatBytes(fileInfo.size)}${fileInfo.bitrate ? ` · ${fileInfo.bitrate}kbps` : ""}`;

  const badge = document.getElementById("playerVersionBadge");
  badge.textContent = ver === "src" ? "源文件" : "压缩文件";
  badge.className = `version-badge ${ver === "dst" ? "dst" : ""}`;

  const switchBtn = document.getElementById("btnSwitchVersion");
  switchBtn.disabled = !(track.src && track.dst);
  switchBtn.textContent = ver === "src" ? "🔄 切至压缩" : "🔄 切至源文件";

  const coverEl = document.getElementById("playerCover");
  if (track.has_cover && track.cover_folder && track.cover_filename) {
    coverEl.innerHTML = `<img src="${coverUrl(track.cover_folder, track.cover_filename)}" alt="cover" onerror="this.remove();this.parentNode.textContent='🎵'">`;
  } else {
    coverEl.textContent = "🎵";
  }

  document.getElementById("playerDownloadLink").href = downloadUrl(ver, fileInfo.filename);
  highlightPlayingCard();
}

function highlightPlayingCard() {
  document.querySelectorAll(".track-card").forEach((el) => {
    el.classList.toggle("playing", el.dataset.trackId === state.currentTrackId);
  });
}

function switchPlayerVersion() {
  const track = state.playlist[state.currentIndex];
  if (!track || !track.src || !track.dst) return;
  const nextVer = state.currentVersion === "src" ? "dst" : "src";
  const curTime = audioEl.currentTime || 0;
  playTrackAt(state.currentIndex, nextVer, curTime);
  showToast(`已切换为${nextVer === "src" ? "源文件" : "压缩文件"}对比试听`);
}

function togglePlayPause() {
  if (!audioEl.src) return;
  if (audioEl.paused) audioEl.play();
  else audioEl.pause();
}

function playNext() {
  if (!state.playlist.length) return;
  let nextIdx;
  if (state.playMode === "shuffle" && state.playlist.length > 1) {
    do {
      nextIdx = Math.floor(Math.random() * state.playlist.length);
    } while (nextIdx === state.currentIndex);
  } else {
    nextIdx = (state.currentIndex + 1) % state.playlist.length;
  }
  playTrackAt(nextIdx, state.currentVersion);
}

function playPrev() {
  if (!state.playlist.length) return;
  const prevIdx = (state.currentIndex - 1 + state.playlist.length) % state.playlist.length;
  playTrackAt(prevIdx, state.currentVersion);
}

function cyclePlayMode() {
  const modes = ["repeat", "repeat-one", "shuffle"];
  const icons = { repeat: "🔁", "repeat-one": "🔂", shuffle: "🔀" };
  const labels = { repeat: "列表循环", "repeat-one": "单曲循环", shuffle: "随机播放" };
  const idx = (modes.indexOf(state.playMode) + 1) % modes.length;
  state.playMode = modes[idx];
  const btn = document.getElementById("btnPlayMode");
  btn.textContent = icons[state.playMode];
  btn.title = labels[state.playMode];
  showToast(`播放模式：${labels[state.playMode]}`);
}

function toggleMute() {
  audioEl.muted = !audioEl.muted;
  document.getElementById("btnMute").textContent = audioEl.muted ? "🔇" : "🔊";
}

function closePlayer() {
  audioEl.pause();
  document.getElementById("playerBar").classList.add("hidden");
}

// Audio 事件绑定
audioEl.volume = 0.85;
audioEl.addEventListener("play", () => {
  document.getElementById("btnPlayPause").textContent = "⏸️";
});
audioEl.addEventListener("pause", () => {
  document.getElementById("btnPlayPause").textContent = "▶️";
});
audioEl.addEventListener("timeupdate", () => {
  const cur = audioEl.currentTime || 0;
  const dur = audioEl.duration || 0;
  document.getElementById("playerCurrentTime").textContent = formatDuration(cur);
  document.getElementById("playerDuration").textContent = formatDuration(dur);
  if (dur > 0) {
    document.getElementById("playerSeek").value = (cur / dur) * 100;
  }
});
audioEl.addEventListener("ended", () => {
  if (state.playMode === "repeat-one") {
    audioEl.currentTime = 0;
    audioEl.play();
  } else {
    playNext();
  }
});

document.getElementById("playerSeek").addEventListener("input", (e) => {
  const dur = audioEl.duration || 0;
  if (dur > 0) {
    audioEl.currentTime = (Number(e.target.value) / 100) * dur;
  }
});

document.getElementById("playerVolume").addEventListener("input", (e) => {
  audioEl.volume = Number(e.target.value);
  audioEl.muted = audioEl.volume === 0;
  document.getElementById("btnMute").textContent = audioEl.muted ? "🔇" : "🔊";
});

// ==================== 上传弹窗 ====================

function openUploadModal() {
  state.selectedFiles = [];
  document.getElementById("fileInput").value = "";
  renderSelectedFiles();
  document.getElementById("uploadProgressWrap").classList.add("hidden");
  document.getElementById("uploadModal").classList.remove("hidden");
}

function closeUploadModal() {
  document.getElementById("uploadModal").classList.add("hidden");
}

function handleModalBackdropClick(event, modalId) {
  if (event.target.id === modalId) {
    document.getElementById(modalId).classList.add("hidden");
  }
}

function renderSelectedFiles() {
  const wrap = document.getElementById("selectedFilesList");
  if (!state.selectedFiles.length) {
    wrap.classList.add("hidden");
    wrap.innerHTML = "";
    return;
  }
  wrap.classList.remove("hidden");
  wrap.innerHTML = state.selectedFiles
    .map((f) => `<div class="selected-file-item"><span>🎵 ${escapeHtml(f.name)}</span><span>${formatBytes(f.size)}</span></div>`)
    .join("");
}

function startUpload() {
  if (!state.selectedFiles.length) {
    showToast("请先选择要上传的音频文件", "err");
    return;
  }

  const target = document.getElementById("uploadTarget").value;
  const overwrite = document.getElementById("uploadOverwrite").checked;
  const autoCompress = target === "src" && document.getElementById("uploadAutoCompress").checked;

  const formData = new FormData();
  formData.append("target", target);
  formData.append("overwrite", String(overwrite));
  formData.append("auto_compress", String(autoCompress));
  for (const f of state.selectedFiles) {
    formData.append("files", f);
  }

  const btn = document.getElementById("btnStartUpload");
  const progWrap = document.getElementById("uploadProgressWrap");
  const progFill = document.getElementById("uploadProgressFill");
  const progText = document.getElementById("uploadProgressText");

  btn.disabled = true;
  progWrap.classList.remove("hidden");
  progFill.style.width = "0%";
  progText.textContent = "正在上传...";

  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/music/upload");
  xhr.upload.onprogress = (e) => {
    if (e.lengthComputable) {
      const pct = Math.round((e.loaded / e.total) * 100);
      progFill.style.width = `${pct}%`;
      progText.textContent = pct >= 100 && autoCompress ? "上传完成，正在 FFMPEG 压缩..." : `上传进度 ${pct}%`;
    }
  };
  xhr.onload = async () => {
    btn.disabled = false;
    try {
      const data = JSON.parse(xhr.responseText);
      if (data.status === "ok") {
        showToast(data.message || "上传成功");
        closeUploadModal();
        await loadLibrary(false);
      } else {
        const detail = (data.errors || []).map((x) => `${x.filename}: ${x.error}`).join("; ");
        showToast(`${data.message || "上传失败"}${detail ? ` (${detail})` : ""}`, "err");
      }
    } catch {
      showToast("上传响应解析失败", "err");
    }
  };
  xhr.onerror = () => {
    btn.disabled = false;
    showToast("网络错误，上传失败", "err");
  };
  xhr.send(formData);
}

// ==================== 删除弹窗 ====================

function openDeleteModal(trackId) {
  const track = state.tracks.find((t) => t.id === trackId);
  if (!track) return;
  document.getElementById("deleteModalTitle").textContent = `${track.title} — ${track.artist}`;

  const actions = document.getElementById("deleteModalActions");
  const btns = [];
  if (track.src) {
    btns.push(`<button class="btn btn-ghost" onclick="confirmDelete('src', '${escapeHtml(track.src.filename).replace(/'/g, "\\'")}', '')">🗑️ 仅删除源文件 (${escapeHtml(track.src.filename)})</button>`);
  }
  if (track.dst) {
    btns.push(`<button class="btn btn-ghost" onclick="confirmDelete('dst', '', '${escapeHtml(track.dst.filename).replace(/'/g, "\\'")}')">🗑️ 仅删除压缩文件 (${escapeHtml(track.dst.filename)})</button>`);
  }
  if (track.src && track.dst) {
    btns.push(`<button class="btn btn-danger" onclick="confirmDelete('both', '${escapeHtml(track.src.filename).replace(/'/g, "\\'")}', '${escapeHtml(track.dst.filename).replace(/'/g, "\\'")}')">🔥 同时删除源文件与压缩文件</button>`);
  }
  actions.innerHTML = btns.join("");
  document.getElementById("deleteModal").classList.remove("hidden");
}

function closeDeleteModal() {
  document.getElementById("deleteModal").classList.add("hidden");
}

async function confirmDelete(folder, srcFilename, dstFilename) {
  try {
    const resp = await fetch("/music/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        folder,
        src_filename: srcFilename,
        dst_filename: dstFilename,
      }),
    });
    const data = await resp.json();
    if (data.status !== "ok") {
      throw new Error(data.message || "删除失败");
    }
    showToast(data.message || "删除成功");
    closeDeleteModal();
    await loadLibrary(false);
  } catch (err) {
    showToast(`删除失败: ${err.message}`, "err");
  }
}

// ==================== 事件初始化 ====================

function initEvents() {
  document.querySelectorAll("#viewTabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.querySelectorAll("#statusFilterPills .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.statusFilter = pill.dataset.status;
      document.querySelectorAll("#statusFilterPills .pill").forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      renderCurrentView();
    });
  });

  const searchInput = document.getElementById("searchInput");
  searchInput.addEventListener("input", () => {
    state.searchQuery = searchInput.value;
    document.getElementById("btnClearSearch").classList.toggle("hidden", !state.searchQuery);
    renderCurrentView();
  });

  document.getElementById("artistFilter").addEventListener("change", (e) => {
    state.artistFilter = e.target.value;
    renderCurrentView();
  });

  document.getElementById("albumFilter").addEventListener("change", (e) => {
    state.albumFilter = e.target.value;
    renderCurrentView();
  });

  document.getElementById("sortSelect").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    renderCurrentView();
  });

  document.getElementById("uploadTarget").addEventListener("change", (e) => {
    document.getElementById("autoCompressRow").classList.toggle("hidden", e.target.value !== "src");
  });

  const fileInput = document.getElementById("fileInput");
  fileInput.addEventListener("change", () => {
    state.selectedFiles = Array.from(fileInput.files || []);
    renderSelectedFiles();
  });

  const dropZone = document.getElementById("dropZone");
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    state.selectedFiles = Array.from(e.dataTransfer.files || []);
    renderSelectedFiles();
  });
}

document.addEventListener("DOMContentLoaded", () => {
  initEvents();
  loadLibrary(false);
  fetchMusicDlStatus();
});
