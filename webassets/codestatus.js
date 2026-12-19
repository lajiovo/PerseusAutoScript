document.addEventListener('DOMContentLoaded', () => {
    let allFiles = [];
    let totalLinesCount = 0;
    let currentFolderName = 'repo';
    let currentSortColumn = 'lines';
    let currentSortAscending = false;

    let myChart = null;
    let pieChart = null;
    let dirChart = null;
    let topChart = null;

    const targetDirEl = document.getElementById('target-dir');
    const statFilesEl = document.getElementById('stat-files');
    const statTotalSizeEl = document.getElementById('stat-total-size');
    const statLinesEl = document.getElementById('stat-lines');
    const statAvgLinesSubEl = document.getElementById('stat-avg-lines-sub');
    const statCharsEl = document.getElementById('stat-chars');
    const statDensitySubEl = document.getElementById('stat-density-sub');
    const statTopLangEl = document.getElementById('stat-top-lang');
    const statTopLangSubEl = document.getElementById('stat-top-lang-sub');

    const statMaxFileEl = document.getElementById('stat-max-file');
    const statMaxMetaEl = document.getElementById('stat-max-meta');
    const statAvgLinesEl = document.getElementById('stat-avg-lines');
    const statAvgCharsEl = document.getElementById('stat-avg-chars');
    const statAvgSizeEl = document.getElementById('stat-avg-size');

    const langTableBody = document.querySelector('#lang-table tbody');
    const fileTableBody = document.querySelector('#file-table tbody');
    const searchInput = document.getElementById('search-input');
    const langFilterSelect = document.getElementById('lang-filter');
    const btnClearFilter = document.getElementById('btn-clear-filter');
    const sortableHeaders = document.querySelectorAll('#file-table th.sortable');
    const langCountBadge = document.getElementById('lang-count-badge');
    const fileCountBadge = document.getElementById('file-count-badge');
    const chartBadge = document.getElementById('chart-badge');
    const pieBadge = document.getElementById('pie-badge');
    const dirChartBadge = document.getElementById('dir-chart-badge');
    const topChartBadge = document.getElementById('top-chart-badge');

    const toggleLangChartCheckbox = document.getElementById('toggle-lang-chart');
    const toggleDirChartCheckbox = document.getElementById('toggle-dir-chart');
    const toggleTopChartCheckbox = document.getElementById('toggle-top-chart');
    const sectionLangChart = document.getElementById('section-lang-chart');
    const sectionDirChart = document.getElementById('section-dir-chart');
    const sectionTopChart = document.getElementById('section-top-chart');

    const gitBranchPill = document.getElementById('git-branch-pill');
    const gitCommitsPill = document.getElementById('git-commits-pill');
    const gitStatusPill = document.getElementById('git-status-pill');
    const gitHeadMsg = document.getElementById('git-head-msg');

    const btnRescan = document.getElementById('btn-rescan');
    const btnExportScreenshot = document.getElementById('btn-export-screenshot');

    function showToast(msg, type = 'info') {
        const container = document.getElementById('toast-container');
        if (!container) return;
        const el = document.createElement('div');
        el.className = `toast ${type}`;
        el.textContent = msg;
        container.appendChild(el);
        setTimeout(() => el.remove(), 3500);
    }

    function escapeHtml(str) {
        return String(str ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function formatNumber(num) {
        return Number(num || 0).toLocaleString();
    }

    function formatSize(bytes) {
        bytes = Number(bytes || 0);
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
        return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
    }

    function extractFileName(filePath) {
        if (!filePath) return '';
        const cleanPath = filePath.replace(/\\/g, '/');
        const lastSlash = cleanPath.lastIndexOf('/');
        return lastSlash !== -1 ? cleanPath.substring(lastSlash + 1) : cleanPath;
    }

    function extractDirPath(filePath) {
        if (!filePath) return '';
        const cleanPath = filePath.replace(/\\/g, '/');
        const lastSlash = cleanPath.lastIndexOf('/');
        return lastSlash !== -1 ? cleanPath.substring(0, lastSlash) : './';
    }

    function extractTopModule(filePath) {
        if (!filePath) return '(root)';
        const cleanPath = filePath.replace(/\\/g, '/');
        const idx = cleanPath.indexOf('/');
        return idx !== -1 ? cleanPath.substring(0, idx) + '/' : '(根目录)';
    }

    function extractFolderName(dirPath) {
        if (!dirPath) return '未知目录';
        const cleanPath = dirPath.replace(/[/\\]+$/, '');
        const lastSlash = Math.max(cleanPath.lastIndexOf('/'), cleanPath.lastIndexOf('\\'));
        return lastSlash !== -1 ? cleanPath.substring(lastSlash + 1) : cleanPath;
    }

    function renderGitSummary(gitSummary) {
        if (!gitSummary || !gitSummary.is_git_repo) {
            gitBranchPill.style.display = 'none';
            gitCommitsPill.style.display = 'none';
            gitStatusPill.style.display = 'none';
            gitHeadMsg.textContent = '当前目标目录非 Git 仓库';
            return;
        }
        gitBranchPill.style.display = 'inline-block';
        gitCommitsPill.style.display = 'inline-block';
        gitStatusPill.style.display = 'inline-block';

        const syncTag = (gitSummary.ahead || gitSummary.behind)
            ? ` (↑${gitSummary.ahead} ↓${gitSummary.behind})`
            : '';
        gitBranchPill.textContent = `🌿 ${gitSummary.branch || 'HEAD'}${syncTag}`;
        gitCommitsPill.textContent = `📦 ${formatNumber(gitSummary.total_commits || 0)} 提交`;

        const dirtyTotal = (gitSummary.staged_count || 0) + (gitSummary.unstaged_count || 0) + (gitSummary.untracked_count || 0);
        if (gitSummary.is_clean) {
            gitStatusPill.textContent = '✨ 工作区干净';
            gitStatusPill.classList.remove('dirty');
        } else {
            gitStatusPill.textContent = `📝 待处理 ${dirtyTotal} (暂存 ${gitSummary.staged_count || 0} / 未暂存 ${(gitSummary.unstaged_count || 0) + (gitSummary.untracked_count || 0)})`;
            gitStatusPill.classList.add('dirty');
        }

        if (gitSummary.head_short) {
            const msg = `${gitSummary.head_short} · ${gitSummary.head_subject || ''}`;
            gitHeadMsg.textContent = msg;
            gitHeadMsg.title = `${msg} (${gitSummary.head_author || ''} ${gitSummary.head_date || ''})`;
        } else {
            gitHeadMsg.textContent = '暂无提交记录';
        }
    }

    // 1. 语言分布柱状图
    function initECharts(languagesData) {
        const chartDom = document.getElementById('echarts-container');
        if (!chartDom) return;
        if (!myChart) myChart = echarts.init(chartDom, 'dark', { renderer: 'canvas' });

        const sortedLangs = Object.entries(languagesData)
            .map(([lang, stats]) => ({ lang, ...stats }))
            .sort((a, b) => b.lines - a.lines);

        const categories = sortedLangs.map(item => item.lang);
        const linesData = sortedLangs.map(item => item.lines);
        const filesData = sortedLangs.map(item => item.files);

        chartBadge.textContent = `${categories.length} 种编程语言`;

        myChart.setOption({
            backgroundColor: 'transparent',
            tooltip: {
                trigger: 'axis',
                backgroundColor: 'rgba(15, 23, 42, 0.94)',
                borderColor: 'rgba(56, 189, 248, 0.4)',
                borderWidth: 1,
                textStyle: { color: '#f8fafc', fontSize: 13 },
                axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(56, 189, 248, 0.08)' } }
            },
            legend: {
                data: ['代码行数', '文件数'],
                textStyle: { color: '#94a3b8', fontSize: 12 },
                top: 4,
                right: 10
            },
            grid: { top: 42, bottom: 32, left: 50, right: 40, containLabel: true },
            xAxis: {
                type: 'category',
                data: categories,
                axisLine: { lineStyle: { color: 'rgba(51, 65, 85, 0.8)' } },
                axisTick: { show: false },
                axisLabel: { color: '#94a3b8', fontSize: 12, interval: 0, rotate: categories.length > 6 ? 25 : 0 }
            },
            yAxis: [
                {
                    type: 'value',
                    name: '行数',
                    splitLine: { lineStyle: { color: 'rgba(51, 65, 85, 0.25)', type: 'dashed' } },
                    axisLabel: { color: '#94a3b8' }
                },
                {
                    type: 'value',
                    name: '文件数',
                    splitLine: { show: false },
                    axisLabel: { color: '#94a3b8' }
                }
            ],
            series: [
                {
                    name: '代码行数',
                    type: 'bar',
                    data: linesData,
                    barMaxWidth: 32,
                    itemStyle: {
                        borderRadius: [6, 6, 0, 0],
                        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                            { offset: 0, color: '#38bdf8' },
                            { offset: 1, color: '#0284c7' }
                        ])
                    }
                },
                {
                    name: '文件数',
                    type: 'bar',
                    yAxisIndex: 1,
                    data: filesData,
                    barMaxWidth: 18,
                    itemStyle: {
                        borderRadius: [4, 4, 0, 0],
                        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                            { offset: 0, color: '#4ade80' },
                            { offset: 1, color: '#16a34a' }
                        ])
                    }
                }
            ]
        }, true);
    }

    // 2. 语言占比环形图
    function initPieChart(languagesData) {
        const chartDom = document.getElementById('echarts-pie-container');
        if (!chartDom) return;
        if (!pieChart) pieChart = echarts.init(chartDom, 'dark', { renderer: 'canvas' });

        const palette = ['#38bdf8', '#4ade80', '#c084fc', '#fbbf24', '#fb7185', '#2dd4bf', '#818cf8', '#f97316', '#94a3b8'];
        const sortedLangs = Object.entries(languagesData)
            .map(([lang, stats]) => ({ name: lang, value: stats.lines, files: stats.files }))
            .sort((a, b) => b.value - a.value);

        pieBadge.textContent = `总计 ${formatNumber(totalLinesCount)} 行`;

        pieChart.setOption({
            backgroundColor: 'transparent',
            color: palette,
            tooltip: {
                trigger: 'item',
                backgroundColor: 'rgba(15, 23, 42, 0.94)',
                borderColor: 'rgba(56, 189, 248, 0.4)',
                formatter: p => `<strong>${p.name}</strong><br/>行数: ${formatNumber(p.value)} (${p.percent}%)<br/>文件数: ${formatNumber(p.data.files)}`
            },
            legend: {
                type: 'scroll',
                orient: 'vertical',
                right: 6,
                top: 'middle',
                textStyle: { color: '#cbd5e1', fontSize: 12 }
            },
            series: [{
                name: '语言占比',
                type: 'pie',
                radius: ['44%', '74%'],
                center: ['40%', '52%'],
                avoidLabelOverlap: true,
                itemStyle: { borderRadius: 6, borderColor: '#0b1120', borderWidth: 2 },
                label: { show: false },
                emphasis: {
                    label: { show: true, fontSize: 14, fontWeight: 'bold', color: '#f8fafc', formatter: '{b}\n{d}%' }
                },
                data: sortedLangs
            }]
        }, true);

        pieChart.off('click');
        pieChart.on('click', (params) => {
            if (params && params.name) {
                toggleLangFilter(params.name);
            }
        });
    }

    // 3. 目录/模块代码分布图
    function initDirChart(filesData) {
        const chartDom = document.getElementById('echarts-dir-container');
        if (!chartDom) return;
        if (!dirChart) dirChart = echarts.init(chartDom, 'dark', { renderer: 'canvas' });

        const modMap = {};
        filesData.forEach(f => {
            const mod = extractTopModule(f.path);
            if (!modMap[mod]) modMap[mod] = { lines: 0, files: 0, chars: 0 };
            modMap[mod].lines += f.lines;
            modMap[mod].files += 1;
            modMap[mod].chars += f.chars;
        });

        const sortedMods = Object.entries(modMap)
            .map(([name, st]) => ({ name, ...st }))
            .sort((a, b) => b.lines - a.lines)
            .slice(0, 12);

        dirChartBadge.textContent = `${Object.keys(modMap).length} 个顶层目录`;

        dirChart.setOption({
            backgroundColor: 'transparent',
            tooltip: {
                trigger: 'axis',
                axisPointer: { type: 'shadow' },
                backgroundColor: 'rgba(15, 23, 42, 0.94)',
                borderColor: 'rgba(56, 189, 248, 0.4)'
            },
            legend: {
                data: ['代码行数', '文件数'],
                textStyle: { color: '#94a3b8' },
                top: 4,
                right: 10
            },
            grid: { top: 40, bottom: 28, left: 55, right: 45, containLabel: true },
            xAxis: {
                type: 'category',
                data: sortedMods.map(m => m.name),
                axisLabel: { color: '#e2e8f0', fontSize: 12, interval: 0, rotate: sortedMods.length > 7 ? 20 : 0 },
                axisLine: { lineStyle: { color: 'rgba(51, 65, 85, 0.8)' } }
            },
            yAxis: [
                {
                    type: 'value',
                    name: '行数',
                    axisLabel: { color: '#94a3b8' },
                    splitLine: { lineStyle: { color: 'rgba(51, 65, 85, 0.25)', type: 'dashed' } }
                },
                {
                    type: 'value',
                    name: '文件数',
                    axisLabel: { color: '#94a3b8' },
                    splitLine: { show: false }
                }
            ],
            series: [
                {
                    name: '代码行数',
                    type: 'bar',
                    barMaxWidth: 32,
                    data: sortedMods.map(m => m.lines),
                    itemStyle: {
                        borderRadius: [6, 6, 0, 0],
                        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                            { offset: 0, color: '#c084fc' },
                            { offset: 1, color: '#6366f1' }
                        ])
                    }
                },
                {
                    name: '文件数',
                    type: 'line',
                    yAxisIndex: 1,
                    smooth: true,
                    data: sortedMods.map(m => m.files),
                    lineStyle: { color: '#fbbf24', width: 2.5 },
                    itemStyle: { color: '#fbbf24' }
                }
            ]
        }, true);
    }

    // 4. 文件规模 Top 15 双轴柱状图
    function initTopChart(filesData) {
        const chartDom = document.getElementById('echarts-top-container');
        if (!chartDom) return;
        if (!topChart) topChart = echarts.init(chartDom, 'dark', { renderer: 'canvas' });

        const topFiles = [...filesData]
            .sort((a, b) => b.lines - a.lines)
            .slice(0, 15)
            .reverse();

        topChartBadge.textContent = `Top ${topFiles.length} 文件`;

        topChart.setOption({
            backgroundColor: 'transparent',
            tooltip: {
                trigger: 'axis',
                backgroundColor: 'rgba(15, 23, 42, 0.94)',
                borderColor: 'rgba(192, 132, 252, 0.4)',
                borderWidth: 1,
                textStyle: { color: '#f8fafc', fontSize: 13 },
                axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(192, 132, 252, 0.08)' } },
                formatter: params => {
                    const fullFile = topFiles[params[0].dataIndex];
                    let res = `<div style="font-weight:600;margin-bottom:4px;color:#c084fc;">${escapeHtml(fullFile.path)}</div>`;
                    res += `<div style="font-size:12px;color:#94a3b8;margin-bottom:6px;">语言: ${escapeHtml(fullFile.language)} | 大小: ${formatSize(fullFile.size)}</div>`;
                    params.forEach(p => {
                        const unit = p.seriesName === '代码行数' ? ' 行' : ' 字符';
                        res += `<div style="display:flex;justify-content:space-between;gap:16px;"><span>${p.marker} ${p.seriesName}:</span><span style="font-weight:bold;font-family:monospace;">${formatNumber(p.value)}${unit}</span></div>`;
                    });
                    return res;
                }
            },
            legend: { data: ['代码行数', '字符数'], textStyle: { color: '#94a3b8', fontSize: 12 }, top: 5, right: 10 },
            grid: { top: 45, bottom: 25, left: 120, right: 60, containLabel: true },
            xAxis: [
                {
                    type: 'value',
                    name: '行数',
                    position: 'bottom',
                    splitLine: { lineStyle: { color: 'rgba(51, 65, 85, 0.25)', type: 'dashed' } },
                    axisLabel: { color: '#38bdf8' }
                },
                {
                    type: 'value',
                    name: '字符数',
                    position: 'top',
                    splitLine: { show: false },
                    axisLabel: { color: '#c084fc' }
                }
            ],
            yAxis: {
                type: 'category',
                data: topFiles.map(f => f.name),
                axisLine: { lineStyle: { color: 'rgba(51, 65, 85, 0.8)' } },
                axisTick: { show: false },
                axisLabel: { color: '#f8fafc', fontSize: 12, fontWeight: 500 }
            },
            series: [
                {
                    name: '代码行数',
                    type: 'bar',
                    xAxisIndex: 0,
                    data: topFiles.map(f => f.lines),
                    barMaxWidth: 14,
                    itemStyle: {
                        borderRadius: [0, 4, 4, 0],
                        color: new echarts.graphic.LinearGradient(1, 0, 0, 0, [
                            { offset: 0, color: '#38bdf8' },
                            { offset: 1, color: '#0284c7' }
                        ])
                    }
                },
                {
                    name: '字符数',
                    type: 'bar',
                    xAxisIndex: 1,
                    data: topFiles.map(f => f.chars),
                    barMaxWidth: 14,
                    itemStyle: {
                        borderRadius: [0, 4, 4, 0],
                        color: new echarts.graphic.LinearGradient(1, 0, 0, 0, [
                            { offset: 0, color: '#c084fc' },
                            { offset: 1, color: '#7c3aed' }
                        ])
                    }
                }
            ]
        }, true);
    }

    function toggleLangFilter(lang) {
        if (langFilterSelect.value === lang) {
            langFilterSelect.value = '';
        } else {
            langFilterSelect.value = lang;
        }
        syncLangRowHighlight();
        renderFiles();
    }

    function syncLangRowHighlight() {
        const activeLang = langFilterSelect.value;
        langTableBody.querySelectorAll('tr').forEach(tr => {
            tr.classList.toggle('active-filter', !!activeLang && tr.dataset.lang === activeLang);
        });
        btnClearFilter.style.display = (activeLang || searchInput.value.trim()) ? 'inline-flex' : 'none';
    }

    function getFilteredAndSortedFiles() {
        const keyword = searchInput.value.toLowerCase().trim();
        const selectedLang = langFilterSelect.value;

        let result = allFiles.filter(file => {
            if (selectedLang && file.language !== selectedLang) return false;
            if (keyword) {
                return file.name.toLowerCase().includes(keyword) ||
                       file.path.toLowerCase().includes(keyword) ||
                       file.language.toLowerCase().includes(keyword);
            }
            return true;
        });

        result.sort((a, b) => {
            const valA = currentSortColumn === 'name' ? a.name.toLowerCase() : a[currentSortColumn];
            const valB = currentSortColumn === 'name' ? b.name.toLowerCase() : b[currentSortColumn];
            if (typeof valA === 'string') {
                return currentSortAscending ? valA.localeCompare(valB) : valB.localeCompare(valA);
            }
            return currentSortAscending ? valA - valB : valB - valA;
        });

        return result;
    }

    function updateTableHeadersUI() {
        sortableHeaders.forEach(th => {
            const col = th.getAttribute('data-sort');
            let text = th.textContent.replace(/ [↕↑↓]/g, '');
            text += col === currentSortColumn ? (currentSortAscending ? ' ↑' : ' ↓') : ' ↕';
            th.textContent = text;
        });
    }

    function renderFiles() {
        const files = getFilteredAndSortedFiles();
        fileCountBadge.textContent = `${files.length} / ${allFiles.length} 个文件`;
        fileTableBody.innerHTML = '';

        if (files.length === 0) {
            fileTableBody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:30px;">暂无匹配文件</td></tr>';
            return;
        }

        const fragment = document.createDocumentFragment();
        files.forEach(file => {
            const pct = totalLinesCount > 0 ? (file.lines / totalLinesCount) * 100 : 0;
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td class="path-cell" title="完整路径: ${escapeHtml(file.path)}">
                    <span class="file-name-highlight">${escapeHtml(file.name)}</span>
                    <span class="file-subpath">${escapeHtml(extractDirPath(file.path))}</span>
                </td>
                <td><span style="display:inline-block;padding:3px 10px;background:rgba(56,189,248,0.1);border:1px solid rgba(56,189,248,0.2);border-radius:6px;color:var(--accent-blue);font-size:12px;font-weight:500;">${escapeHtml(file.language)}</span></td>
                <td>
                    <div class="mini-bar-wrap">
                        <span>${formatNumber(file.lines)}</span>
                        <div class="mini-bar-track"><div class="mini-bar-fill" style="width:${Math.min(100, Math.max(2, pct * 4))}%"></div></div>
                        <span class="pct-label">${pct.toFixed(1)}%</span>
                    </div>
                </td>
                <td>${formatNumber(file.chars)}</td>
                <td>${formatSize(file.size)}</td>
            `;
            fragment.appendChild(tr);
        });
        fileTableBody.appendChild(fragment);
        updateTableHeadersUI();
        syncLangRowHighlight();
    }

    function populateLangFilter(languages) {
        const prev = langFilterSelect.value;
        langFilterSelect.innerHTML = '<option value="">所有语言/类型</option>';
        Object.keys(languages).sort().forEach(lang => {
            const option = document.createElement('option');
            option.value = lang;
            option.textContent = `${lang} (${languages[lang].files})`;
            if (lang === prev) option.selected = true;
            langFilterSelect.appendChild(option);
        });
    }

    async function fetchStats(manual = false) {
        if (btnRescan) btnRescan.disabled = true;
        try {
            const response = await fetch('/codestatus/api/stats');
            const data = await response.json();

            if (data.status === 'success') {
                currentFolderName = extractFolderName(data.target_directory);
                totalLinesCount = data.total_lines || 0;

                targetDirEl.innerHTML = `
                    <span class="pulse-dot"></span>
                    <span class="dir-text" title="完整路径: ${escapeHtml(data.target_directory)}">${escapeHtml(currentFolderName)}</span>
                `;

                const totalSize = (data.files || []).reduce((s, f) => s + (f.size || 0), 0);
                statFilesEl.textContent = formatNumber(data.total_files);
                statTotalSizeEl.textContent = `总体积: ${formatSize(totalSize)}`;

                statLinesEl.textContent = formatNumber(data.total_lines);
                const avgLines = data.total_files ? Math.round(data.total_lines / data.total_files) : 0;
                statAvgLinesSubEl.textContent = `均 ${formatNumber(avgLines)} 行 / 文件`;

                statCharsEl.textContent = formatNumber(data.total_chars);
                const charsPerLine = data.total_lines ? (data.total_chars / data.total_lines).toFixed(1) : '0';
                statDensitySubEl.textContent = `平均行宽: ${charsPerLine} 字符/行`;

                renderGitSummary(data.git_summary);

                const sortedLangs = Object.entries(data.languages).sort((a, b) => b[1].lines - a[1].lines);
                if (sortedLangs.length > 0) {
                    const [topLang, topStats] = sortedLangs[0];
                    const topPct = totalLinesCount ? ((topStats.lines / totalLinesCount) * 100).toFixed(1) : '0';
                    statTopLangEl.textContent = topLang;
                    statTopLangSubEl.textContent = `占比 ${topPct}% · ${formatNumber(topStats.files)} 文件`;
                } else {
                    statTopLangEl.textContent = '-';
                    statTopLangSubEl.textContent = '-';
                }

                if (data.files && data.files.length > 0) {
                    const maxFile = [...data.files].sort((a, b) => b.lines - a.lines)[0];
                    statMaxFileEl.textContent = maxFile.path;
                    statMaxFileEl.title = maxFile.path;
                    statMaxMetaEl.innerHTML = `行数: <span style="color:var(--accent-blue);font-family:monospace;">${formatNumber(maxFile.lines)}</span> | 字符: <span style="color:var(--accent-purple);font-family:monospace;">${formatNumber(maxFile.chars)}</span> | 大小: ${formatSize(maxFile.size)}`;

                    const avgChars = Math.round(data.total_chars / data.total_files);
                    const avgSize = Math.round(totalSize / data.total_files);
                    statAvgLinesEl.textContent = `${formatNumber(avgLines)} 行`;
                    statAvgCharsEl.textContent = `${formatNumber(avgChars)} 字符`;
                    statAvgSizeEl.textContent = formatSize(avgSize);
                } else {
                    statMaxFileEl.textContent = '无文件';
                    statMaxMetaEl.textContent = '-';
                    statAvgLinesEl.textContent = '0 行';
                    statAvgCharsEl.textContent = '0 字符';
                    statAvgSizeEl.textContent = '0 B';
                }

                langCountBadge.textContent = `${sortedLangs.length} 种语言`;
                langTableBody.innerHTML = '';
                const langFragment = document.createDocumentFragment();
                sortedLangs.forEach(([lang, stats]) => {
                    const pct = totalLinesCount ? (stats.lines / totalLinesCount) * 100 : 0;
                    const tr = document.createElement('tr');
                    tr.className = 'lang-row-clickable';
                    tr.dataset.lang = lang;
                    tr.innerHTML = `
                        <td><strong style="color:var(--text-main);">${escapeHtml(lang)}</strong></td>
                        <td>${formatNumber(stats.files)}</td>
                        <td>
                            <div class="mini-bar-wrap">
                                <span style="color:var(--accent-blue);font-weight:600;">${formatNumber(stats.lines)}</span>
                                <span class="pct-label">(${pct.toFixed(1)}%)</span>
                            </div>
                        </td>
                        <td>${formatNumber(stats.chars)}</td>
                    `;
                    tr.addEventListener('click', () => toggleLangFilter(lang));
                    langFragment.appendChild(tr);
                });
                langTableBody.appendChild(langFragment);

                populateLangFilter(data.languages);

                allFiles = data.files.map(f => ({ ...f, name: extractFileName(f.path) }));

                initECharts(data.languages);
                initPieChart(data.languages);
                initDirChart(allFiles);
                initTopChart(allFiles);
                renderFiles();

                if (manual) showToast('代码统计已重新扫描更新', 'success');
            } else {
                targetDirEl.innerHTML = '<span class="dir-text" style="color:#f43f5e;">获取统计数据失败</span>';
            }
        } catch (e) {
            console.error('获取代码统计异常:', e);
            targetDirEl.innerHTML = '<span class="dir-text" style="color:#f43f5e;">请求错误，请检查服务器状态</span>';
            showToast('请求代码统计失败', 'error');
        } finally {
            if (btnRescan) btnRescan.disabled = false;
        }
    }

    // 窗口自适应
    window.addEventListener('resize', () => {
        if (myChart) myChart.resize();
        if (pieChart) pieChart.resize();
        if (dirChart) dirChart.resize();
        if (topChart) topChart.resize();
    });

    // 图表显隐控制
    toggleLangChartCheckbox.addEventListener('change', (e) => {
        sectionLangChart.style.display = e.target.checked ? 'grid' : 'none';
        if (e.target.checked) {
            if (myChart) myChart.resize();
            if (pieChart) pieChart.resize();
        }
    });

    toggleDirChartCheckbox.addEventListener('change', (e) => {
        sectionDirChart.style.display = e.target.checked ? 'block' : 'none';
        if (e.target.checked && dirChart) dirChart.resize();
    });

    toggleTopChartCheckbox.addEventListener('change', (e) => {
        sectionTopChart.style.display = e.target.checked ? 'block' : 'none';
        if (e.target.checked && topChart) topChart.resize();
    });

    // 搜索与筛选
    searchInput.addEventListener('input', () => renderFiles());
    langFilterSelect.addEventListener('change', () => renderFiles());
    btnClearFilter.addEventListener('click', () => {
        searchInput.value = '';
        langFilterSelect.value = '';
        renderFiles();
    });

    sortableHeaders.forEach(th => {
        th.addEventListener('click', () => {
            const col = th.getAttribute('data-sort');
            if (currentSortColumn === col) {
                currentSortAscending = !currentSortAscending;
            } else {
                currentSortColumn = col;
                currentSortAscending = (col === 'name' || col === 'language');
            }
            renderFiles();
        });
    });

    btnRescan.addEventListener('click', () => fetchStats(true));
    btnExportScreenshot.addEventListener('click', () => {
        if (typeof window.captureStatsScreenshot === 'function') {
            window.captureStatsScreenshot({
                targetSelector: '#codestatus-capture-root',
                filePrefix: `${currentFolderName}-codestatus`,
                buttonEl: btnExportScreenshot,
                onStatus: showToast
            });
        }
    });

    fetchStats(false);
});
