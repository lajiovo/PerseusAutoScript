// --- 1. Theme Switcher Logic ---
const themeToggleBtn = document.getElementById('themeToggle');
const themeIcon = document.getElementById('themeIcon');
const htmlElem = document.documentElement;

function initTheme() {
    const savedTheme = localStorage.getItem('theme');
    if (savedTheme === 'dark' || (!savedTheme && window.matchMedia('(prefers-color-scheme: dark)').matches)) {
        htmlElem.classList.add('dark');
        if (themeIcon) themeIcon.className = 'fa-solid fa-sun text-amber-400 text-sm';
    } else {
        htmlElem.classList.remove('dark');
        if (themeIcon) themeIcon.className = 'fa-solid fa-moon text-slate-700 text-sm';
    }
}

if (themeToggleBtn) {
    themeToggleBtn.addEventListener('click', () => {
        if (htmlElem.classList.contains('dark')) {
            htmlElem.classList.remove('dark');
            localStorage.setItem('theme', 'light');
            if (themeIcon) themeIcon.className = 'fa-solid fa-moon text-slate-700 text-sm';
        } else {
            htmlElem.classList.add('dark');
            localStorage.setItem('theme', 'dark');
            if (themeIcon) themeIcon.className = 'fa-solid fa-sun text-amber-400 text-sm';
        }
    });
}

// --- 2. Open Mode Switcher (Current Tab vs New Tab) ---
let openInNewTab = localStorage.getItem('openInNewTab') === 'true';

function applyTargetMode() {
    const links = document.querySelectorAll('.service-link');
    const toggleIcon = document.getElementById('targetToggleIcon');
    const toggleText = document.getElementById('targetToggleText');

    links.forEach(link => {
        link.setAttribute('target', openInNewTab ? '_blank' : '_self');
    });

    if (toggleIcon && toggleText) {
        if (openInNewTab) {
            toggleIcon.className = 'fa-solid fa-arrow-up-right-from-square text-indigo-500';
            toggleText.textContent = '新标签页打开';
        } else {
            toggleIcon.className = 'fa-solid fa-arrow-right-to-bracket text-slate-400';
            toggleText.textContent = '当前页打开';
        }
    }
}

function toggleNewTabMode() {
    openInNewTab = !openInNewTab;
    localStorage.setItem('openInNewTab', openInNewTab);
    applyTargetMode();
    showToast(openInNewTab ? '已开启：在新标签页中打开访问' : '已恢复：在当前页直接跳转');
}

// --- 3. Live Clock Widget ---
function updateClock() {
    const clockText = document.getElementById('clockText');
    if (clockText) {
        const now = new Date();
        clockText.textContent = now.toLocaleTimeString('zh-CN', { hour12: false });
    }
}
setInterval(updateClock, 1000);
updateClock();

// --- 4. Copy to Clipboard & Toast ---
function copyToClipboard(text) {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    
    try {
        document.execCommand('copy');
        showToast('已复制地址: ' + text);
    } catch (err) {
        showToast('复制失败，请手动选择复制');
    } finally {
        document.body.removeChild(textarea);
    }
}

function showToast(message) {
    const toast = document.getElementById('toast');
    const toastMsg = document.getElementById('toastMsg');
    if (toast && toastMsg) {
        toastMsg.textContent = message;
        toast.classList.remove('translate-y-20', 'opacity-0');
        
        setTimeout(() => {
            toast.classList.add('translate-y-20', 'opacity-0');
        }, 2300);
    }
}

// --- 5. Fetch and Render Navigation from index.json with Fixed Color Cycle ---
const CARD_COLOR_THEMES = [
    {
        name: 'indigo',
        bg: 'bg-indigo-500/10 dark:bg-indigo-500/20',
        text: 'text-indigo-600 dark:text-indigo-400',
        badgeBg: 'bg-indigo-100 dark:bg-indigo-900/50',
        badgeText: 'text-indigo-600 dark:text-indigo-400',
        btnBg: 'bg-indigo-600 hover:bg-indigo-700 text-white',
        borderClass: 'border-l-2 border-l-indigo-500'
    },
    {
        name: 'purple',
        bg: 'bg-purple-500/10 dark:bg-purple-500/20',
        text: 'text-purple-600 dark:text-purple-400',
        badgeBg: 'bg-purple-100 dark:bg-purple-900/50',
        badgeText: 'text-purple-600 dark:text-purple-400',
        btnBg: 'bg-purple-600 hover:bg-purple-700 text-white',
        borderClass: 'border-l-2 border-l-purple-500'
    },
    {
        name: 'cyan',
        bg: 'bg-cyan-500/10 dark:bg-cyan-500/20',
        text: 'text-cyan-600 dark:text-cyan-400',
        badgeBg: 'bg-cyan-100 dark:bg-cyan-900/50',
        badgeText: 'text-cyan-600 dark:text-cyan-400',
        btnBg: 'bg-cyan-600 hover:bg-cyan-700 text-white',
        borderClass: 'border-l-2 border-l-cyan-500'
    },
    {
        name: 'emerald',
        bg: 'bg-emerald-500/10 dark:bg-emerald-500/20',
        text: 'text-emerald-600 dark:text-emerald-400',
        badgeBg: 'bg-emerald-100 dark:bg-emerald-900/50',
        badgeText: 'text-emerald-600 dark:text-emerald-400',
        btnBg: 'bg-emerald-600 hover:bg-emerald-700 text-white',
        borderClass: 'border-l-2 border-l-emerald-500'
    },
    {
        name: 'amber',
        bg: 'bg-amber-500/10 dark:bg-amber-500/20',
        text: 'text-amber-600 dark:text-amber-400',
        badgeBg: 'bg-amber-100 dark:bg-amber-900/50',
        badgeText: 'text-amber-600 dark:text-amber-400',
        btnBg: 'bg-amber-600 hover:bg-amber-700 text-white',
        borderClass: 'border-l-2 border-l-amber-500'
    },
    {
        name: 'rose',
        bg: 'bg-rose-500/10 dark:bg-rose-500/20',
        text: 'text-rose-600 dark:text-rose-400',
        badgeBg: 'bg-rose-100 dark:bg-rose-900/50',
        badgeText: 'text-rose-600 dark:text-rose-400',
        btnBg: 'bg-rose-600 hover:bg-rose-700 text-white',
        borderClass: 'border-l-2 border-l-rose-500'
    }
];

let serverIpCache = null;

async function fetchServerIp() {
    if (serverIpCache) return serverIpCache;
    try {
        const res = await fetch('/getip');
        if (res.ok) {
            const data = await res.json();
            if (data.ip) {
                serverIpCache = data.ip;
                return serverIpCache;
            }
        }
    } catch (e) {
        try {
            const res2 = await fetch('/main/getip');
            if (res2.ok) {
                const data2 = await res2.json();
                if (data2.ip) {
                    serverIpCache = data2.ip;
                    return serverIpCache;
                }
            }
        } catch (e2) {
            console.error('获取服务端 IP 失败:', e2);
        }
    }
    return null;
}

let statusLoaded = false;

async function loadStatusSectionContent() {
    if (statusLoaded) return;
    const sectionStatus = document.getElementById('section-status');
    try {
        const res = await fetch('status.html');
        if (res.ok) {
            const htmlText = await res.text();
            const parser = new DOMParser();
            const doc = parser.parseFromString(htmlText, 'text/html');
            const mainElem = doc.querySelector('main');
            
            if (sectionStatus) {
                if (mainElem) {
                    sectionStatus.innerHTML = mainElem.innerHTML;
                } else {
                    sectionStatus.innerHTML = doc.body.innerHTML;
                }
            }
            statusLoaded = true;

            if (typeof loadAllStatusData === 'function') {
                loadAllStatusData();
            }
        }
    } catch (e) {
        console.error('加载 status.html 失败:', e);
        if (sectionStatus) {
            sectionStatus.innerHTML = '<p class="text-xs text-rose-500 text-center py-6">加载状态页内容失败，请检查文件权限或网络。</p>';
        }
    }
}

let currentSectionsData = [];
let cachedServerIp = null;

function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

async function fetchNavigationData() {
    // 优先从自定义服务端接口 /main/custom/index 获取（读取 servercache）
    try {
        const res = await fetch('/main/custom/index', { cache: 'no-store' });
        if (res.ok) {
            const json = await res.json();
            if (Array.isArray(json)) return json;
            if (json && json.status === 'ok' && Array.isArray(json.data)) {
                return json.data;
            }
        }
    } catch (e) {
        console.warn('请求 /main/custom/index 失败，回退到本地 index.json:', e);
    }

    // 回退到本地静态 ./index.json
    const fallbackRes = await fetch('./index.json', { cache: 'no-store' });
    if (!fallbackRes.ok) throw new Error('Failed to load index.json');
    return await fallbackRes.json();
}

function buildSectionsHtml(sections, serverIp, options = {}) {
    const isPreview = Boolean(options.isPreview);
    let sectionsHtml = '';

    sections.forEach(sec => {
        if (sec.type === 'status') {
            if (isPreview) {
                sectionsHtml += `
                    <section class="region-section space-y-3">
                        <div class="flex items-center gap-2">
                            <span class="w-2 h-2 rounded-full bg-indigo-500 animate-pulse"></span>
                            <h2 class="text-sm font-bold text-slate-800 dark:text-slate-100">${escapeHtml(sec.name)}</h2>
                            <span class="text-[10px] text-indigo-500 bg-indigo-500/10 px-2 py-0.5 rounded-full">status</span>
                        </div>
                        <div class="glass-panel rounded-2xl p-6 text-center text-xs text-slate-500 dark:text-slate-400 border border-dashed border-indigo-500/30">
                            <i class="fa-solid fa-chart-line text-indigo-500 text-lg mb-2 block"></i>
                            内置系统状态监控区（实际页面将动态加载 status.html）
                        </div>
                    </section>
                `;
            } else {
                sectionsHtml += `
                    <section id="section-status" class="region-section space-y-6 hidden">
                        <div class="flex justify-center items-center py-20">
                            <div class="flex items-center gap-2 text-slate-400 text-sm">
                                <i class="fa-solid fa-circle-notch fa-spin text-indigo-500"></i> 正在加载状态区内容...
                            </div>
                        </div>
                    </section>
                `;
            }
        } else if (sec.type === 'grid-local') {
            sectionsHtml += `
                <section ${isPreview ? '' : `id="section-${escapeHtml(sec.id)}"`} class="region-section space-y-3.5 pt-1">
                    <div class="flex items-center justify-between">
                        <div class="flex items-center gap-2.5">
                            <span class="w-2 h-2 rounded-full bg-cyan-500 shadow-[0_0_8px_rgba(6,182,212,0.8)] animate-pulse"></span>
                            <h2 class="text-base font-bold tracking-tight text-slate-800 dark:text-slate-100">${escapeHtml(sec.name)}</h2>
                            <span class="text-[10px] font-mono font-medium text-cyan-600 dark:text-cyan-300 bg-cyan-500/10 border border-cyan-500/20 px-2 py-0.5 rounded-full">IP:Port</span>
                        </div>
                    </div>
                    <div class="grid grid-cols-1 sm:grid-cols-2 ${isPreview ? 'xl:grid-cols-2' : 'lg:grid-cols-4'} gap-4">
            `;
            if (sec.cards && sec.cards.length > 0) {
                sec.cards.forEach((card, index) => {
                    const theme = CARD_COLOR_THEMES[index % CARD_COLOR_THEMES.length];

                    let displayIp = card.ip;
                    let displayUrl = card.url;
                    let displayCopyUrl = card.copyUrl || card.url;

                    if (serverIp) {
                        let targetPort = card.port ? card.port.replace(':', '') : '';
                        if (!targetPort && displayUrl) {
                            try {
                                const parsed = new URL(displayUrl, window.location.origin);
                                if (parsed.port) targetPort = parsed.port;
                            } catch (e) {}
                        }
                        if (!targetPort) targetPort = window.location.port || '80';

                        let pathPart = '/';
                        if (displayUrl) {
                            try {
                                const parsed = new URL(displayUrl, window.location.origin);
                                pathPart = parsed.pathname + parsed.search + parsed.hash;
                            } catch (e) {
                                pathPart = displayUrl;
                                if (!pathPart.startsWith('/')) pathPart = '/' + pathPart;
                            }
                        }
                        displayUrl = `http://${serverIp}:${targetPort}${pathPart}`;

                        let copyPathPart = pathPart;
                        if (displayCopyUrl) {
                            try {
                                const parsedCopy = new URL(displayCopyUrl, window.location.origin);
                                copyPathPart = parsedCopy.pathname + parsedCopy.search + parsedCopy.hash;
                            } catch (e) {
                                copyPathPart = displayCopyUrl;
                                if (!copyPathPart.startsWith('/')) copyPathPart = '/' + copyPathPart;
                            }
                        }
                        displayCopyUrl = `http://${serverIp}:${targetPort}${copyPathPart}`;
                        displayIp = `${serverIp}:${targetPort}`;
                    }

                    const borderClass = card.borderColor ? `border-l-2 border-l-${card.borderColor}-500` : theme.borderClass;
                    sectionsHtml += `
                        <div class="service-card glass-panel rounded-2xl p-4 card-hover relative group flex flex-col justify-between overflow-hidden ${borderClass}">
                            <div class="card-glow-overlay"></div>
                            <div class="relative z-10">
                                <div class="flex items-center justify-between mb-3">
                                    <div class="card-icon-glow w-9 h-9 rounded-xl ${theme.bg} ${theme.text} flex items-center justify-center text-sm ring-1 ring-white/15 group-hover:scale-110 transition-transform duration-300">
                                        <i class="${escapeHtml(card.icon || 'fa-solid fa-link')}"></i>
                                    </div>
                                    <span class="text-[11px] font-mono font-bold text-slate-500 dark:text-slate-300 bg-slate-200/60 dark:bg-slate-800/80 px-2 py-0.5 rounded-lg border border-slate-300/40 dark:border-slate-700/60">${escapeHtml(card.port || '')}</span>
                                </div>
                                <h3 class="font-bold text-slate-900 dark:text-white text-sm mb-0.5 group-hover:text-indigo-500 dark:group-hover:text-indigo-300 transition-colors">${escapeHtml(card.title)}</h3>
                                <p class="text-[11px] font-mono text-slate-500 dark:text-slate-400 mb-3 truncate">${escapeHtml(displayIp || card.ip || '')}</p>
                            </div>
                            <div class="relative z-10 pt-2.5 border-t border-slate-200/60 dark:border-slate-800/80 flex items-center justify-between">
                                <button type="button" onclick="copyToClipboard('${escapeHtml(displayCopyUrl || '')}')" class="text-[11px] text-slate-400 hover:text-indigo-500 dark:hover:text-cyan-400 transition-colors flex items-center gap-1">
                                    <i class="fa-regular fa-copy"></i> 复制
                                </button>
                                <a href="${escapeHtml(displayUrl || '#')}" target="_self" class="service-link inline-flex items-center gap-1 text-[11px] font-semibold ${theme.text} bg-slate-100/80 dark:bg-slate-900/80 hover:bg-indigo-500 hover:text-white dark:hover:bg-indigo-500 border border-slate-200/80 dark:border-slate-700/60 px-2.5 py-1 rounded-lg transition-all">
                                    直连 <i class="fa-solid fa-chevron-right text-[8px] group-hover:translate-x-0.5 transition-transform"></i>
                                </a>
                            </div>
                        </div>
                    `;
                });
            }
            sectionsHtml += `</div></section>`;
        } else {
            sectionsHtml += `
                <section ${isPreview ? '' : `id="section-${escapeHtml(sec.id)}"`} class="region-section space-y-3.5">
                    <div class="flex items-center justify-between">
                        <div class="flex items-center gap-2.5">
                            <span class="w-2 h-2 rounded-full bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.8)] animate-pulse"></span>
                            <h2 class="text-base font-bold tracking-tight text-slate-800 dark:text-slate-100">${escapeHtml(sec.name)}访问区域</h2>
                            <span class="text-[10px] font-medium text-emerald-600 dark:text-emerald-300 bg-emerald-500/10 border border-emerald-500/20 px-2 py-0.5 rounded-full">反向代理</span>
                        </div>
                    </div>

                    ${sec.id === 'proxy' && !isPreview ? `
                    <div class="glass-panel rounded-2xl p-5 mb-4 shadow-lg border border-indigo-500/25 relative overflow-hidden">
                        <div class="flex items-center justify-between mb-3 pb-2 border-b border-slate-200/60 dark:border-slate-800/80">
                            <div class="flex items-center gap-2.5">
                                <div class="w-8 h-8 rounded-xl bg-gradient-to-tr from-indigo-500/20 to-purple-500/20 text-indigo-600 dark:text-indigo-400 flex items-center justify-center text-sm ring-1 ring-indigo-500/20">
                                    <i class="fa-solid fa-chart-pie"></i>
                                </div>
                                <h3 class="font-bold text-slate-900 dark:text-white text-sm sm:text-base">系统服务与仪表盘状态实时监控</h3>
                            </div>
                            <button onclick="loadIndexSystemStatusAndDashboard()" class="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 dark:text-indigo-300 bg-indigo-500/10 hover:bg-indigo-500/20 border border-indigo-500/20 px-3 py-1.5 rounded-xl transition-all shadow-sm">
                                <i class="fa-solid fa-rotate"></i> 刷新数据
                            </button>
                        </div>

                        <div id="indexServiceStatus" class="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-4">
                            <div class="bg-slate-100/60 dark:bg-slate-900/60 p-3 rounded-xl border border-slate-200/60 dark:border-slate-800 flex items-center justify-between">
                                <span class="text-xs text-slate-500 dark:text-slate-400 font-medium">系统服务状态</span>
                                <span class="text-xs font-bold px-2 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-300">检查中...</span>
                            </div>
                        </div>

                        <div class="bg-slate-100/50 dark:bg-slate-900/50 p-4 rounded-xl border border-indigo-500/20">
                            <div class="flex items-center justify-between mb-3 pb-2 border-b border-slate-200/60 dark:border-slate-800/80">
                                <h4 class="font-bold text-xs uppercase tracking-wider text-indigo-600 dark:text-indigo-400 flex items-center gap-1.5">
                                    <i class="fa-solid fa-chart-line"></i> 综合统计监控
                                </h4>
                                <span id="statsUpdatedTime" class="text-[10px] text-slate-400 font-mono">实时更新中</span>
                            </div>
                            <div id="indexStatisticsContainer" class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3 text-center">
                                <div class="bg-white/70 dark:bg-slate-800/70 p-2.5 rounded-lg border border-slate-200/50 dark:border-slate-700/50">
                                    <div class="text-[10px] text-slate-500 dark:text-slate-400 mb-1">统计加载中</div>
                                    <div class="font-bold text-indigo-600 dark:text-indigo-400 text-sm">--</div>
                                </div>
                            </div>
                        </div>
                    </div>
                    ` : ''}

                    <div class="grid grid-cols-1 sm:grid-cols-2 ${isPreview ? 'xl:grid-cols-2' : 'lg:grid-cols-3'} gap-4">
            `;

            if (sec.cards && sec.cards.length > 0) {
                sec.cards.forEach((card, index) => {
                    const theme = CARD_COLOR_THEMES[index % CARD_COLOR_THEMES.length];
                    const borderClass = card.borderColor ? `border-l-2 border-l-${card.borderColor}-500` : theme.borderClass;
                    sectionsHtml += `
                        <div class="service-card glass-panel rounded-2xl p-4 card-hover relative group flex flex-col justify-between overflow-hidden ${borderClass}">
                            <div class="card-glow-overlay"></div>
                            <div class="relative z-10">
                                <div class="flex items-center justify-between mb-3">
                                    <div class="card-icon-glow w-10 h-10 rounded-xl ${theme.bg} ${theme.text} flex items-center justify-center text-base ring-1 ring-white/15 group-hover:scale-110 transition-transform duration-300">
                                        <i class="${escapeHtml(card.icon || 'fa-solid fa-server')}"></i>
                                    </div>
                                    <span class="text-[10px] font-bold uppercase tracking-wider ${theme.badgeText} ${theme.badgeBg} px-2 py-0.5 rounded-lg border border-current/15">${escapeHtml(card.tag || '')}</span>
                                </div>
                                <h3 class="font-bold text-slate-900 dark:text-white text-sm mb-1 group-hover:text-indigo-500 dark:group-hover:text-indigo-300 transition-colors">${escapeHtml(card.title)}</h3>
                                <p class="text-xs text-slate-500 dark:text-slate-400 mb-3 line-clamp-2">${escapeHtml(card.description || '')}</p>
                            </div>
                            <div class="relative z-10 pt-2.5 border-t border-slate-200/60 dark:border-slate-800/80 flex items-center justify-between gap-2">
                                <code class="text-[10px] text-slate-400 truncate max-w-[130px] font-mono">${escapeHtml(card.code || '')}</code>
                                <a href="${escapeHtml(card.url || '#')}" target="_self" class="service-link inline-flex items-center gap-1 text-[11px] font-semibold ${theme.btnBg} px-3 py-1 rounded-lg transition-all shadow-sm">
                                    访问 <i class="fa-solid fa-chevron-right text-[9px] group-hover:translate-x-0.5 transition-transform"></i>
                                </a>
                            </div>
                        </div>
                    `;
                });
            }
            sectionsHtml += `</div></section>`;
        }
    });

    return sectionsHtml;
}

function renderNavigation(sections, serverIp) {
    const categoryNav = document.getElementById('categoryNav');
    const sideNavLinks = document.getElementById('sideNavLinks');
    const dynamicContainer = document.getElementById('dynamicSectionsContainer');
    currentSectionsData = Array.isArray(sections) ? sections : [];
    statusLoaded = false;

    // 1. 构建顶部选项卡按钮 & 侧边导航栏链接
    let navHtml = `<button class="tab-btn active text-indigo-600 dark:text-indigo-400 font-semibold border-b-2 border-indigo-600 dark:border-indigo-400 pb-2 text-xs sm:text-sm px-2" data-target="all">全部区域</button>`;
    let sideHtml = `
        <button class="side-nav-item active w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-semibold transition-all" data-target="all">
            <i class="fa-solid fa-layer-group w-4 text-center"></i>
            <span class="side-nav-label truncate">全部区域</span>
        </button>
    `;

    currentSectionsData.forEach(sec => {
        const iconHtml = sec.icon ? `<i class="${escapeHtml(sec.icon)}"></i>` : '';
        navHtml += `<button class="tab-btn text-slate-500 dark:text-slate-400 font-medium hover:text-slate-700 dark:hover:text-slate-200 pb-2 text-xs sm:text-sm px-2 flex items-center gap-1.5" data-target="${escapeHtml(sec.id)}">${iconHtml}${escapeHtml(sec.name)}</button>`;
        sideHtml += `
            <button class="side-nav-item w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-200/60 dark:hover:bg-slate-800/60 transition-all" data-target="${escapeHtml(sec.id)}">
                <span class="flex items-center gap-2.5 min-w-0">
                    <i class="${escapeHtml(sec.icon || 'fa-solid fa-folder')} w-4 text-center"></i>
                    <span class="side-nav-label truncate">${escapeHtml(sec.name)}</span>
                </span>
                ${Array.isArray(sec.cards) ? `<span class="side-nav-label text-[10px] font-mono px-1.5 py-0.5 rounded-md bg-slate-200/70 dark:bg-slate-800 text-slate-500 dark:text-slate-400">${sec.cards.length}</span>` : ''}
            </button>
        `;
    });
    if (categoryNav) categoryNav.innerHTML = navHtml;
    if (sideNavLinks) sideNavLinks.innerHTML = sideHtml;

    // 2. 构建各板块内容
    dynamicContainer.innerHTML = buildSectionsHtml(currentSectionsData, serverIp, { isPreview: false });

    // 3. 绑定动态生成的选项卡 & 侧边栏点击事件
    bindTabEvents();

    // 4. 应用打开目标模式 (当前页/新标签页)
    applyTargetMode();

    // 5. 若包含状态区块，立即刷新一次首页状态面板
    if (typeof loadIndexSystemStatusAndDashboard === 'function') {
        loadIndexSystemStatusAndDashboard();
    }
}

async function initNavigation() {
    const dynamicContainer = document.getElementById('dynamicSectionsContainer');

    try {
        const [sections, serverIp] = await Promise.all([
            fetchNavigationData(),
            fetchServerIp()
        ]);
        cachedServerIp = serverIp;
        renderNavigation(sections, serverIp);
    } catch (e) {
        console.error('加载主页导航配置失败:', e);
        dynamicContainer.innerHTML = `<p class="text-xs text-rose-500 text-center py-10">加载主页导航配置失败，请检查服务端接口或 index.json 格式。</p>`;
    }
}

function switchActiveTarget(target) {
    const tabBtns = document.querySelectorAll('.tab-btn[data-target]');
    const sideBtns = document.querySelectorAll('.side-nav-item[data-target]');

    tabBtns.forEach(b => {
        if (b.dataset.target === target) {
            b.classList.add('active', 'text-indigo-600', 'dark:text-indigo-400', 'font-semibold', 'border-b-2', 'border-indigo-600', 'dark:border-indigo-400');
            b.classList.remove('text-slate-500', 'dark:text-slate-400', 'font-medium');
        } else {
            b.classList.remove('active', 'text-indigo-600', 'dark:text-indigo-400', 'font-semibold', 'border-b-2', 'border-indigo-600', 'dark:border-indigo-400');
            b.classList.add('text-slate-500', 'dark:text-slate-400', 'font-medium');
        }
    });

    sideBtns.forEach(b => {
        if (b.dataset.target === target) {
            b.classList.add('active');
        } else {
            b.classList.remove('active');
        }
    });

    const allSections = document.querySelectorAll('#dynamicSectionsContainer .region-section');
    allSections.forEach(sec => {
        if (target === 'all') {
            sec.classList.remove('hidden');
        } else {
            if (sec.id === 'section-' + target) {
                sec.classList.remove('hidden');
            } else {
                sec.classList.add('hidden');
            }
        }
    });

    if (target === 'status' || target === 'all') {
        loadStatusSectionContent().then(() => {
            if (typeof loadAllStatusData === 'function') {
                loadAllStatusData();
            }
        });
    }
}

function bindTabEvents() {
    const tabBtns = document.querySelectorAll('.tab-btn[data-target]');
    const sideBtns = document.querySelectorAll('.side-nav-item[data-target]');

    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => switchActiveTarget(btn.dataset.target));
    });

    sideBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            switchActiveTarget(btn.dataset.target);
            closeMobileSidebar();
        });
    });
}

function toggleMobileSidebar() {
    const sideNav = document.getElementById('sideNav');
    const backdrop = document.getElementById('sideNavBackdrop');
    if (!sideNav || !backdrop) return;
    const isClosed = sideNav.classList.contains('-translate-x-full');
    if (isClosed) {
        sideNav.classList.remove('-translate-x-full');
        backdrop.classList.remove('hidden');
    } else {
        closeMobileSidebar();
    }
}

function closeMobileSidebar() {
    const sideNav = document.getElementById('sideNav');
    const backdrop = document.getElementById('sideNavBackdrop');
    if (!sideNav || !backdrop) return;
    sideNav.classList.add('-translate-x-full');
    backdrop.classList.add('hidden');
}

function toggleSidebarCollapse() {
    const sideNav = document.getElementById('sideNav');
    const icon = document.getElementById('sidebarCollapseIcon');
    if (!sideNav) return;
    const collapsed = sideNav.classList.toggle('collapsed');
    if (icon) {
        icon.className = collapsed ? 'fa-solid fa-angles-right text-xs' : 'fa-solid fa-angles-left text-xs';
    }
}

// Initialize theme, target mode and navigation on page load
initTheme();
applyTargetMode();
initNavigation();

// 全局缓存配置数据（首页）
let indexStatusConfigCache = null;

async function fetchIndexStatusConfig() {
    if (indexStatusConfigCache) return indexStatusConfigCache;
    try {
        const res = await fetch('/main/stats/config');
        if (res.ok) {
            const json = await res.json();
            if (json.status === 'ok' && json.config) {
                indexStatusConfigCache = json.config;
                return indexStatusConfigCache;
            }
        }
    } catch (e) {
        console.error('获取首页状态配置失败:', e);
    }
    return null;
}

// 颜色自动分配方案（首页）
const INDEX_PALETTE_THEMES = [
    { text: 'text-indigo-600 dark:text-indigo-400', bg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-emerald-600 dark:text-emerald-400', bg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-purple-600 dark:text-purple-400', bg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-cyan-600 dark:text-cyan-400', bg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-blue-600 dark:text-blue-400', bg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-amber-600 dark:text-amber-400', bg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-pink-600 dark:text-pink-400', bg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' }
];

// --- 6. Load System Status and Dashboard on Index ---
async function loadIndexSystemStatusAndDashboard() {
    if (typeof loadUnifiedStatusAndStats === 'function') {
        await loadUnifiedStatusAndStats({
            serviceContainerId: 'indexServiceStatus',
            statsContainerId: 'indexStatisticsContainer',
            badgeStyleMode: 'index'
        });
    }
}

loadIndexSystemStatusAndDashboard();
// 每隔5秒自动刷新
setInterval(loadIndexSystemStatusAndDashboard, 5000);

// --- 7. Custom Homepage Editor Modal Logic (Fullscreen + Live Preview) ---
let editorDraftSections = [];
let editorSelectedSectionIdx = 0;
let editorMode = 'visual';
let editorIsFullscreen = false;
let editorPreviewVisible = true;

function applyEditorLayoutState() {
    const modal = document.getElementById('customEditorModal');
    const dialog = document.getElementById('customEditorDialog');
    const fsIcon = document.getElementById('editorFullscreenIcon');
    const fsText = document.getElementById('editorFullscreenText');
    const previewPane = document.getElementById('customEditorPreviewPane');
    const previewBtn = document.getElementById('editorPreviewToggleBtn');

    if (dialog && modal) {
        if (editorIsFullscreen) {
            modal.classList.remove('p-4');
            dialog.classList.remove('max-w-5xl', 'max-h-[90vh]', 'rounded-2xl');
            dialog.classList.add('w-screen', 'h-screen', 'max-w-none', 'max-h-none', 'rounded-none');
            if (fsIcon) fsIcon.className = 'fa-solid fa-compress text-xs';
            if (fsText) fsText.textContent = '退出全屏';
        } else {
            modal.classList.add('p-4');
            dialog.classList.add('max-w-5xl', 'max-h-[90vh]', 'rounded-2xl');
            dialog.classList.remove('w-screen', 'h-screen', 'max-w-none', 'max-h-none', 'rounded-none');
            if (fsIcon) fsIcon.className = 'fa-solid fa-expand text-xs';
            if (fsText) fsText.textContent = '全屏';
        }
    }

    if (previewPane && previewBtn) {
        if (editorPreviewVisible) {
            previewPane.classList.remove('hidden');
            previewBtn.classList.add('bg-cyan-500/25', 'ring-1', 'ring-cyan-500/40');
        } else {
            previewPane.classList.add('hidden');
            previewBtn.classList.remove('bg-cyan-500/25', 'ring-1', 'ring-cyan-500/40');
        }
    }
}

function toggleCustomEditorFullscreen() {
    editorIsFullscreen = !editorIsFullscreen;
    if (editorIsFullscreen) {
        editorPreviewVisible = true;
    }
    applyEditorLayoutState();
    renderCustomPreview();
}

function toggleCustomPreviewPane() {
    editorPreviewVisible = !editorPreviewVisible;
    applyEditorLayoutState();
    if (editorPreviewVisible) {
        renderCustomPreview();
    }
}

function renderCustomPreview(sectionsOverride = null) {
    if (!editorPreviewVisible) return;
    const previewContent = document.getElementById('customEditorPreviewContent');
    const statsBadge = document.getElementById('previewStatsBadge');
    if (!previewContent) return;

    const data = Array.isArray(sectionsOverride) ? sectionsOverride : editorDraftSections;
    const totalCards = data.reduce((sum, s) => sum + (Array.isArray(s.cards) ? s.cards.length : 0), 0);
    if (statsBadge) {
        statsBadge.textContent = `${data.length} 区域 · ${totalCards} 卡片`;
    }

    if (!data.length) {
        previewContent.innerHTML = '<div class="text-xs text-slate-400 text-center py-12">暂无区域可预览</div>';
        return;
    }

    previewContent.innerHTML = buildSectionsHtml(data, cachedServerIp, { isPreview: true });
    // 防止预览区内链接直接跳走当前编辑会话
    previewContent.querySelectorAll('a.service-link').forEach(a => {
        a.setAttribute('target', '_blank');
    });
}

function onCustomJsonInput() {
    const textarea = document.getElementById('customJsonTextarea');
    if (!textarea) return;
    try {
        const parsed = JSON.parse(textarea.value);
        if (Array.isArray(parsed)) {
            editorDraftSections = parsed;
            renderCustomPreview(parsed);
        }
    } catch (e) {
        // 输入过程中 JSON 暂时不完整时忽略，保持上一次有效预览
    }
}

function openCustomEditor(startFullscreen = false) {
    const modal = document.getElementById('customEditorModal');
    if (!modal) return;
    editorDraftSections = JSON.parse(JSON.stringify(currentSectionsData || []));
    editorSelectedSectionIdx = 0;
    editorIsFullscreen = Boolean(startFullscreen);
    editorPreviewVisible = true;
    applyEditorLayoutState();
    switchCustomEditorMode('visual');
    renderCustomPreview();
    modal.classList.remove('hidden');
    modal.classList.add('flex');
}

function closeCustomEditor() {
    const modal = document.getElementById('customEditorModal');
    if (!modal) return;
    editorIsFullscreen = false;
    applyEditorLayoutState();
    modal.classList.add('hidden');
    modal.classList.remove('flex');
}

function switchCustomEditorMode(mode) {
    const visualPane = document.getElementById('customEditorVisualPane');
    const jsonPane = document.getElementById('customEditorJsonPane');
    const visualBtn = document.getElementById('editorModeVisualBtn');
    const jsonBtn = document.getElementById('editorModeJsonBtn');
    const textarea = document.getElementById('customJsonTextarea');

    if (mode === 'json') {
        if (textarea) {
            textarea.value = JSON.stringify(editorDraftSections, null, 4);
        }
        visualPane?.classList.add('hidden');
        jsonPane?.classList.remove('hidden');
        visualBtn?.classList.remove('bg-white', 'dark:bg-slate-700', 'text-indigo-600', 'dark:text-indigo-300', 'shadow-sm');
        visualBtn?.classList.add('text-slate-600', 'dark:text-slate-400');
        jsonBtn?.classList.add('bg-white', 'dark:bg-slate-700', 'text-indigo-600', 'dark:text-indigo-300', 'shadow-sm');
        jsonBtn?.classList.remove('text-slate-600', 'dark:text-slate-400');
        editorMode = 'json';
    } else {
        if (editorMode === 'json' && textarea) {
            try {
                const parsed = JSON.parse(textarea.value);
                if (Array.isArray(parsed)) {
                    editorDraftSections = parsed;
                    if (editorSelectedSectionIdx >= editorDraftSections.length) {
                        editorSelectedSectionIdx = Math.max(0, editorDraftSections.length - 1);
                    }
                } else {
                    showToast('JSON 必须为数组格式，已保留原可视化数据');
                }
            } catch (e) {
                showToast('JSON 语法有误，请先修正');
                return;
            }
        }
        jsonPane?.classList.add('hidden');
        visualPane?.classList.remove('hidden');
        jsonBtn?.classList.remove('bg-white', 'dark:bg-slate-700', 'text-indigo-600', 'dark:text-indigo-300', 'shadow-sm');
        jsonBtn?.classList.add('text-slate-600', 'dark:text-slate-400');
        visualBtn?.classList.add('bg-white', 'dark:bg-slate-700', 'text-indigo-600', 'dark:text-indigo-300', 'shadow-sm');
        visualBtn?.classList.remove('text-slate-600', 'dark:text-slate-400');
        editorMode = 'visual';
        renderEditorSections();
    }
}

function formatCustomJsonTextarea() {
    const textarea = document.getElementById('customJsonTextarea');
    if (!textarea) return;
    try {
        const parsed = JSON.parse(textarea.value);
        textarea.value = JSON.stringify(parsed, null, 4);
        showToast('JSON 已格式化');
    } catch (e) {
        showToast('JSON 格式错误: ' + e.message);
    }
}

function renderEditorSections() {
    const tabsEl = document.getElementById('editorSectionTabs');
    const detailEl = document.getElementById('editorSectionDetail');
    if (!tabsEl || !detailEl) return;

    if (!editorDraftSections.length) {
        tabsEl.innerHTML = '<span class="text-xs text-slate-400">暂无区域，请点击右侧“新增区域”</span>';
        detailEl.innerHTML = '';
        return;
    }

    if (editorSelectedSectionIdx >= editorDraftSections.length) {
        editorSelectedSectionIdx = editorDraftSections.length - 1;
    }

    tabsEl.innerHTML = editorDraftSections.map((sec, idx) => {
        const active = idx === editorSelectedSectionIdx;
        return `
            <button onclick="selectEditorSection(${idx})" class="px-2.5 py-1.5 rounded-lg text-xs font-medium transition-all flex items-center gap-1.5 ${
                active
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'bg-slate-200/60 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-300/60 dark:hover:bg-slate-700'
            }">
                <i class="${escapeHtml(sec.icon || 'fa-solid fa-folder')}"></i>
                <span>${escapeHtml(sec.name || sec.id)}</span>
            </button>
        `;
    }).join('');

    const sec = editorDraftSections[editorSelectedSectionIdx];
    const secType = sec.type || 'grid';
    const cards = Array.isArray(sec.cards) ? sec.cards : [];

    let cardsHtml = '';
    if (secType !== 'status') {
        cardsHtml = `
            <div class="space-y-2.5">
                <div class="flex items-center justify-between">
                    <h4 class="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">卡片列表 (${cards.length})</h4>
                    <button onclick="addCustomCard(${editorSelectedSectionIdx})" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/25 transition-colors">
                        <i class="fa-solid fa-plus"></i> 添加卡片
                    </button>
                </div>
                <div class="space-y-2.5">
                    ${cards.map((card, cIdx) => {
                        if (secType === 'grid-local') {
                            return `
                                <div class="p-3 rounded-xl bg-slate-100/70 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/60 space-y-2">
                                    <div class="flex items-center justify-between">
                                        <span class="text-xs font-semibold text-slate-700 dark:text-slate-200">#${cIdx + 1} ${escapeHtml(card.title || '未命名')}</span>
                                        <div class="flex items-center gap-1">
                                            <button onclick="moveCustomCard(${editorSelectedSectionIdx}, ${cIdx}, -1)" class="p-1 text-slate-400 hover:text-indigo-500" title="上移"><i class="fa-solid fa-arrow-up text-xs"></i></button>
                                            <button onclick="moveCustomCard(${editorSelectedSectionIdx}, ${cIdx}, 1)" class="p-1 text-slate-400 hover:text-indigo-500" title="下移"><i class="fa-solid fa-arrow-down text-xs"></i></button>
                                            <button onclick="deleteCustomCard(${editorSelectedSectionIdx}, ${cIdx})" class="p-1 text-slate-400 hover:text-rose-500" title="删除"><i class="fa-solid fa-trash text-xs"></i></button>
                                        </div>
                                    </div>
                                    <div class="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
                                        <input type="text" placeholder="标题" value="${escapeHtml(card.title || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'title', this.value)" class="editor-input">
                                        <input type="text" placeholder="端口 (如 :8080)" value="${escapeHtml(card.port || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'port', this.value)" class="editor-input">
                                        <input type="text" placeholder="IP:Port" value="${escapeHtml(card.ip || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'ip', this.value)" class="editor-input">
                                        <input type="text" placeholder="跳转 URL" value="${escapeHtml(card.url || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'url', this.value)" class="editor-input">
                                        <input type="text" placeholder="复制 URL" value="${escapeHtml(card.copyUrl || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'copyUrl', this.value)" class="editor-input">
                                        <input type="text" placeholder="图标 class" value="${escapeHtml(card.icon || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'icon', this.value)" class="editor-input">
                                    </div>
                                </div>
                            `;
                        }
                        return `
                            <div class="p-3 rounded-xl bg-slate-100/70 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/60 space-y-2">
                                <div class="flex items-center justify-between">
                                    <span class="text-xs font-semibold text-slate-700 dark:text-slate-200">#${cIdx + 1} ${escapeHtml(card.title || '未命名')}</span>
                                    <div class="flex items-center gap-1">
                                        <button onclick="moveCustomCard(${editorSelectedSectionIdx}, ${cIdx}, -1)" class="p-1 text-slate-400 hover:text-indigo-500" title="上移"><i class="fa-solid fa-arrow-up text-xs"></i></button>
                                        <button onclick="moveCustomCard(${editorSelectedSectionIdx}, ${cIdx}, 1)" class="p-1 text-slate-400 hover:text-indigo-500" title="下移"><i class="fa-solid fa-arrow-down text-xs"></i></button>
                                        <button onclick="deleteCustomCard(${editorSelectedSectionIdx}, ${cIdx})" class="p-1 text-slate-400 hover:text-rose-500" title="删除"><i class="fa-solid fa-trash text-xs"></i></button>
                                    </div>
                                </div>
                                <div class="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
                                    <input type="text" placeholder="标题" value="${escapeHtml(card.title || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'title', this.value)" class="editor-input">
                                    <input type="text" placeholder="标签 (Tag)" value="${escapeHtml(card.tag || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'tag', this.value)" class="editor-input">
                                    <input type="text" placeholder="描述" value="${escapeHtml(card.description || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'description', this.value)" class="editor-input">
                                    <input type="text" placeholder="跳转 URL" value="${escapeHtml(card.url || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'url', this.value)" class="editor-input">
                                    <input type="text" placeholder="展示路径 (code)" value="${escapeHtml(card.code || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'code', this.value)" class="editor-input">
                                    <input type="text" placeholder="图标 class" value="${escapeHtml(card.icon || '')}" oninput="updateCardField(${editorSelectedSectionIdx}, ${cIdx}, 'icon', this.value)" class="editor-input">
                                </div>
                            </div>
                        `;
                    }).join('')}
                </div>
            </div>
        `;
    } else {
        cardsHtml = `<p class="text-xs text-slate-400 py-3">此区域为内置状态监控区（type: status），无需配置卡片。</p>`;
    }

    detailEl.innerHTML = `
        <div class="p-3.5 rounded-xl bg-slate-100/60 dark:bg-slate-900/50 border border-slate-200/70 dark:border-slate-800 space-y-3">
            <div class="flex items-center justify-between">
                <h4 class="text-xs font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">区域属性</h4>
                <div class="flex items-center gap-1.5">
                    <button onclick="moveCustomSection(${editorSelectedSectionIdx}, -1)" class="px-2 py-1 rounded text-xs text-slate-500 hover:bg-slate-200/60 dark:hover:bg-slate-800" title="左移"><i class="fa-solid fa-arrow-left"></i></button>
                    <button onclick="moveCustomSection(${editorSelectedSectionIdx}, 1)" class="px-2 py-1 rounded text-xs text-slate-500 hover:bg-slate-200/60 dark:hover:bg-slate-800" title="右移"><i class="fa-solid fa-arrow-right"></i></button>
                    <button onclick="deleteCustomSection(${editorSelectedSectionIdx})" class="px-2 py-1 rounded text-xs text-rose-500 hover:bg-rose-500/10" title="删除区域"><i class="fa-solid fa-trash"></i> 删除区域</button>
                </div>
            </div>
            <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                <input type="text" placeholder="区域 ID (唯一英文)" value="${escapeHtml(sec.id || '')}" oninput="updateSectionField(${editorSelectedSectionIdx}, 'id', this.value)" class="editor-input">
                <input type="text" placeholder="区域名称" value="${escapeHtml(sec.name || '')}" oninput="updateSectionField(${editorSelectedSectionIdx}, 'name', this.value)" class="editor-input">
                <input type="text" placeholder="图标 class" value="${escapeHtml(sec.icon || '')}" oninput="updateSectionField(${editorSelectedSectionIdx}, 'icon', this.value)" class="editor-input">
                <select onchange="updateSectionField(${editorSelectedSectionIdx}, 'type', this.value)" class="editor-input">
                    <option value="grid" ${secType === 'grid' ? 'selected' : ''}>标准网格 (grid)</option>
                    <option value="grid-local" ${secType === 'grid-local' ? 'selected' : ''}>局域网 (grid-local)</option>
                    <option value="status" ${secType === 'status' ? 'selected' : ''}>状态区 (status)</option>
                </select>
            </div>
        </div>
        ${cardsHtml}
    `;
}

function selectEditorSection(idx) {
    editorSelectedSectionIdx = idx;
    renderEditorSections();
}

function updateSectionField(secIdx, field, val) {
    if (!editorDraftSections[secIdx]) return;
    editorDraftSections[secIdx][field] = val;
    if (field === 'type') {
        if (val !== 'status' && !Array.isArray(editorDraftSections[secIdx].cards)) {
            editorDraftSections[secIdx].cards = [];
        }
        renderEditorSections();
    } else if (field === 'name' || field === 'icon') {
        const tabs = document.querySelectorAll('#editorSectionTabs button');
        if (tabs[secIdx]) {
            const sec = editorDraftSections[secIdx];
            tabs[secIdx].innerHTML = `<i class="${escapeHtml(sec.icon || 'fa-solid fa-folder')}"></i><span>${escapeHtml(sec.name || sec.id)}</span>`;
        }
    }
    renderCustomPreview();
}

function updateCardField(secIdx, cardIdx, field, val) {
    const cards = editorDraftSections[secIdx]?.cards;
    if (cards && cards[cardIdx]) {
        cards[cardIdx][field] = val;
        renderCustomPreview();
    }
}

function addCustomSection() {
    const newId = 'custom_' + (editorDraftSections.length + 1);
    editorDraftSections.push({
        id: newId,
        name: '新建区域',
        icon: 'fa-solid fa-star',
        type: 'grid',
        cards: []
    });
    editorSelectedSectionIdx = editorDraftSections.length - 1;
    renderEditorSections();
    renderCustomPreview();
}

function deleteCustomSection(idx) {
    if (editorDraftSections.length <= 1) {
        showToast('至少保留一个区域');
        return;
    }
    editorDraftSections.splice(idx, 1);
    editorSelectedSectionIdx = Math.max(0, idx - 1);
    renderEditorSections();
    renderCustomPreview();
}

function moveCustomSection(idx, delta) {
    const target = idx + delta;
    if (target < 0 || target >= editorDraftSections.length) return;
    const item = editorDraftSections.splice(idx, 1)[0];
    editorDraftSections.splice(target, 0, item);
    editorSelectedSectionIdx = target;
    renderEditorSections();
    renderCustomPreview();
}

function addCustomCard(secIdx) {
    const sec = editorDraftSections[secIdx];
    if (!sec) return;
    if (!Array.isArray(sec.cards)) sec.cards = [];
    if (sec.type === 'grid-local') {
        sec.cards.push({
            title: '新服务',
            port: ':8080',
            ip: `${cachedServerIp || '127.0.0.1'}:8080`,
            url: `http://${cachedServerIp || '127.0.0.1'}:8080/`,
            copyUrl: `http://${cachedServerIp || '127.0.0.1'}:8080/`,
            icon: 'fa-solid fa-server'
        });
    } else {
        sec.cards.push({
            title: '新导航卡片',
            tag: 'Link',
            description: '自定义快捷入口',
            url: '/main/',
            code: '/main/',
            icon: 'fa-solid fa-link'
        });
    }
    renderEditorSections();
    renderCustomPreview();
}

function deleteCustomCard(secIdx, cardIdx) {
    const cards = editorDraftSections[secIdx]?.cards;
    if (!cards) return;
    cards.splice(cardIdx, 1);
    renderEditorSections();
    renderCustomPreview();
}

function moveCustomCard(secIdx, cardIdx, delta) {
    const cards = editorDraftSections[secIdx]?.cards;
    if (!cards) return;
    const target = cardIdx + delta;
    if (target < 0 || target >= cards.length) return;
    const item = cards.splice(cardIdx, 1)[0];
    cards.splice(target, 0, item);
    renderEditorSections();
    renderCustomPreview();
}

async function saveCustomIndex() {
    let payloadData = editorDraftSections;
    if (editorMode === 'json') {
        const textarea = document.getElementById('customJsonTextarea');
        try {
            payloadData = JSON.parse(textarea.value);
        } catch (e) {
            showToast('JSON 格式有误: ' + e.message);
            return;
        }
    }

    try {
        const res = await fetch('/main/custom/index', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ data: payloadData })
        });
        const json = await res.json();
        if (!res.ok || json.status !== 'ok') {
            showToast(json.message || '保存失败');
            return;
        }
        renderNavigation(json.data || payloadData, cachedServerIp);
        closeCustomEditor();
        showToast('自定义主页已保存到 servercache');
    } catch (e) {
        console.error('保存自定义主页失败:', e);
        showToast('保存请求失败，请检查后端服务');
    }
}

async function resetCustomIndex() {
    try {
        const res = await fetch('/main/custom/index/reset', { method: 'POST' });
        const json = await res.json();
        if (!res.ok || json.status !== 'ok') {
            showToast(json.message || '重置失败');
            return;
        }
        editorDraftSections = JSON.parse(JSON.stringify(json.data || []));
        editorSelectedSectionIdx = 0;
        if (editorMode === 'json') {
            const textarea = document.getElementById('customJsonTextarea');
            if (textarea) textarea.value = JSON.stringify(editorDraftSections, null, 4);
        } else {
            renderEditorSections();
        }
        renderNavigation(editorDraftSections, cachedServerIp);
        renderCustomPreview(editorDraftSections);
        showToast('已恢复为默认 index.json 配置');
    } catch (e) {
        console.error('重置自定义主页失败:', e);
        showToast('重置请求失败');
    }
}

async function mergeDefaultCustomIndex() {
    let baseData = editorDraftSections;
    if (editorMode === 'json') {
        const textarea = document.getElementById('customJsonTextarea');
        try {
            const parsed = JSON.parse(textarea.value);
            if (Array.isArray(parsed)) {
                baseData = parsed;
            }
        } catch (e) {
            showToast('当前 JSON 格式有误，请先修正后再增量读取');
            return;
        }
    }

    try {
        const res = await fetch('/main/custom/index/merge', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ data: baseData, save: false })
        });
        const json = await res.json();
        if (!res.ok || json.status !== 'ok') {
            showToast(json.message || '增量读取失败');
            return;
        }

        editorDraftSections = JSON.parse(JSON.stringify(json.data || []));
        if (editorSelectedSectionIdx >= editorDraftSections.length) {
            editorSelectedSectionIdx = Math.max(0, editorDraftSections.length - 1);
        }

        if (editorMode === 'json') {
            const textarea = document.getElementById('customJsonTextarea');
            if (textarea) textarea.value = JSON.stringify(editorDraftSections, null, 4);
        } else {
            renderEditorSections();
        }
        renderCustomPreview(editorDraftSections);

        const stats = json.stats || {};
        if ((stats.added_sections || 0) > 0 || (stats.added_cards || 0) > 0) {
            showToast(`增量读取完成：新增 ${stats.added_sections || 0} 个区域、${stats.added_cards || 0} 张卡片（请点击保存并应用）`);
        } else {
            showToast('当前配置已包含默认文件中的所有内容，无需新增');
        }
    } catch (e) {
        console.error('增量读取默认配置失败:', e);
        showToast('增量读取请求失败，请检查后端服务');
    }
}

// --- 8. Latest Error Messages Widget (with Mark as Read) ---
let latestErrorRecords = [];
let latestErrorUnreadCount = 0;
let showReadErrors = false;
let errorPanelExpanded = false;
let errorPanelUserToggled = false;

function stripMarkdownPreview(text) {
    if (!text) return '';
    return String(text)
        .replace(/```[\s\S]*?```/g, (m) => m.replace(/```/g, ''))
        .replace(/\*\*(.*?)\*\*/g, '$1')
        .replace(/`([^`]+)`/g, '$1')
        .replace(/^#+\s*/gm, '')
        .trim();
}

function updateErrorPanelVisibility() {
    const body = document.getElementById('latestErrorsBody');
    const icon = document.getElementById('toggleErrorsPanelIcon');
    if (body) {
        body.classList.toggle('hidden', !errorPanelExpanded);
    }
    if (icon) {
        icon.className = errorPanelExpanded
            ? 'fa-solid fa-chevron-up text-[10px]'
            : 'fa-solid fa-chevron-down text-[10px]';
    }
}

function toggleLatestErrorsPanel(forceExpand = false) {
    errorPanelUserToggled = true;
    errorPanelExpanded = forceExpand ? true : !errorPanelExpanded;
    updateErrorPanelVisibility();
    if (forceExpand) {
        const panel = document.getElementById('latestErrorsPanel');
        if (panel) panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
}

function toggleShowReadErrors() {
    showReadErrors = !showReadErrors;
    const btn = document.getElementById('toggleShowReadErrorsBtn');
    if (btn) {
        btn.textContent = showReadErrors ? '显示全部' : '仅看未读';
    }
    if (!errorPanelExpanded) {
        errorPanelExpanded = true;
        errorPanelUserToggled = true;
        updateErrorPanelVisibility();
    }
    renderLatestErrors();
}

function renderLatestErrors() {
    const badge = document.getElementById('errorUnreadBadge');
    const bellIcon = document.getElementById('errorBellIcon');
    const statusBadge = document.getElementById('errorPanelStatusBadge');
    const iconWrap = document.getElementById('errorPanelIconWrap');
    const panel = document.getElementById('latestErrorsPanel');
    const markAllBtn = document.getElementById('markAllErrorsReadBtn');
    const body = document.getElementById('latestErrorsBody');

    const unread = latestErrorUnreadCount;

    if (badge) {
        if (unread > 0) {
            badge.textContent = unread > 99 ? '99+' : String(unread);
            badge.classList.remove('hidden');
        } else {
            badge.classList.add('hidden');
        }
    }

    if (bellIcon) {
        bellIcon.className = unread > 0
            ? 'fa-solid fa-bell text-rose-500 text-xs animate-pulse'
            : 'fa-solid fa-bell text-slate-500 dark:text-slate-300 text-xs';
    }

    if (statusBadge) {
        if (unread > 0) {
            statusBadge.textContent = `${unread} 条未读错误`;
            statusBadge.className = 'text-[10px] font-semibold px-2 py-0.5 rounded-full bg-rose-500/15 text-rose-600 dark:text-rose-300 border border-rose-500/30';
        } else {
            statusBadge.textContent = `暂无未读 (共 ${latestErrorRecords.length} 条近期记录)`;
            statusBadge.className = 'text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20';
        }
    }

    if (iconWrap) {
        iconWrap.className = unread > 0
            ? 'w-7 h-7 rounded-lg bg-rose-500/15 text-rose-500 flex items-center justify-center text-xs flex-shrink-0'
            : 'w-7 h-7 rounded-lg bg-emerald-500/10 text-emerald-500 flex items-center justify-center text-xs flex-shrink-0';
    }

    if (panel) {
        panel.classList.toggle('border-rose-500/40', unread > 0);
        panel.classList.toggle('border-slate-200/70', unread === 0);
        panel.classList.toggle('dark:border-slate-800/80', unread === 0);
    }

    if (markAllBtn) {
        markAllBtn.classList.toggle('hidden', unread === 0);
    }

    if (!errorPanelUserToggled) {
        errorPanelExpanded = unread > 0;
    }
    updateErrorPanelVisibility();

    if (!body) return;

    const visibleList = showReadErrors
        ? latestErrorRecords
        : latestErrorRecords.filter((item) => !item.read);

    if (visibleList.length === 0) {
        body.innerHTML = showReadErrors
            ? '<div class="text-xs text-slate-400 text-center py-4">暂无错误消息记录</div>'
            : '<div class="text-xs text-emerald-600 dark:text-emerald-400 text-center py-4"><i class="fa-solid fa-circle-check mr-1"></i>所有错误消息均已阅读</div>';
        return;
    }

    body.innerHTML = visibleList.map((item) => {
        const isRead = Boolean(item.read);
        const rawTitle = (item.title || '未命名错误').replace(/^ERROR:\s*/i, '').trim() || '系统错误';
        const preview = stripMarkdownPreview(item.content || item.markdown || '');
        const safeId = escapeHtml(item.id || '');
        return `
            <div class="rounded-xl p-3 border transition-all ${isRead
                ? 'bg-slate-100/50 dark:bg-slate-900/40 border-slate-200/60 dark:border-slate-800/70 opacity-70'
                : 'bg-rose-500/5 dark:bg-rose-950/25 border-rose-500/25'}">
                <div class="flex items-start justify-between gap-2">
                    <div class="min-w-0 flex-1">
                        <div class="flex items-center gap-2 flex-wrap">
                            <span class="w-2 h-2 rounded-full flex-shrink-0 ${isRead ? 'bg-slate-400' : 'bg-rose-500 animate-pulse'}"></span>
                            <span class="font-semibold text-xs text-slate-800 dark:text-slate-100 break-all">${escapeHtml(rawTitle)}</span>
                            <span class="text-[10px] font-mono text-slate-400">${escapeHtml(item.time || '')}</span>
                        </div>
                        ${preview ? `<pre class="mt-1.5 text-[11px] leading-relaxed text-slate-600 dark:text-slate-300 whitespace-pre-wrap break-all font-sans max-h-28 overflow-y-auto custom-scrollbar">${escapeHtml(preview)}</pre>` : ''}
                    </div>
                    <button type="button" onclick="markSingleErrorRead('${safeId}', ${isRead ? 'false' : 'true'})"
                        class="flex-shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ${isRead
                            ? 'bg-slate-200/70 dark:bg-slate-800 text-slate-500 dark:text-slate-400 hover:text-indigo-500'
                            : 'bg-rose-500 hover:bg-rose-600 text-white shadow-sm'}">
                        <i class="fa-solid ${isRead ? 'fa-rotate-left' : 'fa-check'} text-[10px]"></i>
                        ${isRead ? '标为未读' : '已读'}
                    </button>
                </div>
            </div>
        `;
    }).join('');
}

async function loadLatestErrors(manual = false) {
    try {
        const res = await fetch('/pushlog/get/error/1-15', { cache: 'no-store' });
        if (!res.ok) return;
        const json = await res.json();
        if (json && json.status === 'ok') {
            latestErrorRecords = Array.isArray(json.data) ? json.data : [];
            latestErrorUnreadCount = typeof json.unread_count === 'number'
                ? json.unread_count
                : latestErrorRecords.filter((i) => !i.read).length;
            renderLatestErrors();
            if (manual) showToast('已刷新最新错误消息');
        }
    } catch (e) {
        console.error('获取最新错误消息失败:', e);
    }
}

async function markSingleErrorRead(id, readFlag = true) {
    if (!id) return;
    try {
        const res = await fetch('/pushlog/read', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ level: 'error', id, read: readFlag })
        });
        const json = await res.json();
        if (res.ok && json.status === 'ok') {
            latestErrorRecords = latestErrorRecords.map((item) =>
                item.id === id ? { ...item, read: readFlag } : item
            );
            latestErrorUnreadCount = typeof json.unread_count === 'number'
                ? json.unread_count
                : latestErrorRecords.filter((i) => !i.read).length;
            renderLatestErrors();
            showToast(readFlag ? '已标记为已读' : '已恢复为未读');
        }
    } catch (e) {
        console.error('更新错误消息已读状态失败:', e);
        showToast('更新已读状态失败');
    }
}

async function markAllErrorsRead() {
    try {
        const res = await fetch('/pushlog/read', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ level: 'error', all: true, read: true })
        });
        const json = await res.json();
        if (res.ok && json.status === 'ok') {
            latestErrorRecords = latestErrorRecords.map((item) => ({ ...item, read: true }));
            latestErrorUnreadCount = 0;
            renderLatestErrors();
            showToast('已将全部错误消息标为已读');
        }
    } catch (e) {
        console.error('全部标为已读失败:', e);
        showToast('操作失败，请稍后重试');
    }
}

loadLatestErrors(false);
setInterval(() => loadLatestErrors(false), 15000);
