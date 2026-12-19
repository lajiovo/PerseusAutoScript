/* Perseus Watchface Studio - 桌面与移动端自适应表盘编辑器 */

const DATA_SOURCE_LIST = [
  ['timeHour', '小时 (timeHour)'],
  ['timeMinute', '分钟 (timeMinute)'],
  ['timeSecond', '秒 (timeSecond)'],
  ['dateMonth', '月 (dateMonth)'],
  ['dateDay', '日 (dateDay)'],
  ['dateWeek', '星期 (dateWeek)'],
  ['dateLunarMonth', '农历月 (dateLunarMonth)'],
  ['dateLunarDay', '农历日 (dateLunarDay)'],
  ['miscIsPM', 'AM/PM (miscIsPM)'],
  ['systemStatusBattery', '电量 (systemStatusBattery)'],
  ['systemStatusCharge', '充电状态 (systemStatusCharge)'],
  ['healthHeartRate', '心率 (healthHeartRate)'],
  ['healthStepCount', '步数 (healthStepCount)'],
  ['healthStepProgress', '步数进度 (healthStepProgress)'],
  ['healthCalorieValue', '卡路里 (healthCalorieValue)'],
  ['healthCalorieProgress', '卡路里进度 (healthCalorieProgress)'],
  ['healthPressureIndex', '压力指数 (healthPressureIndex)'],
  ['healthSleepDuration', '睡眠时长 (healthSleepDuration)'],
  ['healthSleepTargetProgress', '睡眠进度 (healthSleepTargetProgress)'],
  ['weatherCurrentWeather', '当前天气 (weatherCurrentWeather)'],
  ['weatherCurrentTempature_temp', '当前温度 (weatherCurrentTempature)'],
  ['weatherTodayTemperatureMin_temp', '最低温度 (weatherTodayTempMin)'],
  ['weatherTodayTemperatureMax_temp', '最高温度 (weatherTodayTempMax)'],
];

const JUMP_APP_LIST = [
  ['group', '仅组合容器 (无跳转)'],
  ['none', '无跳转'],
  ['heartrate', '心率 (heartrate)'],
  ['activities', '活力指标/步数 (activities)'],
  ['pressure', '压力 (pressure)'],
  ['sleep', '睡眠 (sleep)'],
  ['weather', '天气 (weather)'],
  ['media', '音乐控制 (media)'],
  ['alipay', '支付宝 (alipay)'],
  ['wxpay', '微信支付 (wxpay)'],
  ['alarm', '闹钟 (alarm)'],
  ['settings', '设置 (settings)'],
  ['remoteCamera', '远程拍照 (remoteCamera)'],
  ['voiceAssistant', '小爱同学 (voiceAssistant)'],
];

const KIND_META = {
  Image: { icon: '🖼️', label: '静态图片' },
  Sprite: { icon: '🎞️', label: '序列帧动画' },
  ImageNumber: { icon: '🔢', label: '动态数字' },
  ImageValues: { icon: '🎚️', label: '状态图组' },
  Pointer: { icon: '🧭', label: '旋转指针' },
  ArcProgressBar: { icon: '⭕', label: '圆弧进度条' },
  LineProgressBar: { icon: '▬', label: '直线进度条' },
  Widget: { icon: '📦', label: '跳转容器' },
};

const state = {
  projectId: null,
  project: null,
  assets: [],
  assetFilter: 'all',
  activeThemeIdx: 0,
  selectedLayerId: null,
  selectedParentId: null, // 若选中 Widget 子节点，记录父 Widget id
  zoom: 0.9,
  showBoxes: true,
  showGrid: false,
  animPlaying: true,
  animStartTime: performance.now(),
  imageCache: new Map(), // relPath -> HTMLImageElement
  statusData: null,
  sim: {
    hour: 10,
    min: 9,
    sec: 30,
    month: 12,
    day: 19,
    week: 6,
    battery: 85,
    charge: 0,
    heartRate: 76,
    steps: 6842,
    calorie: 320,
    pressure: 38,
    sleep: 450,
    temp: 22,
    weather: 0,
  },
  drag: {
    active: false,
    layer: null,
    startX: 0,
    startY: 0,
    origX: 0,
    origY: 0,
  },
  picker: {
    multi: false,
    selected: [],
    onConfirm: null,
  },
  mobilePane: 'canvas',
};

const canvas = document.getElementById('wfCanvas');
const ctx = canvas.getContext('2d');

/* ==================== 工具函数 ==================== */

function showToast(msg, type = 'ok') {
  const box = document.getElementById('toastContainer');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

function formatBytes(bytes) {
  if (!bytes && bytes !== 0) return '-';
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / 1024 / 1024).toFixed(2) + ' MB';
}

function assetUrl(relPath) {
  if (!state.projectId || !relPath) return '';
  return `/watchface/project/${encodeURIComponent(state.projectId)}/asset/${relPath.split('/').map(encodeURIComponent).join('/')}`;
}

function getImageObj(relPath) {
  if (!relPath) return null;
  const key = `${state.projectId}::${relPath}`;
  let img = state.imageCache.get(key);
  if (!img) {
    img = new Image();
    img.crossOrigin = 'anonymous';
    img.src = assetUrl(relPath);
    state.imageCache.set(key, img);
  }
  return img;
}

function getActiveTheme() {
  if (!state.project || !state.project.themes || !state.project.themes.length) return null;
  return state.project.themes[state.activeThemeIdx] || state.project.themes[0];
}

function findLayerById(id) {
  const th = getActiveTheme();
  if (!th || !id) return { layer: null, parent: null };
  for (const l of th.layers) {
    if (l.id === id) return { layer: l, parent: null };
    if (l.children) {
      for (const ch of l.children) {
        if (ch.id === id) return { layer: ch, parent: l };
      }
    }
  }
  return { layer: null, parent: null };
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
}

/* ==================== 初始化与状态加载 ==================== */

async function loadStatus() {
  try {
    const res = await fetch('/watchface/status');
    const data = await res.json();
    state.statusData = data;
    const pill = document.getElementById('engineStatusPill');
    if (data.engine_ready) {
      pill.textContent = '🦀 Rust 引擎就绪';
      pill.classList.remove('offline');
    } else {
      pill.textContent = '🦀 引擎未编译';
      pill.classList.add('offline');
    }
    renderProjectModalLists();
  } catch (e) {
    showToast('连接后端失败: ' + e.message, 'err');
  }
}

function renderProjectModalLists() {
  if (!state.statusData) return;
  const rawGrid = document.getElementById('rawWatchfaceGrid');
  const raws = state.statusData.raw_watchfaces || [];
  if (!raws.length) {
    rawGrid.innerHTML = '<div class="muted">watchface-raw 目录下暂无表盘</div>';
  } else {
    rawGrid.innerHTML = raws.map(r => `
      <div class="raw-card">
        <div class="raw-card-top">
          ${r.preview_url ? `<img class="raw-thumb" src="${r.preview_url}" alt="">` : '<div class="raw-thumb"></div>'}
          <div class="raw-meta">
            <div class="raw-title" title="${escapeHtml(r.name)}">${escapeHtml(r.name)}</div>
            <div class="raw-sub">${escapeHtml(r.watchface_type)} · ${escapeHtml(r.size)}</div>
            <div class="raw-sub">${formatBytes(r.bin_size)} · ${escapeHtml(r.author || r.folder.slice(0,8))}</div>
          </div>
        </div>
        <div class="raw-actions">
          <button class="btn btn-sm btn-primary" onclick="importRawWatchface('${escapeHtml(r.folder)}')">📥 拆解导入</button>
        </div>
      </div>
    `).join('');
  }

  const projGrid = document.getElementById('existingProjectGrid');
  const projs = state.statusData.projects || [];
  if (!projs.length) {
    projGrid.innerHTML = '<div class="muted">暂无已保存的表盘工程，可先从 watchface-raw 导入或新建</div>';
  } else {
    projGrid.innerHTML = projs.map(p => `
      <div class="raw-card">
        <div class="raw-card-top">
          ${p.preview_url ? `<img class="raw-thumb" src="${p.preview_url}" alt="">` : '<div class="raw-thumb"></div>'}
          <div class="raw-meta">
            <div class="raw-title" title="${escapeHtml(p.name)}">${escapeHtml(p.name)}</div>
            <div class="raw-sub">${p.width}×${p.height} · ${p.theme_count} 样式</div>
            <div class="raw-sub">${escapeHtml(p.updated_at)}</div>
          </div>
        </div>
        <div class="raw-actions">
          <button class="btn btn-sm btn-primary" onclick="openExistingProject('${escapeHtml(p.id)}')">打开编辑</button>
          <button class="btn btn-sm btn-danger" onclick="deleteExistingProject('${escapeHtml(p.id)}')">删除</button>
        </div>
      </div>
    `).join('');
  }
}

function openProjectModal() {
  loadStatus();
  document.getElementById('projectModal').classList.remove('hidden');
}

function closeModal(id) {
  document.getElementById(id).classList.add('hidden');
}

function switchProjTab(tab) {
  document.querySelectorAll('.mtab').forEach(b => b.classList.toggle('active', b.dataset.ptab === tab));
  document.getElementById('projTabRaw').classList.toggle('hidden', tab !== 'raw');
  document.getElementById('projTabProjects').classList.toggle('hidden', tab !== 'projects');
  document.getElementById('projTabUpload').classList.toggle('hidden', tab !== 'upload');
  document.getElementById('projTabCreate').classList.toggle('hidden', tab !== 'create');
}

async function importRawWatchface(folder) {
  showToast('正在调用 Rust 引擎拆解表盘与提取素材...');
  try {
    const res = await fetch('/watchface/import/raw', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '导入失败');
    loadProjectIntoEditor(data.project_id, data.project, data.assets);
    closeModal('projectModal');
    showToast(`拆解完成 (${data.engine_meta?.elapsed_ms ?? 0}ms)，提取 ${data.assets.length} 个素材`);
  } catch (e) {
    showToast(e.message, 'err');
  }
}

async function importUploadedBin(file) {
  if (!file) return;
  showToast('正在上传并拆解 ' + file.name + ' ...');
  const fd = new FormData();
  fd.append('file', file);
  try {
    const res = await fetch('/watchface/import/upload', { method: 'POST', body: fd });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '导入失败');
    loadProjectIntoEditor(data.project_id, data.project, data.assets);
    closeModal('projectModal');
    showToast(`拆解完成，共 ${data.assets.length} 个素材`);
  } catch (e) {
    showToast(e.message, 'err');
  }
}

async function createBlankProject() {
  const payload = {
    name: document.getElementById('newProjName').value.trim() || '新建自定义表盘',
    pkg_name: document.getElementById('newProjPkg').value.trim() || '120917990001',
    author: document.getElementById('newProjAuthor').value.trim() || 'Perseus',
    width: parseInt(document.getElementById('newProjW').value, 10) || 432,
    height: parseInt(document.getElementById('newProjH').value, 10) || 514,
  };
  try {
    const res = await fetch('/watchface/project/create', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '创建失败');
    loadProjectIntoEditor(data.project_id, data.project, data.assets);
    closeModal('projectModal');
    showToast('已创建空白表盘工程');
  } catch (e) {
    showToast(e.message, 'err');
  }
}

async function openExistingProject(pid) {
  try {
    const res = await fetch(`/watchface/project/${encodeURIComponent(pid)}`);
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '读取失败');
    loadProjectIntoEditor(data.project_id, data.project, data.assets);
    closeModal('projectModal');
    showToast('已打开工程: ' + data.project.name);
  } catch (e) {
    showToast(e.message, 'err');
  }
}

async function deleteExistingProject(pid) {
  if (!confirm('确定永久删除该表盘工程及素材吗？')) return;
  try {
    const res = await fetch(`/watchface/project/${encodeURIComponent(pid)}`, { method: 'DELETE' });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '删除失败');
    if (state.projectId === pid) {
      state.projectId = null;
      state.project = null;
      document.getElementById('emptyStageHint').classList.remove('hidden');
    }
    loadStatus();
    showToast('工程已删除');
  } catch (e) {
    showToast(e.message, 'err');
  }
}

function loadProjectIntoEditor(pid, project, assets) {
  state.projectId = pid;
  state.project = project;
  state.assets = assets || [];
  state.activeThemeIdx = 0;
  state.selectedLayerId = null;
  state.selectedParentId = null;
  state.imageCache.clear();

  canvas.width = project.width || 432;
  canvas.height = project.height || 514;
  document.getElementById('emptyStageHint').classList.add('hidden');

  updateHeaderMeta();
  renderThemeTabs();
  renderLayers();
  renderAssets();
  renderInspector();
  fitCanvas();
}

function updateHeaderMeta() {
  if (!state.project) return;
  document.getElementById('projTitle').textContent = state.project.name || '未命名表盘';
  document.getElementById('projMeta').textContent = `${state.project.pkg_name} · ${state.project.width}×${state.project.height} · ${state.project.watchface_type}`;
}

/* ==================== Theme 管理 ==================== */

function renderThemeTabs() {
  const box = document.getElementById('themeTabs');
  if (!state.project) { box.innerHTML = ''; return; }
  box.innerHTML = state.project.themes.map((t, idx) => `
    <button class="theme-pill ${idx === state.activeThemeIdx ? 'active' : ''} ${t.is_aod ? 'aod' : ''}"
            onclick="selectTheme(${idx})">
      ${t.is_aod ? '🌙 ' : '☀️ '}${escapeHtml(t.name)}
    </button>
  `).join('');
}

function selectTheme(idx) {
  state.activeThemeIdx = idx;
  state.selectedLayerId = null;
  state.selectedParentId = null;
  renderThemeTabs();
  renderLayers();
  renderInspector();
}

function addNewTheme() {
  if (!state.project) { showToast('请先打开或新建一个工程', 'err'); return; }
  const isAod = confirm('点击“确定”创建息屏 (AOD) 样式，点击“取消”创建亮屏 (Normal) 样式');
  const idx = state.project.themes.length;
  state.project.themes.push({
    id: 'theme_' + idx,
    name: isAod ? `息屏${idx + 1}` : `样式${idx + 1}`,
    is_aod: isAod,
    type_or_bg: 0x80000000,
    preview_image: null,
    layers: [],
    slots: [],
  });
  selectTheme(idx);
  showToast('已新增样式');
}

/* ==================== 图层列表与增删改 ==================== */

function renderLayers() {
  const th = getActiveTheme();
  const list = document.getElementById('layerList');
  if (!th) {
    document.getElementById('layerCountLabel').textContent = '0 个图层';
    list.innerHTML = '';
    return;
  }
  document.getElementById('layerCountLabel').textContent = `${th.layers.length} 个顶层图层`;

  // 顶部图层显示在列表最上方（倒序），与 PS/Figma 一致
  let html = '';
  for (let i = th.layers.length - 1; i >= 0; i--) {
    const l = th.layers[i];
    const meta = KIND_META[l.kind] || { icon: '📄', label: l.kind };
    const sel = l.id === state.selectedLayerId;
    html += `
      <div class="layer-item ${sel ? 'selected' : ''}" onclick="selectLayer('${l.id}')">
        <span class="layer-icon">${meta.icon}</span>
        <div class="layer-info">
          <div class="layer-name">${escapeHtml(l.name)}</div>
          <div class="layer-sub">${meta.label} · (${l.x}, ${l.y})${l.data_source ? ' · ' + l.data_source : ''}</div>
        </div>
        <div class="layer-actions" onclick="event.stopPropagation()">
          <button class="mini-btn" title="显隐" onclick="toggleLayerVis('${l.id}')">${l.visible ? '👁️' : '🙈'}</button>
          <button class="mini-btn" title="上移" onclick="moveLayer(${i}, 1)">▲</button>
          <button class="mini-btn" title="下移" onclick="moveLayer(${i}, -1)">▼</button>
          <button class="mini-btn" title="删除" onclick="deleteLayer('${l.id}')">🗑️</button>
        </div>
      </div>
    `;
    if (l.children && l.children.length) {
      l.children.forEach(ch => {
        const cm = KIND_META[ch.kind] || { icon: '▫', label: ch.kind };
        const csel = ch.id === state.selectedLayerId;
        html += `
          <div class="layer-item child-item ${csel ? 'selected' : ''}" onclick="selectLayer('${ch.id}', '${l.id}')">
            <span class="layer-icon">${cm.icon}</span>
            <div class="layer-info">
              <div class="layer-name">${escapeHtml(ch.name)}</div>
              <div class="layer-sub">子组件 · (${ch.x}, ${ch.y})${ch.data_source ? ' · ' + ch.data_source : ''}</div>
            </div>
            <div class="layer-actions" onclick="event.stopPropagation()">
              <button class="mini-btn" title="删除子组件" onclick="deleteChildLayer('${l.id}', '${ch.id}')">✕</button>
            </div>
          </div>
        `;
      });
    }
  }
  list.innerHTML = html || '<div class="muted" style="padding:12px;text-align:center;">当前样式暂无图层，点击右上角添加</div>';
}

function selectLayer(id, parentId = null) {
  state.selectedLayerId = id;
  state.selectedParentId = parentId;
  renderLayers();
  renderInspector();
}

function toggleLayerVis(id) {
  const { layer } = findLayerById(id);
  if (layer) {
    layer.visible = !layer.visible;
    renderLayers();
  }
}

function moveLayer(idx, dir) {
  const th = getActiveTheme();
  if (!th) return;
  const target = idx + dir;
  if (target < 0 || target >= th.layers.length) return;
  [th.layers[idx], th.layers[target]] = [th.layers[target], th.layers[idx]];
  renderLayers();
}

function deleteLayer(id) {
  const th = getActiveTheme();
  if (!th) return;
  th.layers = th.layers.filter(l => l.id !== id);
  if (state.selectedLayerId === id || state.selectedParentId === id) {
    state.selectedLayerId = null;
    state.selectedParentId = null;
  }
  renderLayers();
  renderInspector();
}

function deleteChildLayer(parentId, childId) {
  const { layer: parent } = findLayerById(parentId);
  if (!parent || !parent.children) return;
  parent.children = parent.children.filter(c => c.id !== childId);
  if (state.selectedLayerId === childId) {
    state.selectedLayerId = parentId;
    state.selectedParentId = null;
  }
  renderLayers();
  renderInspector();
}

function createLayerTemplate(kind) {
  const id = 'layer_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 5);
  const firstImg = state.assets.find(a => a.category !== 'preview')?.path || null;
  const base = {
    id,
    name: (KIND_META[kind]?.label || kind),
    kind,
    x: 60,
    y: 120,
    w: 100,
    h: 100,
    visible: true,
    recolor: false,
    images: [],
    value_thresholds: [],
    children: [],
  };
  if (kind === 'Image') {
    base.image = firstImg;
  } else if (kind === 'ImageNumber') {
    base.data_source = 'timeHour';
    base.digits = 2;
    base.align = 'left';
    base.leading_zero = true;
    base.spacing = 0;
    base.refresh_ms = 1000;
    base.w = 32; base.h = 48;
  } else if (kind === 'ImageValues') {
    base.data_source = 'dateWeek';
    base.value_thresholds = [];
    base.value_flags = 0;
  } else if (kind === 'Sprite') {
    base.fps = 10;
    base.repeat_infinite = true;
  } else if (kind === 'Pointer') {
    base.data_source = 'timeHour';
    base.image = firstImg;
    base.value_min = 0;
    base.value_max = 12;
    base.pivot_x = 10;
    base.pivot_y = 60;
    base.start_angle = 0;
    base.end_angle = 3600;
    base.w = 20; base.h = 80;
  } else if (kind === 'ArcProgressBar' || kind === 'LineProgressBar') {
    base.data_source = 'systemStatusBattery';
    base.image = firstImg;
    base.value_min = 0;
    base.value_max = 100;
    base.pivot_x = 50;
    base.pivot_y = 50;
    base.start_angle = 0;
    base.end_angle = 3600;
    base.radius = 44;
    base.line_width = 10;
  } else if (kind === 'Widget') {
    base.jump_app = 'heartrate';
    base.w = 140; base.h = 60;
  }
  return base;
}

function addLayerFromToolbar() {
  const th = getActiveTheme();
  if (!th) { showToast('请先打开或新建一个工程', 'err'); return; }
  const kind = document.getElementById('addLayerKind').value;
  const layer = createLayerTemplate(kind);
  th.layers.push(layer);
  selectLayer(layer.id);
  showToast('已添加 ' + layer.name);
}

function addChildToWidget(parentId, kind) {
  const { layer: parent } = findLayerById(parentId);
  if (!parent) return;
  if (!parent.children) parent.children = [];
  const child = createLayerTemplate(kind);
  child.x = 10; child.y = 10;
  parent.children.push(child);
  selectLayer(child.id, parentId);
}

/* ==================== 属性检查器 ==================== */

function renderInspector() {
  const body = document.getElementById('inspectorBody');
  const title = document.getElementById('inspectorTitle');
  if (!state.project) {
    title.textContent = '⚙️ 属性检查器';
    body.innerHTML = '<div class="muted">请先导入或新建表盘工程</div>';
    return;
  }

  const { layer, parent } = findLayerById(state.selectedLayerId);
  if (!layer) {
    title.textContent = '⌚ 表盘全局属性';
    const th = getActiveTheme();
    body.innerHTML = `
      <div class="prop-section">
        <div class="prop-section-title">基本信息</div>
        <div class="prop-field"><label>表盘名称</label><input type="text" value="${escapeHtml(state.project.name)}" oninput="state.project.name=this.value;updateHeaderMeta()"></div>
        <div class="prop-field"><label>包名 (pkgName)</label><input type="text" value="${escapeHtml(state.project.pkg_name)}" oninput="state.project.pkg_name=this.value;updateHeaderMeta()"></div>
        <div class="prop-field"><label>作者</label><input type="text" value="${escapeHtml(state.project.author)}" oninput="state.project.author=this.value"></div>
        <div class="prop-row">
          <div class="prop-field"><label>表盘类型</label>
            <select onchange="state.project.watchface_type=this.value;updateHeaderMeta()">
              <option value="normal" ${state.project.watchface_type === 'normal' ? 'selected' : ''}>普通/动态 (normal)</option>
              <option value="photoAlbum" ${state.project.watchface_type === 'photoAlbum' ? 'selected' : ''}>相册自定义 (photoAlbum)</option>
            </select>
          </div>
          <div class="prop-field"><label>协议版本</label>
            <select onchange="state.project.proto_ver=parseInt(this.value,10)">
              <option value="${0x0903}" ${state.project.proto_ver >= 0x900 ? 'selected' : ''}>1.9.3 (12槽位)</option>
              <option value="${0x0800}" ${state.project.proto_ver < 0x900 ? 'selected' : ''}>1.8.x (10槽位)</option>
            </select>
          </div>
        </div>
      </div>
      ${th ? `
      <div class="prop-section">
        <div class="prop-section-title">当前样式 (${th.is_aod ? 'AOD 息屏' : 'Normal 亮屏'})</div>
        <div class="prop-field"><label>样式名称</label><input type="text" value="${escapeHtml(th.name)}" oninput="getActiveTheme().name=this.value;renderThemeTabs()"></div>
        <div class="prop-row">
          <button class="btn btn-sm btn-ghost" onclick="captureCurrentPreview()">📸 截取当前画布为预览图</button>
          ${state.project.themes.length > 1 ? `<button class="btn btn-sm btn-danger" onclick="deleteActiveTheme()">删除此样式</button>` : ''}
        </div>
      </div>` : ''}
    `;
    return;
  }

  const meta = KIND_META[layer.kind] || { icon: '📄', label: layer.kind };
  title.textContent = `${meta.icon} ${meta.label}`;

  let html = `
    <div class="prop-section">
      <div class="prop-section-title">基础与几何${parent ? '（相对容器坐标）' : ''}</div>
      <div class="prop-field"><label>名称</label><input type="text" value="${escapeHtml(layer.name)}" oninput="updateSelProp('name', this.value, true)"></div>
      <div class="prop-row">
        <div class="prop-field"><label>X 坐标</label><input type="number" value="${layer.x}" oninput="updateSelProp('x', parseInt(this.value,10)||0)"></div>
        <div class="prop-field"><label>Y 坐标</label><input type="number" value="${layer.y}" oninput="updateSelProp('y', parseInt(this.value,10)||0)"></div>
      </div>
      <div class="prop-row">
        <div class="prop-field"><label>宽 W</label><input type="number" value="${layer.w}" oninput="updateSelProp('w', Math.max(1, parseInt(this.value,10)||1))"></div>
        <div class="prop-field"><label>高 H</label><input type="number" value="${layer.h}" oninput="updateSelProp('h', Math.max(1, parseInt(this.value,10)||1))"></div>
      </div>
      <div class="prop-row">
        <label class="prop-check"><input type="checkbox" ${layer.visible ? 'checked' : ''} onchange="updateSelProp('visible', this.checked, true)"> 画布可见</label>
        <label class="prop-check"><input type="checkbox" ${layer.recolor ? 'checked' : ''} onchange="updateSelProp('recolor', this.checked)"> 允许重着色</label>
      </div>
    </div>
  `;

  // 单图绑定
  if (['Image', 'Pointer', 'ArcProgressBar', 'LineProgressBar'].includes(layer.kind)) {
    html += `
      <div class="prop-section">
        <div class="prop-section-title">绑定图片素材</div>
        <div class="img-preview-strip">
          ${layer.image ? `<img src="${assetUrl(layer.image)}"><span class="muted" style="word-break:break-all;">${escapeHtml(layer.image)}</span>` : '<span class="muted">未选择图片</span>'}
        </div>
        <button class="btn btn-sm btn-primary" onclick="openSingleImagePicker('image')">🖼️ 从素材库选择图片</button>
      </div>
    `;
  }

  // 图组绑定
  if (['ImageNumber', 'ImageValues', 'Sprite'].includes(layer.kind)) {
    const imgs = layer.images || [];
    html += `
      <div class="prop-section">
        <div class="prop-section-title">绑定图组 (${imgs.length} 张)</div>
        <div class="img-preview-strip">
          ${imgs.length ? imgs.slice(0, 12).map(p => `<img src="${assetUrl(p)}" title="${escapeHtml(p)}">`).join('') : '<span class="muted">未配置图组</span>'}
          ${imgs.length > 12 ? `<span class="muted">+${imgs.length - 12} 张</span>` : ''}
        </div>
        <button class="btn btn-sm btn-primary" onclick="openMultiImagePicker()">🎞️ 管理/选择图组素材</button>
      </div>
    `;
  }

  // 数据源组件通用
  if (['ImageNumber', 'ImageValues', 'Pointer', 'ArcProgressBar', 'LineProgressBar'].includes(layer.kind)) {
    const dsOpts = DATA_SOURCE_LIST.map(([k, lbl]) => `<option value="${k}" ${layer.data_source === k ? 'selected' : ''}>${lbl}</option>`).join('');
    html += `
      <div class="prop-section">
        <div class="prop-section-title">数据源与参数</div>
        <div class="prop-field"><label>数据源</label><select onchange="updateSelProp('data_source', this.value, true)">${dsOpts}</select></div>
    `;
    if (layer.kind === 'ImageNumber') {
      html += `
        <div class="prop-row">
          <div class="prop-field"><label>显示位数</label><input type="number" min="1" max="8" value="${layer.digits ?? 2}" oninput="updateSelProp('digits', parseInt(this.value,10)||1)"></div>
          <div class="prop-field"><label>字间距</label><input type="number" value="${layer.spacing ?? 0}" oninput="updateSelProp('spacing', parseInt(this.value,10)||0)"></div>
        </div>
        <div class="prop-row">
          <div class="prop-field"><label>对齐方式</label>
            <select onchange="updateSelProp('align', this.value); updateSelProp('number_subtype_raw', null);">
              <option value="left" ${layer.align === 'left' ? 'selected' : ''}>左对齐</option>
              <option value="center" ${layer.align === 'center' ? 'selected' : ''}>居中</option>
              <option value="right" ${layer.align === 'right' ? 'selected' : ''}>右对齐</option>
            </select>
          </div>
          <div class="prop-field" style="justify-content:flex-end;">
            <label class="prop-check"><input type="checkbox" ${layer.leading_zero ? 'checked' : ''} onchange="updateSelProp('leading_zero', this.checked); updateSelProp('number_subtype_raw', null);"> 前导补零</label>
          </div>
        </div>
        <div class="prop-field">
          <label>单位/后缀图标</label>
          <div class="prop-row">
            <button class="btn btn-xs btn-ghost" onclick="openSingleImagePicker('unit_image')">${layer.unit_image ? '更换图标' : '选择图标'}</button>
            ${layer.unit_image ? `<button class="btn btn-xs btn-danger" onclick="updateSelProp('unit_image', null);renderInspector()">清除</button>` : ''}
          </div>
        </div>
      `;
    } else if (layer.kind === 'ImageValues') {
      html += `
        <div class="prop-field">
          <label>分段阈值（逗号分隔，空则按索引）</label>
          <input type="text" value="${(layer.value_thresholds || []).join(', ')}"
                 onchange="updateThresholds(this.value)" placeholder="如: 0, 20, 40, 60, 80, 100">
        </div>
      `;
    } else if (layer.kind === 'Pointer' || layer.kind === 'ArcProgressBar' || layer.kind === 'LineProgressBar') {
      html += `
        <div class="prop-row">
          <div class="prop-field"><label>最小值</label><input type="number" value="${layer.value_min ?? 0}" oninput="updateSelProp('value_min', parseInt(this.value,10)||0)"></div>
          <div class="prop-field"><label>最大值</label><input type="number" value="${layer.value_max ?? 100}" oninput="updateSelProp('value_max', parseInt(this.value,10)||100)"></div>
        </div>
        <div class="prop-row">
          <div class="prop-field"><label>中心 X</label><input type="number" value="${layer.pivot_x ?? 0}" oninput="updateSelProp('pivot_x', parseInt(this.value,10)||0)"></div>
          <div class="prop-field"><label>中心 Y</label><input type="number" value="${layer.pivot_y ?? 0}" oninput="updateSelProp('pivot_y', parseInt(this.value,10)||0)"></div>
        </div>
        <div class="prop-row">
          <div class="prop-field"><label>起始角 (0.1°)</label><input type="number" value="${layer.start_angle ?? 0}" oninput="updateSelProp('start_angle', parseInt(this.value,10)||0)"></div>
          <div class="prop-field"><label>结束角 (0.1°)</label><input type="number" value="${layer.end_angle ?? 3600}" oninput="updateSelProp('end_angle', parseInt(this.value,10)||3600)"></div>
        </div>
      `;
      if (layer.kind !== 'Pointer') {
        html += `
          <div class="prop-row">
            <div class="prop-field"><label>半径</label><input type="number" value="${layer.radius ?? 50}" oninput="updateSelProp('radius', parseInt(this.value,10)||10)"></div>
            <div class="prop-field"><label>线宽</label><input type="number" value="${layer.line_width ?? 12}" oninput="updateSelProp('line_width', parseInt(this.value,10)||2)"></div>
          </div>
        `;
      }
    }
    html += `</div>`;
  }

  // Sprite 参数
  if (layer.kind === 'Sprite') {
    html += `
      <div class="prop-section">
        <div class="prop-section-title">序列帧动画参数</div>
        <div class="prop-row">
          <div class="prop-field"><label>帧率 (FPS)</label><input type="number" min="1" max="60" value="${layer.fps ?? 10}" oninput="updateSelProp('fps', Math.max(1, parseInt(this.value,10)||10)); updateSelProp('refresh_ms', Math.round(1000 / Math.max(1, parseInt(this.value,10)||10)));"></div>
          <div class="prop-field" style="justify-content:flex-end;">
            <label class="prop-check"><input type="checkbox" ${layer.repeat_infinite !== false ? 'checked' : ''} onchange="updateSelProp('repeat_infinite', this.checked)"> 循环播放</label>
          </div>
        </div>
      </div>
    `;
  }

  // Widget 参数
  if (layer.kind === 'Widget') {
    const jOpts = JUMP_APP_LIST.map(([k, lbl]) => `<option value="${k}" ${layer.jump_app === k ? 'selected' : ''}>${lbl}</option>`).join('');
    html += `
      <div class="prop-section">
        <div class="prop-section-title">点击跳转与子组件</div>
        <div class="prop-field"><label>点击跳转应用</label><select onchange="updateSelProp('jump_app', this.value); updateSelProp('jump_app_code', null);">${jOpts}</select></div>
        <div class="prop-row">
          <button class="btn btn-xs btn-primary" onclick="addChildToWidget('${layer.id}', 'Image')">＋子图片</button>
          <button class="btn btn-xs btn-primary" onclick="addChildToWidget('${layer.id}', 'ImageNumber')">＋子数字</button>
        </div>
      </div>
    `;
  }

  body.innerHTML = html;
}

function updateSelProp(key, val, refreshList = false) {
  const { layer } = findLayerById(state.selectedLayerId);
  if (!layer) return;
  layer[key] = val;
  if (refreshList) renderLayers();
}

function updateThresholds(str) {
  const { layer } = findLayerById(state.selectedLayerId);
  if (!layer) return;
  const arr = str.split(/[,，\s]+/).map(s => s.trim()).filter(Boolean).map(Number).filter(n => !Number.isNaN(n));
  layer.value_thresholds = arr;
}

function deleteActiveTheme() {
  if (!state.project || state.project.themes.length <= 1) return;
  if (!confirm('确定删除当前样式吗？')) return;
  state.project.themes.splice(state.activeThemeIdx, 1);
  selectTheme(Math.max(0, state.activeThemeIdx - 1));
}

/* ==================== 素材库与选图器 ==================== */

function switchLeftTab(tab) {
  document.querySelectorAll('.ptab').forEach(b => b.classList.toggle('active', b.dataset.ltab === tab));
  document.getElementById('leftTabLayers').classList.toggle('hidden', tab !== 'layers');
  document.getElementById('leftTabAssets').classList.toggle('hidden', tab !== 'assets');
}

function setAssetFilter(cat) {
  state.assetFilter = cat;
  document.querySelectorAll('#assetFilterRow .chip').forEach(c => c.classList.toggle('active', c.dataset.cat === cat));
  renderAssets();
}

function renderAssets() {
  const grid = document.getElementById('assetGrid');
  if (!state.projectId) { grid.innerHTML = ''; return; }
  const q = (document.getElementById('assetSearch')?.value || '').trim().toLowerCase();
  const list = state.assets.filter(a => {
    if (state.assetFilter !== 'all' && a.category !== state.assetFilter) return false;
    if (q && !a.path.toLowerCase().includes(q)) return false;
    return true;
  });
  if (!list.length) {
    grid.innerHTML = '<div class="muted" style="grid-column:1/-1;text-align:center;padding:14px;">无匹配素材</div>';
    return;
  }
  grid.innerHTML = list.slice(0, 200).map(a => `
    <div class="asset-card" title="${escapeHtml(a.path)} (${formatBytes(a.size)}) - 点击添加为图片图层"
         onclick="quickUseAsset('${escapeHtml(a.path)}')">
      <div class="asset-thumb-box"><img loading="lazy" src="${assetUrl(a.path)}" alt=""></div>
      <div class="asset-fname">${escapeHtml(a.name)}</div>
    </div>
  `).join('');
}

function quickUseAsset(relPath) {
  const th = getActiveTheme();
  if (!th) return;
  const img = getImageObj(relPath);
  const w = img?.naturalWidth || 100;
  const h = img?.naturalHeight || 100;
  const layer = createLayerTemplate('Image');
  layer.name = relPath.split('/').pop().replace(/\.png$/i, '');
  layer.image = relPath;
  layer.w = w;
  layer.h = h;
  layer.x = Math.max(0, Math.round((canvas.width - w) / 2));
  layer.y = Math.max(0, Math.round((canvas.height - h) / 2));
  th.layers.push(layer);
  selectLayer(layer.id);
  showToast('已将素材添加到画布');
}

async function uploadAssets(files) {
  if (!state.projectId || !files || !files.length) return;
  const fd = new FormData();
  for (const f of files) fd.append('files', f);
  try {
    const res = await fetch(`/watchface/project/${encodeURIComponent(state.projectId)}/asset/upload`, {
      method: 'POST',
      body: fd,
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '上传失败');
    state.assets = data.assets;
    setAssetFilter('upload');
    showToast(`成功上传 ${data.uploaded.length} 张素材`);
  } catch (e) {
    showToast(e.message, 'err');
  }
  document.getElementById('assetUploadInput').value = '';
}

function openSingleImagePicker(propKey) {
  state.picker = {
    multi: false,
    selected: [],
    onConfirm: (paths) => {
      const { layer } = findLayerById(state.selectedLayerId);
      if (layer && paths[0]) {
        layer[propKey] = paths[0];
        if (propKey === 'image') {
          const im = getImageObj(paths[0]);
          if (im && im.complete && im.naturalWidth) {
            layer.w = im.naturalWidth;
            layer.h = im.naturalHeight;
          }
        }
        renderInspector();
      }
    },
  };
  document.getElementById('pickerTitle').textContent = '选择单张图片素材';
  document.getElementById('btnPickerClear').classList.add('hidden');
  document.getElementById('btnPickerConfirm').classList.add('hidden');
  document.getElementById('pickerSelectedStrip').classList.add('hidden');
  document.getElementById('pickerSearch').value = '';
  renderPickerGrid();
  document.getElementById('pickerModal').classList.remove('hidden');
}

function openMultiImagePicker() {
  const { layer } = findLayerById(state.selectedLayerId);
  if (!layer) return;
  state.picker = {
    multi: true,
    selected: [...(layer.images || [])],
    onConfirm: (paths) => {
      layer.images = paths;
      if (paths[0]) {
        const im = getImageObj(paths[0]);
        if (im && im.complete && im.naturalWidth) {
          layer.w = im.naturalWidth;
          layer.h = im.naturalHeight;
        }
      }
      renderInspector();
    },
  };
  document.getElementById('pickerTitle').textContent = '管理图组素材（按点击顺序排列）';
  document.getElementById('btnPickerClear').classList.remove('hidden');
  document.getElementById('btnPickerConfirm').classList.remove('hidden');
  document.getElementById('pickerSelectedStrip').classList.remove('hidden');
  document.getElementById('pickerSearch').value = '';
  renderPickerGrid();
  document.getElementById('pickerModal').classList.remove('hidden');
}

function renderPickerGrid() {
  const q = (document.getElementById('pickerSearch').value || '').trim().toLowerCase();
  const list = state.assets.filter(a => !q || a.path.toLowerCase().includes(q));
  const strip = document.getElementById('pickerSelectedStrip');
  const info = document.getElementById('pickerSelectedInfo');

  if (state.picker.multi) {
    info.textContent = `已选 ${state.picker.selected.length} 张`;
    strip.innerHTML = state.picker.selected.map((p, idx) => `
      <div class="picker-sel-chip">
        <span>${idx}</span>
        <img src="${assetUrl(p)}">
        <button class="mini-btn" onclick="removePickerAt(${idx})">✕</button>
      </div>
    `).join('') || '<span class="muted">点击下方素材依次加入图组（如数字 0~9 或动画帧）</span>';
  } else {
    info.textContent = '点击图片立即应用';
  }

  const grid = document.getElementById('pickerGrid');
  grid.innerHTML = list.slice(0, 240).map(a => `
    <div class="asset-card ${state.picker.selected.includes(a.path) ? 'selected' : ''}"
         onclick="pickAssetItem('${escapeHtml(a.path)}')">
      <div class="asset-thumb-box"><img loading="lazy" src="${assetUrl(a.path)}"></div>
      <div class="asset-fname">${escapeHtml(a.name)}</div>
    </div>
  `).join('');
}

function pickAssetItem(relPath) {
  if (!state.picker.multi) {
    state.picker.onConfirm && state.picker.onConfirm([relPath]);
    closeModal('pickerModal');
  } else {
    state.picker.selected.push(relPath);
    renderPickerGrid();
  }
}

function removePickerAt(idx) {
  state.picker.selected.splice(idx, 1);
  renderPickerGrid();
}

function clearPickerSelection() {
  state.picker.selected = [];
  renderPickerGrid();
}

function confirmPickerSelection() {
  state.picker.onConfirm && state.picker.onConfirm([...state.picker.selected]);
  closeModal('pickerModal');
}

/* ==================== 实时数据模拟器 ==================== */

function getSimulatedValue(ds) {
  const s = state.sim;
  switch (ds) {
    case 'timeHour': return s.hour;
    case 'timeMinute': return s.min;
    case 'timeSecond': return s.sec;
    case 'dateMonth': return s.month;
    case 'dateDay': return s.day;
    case 'dateWeek': return s.week;
    case 'dateLunarMonth': return 11;
    case 'dateLunarDay': return 10;
    case 'miscIsPM': return s.hour >= 12 ? 1 : 0;
    case 'systemStatusBattery': return s.battery;
    case 'systemStatusCharge': return s.charge;
    case 'healthHeartRate': return s.heartRate;
    case 'healthStepCount': return s.steps;
    case 'healthStepProgress': return Math.min(100, Math.round((s.steps / 8000) * 100));
    case 'healthCalorieValue': return s.calorie;
    case 'healthCalorieProgress': return Math.min(100, Math.round((s.calorie / 500) * 100));
    case 'healthPressureIndex': return s.pressure;
    case 'healthSleepDuration': return s.sleep;
    case 'healthSleepTargetProgress': return Math.min(100, Math.round((s.sleep / 480) * 100));
    case 'weatherCurrentWeather': return s.weather;
    case 'weatherCurrentTempature_temp': return s.temp;
    case 'weatherTodayTemperatureMin_temp': return s.temp - 5;
    case 'weatherTodayTemperatureMax_temp': return s.temp + 4;
    default: return 0;
  }
}

function updateSim(key, val) {
  state.sim[key] = parseInt(val, 10) || 0;
  syncSimUI();
}

function syncSimNow() {
  const now = new Date();
  state.sim.hour = now.getHours();
  state.sim.min = now.getMinutes();
  state.sim.sec = now.getSeconds();
  state.sim.month = now.getMonth() + 1;
  state.sim.day = now.getDate();
  state.sim.week = now.getDay();
  syncSimUI();
}

function syncSimUI() {
  const map = [
    ['simHour', 'simHourVal', state.sim.hour, true],
    ['simMin', 'simMinVal', state.sim.min, true],
    ['simSec', 'simSecVal', state.sim.sec, true],
    ['simBat', 'simBatVal', state.sim.battery, false],
    ['simHr', 'simHrVal', state.sim.heartRate, false],
    ['simStep', 'simStepVal', state.sim.steps, false],
    ['simPress', 'simPressVal', state.sim.pressure, false],
  ];
  for (const [inpId, valId, v, pad] of map) {
    const inp = document.getElementById(inpId);
    const sp = document.getElementById(valId);
    if (inp) inp.value = v;
    if (sp) sp.textContent = pad ? String(v).padStart(2, '0') : String(v);
  }
  renderMobileSimPanel();
}

function renderMobileSimPanel() {
  const box = document.getElementById('mobileSimGrid');
  if (!box) return;
  const items = [
    ['小时', 'hour', 0, 23, 1],
    ['分钟', 'min', 0, 59, 1],
    ['秒钟', 'sec', 0, 59, 1],
    ['电量 %', 'battery', 0, 100, 1],
    ['心率', 'heartRate', 45, 180, 1],
    ['步数', 'steps', 0, 20000, 100],
    ['压力', 'pressure', 0, 100, 1],
    ['温度 °C', 'temp', -10, 42, 1],
  ];
  box.innerHTML = items.map(([lbl, key, min, max, step]) => `
    <div class="mobile-sim-card">
      <label><span>${lbl}</span><b>${state.sim[key]}</b></label>
      <input type="range" min="${min}" max="${max}" step="${step}" value="${state.sim[key]}"
             oninput="updateSim('${key}', this.value)">
    </div>
  `).join('');
}

/* ==================== 画布实时渲染引擎 ==================== */

function drawLayer(layer, offsetX, offsetY, nowMs, drawSelection = true) {
  if (!layer.visible) return;
  const x = offsetX + (layer.x || 0);
  const y = offsetY + (layer.y || 0);

  if (layer.kind === 'Image') {
    const img = getImageObj(layer.image);
    if (img && img.complete && img.naturalWidth) {
      ctx.drawImage(img, x, y);
    }
  } else if (layer.kind === 'Sprite') {
    const imgs = layer.images || [];
    if (imgs.length) {
      const fps = Math.max(1, layer.fps || 10);
      const frameIdx = state.animPlaying
        ? Math.floor(((nowMs - state.animStartTime) / 1000) * fps) % imgs.length
        : 0;
      const img = getImageObj(imgs[frameIdx]);
      if (img && img.complete && img.naturalWidth) {
        ctx.drawImage(img, x, y);
      }
    }
  } else if (layer.kind === 'ImageNumber') {
    const imgs = layer.images || [];
    if (imgs.length) {
      const val = Math.abs(Math.round(getSimulatedValue(layer.data_source)));
      let str = String(val);
      const digits = layer.digits || 2;
      if (layer.leading_zero) str = str.padStart(digits, '0');
      const spacing = layer.spacing || 0;
      const charW = layer.w || 20;
      const totalW = str.length * charW + Math.max(0, str.length - 1) * spacing;
      let startX = x;
      if (layer.align === 'center') startX = x - Math.round(totalW / 2);
      else if (layer.align === 'right') startX = x - totalW;

      let cx = startX;
      for (const ch of str) {
        const d = parseInt(ch, 10);
        const rel = imgs[d] || imgs[0];
        const img = getImageObj(rel);
        if (img && img.complete && img.naturalWidth) {
          ctx.drawImage(img, cx, y);
          cx += img.naturalWidth + spacing;
        } else {
          cx += charW + spacing;
        }
      }
      if (layer.unit_image) {
        const uimg = getImageObj(layer.unit_image);
        if (uimg && uimg.complete && uimg.naturalWidth) {
          ctx.drawImage(uimg, cx, y);
        }
      }
    }
  } else if (layer.kind === 'ImageValues') {
    const imgs = layer.images || [];
    if (imgs.length) {
      const val = getSimulatedValue(layer.data_source);
      let idx = 0;
      const ths = layer.value_thresholds || [];
      if (ths.length) {
        idx = imgs.length - 1;
        for (let i = 0; i < ths.length; i++) {
          if (val <= ths[i]) { idx = i; break; }
        }
      } else {
        idx = Math.max(0, Math.min(imgs.length - 1, Math.round(val)));
      }
      const img = getImageObj(imgs[Math.min(idx, imgs.length - 1)]);
      if (img && img.complete && img.naturalWidth) {
        ctx.drawImage(img, x, y);
      }
    }
  } else if (layer.kind === 'Pointer') {
    const img = getImageObj(layer.image);
    if (img && img.complete && img.naturalWidth) {
      const val = getSimulatedValue(layer.data_source);
      const vmin = layer.value_min ?? 0;
      const vmax = (layer.value_max ?? 60) || 60;
      const ratio = (val - vmin) / (vmax - vmin);
      const a0 = (layer.start_angle ?? 0) / 10;
      const a1 = (layer.end_angle ?? 3600) / 10;
      const deg = a0 + ratio * (a1 - a0);
      const px = layer.pivot_x ?? img.naturalWidth / 2;
      const py = layer.pivot_y ?? img.naturalHeight / 2;
      ctx.save();
      ctx.translate(x + px, y + py);
      ctx.rotate((deg * Math.PI) / 180);
      ctx.drawImage(img, -px, -py);
      ctx.restore();
    }
  } else if (layer.kind === 'ArcProgressBar' || layer.kind === 'LineProgressBar') {
    const img = getImageObj(layer.image);
    if (img && img.complete && img.naturalWidth) {
      ctx.drawImage(img, x, y);
    } else {
      ctx.save();
      ctx.strokeStyle = '#3b82f6';
      ctx.lineWidth = layer.line_width || 8;
      ctx.beginPath();
      ctx.arc(x + (layer.pivot_x || 40), y + (layer.pivot_y || 40), layer.radius || 32, -Math.PI / 2, Math.PI * 0.8);
      ctx.stroke();
      ctx.restore();
    }
  } else if (layer.kind === 'Widget') {
    for (const ch of layer.children || []) {
      drawLayer(ch, x, y, nowMs, drawSelection);
    }
  }

  // 选中框高亮
  if (drawSelection && state.showBoxes && layer.id === state.selectedLayerId) {
    const bw = Math.max(16, layer.w || 40);
    const bh = Math.max(16, layer.h || 40);
    ctx.save();
    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 4]);
    ctx.strokeRect(x - 1, y - 1, bw + 2, bh + 2);
    ctx.setLineDash([]);
    // 坐标标签
    const tag = `${layer.x}, ${layer.y}`;
    ctx.font = '12px monospace';
    const tw = ctx.measureText(tag).width + 10;
    const ty = y > 22 ? y - 20 : y + bh + 4;
    ctx.fillStyle = 'rgba(14,165,233,0.92)';
    ctx.fillRect(x, ty, tw, 18);
    ctx.fillStyle = '#fff';
    ctx.fillText(tag, x + 5, ty + 13);
    ctx.restore();
  }
}

function renderCanvasFrame(nowMs, forPreview = false) {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#000000';
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  const th = getActiveTheme();
  if (th) {
    for (const l of th.layers) {
      drawLayer(l, 0, 0, nowMs, !forPreview);
    }
  }

  // 辅助网格
  if (!forPreview && state.showGrid) {
    ctx.save();
    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1;
    for (let gx = 36; gx < canvas.width; gx += 36) {
      ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, canvas.height); ctx.stroke();
    }
    for (let gy = 36; gy < canvas.height; gy += 36) {
      ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(canvas.width, gy); ctx.stroke();
    }
    ctx.strokeStyle = 'rgba(59,130,246,0.35)';
    ctx.beginPath(); ctx.moveTo(canvas.width / 2, 0); ctx.lineTo(canvas.width / 2, canvas.height); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(0, canvas.height / 2); ctx.lineTo(canvas.width, canvas.height / 2); ctx.stroke();
    ctx.restore();
  }
}

function animationLoop(nowMs) {
  renderCanvasFrame(nowMs, false);
  requestAnimationFrame(animationLoop);
}

/* ==================== 画布缩放与指针拖拽（桌面+触控） ==================== */

function applyZoom() {
  const bezel = document.getElementById('watchBezel');
  bezel.style.transform = `scale(${state.zoom})`;
  document.getElementById('zoomLabel').textContent = Math.round(state.zoom * 100) + '%';
}

function adjustZoom(delta) {
  state.zoom = Math.max(0.35, Math.min(2.0, +(state.zoom + delta).toFixed(2)));
  applyZoom();
}

function fitCanvas() {
  const vp = document.getElementById('canvasViewport');
  const availW = vp.clientWidth - 48;
  const availH = vp.clientHeight - 48;
  const bw = (canvas.width || 432) + 24;
  const bh = (canvas.height || 514) + 24;
  const scale = Math.min(availW / bw, availH / bh, 1.15);
  state.zoom = Math.max(0.35, +scale.toFixed(2));
  applyZoom();
}

function toggleBoxes() {
  state.showBoxes = !state.showBoxes;
  document.getElementById('btnToggleBoxes').classList.toggle('active', state.showBoxes);
}
function toggleGrid() {
  state.showGrid = !state.showGrid;
  document.getElementById('btnToggleGrid').classList.toggle('active', state.showGrid);
}
function toggleAnim() {
  state.animPlaying = !state.animPlaying;
  const btn = document.getElementById('btnToggleAnim');
  btn.classList.toggle('active', state.animPlaying);
  btn.textContent = state.animPlaying ? '▶ 动画' : '⏸ 暂停';
}

function getCanvasCoords(ev) {
  const rect = canvas.getBoundingClientRect();
  const cx = (ev.clientX - rect.left) * (canvas.width / rect.width);
  const cy = (ev.clientY - rect.top) * (canvas.height / rect.height);
  return { cx, cy };
}

function hitTestLayer(cx, cy) {
  const th = getActiveTheme();
  if (!th) return null;
  // 从最顶层倒序命中，优先避开全屏底图（若还有其他可点图层）
  let fallbackFullBg = null;
  for (let i = th.layers.length - 1; i >= 0; i--) {
    const l = th.layers[i];
    if (!l.visible) continue;
    const bw = Math.max(24, l.w || 40);
    const bh = Math.max(24, l.h || 40);
    if (cx >= l.x && cx <= l.x + bw && cy >= l.y && cy <= l.y + bh) {
      if (bw >= canvas.width - 10 && bh >= canvas.height - 10) {
        if (!fallbackFullBg) fallbackFullBg = l;
        continue;
      }
      return l;
    }
  }
  return fallbackFullBg;
}

canvas.addEventListener('pointerdown', (ev) => {
  if (!state.project) return;
  canvas.setPointerCapture(ev.pointerId);
  const { cx, cy } = getCanvasCoords(ev);
  // 若当前已选中某图层且点击在其范围内，优先拖动它；否则重新命中
  let target = findLayerById(state.selectedLayerId).layer;
  if (target) {
    const parent = findLayerById(state.selectedLayerId).parent;
    const ox = (parent ? parent.x : 0) + target.x;
    const oy = (parent ? parent.y : 0) + target.y;
    const bw = Math.max(24, target.w || 40);
    const bh = Math.max(24, target.h || 40);
    const insideCur = cx >= ox && cx <= ox + bw && cy >= oy && cy <= oy + bh;
    if (!insideCur) {
      target = hitTestLayer(cx, cy);
      selectLayer(target ? target.id : null);
    }
  } else {
    target = hitTestLayer(cx, cy);
    selectLayer(target ? target.id : null);
  }
  if (target) {
    state.drag = { active: true, layer: target, startX: cx, startY: cy, origX: target.x, origY: target.y };
  }
});

canvas.addEventListener('pointermove', (ev) => {
  if (!state.drag.active || !state.drag.layer) return;
  const { cx, cy } = getCanvasCoords(ev);
  state.drag.layer.x = Math.round(state.drag.origX + (cx - state.drag.startX));
  state.drag.layer.y = Math.round(state.drag.origY + (cy - state.drag.startY));
});

canvas.addEventListener('pointerup', () => {
  if (state.drag.active) {
    state.drag.active = false;
    renderInspector();
    renderLayers();
  }
});

// 桌面滚轮缩放
document.getElementById('canvasViewport').addEventListener('wheel', (ev) => {
  if (ev.ctrlKey || ev.metaKey) {
    ev.preventDefault();
    adjustZoom(ev.deltaY < 0 ? 0.1 : -0.1);
  }
}, { passive: false });

// 键盘微调与快捷键
window.addEventListener('keydown', (ev) => {
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 's') {
    ev.preventDefault();
    saveProject(true);
    return;
  }
  const { layer } = findLayerById(state.selectedLayerId);
  if (!layer) return;
  const step = ev.shiftKey ? 10 : 1;
  if (ev.key === 'ArrowLeft') { ev.preventDefault(); layer.x -= step; renderInspector(); }
  else if (ev.key === 'ArrowRight') { ev.preventDefault(); layer.x += step; renderInspector(); }
  else if (ev.key === 'ArrowUp') { ev.preventDefault(); layer.y -= step; renderInspector(); }
  else if (ev.key === 'ArrowDown') { ev.preventDefault(); layer.y += step; renderInspector(); }
  else if (ev.key === 'Delete') {
    if (state.selectedParentId) deleteChildLayer(state.selectedParentId, layer.id);
    else deleteLayer(layer.id);
  }
});

/* ==================== 保存与编译导出 ==================== */

function captureCanvasDataUrl() {
  renderCanvasFrame(performance.now(), true);
  const url = canvas.toDataURL('image/png');
  renderCanvasFrame(performance.now(), false);
  return url;
}

async function captureCurrentPreview() {
  await saveProject(true);
}

async function saveProject(withToast = true) {
  if (!state.projectId || !state.project) {
    if (withToast) showToast('请先打开或新建一个工程', 'err');
    return false;
  }
  const th = getActiveTheme();
  const payload = { project: state.project };
  if (th && !th.is_aod) {
    payload.preview_png_b64 = captureCanvasDataUrl();
    payload.preview_theme_idx = state.activeThemeIdx;
  }
  try {
    const res = await fetch(`/watchface/project/${encodeURIComponent(state.projectId)}/save`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '保存失败');
    if (withToast) showToast('工程与预览图已保存');
    return true;
  } catch (e) {
    showToast(e.message, 'err');
    return false;
  }
}

async function exportProject() {
  if (!state.projectId || !state.project) {
    showToast('请先打开或新建一个工程', 'err');
    return;
  }
  const btn = document.getElementById('btnExport');
  btn.disabled = true;
  btn.textContent = '⏳ 编译中...';
  try {
    const previews = {};
    const th = getActiveTheme();
    if (th && !th.is_aod) {
      previews[String(state.activeThemeIdx)] = captureCanvasDataUrl();
    }
    const res = await fetch(`/watchface/project/${encodeURIComponent(state.projectId)}/export`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ project: state.project, previews }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '编译失败');

    document.getElementById('exportModalBody').innerHTML = `
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="prop-section">
          <div class="prop-section-title">Rust 编译统计</div>
          <div>表盘名称：<b>${escapeHtml(state.project.name)}</b></div>
          <div>resource.bin 体积：<b>${formatBytes(data.bin_size)}</b> · 耗时：<b>${data.elapsed_ms} ms</b></div>
          <div>完整表盘包 (.zip) 体积：<b>${formatBytes(data.zip_size)}</b></div>
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;">
          <a class="btn btn-accent" style="flex:1;" href="${data.bin_url}?as=${encodeURIComponent(data.bin_filename)}">⬇️ 下载 resource.bin</a>
          <a class="btn btn-primary" style="flex:1;" href="${data.zip_url}?as=${encodeURIComponent(data.zip_filename)}">📦 下载完整 ZIP 包</a>
        </div>
        <div class="muted">提示：可直接将 resource.bin 通过 AstroBox 或小米表盘自定义工具安装到设备。</div>
      </div>
    `;
    document.getElementById('exportModal').classList.remove('hidden');
    showToast(`编译成功 (${data.elapsed_ms}ms)`);
  } catch (e) {
    showToast(e.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = '⚡ 导出 BIN';
  }
}

/* ==================== 移动端面板切换 ==================== */

function switchMobilePane(pane) {
  state.mobilePane = pane;
  document.querySelectorAll('.mnav-btn').forEach(b => b.classList.toggle('active', b.dataset.mpane === pane));
  const pLeft = document.getElementById('panelLeft');
  const pRight = document.getElementById('panelRight');
  const pSim = document.getElementById('panelSimMobile');
  const stage = document.getElementById('stageArea');

  pLeft.classList.remove('mobile-open');
  pRight.classList.remove('mobile-open');
  pSim.classList.remove('mobile-open');

  if (pane === 'canvas') {
    stage.classList.remove('mobile-shrunk');
  } else {
    stage.classList.add('mobile-shrunk');
    if (pane === 'layers') {
      switchLeftTab('layers');
      pLeft.classList.add('mobile-open');
    } else if (pane === 'assets') {
      switchLeftTab('assets');
      pLeft.classList.add('mobile-open');
    } else if (pane === 'props') {
      pRight.classList.add('mobile-open');
    } else if (pane === 'sim') {
      pSim.classList.add('mobile-open');
    }
  }
  setTimeout(fitCanvas, 50);
}

/* ==================== 启动 ==================== */

window.addEventListener('resize', () => {
  if (state.project) fitCanvas();
});

syncSimNow();
loadStatus();
requestAnimationFrame(animationLoop);
