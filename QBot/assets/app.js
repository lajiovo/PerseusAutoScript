let AUTH_KEY = "";
let ENC_KEY = sessionStorage.getItem("qbot_enc_key") || "";
let currentTarget = null;
let pollTimer = null;
let allUsers = [];
let allGroups = [];
let listFilter = "all";
let aiContextCache = null;

// 轻量级纯 JS SHA-256 + HMAC-SHA256 + CTR 流加密（兼容非 HTTPS 的局域网 HTTP 环境）
const QBotCrypto = (() => {
    const K = new Uint32Array([
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
    ]);
    const rotr = (x, n) => (x >>> n) | (x << (32 - n));
    function sha256Bytes(bytes) {
        const l = bytes.length;
        const bitLen = l * 8;
        const padLen = ((l + 9 + 63) >> 6) << 6;
        const buf = new Uint8Array(padLen);
        buf.set(bytes);
        buf[l] = 0x80;
        const dv = new DataView(buf.buffer);
        dv.setUint32(padLen - 8, Math.floor(bitLen / 0x100000000), false);
        dv.setUint32(padLen - 4, bitLen >>> 0, false);

        const H = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
        const W = new Uint32Array(64);
        for (let off = 0; off < padLen; off += 64) {
            for (let i = 0; i < 16; i++) W[i] = dv.getUint32(off + i * 4, false);
            for (let i = 16; i < 64; i++) {
                const s0 = rotr(W[i - 15], 7) ^ rotr(W[i - 15], 18) ^ (W[i - 15] >>> 3);
                const s1 = rotr(W[i - 2], 17) ^ rotr(W[i - 2], 19) ^ (W[i - 2] >>> 10);
                W[i] = (W[i - 16] + s0 + W[i - 7] + s1) >>> 0;
            }
            let [a, b, c, d, e, f, g, h] = H;
            for (let i = 0; i < 64; i++) {
                const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
                const ch = (e & f) ^ (~e & g);
                const temp1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
                const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
                const maj = (a & b) ^ (a & c) ^ (b & c);
                const temp2 = (S0 + maj) >>> 0;
                h = g; g = f; f = e; e = (d + temp1) >>> 0;
                d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
            }
            H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
            H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0; H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
        }
        const out = new Uint8Array(32);
        const odv = new DataView(out.buffer);
        for (let i = 0; i < 8; i++) odv.setUint32(i * 4, H[i], false);
        return out;
    }
    const enc = new TextEncoder();
    const dec = new TextDecoder();
    const toHex = (u8) => Array.from(u8, b => b.toString(16).padStart(2, "0")).join("");
    const fromHex = (hex) => {
        const out = new Uint8Array(hex.length / 2);
        for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.substr(i * 2, 2), 16);
        return out;
    };
    const toB64 = (u8) => {
        let s = "";
        for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode(...u8.subarray(i, i + 0x8000));
        return btoa(s);
    };
    const fromB64 = (b64) => {
        const bin = atob(b64);
        const out = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
        return out;
    };
    function hmacSha256(keyBytes, msgBytes) {
        const block = new Uint8Array(64);
        block.set(keyBytes.length > 64 ? sha256Bytes(keyBytes) : keyBytes);
        const ipad = new Uint8Array(64), opad = new Uint8Array(64);
        for (let i = 0; i < 64; i++) { ipad[i] = block[i] ^ 0x36; opad[i] = block[i] ^ 0x5c; }
        const inner = new Uint8Array(64 + msgBytes.length);
        inner.set(ipad); inner.set(msgBytes, 64);
        const ih = sha256Bytes(inner);
        const outer = new Uint8Array(64 + 32);
        outer.set(opad); outer.set(ih, 64);
        return toHex(sha256Bytes(outer));
    }
    function keystream(keyBytes, ivBytes, len) {
        const out = new Uint8Array(len);
        const input = new Uint8Array(keyBytes.length + ivBytes.length + 4);
        input.set(keyBytes, 0);
        input.set(ivBytes, keyBytes.length);
        const dv = new DataView(input.buffer);
        let offset = 0, counter = 0;
        while (offset < len) {
            dv.setUint32(keyBytes.length + ivBytes.length, counter++, false);
            const block = sha256Bytes(input);
            const take = Math.min(32, len - offset);
            out.set(block.subarray(0, take), offset);
            offset += take;
        }
        return out;
    }
    function randBytes(n) {
        const u8 = new Uint8Array(n);
        if (window.crypto && window.crypto.getRandomValues) window.crypto.getRandomValues(u8);
        else for (let i = 0; i < n; i++) u8[i] = Math.floor(Math.random() * 256);
        return u8;
    }
    function encryptJson(obj, keyStr) {
        const keyBytes = sha256Bytes(enc.encode(String(keyStr)));
        const ivBytes = randBytes(16);
        const plain = enc.encode(JSON.stringify(obj));
        const stream = keystream(keyBytes, ivBytes, plain.length);
        const ct = new Uint8Array(plain.length);
        for (let i = 0; i < plain.length; i++) ct[i] = plain[i] ^ stream[i];
        const ivHex = toHex(ivBytes);
        const ctB64 = toB64(ct);
        const mac = hmacSha256(keyBytes, enc.encode(ivHex + ":" + ctB64));
        return { enc: 1, iv: ivHex, ct: ctB64, mac };
    }
    function decryptJson(env, keyStr) {
        if (!env || env.enc !== 1) return env;
        const keyBytes = sha256Bytes(enc.encode(String(keyStr)));
        const expected = hmacSha256(keyBytes, enc.encode(env.iv + ":" + env.ct));
        if (expected !== env.mac) throw new Error("MAC 校验失败");
        const ivBytes = fromHex(env.iv);
        const ct = fromB64(env.ct);
        const stream = keystream(keyBytes, ivBytes, ct.length);
        const plain = new Uint8Array(ct.length);
        for (let i = 0; i < ct.length; i++) plain[i] = ct[i] ^ stream[i];
        return JSON.parse(dec.decode(plain));
    }
    return { encryptJson, decryptJson };
})();

function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.classList.remove("show"), 2600);
}

function updateEncBadge() {
    const badge = document.getElementById("encBadge");
    if (!badge) return;
    if (ENC_KEY) {
        badge.textContent = "🔒 加密通讯中";
        badge.classList.remove("plain");
    } else {
        badge.textContent = "🔓 Cookie 会话";
        badge.classList.add("plain");
    }
}

// 简易安全 Markdown 解析引擎
function parseMarkdown(text) {
    if (!text) return "";
    let html = escapeHtml(text);

    // 代码块 ```...```
    html = html.replace(/```(?:\w+)?\n?([\s\S]*?)```/g, (_, code) => `<pre><code>${code.trim()}</code></pre>`);
    // 标题
    html = html.replace(/^### (.*$)/gim, "<h3>$1</h3>");
    html = html.replace(/^## (.*$)/gim, "<h2>$1</h2>");
    html = html.replace(/^# (.*$)/gim, "<h1>$1</h1>");
    // 引用
    html = html.replace(/^&gt; (.*$)/gim, "<blockquote>$1</blockquote>");
    // 粗体 & 斜体
    html = html.replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");
    // 行内代码
    html = html.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    // 链接
    html = html.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    // 列表
    html = html.replace(/^\* (.*$)/gim, "<ul><li>$1</li></ul>");
    html = html.replace(/<\/ul>\n<ul>/g, "");
    // 换行
    html = html.replace(/\n/g, "<br>");
    return html;
}

async function ensureSessionEncKey() {
    if (ENC_KEY) return ENC_KEY;
    try {
        const res = await fetch("/bot/api/crypto/session", { credentials: "include" });
        if (res.ok) {
            const data = await res.json();
            if (data.status === "success" && data.enc_key) {
                ENC_KEY = data.enc_key;
                sessionStorage.setItem("qbot_enc_key", ENC_KEY);
                updateEncBadge();
            }
        }
    } catch (e) {
        // 忽略
    }
    return ENC_KEY;
}

// 统一 API 请求封装（支持 Cookie 会话与动态加密通讯）
async function apiFetch(url, options = {}) {
    options.headers = options.headers || {};
    options.credentials = "include";
    const method = (options.method || "GET").toUpperCase();
    let requestUrl = url;

    if (ENC_KEY) {
        options.headers["X-Encrypted"] = "1";
    }
    if (AUTH_KEY && !ENC_KEY) {
        options.headers["X-Api-Key"] = AUTH_KEY;
    }

    if (method === "POST") {
        options.headers["Content-Type"] = "application/json";
        let bodyObj = {};
        if (options.body) {
            try { bodyObj = JSON.parse(options.body); } catch (e) {}
        }
        if (AUTH_KEY) bodyObj.key = AUTH_KEY;
        if (ENC_KEY) {
            options.body = JSON.stringify(QBotCrypto.encryptJson(bodyObj, ENC_KEY));
        } else {
            options.body = JSON.stringify(bodyObj);
        }
    }

    try {
        const res = await fetch(requestUrl, options);
        if (res.status === 401) {
            clearAndExit("身份校验失败或会话已过期，请重新登录！");
            throw new Error("401 Unauthorized");
        }
        const raw = await res.json();
        if (raw && raw.enc === 1 && ENC_KEY) {
            return QBotCrypto.decryptJson(raw, ENC_KEY);
        }
        return raw;
    } catch (err) {
        console.error("API 异常:", err);
        throw err;
    }
}

// 兼容 index.html 内嵌登录框
async function login() {
    const keyInputEl = document.getElementById("authKeyInput");
    if (!keyInputEl) return;
    const keyInput = keyInputEl.value.trim();
    if (!keyInput) return alert("请输入密码！");

    const btn = document.getElementById("loginBtn");
    btn.innerText = "加密登录中...";
    btn.disabled = true;

    try {
        const hsRes = await fetch("/bot/api/crypto/handshake", { credentials: "include" });
        const hs = await hsRes.json();
        const envelope = QBotCrypto.encryptJson({ key: keyInput }, hs.salt);
        envelope.hid = hs.hid;

        const res = await fetch("/bot/api/login", {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json", "X-Encrypted": "1" },
            body: JSON.stringify(envelope)
        });
        const raw = await res.json();
        const data = raw && raw.enc === 1 ? QBotCrypto.decryptJson(raw, hs.salt) : raw;
        if (res.ok && data.status === "success") {
            AUTH_KEY = keyInput;
            if (data.enc_key) {
                ENC_KEY = data.enc_key;
                sessionStorage.setItem("qbot_enc_key", ENC_KEY);
            }
            keyInputEl.value = "";
            document.getElementById("loginCard").style.display = "none";
            document.getElementById("mainContainer").style.display = "flex";
            updateEncBadge();
            await fetchTargetLists();
            startPolling();
        } else {
            alert(data.message || "登录失败");
        }
    } catch (err) {
        alert("登录请求失败");
    } finally {
        btn.innerText = "登录控制台";
        btn.disabled = false;
    }
}

async function fetchTargetLists() {
    try {
        const [uRes, gRes] = await Promise.all([
            apiFetch("/bot/api/users"),
            apiFetch("/bot/api/groups")
        ]);
        allUsers = (uRes.data && Array.isArray(uRes.data)) ? uRes.data : [];
        allGroups = (gRes.data && Array.isArray(gRes.data)) ? gRes.data : [];
        renderChatList();
    } catch (err) {
        console.error("加载列表失败:", err);
    }
}

function setListFilter(filter, btnEl) {
    listFilter = filter;
    document.querySelectorAll(".filter-tab").forEach(el => el.classList.remove("active"));
    if (btnEl) btnEl.classList.add("active");
    renderChatList();
}

function filterChatList() {
    renderChatList();
}

function renderChatList() {
    const chatListEl = document.getElementById("chatList");
    if (!chatListEl) return;
    const kw = (document.getElementById("chatSearchInput")?.value || "").trim().toLowerCase();
    chatListEl.innerHTML = "";

    if (listFilter === "all" || listFilter === "c2c") {
        allUsers.forEach(user => {
            const uid = user.user_id || user.user_openid || user.id;
            const displayName = user.nickname || "用户 " + String(uid).slice(-6);
            if (kw && !displayName.toLowerCase().includes(kw) && !String(uid).toLowerCase().includes(kw)) return;
            createChatItem(uid, false, displayName, uid);
        });
    }
    if (listFilter === "all" || listFilter === "group") {
        allGroups.forEach(group => {
            const gid = group.group_id || group.group_openid || group.id;
            const tag = group.grouptag || group.tag || group.tag_num ? `[群${group.grouptag || group.tag || group.tag_num}] ` : "";
            const displayName = tag + (group.nickname || "群聊 " + String(gid).slice(-6));
            if (kw && !displayName.toLowerCase().includes(kw) && !String(gid).toLowerCase().includes(kw)) return;
            createChatItem(gid, true, displayName, gid);
        });
    }
}

function createChatItem(id, isGroup, name, subId) {
    const chatListEl = document.getElementById("chatList");
    const div = document.createElement("div");
    div.className = "chat-item";
    if (currentTarget && currentTarget.id === id && currentTarget.isGroup === isGroup) {
        div.classList.add("active");
    }
    const badgeText = isGroup ? "群聊" : "私聊";
    div.innerHTML = `
        <div class="info">
            <div class="title">${escapeHtml(name)}</div>
            <div class="sub">${escapeHtml(subId)}</div>
        </div>
        <span class="badge">${badgeText}</span>
    `;
    div.onclick = () => selectChat(id, isGroup, name, div);
    chatListEl.appendChild(div);
}

async function selectChat(id, isGroup, name, element) {
    document.querySelectorAll(".chat-item").forEach(el => el.classList.remove("active"));
    if (element) element.classList.add("active");

    currentTarget = { id, isGroup, nickname: name };
    updateHeaderDisplay();
    document.getElementById("mainContainer").classList.add("show-chat");
    const aiBtn = document.getElementById("aiPanelToggleBtn");
    if (aiBtn) aiBtn.style.display = "inline-block";

    await Promise.all([loadHistory(), loadAiContext()]);
}

function updateHeaderDisplay() {
    if (!currentTarget) return;
    const titleText = document.getElementById("chatTitle");
    titleText.innerHTML = `
        ${escapeHtml(currentTarget.nickname)}
        <button class="btn-edit-name" onclick="openRenameModal()">改名</button>
    `;
}

function backToList() {
    document.getElementById("mainContainer").classList.remove("show-chat");
}

async function refreshCurrentChat() {
    if (currentTarget) {
        await Promise.all([loadHistory(), loadAiContext()]);
    }
    await fetchTargetLists();
}

async function loadHistory() {
    if (!currentTarget) return;
    try {
        const res = await apiFetch(`/bot/api/history?target_id=${encodeURIComponent(currentTarget.id)}&is_group=${currentTarget.isGroup}`);
        if (res.status === "success") {
            renderMessages(res.data || []);
        }
    } catch (err) {
        console.error("加载历史消息失败:", err);
    }
}

function formatMsgTime(ts) {
    if (!ts) return "";
    const s = String(ts);
    return s.length >= 16 ? s.slice(5, 16).replace("T", " ") : s;
}

function renderMessages(messages) {
    const box = document.getElementById("messagesList");
    box.innerHTML = "";
    if (!messages || !messages.length) {
        box.innerHTML = `<div class="empty-state"><div class="empty-icon">🫧</div><div class="empty-title">暂无聊天记录</div><div class="empty-sub">可以在下方直接发送消息，或打开右上角「AI 上下文」配置角色</div></div>`;
        return;
    }
    messages.forEach(msg => appendSingleMessage(msg, false));
    box.scrollTop = box.scrollHeight;
}

function appendSingleMessage(msg, isPending = false) {
    const box = document.getElementById("messagesList");
    const emptyEl = box.querySelector(".empty-state");
    if (emptyEl) emptyEl.remove();

    const isBot = msg.role === "bot" || msg.role === "assistant" || msg.user_id === "BOT" || msg.user_id === "bot";
    const msgEl = document.createElement("div");
    msgEl.className = `msg ${isBot ? "bot" : "user"} ${isPending ? "pending" : ""}`;
    const sender = isBot ? "Perseus" : (msg.nickname || msg.user_id || "用户");
    const timeText = formatMsgTime(msg.timestamp);

    msgEl.innerHTML = `
        <div class="sender-info">
            <span>${escapeHtml(sender)}${isPending ? " (发送中...)" : ""}</span>
            ${timeText ? `<span class="msg-time">${escapeHtml(timeText)}</span>` : ""}
        </div>
        <div>${parseMarkdown(msg.content)}</div>
    `;
    box.appendChild(msgEl);
    box.scrollTop = box.scrollHeight;
}

async function sendMsg() {
    if (!currentTarget) return alert("请先选择聊天目标！");
    const input = document.getElementById("msgInput");
    const content = input.value.trim();
    if (!content) return;

    input.value = "";
    appendSingleMessage({ role: "assistant", content, user_id: "BOT", timestamp: new Date().toISOString() }, true);

    const url = currentTarget.isGroup ? "/bot/api/send_group" : "/bot/api/send_c2c";
    const payload = currentTarget.isGroup
        ? { group_openid: currentTarget.id, content }
        : { user_openid: currentTarget.id, content };

    try {
        const res = await apiFetch(url, { method: "POST", body: JSON.stringify(payload) });
        if (res.status === "success") {
            setTimeout(async () => {
                await loadHistory();
                await fetchTargetLists();
            }, 250);
        } else {
            alert(res.message || "发送失败");
        }
    } catch (err) {
        console.error("发送失败:", err);
        await loadHistory();
    }
}

// ==================== AI 上下文与提示词面板 ====================
function toggleAiDrawer(forceState) {
    const drawer = document.getElementById("aiDrawer");
    if (!drawer) return;
    if (typeof forceState === "boolean") {
        drawer.classList.toggle("open", forceState);
    } else {
        drawer.classList.toggle("open");
    }
    if (drawer.classList.contains("open") && currentTarget) {
        loadAiContext();
    }
}

function switchAiTab(tabName, btnEl) {
    document.querySelectorAll(".ai-tab").forEach(el => el.classList.remove("active"));
    document.querySelectorAll(".ai-tab-body").forEach(el => el.classList.remove("active"));
    if (btnEl) btnEl.classList.add("active");
    const targetBody = document.getElementById(tabName === "context" ? "aiTabContext" : "aiTabPrompt");
    if (targetBody) targetBody.classList.add("active");
}

async function loadAiContext() {
    if (!currentTarget) return;
    try {
        const res = await apiFetch(`/bot/api/ai/context?target_id=${encodeURIComponent(currentTarget.id)}&is_group=${currentTarget.isGroup}`);
        if (res.status === "success" && res.data) {
            aiContextCache = res.data;
            renderAiContext(res.data);
        }
    } catch (err) {
        console.error("加载 AI 上下文失败:", err);
    }
}

function renderAiContext(data) {
    const pill = document.getElementById("aiStatusPill");
    if (pill) {
        pill.style.display = "inline-block";
        if (data.active) {
            pill.classList.remove("off");
            pill.textContent = `🐟 ${data.persona.name} · ${data.mood} · 好感${data.affection} · ${data.resolved_model}`;
        } else {
            pill.classList.add("off");
            pill.textContent = `AI 未开启 · ${data.persona.name}`;
        }
    }

    const meta = document.getElementById("aiSessionMeta");
    if (meta) meta.textContent = `${data.session_key} · 上下文 ${data.ai_history.length}/${data.max_history}`;

    document.getElementById("aiActiveChk").checked = !!data.active;
    document.getElementById("aiSearchChk").checked = !!data.search_enabled;
    document.getElementById("aiStructChk").checked = !!data.structured_output;
    document.getElementById("aiAutoCompressChk").checked = !!data.auto_compress;
    document.getElementById("aiGreetChk").checked = !!data.greeting_enabled;

    const presetSel = document.getElementById("aiPresetSelect");
    presetSel.innerHTML = (data.presets || []).map(p =>
        `<option value="${escapeHtml(p.key)}">${escapeHtml(p.title)} (${escapeHtml(p.name)})</option>`
    ).join("");
    presetSel.value = data.persona.preset || "default";

    const modelSel = document.getElementById("aiModelSelect");
    const models = data.models || [];
    const modelOpts = [`<option value="default">默认 (${escapeHtml(data.resolved_model)})</option>`];
    models.forEach(m => {
        modelOpts.push(`<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`);
    });
    if (data.model && data.model !== "default" && !models.includes(data.model)) {
        modelOpts.push(`<option value="${escapeHtml(data.model)}">${escapeHtml(data.model)}</option>`);
    }
    modelSel.innerHTML = modelOpts.join("");
    modelSel.value = data.model || "default";

    const thinkSel = document.getElementById("aiThinkingSelect");
    thinkSel.innerHTML = (data.thinking_levels || []).map(t =>
        `<option value="${escapeHtml(t.key)}">${escapeHtml(t.label)} (${escapeHtml(t.key)})</option>`
    ).join("");
    thinkSel.value = data.thinking_level || "default";

    document.getElementById("aiRoleNameInput").value = data.persona.name || "";
    document.getElementById("aiUserCallInput").value = data.persona.user_call || "";
    document.getElementById("aiMoodInput").value = data.mood || "平静";
    document.getElementById("aiAffectionInput").value = data.affection ?? 50;
    document.getElementById("aiMaxHistoryInput").value = data.max_history || 200;
    document.getElementById("aiSceneInput").value = data.forced_scene || "";
    document.getElementById("aiCustomPersonaInput").value = data.persona.custom_persona || "";
    const curPresetObj = (data.presets || []).find(p => p.key === data.persona.preset);
    const bgEl = document.getElementById("aiPersonaBgInput");
    if (bgEl) {
        bgEl.value = data.persona.background || "";
        bgEl.placeholder = (curPresetObj && curPresetObj.background) ? curPresetObj.background : "描述你们如何认识、共同经历与相处默契...";
    }
    const refEl = document.getElementById("aiPersonaRefInput");
    if (refEl) {
        refEl.value = data.persona.reference || "";
        refEl.placeholder = (curPresetObj && curPresetObj.reference) ? curPresetObj.reference : "输入口癖、语气参考或示例台词...";
    }
    document.getElementById("aiSystemPromptPreview").value = data.system_prompt || "";

    document.getElementById("aiSummaryInput").value = data.history_summary || "";
    document.getElementById("aiMemoriesInput").value = (data.persona.memories || []).join("\n");

    const tu = data.total_usage || {};
    const lu = data.last_usage || {};
    document.getElementById("aiUsageCard").innerHTML =
        `<b>累计调用</b>：${tu.calls || 0} 次 | 总 Token：${tu.total_tokens || 0}<br>` +
        `<b>最近单次</b>：输入 ${lu.prompt_tokens || 0} / 输出 ${lu.candidates_tokens || 0} / 总计 ${lu.total_tokens || 0}`;

    const hist = data.ai_history || [];
    document.getElementById("aiHistoryCount").textContent = String(hist.length);
    const histListEl = document.getElementById("aiHistoryList");
    if (!hist.length) {
        histListEl.innerHTML = `<div style="color:#64748b;font-size:12px;padding:10px;">当前 AI 上下文为空</div>`;
        return;
    }
    histListEl.innerHTML = hist.map((item, idx) => {
        const role = item.role === "assistant" ? "assistant" : "user";
        const roleLabel = role === "assistant" ? `🤖 ${data.persona.name}` : `👤 ${item.sender || "用户"}`;
        const ts = formatMsgTime(item.timestamp);
        const imgBadge = (item.images && item.images.length) ? ` · 🖼️x${item.images.length}` : "";
        return `
            <div class="ai-hist-item ${role}">
                <div class="ai-hist-head">
                    <span>#${idx + 1} ${escapeHtml(roleLabel)}${imgBadge} · ${escapeHtml(ts)}</span>
                    <button class="btn-del-hist" onclick="deleteAiHistoryItem(${idx})">删除</button>
                </div>
                <div class="ai-hist-content">${escapeHtml(item.content || "")}</div>
            </div>
        `;
    }).join("");
    histListEl.scrollTop = histListEl.scrollHeight;
}

async function applyPresetDefault() {
    if (!currentTarget) return;
    const preset = document.getElementById("aiPresetSelect").value;
    const res = await apiFetch("/bot/api/ai/config", {
        method: "POST",
        body: JSON.stringify({
            target_id: currentTarget.id,
            is_group: currentTarget.isGroup,
            preset,
            apply_preset_defaults: true
        })
    });
    if (res.status === "success" && res.data) {
        renderAiContext(res.data);
        showToast("已套用预设人设");
    }
}

async function saveAiConfig() {
    if (!currentTarget) return;
    const payload = {
        target_id: currentTarget.id,
        is_group: currentTarget.isGroup,
        active: document.getElementById("aiActiveChk").checked,
        search_enabled: document.getElementById("aiSearchChk").checked,
        structured_output: document.getElementById("aiStructChk").checked,
        auto_compress: document.getElementById("aiAutoCompressChk").checked,
        greeting_enabled: document.getElementById("aiGreetChk").checked,
        preset: document.getElementById("aiPresetSelect").value,
        name: document.getElementById("aiRoleNameInput").value.trim(),
        user_call: document.getElementById("aiUserCallInput").value.trim(),
        mood: document.getElementById("aiMoodInput").value.trim(),
        affection: parseInt(document.getElementById("aiAffectionInput").value || "50", 10),
        max_history: parseInt(document.getElementById("aiMaxHistoryInput").value || "200", 10),
        model: document.getElementById("aiModelSelect").value,
        thinking_level: document.getElementById("aiThinkingSelect").value,
        forced_scene: document.getElementById("aiSceneInput").value.trim(),
        custom_persona: document.getElementById("aiCustomPersonaInput").value.trim(),
        background: (document.getElementById("aiPersonaBgInput")?.value || "").trim(),
        reference: (document.getElementById("aiPersonaRefInput")?.value || "").trim()
    };
    const res = await apiFetch("/bot/api/ai/config", { method: "POST", body: JSON.stringify(payload) });
    if (res.status === "success" && res.data) {
        renderAiContext(res.data);
        showToast("AI 人设与提示词已保存");
    } else {
        alert(res.message || "保存失败");
    }
}

async function saveAiContextMemory() {
    if (!currentTarget) return;
    const memories = document.getElementById("aiMemoriesInput").value
        .split("\n")
        .map(s => s.trim())
        .filter(Boolean);
    const payload = {
        target_id: currentTarget.id,
        is_group: currentTarget.isGroup,
        history_summary: document.getElementById("aiSummaryInput").value.trim(),
        memories
    };
    const res = await apiFetch("/bot/api/ai/config", { method: "POST", body: JSON.stringify(payload) });
    if (res.status === "success" && res.data) {
        renderAiContext(res.data);
        showToast("摘要与长期记忆已保存");
    }
}

async function compressAiContext() {
    if (!currentTarget) return;
    showToast("正在调用模型压缩上下文...");
    const res = await apiFetch("/bot/api/ai/config", {
        method: "POST",
        body: JSON.stringify({
            target_id: currentTarget.id,
            is_group: currentTarget.isGroup,
            compress_now: true
        })
    });
    if (res.status === "success" && res.data) {
        renderAiContext(res.data);
        const cr = res.compress_result;
        if (cr && cr.ok) {
            showToast(`压缩完成：整理 ${cr.compressed_count} 条，新增记忆 ${cr.new_memories.length} 条`);
        } else {
            showToast((cr && cr.text) || "暂无可压缩的上下文");
        }
    }
}

async function deleteAiHistoryItem(idx) {
    if (!currentTarget) return;
    const res = await apiFetch("/bot/api/ai/config", {
        method: "POST",
        body: JSON.stringify({
            target_id: currentTarget.id,
            is_group: currentTarget.isGroup,
            delete_history_index: idx
        })
    });
    if (res.status === "success" && res.data) {
        renderAiContext(res.data);
        showToast("已删除该条上下文");
    }
}

async function clearAiHistory() {
    if (!currentTarget) return;
    if (!confirm("确定清空当前会话的 AI 上下文记录吗？（保留人设和长期记忆）")) return;
    const res = await apiFetch("/bot/api/ai/config", {
        method: "POST",
        body: JSON.stringify({
            target_id: currentTarget.id,
            is_group: currentTarget.isGroup,
            clear_ai_history: true
        })
    });
    if (res.status === "success" && res.data) {
        renderAiContext(res.data);
        showToast("AI 上下文已清空");
    }
}

// ==================== 改名与轮询 ====================
function openRenameModal() {
    if (!currentTarget) return;
    const modal = document.getElementById("renameModal");
    const input = document.getElementById("renameInput");
    input.value = currentTarget.nickname;
    modal.classList.add("active");
    input.focus();
}

function closeRenameModal() {
    document.getElementById("renameModal").classList.remove("active");
}

async function submitRename() {
    const newName = document.getElementById("renameInput").value.trim();
    if (!newName) return alert("昵称不能为空！");

    const url = currentTarget.isGroup ? "/bot/api/set_group_nickname" : "/bot/api/set_user_nickname";
    const payload = currentTarget.isGroup
        ? { group_id: currentTarget.id, nickname: newName }
        : { user_id: currentTarget.id, nickname: newName };

    try {
        const res = await apiFetch(url, { method: "POST", body: JSON.stringify(payload) });
        if (res.status === "success") {
            currentTarget.nickname = newName;
            updateHeaderDisplay();
            closeRenameModal();
            await fetchTargetLists();
            showToast("昵称已更新");
        } else {
            alert(res.message || "修改昵称失败");
        }
    } catch (err) {
        console.error("修改昵称失败:", err);
    }
}

function startPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(async () => {
        try {
            const res = await apiFetch("/bot/api/check_new?reset=true");
            if (res.data && res.data.has_new) {
                if (currentTarget) {
                    await loadHistory();
                    if (document.getElementById("aiDrawer")?.classList.contains("open")) {
                        await loadAiContext();
                    }
                }
                await fetchTargetLists();
            }
        } catch (err) {
            console.error("轮询错误:", err);
        }
    }, 1800);
}

async function clearAndExit(msg) {
    if (pollTimer) clearInterval(pollTimer);
    AUTH_KEY = "";
    ENC_KEY = "";
    sessionStorage.removeItem("qbot_enc_key");
    currentTarget = null;

    try {
        await fetch("/bot/api/logout", { method: "POST", credentials: "include" });
    } catch (e) {}

    const loginCard = document.getElementById("loginCard");
    if (loginCard) {
        document.getElementById("messagesList").innerHTML = "";
        document.getElementById("chatList").innerHTML = "";
        document.getElementById("mainContainer").classList.remove("show-chat");
        document.getElementById("mainContainer").style.display = "none";
        loginCard.style.display = "block";
        if (msg) alert(msg);
    } else {
        if (msg) alert(msg);
        window.location.href = "/bot/assets/login.html";
    }
}

function escapeHtml(str) {
    return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

window.addEventListener("DOMContentLoaded", async () => {
    await ensureSessionEncKey();
    updateEncBadge();
    const loginCard = document.getElementById("loginCard");
    if (!loginCard) {
        // chat.html 独立页面模式（由服务端 Cookie 鉴权）
        try {
            await fetchTargetLists();
            startPolling();
        } catch (e) {
            // 401 已由 apiFetch 自动跳转
        }
    } else {
        // index.html 模式：若已有有效 Cookie 会话则自动进入
        try {
            const res = await fetch("/bot/api/crypto/session", { credentials: "include" });
            if (res.ok) {
                const data = await res.json();
                if (data.status === "success" && data.enc_key) {
                    ENC_KEY = data.enc_key;
                    sessionStorage.setItem("qbot_enc_key", ENC_KEY);
                    loginCard.style.display = "none";
                    document.getElementById("mainContainer").style.display = "flex";
                    updateEncBadge();
                    await fetchTargetLists();
                    startPolling();
                }
            }
        } catch (e) {}
    }
});

window.onunload = function() {
    AUTH_KEY = "";
};
