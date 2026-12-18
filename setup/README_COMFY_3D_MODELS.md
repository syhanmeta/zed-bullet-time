# ComfyUI 0.46+ 로컬 3D 영역 재생성 모델 가이드 (8 GB 개발 PC & ThinkStation P8 48 GB)

ComfyUI 0.46+ 코어에 **네이티브 노드로 기본 내장**된 최신 로컬 3D 재구성·3DGS·멀티뷰·카메라 제어 모델 목록과 설치/실행 방법입니다. 별도의 복잡한 커스텀 CUDA 빌드 없이 `setup/install_comfy_3d_models.ps1` 한 줄로 내려받아 바로 쓸 수 있습니다.

---

## 1. 모델 한눈에 보기 (GPU VRAM별 추천)

| 모델 ID | 모델명 | 용도 (3D 재생성) | 최소 VRAM | 용량 | 라이선스 | 추천 PC | CLI / 워크플로 |
|---|---|---|---:|---:|---|---|---|
| `moge2` | **Microsoft MoGe-2** (ViT-L Normal FP16) | 단일 RGB → 메트릭 3D 점맵·법선·텍스처 **`.glb` 메시** (<1초) | 4 GB | 0.66 GB | 공개 | 8GB · P8 | `bt comfy 3d --model moge2` / `comfy/workflows/moge_3d_api.json` |
| `triposplat` | **VAST-AI TripoSplat** (IDOL 호환) | 단일 이미지 → **262K 3DGS (`.ply`/`.spz`)** + 360° 회전 렌더 | 8 GB | 3.78 GB | 공개 | 8GB · P8 | `bt comfy 3d --model triposplat` / `comfy/workflows/triposplat_3dgs_api.json` |
| `da3` | **ByteDance Depth Anything 3** (Mono Large) | 단일/영상 고정밀 깊이 추정·3D 기하 보강 | 6 GB | 1.34 GB | 공개 | 8GB · P8 | ComfyUI 템플릿 `utility_depth_anything3_*` |
| `sam3d_body` | **Meta SAM 3D Body** (DINOv3 BF16) | 인물 이미지/영상 → **3D 인체 메시 + 손 + 표정 + BVH/GLB** | 8 GB | 3.74 GB | 공개 | 8GB · P8 | ComfyUI 템플릿 `utility_sam3d_body.json` |
| `wan21_camera_1_3b` | **Alibaba Wan 2.1 Fun Camera 1.3B** | 카메라 궤적 지정 3D 궤도 영상 생성 (경량) | 8 GB | 11.5 GB | 공개 | 8GB | ComfyUI 템플릿 `video_wan2.1_fun_camera_v1.1_1.3B.json` |
| `hunyuan3d_mv_turbo` | **Tencent Hunyuan3D 2.0 MV Turbo** | **4시점(정면/좌/후면/우) → 3D `.glb` 메시** (4×ZED 2i 링 1:1 매칭) | 12 GB | 4.93 GB | 공개 | **P8 48GB** | `bt comfy 3d --model hunyuan3d-mv` / `comfy/workflows/hunyuan3d_mv_api.json` |
| `hunyuan3d_2_1` | **Tencent Hunyuan3D 2.1** | 최신 고정밀 단일 시점 → 3D 유기적 메시 (`octree 384~512`) | 16 GB | 7.37 GB | 공개 | **P8 48GB** | ComfyUI 템플릿 `3d_hunyuan3d-v2.1.json` |
| `trellis2_pixal3d` | **Microsoft TRELLIS.2 & Pixal3D (싱글/멀티뷰)** | **4B O-Voxel/SLAT 3D 메시 + 풀 PBR**(Albedo/Roughness/Metallic/Normal/AO, `1024³~1536³`) | 24 GB | 14.5 GB | 공개 | **P8 48GB** | ComfyUI 템플릿 `3d_pixal3d_trellis2_image_to_model.json`, `3d_pixal3d_multi_views.json` |
| `ultratex` | **UltraTex (FLUX.2 Klein 9B)** | 무텍스처 3D 메시(Hunyuan3D·ZED 메시)에 **2K 멀티뷰 PBR 텍스처 베이킹** | 24 GB | 12.7 GB | 공개 | **P8 48GB** | ComfyUI 템플릿 `3d_ultratex_texture_3d_model.json` |
| `wan22_camera_14b` | **Alibaba Wan 2.2 Fun Camera 14B FP8 + 4-step LightX2V** | 최고 화질 카메라 궤적 제어 3D 궤도·불릿타임 영상 생성 | 32 GB | 40.0 GB | 공개 | **P8 48GB** | ComfyUI 템플릿 `video_wan2_2_14B_fun_camera.json` |
| `flux_fill_dev` | **FLUX.1 Fill [dev]** | 넓은 시점 가림(disocclusion) 구멍 고화질 인페인트 | 24 GB | ~34 GB | HF 동의 | **P8 48GB** | `bt comfy inpaint --backend flux-fill` / `comfy/workflows/flux_fill_api.json` |
| `sv3d` | **Stability AI SV3D** (`sv3d_u`/`sv3d_p`) | 단일 피사체 → 21장 360° 생성형 궤도 | 16 GB | ~9.4 GB | HF 동의 | **P8 48GB** | `bt comfy sv3d` / `comfy/workflows/sv3d_api.json` |

> **함께 주목할 연구·커스텀 노드 모델**:
> - **NVIDIA Difix3D+**: 3DGS 신규 시점 아티팩트/구멍을 1-step 디퓨전으로 보정해 3DGS로 재증류하는 최신 3D 수복 모델(외부 파이프라인/커스텀 노드 연동 후보).
> - **LaMa (`big-lama.pt`, 196 MB)**: 이미 설치 완료 — `bt comfy inpaint --backend auto`의 8 GB 기본 백엔드(시점당 ~1초, 환각 없음).

---

## 2. 원클릭 다운로드 (현재 PC & ThinkStation P8)

모든 공개 모델 URL은 [manifest_3d_models.json](manifest_3d_models.json)에 정리되어 있으며, [install_comfy_3d_models.ps1](install_comfy_3d_models.ps1)이 중복 파일을 건너뛰고 이어받기(`curl -C -`)까지 자동 처리합니다.

```powershell
# 전체 목록과 용량 확인
powershell -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -List

# [개발 PC · RTX 3070 8GB 빠른 세트] MoGe-2 + TripoSplat 3DGS (~4.4 GB)
powershell -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile rtx3070_8gb_quick

# [개발 PC · RTX 3070 8GB 전체] MoGe-2 + TripoSplat + Depth Anything 3 + SAM 3D Body (~8.9 GB)
powershell -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile rtx3070_8gb

# [ThinkStation P8 · RTX 6000 Ada 48GB 플래그십 전체] (~88 GB, 공개 모델 전부)
powershell -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile p8_48gb

# 특정 모델만 골라서 받기 (예: 4×ZED 링용 Hunyuan3D 2.0 MV + TRELLIS.2/Pixal3D)
powershell -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Models hunyuan3d_mv_turbo,trellis2_pixal3d

# HF 게이트 모델(FLUX.1 Fill [dev], SV3D) — 사이트에서 라이선스 동의 후 HF_TOKEN 설정
$env:HF_TOKEN = "hf_..."
powershell -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Models flux_fill_dev,sv3d -IncludeGated
```

---

## 3. 바로 실행하기 (`bt comfy 3d`)

```powershell
# 1) MoGe-2: 단일 프레임 → 메트릭 3D 텍스처 GLB + 깊이/법선 맵 (RTX 3070 8GB에서 <2초)
python -m bt comfy 3d --take captures/zed_live_test --model moge2

# 2) TripoSplat: 단일 피사체 → 262K 3DGS (.ply) + 360° 12시점 렌더 (뷰어·export-video 연동)
python -m bt comfy 3d --take captures/demo --model triposplat --bg-removal matte --views 12

# 3) Hunyuan3D 2.0 Multi-View Turbo (P8 48GB + 4×ZED 2i 링): 4개 카메라 → 3D GLB 메시
python -m bt comfy 3d --take captures/ring4 --model hunyuan3d-mv --octree-resolution 384
```

- TRELLIS.2/Pixal3D 멀티뷰, UltraTex PBR 텍스처링, SAM 3D Body, Wan 2.2 Fun Camera 14B는 모델 다운로드 후 **ComfyUI 화면 → Templates → 3D / Video**에서 위 표의 공식 템플릿을 바로 열어 실행할 수 있습니다.
