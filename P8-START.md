# Orbit Studio · ThinkStation P8 설치 및 첫 테스트

Windows 11 x64 / Threadripper PRO 7985WX / RTX 6000 Ada 48GB / RAM 128GB 예상 구성입니다. 개발 PC에서 만든 개인 장비 이전용입니다. 모델, SDK 및 실행 파일을 공개 배포하지 마세요. 소스와 가중치를 분리했고 촬영 영상, 학습 세션, 계정 설정, 토큰은 옮기지 않습니다.

## 1. 출발 전 복사

Install-Orbit-P8.cmd와 아래 ZIP들을 같은 폴더에 두세요. 파일 이름은 유지합니다. 전체 ZIP 약 9.2 GB, 풀면 약 11.3 GB입니다. NTFS 또는 exFAT 외장 SSD를 권장합니다. P8 작업 디스크는 압축 해제와 로그용 30 GB 이상, UE·CUDA 설치와 실제 녹화는 추가 공간을 확보하세요.

| 파일 | 포함 | 용도 |
|---|---|---|
| Orbit-P8-01-Core.zip | Orbit Studio 소스, Python 3.15.2, NumPy, Pillow, Tk, pyzed 5.6, FFmpeg 9.1, UE 5.8 기본 프로젝트 | 필수. 카메라 없이 데모 가능 |
| Orbit-P8-02-ZED.zip | CUDA 13.0.2 네트워크 설치기, ZED SDK 5.6.1 설치기 | ZED 2i 사용 시 필요. 드라이버 별도 |
| Orbit-P8-03-LiveAI.zip | 별도 Python 3.11.9, PyTorch 2.14.1+cu130, TorchVision 0.29.1, OpenCV, SSDLite, Keypoint R-CNN, CourtNet, 심판 분류기 | LIVE 분석 및 농구 리허설 |
| Orbit-P8-04-ComfyUI.zip | ComfyUI 0.46.0, 인페인트 노드, big-lama.pt | 03 필요. 로컬 LaMa 보정 |
| Orbit-P8-05-SD15.zip | sd-v1-5-inpainting.ckpt | 03·04 필요. 선택형 생성 보정 |

## 2. P8에서 압축 해제

1. [NVIDIA 공식 드라이버](https://www.nvidia.com/en-us/drivers/)에서 실제 GPU에 맞는 CUDA 13 지원 드라이버를 설치하고 재부팅하세요. 명령 프롬프트에서 nvidia-smi로 GPU 이름과 메모리를 확인합니다. DLL 오류가 있으면 [Microsoft Visual C++ x64 런타임](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)을 확인하세요.
2. Install-Orbit-P8.cmd를 실행하세요. 함께 있는 ZIP들의 SHA-256을 확인한 뒤 기본적으로 사용자 홈 아래 OrbitP8에 풉니다. 이미 같은 폴더가 있으면 덮어쓰지 않습니다. D 드라이브에 풀려면 명령 프롬프트에서 `Install-Orbit-P8.cmd D:\`를 사용하세요. 대상 상위 폴더는 실제로 존재해야 합니다. Windows 경로 길이 제한을 피하려면 ZIP과 설치 위치 모두 짧은 경로를 쓰세요. 압축 해제 중 실패하면 표시된 P8- 임시 폴더를 확인하고 새로 실행하세요. 해시가 다르면 원본 ZIP과 해당 버전의 설치기를 다시 복사하세요.
3. 수동으로 설치할 경우 모든 ZIP을 같은 상위 폴더에 풀어 OrbitP8 한 폴더에 합치세요. 폴더 이름이 중복되면 안 됩니다. 이후 OrbitP8 안의 **Orbit-P8.cmd**를 실행합니다. 관리자 권한은 장치 드라이버와 SDK 설치 때만 필요합니다. Python과 ComfyUI를 별도 설치하거나 예전 전체 설치 스크립트를 실행할 필요가 없습니다.

## 3. 촬영 전 확인 순서

| 메뉴 | 확인할 내용 |
|---|---|
| 1 | Tk 초기화, 합성 12장 → 웹·UE GLB 내보내기 → H.264 MP4. P8-tests 아래 매번 새 폴더가 생성됩니다. |
| 3 | CUDA GPU 이름과 LIVE 분할 추론, 관절·심판 모델 로드 PASS 두 줄. 첫 로딩에 시간이 걸릴 수 있습니다. |
| 5 → 8 | 5번 창을 켜 둔 채 Orbit-P8.cmd를 다시 열고 8번으로 LaMa 256×256 보정을 확인합니다. ComfyUI는 127.0.0.1:8188, --offline 모드로 실행합니다. 기존 서버가 같은 포트를 쓰면 먼저 충돌을 해결하세요. |
| 4 | 드라이버, SDK, USB, FFmpeg, UE 5.8 설치 경로, ComfyUI 상태를 항목별로 확인합니다. 종료 코드만으로 모든 장치의 준비를 판단할 수 없습니다. |
| 7 | 아래 SDK 설치 후 ZED 2i로 HD720 30fps 3초 촬영합니다. 카메라를 사용하는 다른 앱을 닫고 권한 있는 장면으로 테스트하세요. P8-camera-*에 저장합니다. |
| 2 | Orbit Studio 시작. LIVE → AI Assist → 림 지정 → 후보 확인 → F8 저장 → MP4 재생 순으로 점검하세요. 학습 수집은 기본 꺼짐입니다. |
| 6 | UE 5.8 에디터로 기본 프로젝트를 엽니다. 첫 셰이더 준비 후 UE 렌더링을 별도로 시험하세요. |
| 9 | AI Training Studio 단독 실행. 01만 있으면 됩니다. 권한 있는 사진 폴더나 영상을 가져와 정점 등록 → 전후 재생 → 검수본 내보내기를 시험하세요. |

[학습 화면 안내](docs/TRAINING-STUDIO.md) · 향후 기기 변경 시 사용자 홈 BulletTime/captures/training은 설치 폴더와 별도로 관리하세요. 경기 전체에 대한 사용 권한과 이동 허가를 확인한 뒤 수집을 종료하고 세션 단위로 백업하세요. 현재 이주 ZIP에는 포함하지 않습니다.

## 4. ZED 2i

OrbitP8 안의 installers에서 **cuda_13.0.2_windows_network.exe** 실행 → 설치 완료 → **ZED_SDK_Windows_cuda13.0_tensorrt10.13_v5.6.1.exe** 실행 → 재부팅 순서입니다. 해당 버전이 준비돼 있으면 재설치 전에 4번으로 확인하세요. **CUDA는 네트워크 설치기라 인터넷이 필요합니다.** ZED의 일부 AI 기능도 최초 사용 시 추가 리소스 준비가 필요할 수 있습니다. [NVIDIA CUDA 설치 파일](https://developer.nvidia.com/cuda-13-0-2-download-archive) · [ZED SDK](https://www.stereolabs.com/developers/release/)

개발 PC에서 카메라 1대가 USB 2.0 FALLBACK으로 표시됐습니다. USB 3.x 데이터 케이블과 P8 본체 고속 포트를 사용하고 허브 없이 연결하세요. ZED Explorer에서 확인한 뒤 앱을 닫고 메뉴 4번과 7번을 실행하세요. USB 2.0이면 HD720을 시도하기 전에 연결부터 해결하세요.

## 5. Unreal 및 선택 장비

- [Epic Games Launcher](https://dev.epicgames.com/documentation/en-us/unreal-engine/install-unreal-engine?application_version=5.8)에서 **5.8.x만** 별도 설치합니다. 개발 PC 기준은 5.8.4입니다. 런처·엔진과 기존 UE 에셋은 포함하지 않았습니다. 프로젝트는 setup/P8/ZedBulletTime/ZedBulletTime.uproject입니다. Python, Sequencer, Interchange, MRQ 등 내장 플러그인을 켰습니다. ZEDLiveLink와 Stereolabs 외부 플러그인, C++ 빌드 도구는 기본 Python 촬영 및 내보내기에 요구하지 않습니다.
- 일반 위치는 사용자 홈, Program Files 또는 D 드라이브의 Epic Games/UE_5.8입니다. 다른 위치라면 명령 프롬프트에서 `set "UE_ROOT=E:\Epic Games\UE_5.8"` 후 같은 창에서 Orbit-P8.cmd를 실행하세요. 기존 UE 5.8 프로젝트를 지정할 때만 BT_UE_PROJECT에 .uproject 전체 경로를 설정합니다.
- CR-N300은 선택 사항입니다. 네트워크·FreeD 포트와 렌즈·동기 보정을 현장 기준으로 설정하세요. [현장 점검표](docs/CR-N300-FIELD-QA.md) 참고. NDI·Spout 수신기, 방송 장비 드라이버, 추가 3D 모델과 유료 API는 포함하지 않았습니다.
- 이 패키지는 기존 환경의 개인용 스냅샷입니다. Python 환경에 개발용 패키지를 덮어쓰지 마세요. 별도 개발 환경이 필요하면 requirements.txt와 [README](README.md)를 참고하세요. 로컬 모델·번들 라이선스는 각 공급사 조건을 따르세요. 유료 API·유료 모델 사용 금지, UE 5.9 변경 금지입니다.

## 진단 기록

설치한 OrbitP8 폴더에서 명령 프롬프트로 `Orbit-P8.cmd 4 > P8-doctor.txt 2>&1`을 실행하면 진단 로그를 남길 수 있습니다. 외부 전달 전 장비 번호와 사용자 경로를 확인하세요. [LIVE 안내](docs/LIVE-DIRECTOR.md) · [인수인계](HANDOFF.md)
