"""Body skeleton retargeting: ZED (BODY_38 / BODY_34 / BODY_18) & MOCK_16 -> UE5 Mannequin.

Converts world-space (metres, RH Y-up) or UE-space (cm, LH Z-up) keypoints into
skeleton-independent per-frame UE5 Mannequin retarget data:

  * ``pelvis_ue``: pelvis position in UE centimetres (``world_to_ue``)
  * ``pelvis_rot_ue``: canonical UE pelvis orientation quaternion ``[x, y, z, w]``
  * ``torso_fwd_ue`` / ``torso_up_ue``: unit torso forward & up vectors in UE space
  * ``bone_dirs``: per-bone UE aim unit vector ``dir_ue``, pole/twist hint ``hint_ue``,
    and segment length ``length_cm``.

Also provides pure-Python ``solve_bone_rotations(retarget_frame, rest_pose, ...)``
(zero numpy dependency, directly importable inside Unreal Engine's embedded Python)
which queries any target skeleton's actual rest-pose hierarchy and solves local bone
quaternions + pelvis translation via shortest-arc swing + hint-stabilized twist.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

SKELETON_TARGET = "UE5_Mannequin"

# Canonical 18 UE5 Mannequin bones in topological (parent-before-child) order.
CANONICAL_BONES: Tuple[str, ...] = (
    "pelvis",
    "spine_01",
    "spine_02",
    "spine_03",
    "neck_01",
    "head",
    "upperarm_l",
    "lowerarm_l",
    "hand_l",
    "upperarm_r",
    "lowerarm_r",
    "hand_r",
    "thigh_l",
    "calf_l",
    "foot_l",
    "thigh_r",
    "calf_r",
    "foot_r",
)

# Official ZED SDK keypoint orderings (verified against ZEDSkeletonRetarget.h & pyzed sl.pyx)
# plus synthetic MOCK_16 (bt/mock_capture.py).
BODY_38_NAMES: Tuple[str, ...] = (
    "pelvis", "spine_1", "spine_2", "spine_3", "neck",
    "nose", "left_eye", "right_eye", "left_ear", "right_ear",
    "left_clavicle", "right_clavicle",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist",
    "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle",
    "left_big_toe", "right_big_toe", "left_small_toe", "right_small_toe", "left_heel", "right_heel",
    "left_hand_thumb_4", "right_hand_thumb_4", "left_hand_index_1", "right_hand_index_1",
    "left_hand_middle_4", "right_hand_middle_4", "left_hand_pinky_1", "right_hand_pinky_1",
)

BODY_34_NAMES: Tuple[str, ...] = (
    "pelvis", "naval_spine", "chest_spine", "neck",
    "left_clavicle", "left_shoulder", "left_elbow", "left_wrist", "left_hand", "left_handtip", "left_thumb",
    "right_clavicle", "right_shoulder", "right_elbow", "right_wrist", "right_hand", "right_handtip", "right_thumb",
    "left_hip", "left_knee", "left_ankle", "left_foot",
    "right_hip", "right_knee", "right_ankle", "right_foot",
    "head", "nose", "left_eye", "left_ear", "right_eye", "right_ear", "left_heel", "right_heel",
)

BODY_18_NAMES: Tuple[str, ...] = (
    "nose", "neck",
    "right_shoulder", "right_elbow", "right_wrist",
    "left_shoulder", "left_elbow", "left_wrist",
    "right_hip", "right_knee", "right_ankle",
    "left_hip", "left_knee", "left_ankle",
    "right_eye", "left_eye", "right_ear", "left_ear",
)

MOCK_16_NAMES: Tuple[str, ...] = (
    "pelvis", "chest", "neck", "head",
    "left_shoulder", "left_elbow", "left_hand",
    "right_shoulder", "right_elbow", "right_hand",
    "left_hip", "left_knee", "left_foot",
    "right_hip", "right_knee", "right_foot",
)

FORMAT_JOINT_NAMES: Dict[str, Tuple[str, ...]] = {
    "BODY_38": BODY_38_NAMES,
    "BODY_34": BODY_34_NAMES,
    "BODY_18": BODY_18_NAMES,
    "MOCK_16": MOCK_16_NAMES,
}

# Target skeleton bone name aliases: UE5 Mannequin (SK_Mannequin) and Mixamo / SKM_ZED_Manny.
BONE_ALIASES: Dict[str, Tuple[str, ...]] = {
    "pelvis": ("pelvis", "Hips", "hips"),
    "spine_01": ("spine_01", "Spine", "spine"),
    "spine_02": ("spine_02", "Spine1", "spine1"),
    "spine_03": ("spine_03", "Spine2", "spine2"),
    "neck_01": ("neck_01", "Neck", "neck"),
    "head": ("head", "Head"),
    "upperarm_l": ("upperarm_l", "LeftArm"),
    "lowerarm_l": ("lowerarm_l", "LeftForeArm"),
    "hand_l": ("hand_l", "LeftHand"),
    "upperarm_r": ("upperarm_r", "RightArm"),
    "lowerarm_r": ("lowerarm_r", "RightForeArm"),
    "hand_r": ("hand_r", "RightHand"),
    "thigh_l": ("thigh_l", "LeftUpLeg"),
    "calf_l": ("calf_l", "LeftLeg"),
    "foot_l": ("foot_l", "LeftFoot"),
    "thigh_r": ("thigh_r", "RightUpLeg"),
    "calf_r": ("calf_r", "RightLeg"),
    "foot_r": ("foot_r", "RightFoot"),
}

# Preferred child bone(s) used to determine each canonical bone's rest-pose aim vector.
REST_AIM_CHILDREN: Dict[str, Tuple[str, ...]] = {
    "pelvis": ("spine_01", "Spine"),
    "spine_01": ("spine_02", "Spine1"),
    "spine_02": ("spine_03", "Spine2"),
    "spine_03": ("spine_04", "spine_05", "neck_01", "Neck"),
    "neck_01": ("neck_02", "head", "Head"),
    "upperarm_l": ("lowerarm_l", "LeftForeArm"),
    "lowerarm_l": ("hand_l", "LeftHand"),
    "hand_l": ("middle_metacarpal_l", "middle_01_l", "LeftHandMiddle1"),
    "upperarm_r": ("lowerarm_r", "RightForeArm"),
    "lowerarm_r": ("hand_r", "RightHand"),
    "hand_r": ("middle_metacarpal_r", "middle_01_r", "RightHandMiddle1"),
    "thigh_l": ("calf_l", "LeftLeg"),
    "calf_l": ("foot_l", "LeftFoot"),
    "foot_l": ("ball_l", "LeftToeBase"),
    "thigh_r": ("calf_r", "RightLeg"),
    "calf_r": ("foot_r", "RightFoot"),
    "foot_r": ("ball_r", "RightToeBase"),
}

# Bones whose twist around the aim axis is stabilized using hint_ue.
# Hinge child joints (lowerarm_*, calf_*) and terminal hands use pure swing from
# their parent's solved orientation, avoiding twist singularities on straight limbs.
TWIST_STABILIZED_BONES = frozenset((
    "spine_01", "spine_02", "spine_03", "neck_01", "head",
    "upperarm_l", "upperarm_r", "thigh_l", "thigh_r", "foot_l", "foot_r",
))

_EPS = 1e-8
_BEND_SIN_THRESHOLD = math.sin(math.radians(15.0))


# ------------------------------------------------------ pure-Python 3D math
def world_to_ue_point(p: Sequence[float]) -> Tuple[float, float, float]:
    """Single world/glTF point (m, RH Y-up) -> UE cm (LH Z-up): 100 * (x, z, y)."""
    return (100.0 * float(p[0]), 100.0 * float(p[2]), 100.0 * float(p[1]))


def _is_valid_point(p: Any) -> bool:
    if p is None:
        return False
    try:
        if len(p) < 3:
            return False
        x, y, z = float(p[0]), float(p[1]), float(p[2])
    except (TypeError, ValueError, IndexError):
        return False
    return math.isfinite(x) and math.isfinite(y) and math.isfinite(z)


def _as_vec(p: Sequence[float]) -> Tuple[float, float, float]:
    return (float(p[0]), float(p[1]), float(p[2]))


def _vadd(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _vsub(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vscale(a: Tuple[float, float, float], s: float) -> Tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def _vlerp(a: Tuple[float, float, float], b: Tuple[float, float, float], t: float) -> Tuple[float, float, float]:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def _vdot(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vcross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _vnorm(a: Tuple[float, float, float]) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _vunit(a: Tuple[float, float, float]) -> Optional[Tuple[float, float, float]]:
    n = _vnorm(a)
    if n <= _EPS:
        return None
    inv = 1.0 / n
    return (a[0] * inv, a[1] * inv, a[2] * inv)


def _perp(v: Tuple[float, float, float], axis_unit: Tuple[float, float, float]) -> Tuple[float, float, float]:
    d = _vdot(v, axis_unit)
    return (v[0] - d * axis_unit[0], v[1] - d * axis_unit[1], v[2] - d * axis_unit[2])


def _round_vec(v: Sequence[float], digits: int = 5) -> List[float]:
    return [round(float(v[0]), digits), round(float(v[1]), digits), round(float(v[2]), digits)]


def _round_quat(q: Sequence[float], digits: int = 6) -> List[float]:
    return [round(float(q[0]), digits), round(float(q[1]), digits),
            round(float(q[2]), digits), round(float(q[3]), digits)]


# ---------------------------------------------------------- quaternion math
# Quaternions are [x, y, z, w] using standard Hamilton multiplication, verified
# empirically against UE 5.8.4 SkeletonModifier local/global transforms:
#   q_global[child] = quat_mul(q_global[parent], q_local[child])
#   t_global[child] = t_global[parent] + quat_rotate(q_global[parent], t_local[child])
def quat_norm(q: Sequence[float]) -> Tuple[float, float, float, float]:
    x, y, z, w = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n <= _EPS:
        return (0.0, 0.0, 0.0, 1.0)
    inv = 1.0 / n
    return (x * inv, y * inv, z * inv, w * inv)


def quat_conj(q: Sequence[float]) -> Tuple[float, float, float, float]:
    return (-float(q[0]), -float(q[1]), -float(q[2]), float(q[3]))


def quat_mul(q1: Sequence[float], q2: Sequence[float]) -> Tuple[float, float, float, float]:
    x1, y1, z1, w1 = float(q1[0]), float(q1[1]), float(q1[2]), float(q1[3])
    x2, y2, z2, w2 = float(q2[0]), float(q2[1]), float(q2[2]), float(q2[3])
    return (
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
    )


def quat_rotate(q: Sequence[float], v: Sequence[float]) -> Tuple[float, float, float]:
    qx, qy, qz, qw = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    vx, vy, vz = float(v[0]), float(v[1]), float(v[2])
    # t = 2 * cross(q.xyz, v)
    tx = 2.0 * (qy * vz - qz * vy)
    ty = 2.0 * (qz * vx - qx * vz)
    tz = 2.0 * (qx * vy - qy * vx)
    # v' = v + qw * t + cross(q.xyz, t)
    return (
        vx + qw * tx + (qy * tz - qz * ty),
        vy + qw * ty + (qz * tx - qx * tz),
        vz + qw * tz + (qx * ty - qy * tx),
    )


def quat_from_axis_angle(axis: Sequence[float], angle_rad: float) -> Tuple[float, float, float, float]:
    u = _vunit(_as_vec(axis))
    if u is None or abs(angle_rad) <= _EPS:
        return (0.0, 0.0, 0.0, 1.0)
    half = 0.5 * float(angle_rad)
    s = math.sin(half)
    return quat_norm((u[0] * s, u[1] * s, u[2] * s, math.cos(half)))


def quat_from_two_vectors(v_from: Sequence[float], v_to: Sequence[float]) -> Tuple[float, float, float, float]:
    """Shortest-arc unit quaternion mapping unit(v_from) -> unit(v_to)."""
    u = _vunit(_as_vec(v_from))
    v = _vunit(_as_vec(v_to))
    if u is None or v is None:
        return (0.0, 0.0, 0.0, 1.0)
    d = _vdot(u, v)
    if d >= 1.0 - 1e-7:
        return (0.0, 0.0, 0.0, 1.0)
    if d <= -1.0 + 1e-7:
        # 180-degree rotation around any deterministic axis orthogonal to u
        ref = (1.0, 0.0, 0.0) if abs(u[0]) < 0.9 else (0.0, 1.0, 0.0)
        axis = _vunit(_vcross(u, ref))
        return (axis[0], axis[1], axis[2], 0.0)
    c = _vcross(u, v)
    return quat_norm((c[0], c[1], c[2], 1.0 + d))


def quat_from_basis(col_x: Sequence[float], col_y: Sequence[float],
                    col_z: Sequence[float]) -> Tuple[float, float, float, float]:
    """Unit quaternion [x, y, z, w] for a 3x3 right-handed rotation matrix with columns (col_x, col_y, col_z)."""
    m00, m10, m20 = float(col_x[0]), float(col_x[1]), float(col_x[2])
    m01, m11, m21 = float(col_y[0]), float(col_y[1]), float(col_y[2])
    m02, m12, m22 = float(col_z[0]), float(col_z[1]), float(col_z[2])
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = 2.0 * math.sqrt(tr + 1.0)
        w = 0.25 * s
        x = (m21 - m12) / s
        y = (m02 - m20) / s
        z = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = 2.0 * math.sqrt(max(1e-12, 1.0 + m00 - m11 - m22))
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = 2.0 * math.sqrt(max(1e-12, 1.0 + m11 - m00 - m22))
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = 2.0 * math.sqrt(max(1e-12, 1.0 + m22 - m00 - m11))
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s
    return quat_norm((x, y, z, w))


def _mat3_mul_bt(a_cols: Tuple[Tuple[float, float, float], ...],
                 b_cols: Tuple[Tuple[float, float, float], ...]) -> Tuple[Tuple[float, float, float], ...]:
    """Compute A @ B^T where A and B are given as 3-tuples of column vectors. Returns 3 columns."""
    # (A @ B^T)_{i,j} = sum_k A_{i,k} * B_{j,k}
    cols = []
    for j in range(3):
        col = []
        for i in range(3):
            col.append(a_cols[0][i] * b_cols[0][j] + a_cols[1][i] * b_cols[1][j] + a_cols[2][i] * b_cols[2][j])
        cols.append((col[0], col[1], col[2]))
    return (cols[0], cols[1], cols[2])


# -------------------------------------------- keypoint normalization (Part A)
_NAME_ALIASES: Dict[str, str] = {
    "navel_spine": "naval_spine",
    "spine1": "spine_1",
    "spine2": "spine_2",
    "spine3": "spine_3",
    "mid_hip": "pelvis",
    "hip": "pelvis",
    "hips": "pelvis",
}


def _recognized_names(names: Optional[Sequence[Any]]) -> bool:
    if not names:
        return False
    low = {str(n).strip().lower() for n in names if n is not None}
    markers = {"pelvis", "neck", "left_shoulder", "right_shoulder", "left_hip", "right_hip", "nose"}
    return bool(low & markers)


def _normalize_landmarks(keypoints: Sequence[Any], fmt: Optional[str],
                         names: Optional[Sequence[Any]] = None,
                         in_ue_cm: bool = False) -> Dict[str, Tuple[float, float, float]]:
    """Map raw keypoints (world m or UE cm) to unified semantic UE-cm landmarks."""
    fmt_key = str(fmt or "").upper()
    if _recognized_names(names):
        src_names: Sequence[str] = [str(n).strip().lower() for n in (names or [])]
    elif fmt_key in FORMAT_JOINT_NAMES:
        src_names = FORMAT_JOINT_NAMES[fmt_key]
    else:
        src_names = [str(n).strip().lower() for n in (names or [])]

    raw: Dict[str, Tuple[float, float, float]] = {}
    for idx, name in enumerate(src_names):
        if idx >= len(keypoints):
            break
        kp = keypoints[idx]
        if not _is_valid_point(kp):
            continue
        canon_name = _NAME_ALIASES.get(name, name)
        raw[canon_name] = _as_vec(kp) if in_ue_cm else world_to_ue_point(kp)

    lm: Dict[str, Tuple[float, float, float]] = dict(raw)

    # Synthesize pelvis if missing (BODY_18 has no pelvis keypoint)
    if "pelvis" not in lm and "left_hip" in lm and "right_hip" in lm:
        lm["pelvis"] = _vlerp(lm["left_hip"], lm["right_hip"], 0.5)

    # Synthesize neck if missing
    if "neck" not in lm and "left_shoulder" in lm and "right_shoulder" in lm:
        lm["neck"] = _vlerp(lm["left_shoulder"], lm["right_shoulder"], 0.5)

    # Spine chain normalization across BODY_38 / BODY_34 / MOCK_16 / BODY_18
    pelvis = lm.get("pelvis")
    neck = lm.get("neck")
    if "spine_1" not in lm:
        if "naval_spine" in lm:
            lm["spine_1"] = lm["naval_spine"]
        elif pelvis is not None and "chest" in lm:
            lm["spine_1"] = _vlerp(pelvis, lm["chest"], 0.35)
        elif pelvis is not None and neck is not None:
            lm["spine_1"] = _vlerp(pelvis, neck, 0.25)

    if "spine_2" not in lm:
        if "naval_spine" in lm and "chest_spine" in lm:
            lm["spine_2"] = _vlerp(lm["naval_spine"], lm["chest_spine"], 0.5)
        elif "chest" in lm:
            lm["spine_2"] = lm["chest"]
        elif "chest_spine" in lm:
            lm["spine_2"] = lm["chest_spine"]
        elif pelvis is not None and neck is not None:
            lm["spine_2"] = _vlerp(pelvis, neck, 0.55)

    if "spine_3" not in lm:
        if "chest_spine" in lm:
            lm["spine_3"] = lm["chest_spine"]
        elif "chest" in lm and neck is not None:
            lm["spine_3"] = _vlerp(lm["chest"], neck, 0.5)
        elif pelvis is not None and neck is not None:
            lm["spine_3"] = _vlerp(pelvis, neck, 0.80)

    # Head center (BODY_38 and BODY_18 have nose/eyes/ears rather than a 'head' joint)
    if "head" not in lm:
        if "left_ear" in lm and "right_ear" in lm:
            lm["head"] = _vlerp(lm["left_ear"], lm["right_ear"], 0.5)
        elif "left_eye" in lm and "right_eye" in lm:
            lm["head"] = _vlerp(lm["left_eye"], lm["right_eye"], 0.5)
        elif "nose" in lm:
            lm["head"] = lm["nose"]

    # Wrist / hand-tip / ankle / toe harmonization
    for side in ("left", "right"):
        # Wrist: MOCK_16 calls the wrist/end-of-forearm '<side>_hand' (no '<side>_wrist')
        if (side + "_wrist") not in lm and (side + "_hand") in lm:
            lm[side + "_wrist"] = lm[side + "_hand"]

        # Hand tip (only in formats that track distal hand points beyond the wrist)
        tip = None
        if (side + "_hand_middle_4") in lm:
            tip = lm[side + "_hand_middle_4"]
        elif (side + "_handtip") in lm:
            tip = lm[side + "_handtip"]
        elif (side + "_wrist") in raw and (side + "_hand") in raw:
            tip = raw[side + "_hand"]
        else:
            finger_pts = [lm[k] for k in (side + "_hand_index_1", side + "_hand_pinky_1", side + "_hand_thumb_4")
                          if k in lm]
            if finger_pts:
                s = (0.0, 0.0, 0.0)
                for fp in finger_pts:
                    s = _vadd(s, fp)
                tip = _vscale(s, 1.0 / len(finger_pts))
        if tip is not None:
            lm[side + "_hand_tip"] = tip

        # Ankle: MOCK_16 calls the ankle/end-of-shin '<side>_foot' (no '<side>_ankle')
        if (side + "_ankle") not in lm and (side + "_foot") in lm:
            lm[side + "_ankle"] = lm[side + "_foot"]

        # Toe (only in formats with distal foot points beyond the ankle)
        toe = None
        if (side + "_big_toe") in lm and (side + "_small_toe") in lm:
            toe = _vlerp(lm[side + "_big_toe"], lm[side + "_small_toe"], 0.5)
        elif (side + "_big_toe") in lm:
            toe = lm[side + "_big_toe"]
        elif (side + "_small_toe") in lm:
            toe = lm[side + "_small_toe"]
        elif (side + "_ankle") in raw and (side + "_foot") in raw:
            toe = raw[side + "_foot"]
        if toe is not None:
            lm[side + "_toe"] = toe

    return lm


def _build_torso_basis(up_hint: Optional[Tuple[float, float, float]],
                       left_hint: Optional[Tuple[float, float, float]]) -> Tuple[
                           Tuple[float, float, float],
                           Tuple[float, float, float],
                           Tuple[float, float, float]]:
    """Orthonormal UE torso basis (left, fwd, up) with det([left, fwd, up]) = +1.

    In UE coordinates (LH Z-up, after world_to_ue reflection):
      left = right_hip -> left_hip
      up   = pelvis -> spine/neck
      fwd  = cross(up, left)
    Verified against SKM_Manny_Simple (left=+X, fwd=+Y, up=+Z) and SKM_ZED_Manny
    (left=-Y, fwd=+X, up=+Z).
    """
    up = _vunit(up_hint) if up_hint is not None else None
    if up is None:
        up = (0.0, 0.0, 1.0)
    left = _vunit(left_hint) if left_hint is not None else None
    if left is None:
        left = (1.0, 0.0, 0.0) if abs(up[0]) < 0.9 else (0.0, 1.0, 0.0)
    fwd = _vunit(_vcross(up, left))
    if fwd is None:
        alt = (0.0, 1.0, 0.0) if abs(up[1]) < 0.9 else (1.0, 0.0, 0.0)
        fwd = _vunit(_vcross(up, alt)) or (0.0, 1.0, 0.0)
    left = _vunit(_vcross(fwd, up)) or (1.0, 0.0, 0.0)
    return left, fwd, up


def _segment_dir_len(lm: Dict[str, Tuple[float, float, float]],
                     start: str, end: str) -> Optional[Tuple[Tuple[float, float, float], float]]:
    a, b = lm.get(start), lm.get(end)
    if a is None or b is None:
        return None
    d = _vsub(b, a)
    length = _vnorm(d)
    if length <= 1e-4:
        return None
    inv = 1.0 / length
    return ((d[0] * inv, d[1] * inv, d[2] * inv), length)


def _limb_bend_hint(primary_dir: Tuple[float, float, float],
                    secondary_dir: Optional[Tuple[float, float, float]],
                    sign: float,
                    fallback_hint: Tuple[float, float, float]) -> Optional[Tuple[float, float, float]]:
    """Compute bend-plane pole vector perpendicular to ``primary_dir`` (with straight-limb fallback)."""
    if secondary_dir is not None:
        if _vnorm(_vcross(primary_dir, secondary_dir)) > _BEND_SIN_THRESHOLD:
            cand = _vunit(_perp(_vscale(secondary_dir, sign), primary_dir))
            if cand is not None:
                return cand
    fb = _vunit(_perp(fallback_hint, primary_dir))
    return fb


def retarget_frame(keypoints: Sequence[Any], fmt: Optional[str],
                   names: Optional[Sequence[Any]] = None,
                   in_ue_cm: bool = False,
                   prev: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Convert one frame of keypoints into UE5 Mannequin retarget data.

    Returns ``None`` if no valid pelvis can be determined and no ``prev`` pose exists.
    Missing individual keypoints fall back to ``prev`` if provided, else are omitted.
    """
    lm = _normalize_landmarks(keypoints, fmt, names=names, in_ue_cm=in_ue_cm)
    pelvis = lm.get("pelvis")
    if pelvis is None:
        if prev is not None:
            return {
                "pelvis_ue": list(prev["pelvis_ue"]),
                "pelvis_rot_ue": list(prev["pelvis_rot_ue"]),
                "torso_fwd_ue": list(prev["torso_fwd_ue"]),
                "torso_up_ue": list(prev["torso_up_ue"]),
                "bone_dirs": {k: dict(v) for k, v in prev["bone_dirs"].items()},
            }
        return None

    # Torso up vector
    up_raw = None
    for top_key in ("neck", "spine_3", "spine_2", "spine_1"):
        if top_key in lm:
            cand = _vsub(lm[top_key], pelvis)
            if _vnorm(cand) > 1e-3:
                up_raw = cand
                break

    # Pelvis lateral axis (prefer hips; fallback to shoulders)
    hip_left = _vsub(lm["left_hip"], lm["right_hip"]) if ("left_hip" in lm and "right_hip" in lm) else None
    sh_left = (_vsub(lm["left_shoulder"], lm["right_shoulder"])
               if ("left_shoulder" in lm and "right_shoulder" in lm) else None)
    if hip_left is not None and _vnorm(hip_left) <= 1e-3:
        hip_left = None
    if sh_left is not None and _vnorm(sh_left) <= 1e-3:
        sh_left = None

    torso_left, torso_fwd, torso_up = _build_torso_basis(up_raw, hip_left or sh_left)
    _, upper_fwd, upper_up = _build_torso_basis(up_raw, sh_left or hip_left)
    pelvis_rot_q = quat_from_basis(torso_left, torso_fwd, torso_up)

    # Head forward direction (from nose/eyes/ears if present)
    head_fwd = upper_fwd
    if "nose" in lm and "left_ear" in lm and "right_ear" in lm:
        ear_mid = _vlerp(lm["left_ear"], lm["right_ear"], 0.5)
        hf = _vunit(_vsub(lm["nose"], ear_mid))
        if hf is not None:
            head_fwd = hf
    elif "left_eye" in lm and "right_eye" in lm and "neck" in lm:
        eye_left = _vunit(_vsub(lm["left_eye"], lm["right_eye"]))
        if eye_left is not None:
            _, hf, _ = _build_torso_basis(upper_up, eye_left)
            head_fwd = hf

    # Pre-compute limb segments for bend-plane pole vectors
    segs: Dict[str, Optional[Tuple[Tuple[float, float, float], float]]] = {
        "pelvis": _segment_dir_len(lm, "pelvis", "spine_1") or _segment_dir_len(lm, "pelvis", "neck"),
        "spine_01": _segment_dir_len(lm, "spine_1", "spine_2") or _segment_dir_len(lm, "pelvis", "neck"),
        "spine_02": _segment_dir_len(lm, "spine_2", "spine_3") or _segment_dir_len(lm, "spine_1", "neck"),
        "spine_03": _segment_dir_len(lm, "spine_3", "neck") or _segment_dir_len(lm, "spine_2", "neck"),
        "neck_01": _segment_dir_len(lm, "neck", "head"),
        "head": _segment_dir_len(lm, "neck", "head"),
        "upperarm_l": _segment_dir_len(lm, "left_shoulder", "left_elbow"),
        "lowerarm_l": _segment_dir_len(lm, "left_elbow", "left_wrist"),
        "hand_l": _segment_dir_len(lm, "left_wrist", "left_hand_tip"),
        "upperarm_r": _segment_dir_len(lm, "right_shoulder", "right_elbow"),
        "lowerarm_r": _segment_dir_len(lm, "right_elbow", "right_wrist"),
        "hand_r": _segment_dir_len(lm, "right_wrist", "right_hand_tip"),
        "thigh_l": _segment_dir_len(lm, "left_hip", "left_knee"),
        "calf_l": _segment_dir_len(lm, "left_knee", "left_ankle"),
        "foot_l": _segment_dir_len(lm, "left_ankle", "left_toe"),
        "thigh_r": _segment_dir_len(lm, "right_hip", "right_knee"),
        "calf_r": _segment_dir_len(lm, "right_knee", "right_ankle"),
        "foot_r": _segment_dir_len(lm, "right_ankle", "right_toe"),
    }

    def _dir(bname: str) -> Optional[Tuple[float, float, float]]:
        s = segs.get(bname)
        return s[0] if s is not None else None

    hints: Dict[str, Optional[Tuple[float, float, float]]] = {
        "pelvis": torso_fwd,
        "spine_01": torso_fwd,
        "spine_02": upper_fwd,
        "spine_03": upper_fwd,
        "neck_01": upper_fwd,
        "head": head_fwd,
        # Elbow flexes toward the front of the body (+lowerarm_dir perp to upperarm_dir)
        "upperarm_l": (_limb_bend_hint(_dir("upperarm_l"), _dir("lowerarm_l"), 1.0, upper_fwd)
                       if _dir("upperarm_l") is not None else None),
        "lowerarm_l": (_limb_bend_hint(_dir("lowerarm_l"), _dir("upperarm_l"), -1.0, upper_fwd)
                       if _dir("lowerarm_l") is not None else None),
        "hand_l": None,
        "upperarm_r": (_limb_bend_hint(_dir("upperarm_r"), _dir("lowerarm_r"), 1.0, upper_fwd)
                       if _dir("upperarm_r") is not None else None),
        "lowerarm_r": (_limb_bend_hint(_dir("lowerarm_r"), _dir("upperarm_r"), -1.0, upper_fwd)
                       if _dir("lowerarm_r") is not None else None),
        "hand_r": None,
        # Knee flexes backward -> anterior kneecap is -calf_dir perp to thigh_dir
        "thigh_l": (_limb_bend_hint(_dir("thigh_l"), _dir("calf_l"), -1.0, torso_fwd)
                    if _dir("thigh_l") is not None else None),
        "calf_l": (_limb_bend_hint(_dir("calf_l"), _dir("thigh_l"), 1.0, torso_fwd)
                   if _dir("calf_l") is not None else None),
        "foot_l": torso_up,
        "thigh_r": (_limb_bend_hint(_dir("thigh_r"), _dir("calf_r"), -1.0, torso_fwd)
                    if _dir("thigh_r") is not None else None),
        "calf_r": (_limb_bend_hint(_dir("calf_r"), _dir("thigh_r"), 1.0, torso_fwd)
                   if _dir("calf_r") is not None else None),
        "foot_r": torso_up,
    }

    prev_dirs = (prev or {}).get("bone_dirs", {})
    bone_dirs: Dict[str, Dict[str, Any]] = {}
    for bname in CANONICAL_BONES:
        seg = segs.get(bname)
        if seg is not None:
            d_vec, length_cm = seg
            h_vec = hints.get(bname)
            bone_dirs[bname] = {
                "dir_ue": _round_vec(d_vec, 6),
                "hint_ue": _round_vec(h_vec, 6) if h_vec is not None else None,
                "length_cm": round(float(length_cm), 3),
            }
        elif bname in prev_dirs:
            bone_dirs[bname] = dict(prev_dirs[bname])

    return {
        "pelvis_ue": _round_vec(pelvis, 3),
        "pelvis_rot_ue": _round_quat(pelvis_rot_q, 6),
        "torso_fwd_ue": _round_vec(torso_fwd, 6),
        "torso_up_ue": _round_vec(torso_up, 6),
        "bone_dirs": bone_dirs,
    }


def retarget_frames(frames_by_id: Dict[Any, Sequence[Any]], fmt: Optional[str],
                    names: Optional[Sequence[Any]] = None,
                    in_ue_cm: bool = False) -> Dict[str, Any]:
    """Build the manifest ``bodies["retarget"]`` structure for all exported frames.

    Missing frames carry forward the last valid pose (and leading missing frames
    back-fill from the first valid pose) so playback never snaps to the origin.
    """
    ordered_keys = sorted(frames_by_id.keys(), key=lambda k: int(k))
    solved: Dict[str, Optional[Dict[str, Any]]] = {}
    prev: Optional[Dict[str, Any]] = None
    first_valid: Optional[Dict[str, Any]] = None
    for k in ordered_keys:
        kps = frames_by_id[k] or []
        rf = retarget_frame(kps, fmt, names=names, in_ue_cm=in_ue_cm, prev=prev)
        solved[str(k)] = rf
        if rf is not None:
            prev = rf
            if first_valid is None:
                first_valid = rf

    # Back-fill leading frames that lacked a body
    out_frames: Dict[str, Dict[str, Any]] = {}
    if first_valid is not None:
        for k in ordered_keys:
            sk = str(k)
            rf = solved[sk]
            if rf is None:
                out_frames[sk] = {
                    "pelvis_ue": list(first_valid["pelvis_ue"]),
                    "pelvis_rot_ue": list(first_valid["pelvis_rot_ue"]),
                    "torso_fwd_ue": list(first_valid["torso_fwd_ue"]),
                    "torso_up_ue": list(first_valid["torso_up_ue"]),
                    "bone_dirs": {bn: dict(bd) for bn, bd in first_valid["bone_dirs"].items()},
                }
            else:
                out_frames[sk] = rf

    return {
        "format": fmt,
        "skeleton_target": SKELETON_TARGET,
        "bones": list(CANONICAL_BONES),
        "frames": out_frames,
    }


# ------------------------------------ target-skeleton local rotation solver
def resolve_skeleton_bones(bone_names: Sequence[str]) -> Dict[str, str]:
    """Map canonical UE5 Mannequin bone names -> actual bone names in a target skeleton."""
    exact = {str(b): str(b) for b in bone_names}
    lower = {str(b).lower(): str(b) for b in bone_names}
    mapping: Dict[str, str] = {}
    for canon in CANONICAL_BONES:
        for alias in BONE_ALIASES.get(canon, (canon,)):
            if alias in exact:
                mapping[canon] = exact[alias]
                break
            if alias.lower() in lower:
                mapping[canon] = lower[alias.lower()]
                break
    return mapping


def compute_rest_globals(rest_pose: Dict[str, Any]) -> Dict[str, Dict[str, Tuple[float, ...]]]:
    """Compute global (component-space) rest-pose transforms from local transforms + hierarchy."""
    if "global" in rest_pose and rest_pose["global"]:
        return {
            b: {"t": _as_vec(v["t"]), "q": quat_norm(v["q"])}
            for b, v in rest_pose["global"].items()
        }
    order = rest_pose.get("order") or list(rest_pose["local"].keys())
    parents = rest_pose.get("parents") or {}
    local = rest_pose["local"]
    globs: Dict[str, Dict[str, Tuple[float, ...]]] = {}
    for b in order:
        lt = _as_vec(local[b]["t"])
        lq = quat_norm(local[b]["q"])
        p = parents.get(b)
        if p is None or p not in globs:
            globs[b] = {"t": lt, "q": lq}
        else:
            pt = globs[p]["t"]
            pq = globs[p]["q"]
            gt = _vadd(pt, quat_rotate(pq, lt))
            gq = quat_norm(quat_mul(pq, lq))
            globs[b] = {"t": gt, "q": gq}
    return globs


def prepare_rest_cache(rest_pose: Dict[str, Any]) -> Dict[str, Any]:
    """Precompute skeleton-specific rest basis, bone map, and per-bone local aim/hint vectors."""
    order = list(rest_pose.get("order") or rest_pose["local"].keys())
    parents = dict(rest_pose.get("parents") or {})
    local = {b: {"t": _as_vec(v["t"]), "q": quat_norm(v["q"])} for b, v in rest_pose["local"].items()}
    globs = compute_rest_globals(rest_pose)

    bone_map = resolve_skeleton_bones(order)
    inv_map = {actual: canon for canon, actual in bone_map.items()}
    lower_lookup = {b.lower(): b for b in order}

    # Children list per bone
    children: Dict[str, List[str]] = {b: [] for b in order}
    for b in order:
        p = parents.get(b)
        if p in children:
            children[p].append(b)

    # Derive target skeleton's rest-pose torso basis (left, fwd, up) directly from rest bone positions
    pelvis_b = bone_map.get("pelvis")
    pelvis_pos = globs[pelvis_b]["t"] if pelvis_b in globs else (0.0, 0.0, 95.0)

    up_raw = None
    for cand_canon in ("neck_01", "spine_03", "spine_02", "spine_01"):
        cb = bone_map.get(cand_canon)
        if cb in globs:
            v = _vsub(globs[cb]["t"], pelvis_pos)
            if _vnorm(v) > 1e-3:
                up_raw = v
                break

    left_raw = None
    for l_canon, r_canon in (("thigh_l", "thigh_r"), ("upperarm_l", "upperarm_r")):
        lb, rb = bone_map.get(l_canon), bone_map.get(r_canon)
        if lb in globs and rb in globs:
            v = _vsub(globs[lb]["t"], globs[rb]["t"])
            if _vnorm(v) > 1e-3:
                left_raw = v
                break

    up_unit = _vunit(up_raw) if up_raw is not None else None
    if up_unit is not None and up_unit[2] > 0.85:
        # Standing UE skeletons (Manny, ZED_Manny, MetaHuman) are Z-up with mild spinal
        # lordosis; snapping rest_up to +Z avoids baking a static pelvis pitch offset.
        up_raw = (0.0, 0.0, 1.0)
    rest_left, rest_fwd, rest_up = _build_torso_basis(up_raw, left_raw)

    # Compute local_aim and local_hint for every mapped canonical bone
    local_aim: Dict[str, Tuple[float, float, float]] = {}
    local_hint: Dict[str, Tuple[float, float, float]] = {}

    for canon, actual in bone_map.items():
        if actual not in globs:
            continue
        b_pos = globs[actual]["t"]
        b_q_inv = quat_conj(globs[actual]["q"])

        # Determine rest-pose global aim direction
        rest_dir_g = None
        if canon == "head":
            # Keep head level when neck->head is vertical across all rigs (Manny & ZED_Manny)
            rest_dir_g = rest_up
        else:
            for child_alias in REST_AIM_CHILDREN.get(canon, ()):
                cb = child_alias if child_alias in globs else lower_lookup.get(child_alias.lower())
                if cb and cb in globs:
                    cand = _vunit(_vsub(globs[cb]["t"], b_pos))
                    if cand is not None:
                        rest_dir_g = cand
                        break
            if rest_dir_g is None and children.get(actual):
                # Average vector to direct children
                acc = (0.0, 0.0, 0.0)
                for ch in children[actual]:
                    acc = _vadd(acc, _vsub(globs[ch]["t"], b_pos))
                rest_dir_g = _vunit(acc)
            if rest_dir_g is None:
                rest_dir_g = rest_fwd if canon.startswith("foot_") else rest_up

        local_aim[canon] = quat_rotate(b_q_inv, rest_dir_g)

        # Rest-pose twist reference vector matching retarget_frame's hint_ue semantics
        if canon in ("foot_l", "foot_r"):
            rest_hint_g = rest_up
        else:
            rest_hint_g = rest_fwd
        local_hint[canon] = quat_rotate(b_q_inv, rest_hint_g)

    return {
        "order": order,
        "parents": parents,
        "local": local,
        "global": globs,
        "bone_map": bone_map,
        "inv_map": inv_map,
        "rest_basis": (rest_left, rest_fwd, rest_up),
        "rest_pelvis_pos": pelvis_pos,
        "local_aim": local_aim,
        "local_hint": local_hint,
    }


def compute_anchor_ue(first_pelvis_ue: Sequence[float], rest_pose: Dict[str, Any],
                      rest_cache: Optional[Dict[str, Any]] = None) -> List[float]:
    """Static actor world location (UE cm) placing the mannequin directly at the subject.

    The actor stays fixed at ``anchor_ue`` (zero double-counting), while the ``AnimSequence``
    pelvis track stores ``pelvis_ue[t] - anchor_ue`` (centred around the skeleton's rest
    pelvis height so bounds and shadows stay anchored to the performer).
    """
    cache = rest_cache if rest_cache is not None else prepare_rest_cache(rest_pose)
    px, py, pz = float(first_pelvis_ue[0]), float(first_pelvis_ue[1]), float(first_pelvis_ue[2])
    rest_z = float(cache["rest_pelvis_pos"][2])
    return [round(px, 3), round(py, 3), round(pz - rest_z, 3)]


def solve_bone_rotations(retarget_frame_data: Dict[str, Any],
                         rest_pose: Dict[str, Any],
                         anchor_ue: Optional[Sequence[float]] = None,
                         prev_quats: Optional[Dict[str, Sequence[float]]] = None,
                         rest_cache: Optional[Dict[str, Any]] = None,
                         include_unmapped: bool = False) -> Dict[str, Dict[str, List[float]]]:
    """Solve per-bone local transforms ``{bone: {'t': [x,y,z], 'q': [x,y,z,w]}}`` for one frame.

    Works on ANY UE5 skeleton (``SKM_Manny_Simple``, ``SKM_ZED_Manny``, MetaHuman, custom rigs)
    by solving top-down against the target skeleton's actual rest-pose hierarchy and local axes.
    """
    cache = rest_cache if rest_cache is not None else prepare_rest_cache(rest_pose)
    order = cache["order"]
    parents = cache["parents"]
    rest_local = cache["local"]
    rest_global = cache["global"]
    inv_map = cache["inv_map"]
    rest_basis = cache["rest_basis"]
    local_aim = cache["local_aim"]
    local_hint = cache["local_hint"]

    pelvis_ue = _as_vec(retarget_frame_data["pelvis_ue"])
    anchor = _as_vec(anchor_ue) if anchor_ue is not None else (0.0, 0.0, 0.0)
    pelvis_comp = _vsub(pelvis_ue, anchor)

    t_fwd = _vunit(_as_vec(retarget_frame_data["torso_fwd_ue"])) or rest_basis[1]
    t_up = _vunit(_as_vec(retarget_frame_data["torso_up_ue"])) or rest_basis[2]
    t_left = _vunit(_vcross(t_fwd, t_up))
    if t_left is None:
        t_left, t_fwd, t_up = rest_basis
    else:
        t_fwd = _vunit(_vcross(t_up, t_left)) or t_fwd
    target_basis = (t_left, t_fwd, t_up)

    # Global delta rotation aligning skeleton rest torso basis -> captured torso basis
    delta_cols = _mat3_mul_bt(target_basis, rest_basis)
    q_delta_pelvis = quat_from_basis(delta_cols[0], delta_cols[1], delta_cols[2])

    bone_dirs = retarget_frame_data.get("bone_dirs") or {}

    solved_global_q: Dict[str, Tuple[float, float, float, float]] = {}
    solved_global_t: Dict[str, Tuple[float, float, float]] = {}
    out: Dict[str, Dict[str, List[float]]] = {}

    for b in order:
        p = parents.get(b)
        has_parent = (p is not None) and (p in solved_global_q)
        p_q = solved_global_q[p] if has_parent else (0.0, 0.0, 0.0, 1.0)
        p_t = solved_global_t[p] if has_parent else (0.0, 0.0, 0.0)
        rl_t = rest_local[b]["t"]
        rl_q = rest_local[b]["q"]

        canon = inv_map.get(b)
        q_default = quat_norm(quat_mul(p_q, rl_q))
        cur_t_local = rl_t

        if canon == "pelvis":
            q_g = quat_norm(quat_mul(q_delta_pelvis, rest_global[b]["q"]))
            q_l = quat_norm(quat_mul(quat_conj(p_q), q_g)) if has_parent else q_g
            cur_t_local = quat_rotate(quat_conj(p_q), _vsub(pelvis_comp, p_t)) if has_parent else pelvis_comp
            t_g = pelvis_comp
        elif canon is not None and canon in bone_dirs and canon in local_aim:
            bd = bone_dirs[canon]
            target_dir = _vunit(_as_vec(bd["dir_ue"]))
            if target_dir is not None:
                cur_aim = quat_rotate(q_default, local_aim[canon])
                q_swing = quat_from_two_vectors(cur_aim, target_dir)
                q_g = quat_norm(quat_mul(q_swing, q_default))

                # Twist stabilization for non-hinge bones when hint is well-conditioned
                hint_raw = bd.get("hint_ue")
                if canon in TWIST_STABILIZED_BONES and hint_raw is not None and canon in local_hint:
                    target_hint = _vunit(_as_vec(hint_raw))
                    if target_hint is not None:
                        cur_hint = quat_rotate(q_g, local_hint[canon])
                        h_cur = _perp(cur_hint, target_dir)
                        h_tgt = _perp(target_hint, target_dir)
                        n_cur, n_tgt = _vnorm(h_cur), _vnorm(h_tgt)
                        if n_cur > 0.15 and n_tgt > 0.15:
                            u_cur = _vscale(h_cur, 1.0 / n_cur)
                            u_tgt = _vscale(h_tgt, 1.0 / n_tgt)
                            cos_a = max(-1.0, min(1.0, _vdot(u_cur, u_tgt)))
                            sin_a = _vdot(target_dir, _vcross(u_cur, u_tgt))
                            angle = math.atan2(sin_a, cos_a)
                            q_twist = quat_from_axis_angle(target_dir, angle)
                            q_g = quat_norm(quat_mul(q_twist, q_g))
                q_l = quat_norm(quat_mul(quat_conj(p_q), q_g)) if has_parent else q_g
            else:
                q_g = q_default
                q_l = rl_q
            t_g = _vadd(p_t, quat_rotate(p_q, cur_t_local)) if has_parent else cur_t_local
        else:
            q_g = q_default
            q_l = rl_q
            t_g = _vadd(p_t, quat_rotate(p_q, cur_t_local)) if has_parent else cur_t_local

        # Enforce quaternion hemisphere continuity with previous frame
        if prev_quats is not None and b in prev_quats:
            pq_prev = prev_quats[b]
            dot_p = (q_l[0] * float(pq_prev[0]) + q_l[1] * float(pq_prev[1]) +
                     q_l[2] * float(pq_prev[2]) + q_l[3] * float(pq_prev[3]))
            if dot_p < 0.0:
                q_l = (-q_l[0], -q_l[1], -q_l[2], -q_l[3])

        solved_global_q[b] = q_g
        solved_global_t[b] = t_g

        if canon is not None or include_unmapped:
            out[b] = {
                "t": [float(cur_t_local[0]), float(cur_t_local[1]), float(cur_t_local[2])],
                "q": [float(q_l[0]), float(q_l[1]), float(q_l[2]), float(q_l[3])],
            }

    return out


def forward_kinematics(solved_local: Dict[str, Dict[str, Sequence[float]]],
                       rest_pose: Dict[str, Any]) -> Dict[str, Dict[str, List[float]]]:
    """Evaluate global (component-space) bone transforms for a solved local pose."""
    order = rest_pose.get("order") or list(rest_pose["local"].keys())
    parents = rest_pose.get("parents") or {}
    rest_local = rest_pose["local"]
    globs: Dict[str, Dict[str, Any]] = {}
    for b in order:
        src = solved_local.get(b, rest_local[b])
        lt = _as_vec(src["t"])
        lq = quat_norm(src["q"])
        p = parents.get(b)
        if p is None or p not in globs:
            gt, gq = lt, lq
        else:
            pt, pq = globs[p]["t"], globs[p]["q"]
            gt = _vadd(pt, quat_rotate(pq, lt))
            gq = quat_norm(quat_mul(pq, lq))
        globs[b] = {"t": gt, "q": gq}
    return {
        b: {"t": [float(v["t"][0]), float(v["t"][1]), float(v["t"][2])],
            "q": [float(v["q"][0]), float(v["q"][1]), float(v["q"][2]), float(v["q"][3])]}
        for b, v in globs.items()
    }
