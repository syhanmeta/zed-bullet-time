# Unreal smoke test, runs INSIDE UnrealEditor. Two ways:
#  (a) headless check:  UnrealEditor.exe <Project>.uproject -ExecutePythonScript=<repo>/tools/ue_smoke.py
#      UE 5.8 closes the editor right after the file runs (CloseEditor): validation runs, NO screenshots.
#  (b) with screenshots: open the project, then in Output Log > Cmd:  py <repo>/tools/ue_smoke.py It builds the bullet-time sequence with
# unreal/import_bullet_time.py, validates it (asset count, glTF->UE axis mapping via mesh bounds, camera keys vs
# manifest, visibility keys), takes 4 screenshots from the sequence camera (Saved/Screenshots) and quits.
# env: BT_MANIFEST (default captures/demo/unreal/manifest.json), BT_SMOKE_REPORT, BT_SMOKE_LEVEL (must be a new path)
import importlib.util, json, os, struct, time, traceback
import unreal
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.environ.get("BT_MANIFEST") or REPO + "/captures/demo/unreal/manifest.json"
OUT = os.environ.get("BT_SMOKE_REPORT") or REPO + "/captures/ue_smoke_report.json"
report = {"steps": [], "errors": []}
def step(name, **kw):
    report["steps"].append(dict(name=name, **kw)); unreal.log("[SMOKE] %s %s" % (name, json.dumps(kw, default=str)[:400]))
def save():
    open(OUT, "w").write(json.dumps(report, indent=1, default=str))
def glb_pos_bounds(path):
    data = open(path, "rb").read(); jl = struct.unpack_from("<I", data, 12)[0]; j = json.loads(data[20:20 + jl])
    mins, maxs = [], []
    for mesh in j["meshes"]:
        for p in mesh["primitives"]:
            a = j["accessors"][p["attributes"]["POSITION"]]; mins.append(a["min"]); maxs.append(a["max"])
    return [min(m[i] for m in mins) for i in range(3)], [max(m[i] for m in maxs) for i in range(3)]
state = {"tick": 0, "t0": None, "seq": None, "cam": None, "shots": [], "done": False}
try:
    ok = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).new_level(os.environ.get("BT_SMOKE_LEVEL", "/Game/Smoke/BT_SmokeLevel"))
    step("new_level", ok=ok, engine=unreal.SystemLibrary.get_engine_version())
    spec = importlib.util.spec_from_file_location("ibt", REPO + "/unreal/import_bullet_time.py")
    ibt = importlib.util.module_from_spec(spec); spec.loader.exec_module(ibt)
    t = time.time(); summary = ibt.build(MANIFEST); step("build", seconds=round(time.time() - t, 1), summary=summary)
    m = json.load(open(MANIFEST)); plan = m["plan"]
    content = m.get("content_path") or "/Game/BulletTime/%s" % m["take"]
    assets = unreal.EditorAssetLibrary.list_assets(content, recursive=True)
    meshes = [a for a in assets if unreal.EditorAssetLibrary.find_asset_data(a).asset_class_path.asset_name == "StaticMesh"]
    step("assets", total=len(assets), static_meshes=len(meshes), manifest_frames=len(m["frames"]))
    # empirical axis check: imported mesh bounds vs GLB POSITION bounds mapped by UE = 100*(x, z, y)
    worst = 0.0; checked = 0
    for fr in m["frames"][:: max(1, len(m["frames"]) // 6)]:
        lo, hi = glb_pos_bounds(os.path.join(os.path.dirname(MANIFEST), fr["file"]))
        exp_lo = [100 * lo[0], 100 * lo[2], 100 * lo[1]]; exp_hi = [100 * hi[0], 100 * hi[2], 100 * hi[1]]
        cand = [a for a in meshes if ("%06d" % fr["capture_frame"]) in a]
        if not cand: report["errors"].append("no mesh for frame %s" % fr["capture_frame"]); continue
        sm = unreal.load_asset(cand[0]); box = sm.get_bounding_box()
        got_lo = [box.min.x, box.min.y, box.min.z]; got_hi = [box.max.x, box.max.y, box.max.z]
        worst = max(worst, max(abs(a - b) for a, b in zip(got_lo + got_hi, exp_lo + exp_hi))); checked += 1
    step("axis_mapping_bounds", frames_checked=checked, worst_abs_err_cm=round(worst, 3))
    seq = unreal.load_asset(summary["sequence"]); state["seq"] = seq
    bindings = seq.get_bindings()
    step("sequence", bindings=len(bindings), display_rate=str(seq.get_display_rate()), start=seq.get_playback_start(), end=seq.get_playback_end(),
         root_tracks=[type(tr).__name__ for tr in ibt.root_tracks(seq)])
    cam_b = [b for b in bindings if "Camera" in str(b.get_display_name())]
    errs = []
    if cam_b:
        tr = [x for x in cam_b[0].get_tracks() if "Transform" in type(x).__name__][0]
        ch = ibt.transform_channels(tr.get_sections()[0])
        keys = {k: {int(kk.get_time().frame_number.value): kk.get_value() for kk in c.get_keys()} for k, c in ch.items()}
        names = list(ch.keys())
        for p in plan[:: max(1, len(plan) // 25)]:
            f = int(p["t"]); loc = p["camera"]["location"]; rot = p["camera"]["rotation"]
            exp = dict(zip(names, list(loc) + [rot["roll"], rot["pitch"], rot["yaw"]]))
            for k, v in exp.items():
                if f in keys[k]: errs.append(abs(keys[k][f] - v) if "Rotation" not in k else abs(((keys[k][f] - v) + 180) % 360 - 180))
        step("camera_keys", channels=names[:6], keys_per_channel=len(keys[names[0]]), samples=len(errs), max_err=round(max(errs), 6) if errs else None)
    vis = [b for b in bindings if "frame" in str(b.get_display_name()).lower()]
    if vis:
        vt = vis[len(vis) // 2].get_tracks()[0]; c0 = ibt.section_channels(vt.get_sections()[0])[0]
        step("visibility_sample", binding=str(vis[len(vis) // 2].get_display_name()), track=type(vt).__name__,
             keys=[(int(k.get_time().frame_number.value), k.get_value()) for k in c0.get_keys()][:8])
    actors = [a for a in ibt.level_actors() if a.get_actor_label().startswith(summary["camera"].rsplit("_", 1)[0])]
    cams = [a for a in actors if a.get_actor_label() == summary["camera"]]
    state["cam"] = cams[0] if cams else None
    step("actors", count=len(actors), camera_found=bool(cams))
    fr_idx = [p["t"] for p in plan if p["phase"] == "freeze"]
    state["shots"] = [("pre", max(0, fr_idx[0] - 5)), ("freeze_start", fr_idx[0]), ("freeze_q1", fr_idx[len(fr_idx) // 4]), ("freeze_q3", fr_idx[3 * len(fr_idx) // 4])]
except Exception:
    report["errors"].append(traceback.format_exc())
save()
def tick(dt):
    state["tick"] += 1
    if state["t0"] is None: state["t0"] = time.time()
    el = time.time() - state["t0"]
    try:
        i = int(el // 12) - 2   # 24 s warm-up for shaders/textures, then one shot every 12 s
        if 0 <= i < len(state["shots"]) and state["cam"] is not None and not state.get("shot%d" % i):
            name, frame = state["shots"][i]
            unreal.LevelSequenceEditorBlueprintLibrary.set_current_time(int(frame))
            unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, "bt_%d_%s.png" % (i, name), camera=state["cam"])
            state["shot%d" % i] = True; step("screenshot", shot_name=name, frame=frame)
        if el > 24 + 12 * len(state["shots"]) + 10 and not state["done"]:
            state["done"] = True; save(); unreal.SystemLibrary.quit_editor()
    except Exception:
        report["errors"].append(traceback.format_exc()); state["done"] = True; save(); unreal.SystemLibrary.quit_editor()
unreal.register_slate_post_tick_callback(tick)
