/* 磁带机 Cassette Deck 卡座音乐播放器 · 交互逻辑 */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

const state = {
  tracks: [], filtered: [], shown: 0, formats: {}, total: 0,
  currentId: null, current: null, playing: false, power: true,
  shuffle: true, repeat: true, muted: false, volume: 1, balance: 0,
  bypass: false, quality: "lossless", forceTried: false, capTried: false, currentCap: 0,
  rg: false, rgDb: null, prepRg: null,
  selectedId: null, chain: {},
  search: "", fmt: "", losslessOnly: false, includeNonMusic: false, ffmpeg: false,
  scan: {}, roots: [], drives: [], jobTimer: null, statusTimer: null,
  pendingSeek: 0, drawerTab: "library",
  prepId: null, prepNative: false, switching: false, switchSeq: 0,
  // 走带机构状态：角度用积分器累加，改卷径时相位连续、不会跳帧
  mech: {
    p: 0, rL: 1, rR: 0.62, targetL: 1, targetR: 0.62,
    aL: 0, aR: 0, flow: 0,
    last: 0, demo: false, els: null,
  },
};

let actx = null, analyser = null, gainNode = null, panNode = null;
let freqData = null, timeData = null;
// 双音频元素：activeEl 正在播放，prepEl 预载下一首用于无缝交接
let elA = null, elB = null, activeEl = null, srcA = null, srcB = null;
const GAP_HANDOFF = 0.05;   // 提前 50ms 切入下一首，避免曲间可闻断点（浏览器极限，非 foobar 级）
// 浏览器可直接解码的格式（与 server 的 NATIVE_EXT 对应）：只有这些才预载，避免触发服务端转码
const NATIVE_EXT = new Set([".mp3", ".wav", ".wave", ".flac", ".m4a", ".m4b", ".aac",
  ".ogg", ".oga", ".opus", ".webm", ".mp4", ".mka", ".3gp", ".spx"]);
const COLS = 24, ROWS = 6;
let leds = [], barL = [], barR = [];

/* ------------------------------------------------------------ 工具 */
function fmtTime(s) {
  if (!isFinite(s) || s < 0) s = 0;
  const m = Math.floor(s / 60), sec = Math.floor(s % 60);
  return String(m).padStart(2, "0") + ":" + String(sec).padStart(2, "0");
}
function fmtSize(b) {
  if (!b) return "—";
  return b >= 1073741824 ? (b / 1073741824).toFixed(2) + " GB"
       : b >= 1048576 ? (b / 1048576).toFixed(1) + " MB"
       : (b / 1024).toFixed(0) + " KB";
}
function pad2(n) { return String(n).padStart(2, "0"); }
function toast(msg, ms = 2600) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), ms);
}
async function api(path, opts = {}) {
  const r = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, opts));
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}
function post(path, body) {
  return api(path, { method: "POST", body: JSON.stringify(body || {}) });
}
function audioEl() { return activeEl || document.getElementById("audio"); }
function prepEl() { return activeEl === elB ? elA : elB; }

/* ------------------------------------------------------------ 舞台缩放 */
function fitStage() {
  const open = $("#drawer").classList.contains("open");
  const h = open ? 760 : 380;
  const s = Math.min(1, (window.innerWidth - 36) / 1280, (window.innerHeight - 30) / h);
  document.querySelector(".stage").style.setProperty("--scale", Math.max(0.42, s).toFixed(3));
}

/* ------------------------------------------------------------ LED 点阵 */
function buildMeter() {
  const m = $("#ledMeter");
  m.innerHTML = "";
  leds = [];
  for (let c = 0; c < COLS; c++) {
    const col = document.createElement("div");
    col.className = "led-col";
    const row = [];
    for (let r = 0; r < ROWS; r++) {
      const d = document.createElement("div");
      d.className = "led l" + r;
      col.appendChild(d);
      row.push(d);
    }
    m.appendChild(col);
    leds.push(row);
  }
  const mk = (el, arr) => {
    el.innerHTML = "";
    for (let i = 0; i < ROWS; i++) {
      const d = document.createElement("div");
      d.className = "led l" + i;
      el.appendChild(d);
      arr.push(d);
    }
  };
  mk($("#barL"), barL); mk($("#barR"), barR);
  const sc = $("#volScale");
  sc.innerHTML = "";
  for (let i = 0; i <= 20; i++) {
    const t = document.createElement("i");
    t.style.transform = `translate(-50%, -50%) rotate(${-135 + i * 13.5}deg) translateY(-55px)`;
    sc.appendChild(t);
  }
}

/* ------------------------------------------------------------ 磁带机构 */
function buildReels() {
  // 按实物特写：米白半透明轮毂，外圈 16 个矩形发光窗，中央大空心 + 6 个卡齿。
  // 外面那圈黑色磁带卷由 .tape-spool 绘制，两者同角度旋转、直径各自独立。
  const windows = Array.from({ length: 16 }, (_, i) => `
    <g transform="rotate(${i * 22.5} 50 50)">
      <rect x="45.2" y="5.2" width="9.6" height="12" rx="2.4"
            fill="#fdf9ea" stroke="#b3a884" stroke-width="1"/>
      <rect x="46.2" y="6.2" width="7.6" height="4.2" rx="1.5" fill="#ffffff" opacity=".92"/>
    </g>`).join("");
  const teeth = [0, 60, 120, 180, 240, 300].map((a) => `
    <g transform="rotate(${a} 50 50)">
      <rect x="47.2" y="22.4" width="5.6" height="5.4" rx="1.1"
            fill="#bfb08a" stroke="#847a5c" stroke-width=".9"/>
    </g>`).join("");
  const svg = (id) => `
    <svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <radialGradient id="m${id}" cx="34%" cy="26%" r="82%">
          <stop offset="0%" stop-color="#f4ecd4"/><stop offset="45%" stop-color="#ddd0ac"/>
          <stop offset="82%" stop-color="#b3a684"/><stop offset="100%" stop-color="#8f8466"/>
        </radialGradient>
        <linearGradient id="h${id}" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="#fffdf2"/><stop offset="100%" stop-color="#e8dfc4"/>
        </linearGradient>
      </defs>
      <circle cx="50" cy="50" r="49" fill="url(#m${id})" stroke="#6f654c" stroke-width="1.6"/>
      <circle cx="50" cy="50" r="46" fill="none" stroke="#ffffff" stroke-opacity=".55" stroke-width="1"/>
      <circle cx="50" cy="50" r="34" fill="#c6b892" stroke="#8f8466" stroke-width="1.2"/>
      ${windows}
      <circle cx="50" cy="50" r="27.5" fill="url(#h${id})" stroke="#8e8468" stroke-width="2.2"/>
      <circle cx="50" cy="50" r="25" fill="none" stroke="#ffffff" stroke-opacity=".85" stroke-width="1"/>
      ${teeth}
      <circle cx="50" cy="50" r="16" fill="none" stroke="#a99e7c" stroke-width="1.1" opacity=".8"/>
      <circle cx="50" cy="50" r="9" fill="none" stroke="#b5aa88" stroke-width=".9" opacity=".55"/>
    </svg>`;
  $("#reelLeft").innerHTML = svg("L");
  $("#reelRight").innerHTML = svg("R");
  // 缓存机构 DOM，逐帧积分时不再重复查询
  // 主导轴/压带轮在机器内部，正面窗口看不到，只保留卷盘与带体
  state.mech.els = {
    reelL: $("#reelLeft"), reelR: $("#reelRight"),
    spoolL: $("#spoolLeft"), spoolR: $("#spoolRight"),
    tapeL: $("#spoolLeft .tape-spool"), tapeR: $("#spoolRight .tape-spool"),
    strip: $("#tapeStrip"), readout: $("#mechReadout"),
  };
}

/* 走带机构常数（归一化到「满卷半径 = 1」） */
const MECH = {
  R_MIN: 0.62,                    // 空卷时带卷半径 / 满卷半径；须 > 轮毂(26px/54px≈0.48) 才能始终露出黑带暗环
  W_FULL: 2 * Math.PI / 3.6,      // 满卷角速度 rad/s（一圈 3.6s）
  V_PX: 48,                       // 画面上磁带的恒定线速度 px/s
  PERIOD: 24,                     // 带体纹理周期 px
};

function updateReels(p) {
  const m = state.mech;
  m.p = clamp(p, 0, 1);
  // 磁带总长守恒：卷绕长度 ∝ (r² - r_hub²)，所以是 rL² + rR² 恒定，
  // 而不是 rL + rR 恒定。带速恒定 ⇒ 播放进度 g 正比于已转移的带长。
  const A = 1 - MECH.R_MIN * MECH.R_MIN;
  m.targetL = Math.sqrt(Math.max(MECH.R_MIN ** 2, 1 - A * m.p));
  m.targetR = Math.sqrt(Math.max(MECH.R_MIN ** 2, MECH.R_MIN ** 2 + A * m.p));
  const e = m.els;
  const tL = 3.6 * m.targetL, tR = 3.6 * m.targetR;   // T = 2πr / v ∝ r
  const txt = `CAPSTAN 4.76cm/s FIXED · SUPPLY Ø${Math.round(m.targetL * 100)}% T${tL.toFixed(2)}s` +
              ` · TAKE-UP Ø${Math.round(m.targetR * 100)}% T${tR.toFixed(2)}s`;
  if (e && e.readout) e.readout.textContent = txt;
  // 物理说明收进悬停提示，不再画成可见零件（真实卡带正面看不到走带机构）
  if (e && e.strip) e.strip.title = (state.current ? state.current.title + "\n" : "") +
    `左供带 Ø${Math.round(m.targetL * 100)}% / ${tL.toFixed(2)}s 每圈 · ` +
    `右收带 Ø${Math.round(m.targetR * 100)}% / ${tR.toFixed(2)}s 每圈 · 主导轴恒速 4.76cm/s\n` +
    "走带逻辑：主导轴+压带轮恒速牵引（4.76cm/s）→ 左供带轮被动放带、卷径变小越转越快 " +
    "→ 磁头 → 右收带轮经滑动离合收带、卷径变大越转越慢；两轮同向，rL²+rR² 恒定。";
}

/* 单一时钟：逐帧积分角度 θ = ∫(v/r)dt，改卷径时相位连续，不会像改 animationDuration 那样跳帧 */
function mechTick(now) {
  const m = state.mech, e = m.els;
  if (!e) return;
  if (!m.last) m.last = now;
  let dt = (now - m.last) / 1000;
  m.last = now;
  if (!(dt > 0)) dt = 0;
  if (dt > 0.12) dt = 0.12;                 // 切后台回来不要瞬间猛转
  // 卷径向目标缓动：拖进度条时带卷平滑收缩/膨胀，而不是瞬间跳变
  const ease = 1 - Math.exp(-dt / 0.18);
  m.rL += (m.targetL - m.rL) * ease;
  m.rR += (m.targetR - m.rR) * ease;
  if (e.spoolL) e.spoolL.style.transform = `scale(${m.rL.toFixed(4)})`;
  if (e.spoolR) e.spoolR.style.transform = `scale(${m.rR.toFixed(4)})`;
  const run = state.playing && state.power;
  if (run) {
    if (m.demo) { m.p = (m.p + dt / 240) % 1; updateReels(m.p); }
    m.aL   += MECH.W_FULL / m.rL * dt;     // 供带轮：r↓ ⇒ ω↑
    m.aR   += MECH.W_FULL / m.rR * dt;     // 收带轮：r↑ ⇒ ω↓
    m.flow += MECH.V_PX * dt;              // 带体：恒线速度，与播放进度无关
  }
  const deg = (rad) => ((rad * 180 / Math.PI) % 360).toFixed(2) + "deg";
  const dl = deg(m.aL), dr = deg(m.aR);
  if (e.reelL) e.reelL.style.transform = `rotate(${dl})`;
  if (e.reelR) e.reelR.style.transform = `rotate(${dr})`;
  if (e.tapeL) e.tapeL.style.transform = `rotate(${dl})`;
  if (e.tapeR) e.tapeR.style.transform = `rotate(${dr})`;
  const off = (m.flow % MECH.PERIOD).toFixed(1) + "px";
  if (e.strip) e.strip.style.backgroundPosition = `${off} 0, 0 0`;
}

/* ------------------------------------------------------------ 解码链路显示 */
function renderChain() {
  const el = $("#chainInfo");
  if (!el) return;
  const t = state.current;
  if (!t) { el.textContent = "未播放 · 等待选曲"; return; }
  const src = t.dsd ? `DSD${Math.round(t.rate / 2822400 * 64) || 64} / 1BIT`
    : `${t.ext} ${t.rate ? (t.rate / 1000).toFixed(1) + "kHz" : ""} ${t.bits ? t.bits + "bit" : ""}`;
  const dec = state.chain.converting ? "ffmpeg 转 FLAC 无损中…"
    : (state.chain.native ? "浏览器原生解码（零重编码）" : "ffmpeg → FLAC 无损缓存");
  const ctx = state.bypass ? "Hi-Res 直通（不经 Web Audio）"
    : (actx ? `Web Audio ${(actx.sampleRate / 1000).toFixed(1)}kHz` : "Web Audio 待建立");
  const gain = state.muted ? "静音" : (state.volume >= 0.999 ? "100% 数字域无衰减"
    : Math.round(state.volume * 100) + "% 数字衰减");
  const pan = Math.abs(state.balance) < 0.001 ? "居中 / 已旁路"
    : (state.balance > 0 ? "R" : "L") + Math.round(Math.abs(state.balance) * 100);
  const rg = !state.rg ? "关"
    : (typeof state.rgDb === "number" && isFinite(state.rgDb) && state.rgDb
        ? `${state.rgDb > 0 ? "+" : ""}${state.rgDb}dB（×${rgFactor().toFixed(2)}）`
        : "开 · 本曲无增益标签");
  el.textContent =
    `源　　: ${src}${t.lossless ? "  [LOSSLESS]" : ""}\n` +
    `解码　: ${dec}\n` +
    `链路　: ${ctx}\n` +
    `增益　: ${gain}\n` +
    `响度　: ReplayGain ${rg}\n` +
    `平衡　: ${pan}\n` +
    `文件　: ${t.path}`;
}

function paintMeter(levels, lv, rv) {
  for (let c = 0; c < COLS; c++) {
    const n = Math.round(clamp(levels[c] || 0, 0, 1) * ROWS);
    for (let r = 0; r < ROWS; r++) leds[c][r].classList.toggle("on", r < n);
  }
  for (let r = 0; r < ROWS; r++) {
    barL[r].classList.toggle("on", r < Math.round(lv * ROWS));
    barR[r].classList.toggle("on", r < Math.round(rv * ROWS));
  }
}

function meterLoop(now) {
  mechTick(now || performance.now());
  // 无缝检测挂到 60fps 时钟：timeupdate 约每 250ms 一次，会跳过 50ms 交接窗口
  if (state.playing && !state.switching) maybeGapless();
  const levels = new Array(COLS).fill(0);
  let lv = 0, rv = 0;
  if (state.power && state.playing && analyser && freqData) {
    analyser.getByteFrequencyData(freqData);
    for (let c = 0; c < COLS; c++) {
      const lo = Math.floor(Math.pow(c / COLS, 1.65) * 170) + 1;
      const hi = Math.max(lo + 1, Math.floor(Math.pow((c + 1) / COLS, 1.65) * 170) + 1);
      let mx = 0;
      for (let i = lo; i < hi && i < freqData.length; i++) mx = Math.max(mx, freqData[i]);
      levels[c] = Math.pow(mx / 255, 0.85) * 1.08;
    }
    analyser.getByteTimeDomainData(timeData);
    let sum = 0;
    for (let i = 0; i < timeData.length; i++) {
      const v = (timeData[i] - 128) / 128;
      sum += v * v;
    }
    const rms = Math.sqrt(sum / timeData.length);
    lv = clamp(rms * 3.1, 0, 1);
    rv = clamp(rms * 3.0, 0, 1);
  } else if (state.power && state.playing && state.bypass) {
    const t = performance.now() / 420;
    for (let c = 0; c < COLS; c++) levels[c] = 0.14 + 0.06 * Math.sin(t + c * 0.55);
    lv = rv = 0.12;
  }
  paintMeter(levels, lv, rv);
  requestAnimationFrame(meterLoop);
}

/* ------------------------------------------------------------ 音频图 */
// 每个 <audio> 只能创建一次 MediaElementSource；按元素惰性创建并缓存
function sourceFor(el) {
  if (!actx || !el) return null;
  if (el === elA) { if (!srcA) srcA = actx.createMediaElementSource(elA); return srcA; }
  if (el === elB) { if (!srcB) srcB = actx.createMediaElementSource(elB); return srcB; }
  return null;
}
// 只把活动元素的音源接到 analyser（静音/测量仅针对当前曲）
function routeActive() {
  if (!analyser) return;
  try { if (srcA) srcA.disconnect(analyser); } catch (e) {}
  try { if (srcB) srcB.disconnect(analyser); } catch (e) {}
  const s = activeEl === elB ? srcB : srcA;
  if (s) { try { s.connect(analyser); } catch (e) {} }
}
// 无缝交接瞬间两路都进图，制造极短重叠避免断点（先断开再连接，避免重复连接叠加音量）
function routeBoth() {
  if (!analyser) return;
  try { if (srcA) srcA.disconnect(analyser); } catch (e) {}
  try { if (srcB) srcB.disconnect(analyser); } catch (e) {}
  try { if (srcA) srcA.connect(analyser); } catch (e) {}
  try { if (srcB) srcB.connect(analyser); } catch (e) {}
}

function setupGraph() {
  if (state.bypass || actx) return;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return;
  const opts = { latencyHint: "playback" };
  const rate = state.current && state.current.rate;
  if (rate && rate >= 44100 && rate <= 192000) opts.sampleRate = rate;
  try { actx = new AC(opts); }
  catch (e) { try { actx = new AC(); } catch (e2) { return; } }
  try {
    analyser = actx.createAnalyser();
    analyser.fftSize = 512;
    analyser.smoothingTimeConstant = 0.78;
    gainNode = actx.createGain();
    gainNode.gain.value = (state.muted ? 0 : state.volume) * rgFactor();
    panNode = actx.createStereoPanner ? actx.createStereoPanner() : null;
    if (panNode) panNode.pan.value = state.balance;
    reconnectChain();
    if (activeEl) { sourceFor(activeEl); routeActive(); }
    if (elA) elA.volume = 1;
    if (elB) elB.volume = 1;
    freqData = new Uint8Array(analyser.frequencyBinCount);
    timeData = new Uint8Array(analyser.fftSize);
  } catch (e) {
    console.warn("Web Audio 初始化失败", e);
    analyser = null;
  }
}

function reconnectChain() {
  // 平衡居中时把 StereoPanner 完全旁路，避免任何不必要的增益/声像处理
  if (!analyser || !gainNode || !actx) return;
  try { analyser.disconnect(); } catch (e) {}
  try { if (panNode) panNode.disconnect(); } catch (e) {}
  try { gainNode.disconnect(); } catch (e) {}
  const usePan = panNode && Math.abs(state.balance) > 0.001;
  if (usePan) {
    panNode.pan.value = state.balance;
    analyser.connect(panNode);
    panNode.connect(gainNode);
  } else {
    analyser.connect(gainNode);
  }
  gainNode.connect(actx.destination);
}

function bindAudio(a) {
  a.addEventListener("loadedmetadata", () => {
    if (a !== activeEl) return;            // 预载元素不更新当前曲信息
    const d = a.duration;
    if (state.current && isFinite(d) && d > 0) {
      state.current.duration = d;
      if (!state.current.bitrate) state.current.bitrate = Math.round(state.current.size * 8 / d / 1000);
      post("/api/duration", { id: state.current.id, duration: d }).catch(() => {});
      renderCurrent();
      renderRows(false, true);
    }
    if (state.pendingSeek > 0) {
      try { a.currentTime = state.pendingSeek; } catch (e) {}
      state.pendingSeek = 0;
    }
  });
  a.addEventListener("timeupdate", () => {
    if (a !== activeEl) return;            // 仅活动元素驱动进度/电平/走带
    updateTime();
  });
  a.addEventListener("play", () => {
    if (a !== activeEl || state.switching) return;
    state.playing = true; syncPlayState();
  });
  a.addEventListener("pause", () => {
    if (a !== activeEl || state.switching) return;
    state.playing = false; syncPlayState();
  });
  a.addEventListener("ended", () => {
    if (a !== activeEl || state.switching) return;   // 无缝交接中或预载元素忽略
    nextTrack(true);
  });
  a.addEventListener("error", () => {
    if (a !== activeEl) return;            // 预载元素的解码错误不打扰用户
    if (!a.src || !a.error) return;
    if (a.error.code !== 4 || !state.current) {
      toast("无法播放：文件格式不受支持或文件损坏");
      return;
    }
    if (!state.forceTried) {
      state.forceTried = true;
      toast("浏览器无法直接解码，尝试无损转换…");
      playTrackById(state.current.id, true);
    } else if (!state.capTried) {
      state.capTried = true;
      toast("高采样率浏览器不支持，改以 96kHz 无损 FLAC 重试…");
      playTrackById(state.current.id, true, 96000);
    } else {
      toast("转换后仍无法播放：可能是特殊编码或文件损坏");
    }
  });
}

function rebuildAudio(keepSrc = true) {
  const old = activeEl || elA;
  const src = old ? old.src : "";
  const t = old ? old.currentTime : 0;
  const wasPlaying = old ? !old.paused : false;
  if (old) old.pause();
  if (actx) { try { actx.close(); } catch (e) {} }
  actx = analyser = gainNode = panNode = freqData = timeData = null;
  srcA = srcB = null;
  if (elA && elA.parentNode) elA.remove();
  if (elB && elB.parentNode) elB.remove();
  elA = document.createElement("audio"); elA.id = "audio"; elA.preload = "metadata";
  elB = document.createElement("audio"); elB.id = "audioB"; elB.preload = "metadata";
  document.body.appendChild(elA); document.body.appendChild(elB);
  bindAudio(elA); bindAudio(elB);
  activeEl = elA;
  state.prepId = null; state.prepNative = false; state.switching = false;
  if (!state.bypass) setupGraph();
  const v = state.bypass ? clamp((state.muted ? 0 : state.volume) * rgFactor(), 0, 1) : 1;
  elA.volume = v; elB.volume = v;
  if (keepSrc && src) {
    state.pendingSeek = t;
    elA.src = src;
    if (wasPlaying && state.power) elA.play().catch(() => {});
  }
}

function applyVolume() {
  const v = state.muted ? 0 : state.volume;
  const g = v * rgFactor();
  // element.volume 只接受 0~1；Web Audio 的 gainNode 可 >1（限幅交由输出，前端已 clamp 到 +6dB）
  const ev = clamp(g, 0, 1);
  if (bypassActive()) { if (elA) elA.volume = ev; if (elB) elB.volume = ev; }
  else if (gainNode) gainNode.gain.value = g;
  else { if (elA) elA.volume = ev; if (elB) elB.volume = ev; }
  $("#volKnob").style.transform = `rotate(${-135 + 270 * state.volume}deg)`;
  $("#volCaption").textContent = "- ∞ VOLUME · " + (state.muted ? "MUTE" : Math.round(state.volume * 100) + "%");
  $("#btnMute").classList.toggle("active", state.muted);
  renderChain();
}
function applyBalance() {
  reconnectChain();
  $("#balKnob").style.transform = `rotate(${state.balance * 135}deg)`;
  renderChain();
}
function bypassActive() { return state.bypass; }

/* ------------------------------------------------------------ 统一响度 ReplayGain */
// 把标签里的 dB 值换算成线性增益；限制在 -30 ~ +6 dB（防削波，无峰值标签时上限保守）
function rgFactor() {
  if (!state.rg) return 1;
  const db = state.rgDb;
  if (typeof db !== "number" || !isFinite(db) || !db) return 1;
  return Math.pow(10, clamp(db, -30, 6) / 20);
}
function toggleRg(on) {
  if (on === state.rg) return;
  state.rg = on;
  localStorage.setItem("dn_rg", on ? "1" : "0");
  const cb = $("#rgToggle");
  if (cb) cb.checked = on;
  applyVolume();
  if (state.current) renderCurrent();
  toast(on ? "统一响度开启：按 ReplayGain 标签拉平曲目响度"
           : "统一响度关闭：恢复原始增益");
}

function toggleBypass(on) {
  if (on === state.bypass) return;
  state.bypass = on;
  localStorage.setItem("dn_bypass", on ? "1" : "0");
  $("#bypassToggle").checked = on;
  rebuildAudio();
  syncPlayState();
  toast(on ? "Hi-Res 直通：音频不经 Web Audio 重采样" : "已恢复实时频谱分析");
}

/* ------------------------------------------------------------ 播放 */
function trackById(id) { return state.tracks.find((t) => t.id === id) || null; }

async function playTrackById(id, force = false, cap = 0) {
  const t = trackById(id);
  if (!t) { toast("未找到该曲目"); return; }
  state.switchSeq++;                       // 作废在飞的预载 / 交接延时回调
  state.prepId = null; state.switching = false;   // 选曲即作废上一首的预载
  state.currentId = id;
  state.current = t;
  state.selectedId = id;
  state.forceTried = force;
  state.currentCap = cap;
  state.capTried = cap > 0;
  state.chain = { native: false, converting: false, cap };
  state.mech.p = 0;   // 换上一盒新磁带：左供带轮满卷、右收带轮空卷
  renderCurrent();
  renderRows(false, true);
  if (!state.power) { toast("请先按 POWER 开机"); return; }
  clearTimeout(state.jobTimer);
  try {
    const res = await post("/api/resolve", { id, force, mode: state.quality, cap });
    if (state.currentId !== id) return;
    state.rgDb = (typeof res.rg === "number" && isFinite(res.rg)) ? res.rg
                 : (typeof t.rg === "number" && isFinite(t.rg) ? t.rg : null);
    applyVolume();
    if (res.ready) {
      state.chain.native = !!res.native;
      state.chain.converting = false;
      renderChain();
      loadAndPlay(res.url);
      return;
    }
    if (res.converting) {
      state.chain.converting = true;
      renderChain();
      $("#lcdTitle").textContent = "… 无损转换中 · " + t.ext + " → FLAC · 请稍候";
      toast("正在无损转换为 FLAC（保留位深 / 采样率）…", 2200);
      waitJob(res.key, id);
      return;
    }
    if (res.error === "no_ffmpeg") {
      toast("需要解码引擎才能播放 " + t.ext + "，请在「扫描设置」中一键安装", 5000);
      openDrawer("settings");
      return;
    }
    toast(res.message || res.error || "无法解析该文件");
  } catch (e) {
    toast("播放请求失败：" + e.message);
  }
}

function waitJob(key, id) {
  clearTimeout(state.jobTimer);
  state.jobTimer = setTimeout(async () => {
    if (state.currentId !== id) return;
    try {
      const j = await api("/api/job?key=" + encodeURIComponent(key));
      if (j.ready && j.url) {
        state.chain.converting = false;
        state.chain.native = false;
        renderChain();
        loadAndPlay(j.url);
        return;
      }
      if (j.status === "error") {
        state.chain.converting = false;
        renderChain();
        toast("转换失败：" + (j.error || "未知错误"), 5000);
        return;
      }
      const pct = j.progress || 0;
      const ext = (trackById(id) || {}).ext || "";
      $("#lcdTitle").textContent = `… 无损转换中 ${pct}% · ${ext} → FLAC`;
      waitJob(key, id);
    } catch (e) { toast("转换状态查询失败"); }
  }, 800);
}

function loadAndPlay(url) {
  // Hi-Res 曲目：让 AudioContext 采样率跟随源文件，避免应用内被重采样到 48 kHz
  const rate = state.current && state.current.rate;
  if (!state.bypass && actx && rate && rate >= 44100 && rate <= 192000 &&
      Math.abs(actx.sampleRate - rate) > 1) {
    rebuildAudio(false);
  }
  const a = audioEl();
  a.src = url;
  a.load();
  if (actx && actx.state === "suspended") actx.resume().catch(() => {});
  renderChain();
  a.play().catch((e) => {
    if (e.name !== "AbortError") toast("播放失败：" + e.message);
  });
  preloadNext();   // 预载下一首，为无缝交接做准备
}

function syncPlayState() {
  document.body.classList.toggle("playing", state.playing && state.power);
  $("#stPlay").classList.toggle("on", state.playing && state.power);
  $("#stPlay").classList.toggle("red", true);
  $("#miniPlay").textContent = state.playing ? "Ⅱ" : "▶";
  $("#btnPlay").classList.toggle("pressed", state.playing);
  $("#btnPause").classList.toggle("pressed", !state.playing && !!state.current);
  $("#powerLed").classList.toggle("on", state.power && state.playing);
}

function updateTime() {
  const a = audioEl();
  const d = isFinite(a.duration) ? a.duration : 0;
  const p = d ? clamp(a.currentTime / d, 0, 1) : 0;
  $("#lcdTime").textContent = fmtTime(a.currentTime);
  $("#miniTime").textContent = fmtTime(a.currentTime) + (d ? " / " + fmtTime(d) : "");
  $("#progFill").style.width = (p * 100).toFixed(2) + "%";
  $("#progHead").style.left = (p * 100).toFixed(2) + "%";
  updateReels(p);
}

function renderCurrent() {
  const t = state.current;
  if (!t) return;
  const idx = state.filtered.findIndex((x) => x.id === t.id);
  const num = idx >= 0 ? idx + 1 : (t.id + 1);
  const kbps = t.bitrate || (t.duration ? Math.round(t.size * 8 / t.duration / 1000) : 0);
  const text = `${pad2(num)}. ${t.title}${t.artist ? " - " + t.artist : ""} • ${t.ext} • ${kbps || "----"} KBPS`;
  const el = $("#lcdTitle");
  el.textContent = text;
  el.classList.remove("scroll");
  el.style.removeProperty("--shift");
  requestAnimationFrame(() => {
    const wrap = $(".lcd-title-wrap");
    if (el.scrollWidth > wrap.clientWidth + 4) {
      el.style.setProperty("--shift", -(el.scrollWidth - wrap.clientWidth + 24) + "px");
      el.classList.add("scroll");
    }
  });
  updateReels(state.mech.p);   // 磁带仓保持怀旧原样，曲名与走带参数悬停可见
  $("#miniTitle").textContent = text;
  let spec;
  if (t.dsd) spec = `DSD ${Math.round(t.rate / 2822400 * 64) || 64} · 1BIT`;
  else if (t.rate) spec = `${t.bits || 16}BIT / ${(t.rate / 1000).toFixed(1)}KHZ`;
  else spec = t.ext + " / --";
  if (t.lossless) spec += " · LOSSLESS";
  const ctxRate = actx ? actx.sampleRate : 0;
  const resampled = !state.bypass && ctxRate && t.rate && Math.abs(ctxRate - t.rate) > 1;
  let chainLine = state.bypass ? "BYPASS / DIRECT"
    : (ctxRate ? `CTX ${(ctxRate / 1000).toFixed(1)}K ${resampled ? "! RESAMPLE" : "MATCH"}` : "CTX --");
  if (state.rg && typeof state.rgDb === "number" && isFinite(state.rgDb) && state.rgDb)
    chainLine += ` · RG ${state.rgDb > 0 ? "+" : ""}${state.rgDb}DB`;
  $("#lcdSpec").textContent = spec + "\n" + chainLine;
  $("#lcdSpec").style.color = resampled ? "#ffb15a" : "";
  $("#stLossless").classList.toggle("on", !!t.lossless);
  $("#stBypass").classList.toggle("on", state.bypass);
  syncPlayState();
  renderChain();
}

function nextTrack(auto = false) {
  if (!state.filtered.length) {
    if (!state.tracks.length) { toast("音乐库为空，正在扫描…"); return; }
    state.filtered = state.tracks.slice();
  }
  const list = state.filtered;
  if (auto && !state.repeat && state.currentId === list[list.length - 1].id) {
    audioEl().pause();
    toast("播放结束");
    return;
  }
  let idx = list.findIndex((x) => x.id === state.currentId);
  if (state.shuffle && list.length > 1) {
    let n = idx;
    while (n === idx) n = Math.floor(Math.random() * list.length);
    idx = n;
  } else idx = (idx + 1) % list.length;
  playTrackById(list[idx].id);
}
function prevTrack() {
  const list = state.filtered.length ? state.filtered : state.tracks;
  if (!list.length) return;
  let idx = list.findIndex((x) => x.id === state.currentId);
  if (audioEl().currentTime > 4) { audioEl().currentTime = 0; return; }
  idx = idx <= 0 ? list.length - 1 : idx - 1;
  playTrackById(list[idx].id);
}

/* ------------------------------------------------------------ 无缝播放 */
// 预载下一首到空闲的音频元素。仅顺序模式（随机模式下下一首不确定，跳过）。
async function preloadNext() {
  const seq = state.switchSeq;
  state.prepId = null; state.prepNative = false; state.prepRg = null;
  if (!state.playing || !state.currentId || state.shuffle) return;
  const list = state.filtered.length ? state.filtered : state.tracks;
  if (!list.length) return;
  const idx = list.findIndex((x) => x.id === state.currentId);
  if (idx < 0) return;
  if (!state.repeat && idx === list.length - 1) return;   // 列表末尾且非循环：无下一首
  const next = list[(idx + 1) % list.length];
  if (!next) return;
  if (!NATIVE_EXT.has((next.ext || "").toLowerCase())) return;   // 非原生格式不预载（避免服务端转码）
  try {
    const res = await post("/api/resolve", { id: next.id, force: false, mode: state.quality, cap: 0 });
    if (seq !== state.switchSeq) return;   // 期间用户切歌，丢弃过期预载结果
    if (res && res.ready && res.url) {
      const p = prepEl();
      if (p) { p.pause(); p.currentTime = 0; p.preload = "auto"; p.src = res.url; p.load(); }
      state.prepId = next.id; state.prepNative = !!res.native;
      state.prepRg = (typeof res.rg === "number" && isFinite(res.rg)) ? res.rg
                     : (typeof next.rg === "number" && isFinite(next.rg) ? next.rg : null);
    }
  } catch (e) { /* 预载失败不阻塞，回退到 ended 普通切歌 */ }
}

// 活动元素临近曲尾且下一首已缓冲好 → 提前切入，制造极短重叠消除断点
function maybeGapless() {
  if (state.switching) return;
  const a = activeEl;
  if (!a || state.prepId == null) return;
  if (!a.duration || !isFinite(a.duration)) return;
  if (a.currentTime < a.duration - GAP_HANDOFF) return;
  const p = prepEl();
  if (!p || p.readyState < 3) return;   // 未缓冲充分，交给 ended 降级切歌
  doGaplessSwitch(a, p);
}

function doGaplessSwitch(oldEl, newEl) {
  const seq = state.switchSeq;
  state.switching = true;
  const nt = trackById(state.prepId);
  if (!nt) { state.switching = false; return; }
  sourceFor(newEl);          // 确保新元素音源已建立
  routeBoth();               // 两路同时进图，重叠段无断点
  newEl.currentTime = 0;
  // 先取新曲的 RG，再设直通音量，保证用的不是旧曲增益
  state.rgDb = (typeof state.prepRg === "number" && isFinite(state.prepRg)) ? state.prepRg
              : (typeof nt.rg === "number" && isFinite(nt.rg) ? nt.rg : null);
  if (state.bypass) newEl.volume = clamp((state.muted ? 0 : state.volume) * rgFactor(), 0, 1);
  newEl.play().catch(() => {});
  // 全局状态切到新曲
  state.currentId = nt.id; state.current = nt; state.selectedId = nt.id;
  state.forceTried = false; state.capTried = false; state.currentCap = 0;
  state.chain = { native: !!state.prepNative, converting: false, cap: 0 };
  applyVolume();
  state.mech.p = 0;          // 换上新磁带：左满右空
  renderCurrent(); renderRows(false, true); renderChain();
  // 在旧曲自然结束前切掉它，避免触发 ended 二次切歌
  setTimeout(() => {
    if (seq !== state.switchSeq) {          // 交接延时内用户又切了歌：放弃本次交接
      try { newEl.pause(); } catch (e) {}   // 停掉刚起播的预载元素，防止与新曲叠音
      routeActive();                        // 音源图还原到真实活动元素
      state.switching = false;
      return;
    }
    try { oldEl.pause(); } catch (e) {}
    activeEl = newEl;
    routeActive();
    state.switching = false;
    state.prepId = null;
    preloadNext();
  }, Math.max(40, Math.round(GAP_HANDOFF * 1000) - 10));
}

/* ------------------------------------------------------------ 音乐库 */
async function loadTracks() {
  try {
    const p = new URLSearchParams({ q: state.search, format: state.fmt,
      include: state.includeNonMusic ? "all" : "music", limit: "4000" });
    const d = await api("/api/tracks?" + p.toString());
    state.tracks = d.items;
    state.total = d.total;
    state.formats = d.formats || {};
    state.filtered = state.losslessOnly ? d.items.filter((t) => t.lossless) : d.items.slice();
    state.shown = 0;
    renderFormatOptions();
    renderRows(true);
    $("#libCount").textContent = d.total;
    $("#libFootInfo").textContent = `显示 ${state.filtered.length} / ${d.total} 首 · ${Object.keys(state.formats).length} 种格式`;
    if (state.current && !trackById(state.current.id)) state.current = state.tracks.find((t) => t.id === state.currentId) || state.current;
  } catch (e) {
    $("#scanInfo").textContent = "读取音乐库失败：" + e.message;
  }
}

function renderFormatOptions() {
  const sel = $("#formatFilter");
  const cur = sel.value;
  const keys = Object.keys(state.formats).sort();
  sel.innerHTML = '<option value="">全部格式</option>' +
    keys.map((k) => `<option value="${k}">${k} (${state.formats[k]})</option>`).join("");
  sel.value = keys.includes(cur) ? cur : "";
}

function renderRows(reset = false, highlightOnly = false) {
  const list = $("#libList");
  if (highlightOnly) {
    $$(".lib-row").forEach((r) => r.classList.toggle("current", Number(r.dataset.id) === state.currentId));
    return;
  }
  if (reset) { list.innerHTML = ""; state.shown = 0; }
  const slice = state.filtered.slice(state.shown, state.shown + 200);
  const frag = document.createDocumentFragment();
  const base = state.shown;
  for (const [i, t] of slice.entries()) {
    const row = document.createElement("div");
    row.className = "lib-row" + (t.id === state.currentId ? " current" : "");
    row.dataset.id = t.id;
    row.title = t.path;
    const spec = t.dsd ? `DSD64 1BIT` : (t.rate ? `${t.bits || 16}BIT / ${(t.rate / 1000).toFixed(1)}KHZ` : "—");
    row.innerHTML =
      `<span class="num">${pad2(base + i + 1)}</span>` +
      `<span class="tt">${escapeHtml(t.title)}<small>${escapeHtml(t.artist || t.album || "")}</small>` +
        `${t.lossless ? '<span class="lossless-tag">LOSSLESS</span>' : ""}` +
        `${t.kind && t.kind !== "music" ? `<span class="kind-tag" title="${escapeHtml(t.reason || "非音乐文件")}">${t.kind.toUpperCase()}</span>` : ""}</span>` +
      `<span class="fmt">${escapeHtml(t.ext)}</span>` +
      `<span class="spec">${spec}</span>` +
      `<span class="sz">${fmtSize(t.size)}</span>` +
      `<span class="dur">${t.duration ? fmtTime(t.duration) : "—"}</span>` +
      `<span class="act"><button class="folder" data-folder="${t.id}" title="打开文件所在目录">📁</button></span>`;
    frag.appendChild(row);
    state.shown++;
  }
  list.appendChild(frag);
  $("#btnMore").style.display = state.shown < state.filtered.length ? "" : "none";
  $("#libFootInfo").textContent = `已显示 ${state.shown} / ${state.filtered.length} 首` + (state.total > state.filtered.length ? `（库中 ${state.total} 首）` : "");
}
/* ------------------------------------------------------------ 选中 / 右键菜单 */
function openFolder(id) {
  const t = trackById(id);
  if (!t) { toast("请先选中一首曲目"); return; }
  post("/api/open_folder", { id })
    .then(() => toast("已在资源管理器中定位：" + t.path, 3400))
    .catch(() => toast("打开文件夹失败"));
}
function markSelected() {
  $$(".lib-row").forEach((r) => r.classList.toggle("selected", Number(r.dataset.id) === state.selectedId));
}
function showCtxMenu(e, row) {
  const id = Number(row.dataset.id);
  state.selectedId = id;
  markSelected();
  const t = trackById(id);
  $("#ctxTitle").textContent = t ? t.title : "—";
  const m = $("#ctxMenu");
  m.dataset.id = id;
  m.classList.add("open");
  m.style.left = Math.min(e.clientX, window.innerWidth - 210) + "px";
  m.style.top = Math.min(e.clientY, window.innerHeight - 205) + "px";
}
function hideCtxMenu() { $("#ctxMenu").classList.remove("open"); }
function updateCacheInfo(bytes, limitGb, files) {
  const el = $("#cacheInfo");
  if (!el) return;
  const used = bytes ? fmtSize(bytes) : "0 B";
  if (limitGb > 0) {
    const pct = Math.min(100, Math.round(bytes / (limitGb * 1073741824) * 100));
    el.textContent = `缓存 ${used} / 上限 ${limitGb}GB（${pct}%）· ${files || 0} 个文件`;
  } else {
    el.textContent = `缓存 ${used} · ${files || 0} 个文件（未设上限）`;
  }
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ------------------------------------------------------------ 状态轮询 */
async function pollStatus() {
  clearTimeout(state.statusTimer);
  try {
    const s = await api("/api/status");
    state.scan = s;
    state.ffmpeg = s.ffmpeg;
    updateCacheInfo(s.cache_bytes || 0, s.cache_limit_gb, s.cache_files);
    const f = s.filtered || {};
    const filteredN = (f.video || 0) + (f.sfx || 0) + (f.voice || 0);
    $("#scanInfo").textContent = s.scanning
      ? `扫描中… 已检查 ${s.scanned} 个文件 / 找到 ${s.found} 个音频 · 已排除 ${filteredN} 个非音乐`
      : `音乐 ${s.music_total ?? s.total} 首 · 已排除 ${filteredN} 个（视频 ${f.video || 0} / 录音 ${f.voice || 0} / 音效 ${f.sfx || 0}） · ${s.ffmpeg ? "解码引擎就绪" : "未安装解码引擎"}`;
    $("#hintBar").innerHTML = s.scanning
      ? `正在扫描本机音乐文件… 已找到 <span>${s.found}</span> 个音频（已排除 ${filteredN} 个非音乐）　点击 PLAYLIST 查看音乐库`
      : `已找到 <span>${s.music_total ?? s.total}</span> 首音乐　·　已排除 ${filteredN} 个非音乐文件　·　无损直解 / 冷门格式转 FLAC　·　新增文件请点「重新扫描全盘」`;
    updateEngine(s);
    state.externalPlayer = s.external_player || "";
    const extBtn = document.querySelector('#ctxMenu button[data-act="external"]');
    if (extBtn) extBtn.textContent = state.externalPlayer
      ? "▷ 用 foobar2000 打开（DSD 原生）" : "▷ 用系统播放器打开（DSD 原生）";
    const ps = $("#playerState");
    if (ps) ps.textContent = state.externalPlayer
      ? "已找到 foobar2000：" + state.externalPlayer
      : "未检测到 foobar2000：可手动填写路径；留空则调用系统默认关联程序。";
    const fp = $("#fb2kPath");
    if (fp && state.externalPlayer && !fp.value) fp.value = state.externalPlayer;
    if (s.scanning) {
      window.__scanPolls = (window.__scanPolls || 0) + 1;
      if (window.__scanPolls % 3 === 0) loadTracks();
      state.statusTimer = setTimeout(pollStatus, 800);
    } else {
      if (window.__wasScanning) loadTracks();
      window.__wasScanning = false;
      state.statusTimer = setTimeout(pollStatus, 5000);
    }
    window.__wasScanning = s.scanning;
  } catch (e) {
    state.statusTimer = setTimeout(pollStatus, 2500);
  }
}

function updateEngine(s) {
  const el = $("#ffmpegState");
  if (!el) return;
  if (s.ffmpeg) {
    el.className = "engine-state ok";
    el.textContent = "OK · 解码引擎已就绪：APE / WavPack / TTA / TAK / ALAC / DSD / WMA 等格式自动转 FLAC 无损（或 320k MP3 兼容模式）";
    $("#btnInstallFfmpeg").style.display = "none";
  } else {
    el.className = "engine-state";
    el.textContent = "注意 · 未检测到 ffmpeg：主流格式可正常播放，冷门/无损压缩格式需要解码引擎。点击下方自动下载便携 ffmpeg 到本程序 bin 目录（约 37 MB，需联网）。";
    $("#btnInstallFfmpeg").style.display = "";
  }
  const ins = s.install;
  if (ins && ins.log) {
    $("#installLog").textContent = ins.log;
    if (ins.running) $("#btnInstallFfmpeg").textContent = "正在安装…";
    else $("#btnInstallFfmpeg").textContent = ins.ok ? "安装完成 ✓" : "重试安装解码引擎";
  }
}

async function loadConfig() {
  try {
    const d = await api("/api/config");
    state.roots = d.config.roots || [];
    state.drives = d.drives || [];
    const cl = $("#cacheLimit");
    if (cl) cl.value = d.config.cache_limit_gb != null ? d.config.cache_limit_gb : 2;
    const box = $("#driveChecks");
    box.innerHTML = state.roots.map((r) =>
      `<label class="chk"><input type="checkbox" data-root="${escapeHtml(r)}" checked> ${escapeHtml(r)}</label>`).join("") +
      state.drives.filter((d) => !state.roots.includes(d)).map((r) =>
        `<label class="chk"><input type="checkbox" data-root="${escapeHtml(r)}"> ${escapeHtml(r)}</label>`).join("");
  } catch (e) {}
}

/* ------------------------------------------------------------ 抽屉 / 选项 */
function openDrawer(tab) {
  state.drawerTab = tab || state.drawerTab;
  $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === state.drawerTab));
  $$(".tab-pane").forEach((p) => p.classList.toggle("active", p.id === "pane-" + state.drawerTab));
  $("#drawer").classList.add("open");
  fitStage();
}
function toggleDrawer(tab) {
  if ($("#drawer").classList.contains("open") && state.drawerTab === tab) {
    $("#drawer").classList.remove("open");
  } else openDrawer(tab);
  fitStage();
}

/* ------------------------------------------------------------ 旋钮拖拽 */
function bindKnob(el, opt) {
  let dragging = false, startY = 0, startV = 0;
  el.addEventListener("pointerdown", (e) => {
    dragging = true; startY = e.clientY; startV = opt.get();
    el.setPointerCapture(e.pointerId);
    // 拖动期间全局锁定上下双向箭头，指针移出旋钮也不会变回普通箭头
    el.classList.add("dragging");
    document.body.classList.add("knob-dragging");
  });
  el.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    opt.set(startV + (startY - e.clientY) * opt.step);
  });
  const end = () => {
    dragging = false;
    el.classList.remove("dragging");
    document.body.classList.remove("knob-dragging");
  };
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);
  el.addEventListener("wheel", (e) => {
    e.preventDefault();
    opt.set(opt.get() + (e.deltaY < 0 ? 1 : -1) * opt.wheel);
  }, { passive: false });
  el.addEventListener("dblclick", () => opt.set(opt.reset));
}

/* ------------------------------------------------------------ 事件绑定 */
function bindEvents() {
  $("#btnPower").addEventListener("click", () => {
    state.power = !state.power;
    document.body.classList.toggle("power-off", !state.power);
    $("#btnPower").classList.toggle("on", state.power);   // 机械键按下/弹起 + 红色 LED
    if (!state.power) { audioEl().pause(); $("#powerLed").classList.remove("on"); }
    else syncPlayState();
    toast(state.power ? "POWER ON" : "POWER OFF");
  });
  $("#btnOpen").addEventListener("click", () => { openDrawer("library"); toast("磁带仓已弹出：音乐库"); });
  $("#btnPlay").addEventListener("click", () => {
    if (!state.power) return toast("请先开机");
    if (actx && actx.state === "suspended") actx.resume().catch(() => {});
    if (!state.current) {
      const list = state.filtered.length ? state.filtered : state.tracks;
      if (list.length) playTrackById(state.shuffle ? list[Math.floor(Math.random() * list.length)].id : list[0].id);
      else toast("音乐库为空，等待扫描完成");
    } else if (audioEl().paused) audioEl().play().catch(() => {});
  });
  $("#btnPause").addEventListener("click", () => audioEl().pause());
  $("#btnStop").addEventListener("click", () => {
    audioEl().pause(); audioEl().currentTime = 0; updateTime(); toast("STOP");
  });
  $("#btnPrev").addEventListener("click", prevTrack);
  $("#btnNext").addEventListener("click", () => nextTrack(false));
  $("#btnRecord").addEventListener("click", () => toast("RECORD 为面板装饰键，本播放器不提供录音功能"));
  $("#btnMute").addEventListener("click", () => { state.muted = !state.muted; applyVolume(); toast(state.muted ? "MUTE ON" : "MUTE OFF"); });
  $("#btnLayout").addEventListener("click", () => {
    document.body.classList.toggle("compact");
    toast(document.body.classList.contains("compact") ? "已切换为紧凑布局" : "已切换为经典卡座布局");
  });
  // 走带区的 RANDOM 键与底部 SHUFFLE 键共用同一状态，任一处点击都同步
  function toggleShuffle() {
    state.shuffle = !state.shuffle;
    $("#btnShuffle").classList.toggle("active", state.shuffle);
    $("#btnShuffleTr").classList.toggle("active", state.shuffle);
    $("#stShuffle").classList.toggle("on", state.shuffle);
    toast(state.shuffle ? "随机播放 ON" : "随机播放 OFF（顺序播放）");
  }
  $("#btnShuffle").addEventListener("click", toggleShuffle);
  $("#btnShuffleTr").addEventListener("click", toggleShuffle);
  $("#btnRepeat").addEventListener("click", (e) => {
    state.repeat = !state.repeat;
    e.currentTarget.classList.toggle("active", state.repeat);
    $("#stRepeat").classList.toggle("on", state.repeat);
  });
  $("#btnMinimize").addEventListener("click", () => { document.body.classList.add("mini"); document.body.classList.remove("top"); });
  $("#btnFullscreen").addEventListener("click", () => {
    if (!document.fullscreenElement) {
      const req = document.documentElement.requestFullscreen || document.documentElement.webkitRequestFullscreen;
      if (req) req.call(document.documentElement).catch(() => toast("无法进入全屏，请按 F11"));
      else toast("浏览器不支持全屏，请按 F11");
    } else {
      const exit = document.exitFullscreen || document.webkitExitFullscreen;
      if (exit) exit.call(document);
    }
  });
  document.addEventListener("fullscreenchange", () => {
    $("#btnFullscreen").classList.toggle("active", !!document.fullscreenElement);
    fitStage();
  });
  $("#btnOnTop").addEventListener("click", () => { document.body.classList.add("mini", "top"); toast("已切换为顶部迷你窗（浏览器窗口内置顶）"); });
  $("#miniRestore").addEventListener("click", () => { document.body.classList.remove("mini", "top"); });
  $("#miniPlay").addEventListener("click", () => $("#btnPlay").click());
  $("#miniPrev").addEventListener("click", prevTrack);
  $("#miniNext").addEventListener("click", () => nextTrack(false));
  $("#btnMenu").addEventListener("click", () => toggleDrawer("settings"));
  $("#btnOptions").addEventListener("click", () => toggleDrawer("options"));
  $("#btnPlaylist").addEventListener("click", () => toggleDrawer("library"));
  $("#btnCloseDrawer").addEventListener("click", () => { $("#drawer").classList.remove("open"); fitStage(); });
  $$(".tab").forEach((b) => b.addEventListener("click", () => openDrawer(b.dataset.tab)));

  $("#progTrack").addEventListener("click", (e) => {
    const a = audioEl();
    if (!isFinite(a.duration) || a.duration <= 0) return;
    const r = e.currentTarget.getBoundingClientRect();
    a.currentTime = clamp((e.clientX - r.left) / r.width, 0, 1) * a.duration;
  });

  $("#volKnob").addEventListener("click", (e) => e.stopPropagation());
  bindKnob($("#volKnob"), {
    get: () => state.volume, step: 0.005, wheel: 0.04, reset: 1,
    set: (v) => { state.volume = clamp(v, 0, 1); state.muted = false; applyVolume(); },
  });
  bindKnob($("#balKnob"), {
    get: () => state.balance, step: 0.01, wheel: 0.1, reset: 0,
    set: (v) => { state.balance = clamp(v, -1, 1); applyBalance(); },
  });

  let searchTimer = null;
  $("#searchInput").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { state.search = e.target.value.trim(); loadTracks(); }, 260);
  });
  $("#formatFilter").addEventListener("change", (e) => { state.fmt = e.target.value; loadTracks(); });
  $("#losslessOnly").addEventListener("change", (e) => {
    state.losslessOnly = e.target.checked;
    state.filtered = (state.losslessOnly ? state.tracks.filter((t) => t.lossless) : state.tracks.slice());
    renderRows(true);
  });
  $("#includeNonMusic").addEventListener("change", (e) => {
    state.includeNonMusic = e.target.checked;
    loadTracks();
    toast(state.includeNonMusic ? "已显示被过滤的视频/录音/音效（标注原因）" : "已恢复：仅显示音乐文件");
  });
  $("#btnMore").addEventListener("click", () => renderRows(false));
  $("#libList").addEventListener("click", (e) => {
    const fb = e.target.closest("[data-folder]");
    if (fb) {
      e.stopPropagation();
      openFolder(Number(fb.dataset.folder));
      return;
    }
    const row = e.target.closest(".lib-row");
    if (row) {
      state.selectedId = Number(row.dataset.id);
      markSelected();
      playTrackById(state.selectedId);
    }
  });
  $("#libList").addEventListener("contextmenu", (e) => {
    const row = e.target.closest(".lib-row");
    if (!row) return;
    e.preventDefault();
    showCtxMenu(e, row);
  });
  $("#ctxMenu").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const id = Number($("#ctxMenu").dataset.id);
    const t = trackById(id);
    hideCtxMenu();
    if (!t) return;
    const act = b.dataset.act;
    if (act === "play") playTrackById(id);
    else if (act === "external") {
      post("/api/open_external", { id })
        .then((r) => toast(r.player && r.player !== "system"
          ? "已交给 foobar2000（可走 ASIO / DoP 原生 DSD）"
          : "已交给系统默认播放器；如需原生 DSD 请在设置中指定 foobar2000"))
        .catch(() => toast("打开失败：请检查文件路径或关联"));
    }
    else if (act === "folder") openFolder(id);
    else if (act === "copy") {
      if (navigator.clipboard) navigator.clipboard.writeText(t.path)
        .then(() => toast("已复制完整路径")).catch(() => toast("复制失败"));
      else toast("浏览器未允许剪贴板访问");
    } else if (act === "info") {
      toast(`${t.ext} · ${t.rate || "?"} Hz · ${t.bits || "?"} bit · ${t.lossless ? "无损" : "有损"} · ${fmtSize(t.size)}`);
    }
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#ctxMenu")) hideCtxMenu();
  });
  document.addEventListener("contextmenu", (e) => {
    if (!e.target.closest(".lib-row")) hideCtxMenu();
  });
  $("#btnSavePlayer").addEventListener("click", async () => {
    const v = $("#fb2kPath").value.trim();
    try {
      await post("/api/config", { external_player: v });
      toast(v ? "已保存 foobar2000 路径" : "已清除路径，将使用系统默认播放器");
      pollStatus();
    } catch (e) { toast("保存失败：" + e.message); }
  });
  $("#btnClearCache").addEventListener("click", async () => {
    try {
      const r = await post("/api/clear_cache", {});
      toast(`已清理 ${r.files} 个转码缓存，释放 ${fmtSize(r.freed)}`);
      pollStatus();
    } catch (err) { toast("清理失败：" + err.message); }
  });
  $("#cacheLimit").addEventListener("change", async (e) => {
    const v = Math.max(0, Math.min(50, Number(e.target.value) || 0));
    e.target.value = v;
    try {
      await post("/api/config", { cache_limit_gb: v });
      toast(v === 0 ? "缓存上限已关闭（不再自动清理）" : `缓存上限已设为 ${v} GB`);
      pollStatus();
    } catch (err) { toast("保存失败：" + err.message); }
  });
  $("#btnRescan").addEventListener("click", async () => {
    await post("/api/scan", {});
    toast("已开始重新扫描全盘");
    pollStatus();
  });
  $("#btnAddRoot").addEventListener("click", () => {
    const v = $("#extraRoot").value.trim();
    if (!v) return;
    const label = document.createElement("label");
    label.className = "chk";
    label.innerHTML = `<input type="checkbox" data-root="${escapeHtml(v)}" checked> ${escapeHtml(v)}`;
    $("#driveChecks").appendChild(label);
    $("#extraRoot").value = "";
  });
  $("#btnSaveScan").addEventListener("click", async () => {
    const roots = $$("#driveChecks input[data-root]:checked").map((i) => i.dataset.root);
    if (!roots.length) return toast("请至少勾选一个扫描目录");
    await post("/api/config", { roots });
    await post("/api/scan", { roots });
    toast("已保存扫描范围并重新开始扫描");
    pollStatus();
  });
  $("#btnInstallFfmpeg").addEventListener("click", async () => {
    await post("/api/install_ffmpeg", {});
    toast("正在后台安装解码引擎，请稍候…", 3500);
    $("#btnInstallFfmpeg").textContent = "正在安装…";
    const timer = setInterval(async () => {
      try {
        const s = await api("/api/status");
        updateEngine(s);
        if (s.install && s.install.done) {
          clearInterval(timer);
          toast(s.install.ok ? "解码引擎安装完成，无损格式已可播放" : "安装失败，请查看日志", 4500);
        }
      } catch (e) { clearInterval(timer); }
    }, 1500);
  });
  $$('input[name="quality"]').forEach((r) => r.addEventListener("change", () => {
    state.quality = r.value;
    localStorage.setItem("dn_quality", state.quality);
    toast(state.quality === "lossless" ? "已切换：无损优先（转 FLAC）" : "已切换：兼容优先（320k MP3）");
  }));
  $("#bypassToggle").addEventListener("change", (e) => toggleBypass(e.target.checked));
  $("#rgToggle").addEventListener("change", (e) => toggleRg(e.target.checked));

  document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "select" || tag === "textarea") {
      if (e.key === "Escape") e.target.blur();
      return;
    }
    const k = e.key.toLowerCase();
    if (e.code === "Space") { e.preventDefault(); state.playing ? audioEl().pause() : $("#btnPlay").click(); }
    else if (k === "n") nextTrack(false);
    else if (k === "p" && e.ctrlKey) { e.preventDefault(); $("#btnPower").click(); }
    else if (k === "p") prevTrack();
    else if (k === "arrowright") audioEl().currentTime = Math.min(audioEl().duration || 0, audioEl().currentTime + 5);
    else if (k === "arrowleft") audioEl().currentTime = Math.max(0, audioEl().currentTime - 5);
    else if (k === "arrowup") { state.volume = clamp(state.volume + 0.05, 0, 1); state.muted = false; applyVolume(); }
    else if (k === "arrowdown") { state.volume = clamp(state.volume - 0.05, 0, 1); applyVolume(); }
    else if (k === "m") { state.muted = !state.muted; applyVolume(); }
    else if (k === "l") document.body.classList.toggle("compact");
    else if (k === "/") { e.preventDefault(); openDrawer("library"); $("#searchInput").focus(); }
    else if (k === "f") openFolder(state.selectedId ?? state.currentId);
  });
  window.addEventListener("resize", fitStage);
}

/* ------------------------------------------------------------ 启动 */
async function init() {
  // #demo 仅用于无头截图 / 机构自检：模拟带头走带，不加载音频；支持逗号组合如 #demo,library 直达面板
  const hashParts = location.hash.replace(/^#/, "").split(",");
  if (hashParts.includes("demo")) {
    state.mech.demo = true; state.playing = true; state.bypass = true;
    state.mech.p = 0.28;             // 截图时卷径差异可见：左满右空
    document.body.classList.add("playing");
  }
  state.bypass = localStorage.getItem("dn_bypass") === "1" || hashParts.includes("demo");
  state.rg = localStorage.getItem("dn_rg") === "1";
  state.quality = localStorage.getItem("dn_quality") || "lossless";
  $("#bypassToggle").checked = state.bypass;
  $("#rgToggle").checked = state.rg;
  const qr = document.querySelector(`input[name="quality"][value="${state.quality}"]`);
  if (qr) qr.checked = true;
  buildMeter();
  buildReels();
  updateReels(state.mech.p);
  state.mech.rL = state.mech.targetL;   // 首帧直接用目标卷径，避免从满卷缓动
  state.mech.rR = state.mech.targetR;
  elA = document.getElementById("audio");
  elB = document.createElement("audio");
  elB.id = "audioB"; elB.preload = "metadata";
  document.body.appendChild(elB);
  activeEl = elA;
  bindAudio(elA); bindAudio(elB);
  bindEvents();
  applyVolume();
  applyBalance();
  $("#stSeq").classList.add("on");
  $("#stRepeat").classList.add("on");
  $("#stPlay").classList.add("red");
  // 开机初始状态同步到机械电源键、两处随机开关和 LCD 指示灯
  $("#btnPower").classList.toggle("on", state.power);
  $("#btnShuffle").classList.toggle("active", state.shuffle);
  $("#btnShuffleTr").classList.toggle("active", state.shuffle);
  $("#stShuffle").classList.toggle("on", state.shuffle);
  fitStage();
  setupGraph();
  renderChain();
  meterLoop();
  await loadConfig();
  await loadTracks();
  if (hashParts.includes("library")) openDrawer("library");
  if (hashParts.includes("settings")) openDrawer("settings");
  if (hashParts.includes("options")) openDrawer("options");
  pollStatus();
}
init();
