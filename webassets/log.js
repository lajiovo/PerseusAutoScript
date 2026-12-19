/**
 * PerseusLogViewer - 前端控制脚本
 * 支持：简化动态目录切换、日志级别筛选、时间范围查找、关键词/正则搜索高亮与跳转、行号/换行/复制/下载。
 */

const STORAGE_KEY = "perseus_log_viewer_prefs_v2";

let allFoldersData = [];
let allFilesData = [];
let currentFolder = "";
let currentFile = "";
let currentLevel = "all";
let currentEntries = [];
let autoRefreshTimer = null;
let searchDebounceTimer = null;
let hitElements = [];
let activeHitIndex = -1;

// DOM 引用
const folderBar = document.getElementById("folderBar");
const folderSelect = document.getElementById("folderSelect");
const fileList = document.getElementById("fileList");
const fileListLabel = document.getElementById("fileListLabel");
const fileSearchInput = document.getElementById("fileSearchInput");
const logContent = document.getElementById("logContent");
const logContainer = document.getElementById("logContainer");
const currentFilePath = document.getElementById("currentFilePath");
const currentFolderTag = document.getElementById("currentFolderTag");

const refreshBtn = document.getElementById("refreshBtn");
const autoRefreshToggle = document.getElementById("autoRefreshToggle");
const autoScrollToggle = document.getElementById("autoScrollToggle");
const filterHttpToggle = document.getElementById("filterHttpToggle");
const highlightToggle = document.getElementById("highlightToggle");
const lineNumberToggle = document.getElementById("lineNumberToggle");
const wrapToggle = document.getElementById("wrapToggle");
const timestampToggle = document.getElementById("timestampToggle");
const fontSizeSelect = document.getElementById("fontSizeSelect");
const linesSelect = document.getElementById("linesSelect");
const themeToggleBtn = document.getElementById("themeToggleBtn");
const copyLogBtn = document.getElementById("copyLogBtn");
const downloadLogBtn = document.getElementById("downloadLogBtn");
const scrollTopBtn = document.getElementById("scrollTopBtn");
const scrollBottomBtn = document.getElementById("scrollBottomBtn");

const levelFilterGroup = document.getElementById("levelFilterGroup");
const errCountBadge = document.getElementById("errCountBadge");
const warnErrCountBadge = document.getElementById("warnErrCountBadge");
const warnCountBadge = document.getElementById("warnCountBadge");

const timePresetSelect = document.getElementById("timePresetSelect");
const startTimeInput = document.getElementById("startTimeInput");
const endTimeInput = document.getElementById("endTimeInput");
const clearTimeBtn = document.getElementById("clearTimeBtn");

const contentSearchInput = document.getElementById("contentSearchInput");
const regexToggle = document.getElementById("regexToggle");
const caseToggle = document.getElementById("caseToggle");
const prevHitBtn = document.getElementById("prevHitBtn");
const nextHitBtn = document.getElementById("nextHitBtn");
const searchHitInfo = document.getElementById("searchHitInfo");

const fileStatusInfo = document.getElementById("fileStatusInfo");
const filterSummaryInfo = document.getElementById("filterSummaryInfo");
const updateTimeInfo = document.getElementById("updateTimeInfo");
const toastTip = document.getElementById("toastTip");

let isDarkMode = true;
let toastTimer = null;

function showToast(msg) {
    if (!toastTip) return;
    toastTip.textContent = msg;
    toastTip.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastTip.classList.remove("show"), 2000);
}

function escapeHtml(text) {
    return String(text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

function formatDateTimeLocal(dt) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
}

function loadPrefs() {
    try {
        const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
        if (typeof saved.darkMode === "boolean") isDarkMode = saved.darkMode;
        if (saved.fontSize && fontSizeSelect) fontSizeSelect.value = saved.fontSize;
        if (saved.lines && linesSelect) linesSelect.value = saved.lines;
        if (typeof saved.filterHttp === "boolean" && filterHttpToggle) filterHttpToggle.checked = saved.filterHttp;
        if (typeof saved.highlight === "boolean" && highlightToggle) highlightToggle.checked = saved.highlight;
        if (typeof saved.lineNumber === "boolean" && lineNumberToggle) lineNumberToggle.checked = saved.lineNumber;
        if (typeof saved.wrap === "boolean" && wrapToggle) wrapToggle.checked = saved.wrap;
        if (typeof saved.timestamp === "boolean" && timestampToggle) timestampToggle.checked = saved.timestamp;
        if (typeof saved.autoScroll === "boolean" && autoScrollToggle) autoScrollToggle.checked = saved.autoScroll;
    } catch (e) {
        // ignore
    }
    applyTheme();
    applyPreClasses();
}

function savePrefs() {
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({
            darkMode: isDarkMode,
            fontSize: fontSizeSelect ? fontSizeSelect.value : "medium",
            lines: linesSelect ? linesSelect.value : "100",
            filterHttp: filterHttpToggle ? filterHttpToggle.checked : true,
            highlight: highlightToggle ? highlightToggle.checked : true,
            lineNumber: lineNumberToggle ? lineNumberToggle.checked : true,
            wrap: wrapToggle ? wrapToggle.checked : true,
            timestamp: timestampToggle ? timestampToggle.checked : true,
            autoScroll: autoScrollToggle ? autoScrollToggle.checked : true,
        }));
    } catch (e) {
        // ignore
    }
}

function applyTheme() {
    if (isDarkMode) {
        document.body.classList.remove("light-theme");
        if (themeToggleBtn) themeToggleBtn.textContent = "🌙 夜间";
    } else {
        document.body.classList.add("light-theme");
        if (themeToggleBtn) themeToggleBtn.textContent = "☀️ 日间";
    }
}

function applyPreClasses() {
    if (!logContent) return;
    const size = fontSizeSelect ? fontSizeSelect.value : "medium";
    const wrap = wrapToggle ? wrapToggle.checked : true;
    logContent.className = "font-" + size + (wrap ? "" : " no-wrap");
}

function applyUrlParams() {
    const params = new URLSearchParams(window.location.search);
    const lvl = (params.get("level") || "").toLowerCase();
    if (["all", "error", "warn_error", "warning", "info", "debug"].includes(lvl)) {
        setActiveLevel(lvl, false);
    }
    const kw = params.get("keyword");
    if (kw && contentSearchInput) {
        contentSearchInput.value = kw;
    }
    return {
        folder: params.get("folder") || "",
        file: params.get("file") || "",
    };
}

function setActiveLevel(level, reload = true) {
    currentLevel = level;
    if (levelFilterGroup) {
        levelFilterGroup.querySelectorAll(".level-btn").forEach((btn) => {
            btn.classList.toggle("active", btn.dataset.level === level);
        });
    }
    if (reload) loadContent(true);
}

// ==================== 目录与文件加载 ====================

function renderFolderUI(folders) {
    if (folderSelect) {
        folderSelect.innerHTML = "";
        folders.forEach((f) => {
            const opt = document.createElement("option");
            opt.value = f.path;
            opt.textContent = `${f.name} (${f.file_count ?? 0}) - ${f.path}`;
            folderSelect.appendChild(opt);
        });
        if (currentFolder) folderSelect.value = currentFolder;
    }

    if (folderBar) {
        folderBar.innerHTML = `<span style="font-size: 0.8rem; color: var(--text-muted); font-weight: 600;">日志目录：</span>`;
        folders.forEach((f) => {
            const btn = document.createElement("button");
            btn.className = "folder-pill" + (f.path === currentFolder ? " active" : "");
            btn.title = f.path;
            btn.innerHTML = `<span>${escapeHtml(f.name)}</span><span class="count-tag">${f.file_count ?? 0}</span>`;
            btn.onclick = () => switchFolder(f.path);
            folderBar.appendChild(btn);
        });
    }
}

function switchFolder(folderPath, preferredFile = "") {
    if (!folderPath) return;
    currentFolder = folderPath;
    currentFile = preferredFile || "";
    renderFolderUI(allFoldersData);
    loadFiles(folderPath, !preferredFile);
}

async function loadFolders() {
    const urlTarget = applyUrlParams();
    try {
        const res = await fetch("/logapi/folders");
        const data = await res.json();
        if (data.status === "success" && Array.isArray(data.folders) && data.folders.length > 0) {
            allFoldersData = data.folders;

            let initialFolder = allFoldersData[0].path;
            if (urlTarget.folder) {
                const match = allFoldersData.find(
                    (f) => f.path === urlTarget.folder || f.name.toLowerCase() === urlTarget.folder.toLowerCase()
                );
                if (match) initialFolder = match.path;
            } else {
                const mainService = allFoldersData.find((f) => f.name.toLowerCase().includes("perseus/logs"));
                if (mainService) initialFolder = mainService.path;
            }

            switchFolder(initialFolder, urlTarget.file);
        } else {
            folderSelect.innerHTML = "<option value=''>未找到有效日志目录</option>";
            if (folderBar) folderBar.innerHTML = "<span style='color: var(--danger-color); font-size: 0.8rem;'>未找到有效日志目录</span>";
        }
    } catch (err) {
        console.error("加载文件夹失败:", err);
        folderSelect.innerHTML = "<option value=''>网络错误</option>";
    }
}

async function loadFiles(folderPath, autoSelectMainLog = false) {
    currentFolder = folderPath;
    const folderObj = allFoldersData.find((f) => f.path === folderPath);
    if (currentFolderTag) {
        currentFolderTag.textContent = folderObj ? folderObj.name : folderPath;
    }

    fileList.innerHTML = "<div style='padding: 16px; text-align: center; color: var(--text-muted); font-size: 0.82rem;'>加载文件中...</div>";
    try {
        const res = await fetch("/logapi/files?folder=" + encodeURIComponent(folderPath));
        const data = await res.json();
        if (data.status === "success" && Array.isArray(data.files)) {
            allFilesData = data.files;
            if (fileListLabel) fileListLabel.textContent = `日志文件 (${allFilesData.length})`;
            renderFileList(allFilesData);

            if (allFilesData.length > 0) {
                let targetFile = allFilesData[0].name;
                if (currentFile && allFilesData.some((f) => f.name === currentFile)) {
                    targetFile = currentFile;
                } else if (autoSelectMainLog) {
                    const mainLog = allFilesData.find((f) => {
                        const n = f.name.toLowerCase();
                        return n === "app.log" || n === "botpy.log" || n === "main.log" || n.includes("launcher");
                    });
                    if (mainLog) targetFile = mainLog.name;
                }
                selectFile(targetFile, true);
            } else {
                currentFile = "";
                currentEntries = [];
                logContent.textContent = "当前目录下没有日志文件";
                currentFilePath.textContent = folderPath + " (空)";
            }
        } else {
            fileList.innerHTML = `<div style='padding: 16px; text-align: center; color: var(--danger-color); font-size: 0.82rem;'>${escapeHtml(data.message || "无文件")}</div>`;
        }
    } catch (err) {
        console.error("加载文件列表失败:", err);
        fileList.innerHTML = "<div style='padding: 16px; text-align: center; color: var(--danger-color); font-size: 0.82rem;'>加载失败</div>";
    }
}

function renderFileList(files) {
    const filter = (fileSearchInput ? fileSearchInput.value : "").trim().toLowerCase();
    fileList.innerHTML = "";
    const filtered = files.filter((f) => f.name.toLowerCase().includes(filter));

    if (filtered.length === 0) {
        fileList.innerHTML = "<div style='padding: 16px; text-align: center; color: var(--text-muted); font-size: 0.82rem;'>没有匹配的日志文件</div>";
        return;
    }

    filtered.forEach((f) => {
        const item = document.createElement("div");
        item.className = "file-item" + (currentFile === f.name ? " active" : "");

        const sizeStr = f.size >= 1024 * 1024
            ? (f.size / (1024 * 1024)).toFixed(2) + " MB"
            : (f.size / 1024).toFixed(1) + " KB";
        const dateStr = new Date(f.mtime * 1000).toLocaleString();

        item.innerHTML = `
            <div class="file-name">${escapeHtml(f.name)}</div>
            <div class="file-meta">
                <span>${sizeStr}</span>
                <span>${dateStr}</span>
            </div>
        `;
        item.onclick = () => selectFile(f.name, true);
        fileList.appendChild(item);
    });
}

function selectFile(fileName, autoScroll = false) {
    currentFile = fileName;
    document.querySelectorAll(".file-item").forEach((el) => {
        const nameEl = el.querySelector(".file-name");
        el.classList.toggle("active", Boolean(nameEl && nameEl.textContent === fileName));
    });
    if (currentFilePath) {
        currentFilePath.textContent = `${currentFolder} / ${fileName}`;
        currentFilePath.title = `${currentFolder} / ${fileName}`;
    }
    loadContent(autoScroll);
}

// ==================== 日志内容加载与渲染 ====================

function buildHighlightRegex() {
    const kw = contentSearchInput ? contentSearchInput.value : "";
    if (!kw) return null;
    const flags = (caseToggle && caseToggle.checked) ? "g" : "gi";
    try {
        if (regexToggle && regexToggle.checked) {
            return new RegExp(kw, flags);
        }
        const escaped = kw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        return new RegExp(escaped, flags);
    } catch (e) {
        return null;
    }
}

function highlightKeywordsInEscaped(escapedText, regex) {
    if (!regex) return escapedText;
    // 在纯文本上匹配再分别转义，避免破坏 HTML 实体
    return escapedText;
}

function formatTextWithKeywordHighlight(rawText, regex) {
    if (!regex) return escapeHtml(rawText);
    regex.lastIndex = 0;
    let result = "";
    let lastIndex = 0;
    let match;
    let guard = 0;
    while ((match = regex.exec(rawText)) !== null && guard < 200) {
        guard++;
        if (match[0].length === 0) {
            regex.lastIndex++;
            continue;
        }
        result += escapeHtml(rawText.slice(lastIndex, match.index));
        result += `<mark class="search-hit">${escapeHtml(match[0])}</mark>`;
        lastIndex = match.index + match[0].length;
    }
    result += escapeHtml(rawText.slice(lastIndex));
    return result;
}

function renderEntries() {
    if (!currentEntries || currentEntries.length === 0) {
        logContent.innerHTML = "<span style='color: var(--text-muted);'>(当前筛选条件下无匹配日志)</span>";
        hitElements = [];
        activeHitIndex = -1;
        if (searchHitInfo) searchHitInfo.textContent = "";
        return;
    }

    const keepTimestamp = timestampToggle ? timestampToggle.checked : true;
    const enableHighlight = highlightToggle ? highlightToggle.checked : true;
    const showLineNum = lineNumberToggle ? lineNumberToggle.checked : true;
    const kwRegex = buildHighlightRegex();

    const htmlLines = currentEntries.map((entry) => {
        let text = entry.text || "";
        if (!keepTimestamp) {
            text = text.replace(/^\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}:\d{2}([,.]\d+)?\s*/, "");
        }

        let levelClass = "";
        if (enableHighlight) {
            if (entry.level === "error") levelClass = " log-error";
            else if (entry.level === "warning") levelClass = " log-warn";
            else if (entry.level === "info") levelClass = " log-info";
            else if (entry.level === "debug") levelClass = " log-debug";
        }

        const lineNumHtml = showLineNum ? `<span class="line-num">${entry.line}</span>` : "";
        const bodyHtml = formatTextWithKeywordHighlight(text, kwRegex);
        return `<span class="log-line${levelClass}">${lineNumHtml}${bodyHtml}</span>`;
    });

    logContent.innerHTML = htmlLines.join("");
    hitElements = Array.from(logContent.querySelectorAll("mark.search-hit"));
    activeHitIndex = hitElements.length > 0 ? 0 : -1;
    updateSearchHitStatus(false);
}

function updateSearchHitStatus(scrollToActive = true) {
    if (!searchHitInfo) return;
    if (!contentSearchInput || !contentSearchInput.value) {
        searchHitInfo.textContent = "";
        return;
    }
    if (hitElements.length === 0) {
        searchHitInfo.textContent = "0 处匹配";
        return;
    }
    hitElements.forEach((el, idx) => el.classList.toggle("active-hit", idx === activeHitIndex));
    searchHitInfo.textContent = `${activeHitIndex + 1} / ${hitElements.length}`;
    if (scrollToActive && hitElements[activeHitIndex]) {
        hitElements[activeHitIndex].scrollIntoView({ behavior: "smooth", block: "center" });
    }
}

function jumpHit(delta) {
    if (hitElements.length === 0) return;
    activeHitIndex = (activeHitIndex + delta + hitElements.length) % hitElements.length;
    updateSearchHitStatus(true);
}

async function loadContent(forceScroll = false) {
    if (!currentFolder || !currentFile) return;

    const params = new URLSearchParams({
        folder: currentFolder,
        file: currentFile,
        lines: linesSelect ? linesSelect.value : "100",
        filter_http: (filterHttpToggle && filterHttpToggle.checked) ? "1" : "0",
        level: currentLevel,
    });

    if (startTimeInput && startTimeInput.value) {
        params.set("start_time", startTimeInput.value);
    }
    if (endTimeInput && endTimeInput.value) {
        params.set("end_time", endTimeInput.value);
    }
    if (contentSearchInput && contentSearchInput.value) {
        params.set("keyword", contentSearchInput.value);
        if (regexToggle && regexToggle.checked) params.set("regex", "1");
        if (caseToggle && caseToggle.checked) params.set("case_sensitive", "1");
    }

    try {
        const res = await fetch("/logapi/content?" + params.toString());
        const data = await res.json();
        if (data.status === "success") {
            currentEntries = Array.isArray(data.entries) ? data.entries : [];
            renderEntries();

            const stats = data.stats || {};
            const errCnt = stats.error_count || 0;
            const warnCnt = stats.warning_count || 0;
            if (errCountBadge) errCountBadge.textContent = String(errCnt);
            if (warnCountBadge) warnCountBadge.textContent = String(warnCnt);
            if (warnErrCountBadge) warnErrCountBadge.textContent = String(errCnt + warnCnt);

            const sizeKb = ((data.size || 0) / 1024).toFixed(1);
            if (fileStatusInfo) {
                fileStatusInfo.textContent = `大小: ${sizeKb} KB · 总计 ${stats.total_lines ?? 0} 行 · 有效 ${stats.non_http_lines ?? 0} 行`;
            }
            if (filterSummaryInfo) {
                filterSummaryInfo.textContent = `命中 ${stats.matched_lines ?? currentEntries.length} 行 (当前显示 ${stats.returned_lines ?? currentEntries.length} 行)`;
            }
            if (updateTimeInfo) {
                updateTimeInfo.textContent = "最后更新：" + new Date().toLocaleTimeString();
            }

            if (forceScroll || (autoScrollToggle && autoScrollToggle.checked)) {
                logContainer.scrollTop = logContainer.scrollHeight;
            }
        } else {
            currentEntries = [];
            logContent.innerHTML = `<span class="log-error">加载失败: ${escapeHtml(data.message || "未知错误")}</span>`;
        }
    } catch (err) {
        console.error("加载日志内容失败:", err);
    }
}

// ==================== 时间快捷预设 ====================

function applyTimePreset(preset) {
    const now = new Date();
    if (!preset) {
        if (startTimeInput) startTimeInput.value = "";
        if (endTimeInput) endTimeInput.value = "";
        loadContent(true);
        return;
    }
    if (preset === "custom") return;

    let start = new Date(now.getTime());
    if (preset === "15m") {
        start = new Date(now.getTime() - 15 * 60 * 1000);
    } else if (preset === "1h") {
        start = new Date(now.getTime() - 60 * 60 * 1000);
    } else if (preset === "6h") {
        start = new Date(now.getTime() - 6 * 60 * 60 * 1000);
    } else if (preset === "today") {
        start.setHours(0, 0, 0, 0);
    }
    if (startTimeInput) startTimeInput.value = formatDateTimeLocal(start);
    if (endTimeInput) endTimeInput.value = "";
    loadContent(true);
}

// ==================== 自动刷新与事件绑定 ====================

function setupAutoRefresh() {
    if (autoRefreshTimer) {
        clearInterval(autoRefreshTimer);
        autoRefreshTimer = null;
    }
    if (autoRefreshToggle && autoRefreshToggle.checked) {
        autoRefreshTimer = setInterval(() => loadContent(false), 3000);
    }
}

if (themeToggleBtn) {
    themeToggleBtn.onclick = () => {
        isDarkMode = !isDarkMode;
        applyTheme();
        savePrefs();
    };
}

if (folderSelect) {
    folderSelect.onchange = (e) => switchFolder(e.target.value);
}

if (fileSearchInput) {
    fileSearchInput.oninput = () => renderFileList(allFilesData);
}

if (levelFilterGroup) {
    levelFilterGroup.querySelectorAll(".level-btn").forEach((btn) => {
        btn.onclick = () => setActiveLevel(btn.dataset.level, true);
    });
}

if (timePresetSelect) {
    timePresetSelect.onchange = (e) => applyTimePreset(e.target.value);
}

if (startTimeInput) {
    startTimeInput.onchange = () => {
        if (timePresetSelect) timePresetSelect.value = "custom";
        loadContent(true);
    };
}

if (endTimeInput) {
    endTimeInput.onchange = () => {
        if (timePresetSelect) timePresetSelect.value = "custom";
        loadContent(true);
    };
}

if (clearTimeBtn) {
    clearTimeBtn.onclick = () => {
        if (timePresetSelect) timePresetSelect.value = "";
        if (startTimeInput) startTimeInput.value = "";
        if (endTimeInput) endTimeInput.value = "";
        loadContent(true);
    };
}

if (contentSearchInput) {
    contentSearchInput.oninput = () => {
        if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
        searchDebounceTimer = setTimeout(() => loadContent(true), 350);
    };
    contentSearchInput.onkeydown = (e) => {
        if (e.key === "Enter") {
            if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
            loadContent(true);
        }
    };
}

if (regexToggle) regexToggle.onchange = () => loadContent(true);
if (caseToggle) caseToggle.onchange = () => loadContent(true);
if (prevHitBtn) prevHitBtn.onclick = () => jumpHit(-1);
if (nextHitBtn) nextHitBtn.onclick = () => jumpHit(1);

if (refreshBtn) refreshBtn.onclick = () => loadContent(true);
if (autoRefreshToggle) autoRefreshToggle.onchange = () => setupAutoRefresh();
if (autoScrollToggle) autoScrollToggle.onchange = () => savePrefs();
if (filterHttpToggle) filterHttpToggle.onchange = () => { savePrefs(); loadContent(true); };
if (linesSelect) linesSelect.onchange = () => { savePrefs(); loadContent(true); };
if (highlightToggle) highlightToggle.onchange = () => { savePrefs(); renderEntries(); };
if (lineNumberToggle) lineNumberToggle.onchange = () => { savePrefs(); renderEntries(); };
if (timestampToggle) timestampToggle.onchange = () => { savePrefs(); renderEntries(); };
if (wrapToggle) wrapToggle.onchange = () => { applyPreClasses(); savePrefs(); };
if (fontSizeSelect) fontSizeSelect.onchange = () => { applyPreClasses(); savePrefs(); };

if (scrollTopBtn) scrollTopBtn.onclick = () => { logContainer.scrollTop = 0; };
if (scrollBottomBtn) scrollBottomBtn.onclick = () => { logContainer.scrollTop = logContainer.scrollHeight; };

if (copyLogBtn) {
    copyLogBtn.onclick = async () => {
        const text = currentEntries.map((e) => e.text).join("\n");
        if (!text) {
            showToast("当前没有可复制的日志内容");
            return;
        }
        try {
            await navigator.clipboard.writeText(text);
            showToast(`已复制 ${currentEntries.length} 行日志`);
        } catch (e) {
            const ta = document.createElement("textarea");
            ta.value = text;
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            document.body.removeChild(ta);
            showToast(`已复制 ${currentEntries.length} 行日志`);
        }
    };
}

if (downloadLogBtn) {
    downloadLogBtn.onclick = () => {
        if (!currentFolder || !currentFile) {
            showToast("请先选择日志文件");
            return;
        }
        const url = `/logapi/download?folder=${encodeURIComponent(currentFolder)}&file=${encodeURIComponent(currentFile)}`;
        window.open(url, "_blank");
    };
}

// 初始化
loadPrefs();
loadFolders();
setupAutoRefresh();
