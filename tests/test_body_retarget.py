"""Unit tests for bt/body_retarget.py (BODY_38 / BODY_34 / BODY_18 / MOCK_16 & solver)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from bt import body_retarget as BR
from bt.export_unreal import world_to_ue
from bt.mock_capture import SKELETON_NAMES, skeleton


def _ue_pt(x, y, z):
    """Helper: world metres (RH Y-up) -> world list, matching world_to_ue."""
    return [float(x), float(y), float(z)]


def _make_standing_world(yaw_deg=0.0, knee_bend_deg=0.0, elbow_bend_deg=0.0, arm_raise_deg=20.0):
    """Build a realistic anatomical human in world metres (RH Y-up, facing +Z before yaw)."""
    yaw = math.radians(yaw_deg)
    cy, sy = math.cos(yaw), math.sin(yaw)

    def rot(p):
        x, y, z = p
        return [cy * x + sy * z, y, -sy * x + cy * z]

    pts = {
        "pelvis": [0.0, 0.95, -3.0],
        "spine_1": [0.0, 1.07, -3.0],
        "spine_2": [0.0, 1.21, -3.0],
        "spine_3": [0.0, 1.37, -3.0],
        "neck": [0.0, 1.52, -3.0],
        "head": [0.0, 1.66, -3.0],
        "nose": [0.0, 1.66, -2.88],
        "left_eye": [0.03, 1.68, -2.90],
        "right_eye": [-0.03, 1.68, -2.90],
        "left_ear": [0.08, 1.66, -3.0],
        "right_ear": [-0.08, 1.66, -3.0],
        "left_clavicle": [0.05, 1.46, -3.0],
        "right_clavicle": [-0.05, 1.46, -3.0],
    }

    ra = math.radians(arm_raise_deg)
    eb = math.radians(elbow_bend_deg)
    kb = math.radians(knee_bend_deg)
    for sign, side in ((1.0, "left"), (-1.0, "right")):
        sh = [sign * 0.19, 1.44, -3.0]
        u_dir = [sign * math.sin(ra), -math.cos(ra), 0.0]
        el = [sh[i] + 0.28 * u_dir[i] for i in range(3)]
        # Forearm bends forward (+Z in world) around the elbow
        f_dir = [u_dir[0] * math.cos(eb), u_dir[1] * math.cos(eb), math.sin(eb)]
        wr = [el[i] + 0.27 * f_dir[i] for i in range(3)]
        ht = [wr[i] + 0.12 * f_dir[i] for i in range(3)]

        hip = [sign * 0.10, 0.93, -3.0]
        kn = [hip[0], hip[1] - 0.43, hip[2]]
        # Shin bends backward (-Z in world) around the knee
        c_dir = [0.0, -math.cos(kb), -math.sin(kb)]
        ank = [kn[i] + 0.42 * c_dir[i] for i in range(3)]
        toe = [ank[0], ank[1] - 0.06, ank[2] + 0.16]
        heel = [ank[0], ank[1] - 0.07, ank[2] - 0.04]

        pts[side + "_shoulder"] = sh
        pts[side + "_elbow"] = el
        pts[side + "_wrist"] = wr
        pts[side + "_hand"] = [wr[i] + 0.06 * f_dir[i] for i in range(3)]
        pts[side + "_handtip"] = ht
        pts[side + "_hand_middle_4"] = ht
        pts[side + "_hand_index_1"] = [wr[i] + 0.07 * f_dir[i] for i in range(3)]
        pts[side + "_hand_pinky_1"] = [wr[i] + 0.07 * f_dir[i] for i in range(3)]
        pts[side + "_hand_thumb_4"] = [wr[i] + 0.05 * f_dir[i] for i in range(3)]
        pts[side + "_thumb"] = [wr[i] + 0.05 * f_dir[i] for i in range(3)]
        pts[side + "_hip"] = hip
        pts[side + "_knee"] = kn
        pts[side + "_ankle"] = ank
        pts[side + "_foot"] = toe
        pts[side + "_big_toe"] = toe
        pts[side + "_small_toe"] = [toe[0] + sign * 0.03, toe[1], toe[2] - 0.01]
        pts[side + "_heel"] = heel

    # Apply yaw around pivot (0, 0, -3)
    piv = [0.0, 0.0, -3.0]
    out = {}
    for k, v in pts.items():
        rel = [v[i] - piv[i] for i in range(3)]
        rr = rot(rel)
        out[k] = [rr[i] + piv[i] for i in range(3)]
    out["naval_spine"] = out["spine_1"]
    out["chest_spine"] = out["spine_3"]
    out["chest"] = out["spine_2"]
    return out


def _pack_format(pts, fmt):
    names = BR.FORMAT_JOINT_NAMES[fmt]
    if fmt == "MOCK_16":
        alias = {"left_hand": "left_wrist", "right_hand": "right_wrist",
                 "left_foot": "left_ankle", "right_foot": "right_ankle"}
        return [pts[alias.get(n, n)] for n in names], list(names)
    return [pts[n] for n in names], list(names)


def _real_manny_subset_rest_pose():
    """Exact bone transforms from UE 5.8.4 SKM_Manny_Simple (Y-forward, X-left, +-X aim)."""
    # Directly captured from UE 5.8.4 SkeletonModifier on /ZEDLiveLink/Assets/Mannequin/Mesh/Manny/SKM_Manny_Simple
    data = [
        ("root", None, [0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]),
        ("pelvis", "root", [0.0, 2.281, 95.897], [-0.0224, 0.7068, 0.0224, -0.7068]),
        ("spine_01", "pelvis", [3.677, 0.0, 0.0], [0.0, 0.0, -0.1258, -0.9921]),
        ("spine_02", "spine_01", [6.795, 0.0, 0.0], [0.0, 0.0, 0.0302, -0.9995]),
        ("spine_03", "spine_02", [7.238, 0.0, 0.0], [0.0, 0.0, 0.0954, -0.9954]),
        ("spine_04", "spine_03", [8.524, 0.0, 0.0], [0.0, 0.0, 0.0512, -0.9987]),
        ("spine_05", "spine_04", [19.44, 0.0, 0.0], [0.0, 0.0, 0.0059, -1.0]),
        ("neck_01", "spine_05", [11.888, 0.0, 0.0], [0.0, 0.0, -0.2073, -0.9783]),
        ("neck_02", "neck_01", [5.11, 0.0, 0.0], [0.0, 0.0, 0.0167, -0.9999]),
        ("head", "neck_02", [4.913, 0.0, 0.0], [0.0, 0.0, 0.1035, -0.9946]),
        ("clavicle_l", "spine_05", [5.516, -1.315, -1.428], [0.0833, -0.7546, -0.0413, -0.6496]),
        ("upperarm_l", "clavicle_l", [17.81, 0.0, 0.0], [-0.0199, -0.3917, -0.0202, -0.9196]),
        ("lowerarm_l", "upperarm_l", [27.771, 0.0, 0.0], [0.0, 0.0, -0.3336, -0.9427]),
        ("hand_l", "lowerarm_l", [27.251, 0.0, 0.0], [-0.5576, -0.0017, 0.0206, -0.8299]),
        ("middle_metacarpal_l", "hand_l", [3.376, 0.754, -0.183], [-0.0373, 0.0004, -0.0203, -0.9991]),
        ("clavicle_r", "spine_05", [5.516, -1.315, 1.428], [0.7546, 0.0833, -0.6496, 0.0413]),
        ("upperarm_r", "clavicle_r", [-17.81, 0.0, 0.0], [-0.0199, -0.3917, -0.0202, -0.9196]),
        ("lowerarm_r", "upperarm_r", [-27.771, 0.0, 0.0], [0.0, 0.0, -0.3336, -0.9427]),
        ("hand_r", "lowerarm_r", [-27.251, 0.0, 0.0], [-0.5576, -0.0017, 0.0206, -0.8299]),
        ("middle_metacarpal_r", "hand_r", [-3.376, -0.754, 0.183], [-0.0373, 0.0004, -0.0203, -0.9991]),
        ("thigh_l", "pelvis", [-2.366, 0.11, -9.969], [0.0724, 0.0295, -0.029, -0.9965]),
        ("calf_l", "thigh_l", [-43.341, 0.0, 0.0], [0.0, 0.0, -0.0437, -0.999]),
        ("foot_l", "calf_l", [-42.218, 0.0, 0.0], [-0.0007, -0.0269, 0.0232, -0.9994]),
        ("ball_l", "foot_l", [-7.009, 15.238, 0.539], [0.0, 0.0, -0.7071, -0.7071]),
        ("thigh_r", "pelvis", [-2.366, 0.119, 9.969], [0.0295, -0.0724, 0.9965, -0.029]),
        ("calf_r", "thigh_r", [43.341, 0.0, 0.0], [0.0, 0.0, -0.0437, -0.999]),
        ("foot_r", "calf_r", [42.218, 0.0, 0.0], [-0.0007, -0.0269, 0.0232, -0.9994]),
        ("ball_r", "foot_r", [7.009, -15.238, -0.539], [0.0, 0.0, -0.7071, -0.7071]),
    ]
    return {
        "order": [r[0] for r in data],
        "parents": {r[0]: r[1] for r in data},
        "local": {r[0]: {"t": r[2], "q": r[3]} for r in data},
    }


def _real_zed_manny_subset_rest_pose():
    """Exact bone transforms from UE 5.8.4 SKM_ZED_Manny (Mixamo names, X-forward, +Z aim)."""
    data = [
        ("Hips", None, [3.582, 0.0, 101.259], [0.0, 0.0, 0.0, 1.0]),
        ("Spine", "Hips", [-1.36, 0.0, 9.978], [0.0, 0.0677, 0.0, -0.9977]),
        ("Spine1", "Spine", [0.0, 0.0, 11.749], [0.0, 0.0, 0.0, -1.0]),
        ("Spine2", "Spine1", [0.0, 0.0, 13.427], [0.0, 0.0, 0.0, -1.0]),
        ("Neck", "Spine2", [0.0, 0.0, 15.106], [0.0, -0.0677, 0.0, -0.9977]),
        ("Head", "Neck", [2.065, 0.0, 5.997], [0.0, 0.0, 0.0, -1.0]),
        ("LeftShoulder", "Spine2", [-0.278, -6.858, 13.124], [0.5774, 0.5543, -0.4325, 0.415]),
        ("LeftArm", "LeftShoulder", [0.0, 0.0, 14.202], [0.0415, 0.1217, -0.0051, -0.9917]),
        ("LeftForeArm", "LeftArm", [0.0, 0.0, 23.551], [-0.0027, 0.0537, 0.0001, -0.9986]),
        ("LeftHand", "LeftForeArm", [0.0, 0.0, 29.414], [-0.0453, -0.0577, 0.0746, -0.9945]),
        ("LeftHandMiddle1", "LeftHand", [-0.32, 1.042, 10.548], [0.029, 0.1447, -0.0042, -0.989]),
        ("RightShoulder", "Spine2", [-0.263, 6.858, 13.122], [0.5769, -0.555, -0.432, -0.4154]),
        ("RightArm", "RightShoulder", [0.0, 0.0, 14.202], [-0.0398, 0.122, 0.0049, -0.9917]),
        ("RightForeArm", "RightArm", [0.0, 0.0, 23.55], [0.0021, 0.0536, -0.0001, -0.9986]),
        ("RightHand", "RightForeArm", [0.0, 0.0, 29.414], [0.0488, -0.0538, -0.0718, -0.9948]),
        ("RightHandMiddle1", "RightHand", [-0.32, -1.042, 10.548], [-0.029, 0.1447, 0.0042, -0.989]),
        ("LeftUpLeg", "Hips", [-0.215, -10.19, -5.554], [0.9997, 0.0, -0.001, 0.0244]),
        ("LeftLeg", "LeftUpLeg", [0.0, 0.0, 43.486], [-0.0024, 0.044, 0.0001, -0.999]),
        ("LeftFoot", "LeftLeg", [0.001, 0.0, 41.421], [0.0136, -0.5007, -0.0235, -0.8652]),
        ("LeftToeBase", "LeftFoot", [-0.001, 0.0, 17.679], [0.0107, -0.2931, -0.0348, -0.9554]),
        ("RightUpLeg", "Hips", [-0.259, 10.19, -5.554], [0.9997, 0.0, 0.0008, -0.0244]),
        ("RightLeg", "RightUpLeg", [0.0, 0.0, 43.481], [0.0024, 0.0468, -0.0001, -0.9989]),
        ("RightFoot", "RightLeg", [-0.001, 0.0, 41.425], [-0.0136, -0.5024, 0.0233, -0.8642]),
        ("RightToeBase", "RightFoot", [0.0, 0.0, 17.726], [-0.0105, -0.2923, 0.0344, -0.9556]),
    ]
    return {
        "order": [r[0] for r in data],
        "parents": {r[0]: r[1] for r in data},
        "local": {r[0]: {"t": r[2], "q": r[3]} for r in data},
    }


# ----------------------------------------------------------- quaternion tests
def test_quaternion_math_identities():
    # Shortest arc on identical, orthogonal, arbitrary, and 180-degree antiparallel vectors
    for v_from, v_to in [
        ([1, 0, 0], [1, 0, 0]),
        ([1, 0, 0], [0, 1, 0]),
        ([0, 0, 1], [0, 0, -1]),
        ([1, 0, 0], [-1, 0, 0]),
        ([0.3, -0.5, 0.8], [-0.7, 0.2, 0.6]),
    ]:
        q = BR.quat_from_two_vectors(v_from, v_to)
        assert math.isclose(math.sqrt(sum(c * c for c in q)), 1.0, abs_tol=1e-6)
        u_from = np.array(v_from, float)
        u_from /= np.linalg.norm(u_from)
        u_to = np.array(v_to, float)
        u_to /= np.linalg.norm(u_to)
        got = np.array(BR.quat_rotate(q, u_from))
        assert np.allclose(got, u_to, atol=1e-6)

    # Basis matrix -> quaternion reproduces all three basis axes
    col_x = (0.0, -1.0, 0.0)
    col_y = (1.0, 0.0, 0.0)
    col_z = (0.0, 0.0, 1.0)
    q_b = BR.quat_from_basis(col_x, col_y, col_z)
    assert np.allclose(BR.quat_rotate(q_b, (1, 0, 0)), col_x, atol=1e-6)
    assert np.allclose(BR.quat_rotate(q_b, (0, 1, 0)), col_y, atol=1e-6)
    assert np.allclose(BR.quat_rotate(q_b, (0, 0, 1)), col_z, atol=1e-6)


# ------------------------------------------------------ format mapping tests
@pytest.mark.parametrize("fmt,expected_count", [
    ("BODY_38", 18),
    ("BODY_34", 18),
    ("BODY_18", 14),  # no distal hands or toes beyond wrist/ankle
    ("MOCK_16", 14),  # no distal hands or toes beyond wrist/ankle
])
def test_retarget_all_formats_standing(fmt, expected_count):
    pts = _make_standing_world(yaw_deg=0.0, knee_bend_deg=35.0, elbow_bend_deg=45.0)
    kps, names = _pack_format(pts, fmt)

    rf = BR.retarget_frame(kps, fmt, names=names, in_ue_cm=False)
    assert rf is not None
    assert np.allclose(rf["pelvis_ue"], world_to_ue(pts["pelvis"]), atol=2.5)
    assert np.allclose(rf["torso_up_ue"], [0.0, 0.0, 1.0], atol=1e-3)
    assert np.allclose(rf["torso_fwd_ue"], [0.0, 1.0, 0.0], atol=1e-3)
    assert math.isclose(math.sqrt(sum(c * c for c in rf["pelvis_rot_ue"])), 1.0, abs_tol=1e-5)

    bdirs = rf["bone_dirs"]
    assert len(bdirs) == expected_count
    for bname, bd in bdirs.items():
        assert bname in BR.CANONICAL_BONES
        assert math.isclose(np.linalg.norm(bd["dir_ue"]), 1.0, abs_tol=1e-4)
        assert bd["length_cm"] > 1.0
        if bd["hint_ue"] is not None:
            assert math.isclose(np.linalg.norm(bd["hint_ue"]), 1.0, abs_tol=1e-4)

    # Also works without names (format-index fallback) and with placeholder names KP0..
    rf_nonames = BR.retarget_frame(kps, fmt, names=None, in_ue_cm=False)
    assert rf_nonames["bone_dirs"].keys() == rf["bone_dirs"].keys()
    rf_placeholder = BR.retarget_frame(kps, fmt, names=["kp%d" % i for i in range(len(kps))], in_ue_cm=False)
    assert rf_placeholder["bone_dirs"].keys() == rf["bone_dirs"].keys()


def test_retarget_missing_joints_and_frames_carry_over():
    pts0 = _make_standing_world(yaw_deg=0.0, elbow_bend_deg=30.0)
    pts1 = _make_standing_world(yaw_deg=20.0, elbow_bend_deg=60.0)
    kps0, names = _pack_format(pts0, "BODY_38")
    kps1, _ = _pack_format(pts1, "BODY_38")

    # Drop left_elbow (index 14) with None and right_knee (index 21) with NaN on frame 2
    kps1_damaged = list(kps1)
    kps1_damaged[14] = None
    kps1_damaged[21] = [float("nan"), 0.5, -3.0]

    frames = {
        "0": [None] * 38,       # leading missing frame -> back-filled from frame 1
        "1": kps0,
        "2": kps1_damaged,      # missing elbow/knee -> carried from frame 1
        "3": [None] * 38,       # trailing missing frame -> carried from frame 2
    }
    res = BR.retarget_frames(frames, "BODY_38", names=names, in_ue_cm=False)
    assert res["format"] == "BODY_38"
    assert res["skeleton_target"] == "UE5_Mannequin"
    assert res["bones"] == list(BR.CANONICAL_BONES)
    assert set(res["frames"].keys()) == {"0", "1", "2", "3"}

    # Frame 0 back-filled cleanly from frame 1
    assert res["frames"]["0"]["pelvis_ue"] == res["frames"]["1"]["pelvis_ue"]
    # Frame 2 kept updated pelvis/torso from pts1, carried missing upperarm_l/calf_r from frame 1
    assert res["frames"]["2"]["bone_dirs"]["upperarm_l"] == res["frames"]["1"]["bone_dirs"]["upperarm_l"]
    assert res["frames"]["2"]["bone_dirs"]["calf_r"] == res["frames"]["1"]["bone_dirs"]["calf_r"]
    assert res["frames"]["2"]["torso_fwd_ue"] != res["frames"]["1"]["torso_fwd_ue"]
    # Frame 3 carried entire pose from frame 2
    assert res["frames"]["3"]["pelvis_ue"] == res["frames"]["2"]["pelvis_ue"]


# -------------------------------------------- solver & FK verification tests
@pytest.mark.parametrize("skeleton_name,rest_factory", [
    ("SKM_Manny_Simple", _real_manny_subset_rest_pose),
    ("SKM_ZED_Manny", _real_zed_manny_subset_rest_pose),
])
@pytest.mark.parametrize("yaw_deg,knee_deg,elbow_deg,arm_deg", [
    (0.0, 0.0, 0.0, 20.0),
    (35.0, 45.0, 60.0, 75.0),
    (-90.0, 70.0, 90.0, 140.0),
    (180.0, 25.0, 40.0, 110.0),
])
def test_solve_bone_rotations_fk_matches_all_skeletons(skeleton_name, rest_factory, yaw_deg, knee_deg, elbow_deg, arm_deg):
    rest_pose = rest_factory()
    cache = BR.prepare_rest_cache(rest_pose)
    assert len(cache["bone_map"]) == 18

    pts = _make_standing_world(yaw_deg=yaw_deg, knee_bend_deg=knee_deg, elbow_bend_deg=elbow_deg, arm_raise_deg=arm_deg)
    kps, names = _pack_format(pts, "BODY_38")
    rf = BR.retarget_frame(kps, "BODY_38", names=names, in_ue_cm=False)

    anchor = BR.compute_anchor_ue(rf["pelvis_ue"], rest_pose, rest_cache=cache)
    solved = BR.solve_bone_rotations(rf, rest_pose, anchor_ue=anchor, rest_cache=cache)
    fk = BR.forward_kinematics(solved, rest_pose)

    # 1. Pelvis world position matches pelvis_ue with zero double-counting
    pel_b = cache["bone_map"]["pelvis"]
    pel_world = [fk[pel_b]["t"][i] + anchor[i] for i in range(3)]
    assert np.allclose(pel_world, rf["pelvis_ue"], atol=1e-3), (skeleton_name, pel_world, rf["pelvis_ue"])

    # 2. Every limb & spine bone's FK aim vector matches dir_ue to < 0.1 degrees!
    limb_pairs = [
        ("upperarm_l", "lowerarm_l"), ("lowerarm_l", "hand_l"),
        ("upperarm_r", "lowerarm_r"), ("lowerarm_r", "hand_r"),
        ("thigh_l", "calf_l"), ("calf_l", "foot_l"),
        ("thigh_r", "calf_r"), ("calf_r", "foot_r"),
    ]
    for canon, child_canon in limb_pairs:
        ab = cache["bone_map"][canon]
        cb = cache["bone_map"][child_canon]
        actual = np.array(fk[cb]["t"]) - np.array(fk[ab]["t"])
        actual /= np.linalg.norm(actual)
        target = np.array(rf["bone_dirs"][canon]["dir_ue"])
        dot = float(np.clip(np.dot(actual, target), -1.0, 1.0))
        err_deg = math.degrees(math.acos(dot))
        assert err_deg < 0.1, "%s %s aim error %.3f deg" % (skeleton_name, canon, err_deg)

    # 3. Every solved quaternion is unit length
    for b, tr in solved.items():
        assert math.isclose(np.linalg.norm(tr["q"]), 1.0, abs_tol=1e-5), b


def test_solve_mock16_sequence_quaternion_continuity():
    rest_pose = _real_manny_subset_rest_pose()
    cache = BR.prepare_rest_cache(rest_pose)
    rframes = [BR.retarget_frame(skeleton(i / 30.0, 2.0), "MOCK_16", names=SKELETON_NAMES, in_ue_cm=False)
               for i in range(30)]
    anchor = BR.compute_anchor_ue(rframes[0]["pelvis_ue"], rest_pose, rest_cache=cache)

    prev = {}
    max_pelvis_z = -1e9
    min_pelvis_z = 1e9
    for rf in rframes:
        solved = BR.solve_bone_rotations(rf, rest_pose, anchor_ue=anchor, prev_quats=prev, rest_cache=cache)
        for b, tr in solved.items():
            if b in prev:
                dot = sum(tr["q"][k] * prev[b][k] for k in range(4))
                assert dot >= 0.0, "hemisphere flip on bone %s" % b
            prev[b] = tr["q"]
        fk = BR.forward_kinematics(solved, rest_pose)
        pel_b = cache["bone_map"]["pelvis"]
        max_pelvis_z = max(max_pelvis_z, fk[pel_b]["t"][2])
        min_pelvis_z = min(min_pelvis_z, fk[pel_b]["t"][2])
    # Jump lifts pelvis by ~45 cm
    assert max_pelvis_z - min_pelvis_z > 40.0
