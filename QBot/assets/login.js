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

async function login() {
    const keyInput = document.getElementById("authKeyInput").value.trim();
    const errEl = document.getElementById("loginError");
    errEl.textContent = "";
    if (!keyInput) {
        errEl.textContent = "请输入密码！";
        return;
    }

    const btn = document.getElementById("loginBtn");
    btn.innerText = "加密登录中...";
    btn.disabled = true;

    try {
        const hsRes = await fetch("/bot/api/crypto/handshake", { credentials: "include" });
        const hs = await hsRes.json();
        if (!hsRes.ok || hs.status !== "success") {
            throw new Error("加密握手失败");
        }

        const envelope = QBotCrypto.encryptJson({ key: keyInput }, hs.salt);
        envelope.hid = hs.hid;

        const res = await fetch("/bot/api/login", {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json", "X-Encrypted": "1" },
            body: JSON.stringify(envelope)
        });
        const rawData = await res.json();
        const data = rawData && rawData.enc === 1 ? QBotCrypto.decryptJson(rawData, hs.salt) : rawData;

        if (res.ok && data.status === "success") {
            if (data.enc_key) {
                sessionStorage.setItem("qbot_enc_key", data.enc_key);
            }
            window.location.href = "/bot/assets/chat.html";
            return;
        }
        errEl.textContent = data.message || "登录失败";
    } catch (err) {
        errEl.textContent = "登录请求失败，请稍后重试";
    } finally {
        btn.innerText = "登录控制台";
        btn.disabled = false;
    }
}

async function tryAutoEnter() {
    try {
        const res = await fetch("/bot/api/crypto/session", { credentials: "include" });
        if (res.ok) {
            const data = await res.json();
            if (data.status === "success" && data.enc_key) {
                sessionStorage.setItem("qbot_enc_key", data.enc_key);
                window.location.href = "/bot/assets/chat.html";
            }
        }
    } catch (err) {
        // 保持登录页
    }
}

window.addEventListener("DOMContentLoaded", tryAutoEnter);
