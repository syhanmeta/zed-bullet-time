// node --test tests/js/
// Expected numbers were generated with bt/geometry.py (numpy, float64):
//   look_at, orbit_params, orbit_eye, orbit_from_reference, invert_pose,
//   CV_TO_GL @ invert_pose, project_points, unproject_depth + transform_points.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as M from "../../viewer/btmath.js";

// Fresh reference values from bt/geometry.py (tests/js/btmath_expected.py; pytest checks the
// committed JSON is still what geometry.py produces).
const FX = JSON.parse(readFileSync(new URL("./btmath_expected.json", import.meta.url), "utf8"));

const EPS = 1e-9;
function close(actual, expected, eps = EPS, msg = "") {
  const a = actual.flat ? actual.flat(2) : [actual];
  const e = expected.flat ? expected.flat(2) : [expected];
  assert.equal(a.length, e.length, `${msg} length`);
  a.forEach((v, i) => assert.ok(Math.abs(v - e[i]) <= eps, `${msg} [${i}] ${v} != ${e[i]}`));
}

const PIVOT = [0.5, 0.2, -3.0];
const PY = {
  lookAt_1: [[0.986393923832, 0.051349616596, -0.156173761889, 1.0], [0.0, -0.949967907032, -0.312347523777, 2.0], [-0.164398987305, 0.308097699578, -0.937042571332, 3.0], [0, 0, 0, 1]],
  lookAt_down: [[-1.0, 0.0, 0.0, 0.0], [0.0, 0.0, -1.0, 5.0], [0.0, -1.0, 0.0, -3.0], [0, 0, 0, 1]],
  orbitParams: [2.64386081328, 15.642246457209, 10.901279329407],
  orbitEye: [1.971659802454, 0.719779227044, -1.047041479966],
  ref: [[0.991227900683, -0.004364430546, 0.132091637337, 0.1], [0.0, -0.999454594996, -0.033022909334, 0.3], [0.132163720091, 0.032733229094, -0.990687280026, 0.0], [0, 0, 0, 1]],
  orbitRef_47_m8: [[0.767105178788, -0.068255089288, -0.637879994562, 2.431628700872], [0.0, -0.994323872277, 0.106395662604, -0.122187429118], [-0.641521351692, -0.081616663784, -0.762750991816, -0.690236847102], [0, 0, 0, 1]],
  orbitRef_clamp: [[-0.610071089399, -0.792226004648, 0.013828356349, 0.437187440654], [0.0, -0.017452406437, -0.999847695156, 4.741609364447], [0.792346682886, -0.609978172617, 0.010647208608, -3.048362828212], [0, 0, 0, 1]],
  view_47_m8: [[0.767105178788, 0.0, -0.641521351692, -2.308116644469], [0.068255089288, 0.994323872277, 0.081616663784, 0.011857672253], [0.637879994562, -0.106395662604, 0.762750991816, -1.037608675257], [0, 0, 0, 1]],
  invertPose_47_m8: [[0.767105178788, 0.0, -0.641521351692, -2.308116644469], [-0.068255089288, -0.994323872277, -0.081616663784, -0.011857672253], [-0.637879994562, 0.106395662604, -0.762750991816, 1.037608675257], [0, 0, 0, 1]],
  proj_pts: [[0.4, 0.1, -2.9], [0.9, -0.3, -3.4], [0.2, 0.6, -2.5]],
  proj_uvz: [[307.200017142908, 188.065662498235, 3.00507411996], [368.376634153438, 223.09003087679, 3.024951353545], [269.320621788548, 141.41984987973, 2.880747553447]],
  unproj_px_2_1: [-1.154140995035, 1.659539314441, -0.72057603861],
};

test("lookAt matches geometry.look_at (incl. straight-down fallback and cam0 convention)", () => {
  close(M.lookAt([1, 2, 3], [0, 0, -3]), PY.lookAt_1.flat());
  close(M.lookAt([0, 5, -3], [0, 0, -3]), PY.lookAt_down.flat());
  close(M.lookAt([0, 0, 0], [0, 0, -3]), M.CV_TO_GL);
  assert.throws(() => M.lookAt([1, 1, 1], [1, 1, 1]));
});

test("orbitParams / orbitEye match and round-trip", () => {
  close(M.orbitParams([1.2, 0.7, -0.5], PIVOT), PY.orbitParams);
  close(M.orbitEye(PIVOT, 2.5, 37, 12), PY.orbitEye);
  close(M.orbitParams(M.orbitEye(PIVOT, 2.5, 37, 12), PIVOT), [2.5, 37, 12]);
  close(M.orbitParams(PIVOT, PIVOT), [0, 0, 0]);
});

test("orbitFromReference matches (yaw/pitch offsets, elevation clamp, radius scale)", () => {
  const ref = M.lookAt([0.1, 0.3, 0.0], PIVOT);
  close(ref, PY.ref.flat());
  close(M.orbitFromReference(ref, PIVOT, 0, 0), ref);
  close(M.orbitFromReference(ref, PIVOT, 47.5, -8), PY.orbitRef_47_m8.flat());
  close(M.orbitFromReference(ref, PIVOT, -120, 100, 1.5), PY.orbitRef_clamp.flat());
  // the orbit-controller state reproduces the same pose
  const st = M.orbitStateFromReference(ref, PIVOT, 47.5, -8);
  close(M.poseFromOrbit(st), PY.orbitRef_47_m8.flat());
});

test("invertPose and view matrix = CV_TO_GL * inverse(world_from_cam)", () => {
  const pose = PY.orbitRef_47_m8.flat();
  close(M.invertPose(pose), PY.invertPose_47_m8.flat());
  close(M.viewFromPose(pose), PY.view_47_m8.flat());
  close(M.mat4Mul(pose, M.invertPose(pose)), M.mat4Identity());
  close(M.mat4FromNested(PY.ref), PY.ref.flat());
  close(M.mat4ToNested(PY.ref.flat()), PY.ref);
});

test("GL projection with the reference camera FOV reproduces OpenCV pixels", () => {
  // 640x360 camera with centred principal point; canvas aspect == camera aspect
  const cam = { width: 640, height: 360, fx: 262.4, fy: 262.4, cx: 319.5, cy: 179.5 };
  const pose = PY.orbitRef_47_m8.flat();
  // centred principal point: identical to the symmetric perspective() with the vertical FOV
  close(M.projectionForCamera(cam, 640, 360), M.perspective(M.verticalFov(360, 262.4), 640 / 360), 1e-12);
  const vp = M.mat4Mul(M.projectionForCamera(cam, 640, 360), M.viewFromPose(pose));
  PY.proj_pts.forEach((p, i) => {
    const [u, v, ndcZ] = M.projectToPixels(vp, p, 640, 360);
    close([u, v], PY.proj_uvz[i].slice(0, 2), 1e-6, `pt${i}`);
    assert.ok(ndcZ > -1 && ndcZ < 1);
    // eye-space depth equals OpenCV z
    const eye = M.transformPoint(M.viewFromPose(pose), p);
    close(-eye[2], PY.proj_uvz[i][2], 1e-9);
  });
  close(M.verticalFov(360, 262.4), 2 * Math.atan(360 / (2 * 262.4)));
});

test("unprojectPixel + world_from_cam matches unproject_depth + transform_points", () => {
  const pose = PY.orbitRef_47_m8.flat();
  const pc = M.unprojectPixel(2, 1, 2.5, 19.68, 19.68, 23.5, 13.0);
  close(M.transformPoint(pose, pc), PY.unproj_px_2_1, 1e-6); // python used float32 points
});

test("toGL is column-major float32", () => {
  const m = M.toGL(PY.lookAt_1.flat());
  assert.ok(m instanceof Float32Array);
  close(Array.from(m.slice(12, 15)), [1, 2, 3], 1e-7); // translation in the last column
});

test("frustumCorners: centre at the camera, corners at the given depth", () => {
  const cam = { width: 48, height: 27, fx: 19.68, fy: 19.68, cx: 23.5, cy: 13.0 };
  const f = M.frustumCorners(cam, M.CV_TO_GL, 0.5);
  close(f[0], [0, 0, 0]);
  f.slice(1).forEach((c) => close(c[2], -0.5, 1e-12));
  assert.ok(f[1][0] < 0 && f[1][1] > 0); // top-left corner is left & up in world
});

test("panOrbit moves the target in the image plane", () => {
  const st = { target: [0, 0, -3], radius: 3, az: 0, el: 0 };
  const p = M.panOrbit(st, 100, 0, 360, M.verticalFov(360, 262.4));
  assert.ok(p.target[0] < 0 && Math.abs(p.target[1]) < 1e-12 && Math.abs(p.target[2] + 3) < 1e-12);
  const q = M.panOrbit(st, 0, 100, 360, 1.0);
  assert.ok(q.target[1] > 0); // drag down -> camera goes up
});

test("helpers: wrapDeg, closestView, frameUrl, shotIndexAt", () => {
  close([M.wrapDeg(190), M.wrapDeg(-190), M.wrapDeg(540), M.wrapDeg(-180)], [-170, 170, 180, 180]);
  const views = [{ yaw_deg: -30 }, { yaw_deg: 0 }, { yaw_deg: 30 }, { yaw_deg: 170 }];
  assert.equal(M.closestView(views, 12), 1);
  assert.equal(M.closestView(views, 20), 2);
  assert.equal(M.closestView(views, -175), 3); // wraps around
  assert.equal(M.closestView([], 0), -1);
  assert.equal(M.frameUrl("cam0/{frame:06d}.png", 42), "cam0/000042.png");
  assert.equal(M.frameUrl("cam1/{frame:06d}.depth", 1234567), "cam1/1234567.depth");
  assert.equal(M.frameUrl("x/{frame}.png", 7), "x/7.png");
  assert.equal(M.shotIndexAt(0, 30, 10), 0);
  assert.equal(M.shotIndexAt(0.1, 30, 10), 3);
  assert.equal(M.shotIndexAt(1.0, 30, 10), -1);
});

// ------------------------------------------------------------ fixture: bt/geometry.py
test("fixture: lookAt incl. near-vertical, below-threshold fallback, straight up, custom up", () => {
  for (const c of FX.look_at) {
    const pose = c.up ? M.lookAt(c.eye, c.target, c.up) : M.lookAt(c.eye, c.target);
    close(pose, c.pose.flat(), 1e-9, `lookAt eye=${c.eye}`);
  }
});

test("fixture: orbitParams", () => {
  for (const c of FX.orbit_params) close(M.orbitParams(c.eye, c.pivot), c.rae, 1e-9, `eye=${c.eye}`);
});

test("fixture: orbitFromReference / view / invertPose (demo cam0 sweep, back side, clamp, ring cam2)", () => {
  for (const c of FX.orbit_from_reference) {
    const ref = M.mat4FromNested(c.ref);
    const pose = M.orbitFromReference(ref, c.pivot, c.yaw, c.pitch, c.radius_scale);
    close(pose, c.pose.flat(), 1e-9, c.name);
    close(M.viewFromPose(pose), c.view.flat(), 1e-9, c.name + " view");
    close(M.invertPose(pose), c.inv.flat(), 1e-9, c.name + " inv");
    if (c.radius_scale === 1) {
      // the free-orbit state the viewer hands over to after bullet time gives the same camera
      close(M.poseFromOrbit(M.orbitStateFromReference(ref, c.pivot, c.yaw, c.pitch)), c.pose.flat(), 1e-9, c.name);
    }
  }
});

const P = FX.projection;
const pixelsOf = (cam, W, H) => {
  const vp = M.mat4Mul(M.projectionForCamera(cam, W, H), M.viewFromPose(P.pose.flat()));
  return P.points.map((p) => M.projectToPixels(vp, p, W, H));
};

test("fixture: off-centre principal point, fx != fy: canvas == camera size gives project_points pixels", () => {
  pixelsOf(P.full, P.full.width, P.full.height).forEach(([u, v, ndcZ], i) => {
    close([u, v], [P.u[i], P.v[i]], 1e-6, `pt${i}`);
    assert.ok(ndcZ > -1 && ndcZ < 1);
  });
  // the scaled web camera (CameraInfo.scaled) on a canvas of its own size
  pixelsOf(P.web, P.web.width, P.web.height).forEach(([u, v], i) =>
    close([u, v], [P.u_web[i], P.v_web[i]], 1e-6, `web pt${i}`));
  // a symmetric perspective() would be off by the principal-point offset (regression guard)
  const sym = M.mat4Mul(M.perspective(M.verticalFov(P.full.height, P.full.fy), P.full.width / P.full.height),
    M.viewFromPose(P.pose.flat()));
  const [u0] = M.projectToPixels(sym, P.points[0], P.full.width, P.full.height);
  assert.ok(Math.abs(u0 - P.u[0]) > 1, "fixture camera must have an off-centre principal point");
});

test("fixture: canvas fit keeps the camera image (pixel-centre convention, contain)", () => {
  const { width: w, height: h } = P.full;
  const toCanvas = (s, W, H) => (i) =>
    [s * (P.u[i] + 0.5 - w / 2) + W / 2 - 0.5, s * (P.v[i] + 0.5 - h / 2) + H / 2 - 0.5];
  for (const [W, H, s] of [
    [w / 2, h / 2, 0.5], // same aspect, smaller (dpr / window size)
    [1600, h, 1], // wider canvas: vertical fit, pillar-boxed
    [w / 2, h, 0.5], // portrait / narrow canvas: width fit, whole image width visible
  ]) {
    const exp = toCanvas(s, W, H);
    pixelsOf(P.full, W, H).forEach(([u, v], i) => close([u, v], exp(i), 1e-6, `${W}x${H} pt${i}`));
    close(M.effectiveFovy(P.full, W, H), 2 * Math.atan(H / (2 * P.full.fy * s)), 1e-12);
  }
  // the web export of the same camera shows the same picture as full res (CameraInfo.scaled)
  const a = pixelsOf(P.full, 1000, 700);
  const b = pixelsOf(P.web, 1000, 700);
  a.forEach((p, i) => close(p.slice(0, 2), b[i].slice(0, 2), 1e-6, `full vs web pt${i}`));
});

test("fixture: vertex-shader unprojection (pixel centres) + world_from_cam == unproject_depth", () => {
  const U = FX.unproject;
  const pc = M.unprojectPixel(U.u, U.v, U.z, P.web.fx, P.web.fy, P.web.cx, P.web.cy);
  close(M.transformPoint(U.pose.flat(), pc), U.world, 1e-6); // python unproject_depth returns float32
});

test("advancePlayback: real-time over exported frames with gaps, loops", () => {
  const all = [0, 1, 2, 3];
  assert.deepEqual(M.advancePlayback(all, 0, 0.5), { pos: 0, acc: 0.5 });
  assert.deepEqual(M.advancePlayback(all, 0, 2.25), { pos: 2, acc: 0.25 });
  assert.deepEqual(M.advancePlayback(all, 3, 1), { pos: 0, acc: 0 }); // loop after one frame time
  const step2 = [10, 12, 14]; // --frames 10:15:2 -> each frame held for 2 capture ticks
  assert.deepEqual(M.advancePlayback(step2, 0, 1.5), { pos: 0, acc: 1.5 });
  assert.deepEqual(M.advancePlayback(step2, 0, 2), { pos: 1, acc: 0 });
  assert.deepEqual(M.advancePlayback(step2, 1, 3.5), { pos: 2, acc: 1.5 }); // last frame held 2 ticks too
  assert.deepEqual(M.advancePlayback(step2, 2, 2), { pos: 0, acc: 0 });
  assert.deepEqual(M.advancePlayback([5], 0, 9), { pos: 0, acc: 0 });
  assert.deepEqual(M.advancePlayback(all, 1, NaN), { pos: 1, acc: NaN });
});

test("manifestHref: relative / absolute / folder params, file paths rejected", () => {
  const page = "http://127.0.0.1:8000/viewer/index.html?take=x";
  assert.equal(M.manifestHref(null, page), "http://127.0.0.1:8000/captures/demo/web/manifest.json");
  assert.equal(M.manifestHref("", page), "http://127.0.0.1:8000/captures/demo/web/manifest.json");
  assert.equal(M.manifestHref("../captures/ring4/web/manifest.json", page), "http://127.0.0.1:8000/captures/ring4/web/manifest.json");
  assert.equal(M.manifestHref("/a/b/web/manifest.json", page), "http://127.0.0.1:8000/a/b/web/manifest.json");
  assert.equal(M.manifestHref("../captures/demo/web", page), "http://127.0.0.1:8000/captures/demo/web/manifest.json");
  assert.equal(M.manifestHref("../captures/demo/web/", page), "http://127.0.0.1:8000/captures/demo/web/manifest.json");
  assert.equal(M.manifestHref("..\\captures\\demo\\web\\manifest.json", page), "http://127.0.0.1:8000/captures/demo/web/manifest.json");
  assert.equal(M.manifestHref("../exports/my take/web/manifest.json", page), "http://127.0.0.1:8000/exports/my%20take/web/manifest.json");
  for (const bad of ["C:/Users/me/captures/demo/web/manifest.json", "D:\\x\\manifest.json", "file:///C:/x/manifest.json"])
    assert.throws(() => M.manifestHref(bad, page), /file-system path/);
});

test("gpuBytes: ring4 export (4 cams x 60 frames at 480x270) needs ~187 MB of textures", () => {
  const cams = Array.from({ length: 4 }, () => ({ width: 480, height: 270 }));
  assert.equal(M.gpuBytes(cams, 60), 4 * 60 * 480 * 270 * 6);
  assert.equal(Math.round(M.gpuBytes(cams, 60) / 1e6), 187);
});

test("relUrl: manifest-relative paths become URL paths that resolve to the same file", () => {
  const base = "http://127.0.0.1:8000/captures/take%20%231/web/manifest.json";
  assert.equal(M.relUrl("../bullet/inpaint/view_000.png"), "../bullet/inpaint/view_000.png");
  assert.equal(M.relUrl("cam0/000042.png"), "cam0/000042.png");
  assert.equal(new URL(M.relUrl("../bullet/set #2/v?1.png"), base).href,
    "http://127.0.0.1:8000/captures/take%20%231/bullet/set%20%232/v%3F1.png");
  assert.equal(new URL(M.relUrl("../bullet/100%/a.png"), base).pathname, "/captures/take%20%231/bullet/100%25/a.png");
});
