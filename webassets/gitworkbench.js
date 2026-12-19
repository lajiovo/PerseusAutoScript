document.addEventListener('DOMContentLoaded', () => {
    let currentStatus = null;
    let currentPage = 1;
    let totalPages = 1;
    let editingCommit = null;
    let viewingCommit = null;
    let searchTimer = null;

    const repoBadge = document.getElementById('repo-badge');
    const branchSelect = document.getElementById('branch-select');
    const syncStatusPill = document.getElementById('sync-status-pill');
    const stashCountEl = document.getElementById('stash-count');

    const workingTreeBadge = document.getElementById('working-tree-badge');
    const stagedCountEl = document.getElementById('staged-count');
    const unstagedCountEl = document.getElementById('unstaged-count');
    const stagedListEl = document.getElementById('staged-list');
    const unstagedListEl = document.getElementById('unstaged-list');

    const commitAmendToggle = document.getElementById('commit-amend-toggle');
    const commitSubjectInput = document.getElementById('commit-subject');
    const commitBodyInput = document.getElementById('commit-body');
    const btnSubmitCommit = document.getElementById('btn-submit-commit');

    const diffPanelTitle = document.getElementById('diff-panel-title');
    const diffPanelBadge = document.getElementById('diff-panel-badge');
    const workingDiffViewer = document.getElementById('working-diff-viewer');

    const commitsTotalBadge = document.getElementById('commits-total-badge');
    const commitSearchInput = document.getElementById('commit-search-input');
    const commitAuthorFilter = document.getElementById('commit-author-filter');
    const historyExcludeMerges = document.getElementById('history-exclude-merges');
    const commitsTableBody = document.querySelector('#commits-table tbody');
    const paginationInfo = document.getElementById('pagination-info');
    const btnPrevPage = document.getElementById('btn-prev-page');
    const btnNextPage = document.getElementById('btn-next-page');

    // Modals
    const editModal = document.getElementById('edit-msg-modal');
    const editCommitInfo = document.getElementById('edit-commit-info');
    const editCommitWarning = document.getElementById('edit-commit-warning');
    const editSubjectInput = document.getElementById('edit-subject-input');
    const editBodyInput = document.getElementById('edit-body-input');
    const editModalSave = document.getElementById('edit-modal-save');

    const detailModal = document.getElementById('commit-detail-modal');
    const detailModalTitle = document.getElementById('detail-modal-title');
    const detailModalMeta = document.getElementById('detail-modal-meta');
    const detailModalBody = document.getElementById('detail-modal-body');
    const detailModalFiles = document.getElementById('detail-modal-files');
    const detailModalDiff = document.getElementById('detail-modal-diff');
    const detailModalEditBtn = document.getElementById('detail-modal-edit-btn');

    const stashModal = document.getElementById('stash-modal');
    const stashListEl = document.getElementById('stash-list');
    const stashMsgInput = document.getElementById('stash-msg-input');

    const branchModal = document.getElementById('new-branch-modal');
    const newBranchNameInput = document.getElementById('new-branch-name');
    const newBranchCheckout = document.getElementById('new-branch-checkout');

    function showToast(msg, type = 'info') {
        const container = document.getElementById('toast-container');
        const el = document.createElement('div');
        el.className = `toast ${type}`;
        el.textContent = msg;
        container.appendChild(el);
        setTimeout(() => el.remove(), 3800);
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

    function statusCodeClass(code) {
        if (code.includes('A')) return 'status-A';
        if (code.includes('D')) return 'status-D';
        if (code.includes('R')) return 'status-R';
        if (code.includes('?')) return 'status-U';
        return 'status-M';
    }

    function renderDiffHtml(diffText) {
        if (!diffText) return '<div class="empty-state">无差异内容</div>';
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

    async function apiJson(url, options = {}) {
        const res = await fetch(url, {
            headers: { 'Content-Type': 'application/json' },
            ...options
        });
        const data = await res.json();
        if (!res.ok || data.status !== 'success') {
            throw new Error(data.message || `HTTP ${res.status}`);
        }
        return data;
    }

    // ==================== 加载状态与分支 ====================

    async function loadStatus() {
        try {
            const data = await apiJson('/git/api/status');
            currentStatus = data;

            repoBadge.innerHTML = `<span class="pulse-dot"></span><span class="dir-text" title="${escapeHtml(data.repo_path)}">${escapeHtml(extractFolderName(data.repo_path))}</span>`;

            if (data.remote_branch) {
                syncStatusPill.textContent = `${data.remote_branch} · ↑${data.ahead} ↓${data.behind}`;
                syncStatusPill.classList.toggle('dirty', data.ahead > 0 || data.behind > 0);
            } else {
                syncStatusPill.textContent = '无远程跟踪分支';
                syncStatusPill.classList.remove('dirty');
            }

            const staged = data.staged || [];
            const unstaged = data.unstaged || [];
            const untracked = data.untracked || [];
            const combinedUnstaged = [
                ...unstaged.map(f => ({ ...f, isUntracked: false })),
                ...untracked.map(f => ({ ...f, isUntracked: true }))
            ];

            stagedCountEl.textContent = staged.length;
            unstagedCountEl.textContent = combinedUnstaged.length;

            if (data.is_clean) {
                workingTreeBadge.textContent = '✨ 工作区干净';
            } else {
                workingTreeBadge.textContent = `暂存 ${staged.length} · 待暂存 ${combinedUnstaged.length}`;
            }

            renderStatusList(stagedListEl, staged, true);
            renderStatusList(unstagedListEl, combinedUnstaged, false);
        } catch (err) {
            showToast(`加载状态失败: ${err.message}`, 'error');
        }
    }

    function renderStatusList(container, items, isStaged) {
        container.innerHTML = '';
        if (!items.length) {
            container.innerHTML = `<div class="empty-state" style="padding:14px;">${isStaged ? '暂无已暂存文件' : '暂无未暂存或未跟踪文件'}</div>`;
            return;
        }
        items.forEach(item => {
            const row = document.createElement('div');
            row.className = 'status-file-item';
            const badgeText = item.isUntracked ? 'U' : item.status;
            row.innerHTML = `
                <div class="status-file-left" title="${escapeHtml(item.path)}">
                    <span class="status-code ${statusCodeClass(item.status)}">${escapeHtml(badgeText)}</span>
                    <span class="status-file-path">${escapeHtml(item.path)}</span>
                </div>
                <div class="status-file-actions">
                    ${isStaged
                        ? `<button class="btn btn-xs btn-unstage" title="取消暂存">−</button>`
                        : `<button class="btn btn-xs btn-primary btn-stage" title="暂存">＋</button>
                           <button class="btn btn-xs btn-danger btn-discard" title="放弃修改">↺</button>`
                    }
                </div>
            `;

            row.addEventListener('click', (e) => {
                if (e.target.closest('button')) return;
                document.querySelectorAll('.status-file-item.active').forEach(el => el.classList.remove('active'));
                row.classList.add('active');
                loadWorkingDiff(item.path, isStaged, !!item.isUntracked);
            });

            if (isStaged) {
                row.querySelector('.btn-unstage').addEventListener('click', async () => {
                    try {
                        await apiJson('/git/api/unstage', { method: 'POST', body: JSON.stringify({ paths: [item.path] }) });
                        await loadStatus();
                    } catch (err) { showToast(err.message, 'error'); }
                });
            } else {
                row.querySelector('.btn-stage').addEventListener('click', async () => {
                    try {
                        await apiJson('/git/api/stage', { method: 'POST', body: JSON.stringify({ paths: [item.path] }) });
                        await loadStatus();
                    } catch (err) { showToast(err.message, 'error'); }
                });
                row.querySelector('.btn-discard').addEventListener('click', async () => {
                    const tip = item.isUntracked
                        ? `确认永久删除未跟踪文件 "${item.path}" 吗？此操作不可恢复！`
                        : `确认放弃 "${item.path}" 的工作区修改吗？此操作不可恢复！`;
                    if (!confirm(tip)) return;
                    try {
                        await apiJson('/git/api/discard', {
                            method: 'POST',
                            body: JSON.stringify({ paths: [item.path], untracked: !!item.isUntracked })
                        });
                        showToast(`已还原 ${item.path}`, 'success');
                        await loadStatus();
                    } catch (err) { showToast(err.message, 'error'); }
                });
            }

            container.appendChild(row);
        });
    }

    async function loadWorkingDiff(path, staged, untracked) {
        diffPanelTitle.textContent = `🔍 ${path}`;
        diffPanelBadge.textContent = staged ? 'Staged Diff' : (untracked ? 'Untracked Preview' : 'Working Diff');
        workingDiffViewer.innerHTML = '<div class="empty-state">加载 Diff 中...</div>';
        try {
            const url = `/git/api/diff?path=${encodeURIComponent(path)}&staged=${staged ? 1 : 0}&untracked=${untracked ? 1 : 0}`;
            const data = await apiJson(url);
            workingDiffViewer.innerHTML = renderDiffHtml(data.diff);
        } catch (err) {
            workingDiffViewer.innerHTML = `<div class="empty-state">读取 Diff 失败: ${escapeHtml(err.message)}</div>`;
        }
    }

    async function loadBranches() {
        try {
            const data = await apiJson('/git/api/branches');
            branchSelect.innerHTML = '';
            (data.local || []).forEach(b => {
                const opt = document.createElement('option');
                opt.value = b.name;
                opt.textContent = b.current ? `* ${b.name}` : b.name;
                opt.selected = b.current;
                branchSelect.appendChild(opt);
            });
        } catch (err) {
            showToast(`加载分支失败: ${err.message}`, 'error');
        }
    }

    async function loadStashes() {
        try {
            const data = await apiJson('/git/api/stash');
            const stashes = data.stashes || [];
            stashCountEl.textContent = stashes.length;
            stashListEl.innerHTML = '';
            if (!stashes.length) {
                stashListEl.innerHTML = '<div class="empty-state">当前没有 Stash 储藏记录</div>';
                return;
            }
            stashes.forEach(s => {
                const row = document.createElement('div');
                row.className = 'status-file-item';
                row.style.cursor = 'default';
                row.innerHTML = `
                    <div style="min-width:0;flex:1;">
                        <div><span class="commit-hash">${escapeHtml(s.ref)}</span> <span style="font-size:12px;color:var(--text-muted);">${fmtDate(s.date)}</span></div>
                        <div style="font-size:13px;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escapeHtml(s.message)}">${escapeHtml(s.message)}</div>
                    </div>
                    <div class="status-file-actions">
                        <button class="btn btn-xs btn-primary btn-pop">Pop</button>
                        <button class="btn btn-xs btn-apply">Apply</button>
                        <button class="btn btn-xs btn-danger btn-drop">Drop</button>
                    </div>
                `;
                row.querySelector('.btn-pop').addEventListener('click', () => runStashAction('pop', s.ref));
                row.querySelector('.btn-apply').addEventListener('click', () => runStashAction('apply', s.ref));
                row.querySelector('.btn-drop').addEventListener('click', () => {
                    if (confirm(`确认删除 ${s.ref} 吗？`)) runStashAction('drop', s.ref);
                });
                stashListEl.appendChild(row);
            });
        } catch (err) {
            showToast(`加载 Stash 失败: ${err.message}`, 'error');
        }
    }

    async function runStashAction(action, ref = '', message = '') {
        try {
            const data = await apiJson('/git/api/stash', {
                method: 'POST',
                body: JSON.stringify({ action, ref, message })
            });
            showToast(data.message, 'success');
            await Promise.all([loadStatus(), loadStashes()]);
        } catch (err) {
            showToast(err.message, 'error');
        }
    }

    // ==================== 提交历史与编辑 ====================

    async function loadCommits(page = 1) {
        currentPage = page;
        const search = commitSearchInput.value.trim();
        const author = commitAuthorFilter.value;
        const excludeMerges = historyExcludeMerges.checked ? '1' : '0';

        try {
            const url = `/git/api/commits?page=${page}&page_size=25&search=${encodeURIComponent(search)}&author=${encodeURIComponent(author)}&exclude_merges=${excludeMerges}`;
            const data = await apiJson(url);

            totalPages = data.total_pages || 1;
            commitsTotalBadge.textContent = `${fmtNum(data.total)} 条提交`;
            paginationInfo.textContent = `第 ${data.page} / ${totalPages} 页 (共 ${fmtNum(data.total)} 条)`;
            btnPrevPage.disabled = data.page <= 1;
            btnNextPage.disabled = data.page >= totalPages;

            // 填充作者筛选器（保留已选值）
            const prevAuthor = commitAuthorFilter.value;
            commitAuthorFilter.innerHTML = '<option value="">所有作者</option>';
            (data.authors || []).forEach(a => {
                const opt = document.createElement('option');
                opt.value = a;
                opt.textContent = a;
                if (a === prevAuthor) opt.selected = true;
                commitAuthorFilter.appendChild(opt);
            });

            commitsTableBody.innerHTML = '';
            const commits = data.commits || [];
            if (!commits.length) {
                commitsTableBody.innerHTML = '<tr><td colspan="6" class="empty-state">没有匹配的提交记录</td></tr>';
                return;
            }

            const frag = document.createDocumentFragment();
            commits.forEach(c => {
                const tr = document.createElement('tr');
                tr.className = 'clickable-row';
                const badges = [
                    c.is_head ? '<span class="tag-badge tag-head">HEAD</span>' : '',
                    (c.has_upstream && c.is_unpushed) ? '<span class="tag-badge tag-unpushed">未推送</span>' : '',
                    c.is_merge ? '<span class="tag-badge tag-merge">Merge</span>' : ''
                ].join('');

                tr.innerHTML = `
                    <td><span class="commit-hash">${escapeHtml(c.short_hash)}</span>${badges}</td>
                    <td class="subject-cell" title="${escapeHtml(c.subject)}">${escapeHtml(c.subject)}</td>
                    <td>${escapeHtml(c.author_name)}</td>
                    <td style="font-family:monospace;font-size:12px;color:var(--text-muted);">${fmtDate(c.author_date)}</td>
                    <td><span class="add-text">+${fmtNum(c.insertions)}</span> / <span class="del-text">-${fmtNum(c.deletions)}</span> <span style="color:var(--text-muted);font-size:12px;">(${c.files_changed}f)</span></td>
                    <td>
                        <button class="btn btn-xs btn-view">详情</button>
                        <button class="btn btn-xs btn-primary btn-edit" ${c.is_merge && !c.is_head ? 'disabled title="不支持直接重写历史 Merge 提交"' : ''}>✏️ 编辑</button>
                    </td>
                `;

                tr.querySelector('.btn-view').addEventListener('click', (e) => {
                    e.stopPropagation();
                    openCommitDetail(c.hash);
                });
                tr.querySelector('.btn-edit').addEventListener('click', (e) => {
                    e.stopPropagation();
                    openEditModal(c.hash);
                });
                tr.addEventListener('click', () => openCommitDetail(c.hash));
                frag.appendChild(tr);
            });
            commitsTableBody.appendChild(frag);
        } catch (err) {
            showToast(`加载提交历史失败: ${err.message}`, 'error');
        }
    }

    async function openCommitDetail(hash) {
        detailModal.classList.add('open');
        detailModalTitle.textContent = `提交详情 · ${hash.slice(0, 8)}`;
        detailModalMeta.innerHTML = '载入中...';
        detailModalBody.style.display = 'none';
        detailModalFiles.innerHTML = '';
        detailModalDiff.innerHTML = '<div class="empty-state">读取 Diff 中...</div>';
        viewingCommit = null;

        try {
            const data = await apiJson(`/git/api/commit/${encodeURIComponent(hash)}`);
            const c = data.commit;
            viewingCommit = c;
            detailModalTitle.textContent = `${c.short_hash} · ${c.subject}`;
            detailModalMeta.innerHTML = `
                <span>👤 <strong>${escapeHtml(c.author_name)}</strong> (${escapeHtml(c.author_email)})</span>
                <span>🕒 ${fmtDate(c.author_date)}</span>
                <span>📄 ${c.files_changed} 文件</span>
                <span><span class="add-text">+${fmtNum(c.insertions)}</span> / <span class="del-text">-${fmtNum(c.deletions)}</span></span>
            `;
            if (c.body) {
                detailModalBody.textContent = c.body;
                detailModalBody.style.display = 'block';
            }
            if (c.files && c.files.length) {
                detailModalFiles.innerHTML = `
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
            detailModalDiff.innerHTML = renderDiffHtml(c.diff);
        } catch (err) {
            detailModalDiff.innerHTML = `<div class="empty-state">加载失败: ${escapeHtml(err.message)}</div>`;
        }
    }

    async function openEditModal(hash) {
        editModal.classList.add('open');
        editCommitInfo.textContent = `正在加载提交 ${hash.slice(0, 8)} 信息...`;
        editCommitWarning.style.display = 'none';
        editSubjectInput.value = '';
        editBodyInput.value = '';
        editModalSave.disabled = true;
        editingCommit = null;

        try {
            const data = await apiJson(`/git/api/commit/${encodeURIComponent(hash)}`);
            const c = data.commit;
            editingCommit = c;
            editSubjectInput.value = c.subject || '';
            editBodyInput.value = c.body || '';
            editModalSave.disabled = false;

            const modeDesc = c.is_head
                ? '最新提交 (HEAD) — 将使用安全的 git commit --amend --only 仅修改提交信息，不影响当前暂存区。'
                : '历史提交 — 将使用 git commit-tree 原子重写该提交及其后续提交信息（不改动文件内容与提交树）。';
            editCommitInfo.innerHTML = `<strong>${escapeHtml(c.short_hash)}</strong> · ${escapeHtml(c.author_name)} · ${fmtDate(c.author_date)}<br>${modeDesc}`;

            const warnings = [];
            if (c.has_upstream && !c.is_unpushed) {
                warnings.push('⚠️ 该提交已推送到远程仓库，修改提交信息会生成新的 Commit Hash，后续推送需使用 force-with-lease。');
            }
            if (!c.is_head && currentStatus && ((currentStatus.staged && currentStatus.staged.length) || (currentStatus.unstaged && currentStatus.unstaged.length))) {
                warnings.push('⚠️ 当前工作区有未提交修改，编辑历史提交前请先提交或点击右上角「Stash」暂存。');
            }
            if (warnings.length) {
                editCommitWarning.innerHTML = warnings.join('<br>');
                editCommitWarning.style.display = 'block';
            }
        } catch (err) {
            editCommitInfo.textContent = `加载失败: ${err.message}`;
        }
    }

    // ==================== 交互事件绑定 ====================

    document.getElementById('btn-stage-all').addEventListener('click', async () => {
        try {
            await apiJson('/git/api/stage', { method: 'POST', body: JSON.stringify({ all: true }) });
            showToast('已暂存全部更改', 'success');
            await loadStatus();
        } catch (err) { showToast(err.message, 'error'); }
    });

    document.getElementById('btn-unstage-all').addEventListener('click', async () => {
        try {
            await apiJson('/git/api/unstage', { method: 'POST', body: JSON.stringify({ all: true }) });
            showToast('已取消全部暂存', 'success');
            await loadStatus();
        } catch (err) { showToast(err.message, 'error'); }
    });

    commitAmendToggle.addEventListener('change', () => {
        if (commitAmendToggle.checked && currentStatus && !commitSubjectInput.value.trim()) {
            commitSubjectInput.value = currentStatus.head_subject || '';
            commitBodyInput.value = currentStatus.head_body || '';
        }
    });

    btnSubmitCommit.addEventListener('click', async () => {
        const subject = commitSubjectInput.value.trim();
        const body = commitBodyInput.value;
        const amend = commitAmendToggle.checked;
        if (!subject) {
            showToast('请输入提交标题 (Subject)', 'error');
            return;
        }
        btnSubmitCommit.disabled = true;
        try {
            const data = await apiJson('/git/api/commit', {
                method: 'POST',
                body: JSON.stringify({ subject, body, amend })
            });
            showToast(data.message, 'success');
            commitSubjectInput.value = '';
            commitBodyInput.value = '';
            commitAmendToggle.checked = false;
            await Promise.all([loadStatus(), loadCommits(1)]);
        } catch (err) {
            showToast(err.message, 'error');
        } finally {
            btnSubmitCommit.disabled = false;
        }
    });

    editModalSave.addEventListener('click', async () => {
        if (!editingCommit) return;
        const subject = editSubjectInput.value.trim();
        const body = editBodyInput.value;
        if (!subject) {
            showToast('提交标题不能为空', 'error');
            return;
        }
        editModalSave.disabled = true;
        editModalSave.textContent = '⏳ 正在重写...';
        try {
            const data = await apiJson('/git/api/commit/edit-message', {
                method: 'POST',
                body: JSON.stringify({ hash: editingCommit.hash, subject, body })
            });
            showToast(data.message || '提交信息已更新', 'success');
            editModal.classList.remove('open');
            await Promise.all([loadStatus(), loadCommits(currentPage)]);
        } catch (err) {
            showToast(err.message, 'error');
        } finally {
            editModalSave.disabled = false;
            editModalSave.textContent = '💾 保存修改';
        }
    });

    detailModalEditBtn.addEventListener('click', () => {
        if (!viewingCommit) return;
        const h = viewingCommit.hash;
        detailModal.classList.remove('open');
        openEditModal(h);
    });

    // 分支切换与新建
    branchSelect.addEventListener('change', async () => {
        const targetBranch = branchSelect.value;
        if (!targetBranch) return;
        try {
            const data = await apiJson('/git/api/branch/checkout', {
                method: 'POST',
                body: JSON.stringify({ branch: targetBranch })
            });
            showToast(data.message, 'success');
            await refreshAll();
        } catch (err) {
            showToast(err.message, 'error');
            await loadBranches();
        }
    });

    document.getElementById('btn-new-branch').addEventListener('click', () => {
        newBranchNameInput.value = '';
        branchModal.classList.add('open');
        newBranchNameInput.focus();
    });

    document.getElementById('branch-modal-create').addEventListener('click', async () => {
        const name = newBranchNameInput.value.trim();
        if (!name) {
            showToast('请输入新分支名称', 'error');
            return;
        }
        try {
            const data = await apiJson('/git/api/branch/create', {
                method: 'POST',
                body: JSON.stringify({ name, checkout: newBranchCheckout.checked })
            });
            showToast(data.message, 'success');
            branchModal.classList.remove('open');
            await refreshAll();
        } catch (err) { showToast(err.message, 'error'); }
    });

    // 远程同步
    async function runSync(action, forceWithLease = false) {
        try {
            showToast(`正在执行 git ${action}...`);
            const data = await apiJson('/git/api/sync', {
                method: 'POST',
                body: JSON.stringify({ action, force_with_lease: forceWithLease })
            });
            showToast(data.message, 'success');
            await refreshAll();
        } catch (err) {
            if (action === 'push' && !forceWithLease && err.message.includes('rejected')) {
                if (confirm(`普通 Push 被远程拒绝（可能因为修改了历史提交）。\n是否使用更安全的 --force-with-lease 强制推送？\n\n错误详情: ${err.message}`)) {
                    await runSync('push', true);
                    return;
                }
            }
            showToast(err.message, 'error');
        }
    }

    document.getElementById('btn-fetch').addEventListener('click', () => runSync('fetch'));
    document.getElementById('btn-pull').addEventListener('click', () => runSync('pull'));
    document.getElementById('btn-push').addEventListener('click', () => runSync('push'));

    // Stash
    document.getElementById('btn-stash-modal').addEventListener('click', () => {
        stashModal.classList.add('open');
        loadStashes();
    });
    document.getElementById('btn-stash-push').addEventListener('click', async () => {
        await runStashAction('push', '', stashMsgInput.value.trim());
        stashMsgInput.value = '';
    });

    // 搜索与分页
    commitSearchInput.addEventListener('input', () => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => loadCommits(1), 250);
    });
    commitAuthorFilter.addEventListener('change', () => loadCommits(1));
    historyExcludeMerges.addEventListener('change', () => loadCommits(1));
    btnPrevPage.addEventListener('click', () => { if (currentPage > 1) loadCommits(currentPage - 1); });
    btnNextPage.addEventListener('click', () => { if (currentPage < totalPages) loadCommits(currentPage + 1); });

    document.getElementById('btn-refresh-all').addEventListener('click', refreshAll);

    // 关闭弹窗
    const bindClose = (modalEl, btnIds) => {
        btnIds.forEach(id => document.getElementById(id).addEventListener('click', () => modalEl.classList.remove('open')));
        modalEl.addEventListener('click', e => { if (e.target === modalEl) modalEl.classList.remove('open'); });
    };
    bindClose(editModal, ['edit-modal-close', 'edit-modal-cancel']);
    bindClose(detailModal, ['detail-modal-close']);
    bindClose(stashModal, ['stash-modal-close']);
    bindClose(branchModal, ['branch-modal-close', 'branch-modal-cancel']);

    async function refreshAll() {
        await Promise.all([loadStatus(), loadBranches(), loadStashes(), loadCommits(currentPage)]);
    }

    refreshAll().then(() => {
        // 如果从 gitstats.html 携带 ?edit=<hash> 跳转过来，自动弹出编辑窗
        const params = new URLSearchParams(window.location.search);
        const editHash = params.get('edit');
        if (editHash) {
            openEditModal(editHash);
        }
    });
});
