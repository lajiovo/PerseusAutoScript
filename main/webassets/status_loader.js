// 全局统一的状态与统计加载模块 (status_loader.js)
let globalStatusConfigCache = null;

async function fetchGlobalStatusConfig() {
    if (globalStatusConfigCache) return globalStatusConfigCache;
    try {
        const res = await fetch('/main/stats/config');
        if (res.ok) {
            const json = await res.json();
            if (json.status === 'ok' && json.config) {
                globalStatusConfigCache = json.config;
                return globalStatusConfigCache;
            }
        }
    } catch (e) {
        console.error('获取状态配置失败:', e);
    }
    return null;
}

// 通用调色板
const UNIFIED_PALETTE_THEMES = [
    { text: 'text-indigo-600 dark:text-indigo-400', bg: 'bg-indigo-950/60', badgeBg: 'bg-indigo-950/60', badgeText: 'text-indigo-300', lightBg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-emerald-600 dark:text-emerald-400', bg: 'bg-emerald-950/60', badgeBg: 'bg-emerald-950/60', badgeText: 'text-emerald-300', lightBg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-purple-600 dark:text-purple-400', bg: 'bg-purple-950/60', badgeBg: 'bg-purple-950/60', badgeText: 'text-purple-300', lightBg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-cyan-600 dark:text-cyan-400', bg: 'bg-cyan-950/60', badgeBg: 'bg-cyan-950/60', badgeText: 'text-cyan-300', lightBg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-blue-600 dark:text-blue-400', bg: 'bg-blue-950/60', badgeBg: 'bg-blue-950/60', badgeText: 'text-blue-300', lightBg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-amber-600 dark:text-amber-400', bg: 'bg-amber-950/60', badgeBg: 'bg-amber-950/60', badgeText: 'text-amber-300', lightBg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' },
    { text: 'text-pink-600 dark:text-pink-400', bg: 'bg-pink-950/60', badgeBg: 'bg-pink-950/60', badgeText: 'text-pink-300', lightBg: 'bg-white/70 dark:bg-slate-800/70', border: 'border-slate-200/50 dark:border-slate-700/50' }
];

/**
 * 统一渲染系统服务与综合统计栏目
 * @param {Object} options 
 * @param {string} options.serviceContainerId - 系统服务容器ID
 * @param {string} options.statsContainerId - 综合统计容器ID
 * @param {string} options.badgeStyleMode - 'status'（深色卡片风格，用于status页） 或 'index'（浅色/卡片混合风格，用于index页）
 */
async function loadUnifiedStatusAndStats(options = {}) {
    const {
        serviceContainerId = 'dynamicStatusContainer',
        statsContainerId = 'dynamicStatisticsContainer',
        badgeStyleMode = 'status'
    } = options;

    const config = await fetchGlobalStatusConfig();
    if (!config) return;

    try {
        const statsRes = await fetch('/main/stats/get');
        if (!statsRes.ok) return;
        const statsJson = await statsRes.json();
        
        // 兼容不同的返回结构：{ status: 'ok', data: {...} } 或直接就是数据对象
        const rootData = (statsJson.status === 'ok' && statsJson.data) ? statsJson.data : (statsJson.data || statsJson);
        const zs = rootData.zOnepush || rootData;
        const bs = rootData.qbot || {};

        // 1. 渲染系统服务状态
        const serviceContainer = document.getElementById(serviceContainerId);
        if (serviceContainer && config.status_config) {
            const statusConfig = config.status_config;
            const typeConfig = config.TYPE_CONFIG || {};
            let htmlBuf = '';

            Object.keys(statusConfig).forEach(key => {
                const itemConf = statusConfig[key];
                const name = itemConf.name || key;
                const type = itemConf.type || 'running';
                const typeRules = typeConfig[type] || typeConfig['running'] || { true: '🟢 运行中', false: '🔴 已停止' };

                let val = rootData[key] !== undefined ? rootData[key] : zs[key];
                let rawBool = val !== undefined ? Boolean(val) : false;
                let displayStatusKey = rawBool ? 'true' : 'false';
                let displayStatusText = typeRules[displayStatusKey] || (rawBool ? '🟢 运行中' : '🔴 已停止');

                let badgeClass = '';
                if (badgeStyleMode === 'index') {
                    badgeClass = 'text-xs font-bold px-2 py-0.5 rounded bg-emerald-100 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300';
                    if (displayStatusText.includes('红') || displayStatusText.includes('停止') || displayStatusText.includes('暂停') || displayStatusText.includes('禁用') || displayStatusText.includes('未运行') || displayStatusText.includes('已停止') || displayStatusText.includes('已暂停')) {
                        badgeClass = 'text-xs font-bold px-2 py-0.5 rounded bg-rose-100 dark:bg-rose-950/60 text-rose-700 dark:text-rose-300';
                    } else if (displayStatusText.includes('灰') || displayStatusText.includes('未运行') || displayStatusText === '未运行') {
                        badgeClass = 'text-xs font-bold px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700';
                    }
                    
                    htmlBuf += `
                        <div class="bg-slate-100/60 dark:bg-slate-900/60 p-3 rounded-xl border border-slate-200/60 dark:border-slate-800 flex items-center justify-between">
                            <span class="text-xs text-slate-500 dark:text-slate-400 font-medium">${name}</span>
                            <span id="indexSv_${key}" class="${badgeClass}">${displayStatusText}</span>
                        </div>
                    `;
                } else {
                    badgeClass = 'text-xs font-bold px-2.5 py-1 rounded bg-emerald-950/60 text-emerald-300';
                    if (displayStatusText.includes('红') || displayStatusText.includes('停止') || displayStatusText.includes('暂停') || displayStatusText.includes('禁用') || displayStatusText.includes('未运行') || displayStatusText.includes('已停止') || displayStatusText.includes('已暂停')) {
                        badgeClass = 'text-xs font-bold px-2.5 py-1 rounded bg-rose-950/60 text-rose-300';
                    } else if (displayStatusText.includes('灰') || displayStatusText.includes('未运行') || displayStatusText === '未运行') {
                        badgeClass = 'text-xs font-bold px-2.5 py-1 rounded bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700';
                    }

                    htmlBuf += `
                        <div class="glass-panel p-4 rounded-xl flex items-center justify-between">
                            <span class="text-xs text-slate-400 font-medium">${name}</span>
                            <span id="sv_${key}" class="${badgeClass}">${displayStatusText}</span>
                        </div>
                    `;
                }
            });
            serviceContainer.innerHTML = htmlBuf;
        }

        // 2. 渲染综合统计监控
        const statsContainer = document.getElementById(statsContainerId);
        if (statsContainer && config.statistics_config) {
            const statsConfig = config.statistics_config;
            let statHtmlBuf = '';
            let index = 0;

            Object.keys(statsConfig).forEach(key => {
                const itemConf = statsConfig[key];
                const name = itemConf.name || key;
                const unit = itemConf.unit || '';
                const source = itemConf.source || 'zOnepush';

                let val = 0;
                if (source === 'qbot') {
                    val = bs[key] !== undefined ? bs[key] : 0;
                } else {
                    val = zs[key] !== undefined ? zs[key] : (rootData[key] !== undefined ? rootData[key] : 0);
                }

                let displayVal = val;
                if (key === 'total_runtime_hours') {
                    displayVal = val >= 1 ? val + ' ' + unit : Math.round((zs.total_runtime_seconds || 0) / 60) + ' 分钟';
                } else {
                    displayVal = val + (unit ? ' ' + unit : '');
                }

                const theme = UNIFIED_PALETTE_THEMES[index % UNIFIED_PALETTE_THEMES.length];
                index++;

                if (badgeStyleMode === 'index') {
                    statHtmlBuf += `
                        <div class="${theme.lightBg} p-2.5 rounded-lg border ${theme.border}">
                            <div class="text-[10px] text-slate-500 dark:text-slate-400 mb-1">${name}</div>
                            <div id="stat_${key}" class="font-bold ${theme.text} text-sm">${displayVal}</div>
                        </div>
                    `;
                } else {
                    statHtmlBuf += `
                        <div class="glass-panel p-4 rounded-xl">
                            <div class="text-xs text-slate-400 mb-1">${name}</div>
                            <div id="st_${key}" class="text-xl font-bold ${theme.text}">${displayVal}</div>
                        </div>
                    `;
                }
            });
            statsContainer.innerHTML = statHtmlBuf;
        }

        const timeEl = document.getElementById('statsUpdatedTime');
        if (timeEl) timeEl.textContent = '更新于 ' + new Date().toLocaleTimeString();

    } catch (e) {
        console.error('加载统一状态与统计数据失败:', e);
    }
}
