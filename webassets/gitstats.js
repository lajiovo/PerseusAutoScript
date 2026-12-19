document.addEventListener('DOMContentLoaded', () => {
    let statsData = null;
    let currentGranularity = 'daily';
    let currentRankingMetric = 'by_total_changes';

    let trendChart = null;
    let heatmapChart = null;
    let hourlyChart = null;
    let weekdayChart = null;
    let rankingChart = null;

    const repoBadge = document.getElementById('repo-badge');
    const branchPill = document.getElementById('stats-branch-pill');
    const cacheBadge = document.getElementById('cache-status-badge');
    const excludeMergesToggle = document.getElementById('exclude-merges-toggle');
    const btnIncRefresh = document.getElementById('btn-incremental-refresh');
    const btnForceRebuild = document.getElementById('btn-force-rebuild');
    const btnExportScreenshot = document.getElementById('btn-export-screenshot');

    const kpiCommits = document.getElementById('kpi-commits');
    const kpiCommitsSub = document.getElementById('kpi-commits-sub');
    const kpiChurn = document.getElementById('kpi-churn');
    const kpiChurnSub = document.getElementById('kpi-churn-sub');
    const kpiAuthors = document.getElementById('kpi-authors');
    const kpiActiveDays = document.getElementById('kpi-active-days');
    const kpiAvgChanges = document.getElementById('kpi-avg-changes');
    const kpiDateRange = document.getElementById('kpi-date-range');

    const rankingTableBody = document.querySelector('#ranking-table tbody');
    const authorsTableBody = document.querySelector('#authors-table tbody');
    const hotspotsTableBody = document.querySelector('#hotspots-table tbody');
    const authorsCountBadge = document.getElementById('authors-count-badge');
    const hotspotsCountBadge = document.getElementById('hotspots-count-badge');

    const modal = document.getElementById('commit-detail-modal');
    const modalTitle = document.getElementById('modal-commit-title');
    const modalMeta = document.getElementById('modal-commit-meta');
    const modalBody = document.getElementById('modal-commit-body');
    const modalFiles = document.getElementById('modal-commit-files');
    const modalDiff = document.getElementById('modal-commit-diff');
    const modalEditLink = document.getElementById('modal-edit-link');
    const modalCloseBtn = document.getElementById('modal-close-btn');

    function showToast(msg, type = 'info') {
        const container = document.getElementById('toast-container');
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

    function fmtNum(n) {
        return Number(n || 0).toLocaleString();
    }

    function fmtDate(iso) {
        if (!iso) return '-';
        return iso.replace('T', ' ').slice(0, 16);
    }

    function extractFolderName(p) {
        if (!p) return '未知仓库';
        const clean = p.replace(/[/\\]+$/, '');
        const idx = Math.max(clean.lastIndexOf('/'), clean.lastIndexOf('\\'));
        return idx >= 0 ? clean.slice(idx + 1) : clean;
    }

    function renderDiffHtml(diffText) {
        if (!diffText) return '<div class="empty-state">该提交无文本 Diff 内容</div>';
        return diffText.split('\n').map(line => {
            let cls = 'diff-line';
            if (line.startsWith('+++') || line.startsWith('---') || line.startsWith('diff --git') || line.startsWith('index ')) {
                cls += ' diff-meta';
            } else if (line.startsWith('@@')) {
                cls += ' diff-hunk';
            } else if (line.startsWith('+')) {
                cls += ' diff-add';
            } else if (line.startsWith('-')) {
                cls += ' diff-del';
            }
            return `<div class="${cls}">${escapeHtml(line) || ' '}</div>`;
        }).join('');
    }

    function updateCacheBadge(cacheInfo) {
        if (!cacheInfo) return;
        const modeMap = {
            cache_hit: '⚡ 缓存命中',
            incremental: `🔄 增量更新 (+${cacheInfo.added_count})`,
            incremental_rebased: `🔄 变基增量同步 (+${cacheInfo.added_count})`,
            full_rebuild: '🛠️ 全量重建缓存',
            empty: '📭 空仓库'
        };
        const label = modeMap[cacheInfo.mode] || cacheInfo.mode;
        cacheBadge.textContent = `${label} · ${cacheInfo.elapsed_ms} ms`;
        cacheBadge.classList.toggle('rebuilt', cacheInfo.mode === 'full_rebuild');
        cacheBadge.title = `HEAD: ${cacheInfo.head_hash || '-'}\n更新时间: ${cacheInfo.updated_at || '-'}`;
        branchPill.textContent = `🌿 ${cacheInfo.branch || 'HEAD'}`;
    }

    function renderKPIs(summary) {
        kpiCommits.textContent = fmtNum(summary.total_commits);
        kpiCommitsSub.textContent = `含 Merge 总计 ${fmtNum(summary.all_commits_including_merges)} (Merge ${fmtNum(summary.merge_commits)})`;

        kpiChurn.textContent = fmtNum(summary.total_insertions + summary.total_deletions);
        kpiChurnSub.innerHTML = `<span class="add-text">+${fmtNum(summary.total_insertions)}</span> / <span class="del-text">-${fmtNum(summary.total_deletions)}</span> · 净增 <span class="net-text">${summary.net_lines >= 0 ? '+' : ''}${fmtNum(summary.net_lines)}</span>`;

        kpiAuthors.textContent = `${fmtNum(summary.total_authors)} 人`;
        kpiActiveDays.textContent = `累计活跃 ${fmtNum(summary.active_days)} 天`;

        kpiAvgChanges.textContent = `${summary.avg_changes_per_commit} 行`;
        const startD = (summary.first_commit_date || '').slice(0, 10);
        const endD = (summary.last_commit_date || '').slice(0, 10);
        kpiDateRange.textContent = startD ? `${startD} ~ ${endD} · 均改 ${summary.avg_files_per_commit} 文件` : '-';
    }

    function renderTrendChart() {
        if (!statsData) return;
        const dom = document.getElementById('chart-trend');
        if (!trendChart) trendChart = echarts.init(dom, 'dark');

        const list = statsData.timeline[currentGranularity] || [];
        const xKey = currentGranularity === 'daily' ? 'date' : (currentGranularity === 'weekly' ? 'week' : 'month');
        const labels = list.map(i => i[xKey]);
        const commits = list.map(i => i.commits);
        const insertions = list.map(i => i.insertions);
        const deletions = list.map(i => i.deletions);

        trendChart.setOption({
            backgroundColor: 'transparent',
            tooltip: {
                trigger: 'axis',
                backgroundColor: 'rgba(15, 23, 42, 0.94)',
                borderColor: 'rgba(56, 189, 248, 0.4)'
            },
            legend: {
                data: ['提交次数', '新增行数', '删除行数'],
                textStyle: { color: '#94a3b8' },
                top: 4
            },
            grid: { top: 45, left: 55, right: 55, bottom: 55, containLabel: true },
            dataZoom: [
                { type: 'inside', start: labels.length > 60 ? 60 : 0, end: 100 },
                { type: 'slider', height: 22, bottom: 8, borderColor: 'rgba(51,65,85,0.5)' }
            ],
            xAxis: {
                type: 'category',
                data: labels,
                axisLabel: { color: '#94a3b8' },
                axisLine: { lineStyle: { color: 'rgba(51,65,85,0.8)' } }
            },
            yAxis: [
                {
                    type: 'value',
                    name: '提交数',
                    axisLabel: { color: '#38bdf8' },
                    splitLine: { lineStyle: { color: 'rgba(51,65,85,0.25)', type: 'dashed' } }
                },
                {
                    type: 'value',
                    name: '变更行数',
                    axisLabel: { color: '#94a3b8' },
                    splitLine: { show: false }
                }
            ],
            series: [
                {
                    name: '提交次数',
                    type: 'bar',
                    yAxisIndex: 0,
                    data: commits,
                    barMaxWidth: 24,
                    itemStyle: { color: '#38bdf8', borderRadius: [4, 4, 0, 0] }
                },
                {
                    name: '新增行数',
                    type: 'line',
                    yAxisIndex: 1,
                    smooth: true,
                    showSymbol: false,
                    data: insertions,
                    lineStyle: { color: '#4ade80', width: 2 },
                    itemStyle: { color: '#4ade80' },
                    areaStyle: { color: 'rgba(74, 222, 128, 0.08)' }
                },
                {
                    name: '删除行数',
                    type: 'line',
                    yAxisIndex: 1,
                    smooth: true,
                    showSymbol: false,
                    data: deletions,
                    lineStyle: { color: '#fb7185', width: 2 },
                    itemStyle: { color: '#fb7185' },
                    areaStyle: { color: 'rgba(251, 113, 133, 0.06)' }
                }
            ]
        }, true);
    }

    function renderHeatmapChart() {
        if (!statsData || !statsData.heatmap) return;
        const dom = document.getElementById('chart-heatmap');
        if (!heatmapChart) heatmapChart = echarts.init(dom, 'dark');

        const hm = statsData.heatmap;
        const maxVal = Math.max(1, ...hm.data.map(d => d[1]));
        const totalYearCommits = hm.data.reduce((s, d) => s + d[1], 0);
        document.getElementById('heatmap-badge').textContent = `近 365 天共 ${fmtNum(totalYearCommits)} 次提交`;

        heatmapChart.setOption({
            backgroundColor: 'transparent',
            tooltip: {
                position: 'top',
                backgroundColor: 'rgba(15, 23, 42, 0.94)',
                borderColor: 'rgba(56, 189, 248, 0.4)',
                formatter: p => `${p.value[0]}：<strong>${p.value[1]}</strong> 次提交`
            },
            visualMap: {
                min: 0,
                max: maxVal,
                show: true,
                orient: 'horizontal',
                right: 20,
                bottom: 4,
                inRange: {
                    color: ['#0f172a', '#0c4a6e', '#0284c7', '#38bdf8', '#4ade80']
                },
                textStyle: { color: '#94a3b8', fontSize: 11 }
            },
            calendar: {
                top: 32,
                left: 42,
                right: 20,
                bottom: 40,
                cellSize: ['auto', 15],
                range: hm.range,
                itemStyle: {
                    borderWidth: 2,
                    borderColor: '#060913',
                    borderRadius: 3
                },
                yearLabel: { color: '#94a3b8' },
                monthLabel: { color: '#94a3b8' },
                dayLabel: { color: '#64748b', firstDay: 1, nameMap: 'ZH' },
                splitLine: { show: false }
            },
            series: [{
                type: 'heatmap',
                coordinateSystem: 'calendar',
                data: hm.data
            }]
        }, true);
    }

    function renderTimeDistributionCharts() {
        if (!statsData) return;

        const hourlyDom = document.getElementById('chart-hourly');
        if (!hourlyChart) hourlyChart = echarts.init(hourlyDom, 'dark');
        hourlyChart.setOption({
            backgroundColor: 'transparent',
            tooltip: { trigger: 'axis', backgroundColor: 'rgba(15, 23, 42, 0.94)' },
            grid: { top: 20, left: 40, right: 16, bottom: 28, containLabel: true },
            xAxis: {
                type: 'category',
                data: Array.from({ length: 24 }, (_, i) => `${String(i).padStart(2, '0')}时`),
                axisLabel: { color: '#94a3b8', fontSize: 11 }
            },
            yAxis: {
                type: 'value',
                axisLabel: { color: '#94a3b8' },
                splitLine: { lineStyle: { color: 'rgba(51,65,85,0.25)', type: 'dashed' } }
            },
            series: [{
                name: '提交次数',
                type: 'bar',
                data: statsData.hourly || [],
                itemStyle: {
                    borderRadius: [4, 4, 0, 0],
                    color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                        { offset: 0, color: '#c084fc' },
                        { offset: 1, color: '#6366f1' }
                    ])
                }
            }]
        }, true);

        const weekDom = document.getElementById('chart-weekday');
        if (!weekdayChart) weekdayChart = echarts.init(weekDom, 'dark');
        weekdayChart.setOption({
            backgroundColor: 'transparent',
            tooltip: { trigger: 'axis', backgroundColor: 'rgba(15, 23, 42, 0.94)' },
            grid: { top: 20, left: 40, right: 16, bottom: 28, containLabel: true },
            xAxis: {
                type: 'category',
                data: ['周一', '周二', '周三', '周四', '周五', '周六', '周日'],
                axisLabel: { color: '#94a3b8' }
            },
            yAxis: {
                type: 'value',
                axisLabel: { color: '#94a3b8' },
                splitLine: { lineStyle: { color: 'rgba(51,65,85,0.25)', type: 'dashed' } }
            },
            series: [{
                name: '提交次数',
                type: 'bar',
                barMaxWidth: 36,
                data: statsData.weekday || [],
                itemStyle: {
                    borderRadius: [6, 6, 0, 0],
                    color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                        { offset: 0, color: '#4ade80' },
                        { offset: 1, color: '#0ea5e9' }
                    ])
                }
            }]
        }, true);
    }

    function renderRankingSection() {
        if (!statsData || !statsData.rankings) return;
        const list = statsData.rankings[currentRankingMetric] || [];

        const dom = document.getElementById('chart-ranking');
        if (!rankingChart) rankingChart = echarts.init(dom, 'dark');

        const topForChart = list.slice(0, 15).reverse();
        const yLabels = topForChart.map(c => `${c.short_hash} ${c.subject.slice(0, 22)}${c.subject.length > 22 ? '…' : ''}`);

        let series = [];
        if (currentRankingMetric === 'by_files_changed') {
            series = [{
                name: '修改文件数',
                type: 'bar',
                barMaxWidth: 18,
                data: topForChart.map(c => c.files_changed),
                itemStyle: { color: '#38bdf8', borderRadius: [0, 4, 4, 0] }
            }];
        } else if (currentRankingMetric === 'by_insertions') {
            series = [{
                name: '新增行数',
                type: 'bar',
                barMaxWidth: 18,
                data: topForChart.map(c => c.insertions),
                itemStyle: { color: '#4ade80', borderRadius: [0, 4, 4, 0] }
            }];
        } else if (currentRankingMetric === 'by_deletions') {
            series = [{
                name: '删除行数',
                type: 'bar',
                barMaxWidth: 18,
                data: topForChart.map(c => c.deletions),
                itemStyle: { color: '#fb7185', borderRadius: [0, 4, 4, 0] }
            }];
        } else {
            series = [
                {
                    name: '新增行数',
                    type: 'bar',
                    stack: 'churn',
                    barMaxWidth: 18,
                    data: topForChart.map(c => c.insertions),
                    itemStyle: { color: '#4ade80' }
                },
                {
                    name: '删除行数',
                    type: 'bar',
                    stack: 'churn',
                    barMaxWidth: 18,
                    data: topForChart.map(c => c.deletions),
                    itemStyle: { color: '#fb7185', borderRadius: [0, 4, 4, 0] }
                }
            ];
        }

        rankingChart.setOption({
            backgroundColor: 'transparent',
            tooltip: {
                trigger: 'axis',
                axisPointer: { type: 'shadow' },
                backgroundColor: 'rgba(15, 23, 42, 0.94)',
                formatter: params => {
                    const idx = params[0].dataIndex;
                    const c = topForChart[idx];
                    return `
                        <div style="font-weight:700;color:#38bdf8;margin-bottom:4px;">${escapeHtml(c.short_hash)} · ${escapeHtml(c.subject)}</div>
                        <div style="font-size:12px;color:#94a3b8;margin-bottom:6px;">${escapeHtml(c.author_name)} | ${fmtDate(c.author_date)}</div>
                        <div>新增: <span style="color:#4ade80;font-weight:700;">+${fmtNum(c.insertions)}</span> | 删除: <span style="color:#fb7185;font-weight:700;">-${fmtNum(c.deletions)}</span> | 文件: <strong>${c.files_changed}</strong></div>
                    `;
                }
            },
            legend: { textStyle: { color: '#94a3b8' }, top: 2 },
            grid: { top: 34, left: 10, right: 30, bottom: 20, containLabel: true },
            xAxis: {
                type: 'value',
                axisLabel: { color: '#94a3b8' },
                splitLine: { lineStyle: { color: 'rgba(51,65,85,0.25)', type: 'dashed' } }
            },
            yAxis: {
                type: 'category',
                data: yLabels,
                axisLabel: { color: '#e2e8f0', fontSize: 12 }
            },
            series
        }, true);

        rankingChart.off('click');
        rankingChart.on('click', params => {
            const c = topForChart[params.dataIndex];
            if (c) openCommitModal(c.hash);
        });

        rankingTableBody.innerHTML = '';
        if (!list.length) {
            rankingTableBody.innerHTML = '<tr><td colspan="9" class="empty-state">暂无提交排行数据</td></tr>';
            return;
        }

        const frag = document.createDocumentFragment();
        list.forEach((c, idx) => {
            const tr = document.createElement('tr');
            tr.className = 'clickable-row';
            tr.innerHTML = `
                <td><strong>#${idx + 1}</strong></td>
                <td><span class="commit-hash">${escapeHtml(c.short_hash)}</span>${c.is_merge ? '<span class="tag-badge tag-merge">Merge</span>' : ''}</td>
                <td class="subject-cell" title="${escapeHtml(c.subject)}">${escapeHtml(c.subject)}</td>
                <td>${escapeHtml(c.author_name)}</td>
                <td style="font-family:monospace;font-size:12px;color:var(--text-muted);">${fmtDate(c.author_date)}</td>
                <td>${fmtNum(c.files_changed)}</td>
                <td><span class="add-text">+${fmtNum(c.insertions)}</span> / <span class="del-text">-${fmtNum(c.deletions)}</span></td>
                <td><strong class="net-text">${fmtNum(c.total_changes)}</strong></td>
                <td>
                    <button class="btn btn-xs btn-detail" data-hash="${escapeHtml(c.hash)}">详情</button>
                    <a class="btn btn-xs" href="gitworkbench.html?edit=${encodeURIComponent(c.hash)}">编辑</a>
                </td>
            `;
            tr.addEventListener('click', (e) => {
                if (e.target.closest('a')) return;
                openCommitModal(c.hash);
            });
            frag.appendChild(tr);
        });
        rankingTableBody.appendChild(frag);
    }

    function renderAuthorsAndHotspots() {
        const authors = statsData.authors || [];
        authorsCountBadge.textContent = `${authors.length} 人`;
        authorsTableBody.innerHTML = '';
        if (!authors.length) {
            authorsTableBody.innerHTML = '<tr><td colspan="5" class="empty-state">暂无数据</td></tr>';
        } else {
            const frag = document.createDocumentFragment();
            authors.forEach(a => {
                const tr = document.createElement('tr');
                tr.innerHTML = `
                    <td><strong style="color:var(--text-main);">${escapeHtml(a.name)}</strong><div style="font-size:11px;color:var(--text-muted);">${escapeHtml(a.email)}</div></td>
                    <td><strong>${fmtNum(a.commits)}</strong></td>
                    <td>${fmtNum(a.active_days)} 天</td>
                    <td><span class="add-text">+${fmtNum(a.insertions)}</span> / <span class="del-text">-${fmtNum(a.deletions)}</span></td>
                    <td><span class="net-text">${a.net_lines >= 0 ? '+' : ''}${fmtNum(a.net_lines)}</span></td>
                `;
                frag.appendChild(tr);
            });
            authorsTableBody.appendChild(frag);
        }

        const hotspots = statsData.file_hotspots || [];
        hotspotsCountBadge.textContent = `${hotspots.length} 个文件`;
        hotspotsTableBody.innerHTML = '';
        if (!hotspots.length) {
            hotspotsTableBody.innerHTML = '<tr><td colspan="5" class="empty-state">暂无数据</td></tr>';
        } else {
            const frag = document.createDocumentFragment();
            hotspots.forEach(f => {
                const tr = document.createElement('tr');
                tr.innerHTML = `
                    <td class="path-cell" title="${escapeHtml(f.path)}"><span class="file-name-highlight">${escapeHtml(f.path)}</span></td>
                    <td><strong>${fmtNum(f.commits)} 次</strong></td>
                    <td><span class="add-text">+${fmtNum(f.insertions)}</span></td>
                    <td><span class="del-text">-${fmtNum(f.deletions)}</span></td>
                    <td><span class="net-text">${fmtNum(f.total_changes)}</span></td>
                `;
                frag.appendChild(tr);
            });
            hotspotsTableBody.appendChild(frag);
        }
    }

    async function openCommitModal(hash) {
        modal.classList.add('open');
        modalTitle.textContent = `提交详情 · ${hash.slice(0, 8)}`;
        modalMeta.innerHTML = '载入中...';
        modalBody.style.display = 'none';
        modalFiles.innerHTML = '';
        modalDiff.innerHTML = '<div class="empty-state">正在读取 Diff...</div>';
        modalEditLink.href = `gitworkbench.html?edit=${encodeURIComponent(hash)}`;

        try {
            const res = await fetch(`/git/api/commit/${encodeURIComponent(hash)}`);
            const data = await res.json();
            if (data.status !== 'success') {
                modalDiff.innerHTML = `<div class="empty-state">${escapeHtml(data.message || '加载失败')}</div>`;
                return;
            }
            const c = data.commit;
            modalTitle.textContent = `${c.short_hash} · ${c.subject}`;
            modalMeta.innerHTML = `
                <span>👤 <strong>${escapeHtml(c.author_name)}</strong> (${escapeHtml(c.author_email)})</span>
                <span>🕒 ${fmtDate(c.author_date)}</span>
                <span>📄 ${c.files_changed} 文件</span>
                <span><span class="add-text">+${fmtNum(c.insertions)}</span> / <span class="del-text">-${fmtNum(c.deletions)}</span></span>
            `;
            if (c.body) {
                modalBody.textContent = c.body;
                modalBody.style.display = 'block';
            }
            if (c.files && c.files.length) {
                modalFiles.innerHTML = `
                    <div style="font-size:12px;color:var(--text-muted);margin-bottom:6px;">变更文件 (${c.files.length})</div>
                    <div style="display:flex;flex-wrap:wrap;gap:6px;">
                        ${c.files.map(f => `
                            <span style="font-family:monospace;font-size:12px;padding:3px 8px;border-radius:6px;background:rgba(15,23,42,0.9);border:1px solid var(--border-color);">
                                ${escapeHtml(f.path)}
                                ${f.binary ? '<span style="color:#94a3b8;">(binary)</span>' : `<span class="add-text">+${f.added}</span> <span class="del-text">-${f.deleted}</span>`}
                            </span>
                        `).join('')}
                    </div>
                `;
            }
            modalDiff.innerHTML = renderDiffHtml(c.diff);
        } catch (err) {
            modalDiff.innerHTML = `<div class="empty-state">请求异常: ${escapeHtml(err.message)}</div>`;
        }
    }

    async function loadStats(forceRefresh = false) {
        btnIncRefresh.disabled = true;
        btnForceRebuild.disabled = true;
        cacheBadge.textContent = forceRefresh ? '🛠️ 正在全量重建缓存...' : '🔄 正在检查/同步缓存...';

        try {
            const excludeMerges = excludeMergesToggle.checked ? '1' : '0';
            const refreshFlag = forceRefresh ? '1' : '0';
            const res = await fetch(`/git/api/stats?refresh=${refreshFlag}&exclude_merges=${excludeMerges}&top=20`);
            const data = await res.json();
            if (data.status !== 'success') {
                showToast(data.message || '加载 Git 统计失败', 'error');
                cacheBadge.textContent = '❌ 读取失败';
                return;
            }
            statsData = data;
            repoBadge.innerHTML = `<span class="pulse-dot"></span><span class="dir-text" title="${escapeHtml(data.repo_path)}">${escapeHtml(extractFolderName(data.repo_path))}</span>`;
            updateCacheBadge(data.cache_info);
            renderKPIs(data.summary);
            renderTrendChart();
            renderHeatmapChart();
            renderTimeDistributionCharts();
            renderRankingSection();
            renderAuthorsAndHotspots();
            if (forceRefresh) showToast('Git 历史缓存已全量重建', 'success');
        } catch (err) {
            showToast(`请求失败: ${err.message}`, 'error');
            cacheBadge.textContent = '❌ 网络异常';
        } finally {
            btnIncRefresh.disabled = false;
            btnForceRebuild.disabled = false;
        }
    }

    // 事件绑定
    document.querySelectorAll('#granularity-control .seg-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('#granularity-control .seg-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            currentGranularity = btn.dataset.granularity;
            renderTrendChart();
        });
    });

    document.querySelectorAll('#ranking-metric-control .seg-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('#ranking-metric-control .seg-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            currentRankingMetric = btn.dataset.metric;
            renderRankingSection();
        });
    });

    excludeMergesToggle.addEventListener('change', () => loadStats(false));
    btnIncRefresh.addEventListener('click', () => loadStats(false));
    btnForceRebuild.addEventListener('click', () => loadStats(true));
    if (btnExportScreenshot) {
        btnExportScreenshot.addEventListener('click', () => {
            if (typeof window.captureStatsScreenshot === 'function') {
                const repoName = statsData ? extractFolderName(statsData.repo_path) : 'repo';
                window.captureStatsScreenshot({
                    targetSelector: '#gitstats-capture-root',
                    filePrefix: `${repoName}-gitstats`,
                    buttonEl: btnExportScreenshot,
                    onStatus: showToast
                });
            }
        });
    }

    modalCloseBtn.addEventListener('click', () => modal.classList.remove('open'));
    modal.addEventListener('click', (e) => {
        if (e.target === modal) modal.classList.remove('open');
    });

    window.addEventListener('resize', () => {
        if (trendChart) trendChart.resize();
        if (heatmapChart) heatmapChart.resize();
        if (hourlyChart) hourlyChart.resize();
        if (weekdayChart) weekdayChart.resize();
        if (rankingChart) rankingChart.resize();
    });

    loadStats(false);
});
