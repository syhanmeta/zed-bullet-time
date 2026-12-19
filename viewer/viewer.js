// Browser bullet-time viewer for zed-bullet-time-web/1 exports (python -m bt export-web).
// Raw WebGL2, no libraries. Serve the repo root with `python -m http.server 8000 --bind 127.0.0.1`, open
//   http://127.0.0.1:8000/viewer/index.html?take=../captures/demo/web/manifest.json
import * as M from "./btmath.js";

window.__btViewer = true; // index.html reports a module that never ran (load failure)

const $ = (id) => document.getElementById(id);
const canvas = $("gl");
// manifest.json URL, resolved from ?take= in main() (M.manifestHref also accepts the web/ folder
// and rejects file-system paths with a clear message). Frame / AI URLs are relative to it.
let manifestUrl = null;

const BODY_COLORS = [[0.3, 0.8, 0.95], [0.97, 0.2, 0.55], [0.72, 0.9, 0.55], [1.0, 0.82, 0.4], [0.62, 0.4, 0.92], [0.1, 0.85, 0.65]];
const CAM_COLORS = [[1.0, 0.62, 0.26], [0.38, 0.58, 1.0], [0.42, 0.86, 0.55], [0.93, 0.38, 0.65], [0.75, 0.75, 0.8], [0.3, 0.9, 0.9]];
const PHASE_KO = { pre: "pre · 재생", freeze: "freeze · 정지 회전", post: "post · 재생", live: "자유 시점 free", play: "재생 playing" };

// ------------------------------------------------------------------ state
const S = {
  m: null, cams: [], ref: null, pivot: [0, 0, -3], frames: [], posOf: new Map(), plan: [], fps: 30,
  pos: 0, playing: false, playAcc: 0, speed: 1,
  bullet: null, // {elapsed, shot}
  orbit: null, home: null,
  show: { points: true, skeleton: true, frustums: true, tint: false },
  pointScale: 1.6,
  depthMin: 0.0,
  depthMax: 20.0,
  loaded: 0, total: 0, failed: 0, lastError: "",
  ai: [], aiEntry: 0, aiView: -1, aiMode: "file", aiSync: true,
  recorder: null, recChunks: [],
  fpsCount: 0, fpsT: 0, fpsValue: 0, hudT: 0, lastT: 0,
  bodyFrame: null,
};

// ------------------------------------------------------------------ messages
function showMessage(title, body) {
  $("msgTitle").textContent = title;
  $("msgBody").textContent = body;
  $("message").hidden = false;
}
function howToText() {
  return [
    "1) 내보내기 export:   python -m bt export-web --take captures/demo",
    "2) 저장소 루트에서 서버 실행 serve the repo root:   python -m http.server 8000 --bind 127.0.0.1",
    "3) 열기 open:   http://127.0.0.1:8000/viewer/index.html?take=../captures/demo/web/manifest.json",
  ].join("\n");
}

// ------------------------------------------------------------------ WebGL setup
const gl = canvas.getContext("webgl2", { antialias: true, alpha: false, powerPreference: "high-performance" });

const POINTS_VS = `#version 300 es
precision highp float;
precision highp int;
precision highp usampler2D;   // GLSL ES 3.00: only sampler2D/samplerCube have a default precision
uniform usampler2D uDepth;     // R16UI millimetres, NEAREST (integer textures are not filterable)
uniform highp sampler2D uRGB;  // default would be lowp in a vertex shader
uniform int uW;
uniform vec4 uIntr;            // fx fy cx cy (OpenCV, pixel centres)
uniform mat4 uWorldFromCam, uView, uProj;
uniform float uDepthScale, uSizeScale, uViewportH, uMaxSize;
uniform vec2 uDepthRange;      // min/max Z metres
uniform vec4 uTint;            // rgb + mix amount
out vec3 vColor;
void main() {
  ivec2 px = ivec2(gl_VertexID % uW, gl_VertexID / uW);
  uint d = texelFetch(uDepth, px, 0).r;
  if (d == 0u) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 1.0; vColor = vec3(0.0); return; }
  float z = float(d) * uDepthScale;
  if (z < uDepthRange.x || z > uDepthRange.y) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 1.0; vColor = vec3(0.0); return; }
  vec3 pc = vec3((float(px.x) - uIntr.z) * z / uIntr.x, (float(px.y) - uIntr.w) * z / uIntr.y, z);
  vec4 pv = uView * (uWorldFromCam * vec4(pc, 1.0));
  gl_Position = uProj * pv;
  // one capture pixel covers z/fx metres; project that footprint to screen pixels
  float dist = max(-pv.z, 1e-3);
  gl_PointSize = clamp(uSizeScale * (z / uIntr.x) * uProj[1][1] * 0.5 * uViewportH / dist, 1.0, uMaxSize);
  vColor = mix(texelFetch(uRGB, px, 0).rgb, uTint.rgb, uTint.a);
}`;
const POINTS_FS = `#version 300 es
precision mediump float;
in vec3 vColor;
out vec4 outColor;
void main() {
  vec2 c = gl_PointCoord - 0.5;
  if (dot(c, c) > 0.25) discard;
  outColor = vec4(vColor, 1.0);
}`;
// Screen-space thick lines: one instance per segment, 6 vertices per quad.
const LINES_VS = `#version 300 es
precision highp float;
layout(location = 0) in vec3 aA;
layout(location = 1) in vec3 aB;
layout(location = 2) in vec4 aColor;
uniform mat4 uViewProj;
uniform vec2 uViewport;
uniform float uWidth;
out vec4 vColor;
void main() {
  int id = gl_VertexID;
  bool atB = (id == 1 || id == 2 || id == 4);
  float side = (id == 2 || id == 4 || id == 5) ? 1.0 : -1.0;
  vec4 ca = uViewProj * vec4(aA, 1.0);
  vec4 cb = uViewProj * vec4(aB, 1.0);
  const float E = 1e-3;
  vColor = aColor;
  if (ca.w < E && cb.w < E) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
  if (ca.w < E) ca = mix(ca, cb, (E - ca.w) / (cb.w - ca.w));   // clip at the eye plane
  if (cb.w < E) cb = mix(cb, ca, (E - cb.w) / (ca.w - cb.w));
  vec2 dir = cb.xy / cb.w * uViewport - ca.xy / ca.w * uViewport;
  dir = length(dir) > 1e-6 ? normalize(dir) : vec2(1.0, 0.0);
  vec4 c = atB ? cb : ca;
  c.xy += vec2(-dir.y, dir.x) * side * uWidth / uViewport * c.w;
  gl_Position = c;
}`;
const COLOR_FS = `#version 300 es
precision mediump float;
in vec4 vColor;
out vec4 outColor;
void main() { outColor = vColor; }`;
const MARKER_VS = `#version 300 es
precision highp float;
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec4 aColor;
uniform mat4 uViewProj;
uniform float uSize;
out vec4 vColor;
void main() { gl_Position = uViewProj * vec4(aPos, 1.0); gl_PointSize = uSize; vColor = aColor; }`;
const MARKER_FS = `#version 300 es
precision mediump float;
in vec4 vColor;
out vec4 outColor;
void main() {
  float r = length(gl_PointCoord - 0.5);
  if (r > 0.5) discard;
  outColor = r > 0.36 ? vec4(0.04, 0.05, 0.08, 1.0) : vColor;
}`;

function program(vs, fs) {
  const p = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("shader compile: " + gl.getShaderInfoLog(s));
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error("program link: " + gl.getProgramInfoLog(p));
  const u = {};
  const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) {
    const name = gl.getActiveUniform(p, i).name;
    u[name] = gl.getUniformLocation(p, name);
  }
  return { p, u };
}

/** Dynamic vertex buffer + VAO. layout = [[location, size], ...]; divisor 1 = per instance. */
function makeBuffer(layout, divisor) {
  const vao = gl.createVertexArray();
  const buf = gl.createBuffer();
  const stride = layout.reduce((a, [, n]) => a + n, 0);
  gl.bindVertexArray(vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  let off = 0;
  for (const [loc, n] of layout) {
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, n, gl.FLOAT, false, stride * 4, off * 4);
    gl.vertexAttribDivisor(loc, divisor);
    off += n;
  }
  gl.bindVertexArray(null);
  return {
    vao, count: 0,
    set(arr) {
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(arr), gl.DYNAMIC_DRAW);
      this.count = arr.length / stride;
    },
  };
}

let P = null; // programs + buffers, created after the context check

function initGL() {
  P = {
    points: program(POINTS_VS, POINTS_FS),
    lines: program(LINES_VS, COLOR_FS),
    markers: program(MARKER_VS, MARKER_FS),
    emptyVao: gl.createVertexArray(),
    frustums: makeBuffer([[0, 3], [1, 3], [2, 4]], 1),
    bones: makeBuffer([[0, 3], [1, 3], [2, 4]], 1),
    joints: makeBuffer([[0, 3], [1, 4]], 0),
    maxPoint: gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE)[1] || 64,
  };
  gl.useProgram(P.points.p);
  gl.uniform1i(P.points.u.uDepth, 0);
  gl.uniform1i(P.points.u.uRGB, 1);
  // Default UNPACK_ALIGNMENT is 4: an R16UI row of an odd width (w*2 bytes) would be read with
  // padding and the tight .depth buffer would be too small. (Ignored for ImageBitmap sources.)
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  // The three *_WEBGL flags are ignored for ImageBitmap sources (WebGL 1.0 spec, pixel storage
  // parameters); loadFrame() passes the equivalent createImageBitmap options instead.
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
  gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
}

function texParams() {
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
}
function rgbTexture(bitmap) {
  const t = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, t);
  texParams();
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
  return t;
}
function depthTexture(u16, w, h) {
  const t = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, t);
  texParams(); // integer textures must use NEAREST
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.R16UI, w, h, 0, gl.RED_INTEGER, gl.UNSIGNED_SHORT, u16);
  return t;
}

// ------------------------------------------------------------------ loading
async function fetchOk(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`HTTP ${r.status} ${decodeURIComponent(new URL(url).pathname)}`);
  return r;
}

async function loadManifest() {
  let r;
  try {
    r = await fetch(manifestUrl);
  } catch (e) {
    throw new Error(`manifest.json 요청 실패 (network): ${manifestUrl.href}\n${e.message}`);
  }
  if (!r.ok) throw new Error(`manifest.json을 찾을 수 없습니다 (HTTP ${r.status}): ${manifestUrl.href}`);
  let m;
  try {
    m = await r.json();
  } catch (e) {
    throw new Error(`manifest.json이 올바른 JSON이 아닙니다 · not valid JSON: ${manifestUrl.href}\n${e.message}`);
  }
  if (!String(m.format || "").startsWith("zed-bullet-time-web/")) throw new Error(`지원하지 않는 형식 format=${m.format}`);
  if (!m.cameras || !m.cameras.length || !m.frames || !m.frames.length) throw new Error("manifest에 카메라/프레임이 없습니다");
  return m;
}

async function loadFrame(pos, ci) {
  const cam = S.cams[ci];
  const f = S.frames[pos];
  const rgbUrl = new URL(M.relUrl(M.frameUrl(cam.rgb, f)), manifestUrl);
  const depUrl = new URL(M.relUrl(M.frameUrl(cam.depth, f)), manifestUrl);
  const [rb, rd] = await Promise.allSettled([
    fetchOk(rgbUrl)
      .then((r) => r.blob())
      // verified: MDN createImageBitmap - colorSpaceConversion "none"|"default",
      // premultiplyAlpha "none"|"premultiply"|"default". The PNG's sRGB bytes go into an RGBA8
      // (non-sRGB) texture untouched and are written unchanged to the sRGB canvas.
      .then((b) => createImageBitmap(b, { colorSpaceConversion: "none", premultiplyAlpha: "none" })),
    fetchOk(depUrl).then((r) => r.arrayBuffer()),
  ]);
  if (rb.status !== "fulfilled" || rd.status !== "fulfilled") {
    if (rb.status === "fulfilled") rb.value.close(); // do not leak the decoded bitmap
    throw (rb.status === "rejected" ? rb.reason : rd.reason);
  }
  const bitmap = rb.value;
  const buf = rd.value;
  const want = cam.width * cam.height * 2;
  if (buf.byteLength !== want || bitmap.width !== cam.width || bitmap.height !== cam.height) {
    bitmap.close();
    throw new Error(`${cam.id} frame ${f}: size mismatch (depth ${buf.byteLength} B, expected ${want})`);
  }
  // Uint16Array uses platform byte order; every browser platform is little-endian like the file.
  cam.tex[pos] = { rgb: rgbTexture(bitmap), depth: depthTexture(new Uint16Array(buf), cam.width, cam.height) };
  bitmap.close();
}

// Bound resident textures even when a long take contains thousands of frames.
const resident = new Set();
const failedTextures = new Set();
let loadingWindow = false;
function windowPositions() {
  const bytes = Math.max(1, M.gpuBytes(S.cams, 1));
  const count = Math.min(S.frames.length, Math.max(1, Math.floor(128 * 1024 ** 2 / bytes)), 64);
  return Array.from({length: count}, (_, i) =>
    (S.pos + (i % 4 === 3 ? -Math.ceil(i / 4) : i - Math.floor((i + 1) / 4)) + S.frames.length) % S.frames.length);
}
async function loadAll() {
  if (loadingWindow || !S.frames.length) return;
  loadingWindow = true;
  try {
    for (;;) {
      const positions = windowPositions();
      const wanted = new Set(positions);
      for (const pos of resident) {
        if (wanted.has(pos)) continue;
        for (const cam of S.cams) {
          const pair = cam.tex[pos];
          if (pair) {
            gl.deleteTexture(pair.rgb);
            gl.deleteTexture(pair.depth);
            delete cam.tex[pos];
          }
        }
        resident.delete(pos);
      }
      const pos = positions.find(p => !resident.has(p));
      if (pos === undefined) break;
      await Promise.all(S.cams.map(async (cam, ci) => {
        const key = ci + "/" + pos;
        if (failedTextures.has(key)) return;
        try { await loadFrame(pos, ci); }
        catch (e) {
          failedTextures.add(key);
          $("hudWarn").hidden = false;
          $("hudWarn").textContent = cam.id + " frame " + S.frames[pos] + ": " + e.message;
        }
      }));
      resident.add(pos);
      $("loader").hidden = true;
    }
  } finally { loadingWindow = false; }
}
function texFor(cam, pos) {
  if (cam.tex[pos]) return cam.tex[pos];
  let nearest;
  for (const p of resident)
    if (cam.tex[p] && (nearest === undefined || Math.abs(p-pos) < Math.abs(nearest-pos))) nearest = p;
  return cam.tex[nearest];
}

// ------------------------------------------------------------------ scene setup
function setupScene(m) {
  S.m = m;
  S.fps = Number(m.fps) || 30;
  S.frames = m.frames.map(Number);
  S.frames.forEach((f, i) => S.posOf.set(f, i));
  S.pivot = (m.pivot || [0, 0, -3]).map(Number);
  S.plan = Array.isArray(m.plan) ? m.plan : [];
  S.cams = m.cameras.map((c, i) => {
    const pose = M.mat4FromNested(c.world_from_cam);
    return { ...c, index: i, pose, poseGL: M.toGL(pose), tex: new Array(S.frames.length) };
  });
  const refId = (m.plan_meta && m.plan_meta.reference_camera) || S.cams[0].id;
  S.ref = S.cams.find((c) => c.id === refId) || S.cams[0];
  S.home = M.orbitStateFromReference(S.ref.pose, S.pivot, 0, 0);
  S.orbit = { ...S.home, target: S.home.target.slice() };
  const freeze = m.plan_meta ? S.posOf.get(Number(m.plan_meta.freeze_frame)) : undefined;
  S.pos = freeze !== undefined ? freeze : 0;

  $("takeName").textContent = `${m.name || "take"} · ${S.cams.length} cam · ${S.frames.length} frames @ ${S.fps} fps`;
  if (m.plan_meta) {
    const pm = m.plan_meta;
    $("modeChip").hidden = false;
    $("modeChip").textContent = pm.mode === "sweep" ? `sweep ±${pm.orbit_deg}°` : `orbit ${pm.orbit_deg}°`;
  }
  $("timeline").max = String(S.frames.length - 1);
  $("bBullet").disabled = !S.plan.length;
  if (!m.bodies) {
    S.show.skeleton = false;
    $("rowSkeleton").hidden = true;
  }
  buildFrustums();
  setupAI(m);
  syncTimeline();
}

function buildFrustums() {
  const seg = [];
  const push = (a, b, c) => seg.push(...a, ...b, ...c);
  S.cams.forEach((cam, i) => {
    const col = [...CAM_COLORS[i % CAM_COLORS.length], 1];
    const [o, tl, tr, br, bl] = M.frustumCorners(cam, cam.pose, 0.35);
    for (const c of [tl, tr, br, bl]) push(o, c, col);
    push(tl, tr, col); push(tr, br, col); push(br, bl, col); push(bl, tl, col);
    // "up" tick above the top edge so the image orientation is readable
    const mid = M.vscale(M.vadd(tl, tr), 0.5);
    const up = M.vscale(M.poseColumn(cam.pose, 1), -0.08);
    push(mid, M.vadd(mid, up), col);
  });
  const p = S.pivot;
  const k = 0.12;
  push([p[0] - k, p[1], p[2]], [p[0] + k, p[1], p[2]], [1, 0.35, 0.35, 1]);
  push([p[0], p[1] - k, p[2]], [p[0], p[1] + k, p[2]], [0.4, 1, 0.45, 1]);
  push([p[0], p[1], p[2] - k], [p[0], p[1], p[2] + k], [0.4, 0.6, 1, 1]);
  P.frustums.set(seg);
}

function buildBodies(frame) {
  if (S.bodyFrame === frame) return;
  S.bodyFrame = frame;
  const b = S.m.bodies;
  const items = (b && b.frames && b.frames[String(frame)]) || [];
  const seg = [];
  const pts = [];
  for (const body of items) {
    const col = [...BODY_COLORS[Math.abs(Number(body.id) || 0) % BODY_COLORS.length], 1];
    const kp = body.keypoints || [];
    for (const [a, c] of b.bones || []) if (kp[a] && kp[c]) seg.push(...kp[a], ...kp[c], ...col);
    for (const p of kp) if (p) pts.push(...p, ...col);
  }
  P.bones.set(seg);
  P.joints.set(pts);
}

// ------------------------------------------------------------------ AI panel
const AI_MODE_LABELS = { file: "AI", render: "원본", mask: "마스크" };
function syncAIModeOptions() {
  const e = S.ai[S.aiEntry];
  const hasCompare = Boolean(e && e.views.some((v) => v.render || v.mask));
  $("aiMode").hidden = !hasCompare;
  if (!hasCompare) {
    S.aiMode = "file";
    $("aiMode").value = "file";
  }
}
function syncAIWithOrbit() {
  if (!S.ai.length || !S.aiSync || !S.orbit || !S.home) return;
  const yaw = M.wrapDeg(S.orbit.az - S.home.az);
  setAIView(M.closestView(S.ai[S.aiEntry].views, yaw));
}
function setupAI(m) {
  S.ai = (m.ai || []).filter((e) => e && Array.isArray(e.views) && e.views.length);
  if (!S.ai.length) return;
  $("aiPanel").hidden = false;
  const sel = $("aiSelect");
  S.ai.forEach((e, i) => {
    const o = document.createElement("option");
    o.value = String(i);
    o.textContent = `${e.label}${e.frame != null ? " · f" + e.frame : ""} (${e.views.length})`;
    sel.appendChild(o);
  });
  sel.addEventListener("change", () => {
    S.aiEntry = Number(sel.value);
    S.aiView = -1;
    syncAIModeOptions();
    setAIView(0, true);
  });
  $("aiMode").addEventListener("change", (e) => {
    S.aiMode = e.target.value || "file";
    setAIView(Math.max(0, S.aiView), true);
  });
  $("tAiSync").addEventListener("change", (e) => {
    S.aiSync = e.target.checked;
    if (S.aiSync) syncAIWithOrbit();
  });
  $("aiSlider").addEventListener("input", (e) => {
    S.aiSync = false;
    $("tAiSync").checked = false;
    setAIView(Number(e.target.value), true);
  });
  $("aiImg").addEventListener("error", () => { $("aiCaption").textContent = "이미지를 불러오지 못했습니다 · image failed"; });
  syncAIModeOptions();
  setAIView(0, true);
  syncAIWithOrbit();
}
function setAIView(i, force = false) {
  const e = S.ai[S.aiEntry];
  if (!e) return;
  i = Math.max(0, Math.min(e.views.length - 1, i));
  if (!force && i === S.aiView) return;
  S.aiView = i;
  const v = e.views[i];
  const fileKey = (S.aiMode !== "file" && v[S.aiMode]) ? S.aiMode : "file";
  $("aiImg").src = new URL(M.relUrl(e.base + v[fileKey]), manifestUrl).href;
  $("aiSlider").max = String(e.views.length - 1);
  $("aiSlider").value = String(i);
  const sgn = (x) => (x >= 0 ? "+" : "") + Number(x).toFixed(1);
  const modeTag = fileKey !== "file" ? ` [${AI_MODE_LABELS[fileKey] || fileKey}]` : "";
  $("aiCaption").textContent = `${e.kind}${modeTag} · ${i + 1}/${e.views.length} · yaw ${sgn(v.yaw_deg)}° pitch ${sgn(v.pitch_deg)}°`;
}

// ------------------------------------------------------------------ playback
function setPos(p) {
  const n = S.frames.length;
  const next = ((Math.round(p) % n) + n) % n;
  if (next !== S.pos) { S.pos = next; void loadAll(); }
  syncTimeline();
}
function syncTimeline() {
  $("timeline").value = String(S.pos);
  $("frameLabel").textContent = `f ${S.frames[S.pos]} · ${S.pos + 1}/${S.frames.length}`;
}
function setPlaying(on) {
  S.playing = on;
  S.playAcc = 0;
  $("bPlay").innerHTML = on ? "&#x23F8;" : "&#x25B6;";
}
function togglePlay() {
  stopBullet();
  setPlaying(!S.playing);
}
function step(d) {
  stopBullet();
  setPlaying(false);
  setPos(S.pos + d);
}
function startBullet() {
  if (!S.plan.length) return;
  setPlaying(false);
  S.bullet = { elapsed: 0, shot: S.plan[0] };
  $("bBullet").classList.add("active");
}
/** Stop bullet time, keeping the current shot's camera as the free-orbit pose. */
function stopBullet() {
  if (!S.bullet) return;
  const s = S.bullet.shot;
  if (s) S.orbit = M.orbitStateFromReference(S.ref.pose, S.pivot, Number(s.yaw_deg), Number(s.pitch_deg));
  S.bullet = null;
  $("bBullet").classList.remove("active");
}
function toggleBullet() {
  if (S.bullet) stopBullet();
  else startBullet();
}
function resetView() {
  stopBullet();
  S.orbit = { ...S.home, target: S.home.target.slice() };
  syncAIWithOrbit();
}

function toggleRecording() {
  const btn = $("bRec");
  if (S.recorder && S.recorder.state !== "inactive") {
    S.recorder.stop();
    return;
  }
  if (typeof MediaRecorder === "undefined" || typeof canvas.captureStream !== "function") {
    btn.disabled = true;
    return;
  }
  const stream = canvas.captureStream(30);
  const mime = MediaRecorder.isTypeSupported("video/webm;codecs=vp9")
    ? "video/webm;codecs=vp9"
    : (MediaRecorder.isTypeSupported("video/webm") ? "video/webm" : "");
  const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
  S.recChunks = [];
  rec.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) S.recChunks.push(ev.data); };
  rec.onstop = () => {
    btn.classList.remove("active");
    btn.textContent = "● REC";
    stream.getTracks().forEach((t) => t.stop());
    const blob = new Blob(S.recChunks, { type: mime || "video/webm" });
    S.recChunks = [];
    S.recorder = null;
    if (blob.size > 0) {
      const a = document.createElement("a");
      const name = ((S.m && S.m.name) || "bullet_time").replace(/[^A-Za-z0-9_.-]+/g, "_");
      a.href = URL.createObjectURL(blob);
      a.download = `${name}_viewer.webm`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    }
  };
  S.recorder = rec;
  rec.start(250);
  btn.classList.add("active");
  btn.textContent = "■ STOP";
}

function showShot(shot) {
  S.bullet.shot = shot;
  const p = S.posOf.get(Number(shot.capture_frame));
  if (p !== undefined && p !== S.pos) setPos(p);
  if (S.ai.length) setAIView(M.closestView(S.ai[S.aiEntry].views, Number(shot.yaw_deg)));
}

function update(dt) {
  if (S.bullet) {
    S.bullet.elapsed += dt * S.speed; // plan shots are output frames at the take's fps
    const i = M.shotIndexAt(S.bullet.elapsed, S.fps, S.plan.length);
    if (i < 0) {
      // finished (a long frame may have jumped past the end): settle on the LAST shot's
      // frame and pose, not on whichever shot happened to be drawn before
      showShot(S.plan[S.plan.length - 1]);
      stopBullet();
      return;
    }
    showShot(S.plan[i]);
  } else if (S.playing) {
    // capture-frame ticks; exported frames with gaps (--frames a:b:step) are held real-time
    const r = M.advancePlayback(S.frames, S.pos, S.playAcc + dt * S.fps * S.speed);
    S.playAcc = r.acc;
    if (r.pos !== S.pos) setPos(r.pos);
  }
}

function currentPose() {
  if (S.bullet && S.bullet.shot) {
    const s = S.bullet.shot;
    return M.orbitFromReference(S.ref.pose, S.pivot, Number(s.yaw_deg), Number(s.pitch_deg));
  }
  return M.poseFromOrbit(S.orbit);
}

// ------------------------------------------------------------------ drawing
function resize() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.max(1, Math.round(canvas.clientWidth * dpr));
  const h = Math.max(1, Math.round(canvas.clientHeight * dpr));
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  return dpr;
}

function draw(dpr) {
  const W = canvas.width;
  const H = canvas.height;
  gl.viewport(0, 0, W, H);
  gl.clearColor(0.039, 0.047, 0.067, 1);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  if (!S.m) return;
  // reference camera's full pinhole (fx, fy, cx, cy), whole image fitted into the canvas
  const proj = M.projectionForCamera(S.ref, W, H, M.NEAR, M.FAR);
  const view = M.viewFromPose(currentPose());
  const vpGL = M.toGL(M.mat4Mul(proj, view));
  gl.enable(gl.DEPTH_TEST);

  if (S.show.points) {
    const { p, u } = P.points;
    gl.useProgram(p);
    gl.uniformMatrix4fv(u.uView, false, M.toGL(view));
    gl.uniformMatrix4fv(u.uProj, false, M.toGL(proj));
    gl.uniform1f(u.uDepthScale, Number(S.m.depth_scale_m) || 0.001);
    gl.uniform2f(u.uDepthRange, S.depthMin, S.depthMax);
    gl.uniform1f(u.uSizeScale, S.pointScale);
    gl.uniform1f(u.uViewportH, H);
    gl.uniform1f(u.uMaxSize, P.maxPoint);
    gl.bindVertexArray(P.emptyVao);
    for (const cam of S.cams) {
      const t = texFor(cam, S.pos);
      if (!t) continue;
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, t.depth);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, t.rgb);
      gl.uniform1i(u.uW, cam.width);
      gl.uniform4f(u.uIntr, cam.fx, cam.fy, cam.cx, cam.cy);
      gl.uniformMatrix4fv(u.uWorldFromCam, false, cam.poseGL);
      const c = CAM_COLORS[cam.index % CAM_COLORS.length];
      gl.uniform4f(u.uTint, c[0], c[1], c[2], S.show.tint ? 0.55 : 0);
      gl.drawArrays(gl.POINTS, 0, cam.width * cam.height);
    }
  }

  const drawLines = (buf, width) => {
    if (!buf.count) return;
    const { p, u } = P.lines;
    gl.useProgram(p);
    gl.uniformMatrix4fv(u.uViewProj, false, vpGL);
    gl.uniform2f(u.uViewport, W, H);
    gl.uniform1f(u.uWidth, width);
    gl.bindVertexArray(buf.vao);
    gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, buf.count);
  };
  if (S.show.frustums) drawLines(P.frustums, 1.6 * dpr);

  if (S.show.skeleton && S.m.bodies) {
    buildBodies(S.frames[S.pos]);
    gl.disable(gl.DEPTH_TEST); // overlay: always visible through the cloud
    drawLines(P.bones, 4 * dpr);
    if (P.joints.count) {
      const { p, u } = P.markers;
      gl.useProgram(p);
      gl.uniformMatrix4fv(u.uViewProj, false, vpGL);
      gl.uniform1f(u.uSize, Math.min(P.maxPoint, 10 * dpr));
      gl.bindVertexArray(P.joints.vao);
      gl.drawArrays(gl.POINTS, 0, P.joints.count);
    }
  }
  gl.bindVertexArray(null);
}

function updateHud(now) {
  S.fpsCount++;
  if (now - S.fpsT >= 500) {
    S.fpsValue = (S.fpsCount * 1000) / (now - S.fpsT);
    S.fpsT = now;
    S.fpsCount = 0;
  }
  if (now - S.hudT < 50 || !S.m) return;
  S.hudT = now;
  const sgn = (x) => (x >= 0 ? "+" : "") + x.toFixed(1);
  $("hudFrame").textContent = `${S.frames[S.pos]}  (${S.pos + 1}/${S.frames.length})`;
  let phase;
  let yaw;
  let pitch;
  if (S.bullet && S.bullet.shot) {
    const s = S.bullet.shot;
    phase = `${PHASE_KO[s.phase] || s.phase}  [${s.t + 1}/${S.plan.length}]`;
    yaw = Number(s.yaw_deg);
    pitch = Number(s.pitch_deg);
  } else {
    phase = S.playing ? PHASE_KO.play : PHASE_KO.live;
    yaw = M.wrapDeg(S.orbit.az - S.home.az);
    pitch = S.orbit.el - S.home.el;
  }
  $("hudPhase").textContent = phase;
  $("hudYaw").textContent = `${sgn(yaw)}°  pitch ${sgn(pitch)}°`;
  $("hudFps").textContent = S.fpsValue.toFixed(0);
}

function loop(now) {
  requestAnimationFrame(loop);
  // real-time down to 4 fps; larger gaps (hidden tab: rAF pauses) do not jump ahead
  const dt = S.lastT ? Math.min(0.25, (now - S.lastT) / 1000) : 0;
  S.lastT = now;
  const dpr = resize();
  update(dt);
  draw(dpr);
  updateHud(now);
}

// ------------------------------------------------------------------ input
function takeControl() {
  if (S.bullet) stopBullet(); // any user camera move ends bullet time
}
/** Vertical FOV actually shown (projectionForCamera fits the camera image into the canvas). */
function panFovy() {
  return M.effectiveFovy(S.ref, Math.max(1, canvas.clientWidth), Math.max(1, canvas.clientHeight));
}

function bindInput() {
  const ptrs = new Map();
  let mode = null;
  let pinch = null;
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => {
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    try {
      canvas.setPointerCapture(e.pointerId); // keep receiving moves outside the canvas
    } catch (_) {
      /* NotFoundError if the pointer is no longer active: dragging still works inside */
    }
    if (ptrs.size === 1) mode = e.button === 2 || e.button === 1 || e.shiftKey ? "pan" : "orbit";
    pinch = null;
  });
  canvas.addEventListener("pointermove", (e) => {
    const p = ptrs.get(e.pointerId);
    if (!p || !S.orbit) return;
    const dx = e.clientX - p.x;
    const dy = e.clientY - p.y;
    p.x = e.clientX;
    p.y = e.clientY;
    if (!dx && !dy) return;
    takeControl();
    if (ptrs.size >= 2) { // two-finger pinch zoom + pan
      const [a, b] = [...ptrs.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      const c = [(a.x + b.x) / 2, (a.y + b.y) / 2];
      if (pinch && d > 1) {
        S.orbit.radius = Math.max(0.1, Math.min(80, S.orbit.radius * (pinch.d / d)));
        S.orbit = M.panOrbit(S.orbit, c[0] - pinch.c[0], c[1] - pinch.c[1], canvas.clientHeight, panFovy());
      }
      pinch = { d, c };
    } else if (mode === "pan") {
      S.orbit = M.panOrbit(S.orbit, dx, dy, canvas.clientHeight, panFovy());
    } else {
      S.orbit.az -= dx * 0.3;
      S.orbit.el = Math.max(-89, Math.min(89, S.orbit.el + dy * 0.3));
      syncAIWithOrbit();
    }
  });
  const end = (e) => {
    ptrs.delete(e.pointerId);
    pinch = null;
    if (!ptrs.size) mode = null;
  };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (!S.orbit) return;
    takeControl();
    const unit = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1;
    S.orbit.radius = Math.max(0.1, Math.min(80, S.orbit.radius * Math.exp(e.deltaY * unit * 0.0015)));
  }, { passive: false });
  canvas.addEventListener("dblclick", resetView);

  window.addEventListener("keydown", (e) => {
    const t = e.target;
    if (e.ctrlKey || e.metaKey || e.altKey || !S.m) return;
    if (t && (t.tagName === "SELECT" || (t.tagName === "INPUT" && t.type === "text"))) return;
    // a focused slider (timeline, AI view, point size) handles its own arrow keys natively
    if (t && t.tagName === "INPUT" && t.type === "range" && e.code.startsWith("Arrow")) return;
    const toggle = (key, id) => { S.show[key] = !S.show[key]; $(id).checked = S.show[key]; };
    switch (e.code) {
      case "Space": togglePlay(); break;
      case "ArrowLeft": step(-1); break;
      case "ArrowRight": step(1); break;
      case "KeyB": toggleBullet(); break;
      case "KeyR": case "Home": resetView(); break;
      case "KeyP": toggle("points", "tPoints"); break;
      case "KeyK": if (S.m.bodies) toggle("skeleton", "tSkeleton"); break;
      case "KeyF": toggle("frustums", "tFrustums"); break;
      case "KeyC": toggle("tint", "tTint"); break;
      default: return;
    }
    e.preventDefault();
    // keep Space/arrows from also activating a focused button or range input
    if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  });

  $("bPlay").addEventListener("click", togglePlay);
  $("bStepBack").addEventListener("click", () => step(-1));
  $("bStepFwd").addEventListener("click", () => step(1));
  $("bBullet").addEventListener("click", toggleBullet);
  const bRec = $("bRec");
  if (typeof MediaRecorder === "undefined" || typeof canvas.captureStream !== "function") {
    bRec.disabled = true;
    bRec.title = "이 브라우저는 WebM 캔버스 녹화를 지원하지 않습니다";
  } else {
    bRec.addEventListener("click", toggleRecording);
  }
  $("timeline").addEventListener("input", (e) => { stopBullet(); setPos(Number(e.target.value)); });
  $("speed").addEventListener("change", (e) => { S.speed = Number(e.target.value) || 1; });
  $("pointSize").addEventListener("input", (e) => { S.pointScale = Number(e.target.value); });
  const syncDepthRange = (changed) => {
    let lo = Number($("depthMin").value);
    let hi = Number($("depthMax").value);
    if (lo > hi - 0.1) {
      if (changed === "min") { hi = Math.min(20, lo + 0.1); $("depthMax").value = hi.toFixed(1); }
      else { lo = Math.max(0, hi - 0.1); $("depthMin").value = lo.toFixed(1); }
    }
    S.depthMin = lo;
    S.depthMax = hi;
    $("depthRangeLabel").textContent = `${lo.toFixed(1)} – ${hi.toFixed(1)} m`;
  };
  $("depthMin").addEventListener("input", () => syncDepthRange("min"));
  $("depthMax").addEventListener("input", () => syncDepthRange("max"));
  for (const [id, key] of [["tPoints", "points"], ["tSkeleton", "skeleton"], ["tFrustums", "frustums"], ["tTint", "tint"]])
    $(id).addEventListener("change", (e) => { S.show[key] = e.target.checked; });
  if (window.matchMedia("(max-width: 760px)").matches) $("panel").open = false;
}

// ------------------------------------------------------------------ main
async function main() {
  if (!gl) {
    showMessage("WebGL2를 사용할 수 없습니다 · WebGL2 not available",
      "이 브라우저/그래픽 드라이버에서 WebGL2가 꺼져 있습니다.\nUse a current Chrome, Edge, Firefox or Safari with hardware acceleration enabled.");
    return;
  }
  // file:// is reported by the classic inline script in index.html: browsers normally refuse to
  // load module scripts such as this one from file:// at all. Where one does run, keep that message.
  if (location.protocol === "file:") return;
  canvas.addEventListener("webglcontextlost", (e) => {
    e.preventDefault(); // allows webglcontextrestored to fire
    const mb = S.m ? ` (≈${(M.gpuBytes(S.cams, resident.size) / 1e6).toFixed(0)} MB textures)` : "";
    showMessage("WebGL 컨텍스트 손실 · context lost",
      `GPU 메모리가 부족했을 수 있습니다${mb}. 복구되면 자동으로 새로고침합니다 (reloads when the GPU is back).\n` +
      "Try a smaller export: --max-width 320 or --frames a:b:2");
  });
  // every texture/buffer/program is invalid after a restore; rebuilding from scratch is simplest
  canvas.addEventListener("webglcontextrestored", () => location.reload());
  try {
    initGL();
  } catch (e) {
    showMessage("셰이더 오류 · shader error", String(e.message || e));
    return;
  }
  bindInput();
  requestAnimationFrame(loop);
  let m;
  try {
    manifestUrl = new URL(M.manifestHref(new URLSearchParams(location.search).get("take"), location.href));
    m = await loadManifest();
  } catch (e) {
    $("takeName").textContent = "–";
    showMessage("데이터를 불러오지 못했습니다 · failed to load", String(e.message || e) + "\n\n" + howToText());
    return;
  }
  setupScene(m);
  await loadAll();
  if (new URLSearchParams(location.search).get('play') === '1') startBullet();
}

main().catch((e) => showMessage("오류 · error", String((e && e.stack) || e)));
