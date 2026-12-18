// Pure camera / matrix math for the bullet-time viewer (no DOM, no WebGL).
// Mirrors bt/geometry.py exactly, so the browser shows the same shots as the
// Python, ComfyUI and Unreal stages. Importable from node for tests.
//
// Conventions (DESIGN.md): camera frame = OpenCV (x right, y down, z forward);
// world = right-handed, Y up, metres; pose = 4x4 world_from_cam.
// Matrices here are flat Arrays of 16 numbers in ROW-MAJOR order (m[r*4+c]),
// like the nested row-major lists in JSON. Use toGL() before uploading to WebGL.

export const CV_TO_GL = [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1];
export const WORLD_UP = [0, 1, 0];
export const NEAR = 0.05;
export const FAR = 100.0;
const DEG = Math.PI / 180;

// ----------------------------------------------------------------- vectors
export const vadd = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
export const vsub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const vscale = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
export const vdot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const vcross = (a, b) => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
];
export const vnorm = (a) => Math.hypot(a[0], a[1], a[2]);
export function vnormalize(a) {
  const n = vnorm(a);
  return n > 0 ? vscale(a, 1 / n) : [0, 0, 0];
}

// ---------------------------------------------------------------- matrices
export const mat4Identity = () => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
export const mat4FromNested = (rows) => rows.flat().map(Number);
export function mat4ToNested(m) {
  return [0, 1, 2, 3].map((r) => m.slice(r * 4, r * 4 + 4));
}
export function mat4Mul(a, b) {
  const o = new Array(16).fill(0);
  for (let r = 0; r < 4; r++)
    for (let c = 0; c < 4; c++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[r * 4 + k] * b[k * 4 + c];
      o[r * 4 + c] = s;
    }
  return o;
}
export function mat4Transpose(m) {
  const o = new Array(16);
  for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) o[c * 4 + r] = m[r * 4 + c];
  return o;
}
/** Row-major -> Float32Array column-major (what gl.uniformMatrix4fv expects). */
export const toGL = (m) => new Float32Array(mat4Transpose(m));

/** Apply a 4x4 (row-major) to a 3D point (w = 1, affine). */
export function transformPoint(T, p) {
  return [
    T[0] * p[0] + T[1] * p[1] + T[2] * p[2] + T[3],
    T[4] * p[0] + T[5] * p[1] + T[6] * p[2] + T[7],
    T[8] * p[0] + T[9] * p[1] + T[10] * p[2] + T[11],
  ];
}
/** Full projective transform: returns [x, y, z, w]. */
export function transformVec4(M, p) {
  const v = [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
  return [0, 1, 2, 3].map((r) => M[r * 4] * v[0] + M[r * 4 + 1] * v[1] + M[r * 4 + 2] * v[2] + M[r * 4 + 3] * v[3]);
}

/** geometry.invert_pose: inverse of a rigid transform. */
export function invertPose(T) {
  const R = [T[0], T[1], T[2], T[4], T[5], T[6], T[8], T[9], T[10]];
  const t = [T[3], T[7], T[11]];
  const o = mat4Identity();
  for (let r = 0; r < 3; r++) {
    for (let c = 0; c < 3; c++) o[r * 4 + c] = R[c * 3 + r]; // R^T
    o[r * 4 + 3] = -(R[0 * 3 + r] * t[0] + R[1 * 3 + r] * t[1] + R[2 * 3 + r] * t[2]);
  }
  return o;
}
export const poseColumn = (T, c) => [T[c], T[4 + c], T[8 + c]];
export const posePosition = (T) => [T[3], T[7], T[11]];

// ----------------------------------------------------------------- cameras
/** geometry.look_at: world_from_cam (OpenCV camera) at eye looking at target. */
export function lookAt(eye, target, up = WORLD_UP) {
  let f = vsub(target, eye);
  const n = vnorm(f);
  if (n < 1e-12) throw new Error("eye and target coincide");
  f = vscale(f, 1 / n);
  let r = vcross(f, up);
  if (vnorm(r) < 1e-9) r = vcross(f, [0, 0, 1]); // looking straight up/down
  r = vnormalize(r);
  const d = vcross(f, r); // image "down"
  return [r[0], d[0], f[0], eye[0], r[1], d[1], f[1], eye[1], r[2], d[2], f[2], eye[2], 0, 0, 0, 1];
}

/** geometry.orbit_params: [radius, azimuth deg, elevation deg]; az 0 = +Z, towards +X. */
export function orbitParams(eye, pivot) {
  const d = vsub(eye, pivot);
  const r = vnorm(d);
  if (r < 1e-12) return [0, 0, 0];
  const az = Math.atan2(d[0], d[2]) / DEG;
  const el = Math.asin(Math.max(-1, Math.min(1, d[1] / r))) / DEG;
  return [r, az, el];
}

/** geometry.orbit_eye */
export function orbitEye(pivot, radius, azDeg, elDeg) {
  const a = azDeg * DEG;
  const e = elDeg * DEG;
  return [
    pivot[0] + radius * Math.cos(e) * Math.sin(a),
    pivot[1] + radius * Math.sin(e),
    pivot[2] + radius * Math.cos(e) * Math.cos(a),
  ];
}

/** geometry.orbit_pose */
export const orbitPose = (pivot, radius, azDeg, elDeg) => lookAt(orbitEye(pivot, radius, azDeg, elDeg), pivot);

/** geometry.orbit_from_reference: yaw/pitch offset around the pivot from a reference camera. */
export function orbitFromReference(refPose, pivot, yawDeg = 0, pitchDeg = 0, radiusScale = 1) {
  const [r, az, el] = orbitParams(posePosition(refPose), pivot);
  const el2 = Math.max(-89, Math.min(89, el + pitchDeg));
  return orbitPose(pivot, r * radiusScale, az + yawDeg, el2);
}

/** View matrix (world -> OpenGL eye space) of an OpenCV world_from_cam pose. */
export const viewFromPose = (worldFromCam) => mat4Mul(CV_TO_GL, invertPose(worldFromCam));

/** Vertical field of view (radians) of a pinhole camera: 2 atan(h / (2 fy)). */
export const verticalFov = (height, fy) => 2 * Math.atan(height / (2 * fy));

/** Standard OpenGL perspective projection (row-major). */
export function perspective(fovy, aspect, near = NEAR, far = FAR) {
  const f = 1 / Math.tan(fovy / 2);
  return [
    f / aspect, 0, 0, 0,
    0, f, 0, 0,
    0, 0, (far + near) / (near - far), (2 * far * near) / (near - far),
    0, 0, -1, 0,
  ];
}

/**
 * Uniform scale that fits the whole camera image into a canvasW x canvasH canvas
 * ("contain": vertical fit on wide canvases, width fit on narrow/portrait ones).
 */
export const fitScale = (cam, canvasW, canvasH) => Math.min(canvasW / cam.width, canvasH / cam.height);

/**
 * OpenGL projection (row-major) that reproduces the camera's OpenCV pinhole exactly:
 * fx, fy AND the principal point (cx, cy), the same intrinsics the Python stages render
 * novel views with (comfy_stage uses cam0's K with geometry.render_points).
 * The camera image is fitted into the canvas with fitScale() and centred, so with
 * canvas size == camera size a world point lands on the pixel geometry.project_points
 * gives (pixel-centre convention); in general u_canvas + 0.5 = s (u + 0.5 - W/2) + canvasW/2.
 * Eye space is OpenGL (CV_TO_GL): x_e = X, y_e = -Y, z_e = -Z, so clip w = Z.
 */
export function projectionForCamera(cam, canvasW, canvasH, near = NEAR, far = FAR) {
  const s = fitScale(cam, canvasW, canvasH);
  const ax = (2 * s) / canvasW;
  const ay = (2 * s) / canvasH;
  return [
    ax * cam.fx, 0, -ax * (cam.cx + 0.5 - cam.width / 2), 0,
    0, ay * cam.fy, ay * (cam.cy + 0.5 - cam.height / 2), 0,
    0, 0, (far + near) / (near - far), (2 * far * near) / (near - far),
    0, 0, -1, 0,
  ];
}

/** Effective vertical FOV (radians) of projectionForCamera on a canvasW x canvasH canvas. */
export const effectiveFovy = (cam, canvasW, canvasH) =>
  2 * Math.atan(canvasH / (2 * cam.fy * fitScale(cam, canvasW, canvasH)));

/** OpenCV unprojection of pixel (u, v) with depth z (camera frame). */
export const unprojectPixel = (u, v, z, fx, fy, cx, cy) => [((u - cx) * z) / fx, ((v - cy) * z) / fy, z];

/** World point -> [u, v, ndcZ] pixel coordinates (pixel-centre convention) for viewProj. */
export function projectToPixels(viewProj, p, width, height) {
  const c = transformVec4(viewProj, p);
  const x = c[0] / c[3];
  const y = c[1] / c[3];
  return [((x + 1) / 2) * width - 0.5, ((1 - y) / 2) * height - 0.5, c[2] / c[3]];
}

/** World-space frustum of a capture camera: [centre, tl, tr, br, bl] at `depth` metres. */
export function frustumCorners(cam, pose, depth = 0.3) {
  const W = cam.width - 1;
  const H = cam.height - 1;
  const px = [[-0.5, -0.5], [W + 0.5, -0.5], [W + 0.5, H + 0.5], [-0.5, H + 0.5]];
  const corners = px.map(([u, v]) => transformPoint(pose, unprojectPixel(u, v, depth, cam.fx, cam.fy, cam.cx, cam.cy)));
  return [posePosition(pose), ...corners];
}

// ----------------------------------------------------------- orbit control
/** Free-orbit controller state -> world_from_cam. state = {target, radius, az, el}. */
export const poseFromOrbit = (s) => orbitPose(s.target, s.radius, s.az, s.el);

/** Orbit state equivalent to orbitFromReference(refPose, pivot, yaw, pitch). */
export function orbitStateFromReference(refPose, pivot, yawDeg = 0, pitchDeg = 0) {
  const [r, az, el] = orbitParams(posePosition(refPose), pivot);
  return { target: pivot.slice(), radius: r, az: az + yawDeg, el: Math.max(-89, Math.min(89, el + pitchDeg)) };
}

/** Pan the orbit target in the image plane by (dx, dy) screen pixels (content follows the mouse). */
export function panOrbit(state, dx, dy, viewportHeight, fovy) {
  const pose = poseFromOrbit(state);
  const s = (2 * state.radius * Math.tan(fovy / 2)) / Math.max(1, viewportHeight); // metres / px at the target
  const r = poseColumn(pose, 0);
  const d = poseColumn(pose, 1);
  const move = vadd(vscale(r, -dx * s), vscale(d, -dy * s));
  return { ...state, target: vadd(state.target, move) };
}

// ------------------------------------------------------------------ misc
/** Wrap an angle to (-180, 180]. */
export function wrapDeg(a) {
  let x = ((a + 180) % 360 + 360) % 360 - 180;
  if (x === -180) x = 180;
  return x;
}

/** Index of the view whose yaw_deg is angularly closest to yawDeg (-1 if none). */
export function closestView(views, yawDeg) {
  let best = -1;
  let bestD = Infinity;
  (views || []).forEach((v, i) => {
    const d = Math.abs(wrapDeg(Number(v.yaw_deg) - yawDeg));
    if (d < bestD - 1e-9) {
      bestD = d;
      best = i;
    }
  });
  return best;
}

/**
 * Relative file path from the manifest (POSIX, may start with ../) -> URL path: each segment
 * percent-encoded, so names with '#', '?', '%' or spaces still resolve to the file.
 */
export const relUrl = (path) =>
  String(path).split("/").map((s) => (s === "." || s === ".." ? s : encodeURIComponent(s))).join("/");

/** Expand a manifest path template such as "cam0/{frame:06d}.png". */
export function frameUrl(template, frame) {
  return template.replace(/\{frame(?::0?(\d+)d)?\}/g, (_, w) => String(frame).padStart(w ? Number(w) : 0, "0"));
}

/** Plan shot index for elapsed seconds at fps; -1 when the plan has finished. */
export function shotIndexAt(elapsedSec, fps, planLength) {
  const i = Math.floor(Math.max(0, elapsedSec) * fps + 1e-9);
  return i < planLength ? i : -1;
}

/**
 * Normal playback: consume `acc` capture-frame ticks (elapsed seconds x fps) starting at
 * frame position `pos`. `frames` are the exported capture indices (ascending); when the
 * export skipped frames (--frames a:b:step, incomplete frames) each exported frame is held
 * for its real capture duration, so playback stays real-time. Loops after the last frame
 * (held as long as the gap before it). Returns {pos, acc} with the leftover ticks in acc.
 */
export function advancePlayback(frames, pos, acc) {
  const n = frames.length;
  if (n <= 1) return { pos: 0, acc: 0 };
  for (let guard = 0; guard < 1e6; guard++) {
    const gap = Math.max(1, pos + 1 < n ? frames[pos + 1] - frames[pos] : frames[n - 1] - frames[n - 2]);
    if (!(acc >= gap)) break;
    acc -= gap;
    pos = (pos + 1) % n;
  }
  return { pos, acc };
}

export const DEFAULT_MANIFEST = "../captures/demo/web/manifest.json";

/**
 * Resolve the viewer's ?take= parameter against the page URL. Accepts a manifest path/URL
 * or its folder (".../web" or ".../web/" -> ".../web/manifest.json"). A file-system path
 * such as C:\captures\demo\web\manifest.json cannot be fetched by a web page: clear error.
 */
export function manifestHref(param, pageHref) {
  let p = String(param == null ? "" : param).trim() || DEFAULT_MANIFEST;
  if (/^[A-Za-z]:[\\/]/.test(p) || /^\\\\/.test(p) || /^file:/i.test(p)) {
    throw new Error(
      `?take= 에는 파일 경로가 아니라 서버 기준 URL 경로가 필요합니다 · ?take= must be a URL path served by ` +
        `the HTTP server (relative to viewer/index.html), not a file-system path: ${p}`,
    );
  }
  p = p.replace(/\\/g, "/");
  const path = p.split(/[?#]/)[0];
  if (!/\.json$/i.test(path)) p = path.replace(/\/*$/, "/manifest.json") + p.slice(path.length);
  return new URL(p, pageHref).href;
}

/** Approximate GPU texture memory (bytes): RGBA8 + R16UI per camera per exported frame. */
export const gpuBytes = (cameras, frameCount) =>
  (cameras || []).reduce((a, c) => a + c.width * c.height * (4 + 2), 0) * frameCount;
