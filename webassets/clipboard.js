(() => {
  'use strict';

  // ==================== 全局状态 ====================
  const state = {
    text: '',
    serverText: '',
    isDirty: false,
    history: [],
    currentPath: '',
    breadcrumbs: [{ name: '根目录', path: '' }],
    folders: [],
    allFolders: [{ name: '根目录', path: '' }],
    images: [],
    files: [],
    stats: null,

    // UI 状态
    activeTab: 'all', // all | images | files
    viewMode: localStorage.getItem('clip_view_mode') || 'grid', // grid | list
    sortBy: 'mtime',
    order: 'desc',
    fileSearch: '',
    historySearch: '',
    pinnedOnly: false,
    selectMode: false,
    selectedPaths: new Set(),
    monoFont: localStorage.getItem('clip_mono') === '1',
    wrapText: localStorage.getItem('clip_wrap') !== '0',
    autoSyncTimer: null,
    toastTimer: null,
    dragCounter: 0,

    // 灯箱 & 预览状态
    lightboxIndex: -1,
    previewPath: null,
    previewEditable: false,
    modalSubmitHandler: null,
  };

  // ==================== 工具函数 ====================
  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str).replace(/[&<>"']/g, (ch) => {
      switch (ch) {
        case '&': return '&amp;';
        case '<': return '&lt;';
        case '>': return '&gt;';
        case '"': return '&quot;';
        case "'": return '&#39;';
        default: return ch;
      }
    });
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function showToast(msg, type = 'info') {
    const toast = document.getElementById('toast');
    if (!toast) return;
    if (state.toastTimer) clearTimeout(state.toastTimer);
    toast.textContent = msg;
    toast.className = `toast show ${type}`;
    state.toastTimer = setTimeout(() => {
      toast.classList.remove('show');
    }, 2600);
  }

  async function copyTextToSystem(text) {
    const content = text == null ? '' : String(text);
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(content);
        return true;
      } catch (_) {
        // 回退到 execCommand
      }
    }
    const ta = document.createElement('textarea');
    ta.value = content;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '-9999px';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    ta.setSelectionRange(0, content.length);
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch (_) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function categoryIcon(cat) {
    switch (cat) {
      case 'image': return '🖼️';
      case 'video': return '🎬';
      case 'audio': return '🎵';
      case 'pdf': return '📕';
      case 'code': return '💻';
      case 'text': return '📄';
      case 'archive': return '📦';
      case 'doc': return '📘';
      default: return '📎';
    }
  }

  function getFileByPath(relPath) {
    return (
      state.images.find((x) => x.path === relPath) ||
      state.files.find((x) => x.path === relPath) ||
      null
    );
  }

  function getFolderByPath(relPath) {
    return state.folders.find((x) => x.path === relPath) || null;
  }

  function getAllVisiblePaths() {
    const paths = [];
    if (state.activeTab === 'all') {
      state.folders.forEach((f) => paths.push(f.path));
    }
    if (state.activeTab === 'all' || state.activeTab === 'images') {
      state.images.forEach((img) => paths.push(img.path));
    }
    if (state.activeTab === 'all' || state.activeTab === 'files') {
      state.files.forEach((f) => paths.push(f.path));
    }
    return paths;
  }

  // ==================== API 请求封装 ====================
  async function apiPost(payload) {
    const body = { current_path: state.currentPath, ...payload };
    const resp = await fetch('/clipboard', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await resp.json().catch(() => ({
      status: 'error',
      message: `HTTP ${resp.status}`,
    }));
    if (!resp.ok || data.status !== 'ok') {
      throw new Error(data.message || `请求失败 (${resp.status})`);
    }
    return data;
  }

  async function fetchData({ silent = false, preserveEditor = false } = {}) {
    const params = new URLSearchParams();
    if (state.currentPath) params.set('path', state.currentPath);
    if (state.fileSearch.trim()) params.set('q', state.fileSearch.trim());
    params.set('sort', state.sortBy);
    params.set('order', state.order);

    try {
      const resp = await fetch(`/clipboard?${params.toString()}`);
      const data = await resp.json();
      if (!resp.ok || data.status !== 'ok') {
        throw new Error(data.message || `HTTP ${resp.status}`);
      }
      applyServerState(data, { preserveEditor });
    } catch (err) {
      if (!silent) showToast(`获取数据失败: ${err.message}`, 'error');
    }
  }

  function applyServerState(data, { preserveEditor = false } = {}) {
    state.serverText = data.text || '';
    if (!preserveEditor || !state.isDirty) {
      state.text = state.serverText;
      const ta = document.getElementById('textClipboard');
      if (ta && ta.value !== state.text) {
        ta.value = state.text;
      }
      setDirty(false);
    }

    state.history = Array.isArray(data.history) ? data.history : [];
    state.currentPath = data.current_path || '';
    state.breadcrumbs = Array.isArray(data.breadcrumbs) ? data.breadcrumbs : [{ name: '根目录', path: '' }];
    state.folders = Array.isArray(data.folders) ? data.folders : [];
    state.allFolders = Array.isArray(data.all_folders) ? data.all_folders : [{ name: '根目录', path: '' }];
    state.images = Array.isArray(data.images) ? data.images : [];
    state.files = Array.isArray(data.files) ? data.files : [];
    state.stats = data.stats || null;

    // 清理已不存在的选中项
    const validNow = new Set([
      ...state.folders.map((x) => x.path),
      ...state.images.map((x) => x.path),
      ...state.files.map((x) => x.path),
    ]);
    for (const p of Array.from(state.selectedPaths)) {
      if (!validNow.has(p)) state.selectedPaths.delete(p);
    }

    renderAll();
  }

  // ==================== 渲染逻辑 ====================
  function renderAll() {
    renderStats();
    updateTextMetrics();
    renderHistory();
    renderBreadcrumbs();
    renderFileManager();
    renderBatchBar();
  }

  function renderStats() {
    const el = document.getElementById('globalStats');
    const hint = document.getElementById('uploadHint');
    if (state.stats) {
      const s = state.stats;
      el.textContent = `${s.total_folders} 文件夹 · ${s.total_images} 图片 · ${s.total_files} 文件 · 共 ${s.total_size}`;
      hint.textContent = `支持多文件上传至「${state.currentPath || '根目录'}」（单次上限 ${s.max_upload_mb || 200} MB）`;
      document.querySelectorAll('.host-sync-btn').forEach((btn) => {
        btn.classList.toggle('hidden', !s.has_host_clipboard);
      });
    }
    const dropHint = document.getElementById('dropTargetHint');
    if (dropHint) {
      dropHint.textContent = `目标目录：${state.currentPath || '根目录'}`;
    }
  }

  function setDirty(dirty) {
    state.isDirty = dirty;
    const badge = document.getElementById('dirtyBadge');
    if (badge) badge.classList.toggle('hidden', !dirty);
  }

  function updateTextMetrics() {
    const ta = document.getElementById('textClipboard');
    const el = document.getElementById('textMetrics');
    if (!ta || !el) return;
    const val = ta.value;
    const chars = val.length;
    const lines = val ? val.split(/\r\n|\r|\n/).length : 0;
    const bytes = new Blob([val]).size;
    el.textContent = `${chars} 字符 · ${lines} 行 · ${formatBytes(bytes)}`;
  }

  function applyEditorPreferences() {
    const ta = document.getElementById('textClipboard');
    const btnMono = document.getElementById('btnToggleMono');
    const btnWrap = document.getElementById('btnToggleWrap');
    ta.classList.toggle('mono', state.monoFont);
    ta.classList.toggle('nowrap', !state.wrapText);
    btnMono.classList.toggle('active', state.monoFont);
    btnWrap.classList.toggle('active', state.wrapText);
  }

  function renderHistory() {
    const container = document.getElementById('textHistory');
    const countBadge = document.getElementById('historyCountBadge');
    countBadge.textContent = String(state.history.length);

    const q = state.historySearch.trim().toLowerCase();
    const filtered = state.history.filter((item) => {
      if (state.pinnedOnly && !item.pinned) return false;
      if (!q) return true;
      return (
        (item.content || '').toLowerCase().includes(q) ||
        (item.tag || '').toLowerCase().includes(q) ||
        (item.time || '').toLowerCase().includes(q)
      );
    });

    if (filtered.length === 0) {
      container.innerHTML = `<div class="empty-state">${state.history.length ? '没有匹配的历史记录' : '暂无文本历史记录'}</div>`;
      return;
    }

    container.innerHTML = filtered.map((item) => {
      const id = escapeHtml(item.id);
      const pinnedClass = item.pinned ? ' pinned' : '';
      const pinIcon = item.pinned ? '📌' : '📍';
      const pinTitle = item.pinned ? '取消置顶' : '置顶';
      const tagHtml = item.tag
        ? `<span class="history-tag" data-history-action="tag" data-id="${id}" title="点击修改标签">#${escapeHtml(item.tag)}</span>`
        : '';
      const len = item.length != null ? item.length : (item.content || '').length;

      return `
        <div class="history-item${pinnedClass}" data-id="${id}">
          <div class="history-meta">
            <div class="history-meta-left">
              <span>${item.pinned ? '📌 ' : '🕒 '}${escapeHtml(item.time)}</span>
              <span>· ${len} 字</span>
              ${tagHtml}
            </div>
            <div class="history-ops">
              <button type="button" class="btn-icon" data-history-action="copy" data-id="${id}" title="复制">📋</button>
              <button type="button" class="btn-icon" data-history-action="pin" data-id="${id}" title="${pinTitle}">${pinIcon}</button>
              <button type="button" class="btn-icon" data-history-action="tag" data-id="${id}" title="设置标签">🏷️</button>
              <button type="button" class="btn-icon del" data-history-action="delete" data-id="${id}" title="删除">🗑️</button>
            </div>
          </div>
          <div class="history-preview" data-history-action="restore" data-id="${id}" title="点击回填到编辑器">${escapeHtml(item.content)}</div>
        </div>
      `;
    }).join('');
  }

  function renderBreadcrumbs() {
    const nav = document.getElementById('breadcrumbs');
    nav.innerHTML = state.breadcrumbs.map((crumb, idx) => {
      const isLast = idx === state.breadcrumbs.length - 1;
      const sep = idx > 0 ? '<span class="crumb-sep">/</span>' : '';
      return `${sep}<button type="button" class="crumb-btn${isLast ? ' active' : ''}" data-nav-path="${escapeHtml(crumb.path)}">${idx === 0 ? '🏠 ' : '📁 '}${escapeHtml(crumb.name)}</button>`;
    }).join('');
  }

  function renderFileManager() {
    const body = document.getElementById('fileManagerBody');
    const countAll = document.getElementById('countAll');
    const countImages = document.getElementById('countImages');
    const countFiles = document.getElementById('countFiles');

    countAll.textContent = String(state.folders.length + state.images.length + state.files.length);
    countImages.textContent = String(state.images.length);
    countFiles.textContent = String(state.files.length);

    document.querySelectorAll('#filterTabs .tab-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.tab === state.activeTab);
    });

    const viewBtn = document.getElementById('btnViewMode');
    viewBtn.textContent = state.viewMode === 'grid' ? '⊞ 网格' : '☰ 列表';

    const sections = [];

    // 1. 文件夹区（仅在“全部”标签下展示）
    if (state.activeTab === 'all' && state.folders.length > 0) {
      const folderHtml = state.folders.map((folder) => {
        const p = escapeHtml(folder.path);
        const checked = state.selectedPaths.has(folder.path);
        return `
          <div class="folder-card${checked ? ' selected' : ''}" data-path="${p}">
            ${state.selectMode ? `<input type="checkbox" class="select-check" data-select-path="${p}" ${checked ? 'checked' : ''}>` : ''}
            <div class="folder-main" data-nav-path="${p}" title="打开文件夹 ${escapeHtml(folder.name)}">
              <span class="folder-icon">📁</span>
              <div class="folder-info">
                <div class="folder-name">${escapeHtml(folder.name)}</div>
                <div class="folder-meta">${folder.item_count} 项 · ${escapeHtml(folder.size)}</div>
              </div>
            </div>
            <div class="file-actions">
              <button type="button" class="btn-icon" data-item-action="rename" data-path="${p}" title="重命名">✏️</button>
              <button type="button" class="btn-icon del" data-item-action="delete" data-path="${p}" title="删除文件夹">🗑️</button>
            </div>
          </div>
        `;
      }).join('');
      sections.push(`<div><div class="fm-section-title">文件夹 (${state.folders.length})</div><div class="folder-grid">${folderHtml}</div></div>`);
    }

    // 2. 图片区
    if ((state.activeTab === 'all' || state.activeTab === 'images') && state.images.length > 0) {
      let imgSectionHtml = '';
      if (state.viewMode === 'grid') {
        imgSectionHtml = `<div class="image-grid">${state.images.map((img, idx) => {
          const p = escapeHtml(img.path);
          const checked = state.selectedPaths.has(img.path);
          return `
            <div class="image-card${checked ? ' selected' : ''}" data-path="${p}">
              ${state.selectMode ? `<input type="checkbox" class="select-check" data-select-path="${p}" ${checked ? 'checked' : ''}>` : ''}
              <div class="image-thumb-wrap" data-item-action="lightbox" data-index="${idx}" data-path="${p}">
                <img src="${escapeHtml(img.url)}" alt="${escapeHtml(img.name)}" loading="lazy">
              </div>
              <div class="image-caption">
                <div class="image-name" title="${escapeHtml(img.name)}">${escapeHtml(img.name)}</div>
                <div class="image-sub">
                  <span>${escapeHtml(img.size)}</span>
                  <span>${escapeHtml(img.time.slice(5, 16))}</span>
                </div>
              </div>
              <div class="image-actions-bar">
                <button type="button" class="btn-icon" data-item-action="copy-img" data-path="${p}" title="复制图片">📋</button>
                <button type="button" class="btn-icon" data-item-action="copy-url" data-path="${p}" title="复制链接">🔗</button>
                <a href="${escapeHtml(img.download_url)}" class="btn-icon" title="下载">⬇️</a>
                <button type="button" class="btn-icon" data-item-action="rename" data-path="${p}" title="重命名">✏️</button>
                <button type="button" class="btn-icon del" data-item-action="delete" data-path="${p}" title="删除">🗑️</button>
              </div>
            </div>
          `;
        }).join('')}</div>`;
      } else {
        imgSectionHtml = `<div class="file-list">${state.images.map((img, idx) => renderFileRow(img, true, idx)).join('')}</div>`;
      }
      sections.push(`<div><div class="fm-section-title">图片 (${state.images.length})</div>${imgSectionHtml}</div>`);
    }

    // 3. 文件区
    if ((state.activeTab === 'all' || state.activeTab === 'files') && state.files.length > 0) {
      const listCls = state.viewMode === 'grid' ? 'file-list grid-view' : 'file-list';
      const fileHtml = state.files.map((f) => renderFileRow(f, false, -1)).join('');
      sections.push(`<div><div class="fm-section-title">文件 (${state.files.length})</div><div class="${listCls}">${fileHtml}</div></div>`);
    }

    if (sections.length === 0) {
      const tip = state.fileSearch.trim()
        ? `当前目录中未找到包含「${escapeHtml(state.fileSearch.trim())}」的项目`
        : '当前目录为空，拖拽或粘贴文件即可上传';
      body.innerHTML = `<div class="empty-state">${tip}</div>`;
    } else {
      body.innerHTML = sections.join('');
    }
  }

  function renderFileRow(file, isImage, imgIndex) {
    const p = escapeHtml(file.path);
    const checked = state.selectedPaths.has(file.path);
    const openAction = isImage ? 'lightbox' : (file.previewable ? 'preview' : 'download');
    const previewBtn = !isImage && file.previewable
      ? `<button type="button" class="btn-icon" data-item-action="preview" data-path="${p}" title="${file.editable ? '预览/编辑' : '在线预览'}">${file.editable ? '📝' : '👁️'}</button>`
      : '';
    const copyImgBtn = isImage
      ? `<button type="button" class="btn-icon" data-item-action="copy-img" data-path="${p}" title="复制图片">📋</button>`
      : '';

    return `
      <div class="file-item${checked ? ' selected' : ''}" data-path="${p}">
        <div class="file-left">
          ${state.selectMode ? `<input type="checkbox" class="select-check" data-select-path="${p}" ${checked ? 'checked' : ''}>` : ''}
          <div class="file-type-badge ${escapeHtml(file.category)}">${categoryIcon(file.category)}</div>
          <div class="file-info">
            <div class="file-name" data-item-action="${openAction}" data-path="${p}" data-index="${imgIndex}" title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</div>
            <div class="file-meta">${escapeHtml(file.size)} · ${escapeHtml(file.time)}</div>
          </div>
        </div>
        <div class="file-actions">
          ${copyImgBtn}
          ${previewBtn}
          <button type="button" class="btn-icon" data-item-action="copy-url" data-path="${p}" title="复制链接">🔗</button>
          <a href="${escapeHtml(file.download_url)}" class="btn-icon" title="下载">⬇️</a>
          <button type="button" class="btn-icon" data-item-action="rename" data-path="${p}" title="重命名">✏️</button>
          <button type="button" class="btn-icon" data-item-action="move" data-path="${p}" title="移动">📂</button>
          <button type="button" class="btn-icon del" data-item-action="delete" data-path="${p}" title="删除">🗑️</button>
        </div>
      </div>
    `;
  }

  function renderBatchBar() {
    const bar = document.getElementById('batchBar');
    const toggleBtn = document.getElementById('btnToggleSelect');
    const countEl = document.getElementById('batchCount');
    const show = state.selectMode || state.selectedPaths.size > 0;
    bar.classList.toggle('hidden', !show);
    toggleBtn.classList.toggle('active', state.selectMode);
    countEl.textContent = `已选 ${state.selectedPaths.size} 项`;
  }

  // ==================== 文本 & 历史操作 ====================
  async function saveText() {
    const text = document.getElementById('textClipboard').value;
    try {
      const data = await apiPost({ action: 'save_text', text });
      applyServerState(data, { preserveEditor: false });
      showToast('已保存到云端剪切板', 'success');
    } catch (err) {
      showToast(`保存失败: ${err.message}`, 'error');
    }
  }

  async function clearText() {
    if (!confirm('确定要清空当前云端文本吗？')) return;
    try {
      const data = await apiPost({ action: 'clear_text' });
      applyServerState(data, { preserveEditor: false });
      showToast('当前文本已清空', 'success');
    } catch (err) {
      showToast(`操作失败: ${err.message}`, 'error');
    }
  }

  async function copyEditorText() {
    const text = document.getElementById('textClipboard').value;
    if (!text) {
      showToast('文本框为空');
      return;
    }
    const ok = await copyTextToSystem(text);
    showToast(ok ? '已复制到系统剪切板' : '复制失败，请手动 Ctrl+C', ok ? 'success' : 'error');
  }

  async function pasteFromClipboard() {
    // 优先尝试 Clipboard API（支持图片与文本）
    if (navigator.clipboard && window.isSecureContext) {
      try {
        if (navigator.clipboard.read) {
          const items = await navigator.clipboard.read();
          const imageFiles = [];
          let pastedText = '';
          for (const item of items) {
            const imgType = item.types.find((t) => t.startsWith('image/'));
            if (imgType) {
              const blob = await item.getType(imgType);
              const ext = imgType.split('/')[1]?.replace('jpeg', 'jpg') || 'png';
              imageFiles.push(new File([blob], `pasted_${Date.now()}.${ext}`, { type: imgType }));
            } else if (!pastedText && item.types.includes('text/plain')) {
              const blob = await item.getType('text/plain');
              pastedText = await blob.text();
            }
          }
          if (imageFiles.length > 0) {
            await uploadFiles(imageFiles);
            return;
          }
          if (pastedText) {
            const ta = document.getElementById('textClipboard');
            ta.value = pastedText;
            setDirty(true);
            updateTextMetrics();
            await saveText();
            return;
          }
        } else if (navigator.clipboard.readText) {
          const txt = await navigator.clipboard.readText();
          if (txt) {
            const ta = document.getElementById('textClipboard');
            ta.value = txt;
            setDirty(true);
            updateTextMetrics();
            await saveText();
            return;
          }
        }
        showToast('剪切板为空');
        return;
      } catch (_) {
        // 权限或非 HTTPS 回退提示
      }
    }
    showToast('非 HTTPS 环境下浏览器限制按钮读取，请直接按 Ctrl+V 粘贴', 'info');
  }

  function formatJsonInEditor() {
    const ta = document.getElementById('textClipboard');
    const raw = ta.value.trim();
    if (!raw) {
      showToast('文本框为空');
      return;
    }
    try {
      const parsed = JSON.parse(raw);
      const pretty = JSON.stringify(parsed, null, 2);
      // 若已经是格式化状态则压缩为单行，否则美化
      ta.value = ta.value === pretty ? JSON.stringify(parsed) : pretty;
      setDirty(ta.value !== state.serverText);
      updateTextMetrics();
      showToast(ta.value === pretty ? 'JSON 已格式化' : 'JSON 已压缩', 'success');
    } catch (err) {
      showToast(`不是有效的 JSON: ${err.message}`, 'error');
    }
  }

  async function syncHostRead() {
    try {
      const data = await apiPost({ action: 'sync_host_read' });
      applyServerState(data, { preserveEditor: false });
      showToast('已读取服务端本机剪切板', 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  }

  async function syncHostWrite() {
    try {
      const text = document.getElementById('textClipboard').value;
      await apiPost({ action: 'sync_host_write', text });
      showToast('已推送到服务端本机剪切板', 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  }

  async function handleHistoryAction(action, id) {
    const item = state.history.find((x) => String(x.id) === String(id));
    if (!item) return;

    if (action === 'restore') {
      const ta = document.getElementById('textClipboard');
      ta.value = item.content;
      setDirty(ta.value !== state.serverText);
      updateTextMetrics();
      showToast('已回填到编辑器（按 Ctrl+S 保存）');
      return;
    }

    if (action === 'copy') {
      const ok = await copyTextToSystem(item.content);
      showToast(ok ? '已复制历史文本' : '复制失败', ok ? 'success' : 'error');
      return;
    }

    if (action === 'pin') {
      try {
        const data = await apiPost({ action: 'pin_history', id: item.id });
        applyServerState(data, { preserveEditor: true });
        showToast(data.message, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
      return;
    }

    if (action === 'tag') {
      openActionModal({
        title: '设置历史标签',
        submitText: '保存标签',
        fieldsHtml: `
          <div class="form-field">
            <label for="amInput1">标签名称（留空则清除）</label>
            <input type="text" id="amInput1" maxlength="24" value="${escapeHtml(item.tag || '')}" placeholder="例如：验证码、命令、链接...">
          </div>
        `,
        onSubmit: async () => {
          const tag = document.getElementById('amInput1').value.trim();
          const data = await apiPost({ action: 'update_history_tag', id: item.id, tag });
          applyServerState(data, { preserveEditor: true });
          showToast('标签已更新', 'success');
        },
      });
      return;
    }

    if (action === 'delete') {
      try {
        const data = await apiPost({ action: 'delete_history', id: item.id });
        applyServerState(data, { preserveEditor: true });
        showToast('已删除该条历史', 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
    }
  }

  async function clearHistory(keepPinned) {
    const msg = keepPinned
      ? '确定要清空所有未置顶的历史记录吗？'
      : '确定要清空全部文本历史记录（包含置顶项）吗？';
    if (!confirm(msg)) return;
    try {
      const data = await apiPost({ action: 'clear_history', keep_pinned: keepPinned });
      applyServerState(data, { preserveEditor: true });
      showToast(data.message, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  }

  // ==================== 上传队列（带真实进度条） ====================
  async function uploadFiles(fileList) {
    const files = Array.from(fileList || []).filter(Boolean);
    if (files.length === 0) return;

    const queueEl = document.getElementById('uploadQueue');
    queueEl.classList.remove('hidden');

    let successCount = 0;
    let lastState = null;

    for (const file of files) {
      const row = document.createElement('div');
      row.className = 'upload-row';
      row.innerHTML = `
        <div class="upload-row-top">
          <span class="upload-row-name" title="${escapeHtml(file.name)}">${escapeHtml(file.name)} (${formatBytes(file.size)})</span>
          <span class="upload-row-status">0%</span>
        </div>
        <div class="upload-progress-track"><div class="upload-progress-fill"></div></div>
      `;
      queueEl.prepend(row);

      const statusEl = row.querySelector('.upload-row-status');
      const fillEl = row.querySelector('.upload-progress-fill');

      try {
        const data = await uploadSingleFileWithProgress(file, state.currentPath, (pct) => {
          statusEl.textContent = `${pct}%`;
          fillEl.style.width = `${pct}%`;
        });
        row.classList.add('done');
        statusEl.textContent = '完成';
        fillEl.style.width = '100%';
        successCount += 1;
        lastState = data;
      } catch (err) {
        row.classList.add('error');
        statusEl.textContent = err.message || '失败';
        fillEl.style.width = '100%';
        showToast(`上传 ${file.name} 失败: ${err.message}`, 'error');
      }
    }

    if (lastState) {
      applyServerState(lastState, { preserveEditor: true });
    }
    if (successCount > 0) {
      showToast(successCount === 1 ? '文件上传成功' : `成功上传 ${successCount} 个文件`, 'success');
    }

    setTimeout(() => {
      if (!queueEl.querySelector('.upload-row:not(.done):not(.error)')) {
        queueEl.innerHTML = '';
        queueEl.classList.add('hidden');
      }
    }, 3500);
  }

  function uploadSingleFileWithProgress(file, targetPath, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const formData = new FormData();
      formData.append('file', file);
      if (targetPath) formData.append('path', targetPath);

      xhr.open('POST', '/clipboard', true);
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) {
          onProgress(Math.min(99, Math.round((e.loaded / e.total) * 100)));
        }
      };
      xhr.onload = () => {
        if (xhr.status === 413) {
          const maxMb = state.stats?.max_upload_mb || 200;
          reject(new Error(`文件超过 ${maxMb} MB 上限`));
          return;
        }
        try {
          const data = JSON.parse(xhr.responseText);
          if (xhr.status >= 200 && xhr.status < 300 && data.status === 'ok') {
            resolve(data);
          } else {
            reject(new Error(data.message || `HTTP ${xhr.status}`));
          }
        } catch (_) {
          reject(new Error(`服务端响应异常 (${xhr.status})`));
        }
      };
      xhr.onerror = () => reject(new Error('网络连接中断'));
      xhr.send(formData);
    });
  }

  // ==================== 文件管理操作 ====================
  async function navigateTo(relPath) {
    state.currentPath = relPath || '';
    state.selectedPaths.clear();
    await fetchData({ preserveEditor: true });
  }

  async function copyImageToClipboard(url) {
    try {
      if (!navigator.clipboard || !window.ClipboardItem || !window.isSecureContext) {
        const ok = await copyTextToSystem(window.location.origin + url);
        showToast(ok ? '非 HTTPS 环境不支持写入图片，已改为复制图片链接' : '浏览器不支持直接复制图片', 'info');
        return;
      }
      const resp = await fetch(url);
      const blob = await resp.blob();
      let pngBlob = blob;
      if (blob.type !== 'image/png') {
        const bitmap = await createImageBitmap(blob);
        const canvas = document.createElement('canvas');
        canvas.width = bitmap.width;
        canvas.height = bitmap.height;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(bitmap, 0, 0);
        pngBlob = await new Promise((res) => canvas.toBlob(res, 'image/png'));
      }
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': pngBlob })]);
      showToast('图片已复制到系统剪切板', 'success');
    } catch (err) {
      console.error(err);
      showToast('复制图片失败（权限受限或浏览器不支持）', 'error');
    }
  }

  async function deleteItem(relPath) {
    const baseName = relPath.split('/').pop();
    const isFolder = Boolean(getFolderByPath(relPath));
    const tip = isFolder
      ? `确定要删除文件夹「${baseName}」及其内部所有文件吗？`
      : `确定要删除「${baseName}」吗？`;
    if (!confirm(tip)) return;
    try {
      const data = await apiPost({ action: 'delete', path: relPath });
      state.selectedPaths.delete(relPath);
      applyServerState(data, { preserveEditor: true });
      showToast(data.message, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  }

  function promptRename(relPath) {
    const oldName = relPath.split('/').pop();
    openActionModal({
      title: '重命名',
      submitText: '确认重命名',
      fieldsHtml: `
        <div class="form-field">
          <label for="amInput1">新名称</label>
          <input type="text" id="amInput1" required value="${escapeHtml(oldName)}">
        </div>
      `,
      onSubmit: async () => {
        const newName = document.getElementById('amInput1').value.trim();
        if (!newName) return;
        const data = await apiPost({ action: 'rename', path: relPath, new_name: newName });
        applyServerState(data, { preserveEditor: true });
        showToast(data.message, 'success');
      },
    });
  }

  function promptMove(paths) {
    if (!paths || paths.length === 0) return;
    const optionsHtml = state.allFolders.map((f) => {
      const selected = f.path === state.currentPath ? ' selected' : '';
      return `<option value="${escapeHtml(f.path)}"${selected}>${f.path ? `📁 ${escapeHtml(f.name)}` : '🏠 根目录'}</option>`;
    }).join('');

    openActionModal({
      title: `移动 ${paths.length} 个项目`,
      submitText: '移动到此处',
      fieldsHtml: `
        <div class="form-field">
          <label for="amSelect1">选择目标文件夹</label>
          <select id="amSelect1">${optionsHtml}</select>
        </div>
      `,
      onSubmit: async () => {
        const targetDir = document.getElementById('amSelect1').value;
        const data = await apiPost({ action: 'move', paths, target_dir: targetDir });
        state.selectedPaths.clear();
        applyServerState(data, { preserveEditor: true });
        showToast(data.message, 'success');
      },
    });
  }

  function promptNewFolder() {
    openActionModal({
      title: '新建文件夹',
      submitText: '创建',
      fieldsHtml: `
        <div class="form-field">
          <label for="amInput1">文件夹名称（将在「${escapeHtml(state.currentPath || '根目录')}」下创建）</label>
          <input type="text" id="amInput1" required placeholder="例如：截图、文档、临时中转...">
        </div>
      `,
      onSubmit: async () => {
        const name = document.getElementById('amInput1').value.trim();
        if (!name) return;
        const data = await apiPost({ action: 'mkdir', name });
        applyServerState(data, { preserveEditor: true });
        showToast(data.message, 'success');
      },
    });
  }

  function promptNewTextFile(prefillContent = '') {
    const defaultName = `note_${new Date().toISOString().slice(0, 10)}.txt`;
    openActionModal({
      title: prefillContent ? '将当前文本另存为文件' : '新建文本文件',
      submitText: '保存文件',
      fieldsHtml: `
        <div class="form-field">
          <label for="amInput1">文件名（支持 .txt / .md / .json / .py 等）</label>
          <input type="text" id="amInput1" required value="${escapeHtml(defaultName)}">
        </div>
        <div class="form-field">
          <label for="amTextarea1">文件内容</label>
          <textarea id="amTextarea1" placeholder="输入文件内容...">${escapeHtml(prefillContent)}</textarea>
        </div>
      `,
      onSubmit: async () => {
        const name = document.getElementById('amInput1').value.trim();
        const content = document.getElementById('amTextarea1').value;
        if (!name) return;
        const data = await apiPost({ action: 'create_text_file', name, content });
        applyServerState(data, { preserveEditor: true });
        showToast(data.message, 'success');
      },
    });
  }

  async function batchDelete() {
    const paths = Array.from(state.selectedPaths);
    if (paths.length === 0) return;
    if (!confirm(`确定要批量删除已选中的 ${paths.length} 个项目吗？（文件夹将连同内部文件一起删除）`)) return;
    try {
      const data = await apiPost({ action: 'batch_delete', paths });
      state.selectedPaths.clear();
      applyServerState(data, { preserveEditor: true });
      showToast(data.message, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  }

  async function batchZipDownload() {
    const paths = Array.from(state.selectedPaths);
    if (paths.length === 0) return;
    showToast('正在打包 ZIP...', 'info');
    try {
      const resp = await fetch('/clipboard/zip', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ message: `HTTP ${resp.status}` }));
        throw new Error(err.message || '打包失败');
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `clipboard_files_${Date.now()}.zip`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showToast('ZIP 下载已开始', 'success');
    } catch (err) {
      showToast(`打包下载失败: ${err.message}`, 'error');
    }
  }

  // ==================== 灯箱 & 在线预览/编辑 ====================
  function openLightbox(index) {
    if (index < 0 || index >= state.images.length) return;
    state.lightboxIndex = index;
    const img = state.images[index];
    const lbImg = document.getElementById('lbImage');
    lbImg.classList.remove('zoomed');
    lbImg.src = img.url;
    lbImg.alt = img.name;
    document.getElementById('lbTitle').textContent = img.name;
    document.getElementById('lbMeta').textContent = `${index + 1} / ${state.images.length} · ${img.size} · ${img.time}`;
    document.getElementById('lbDownload').href = img.download_url;
    document.getElementById('lbPrev').classList.toggle('hidden', state.images.length <= 1);
    document.getElementById('lbNext').classList.toggle('hidden', state.images.length <= 1);
    document.getElementById('lightboxModal').classList.remove('hidden');
  }

  function stepLightbox(delta) {
    if (state.images.length <= 1) return;
    const next = (state.lightboxIndex + delta + state.images.length) % state.images.length;
    openLightbox(next);
  }

  async function openFilePreview(relPath) {
    const file = getFileByPath(relPath);
    if (!file) return;
    state.previewPath = file.path;
    state.previewEditable = false;

    const modal = document.getElementById('previewModal');
    const titleEl = document.getElementById('pvTitle');
    const metaEl = document.getElementById('pvMeta');
    const bodyEl = document.getElementById('pvBody');
    const saveBtn = document.getElementById('pvSaveBtn');
    const copyBtn = document.getElementById('pvCopyBtn');
    const dlBtn = document.getElementById('pvDownload');

    titleEl.textContent = file.name;
    metaEl.textContent = `${file.size} · ${file.time}`;
    dlBtn.href = file.download_url;
    saveBtn.classList.add('hidden');
    copyBtn.classList.add('hidden');
    bodyEl.innerHTML = '<div class="empty-state">加载预览中...</div>';
    modal.classList.remove('hidden');

    if (file.category === 'pdf') {
      bodyEl.innerHTML = `<iframe class="pv-iframe" src="${escapeHtml(file.url)}"></iframe>`;
      return;
    }
    if (file.category === 'video') {
      bodyEl.innerHTML = `<video class="pv-video" controls autoplay src="${escapeHtml(file.url)}"></video>`;
      return;
    }
    if (file.category === 'audio') {
      bodyEl.innerHTML = `<audio class="pv-audio" controls autoplay src="${escapeHtml(file.url)}"></audio>`;
      return;
    }
    if (file.category === 'text' || file.category === 'code') {
      try {
        const encoded = file.path.split('/').map(encodeURIComponent).join('/');
        const resp = await fetch(`/clipboard/preview/${encoded}`);
        const data = await resp.json();
        if (!resp.ok || data.status !== 'ok') {
          throw new Error(data.message || `HTTP ${resp.status}`);
        }
        const readOnlyAttr = data.truncated ? 'readonly' : '';
        metaEl.textContent = `${data.size} · ${data.encoding}${data.truncated ? ' · 仅预览前 512KB（只读）' : ' · 可直接编辑并保存'}`;
        bodyEl.innerHTML = `<textarea id="pvEditor" class="pv-editor" ${readOnlyAttr}></textarea>`;
        document.getElementById('pvEditor').value = data.content || '';
        copyBtn.classList.remove('hidden');
        if (!data.truncated) {
          state.previewEditable = true;
          saveBtn.classList.remove('hidden');
        }
      } catch (err) {
        bodyEl.innerHTML = `<div class="empty-state">加载失败: ${escapeHtml(err.message)}</div>`;
      }
      return;
    }

    bodyEl.innerHTML = `<div class="empty-state">该文件类型暂不支持在线预览，请点击右上角下载</div>`;
  }

  async function savePreviewFile() {
    if (!state.previewPath || !state.previewEditable) return;
    const editor = document.getElementById('pvEditor');
    if (!editor) return;
    try {
      const data = await apiPost({
        action: 'save_text_file',
        path: state.previewPath,
        content: editor.value,
      });
      applyServerState(data, { preserveEditor: true });
      showToast(data.message, 'success');
    } catch (err) {
      showToast(`保存失败: ${err.message}`, 'error');
    }
  }

  // ==================== 通用 Action Modal ====================
  function openActionModal({ title, submitText, fieldsHtml, onSubmit }) {
    document.getElementById('amTitle').textContent = title;
    document.getElementById('amSubmitBtn').textContent = submitText || '确定';
    document.getElementById('amFields').innerHTML = fieldsHtml;
    state.modalSubmitHandler = onSubmit;
    document.getElementById('actionModal').classList.remove('hidden');
    const firstInput = document.querySelector('#amFields input, #amFields select, #amFields textarea');
    if (firstInput) {
      firstInput.focus();
      if (firstInput.select) firstInput.select();
    }
  }

  function closeModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    modal.classList.add('hidden');
    if (id === 'previewModal') {
      // 停止音视频播放
      document.getElementById('pvBody').innerHTML = '';
      state.previewPath = null;
      state.previewEditable = false;
    }
    if (id === 'lightboxModal') {
      state.lightboxIndex = -1;
    }
  }

  // ==================== 自动同步 ====================
  function setAutoSync(enabled) {
    if (state.autoSyncTimer) {
      clearInterval(state.autoSyncTimer);
      state.autoSyncTimer = null;
    }
    if (enabled) {
      state.autoSyncTimer = setInterval(() => {
        if (!document.hidden) {
          fetchData({ silent: true, preserveEditor: true });
        }
      }, 10000);
    }
  }

  // ==================== 事件绑定 ====================
  function bindEvents() {
    // 顶部按钮
    document.getElementById('btnRefresh').addEventListener('click', () => {
      fetchData({ preserveEditor: true });
      showToast('已刷新');
    });
    document.getElementById('btnHome').addEventListener('click', () => {
      location.href = '/main/index.html';
    });
    document.getElementById('autoSyncToggle').addEventListener('change', (e) => {
      setAutoSync(e.target.checked);
      showToast(e.target.checked ? '已开启每 10 秒自动同步' : '已关闭自动同步');
    });

    // 文本编辑器
    const ta = document.getElementById('textClipboard');
    ta.addEventListener('input', () => {
      setDirty(ta.value !== state.serverText);
      updateTextMetrics();
    });
    document.getElementById('btnSaveText').addEventListener('click', saveText);
    document.getElementById('btnClearText').addEventListener('click', clearText);
    document.getElementById('btnCopyText').addEventListener('click', copyEditorText);
    document.getElementById('btnPasteClipboard').addEventListener('click', pasteFromClipboard);
    document.getElementById('btnHostRead').addEventListener('click', syncHostRead);
    document.getElementById('btnHostWrite').addEventListener('click', syncHostWrite);
    document.getElementById('btnFormatJson').addEventListener('click', formatJsonInEditor);
    document.getElementById('btnSaveAsFile').addEventListener('click', () => {
      promptNewTextFile(ta.value);
    });
    document.getElementById('btnToggleMono').addEventListener('click', () => {
      state.monoFont = !state.monoFont;
      localStorage.setItem('clip_mono', state.monoFont ? '1' : '0');
      applyEditorPreferences();
    });
    document.getElementById('btnToggleWrap').addEventListener('click', () => {
      state.wrapText = !state.wrapText;
      localStorage.setItem('clip_wrap', state.wrapText ? '1' : '0');
      applyEditorPreferences();
    });

    // 历史记录
    document.getElementById('btnClearUnpinned').addEventListener('click', () => clearHistory(true));
    document.getElementById('btnClearHistory').addEventListener('click', () => clearHistory(false));
    document.getElementById('historySearch').addEventListener('input', (e) => {
      state.historySearch = e.target.value;
      renderHistory();
    });
    document.getElementById('btnPinnedOnly').addEventListener('click', (e) => {
      state.pinnedOnly = !state.pinnedOnly;
      e.currentTarget.classList.toggle('active', state.pinnedOnly);
      renderHistory();
    });
    document.getElementById('textHistory').addEventListener('click', (e) => {
      const target = e.target.closest('[data-history-action]');
      if (!target) return;
      handleHistoryAction(target.dataset.historyAction, target.dataset.id);
    });

    // 上传区
    const uploadArea = document.getElementById('uploadArea');
    const fileInput = document.getElementById('fileInput');
    uploadArea.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', (e) => {
      if (e.target.files && e.target.files.length > 0) {
        uploadFiles(e.target.files);
        e.target.value = ''; // 修复：允许重复选择同名文件
      }
    });

    // 全屏拖拽上传
    const overlay = document.getElementById('dropOverlay');
    window.addEventListener('dragenter', (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types).includes('Files')) {
        e.preventDefault();
        state.dragCounter += 1;
        overlay.classList.remove('hidden');
      }
    });
    window.addEventListener('dragover', (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types).includes('Files')) {
        e.preventDefault();
      }
    });
    window.addEventListener('dragleave', () => {
      state.dragCounter = Math.max(0, state.dragCounter - 1);
      if (state.dragCounter === 0) overlay.classList.add('hidden');
    });
    window.addEventListener('drop', (e) => {
      e.preventDefault();
      state.dragCounter = 0;
      overlay.classList.add('hidden');
      if (e.dataTransfer?.files?.length > 0) {
        uploadFiles(e.dataTransfer.files);
      }
    });

    // 全局 Ctrl+V 粘贴文件/图片（不干扰文本框内正常粘贴文字）
    window.addEventListener('paste', (e) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      const files = [];
      for (const item of items) {
        if (item.kind === 'file') {
          const f = item.getAsFile();
          if (f) files.push(f);
        }
      }
      if (files.length > 0) {
        e.preventDefault();
        uploadFiles(files);
      }
    });

    // 文件管理器顶部与工具栏
    document.getElementById('breadcrumbs').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-nav-path]');
      if (btn) navigateTo(btn.dataset.navPath);
    });
    document.getElementById('btnNewFolder').addEventListener('click', promptNewFolder);
    document.getElementById('btnNewTextFile').addEventListener('click', () => promptNewTextFile(''));
    document.getElementById('btnToggleSelect').addEventListener('click', () => {
      state.selectMode = !state.selectMode;
      if (!state.selectMode) state.selectedPaths.clear();
      renderFileManager();
      renderBatchBar();
    });

    document.getElementById('filterTabs').addEventListener('click', (e) => {
      const btn = e.target.closest('.tab-btn');
      if (!btn) return;
      state.activeTab = btn.dataset.tab;
      renderFileManager();
    });

    let searchDebounce = null;
    document.getElementById('fileSearch').addEventListener('input', (e) => {
      state.fileSearch = e.target.value;
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(() => fetchData({ silent: true, preserveEditor: true }), 220);
    });

    document.getElementById('sortSelect').addEventListener('change', (e) => {
      const [sortBy, order] = e.target.value.split(':');
      state.sortBy = sortBy;
      state.order = order;
      fetchData({ silent: true, preserveEditor: true });
    });

    document.getElementById('btnViewMode').addEventListener('click', () => {
      state.viewMode = state.viewMode === 'grid' ? 'list' : 'grid';
      localStorage.setItem('clip_view_mode', state.viewMode);
      renderFileManager();
    });

    // 批量操作栏
    document.getElementById('btnSelectAll').addEventListener('click', () => {
      getAllVisiblePaths().forEach((p) => state.selectedPaths.add(p));
      renderFileManager();
      renderBatchBar();
    });
    document.getElementById('btnInvertSelect').addEventListener('click', () => {
      getAllVisiblePaths().forEach((p) => {
        if (state.selectedPaths.has(p)) state.selectedPaths.delete(p);
        else state.selectedPaths.add(p);
      });
      renderFileManager();
      renderBatchBar();
    });
    document.getElementById('btnClearSelect').addEventListener('click', () => {
      state.selectedPaths.clear();
      state.selectMode = false;
      renderFileManager();
      renderBatchBar();
    });
    document.getElementById('btnBatchZip').addEventListener('click', batchZipDownload);
    document.getElementById('btnBatchMove').addEventListener('click', () => {
      promptMove(Array.from(state.selectedPaths));
    });
    document.getElementById('btnBatchDelete').addEventListener('click', batchDelete);

    // 文件管理器事件委托
    const fmBody = document.getElementById('fileManagerBody');
    fmBody.addEventListener('change', (e) => {
      const chk = e.target.closest('.select-check');
      if (!chk) return;
      const p = chk.dataset.selectPath;
      if (chk.checked) state.selectedPaths.add(p);
      else state.selectedPaths.delete(p);
      const card = chk.closest('[data-path]');
      if (card) card.classList.toggle('selected', chk.checked);
      renderBatchBar();
    });

    fmBody.addEventListener('click', async (e) => {
      if (e.target.closest('.select-check')) return;

      const navTarget = e.target.closest('[data-nav-path]');
      if (navTarget) {
        navigateTo(navTarget.dataset.navPath);
        return;
      }

      const actionTarget = e.target.closest('[data-item-action]');
      if (!actionTarget) return;

      const action = actionTarget.dataset.itemAction;
      const relPath = actionTarget.dataset.path;
      const file = getFileByPath(relPath);

      if (action === 'lightbox') {
        const idx = Number(actionTarget.dataset.index);
        openLightbox(Number.isNaN(idx) ? state.images.findIndex((x) => x.path === relPath) : idx);
      } else if (action === 'preview') {
        openFilePreview(relPath);
      } else if (action === 'download' && file) {
        location.href = file.download_url;
      } else if (action === 'copy-img' && file) {
        await copyImageToClipboard(file.url);
      } else if (action === 'copy-url' && file) {
        const ok = await copyTextToSystem(window.location.origin + file.url);
        showToast(ok ? '文件链接已复制' : '复制链接失败', ok ? 'success' : 'error');
      } else if (action === 'rename') {
        promptRename(relPath);
      } else if (action === 'move') {
        promptMove([relPath]);
      } else if (action === 'delete') {
        await deleteItem(relPath);
      }
    });

    // 灯箱按钮
    document.getElementById('lbPrev').addEventListener('click', () => stepLightbox(-1));
    document.getElementById('lbNext').addEventListener('click', () => stepLightbox(1));
    document.getElementById('lbImage').addEventListener('click', (e) => {
      e.currentTarget.classList.toggle('zoomed');
    });
    document.getElementById('lbCopyImg').addEventListener('click', () => {
      const img = state.images[state.lightboxIndex];
      if (img) copyImageToClipboard(img.url);
    });
    document.getElementById('lbCopyUrl').addEventListener('click', async () => {
      const img = state.images[state.lightboxIndex];
      if (!img) return;
      const ok = await copyTextToSystem(window.location.origin + img.url);
      showToast(ok ? '图片链接已复制' : '复制失败', ok ? 'success' : 'error');
    });
    document.getElementById('lbRename').addEventListener('click', () => {
      const img = state.images[state.lightboxIndex];
      if (img) {
        closeModal('lightboxModal');
        promptRename(img.path);
      }
    });
    document.getElementById('lbDelete').addEventListener('click', async () => {
      const img = state.images[state.lightboxIndex];
      if (!img) return;
      closeModal('lightboxModal');
      await deleteItem(img.path);
    });

    // 预览 Modal 按钮
    document.getElementById('pvSaveBtn').addEventListener('click', savePreviewFile);
    document.getElementById('pvCopyBtn').addEventListener('click', async () => {
      const editor = document.getElementById('pvEditor');
      if (!editor) return;
      const ok = await copyTextToSystem(editor.value);
      showToast(ok ? '已复制文件内容' : '复制失败', ok ? 'success' : 'error');
    });

    // 通用 Modal 提交 & 关闭
    document.getElementById('amForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!state.modalSubmitHandler) return;
      const submitBtn = document.getElementById('amSubmitBtn');
      submitBtn.disabled = true;
      try {
        await state.modalSubmitHandler();
        closeModal('actionModal');
      } catch (err) {
        showToast(err.message || '操作失败', 'error');
      } finally {
        submitBtn.disabled = false;
      }
    });

    document.addEventListener('click', (e) => {
      const closer = e.target.closest('[data-close-modal]');
      if (closer) closeModal(closer.dataset.closeModal);
    });

    // 键盘快捷键
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        if (!document.getElementById('previewModal').classList.contains('hidden') && state.previewEditable) {
          e.preventDefault();
          savePreviewFile();
          return;
        }
        if (document.activeElement === ta) {
          e.preventDefault();
          saveText();
          return;
        }
      }
      if (e.key === 'Escape') {
        ['actionModal', 'previewModal', 'lightboxModal'].forEach(closeModal);
      }
      if (!document.getElementById('lightboxModal').classList.contains('hidden')) {
        if (e.key === 'ArrowLeft') stepLightbox(-1);
        if (e.key === 'ArrowRight') stepLightbox(1);
      }
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    applyEditorPreferences();
    bindEvents();
    fetchData();
  });
})();
