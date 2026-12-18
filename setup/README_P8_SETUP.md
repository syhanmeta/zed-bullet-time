# ThinkStation P8 (RTX 6000 Ada 48GB) 이전 및 원클릭 설치 가이드

새로운 Windows PC(**Lenovo ThinkStation P8: 7985WX + RTX 6000 Ada 48GB + RAM 128GB**)에서
`zed-bullet-time` 전체 환경(**CUDA 13.0 · ZED SDK 5.6.1 · `pyzed 5.6` · ComfyUI 0.46+ · UE 5.8.4**)을
동일하게 재현하기 위한 설치 키트입니다.

> **설치 파일 백업 위치**:
> 대용량 설치 파일(`.exe`, 1.25 GB)은 Git 저장소 100 MB 제한으로 인해 GitHub Release **`p8-setup-v1`** 에셋에 백업되어 있으며,
> 공식 다운로드 URL과 SHA256 체크섬이 [manifest_downloads.json](manifest_downloads.json)에 기록되어 있습니다.

---

## 사전 설치 (OS 기본 소프트웨어)
1. **NVIDIA 최신 드라이버** (CUDA 13.0 이상 지원, 개발 PC 검증 버전 `621.40`)
2. **Python 3.15 (64-bit)** (또는 Python 3.8~3.15 중 하나 — ZED SDK 5.6 공식 지원)
3. **Git** (+ 선택: GitHub CLI `gh`)
4. **Unreal Engine 5.8.x** + **Visual Studio 2022/2026 Desktop C++ 워크로드** (`ZEDLiveLink`·`zed-UE5` 빌드용)
5. **ComfyUI 0.46+** (`D:\ComfyUI` 권장, PyTorch CUDA 13.0)

---

## 1단계: 저장소 클론
```powershell
git clone https://github.com/syhanmeta/zed-bullet-time.git
cd zed-bullet-time
git switch antigravity/p8-setup-and-features
```
*(Claude의 미완료 인페인트 WIP까지 가져오려면 `git fetch origin wip/claude-inpaint`)*

---

## 2단계: CUDA 13.0.2 + ZED SDK 5.6.1 다운로드 및 설치
```powershell
# (A) 공식 URL에서 다운로드 + SHA256 무결성 자동 검증
#     GitHub Release(p8-setup-v1) 백업에서 받으려면 -UseRelease 추가
powershell -ExecutionPolicy Bypass -File .\setup\setup_thinkstation_p8.ps1 -DownloadInstallers

# (B) 관리자 권한(UAC) 설치 마법사 순차 실행 (반드시 CUDA 13.0.2 -> ZED SDK 5.6.1 순서)
powershell -ExecutionPolicy Bypass -File .\setup\setup_thinkstation_p8.ps1 -LaunchInstallers
```
* **설치 완료 후 반드시 Windows 재부팅**을 해주세요 (`CUDA_PATH`, `ZED_SDK_ROOT_DIR` 시스템 환경변수 반영 필수).

---

## 3단계: Python 가상환경 + `pyzed 5.6` 설치 및 ZED 2i 인식 검증
재부팅 후 일반 PowerShell에서 실행:
```powershell
powershell -ExecutionPolicy Bypass -File .\setup\post_install_pyzed.ps1
```
* `C:\Users\<사용자>\venvs\zed-bt` 가상환경 생성 → `requirements.txt` 설치 → `get_python_api.py` 실행 → `pyzed.sl` 임포트 및 ZED 2i 카메라 시리얼 인식까지 자동 검증합니다.
* **주의**: ZED 2i는 반드시 **USB 3.0 이상 고속 데이터 케이블**로 본체 후면 USB 3.0+ 포트에 직결해야 `HD720 60fps` / `HD1080 30fps`가 열립니다(USB 2.0 폴백 시 `VGA 15fps`만 가능).

---

## 4단계: ComfyUI 플러그인 및 모델 설치
```powershell
# ComfyUI-Manager v4 + Inpaint-CropAndStitch + comfyui-inpaint-nodes + big-lama.pt(196MB) 자동 설치
# (8GB 폴백용 sd-v1-5-inpainting.ckpt 4.27GB도 받으려면 -DownloadSD15 추가)
powershell -ExecutionPolicy Bypass -File .\setup\setup_thinkstation_p8.ps1 -SetupComfyUI -ComfyDir "D:\ComfyUI" -DownloadSD15
```
* **ThinkStation P8 (48GB VRAM) 전용 대형 모델 (HF 라이선스 동의 후 수동 다운로드)**:
  ```powershell
  D:\ComfyUI\venv\Scripts\huggingface-cli.exe login

  # 1) SV3D (bt comfy sv3d) — https://huggingface.co/stabilityai/sv3d 동의 필요
  D:\ComfyUI\venv\Scripts\huggingface-cli.exe download stabilityai/sv3d sv3d_u.safetensors sv3d_p.safetensors --local-dir D:\ComfyUI\models\checkpoints

  # 2) FLUX.1 Fill [dev] (P8 고화질 인페인트) — https://huggingface.co/black-forest-labs/FLUX.1-Fill-dev 동의 필요
  D:\ComfyUI\venv\Scripts\huggingface-cli.exe download black-forest-labs/FLUX.1-Fill-dev flux1-fill-dev.safetensors --local-dir D:\ComfyUI\models\diffusion_models
  D:\ComfyUI\venv\Scripts\huggingface-cli.exe download black-forest-labs/FLUX.1-Fill-dev ae.safetensors --local-dir D:\ComfyUI\models\vae
  D:\ComfyUI\venv\Scripts\huggingface-cli.exe download comfyanonymous/flux_text_encoders clip_l.safetensors t5xxl_fp16.safetensors --local-dir D:\ComfyUI\models\text_encoders
  ```

---

## 5단계: 언리얼 엔진 5.8 플러그인 활성화 및 `ZEDLiveLink` / `zed-UE5` 자동 빌드
UE 5.8에서 빈 프로젝트(예: `D:\UnrealProjects58\ZedBulletTime`)를 만든 뒤 실행:
```powershell
powershell -ExecutionPolicy Bypass -File .\setup\setup_thinkstation_p8.ps1 `
  -SetupUnreal `
  -UEEngineDir "C:\Program Files\Epic Games\UE_5.8" `
  -UEProjectPath "D:\UnrealProjects58\ZedBulletTime\ZedBulletTime.uproject"
```
* 자동으로 처리되는 항목:
  1. `.uproject`에 필수 내장 플러그인 8종 활성화 (`PythonScriptPlugin`, `EditorScriptingUtilities`, `SequencerScripting`, `Interchange`, `MovieRenderPipeline`, `LiveLink`, `LiveLinkCamera`, `LidarPointCloud`)
  2. `stereolabs/zed-livelink` 클론 → [ue58_zed_livelink_iwyu.patch](ue58_zed_livelink_iwyu.patch) 적용 → UE 5.8 전 타깃 빌드 및 `Plugins/ZEDLiveLink` 설치
  3. `stereolabs/zed-UE5` v5.6.0 클론 → UE 5.8 전 타깃 빌드 및 `Plugins/Stereolabs` 설치

---

## 6단계: P8 고사양 실행 예시
```powershell
$py = "$env:USERPROFILE\venvs\zed-bt\Scripts\python.exe"
& $py -m bt capture --out captures/p8_take01 --seconds 4 --resolution HD1080 --fps 30 --depth-mode NEURAL_PLUS --body BODY_38 --matte auto-fixed --stream-save
& $py -m bt export-web --take captures/p8_take01 --max-width 960
& $py -m bt export-gs --take captures/p8_take01 --stride 1 --format 4dgs
& $py -m bt export-unreal --take captures/p8_take01 --stride 1
```
