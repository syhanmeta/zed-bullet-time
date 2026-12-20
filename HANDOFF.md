# HANDOFF: 작업 인수인계 로그

> 이 파일은 작업자(AI 또는 사람)가 바뀔 때마다 갱신합니다. 규칙은 [AGENTS.md](AGENTS.md) 6~7절에 있습니다.
> **위의 세 절(현재 상태, 다음 할 일, 열린 질문)은 항상 최신으로 덮어쓰고, 세션 로그는 맨 위에 추가만 합니다.**

## 현재 상태

- codex/p8-training-studio에서 P8 개인 이전용 01~05 ZIP과 설치기를 준비했습니다. 이 PC의 사용자 홈 Orbit-P8-Transfer를 통째로 복사하세요. 소스만 Git에 포함합니다. P8-START.md 참고.
- 상단 AI 학습 또는 P8 메뉴 9에서 종료 세션과 외부 영상·사진을 검수하고 명시적으로 두 기준 모델을 학습·비교합니다. docs/TRAINING-STUDIO.md 참고. 기존 LIVE 수집은 자동 학습하지 않습니다.

- codex/training-capture에서 LIVE DIRECTOR → 학습 수집에 선택형 CAM 01 표본 수집, 후보 검수 및 확인된 정점 내보내기를 추가했습니다. docs/LIVE-DIRECTOR.md 참고. 학습·업로드는 실행하지 않습니다.

- codex/live-latency에서 LIVE CAM 01 샘플링·최신 대기 프레임 처리·SSDLite 후처리·후보 큐 확인을 최적화하고 분석 Hz, P95, 교체 수를 표시합니다. docs/LIVE-DIRECTOR.md 참고.

- codex/dynamic-court에서 농구 리허설의 동적 상단 경계 추적을 추가했습니다. --court --dynamic-court로 켜고 --zone과 함께 쓸 수 없습니다. docs/COURT-MODEL.md 참고.

- codex/court-line에서 첫 화면 라인 감지를 추가했습니다. 고정된 목재 농구 코트 전경에서 상단 경계를 미리 보고 적용합니다. 이전 분석 파일은 필요 없습니다.

- codex/auto-court 구현 92f0ed9를 origin에 게시하고 저장된 800프레임에서 상단 제외 결과를 재확인했습니다.

- codex/auto-court에서 기존 전체 화면 관절 분석의 tracks.jsonl을 이용해 고정 영상의 상단 제외 범위를 추천합니다. tools/qa_recovery.py로 복구와 영역 효과를 크기·겹침별로 비교합니다.

- codex/weak-recovery에서 농구 리허설에 선수 누락 복구 옵션을 추가했습니다. --court --pose --recover-players로 켭니다. 팀·재식별은 선택 사항입니다. 복구 관측은 tracks.jsonl에만 추가하고 ID와 이벤트 판정에 사용하지 않습니다.

- codex/occlusion-reid에서 농구 리허설에 가림 후 ID 복원(기본 꺼짐)을 추가했습니다. --court --pose --teams --reid 조합입니다. 두 경기에서 최근 검출을 우선해 ID 전환이 감소했습니다.

- codex/jersey-validation에서 농구 리허설 전용 유니폼 팀 구분을 추가했습니다. --court --pose --teams로 켜며 기본은 꺼짐입니다. 정점 시점 팀과 팀 일관성 평가 방법은 docs/COURT-MODEL.md 참고.

- codex/court-sideline에서 농구 리허설에 관중·벤치 제외 실험 옵션을 추가했습니다. --court --pose --sideline 조합이며 심판 제외와 함께 사용할 수 있습니다.

- codex/court-roles에서 농구 리허설용 심판 제외 옵션을 추가했습니다. 로컬 captures/ebard/roles1/roles.npz가 필요합니다. 재학습 및 검증은 docs/COURT-MODEL.md 참고.

- codex/court-boundary에서 리허설 관절 UI, 선택형 코트 영역, 관절 모드 일대일 전역 ID 연결 및 tools/qa_player_ids.py를 추가했습니다. docs/COURT-MODEL.md 참고. 기존 로컬 run1 가중치를 자동 탐색합니다.

- 2Hz 리허설 ID 만료와 데모 음향의 타이머 오차 수정. 리허설은 임시 폴더에서 완성 후 공개하며 누락·비정상 관절 입력을 거부합니다.

- 농구 리허설 --court --pose로 자동 관절과 단기 이동 기반 ID 연결을 선택합니다. docs/COURT-MODEL.md 참고.

- 공 반전 추론 선택 기능, 리허설 가림 복원·백보드 후보·선수 ID와 수동 관절점 광류·전광판 가점을 추가했습니다.

- codex/court-training에서 로컬 CourtNet과 정답 표시를 연결했습니다. docs/COURT-MODEL.md의 환경 변수 설정 필요.

- codex/basketball-vision에서 LIVE와 경기 리허설에 선택형 농구 분할 분석과 작은 농구공 분류기를 추가했습니다. docs/LIVE-DIRECTOR.md에 설치 조건과 표본 비교가 있습니다. Python 532개, Node 21개 통과.

- codex/live-director-v2에서 CAM 01 분석과 UI를 분리하고 후보 보존, 중요도·구도·깊이 기록, 지연 승인 구간 절단, 슛·블록 추정과 MP4 리허설을 구현했습니다. Python 526개, Node 21개 통과. docs/LIVE-DIRECTOR.md 참고.

- codex/highlight-library에서 UE 5.8 하이라이트 라이브러리와 고정 맵을 구현했습니다. docs/HIGHLIGHTS.md 참고. Python 515개, Node 21개 통과.
- 실제 UE 5.8.4 테스트에 모의 영상과 송출 기록을 사용했습니다. 송신 프로세스 성공과 방송 수신 확인을 구분하세요. UE 5.9 변경 및 유료 API·모델 사용 금지.

- 모의 전후면 MP4에 SIMULATION 표시. 모의 입력을 사용한 로컬 미리보기는 captures/Mixed06/preview/Highlight.mp4에 있습니다.

- 최종 코드 a0ef6ac 기준 Python 508개·Node 21개 통과. docs/SYNC-QA.md와 docs/sync-results.json 참고.

- 후면 RTSP 시작 시각과 FPS 추정 수정. 입력 품질에서 1초 내 재매칭을 별도 표시. 현장 검증표에 결과 기록란 추가.

- 하이라이트 합성에 시간축 보존과 timing.json 추가. tools/qa_hybrid.py 로컬 수신 QA.

- LIVE DIRECTOR 입력 품질 30초 통계와 JSON. 영상·주소 미포함.

- 테이크 검사에서 로컬 UE 리허설 가능. 신규 저장본부터 tilt_bias 포함. 구버전은 영상 전용.

- 단일 stop 신호 회귀 수정 후 관련 34건 통과. UEQ7 영어 실행 오류 0줄.

- LIVE 종료 시 PTZ 제어와 수신 정리 순서 분리. 지연 수집과 PNG 저장 독립 처리.

- 테이크 검사와 듀얼 렌더의 JPEG·시차 검증 통일. 정지점 수동 선택, CSV 지원.

- LIVE DIRECTOR → FreeD 진단 → 영상 정렬을 추가했습니다. 후면 영상 지연을 먼저, 팬과 영상의 상대 지연을 그다음 측정하세요. 실제 촬영 중에는 자동 적용하지 않습니다.

- UE 후면 렌즈 JSON을 선택한 뒤 임시 카메라 수신 명령으로 FreeD 기반 UE 카메라를 확인할 수 있습니다. 실제 광학 오차 및 축 부호는 현장 검증 대상입니다.

- UE 5.8 로컬 수신기가 ORA1 응답을 반환합니다. LIVE DIRECTOR에서 텍스처 그리기 지연과 후면·FreeD 연결 상태를 확인합니다.

- CR-N300 오프라인 점검에 시차 시험, LIVE DIRECTOR에 영상 시차 측정을 추가했습니다. 공통 표시등으로 3회 반복하고 다음 LIVE에서 실제 동작을 검증하세요.

- 3D 배치 → 배치 추천 → 동선 비교에서 4가지 합성 동선, 3가지 추적 방식을 검토합니다. 현장에서는 앞뒤 이동 시 정면 발 잘림과 실제 D1 방향·응답부터 확인하세요.

- LIVE DIRECTOR → FreeD 진단에서 수신각과 XC 명령 차이 및 수동 이동 응답을 조회합니다. 정상 도달한 측정값은 운영자가 선택하면 새 동선 리허설의 기본값이 됩니다.

- ZED·하이브리드 추적은 새 선택의 검출 번호 및 영역과 일치하는 결과로만 시작합니다. 큰 겹침에는 정지를 요청합니다. 촬영 종료와 입력 대기열의 정지 우선 처리를 보완했습니다.

- 동선 리허설에서 전후면 예상 화면, 3가지 추적 방식, 구간별 잘림 진단과 CSV를 제공합니다. 실제 모터 명령과 독립된 모의 실행입니다.

- `codex/live-framing`의 LIVE DIRECTOR 구도 추천은 CAM 01 확대 및 예상각 표시 전용입니다. CR-N300 → 3D 배치 → 동선 리허설에서 2인 교차를 점검합니다.

- `codex/rig-recommend`에서 3D 배치 → 배치 추천을 추가했습니다. 고정 ZED와 CR-N300 한 대를 가정합니다. 설치 범위와 목적을 정하고 위치 또는 각도만 탐색합니다. 미리보기는 기존 복원 기준을 직전 배치로 갱신합니다.

- `codex/rig-planner`에서 CR-N300 → 3D 배치로 진입하는 오프라인 시뮬레이터를 추가했습니다. 단일 테이크의 ZED 내부 파라미터와 줌별 Canon 렌즈 프로필을 지원합니다. 선택한 높이의 가시 면적을 계산하며 모터 명령은 보내지 않습니다.

- `codex/freed-zoom`에서 실측각 보정 창의 FreeD 수신 및 후면 통합의 다중 줌 렌즈 보정을 구현했습니다. 기준점 좌표 입력과 중앙 조준은 수동입니다. 줌 보간은 고정 초점, 동일 ID·해상도의 실측 구간에서만 적용합니다.

- `codex/ptz-alignment`에서 CR-N300 실측각 보정을 추가했습니다. 위치를 실측한 수평 설치 기준이며 기준점 세 개와 별도 검증점 한 개를 사용합니다. ZED 추적과 오프라인 점검에서 동일한 각도 계산을 사용합니다.

- `codex/canon-preflight`에서 CR-N300 오프라인 점검과 현장 검증표를 추가했습니다. 하이브리드 인계는 최신 검출에서 대상 소실이 지속될 때만 수행합니다. 실물 카메라 점검은 남아 있습니다.

- `codex/canon-tracking`에서 LIVE DIRECTOR의 ZED 추적, Canon 내장 추적, 하이브리드, 구도 고정, 수동 팬·틸트를 통합했습니다. 내장 모드는 카메라에 미리 연결한 XC 시작/종료 프리셋을 사용합니다. README의 CR-N300 추적 모드 절 참고.

- `codex/concert-production`에서 ZED AI 신체 추적을 활용한 3D 인물 분리, 웹 관객별 로컬 녹화, UE 뷰포트 기반 스테레오 공간 음향을 추가했습니다. README의 AI 인물 분리와 관객 카메라 녹화 및 UE 5.8 가상 공연장 절 참고.

- `codex/live-audio`에서 실시간 웹 관객 음향을 추가했습니다. 기본값은 꺼짐이며 테스트 음악이나 Windows DirectShow 입력을 선택합니다. 현재 UE 음향은 별도 선택 가능합니다. README의 웹 관객 실시간 음향 절 참고.

- `codex/ue-concert-stage`에서 UE 5.8 실시간 수신기에 임시 LED 공연장, 공연자 영역, 시작 시점과 자동 회전을 추가했습니다. README의 UE 5.8 가상 공연장 절 참고. 기존 전체 장면도 선택할 수 있습니다.

- `codex/concert-splats`에서 웹 관객의 가우시안 표현과 운영자의 인물 고밀도 옵션을 추가했습니다. 스캔과 실시간 송출 모두 지원하며 10바이트 포인트 규격은 유지합니다. README의 공연자 표현과 인물 고밀도 절 참고.

- `codex/live-concert`에서 가상 콘서트의 별도 실시간 3D 송출 기능을 추가했습니다. ZED 1대 또는 저장 테이크 리허설을 선택하며, 스캔·음원·시퀀스 내보내기는 기존 모드를 사용합니다. 인터넷 인증은 미구현입니다.

- `codex/concert-audio`에 공연용 PCM 음원 준비, 관객별 소리 켜기와 공연 시계 동기화, 스캔 기반 UE 5.8 패키지 내보내기를 추가했습니다. README의 공연 음원과 UE 5.8 시퀀스 절 참고. 생중계, 티켓 인증, 브라우저 자유 카메라 녹화는 미구현입니다.

- `codex/concert`의 Orbit Studio 상단에 3D 재생성과 가상 콘서트 작업 공간이 있습니다. README의 두 가지 작업 공간 절 참고. 촬영 후 3D 관람방과 독립 카메라까지 구현했으며 원격 실시간 공연 서비스는 미구현입니다.

- `codex/mixed-fps`에서 ZED FPS 선택, 두 카메라 시각 정렬, UE 5.8 에디터 실시간 수신을 추가했습니다. README의 다른 FPS 동기화 절을 먼저 읽으세요. 실기 PTZ는 월요일 이후 검증 예정입니다.

- `codex/camera-profiles`에 촬영 구성, 테이크별 카메라 선택, FreeD 지연 및 보간, 체커보드 렌즈 보정과 회전축 오프셋을 추가했습니다. README의 Orbit Studio 카메라 선택 절 참고. 실기에서 고정 줌·수동 초점으로 우선 검증하세요.

- `codex/canon-reconstruct`의 FreeD UDP, 대응점 보정, 후면 MoGe-2 보정, 통합 GLB 및 UE 카메라 경로를 README의 Canon 후면 통합 절에 정리했습니다. 합성 장면 검증을 마쳤고 실기 Canon은 미검증입니다.

- `codex/canon-hybrid`에 ZED 2i + CR-N300 선택 입력, XC 추적, 듀얼 리플레이 및 UE 회전 삽입을 구현했습니다. 실제 Canon 연결 정보가 없어 하드웨어 시험은 남아 있습니다. README의 Canon 절을 먼저 확인하세요.

- `codex/live-director`에 감지·후보 승인·자동 저장·리플레이 출력 및 선택 송출을 연결했습니다. 시작은 README의 LIVE DIRECTOR 절을 따르세요. BT_DIRECTOR_PYTHON 별도 환경을 사용합니다.

- `codex/object-layers`에서 Orbit Studio 객체 분리 β, SlimSAM 프롬프트, 실측 보호, UE 개별 액터를 추가했습니다. 기본 결과는 유지합니다. README의 객체 분리 절을 참조하세요.

- `codex/rig-quality`에서 새 AI 리그의 선택적 보정과 저장된 리그용 `refine-rig`를 추가했습니다. README의 품질 보정 절을 확인하세요.

- `codex/rig-expansion`에서 2단계 확장과 동일 경로 3종 검증을 추가했습니다. README의 2단계 확장 실험 참조.

- `codex/virtual-rig`에 AI 리그 β 실험을 추가했습니다. 기존 UE 경로와 분리된 명령이며 README의 AI 리그 절을 참조하세요.

- `codex/temporal-depth`에서 고정 카메라 시간축 보완과 정면 MoGe 혼합을 추가했습니다. README 시간축 깊이 통합 절 참조.

- `codex/depth-quality`에서 선택적 정면 깊이 보완 및 UE 정점 색상 개선을 적용했습니다. README 정면 RGB 절 참조.

- `codex/fusion-render`에서 Orbit Studio **UE 렌더**와 `bt render-fusion`을 연결했습니다. UE 5.8 실렌더 완료.

- 추가 브랜치 `codex/multiview`에서 정지 프레임 3D 통합을 지원합니다. README의 3D 통합 절과 아래 세션 로그 참조.

- **기준 브랜치**: `main` · 마지막 갱신: 2026-12-18 · Antigravity (Gemini 4 Neon) — **4× ZED 2i 360° 리그 대비 5대 핵심 업그레이드 구현 + 2차 독립 QA 리뷰/수정 및 전 파이프라인 검증 완료**
- **실제 환경으로 검증 완료**
  - **ZED 2i 실촬영 완료(2026-12-18)**:
    - **CUDA 13.0.88** + **ZED SDK 5.6.1** + **TensorRT 10.13.3** + **`pyzed 5.6`** (`C:\Users\MFC\venvs\zed-bt`, Python 3.15.2) 설치 및 `ZED Diagnostic` GPU/CUDA 통과.
    - **실물 ZED 2i(`S/N 37719865`, FW 1523)**: 팩토리 캘리브레이션 기준 **4mm 렌즈** 확인(`672×376`에서 `fx=fy=493.93`, `HFOV 68.5° × VFOV 41.7°`).
    - `captures/zed_live_test`(VGA 15fps, `NEURAL` 깊이, `--matte auto-fixed`, 30프레임, 유효 깊이 70.3%) → `export-web`(12.0 MB) · `export-gs`(36.0 MB) · `export-unreal`(16.1 MB) → **UE 5.8.4 임포트·주점 오프셋(`0.655 mm, 0.115 mm`)·MRQ 1280×720 PNG 렌더(3장) + ComfyUI LaMa 실인페인트(3시점 ~3.2s)** 전 파이프라인 실검증 통과.
    - `captures/zed_live_body`(**`--body BODY_38 --stream-save`**, 22프레임, 1.9s): `skeleton_body38_3.5` TensorRT 최적화 및 38개 관절/37개 본 스트리밍 디스크 저장 실검증 통과.
    - *(하드웨어 메모)*: 현재 연결된 케이블이 USB 2.0(`VID_0424&PID_2512`)으로 폴백되어 `HD720/HD1080`은 `CAMERA_FAILED_TO_SETUP`, `VGA 15fps`만 정상 동작. USB 3.0 지원 케이블 교체 필요.
  - **Unreal 5.8.4**(테스트 프로젝트 `D:\UnrealProjects58\ZedBulletTime`):
    - `import_bullet_time.py` 오류 0: GLB 60개 → StaticMesh 60개, 149프레임 시퀀스, 메시 축 매핑 오차 **0.0 cm**, 카메라 키 오차 6e-6, 가시성 키 정상.
    - **CineCamera 주점(`cx, cy`) 센서 오프셋(신규)**: UE 5.8.4 `MinimalViewInfo.calculate_projection_matrix` 부호 규약 실측 증명(`h_off = -sw * ((cx+0.5)/W - 0.5)`, `v_off = +sh * ((cy+0.5)/H - 0.5)`) → `export_unreal.py` + `import_bullet_time.py` 적용 및 실물 ZED 2i 임포트 확인.
    - **플러그인 확장 완료**: `MovieRenderPipeline`, `LiveLink`, `LiveLinkCamera`, `LidarPointCloud` 활성화(`.uproject.bak` 백업). **`ZEDLiveLink`**(66개 에셋) 및 **`Stereolabs` (`zed-UE5` v5.6.0, 292개 에셋)** 모두 UE 5.8.4 Editor/Game/Shipping 전 타깃 빌드·설치 및 헤드리스 기동 로드 검증 통과(`SlCameraProxy`, `ZEDCamera`, `ZEDFunctionLibrary`, `SpatialMappingManager` 모두 `True`, 오류 0).
    - **마네킹 리타게팅 실검증**: `bt/body_retarget.py`(순수 stdlib) + `export_unreal.py` + `import_bullet_time.py`. 실제 UE 5.8.4에서 `/Game/BulletTime/demo/AS_BulletTime_demo`(`SK_Mannequin`, 149프레임/18본 트랙, 점프 +45.0 cm 일치) 베이크 및 `BT_demo_Mannequin`(`SKM_Manny_Simple`) 바인딩 통과.
    - **Movie Render Queue 실GPU 렌더 검증**: `unreal/render_bullet_time.py`로 합성 `demo`(`0:5` 5장, `50:53` 점프·회전 3장) 및 **실물 ZED 2i(`zed_live_test`, `25:28` 3장)** 모두 1280×720 PNG 출력·육안 검증 완료.
  - **멀티 ZED 성능 개선(`bt/capture_zed.py`)**: 병렬 `grab` 스레드, `--stream-save`(실물 ZED 검증 완료), `--matte auto-fixed`(실물 ZED 검증 완료), 멀티 SVO 타임스탬프 정렬 재생 구현 및 `test_capture_zed.py` **52/52 통과**.
  - **4DGS / 3DGS 출력(`bt/export_gs.py`, CLI `export-gs`)**: 깊이 법선 기반 이방성 3DGS 바이너리 `.ply` + `manifest.json` + OpenGL `transforms.json` + `--matte-only`. `test_export_gs.py` **12/12 통과**, `demo`·`ring4`·실물 `zed_live_test` 출력 검증.
  - **ComfyUI 0.46.0 실제 서버(`D:\ComfyUI`, RTX 3070) 멀티 백엔드 검증(신규)**:
    - `--backend sd15 | lama | flux-fill` 구현 + `comfy/workflows/{inpaint,lama_inpaint,flux_fill,sv3d}_api.json` 4종 실서버 `GET /object_info` 스키마 검증 통과.
    - **`--backend lama` (`big-lama.pt`) 실생성 검증**: `demo` 5시점 ~11.2s, 실물 `zed_live_test` 3시점 ~3.2s — SD1.5 환각 객체 없이 자연스러운 배경 연장 육안 확인.
    - `ComfyUI-Manager v4.2.2`, `ComfyUI-Inpaint-CropAndStitch`, `comfyui-inpaint-nodes`, `big-lama.pt` 설치 완료.
  - **현재 PC(RTX 3070 8GB + ZED 2i + FFmpeg 9.1 + ComfyUI 0.46 + UE 5.8.4) 기능 보완·실검증(2026-12-18)**:
    - **ComfyUI 인페인트 실촬영 품질 보완** (`bt/comfy_stage.py`, `bt/comfy_client.py`, `bt/comfy_workflows.py`): 투영 전 깊이 경계 필터(`--edge-jump 0.04`) + 유효 깊이 고립 점 제거(`--island-erosions 2`) + `--backend auto`(GPU VRAM/설치 모델 기반 자동 선택) + 로더별 모델 폴더 안내 수정 + Windows LF 정규화. 실물 `zed_live_test` 9시점 LaMa 실생성 **9.06초**(벽면 플라잉 픽셀 점 45→0건, 육안 확인).
    - **환경 진단 & USB 2.0 복원력** (`bt/doctor.py`, `bt/capture_zed.py`): `python -m bt doctor` 신규(RTX 3070·ZED USB 2.0 폴백 허브 `VID_0424&PID_2512`·ComfyUI·FFmpeg·UE5 자동 점검) + `bt capture --usb2-fallback`(실물 ZED 2i `HD720@30 → VGA@15` 자동 폴백 5프레임 실촬영 통과).
    - **불릿타임 MP4/GIF 영상 출력** (`bt/export_video.py`, CLI `export-video`): 실물 `zed_live_test` 전체 불릿타임(`bullet_pc.mp4` 0.20 MB, `--use-ai` `bullet_ai.mp4` 0.28 MB), LaMa 전후 비교 부메랑(`lama_compare.mp4` / `.gif`), 실UE 5.8.4 MRQ PNG→`ue5_mrq_zed_live.mp4` 생성 검증.
    - **WebGL2 뷰어 업그레이드 & `bt view` 로컬 서버** (`viewer/*`, `bt/export_web.py`, `bt/preview.py`): 실시간 GPU 깊이 범위 클리핑(`uDepthRange`), AI 패널 원본/마스크 비교 + 3D 회전 자동 연동, WebM 캔버스 녹화(`● REC`). 실제 브라우저에서 실물 `zed_live_test`(30프레임 + LaMa 9시점) 전 기능·콘솔 오류 0건 검증 및 좌하단 AI 패널 비겹침 레이아웃 반영.
    - **ComfyUI 0.46 네이티브 3D 재구성 (`bt comfy 3d` + P8 3D 모델 설치 키트, 2026-12-18)**:
      - 최신 ComfyUI 0.46 코어 내장 3D 모델 12종(`moge2`, `triposplat`, `da3`, `sam3d_body`, `wan21_camera_1_3b`, `hunyuan3d_mv_turbo`, `hunyuan3d_2_1`, `trellis2_pixal3d`, `ultratex`, `wan22_camera_14b`, `flux_fill_dev`, `sv3d`) 조사·URL HTTP-200 검증 → `setup/manifest_3d_models.json` + `setup/install_comfy_3d_models.ps1` + `setup/README_COMFY_3D_MODELS.md` 구축.
      - `bt comfy 3d` CLI 및 API 워크플로(`moge_3d_api.json`, `triposplat_3dgs_api.json`, `hunyuan3d_mv_api.json`) 구현 + 실서버 3종 스키마 통과.
      - **RTX 3070 8GB 실생성 검증**: `moge2`(`zed_live_test` → 2.96 MB `.glb` + 고밀도 깊이·법선, **4.84초**), `triposplat` + `birefnet`(`demo` → 262,144 가우시안 `.ply` 17.83 MB + 360° 12시점 렌더, **43.07초**, OOM 0건).
    - **ComfyUI 인페인트 마스크 정책 완성 (`wip/claude-inpaint` 인수·버그수정·실검증, 2026-12-18)**:
      - 구 `wip/claude-inpaint`(`ebe6cd5`)의 **원거리 쉘(Far Shell)** (`build_shell`, `shell_region`, `--shell-depth`, `--no-shell`) + **화각 커버리지 정책** (`coverage_mask`, `hole_depth_hint`, `classify_holes`, `--outside fill|ai|keep`) + **반환각 배경 연장 프롬프트**를 `bt/comfy_stage.py`·`bt/comfy_workflows.py`·`comfy/workflows/{inpaint,flux_fill}_api.json`에 완전 통합.
      - 미완료 원인이었던 2가지 결함 수정: (1) `InpaintScene.render()` 1차 `splat=1`이 `d==0` 경계로 1px 번지던 halo를 `real_core = erode(~holes, 1)`로 해결(`yaw=0` 원본 일치율 `0.9699 → 0.9960`, 짧은 `--shell-depth 0.5m`에서도 실물 기하 우선권 유지), (2) `_inpaint_point_cloud`에서 `island_erosions`를 `filter_depth_edges` 이전 원본 유효 깊이에 먼저 적용하고 기본 `--edge-jump`를 `0.10`(`RENDER_DEPTH_TOL` 일치)으로 조정해 기울어진 바닥 연쇄 삭제 해소.
      - 전용 단위 테스트 4건 추가 및 실제 `D:\ComfyUI`(RTX 3070) 실생성 육안 검증 완료: `demo`(SD1.5, 5시점 **43.33초**, `yaw=0°` 0.0% / `±30°` 4.5~4.7%·환각 0건), 실물 `zed_live_test`(`--backend auto`→LaMa, 5시점 **8.91초**, `yaw=0°` 0.0%·결손 26.8% 원본 RGB 유지, `yaw=-30°` 4.3%).
      - `CLAUDE.md`에 **재작업 금지(Anti-Duplication Guard)** 추가 및 `wip/claude-inpaint` 로컬/원격 브랜치 종료(삭제).
  - **4× ZED 2i 360° 리그 대비 5대 업그레이드 + 2차 독립 QA 검증(2026-12-18)**:
    1. **`export-video` 360° AI 순환 보간 & 원거리 쉘 통합** (`bt/export_video.py`): `_blend_ai_view(..., wrap_360=True)`로 `315°→0°` 끊김 해소 + 점구름 경로를 `InpaintScene(draw_shell=True, edge_jump=0.10, island_erosions=2)` 단일 패스로 통합.
    2. **Hunyuan3D 2.0 MV 방위각 기반 슬롯 자동 매핑** (`bt/comfy_stage.py`): `assign_multiview_slots()`로 USB/시리얼 순서와 무관하게 월드 방위각 기준 `front/left/back/right` 최적 1:1 매핑 및 명시적 `--cam` 검증.
    3. **4캠 캡처 안정화·색감 통일·3D 바디 융합** (`bt/capture_zed.py`): `--exposure`/`--gain`/`--whitebalance` 균일 잠금(`pyzed 5.6` `VIDEO_SETTINGS` 실확인), `--matte world:r[,ymin,ymax]` 3D 월드 원통 매트, 혼합 해상도/FPS 가드, `--workers` P8 64코어 스케일링(최대 16), `_SkewGuard`(`--max-skew-ms`/`--drop-skewed`, 영구 스큐 1fps 스톨 방지 + `replay`/`stream`/`multi-SVO` 통합), `--body-cameras all` 3D 신뢰도 융합(`fuse_bodies` + `None` 안전 처리 + 프레임 간 지속 ID 추적 `prev_tracks` + `align_svo_units` 0프레임 보존).
    4. **중복 영역 제거 & 다중 인물 UE 마네킹/스켈레톤** (`bt/export_gs.py`, `bt/export_unreal.py`, `unreal/import_bullet_time.py`): 엄격 전순서(`cos / d`) `view_angle_overlap_mask`로 `--dedup-overlap` 적용(4캠 4DGS 스플랫 35.3%·Unreal GLB 29.8% 절감, 3캠 이상 Condorcet 구멍 0건) + `bodies.people` 다중 인물 리타게팅 및 UE 재실행 멱등성(`Joint_P<id>`·안전한 에셋명).
    5. **카메라별 USB 토폴로지 & ZED360 캘리브레이션 사전 점검** (`bt/doctor.py`): Windows `pnputil`/PowerShell UVC 비디오 루트(`PID_F880`) 기준 USB 2.0/3.x 판별(정상 USB 3.0 ZED 2i 오탐 방지) + PCI xHCI 컨트롤러당 >2대 과부하 경고 + `--calib` ZED360 광축 교차점 기반 360° 사각지대·시리얼 일치·Hunyuan3D 슬롯 검증.
  - **테스트 요약**: `python tools/handoff.py check` **ALL GREEN** (`pytest` 201 passed, `node` 20 passed, Python 3.8 AST 통과, 4캠 통합 E2E 통과, 독립 QA 1·2차 전 항목 해소).
- **구 Claude WIP 브랜치 (`wip/claude-inpaint`) 상태**: **완료·통합·삭제됨** (`ebe6cd5`의 모든 변경을 버그 수정·테스트·실검증까지 마쳐 `main`에 통합했으며, 중복 작업을 막기 위해 로컬/원격 브랜치를 삭제하고 `CLAUDE.md`에 재작업 금지 가드를 추가함).
- **아직 실물 미검증**
  - **ZED 2i USB 3.0 고해상도(HD720/HD1080) 촬영**: 현재 케이블이 USB 2.0으로 폴백 → USB 3.0 정품 케이블 교체 후 고해상도 촬영 및 인물이 프레임에 들어온 상태의 `BODY_38`→마네킹 실촬영 검증 필요.
  - **FLUX.1 Fill [dev] & SV3D 실생성**: 워크플로 스키마 검증은 완료, 모델 파일은 HF 라이선스 동의 후 다운로드 필요(특히 FLUX.1 Fill은 ThinkStation P8 48GB에서 실행 예정).
  - Firefox, Safari, 저사양 GPU.

## 다음 할 일 (우선순위)

- P8에서 짧은 경로에 설치하고 메뉴 1·3·5/8·4·7·2·6·9를 검증하세요. 사용 권한이 확인된 여러 경기에서 같은 경기의 구간별 ID를 통일하고 검수 후 평가하세요. 전후 시계열을 활용하는 분류와 경기 전체 이벤트 누락률·오탐 평가를 후속으로 분리하세요.

- ZED 2i 라이브와 UE 5.8 동시 부하에서 후보 판정 → mark 요청 → 클립 저장 시각 및 최대 표본 공백을 점검하세요. 실제 림 좌표와 덩크·슛 정답 영상으로 누락률과 오탐을 따로 검증하세요.

- CR-N300 팬·틸트·줌 영상과 시간 정렬된 FreeD 기록에서 동적 경계의 유실·재획득 및 선수 누락을 측정하세요. 현재 영상 기반 추정만 구현했고 림과 전광판은 고정 좌표입니다.

- 별도 고정 영상에서 첫 화면 경계와 관절 기반 영역 추천을 비교하세요. 첫 화면 방식은 기존 두 구간 원본 검증 완료. 관절 기반 추천의 500프레임 구간은 사후 비교만 있습니다. 이동 카메라에는 고정 경계를 적용하지 마세요.

- 별도 고정 카메라 경기에서 코트 영역을 적용하고 선수 누락 복구 전후를 비교하세요. 관중석이 보이는 구간과 선수 교차 구간을 구분하고 선수 크기별 오탐과 복구 건수를 확인하세요.

- 0.5~1.5초 가려졌다 다시 보이는 선수의 정답 사례를 모아 재연결 정밀도·복원율과 같은 팀 오연결을 측정하세요. docs/COURT-MODEL.md의 두 구간에서는 재연결 3건 모두 정답과 매칭되지 않았습니다.

- 독립 경기에서 실제 팀 A/B와 교차·가림 구간을 표시하고 가중치 0.1을 고정한 채 팀 사용 전후를 비교하세요. 팀 표시율·정확도와 ID 전환·누락을 분리해 측정하세요.

- 독립 고정 카메라 경기에서 교차·가림 구간의 정답 ID를 표시한 뒤 tools/qa_player_ids.py로 영역 사용 전후 누락과 ID 전환을 비교하세요. 심판 제외와 영역 옵션을 각각 비교하세요.

- 다른 중계 구간에서 벤치·관중 오탐 억제를 검증하세요. 현재 한 구간에서 두 필터 사용 시 ID 전환 131회, 팀 구분 추가 시 130회입니다.

- 신규 연속 경기에서 가림 복원 오차, 백보드 오탐, 선수 교차 시 ID 전환, 관절 드리프트와 전광판 가점 검수. 관중 제외 및 장기 재식별 검토.

- 공 전용 검증 개선 → 가림 복원 → 백보드 → 선수 ID·관절 → 점수·시간 반영 순서입니다.

- 고정 카메라 실제 경기에서 공 중심과 가림 구간을 라벨링해 별도 검증 세트로 평가하세요. 현재 공 추적은 실험 단계입니다. Auto 기본 활성화 금지. 렌더와 동시 실행 시 추론 지연도 측정하세요.

- 고정 카메라 실제 경기 영상에 정답 시각과 종류를 표시하고 rehearse --labels로 평가하세요. 전광판은 CLI 고정형 7세그먼트, 음량은 파일 분석만 지원합니다. 실시간 멀티모달 판정과 실장비 장시간 검증은 남아 있습니다.

- 실제 NDI·Spout 수신 상태와 1~3시간 운용 시 RAM·VRAM·저장 공간을 측정하세요. 슬롯 경로는 고정이지만 메시 임포트와 액터 재생성은 남습니다. 하이라이트 보관 경로는 자동 삭제하지 않습니다.

- docs/CR-N300-FIELD-QA.md의 공통 표시등·팬 정렬·입력 품질·저장 종료·UE 리허설을 실제 장비로 확인하세요. 모의 결과는 docs/SYNC-QA.md에 분리했습니다.

- 공연장 실측 렌즈와 동선을 사용해 추천 배치와 실제 양쪽 전신 가시 인원을 대조하세요. 40명 밀집 예시에서는 두 대 모두에서 전신이 보이는 인원이 0명이므로 인원 배치와 추가 시점을 검토하세요.

- 실제 CR-N300에서 D1 팬·틸트 부호와 각도 표시를 비교하고 원시 줌별 체커보드 프로필을 수집하세요. 별도 중간 줌 촬영으로 보간 오차를 검증하세요. docs/CR-N300-FIELD-QA.md에 기록표가 있습니다.

- [현장 검증표](docs/CR-N300-FIELD-QA.md)에 실제 장비 상태와 예상각·실측각 차이를 기록하세요. 현재 입력값 점검과 예시 실행을 구분하세요.

- 실제 CR-N300의 펌웨어 및 Auto Tracking Application 연동 설정 확인 후 시작/종료 프리셋을 먼저 카메라에서 검증하세요. XC 응답의 p 번호와 실제 추적 상태를 대조하고 ZED 소실 후 인계 대상 및 종료 시 구도 변화를 확인하세요. 실기 검증 전 자동 전환에 의존하지 마세요.

- 실사 BODY_18에서 손가락과 의상 잘림, 추적 손실과 복귀, 무선 관객의 2분 녹화, UE 카메라 이동과 출력 장치의 실제 음향 지연을 확인하세요. UE Audio Mixer 연동은 별도 작업입니다.

- 실제 ZED와 믹서 입력을 연결해 손뼉 동기와 장시간 드리프트, 장치 분리 후 복구를 확인하세요. 현재 장치 재연결은 송출 재시작이 필요합니다.

- 실사에서 무대 원점과 바닥 높이를 확인하고, 필요하면 자동 바닥 추정과 인물 분리를 추가하세요. UE 에디터의 로컬 뷰포트만 지원하며 관객별 UE 스트리밍은 미구현입니다.

- ZED 실사에서 고밀도 전환 전후의 손·머리 윤곽과 움직일 때의 밀도 변동, 송출 fps를 확인하세요. 저사양 모바일의 RGBA8 경로와 무선망 다중 접속도 현장 확인이 필요합니다.

- CR-N300 실기 RTSP 및 XC HTTP Digest 응답을 확인하고 공통 점멸로 지연을 측정하세요. 현장 좌표를 입력하고 좌우 예상각을 확인한 뒤에만 모터 추적을 켜세요. 실제 FreeD 회전 부호와 줌 값, 렌즈 왜곡, PTZ 헤드 회전 중심 오프셋을 실측하세요. 독립 촬영본으로 사람·공 실루엣과 바닥, 잔상 및 가림 해소 정확도를 재검증하세요.

- 농구 실제 경기에서 덩크·일반 점프·레이업·득점 실패를 라벨링하고 검출률, 오탐, 정점 시간 오차를 측정하세요. BODY_18 선수가 있는 실촬영, NDI/Spout 외부 수신, 실제 동기화 멀티캠 회전은 추가 검증이 필요합니다.

- 객체 분리는 실제 옆면 대조 촬영 후 배경 평면과 모니터 뒷판 위치를 교정하세요. 기존 색상 검사 한도를 유지하고 선택 영역 안팎의 잔차를 별도로 측정하세요.

- 실물 다중 ZED의 동기화·보정 오차와 융합 결과를 검증하고 실측 다중 시점으로 360° 렌더 테스트를 진행합니다.

> **실제 운용 PC(예정)**: Lenovo ThinkStation P8: Threadripper PRO 7985WX, **RTX 6000 Ada 48GB**, RAM 128GB.
> P8 이전은 `setup/README_P8_SETUP.md`와 GitHub Release `p8-setup-v1`으로 원클릭 재현 가능합니다.

0. **확인된 미수정 결함·운용 위험 8건 수정 (다른 AI 수정 예정 — 2026-12-19 팩트체크 완료, 코드 미수정 상태)**
   - **[높음] ComfyUI 3D 실패 시 이전 결과 삭제** (`bt/comfy_stage.py#L940`): `_prepare_out()`이 `_connect()` 전에 실행되어 실패 시 기존 `mesh.glb`/`index.json` 삭제 → 연결·검증 후 임시 스테이징 폴더에 완성 뒤 교체(`inpaint`/`sv3d` 포함 권장).
   - **[높음] 혼합 FPS 멀티 SVO 첫 프레임 이후 동기화 풀림** (`bt/capture_zed.py#L1746`): 최초 1회 정렬 후 매 스텝 각 SVO를 1프레임씩만 읽어 30fps+15fps 혼합 시 16번째 묶음에서 500 ms 드리프트 → 매 출력 시각 기준 스트림별 프레임 선택/동기 전진 필요.
   - **[높음] UE MRQ 렌더 시 기존 큐 전체 삭제** (`unreal/render_bullet_time.py#L397`): 에디터 공용 큐에 `delete_all_jobs()` 호출 → 전용 큐 사용 또는 이번 실행 잡만 관리.
   - **[중간] 부분 회전 영상(`orbit 90°` 등) 정지 후 `post` 구간 계속 멈춤** (`bt/export_video.py#L385,L395-L404`): 끝 `yaw != 0°`이면 `post` 구간도 `freeze_frame` `scene`(또는 `ai_samples`)만 재사용 → `post` 구간은 `shot.capture_frame`으로 렌더.
   - **[중간] 멀티캠 관절 융합에서 신뢰도 `0`을 가중치 `50`으로 처리** (`bt/capture_zed.py#L622`): 유한 좌표 + `conf == 0.0`이 `else 50.0` 분기로 들어가 관절이 끌림 → 누락/`NaN`과 명시적 `0` 구분.
   - **[중간] UE 스크린샷 스모크 테스트 1장째 중단** (`tools/ue_smoke.py#L89`): `step("screenshot", name=name, ...)`이 `def step(name, **kw)`와 인자명 충돌(`TypeError`) → `shot_name=name`으로 변경.
   - **[중간] `export-video --use-ai` 생성 프레임 불일치 미검사** (`bt/export_video.py#L375`): `_meta`를 버려 `index.json["frame"] != freeze_frame`이어도 그대로 합성 → 불일치 검사 추가.
   - **[중간] 웹 뷰어 전 프레임 GPU 텍스처 상주** (`viewer/viewer.js#L282`): 480×270 × 4캠 × 30fps × 60초 ≈ 5.6 GB VRAM → 재생 위치 주변 슬라이딩 윈도우/LRU 텍스처 캐시 도입.
1. **ZED 2i USB 3.0 케이블 교체 후 고해상도 + 실인물 `BODY_38`→UE5 마네킹 엔드투엔드 테스트**
   - `C:\Users\MFC\venvs\zed-bt\Scripts\python.exe -m bt capture --out captures/take01 --seconds 3 --resolution HD720 --fps 60 --body BODY_38 --matte auto-fixed --stream-save`
2. **ThinkStation P8 (48GB) 이전 후 48GB 3D 모델 팩 & FLUX.1 Fill [dev] / SV3D 실생성 검증**
   - `powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile p8_48gb`
   - HF 라이선스 동의 후 `-IncludeGated`로 `flux1-fill-dev.safetensors` · `sv3d_u/p.safetensors` 배치 → `bt comfy inpaint --backend flux-fill`, `bt comfy sv3d`(`SV3D_YAW_SIGN` 확정)

## 열린 질문 / 결정 필요

- P8 실제 드라이버·USB 대역폭·UE 동시 실행 성능과 경기별 정답 데이터의 사용 범위는 현장에서 확인해야 합니다. 정점 기준 모델의 실제 경기 성능은 미측정입니다.

- 고정 영상 초반 600개 표본으로 정한 경계가 경기 후반 원거리 선수까지 보존하는지는 확인이 필요합니다.

- 선수 높이 기준 18%가 원거리 카메라에서도 적절한지 미확인입니다. 작은 인물의 누락과 관중 오탐 사이의 균형을 검토해야 합니다.

- 최근 검출 우선 처리를 팀 구분 기본값에 적용할지는 추가 고정 카메라 경기에서 확인한 뒤 결정합니다. 현재 --reid로만 켜집니다.

- 현재 영상의 정답 ID 10개 모두 A/B 혼재가 있습니다. 가림·조명과 추적 오류의 영향을 구분할 실제 팀 주석이 필요합니다.

- 동시 렌더링 중 실측 VRAM 및 4대 동시 추론 가능 여부는 미확인입니다.

- 코트 밖 관중을 제외할 사용자 지정 경기 영역과 실제 연속 영상 ID 정답이 필요합니다.

- 현재 1분·3점 차 가점은 쿼터 구분이 없습니다. 실제 편집 기준과 대조 필요.

- 연속 가림과 백보드 모서리, 선수별 관절 및 경기 시계 정답이 있는 별도 경기 확보 필요.

- ~~자동 매트 프레임 간 깜빡임~~ → `--matte auto-fixed`로 해결(실물 ZED 검증 완료).
- ~~링 리그 멀티 SVO 재생~~ → `--svo cam0.svo2,cam1.svo2,... --calib zed360.json`으로 구현 완료.
- ~~언리얼 CineCamera 주점(`cx, cy`) 센서 오프셋 부호 규약~~ → UE 5.8.4 `MinimalViewInfo.calculate_projection_matrix`로 부호 규약 확정 및 적용 완료.
- `export-web --frames a:b`의 기본 정지 프레임은 구간의 가운데이고, 다른 단계는 테이크 전체의 가운데입니다. 구간만 내보낼 때는 모든 단계에 `--freeze`를 같이 주세요.

---

## 세션 로그 (최신이 위)

### 2026-12-21 · Codex · branch `codex/p8-training-studio` @ c921be2
- **요약**: 기존 미커밋 P8 이주 작업을 이어받아 Core·설치기 누락과 긴 경로에서 NumPy 네이티브 모듈 누락을 수정했습니다. AI Training Studio에서 검수·수동 정점·품질 검사·경기 분리 평가·기록 보기를 제공합니다.
- **변경 파일**:
    .gitignore                                    |  11 ++
     Orbit-P8.cmd                                  |  18 ++
     P8-START.md                                   |  53 ++++++
     README.md                                     |   6 +-
     Start-Control.cmd                             |   4 +
     bt/doctor.py                                  |  16 +-
     bt/render_fusion.py                           |   9 +-
     bt/rig_quality.py                             |   3 +-
     bt/studio.py                                  |   2 +
     bt/training_index.py                          |   7 +-
     bt/training_review.py                         | 215 +++++++++++++++++++++
     bt/training_studio.py                         | 261 ++++++++++++++++++++++++++
     bt/training_ui.py                             |   3 +
     bt/ue58.py                                    |  24 +++
     bt/virtual_rig.py                             |   3 +-
     docs/TRAINING-STUDIO.md                       |  20 ++
     setup/P8/ZedBulletTime/ZedBulletTime.uproject |  40 ++++
     setup/install_p8.in                           |  42 +++++
     setup/p8_lama.py                              |  21 +++
     setup/p8_run.py                               | 148 +++++++++++++++
     setup/pack_p8.py                              |  57 ++++++
     tests/test_p8.py                              |  58 ++++++
     tests/test_training_studio.py                 | 116 ++++++++++++
     23 files changed, 1116 insertions(+), 21 deletions(-)
- **테스트**: pytest : PASS  (632 passed, 2 skipped in 85.77s (0:01:25)) / node   : PASS  (pass 21 fail 0)
- **규약 변경**: 없음
- **검증 안 됨 / 주의**: 개발 PC RTX 3070에서 02~05 CRC, 5종 설치와 수정 Core 재추출, Tk·웹·GLB·H.264, LIVE·관절·심판 추론, 오프라인 ComfyUI LaMa 256×256 통과. 실제 P8·ZED·UE 실행, SD15 생성, 실경기 학습은 미검증입니다.
- **다음 작업자에게**: 개인용 런타임과 02~05 ZIP이 있는 원본 개발 폴더에서만 python setup/pack_p8.py로 재패킹합니다. 새 01과 설치기를 반드시 함께 교체하고 전송 폴더도 갱신하세요. 카메라와 UE 5.8 현장 테스트를 이어가세요.

### Codex · codex/training-capture · 이전 기준 5e0257e
- 수집은 기본 꺼짐, CAM 01 분석 JPEG 재사용, 일반 초당 최대 한 장 및 유사 프레임 제외, 후보 전후 각 1초 수집. 저장 요청과 검수 결과를 분리하고 tools/training_index.py로 종료한 세션을 내보냅니다.
- 25fps 300장 로컬 재생에서 수집 전후 모두 20Hz, 점프 후보 3건 동일. 임시 JPEG 122장, 누락 0. 합성 216,000표본 가속 검사, 저장 지연·용량 제한·검수 UI 테스트. 실장비, 실제 3시간 부하, UE 동시 실행은 미검증입니다.
- 전체 Python 625 통과 2 생략, Node 21 통과. 감지기 환경 관련 39개 통과. 모델 학습 및 외부 전송 없음.

### Codex · codex/live-latency · 이전 기준 0e67e33
- LIVE SSDLite 사람·공 후처리와 혼잡 시 기존 경로 복귀, 20Hz 위상 유지, 최신 영상 우선, 후보 전용 20ms 확인 및 화면 통계를 추가했습니다. tools/qa_live_director.py로 로컬 영상 속도를 측정합니다.
- 25fps 300장 분할 모드에서 10.17 → 19.58~20Hz, P95 207.9 → 31.4~31.9ms. 첫 실행 최대 간격 320ms, 반복 80ms. CPU 60개와 GPU 240개 입력 기존 검출과 일치. 합성 덩크 6종 FPS 통과. 실제 경기 후보 시점은 달라졌으며 하이라이트 정답, 실기 촬영, 저장·송출 및 UE 부하 검증은 남았습니다.
- 전체 Python 619 통과 2 생략, Node 21 통과. 별도 감지기 환경 LIVE 관련 33개 통과. 원본 버퍼·수동 저장·Auto 일반 점프 승인 규칙 유지.

### Codex · codex/dynamic-court · 이전 기준 8befea4
- 표본별 경계 추정과 안정화, 유실 시 전체 화면 복귀, Tk 고정 영역 전환, 분석 로그 및 이전 결과 재사용 검사를 추가했습니다.
- qa-reid-001 및 qa-sportsmot의 dynamic-final 원본 재실행. 경계 적용 724/800, 오탐 1157건으로 고정 1117건보다 많았습니다. 누락 1081건과 ID 전환 168회는 동일. 합성 틸트 별도 검증.
- Python 전체 610 통과 1 생략, Node 21 통과. 이후 합성 틸트 테스트 추가, 감지기 환경 92개 통과. Tk 전환 취소 및 명령 전달 확인. UE·LIVE·FreeD·실장비 검증은 수행하지 않았습니다.

### Codex · codex/court-line · 이전 기준 40332c0
- 목재색 전환점으로 상단 직선을 추정하고 9% 여유를 둔 영역을 미리보기로 제안합니다. 수동 네 점과 기존 영역 추천을 유지했습니다.
- qa-reid-001 및 qa-sportsmot의 line-final을 원본에서 재실행했습니다. 전체 화면 대비 오탐 합계 1485 → 1117, 누락 1081, ID 변경 168회 유지. 같은 영상에서 여유를 조정했으므로 독립 검증이 필요합니다.
- Python 607 통과 1 생략, 감지기 환경 88 통과, Node 21 통과. Tk에서 적용, 취소, 감지 실패 시 기존 좌표 유지와 CLI 전달을 확인했습니다. LIVE, 실장비 및 UE는 변경하지 않았습니다.

### 2026-12-20 · Codex · branch `codex/auto-court` @ 92f0ed9
- **요약** 이전 세션의 로컬 커밋을 원격에 게시하고 저장된 tracks.jsonl과 truth.jsonl을 대조했습니다. 이번 변경은 HANDOFF.md입니다.
- **검증** Python 600 통과, 1 생략. Node 21 통과. 사후 필터로 두 구간 합계 오탐 1,485 → 1,397건, 누락 1,081건 유지. 별도 zone-final 300프레임에서 오탐 196건, 누락 396건, ID 전환 43회 재확인.
- 원본 추론은 반복하지 않았습니다. 두 중계 구간 외 독립 고정 영상은 아직 검증하지 않았습니다.

### Codex · codex/auto-court · 이전 기준 a2a5406
- 기존 팀 분류·ID 복원·누락 복구 커밋을 확인했습니다. 상단 경계 제안, 영상 정보 대조, Tk 확인 단계 및 복구 QA 도구를 추가했습니다. README와 docs/COURT-MODEL.md 참고.
- 기존 800프레임 사후 비교에서 오탐 88건 감소. captures/qa-reid-001/zone-final 원본 재실행에서 오탐 226 → 196, 누락 396, ID 변경 43. 별도 고정 카메라 자료 검증은 남아 있습니다.
- Python 600 통과 1 생략, 감지기 환경 81 통과, Node 21 통과. Tk 영역 승인 및 명령 전달 확인. UE와 LIVE는 변경하지 않았습니다.

### 2026-12-20 · Codex · branch `codex/weak-recovery` @ 9c94f11
- 농구 리허설에서 앞뒤 동일 ID가 있는 짧은 공백에 실제 저신뢰도 검출을 복구합니다. bt/{player_recovery,rehearsal,sideline,highlight_ui}.py, tools/director_vision.py, tests/{test_player_recovery,test_jersey}.py, README.md, docs/COURT-MODEL.md, HANDOFF.md 변경. 좌표 규약 변경 없음.
- 로컬 captures/qa-sportsmot 및 captures/qa-reid-001의 reid1과 weak-final을 tools/qa_player_ids.py로 비교했습니다. weak1에서 오탐이 많고 weak2에서 ID 전환이 2회 늘어 경쟁 판단 범위를 복구 범위보다 넓혔습니다. 최종 800장에 64건 추가, 누락 49건 감소, 오탐 15건 증가. ID 전환 168회 유지. 기존 상자·ID, 공 검출·예측 및 이벤트 16건 동일.
- 시작 Python 588 통과, 최종 check와 entry 각각 598 통과(1 생략), Node 21 통과. Tk 옵션·로그, 워커 임계값, 출력 보존, 후보 충돌, 1,800회 이력 제한 확인. 4대 × 30 Hz × 60초 총 7,200장 중 대기열은 스트림당 최대 14개 표본(추가 직후), 4대 56개 분량의 메타데이터입니다. 복구용 이미지 이력은 없고 심판 분류 시 후보 증가로 배치가 커질 수 있습니다.
- 동시 추론 RAM·VRAM, LIVE·실장비·UE는 미검증입니다. 다음 작업은 튜닝에 쓰지 않은 고정 카메라 경기의 코트 안팎 오탐 비교입니다.

### 2026-12-20 · Codex · branch `codex/occlusion-reid` @ 4af6e4e
- bt/director.py, bt/jersey.py, bt/rehearsal.py, bt/highlight_ui.py에 최근 검출 우선과 1.5초 이내 이동·크기·색 기반 ID 복원을 추가했습니다. tests/test_jersey.py, README.md, docs/COURT-MODEL.md, HANDOFF.md 갱신. 좌표 규약 변경 없음.
- 시작 Python 586 통과, check 587 통과, 최근 검출 우선 테스트 추가 후 entry 588 통과(각 1 생략), Node 21 통과. Tk 연동, 기존 결과 보존, 2 Hz, 만료, 색 충돌과 모호한 후보를 확인했습니다.
- 로컬 captures/qa-sportsmot/{teams-verified,reid1} 500장과 captures/qa-reid-001/{base,reid1} 300장에 tools/qa_player_ids.py 적용. 전환 130→125, 57→43. 누락 717, 413 유지. 최종 코드로 저장 검출 재생 시 모든 ID가 원본 실행과 일치했습니다. 재연결만 끄고 재생해도 전환 수 동일. 정답에 대응하지 않은 재연결은 첫 경기 104·412번, 두 번째 경기 283번입니다.
- 4대 × 30 Hz × 60초 총 7,200장 중 스트림별 최대 46시점에 관측한 ID만 유지하고 ID당 추가 색 표본은 최대 7개입니다. 이미지 이력과 추가 GPU 추론 없음. 동시 구동 RAM·VRAM 실측, LIVE·장비·UE 검증은 하지 않았습니다. 다음은 실제 가림 정답 구간 확보입니다.

### 2026-12-20 · Codex · branch `codex/jersey-validation` @ 1370376
- codex/jersey-teams의 미커밋 7개 파일을 이어받아 팀 추정과 ID 연결을 마무리했습니다. 현재 색과 최근 과반이 다르면 미분류로 두고 이벤트는 정점 시점으로 조회합니다.
- 변경 파일은 bt/{jersey,director,rehearsal,highlight_ui}.py, tools/qa_player_ids.py, tests/test_jersey.py, README.md, docs/COURT-MODEL.md, HANDOFF.md입니다. 좌표 규약 변경 없음.
- 시작 Python 583 통과, 최종 586 통과(각 1 생략), Node 21 통과. Tk 연동·로그, 기존 결과 보존, 교차와 1,800회 관측을 테스트했습니다. 팀 처리 추가 상태는 스트림당 RGB 표본 80개와 활성 ID당 투표 7개·이력 40개입니다. 4대 × 30 Hz × 60초는 총 7,200장으로 640×360 RGB를 모두 쌓으면 약 4.63 GiB입니다. 현재 프레임만 참조해 4장 기준 원본 약 2.64 MiB이며 팀 처리는 CPU 전용입니다. 동시 추론 RAM·VRAM은 미측정입니다.
- captures/qa-sportsmot/input.mkv를 teams-verified에 재실행했습니다. 500장 검출 상자 동일, sideline/teams/teams-verified ID 전환 131/133/130, 모두 누락 717. 정점 팀 10건 일치. 정답과 매칭된 3,758건 중 팀 표시 2,406건, 선수별 최다 팀 일치 2,297건입니다.
- 튜닝 구간만 검증했습니다. 다음은 독립 경기 팀 정답 확보 및 비교입니다. LIVE·ZED·UE는 변경하거나 실측하지 않았습니다.

### Codex · codex/court-sideline · 이전 기준 7468d7a
- 관절과 상대 높이 기반 관중·벤치 제외 및 단기 가림 보호를 추가했습니다. captures/qa-sportsmot/sideline에 튜닝 구간 재실행 결과가 있습니다. 심판 필터 대비 오탐 2996건 감소, 선수 누락 74건 증가. 별도 경기 검증 필요.
- Python 579 통과 1 생략, 감지기 환경 60 통과, Node 21 통과. Tk 체크박스 연동과 CLI 전달 확인. LIVE와 UE는 변경하지 않았습니다.

### Codex · codex/court-roles · 이전 기준 519e708
- 농구 리허설 --roles, 로컬 학습기, MOT 정답 변환 도구를 추가했습니다. E-BARD 평가에서 심판 351/373 검출, 선수 2/1536 오제외.
- captures/qa-sportsmot의 baseline과 roles 비교에서 500프레임 오탐 5552 → 4246, 누락 643과 ID 전환 142는 동일합니다. 비상업용 평가 자료와 가중치는 Git에서 제외했습니다.
- Python 576 통과 1 생략, 감지기 환경 57 통과, Node 21 통과. Tk 옵션 전달 확인. 실시간 처리·현장 장비·UE 검증은 하지 않았습니다.

### Codex · codex/court-boundary · 이전 기준 99031ac
- 직전 커밋의 2Hz ID 유지와 임시 폴더 공개 방식을 유지했습니다. 관절 검증 이후 코트 영역 필터를 적용하며 제외 상자와 남은 관절 인덱스가 섞이지 않도록 검사했습니다.
- Python 569개 통과, OpenCV 1개 생략. 감지기 환경 관련 테스트 50개 전부 통과, Node 21개 통과. 임의 소규모 할당 1,000건을 완전탐색과 대조. Tk UI 네 점 및 CLI 전달 확인.
- captures/ebard/zone-final-{2,10,30}은 정지 장면 반복 GPU 검사입니다. 각 10개 ID, 0개 이벤트. 실경기 장기 추적 및 실장비·UE 검증은 수행하지 않았습니다.

### 2026-12-20 · Codex · branch `codex/court-training` @ 30ba895
- 최종 check Python 560 통과, 1 생략, Node 21 통과. 감지기 Python에서 생략된 OpenCV 검사를 포함한 관련 테스트 41개 통과.
- bt/live_sound와 tests/test_live_sound에서 데모 블록 순번을 타이머 오차와 분리하고 HTTP 테스트 15회 연속 통과. bt/director, bt/rehearsal, tests/test_court_tracking에서 2Hz 연속 ID와 실패 시 출력 보존, 잘못된 관절 데이터 검증.
- GPU 리허설 2·10·30Hz 정지 입력 각각 17개 ID. 18장 관절점 4,102개 재현, 공·골대·예측 좌표 동일. 실제 경기 연속 영상 및 ZED·UE 미검증.
- 코드 변경 전 첫 check에서 tests/test_live_sound.py::test_stream_shared_clock_and_shutdown 실패. Python 547 통과, 1 실패, 1 생략. Node 21 통과. 2Hz 정지 영상에서 첫 사람 ID가 1, 18, 35, 52, 69, 86, 103, 120으로 바뀜.

### 2026-12-20 · Codex · branch `codex/court-training` @ 3612b1d
- 전체 검사 Python 548 통과, OpenCV 1 생략, Node 21 통과. GPU 감지기 환경에서 실제 추론과 tracks.jsonl 출력을 확인했습니다.
- tools/director_vision, bt/court, director, rehearsal에 선택형 로컬 Keypoint R-CNN과 수평 이동 기반 ID 연결 추가. test_court_tracking에서 교차·가림·정렬·기존 출력 보존 확인.
- E-BARD 검증 180장 중 매 10번째를 이어 붙인 18장에 사람 검출 300건과 관절 4,102점 기록. 장면 전환으로 후보 1건이 발생해 실제 경기 하이라이트 평가에 사용하지 않습니다. 실제 연속 경기·장비·UE 미검증. 다음은 관중 제외와 연속 경기 ID 검증입니다.

### 2026-12-20 · Codex · branch `codex/court-training` @ 43442a2
- 최종 check Python 546 통과, OpenCV 1건 생략, Node 21 통과. 감지기 환경에서 사각형 검출·신뢰도 0 제외·손목 4px 이동을 별도 확인했습니다.
- tools/court_net, court_motion, director_vision과 bt/court, rehearsal 및 test_court_tracking 변경. 반전 추론으로 같은 시험 JPEG 공 TP 95 FP 11 FN 54. 기존 가중치를 사용했습니다.
- 관절은 첫 화면 수동 점 기반이며 백보드는 윤곽 후보입니다. 실경기 연속 정답, 실물 카메라, UE는 미검증입니다. 다음은 별도 연속 경기 검증입니다.

### 2026-12-20 · Codex · branch `codex/court-training` @ 24ad274
- 중단된 bt/court*, director UI·worker, highlight_ui, rehearsal, tools/*court*, director_vision과 test_court_tracking을 인수했습니다. 학습 경로 설정과 지연 화면 만료를 보완했습니다.
- 초기 Python 541개, Node 21개 통과. E-BARD 시험 6경기 180장 JPEG 경로 공 정밀도 85.7%, 재현율 60.4%. 실제 ZED·PTZ·UE 미검증. 다음은 검증 경기에서 공 개선 확인입니다.

### Codex · codex/basketball-vision · 분할 분석 및 농구공 실험
- NBA 중계 세 구간의 같은 285장에서 인물 검출 표본 93 → 265장. 합성 CNN 초기 후보는 유니폼과 전광판 오탐이 많았습니다. 명암·주변 인물·시간 필터 조정 후 공은 어빙 드리블 2장에서만 확인했습니다. 덩크/블록/슛 분류 성공 0건. 일반 점프 자동 저장은 실험 모드에서 제한합니다.
- 기존 로컬 모델과 합성 가중치 사용. 최종 CLI 합성 56장 중 인물 19장, 공 후보 17장, 이벤트 0개. 실제 감지기 워커에 단색 4장을 보내 빈 결과를 확인했습니다. 실물 카메라와 UE는 미실행.

### Codex · codex/live-director-v2 · 경기 분석과 리허설
- 분석 프레임은 @analysis, 미리보기는 @live로 구분합니다. mark 명령에 옵션으로 중요도와 구도 두 필드를 추가했습니다. 기존 5·9개 필드 명령도 지원합니다.
- 3시간 분량 합성 좌표 216,000개에서 지정한 180개 정점을 모두 확인했습니다. 모의 ZED 지연 승인에서 121프레임, 정점 인덱스 90을 확인했습니다. 로컬 SSDLite로 합성 MP4 56샘플 중 사람 5샘플, 공과 후보 0건. 실경기 정확도 검증 자료가 아닙니다. UE와 유료 서비스는 실행하지 않았습니다.

### Codex · codex/highlight-library · UE 5.8 하이라이트
- 8회 반복 MRQ와 90프레임 단일 카메라 렌더, SQLite 300건 재시작 확인. UE 저장 중 Slate 재진입으로 같은 작업을 두 번 받는 문제를 수정했습니다. 5.8 한국어 시작 자동 테스트 오류 15줄은 기존과 동일.
- UE 에디터를 다시 열어 3개 Data Asset의 소스와 재생 횟수를 확인하고 별도 데모에서 BP_HighlightPlayer 기본 참조, 1280×720 텍스처 재생 검증. 데모는 로컬 captures/HLQA/OrbitReplay58.zip에 있으며 Git에는 포함하지 않습니다.

### Codex · codex/optical-sync · 모의 입력 표기
- 전면 mock + RTSP 리허설의 두 화면에 SIMULATION 표시. 변경 후 관련 33건 및 실제 인코딩 100장·표기 확인. README와 검증표 로컬 링크 확인.

### Codex · codex/optical-sync · 최종 회귀
- UEQ10 기본 언어 재시험 68개 관측, 67개 응답과 전체 소거 1회. 시작 오류 15줄 재현. 실기 카메라와 모터는 미검증. 시간축 합성·신호 중단·저장본 검사·RTSP 리허설 결과를 docs/SYNC-QA.md에 기록.

### Codex · codex/optical-sync · RTSP 시작 버스트
- Mixed03에서 15fps가 125fps로 측정된 원인 확인. 수정 후 Mixed04~06 실시간·저장 후 모두 56/56, 총 168장 매칭. 각 5장 공백과 MP4 100장 확인. 7가지 혼합 FPS 10분씩 171,000 프레임 매칭 누락 없음.

### Codex · codex/optical-sync · MP4 시각 보존
- Mixed01 30/15fps 모의 입력 H.264와 UDP. 저장 후 56/56 FreeD 매칭, 실시간 50/56. 의도적 5장 공백과 실제 100프레임 MP4 확인. 시간축·검사 21건.

### Codex · codex/optical-sync · 입력 품질
- 직전 전체 Python 488 + Node 21 통과. 이후 입력 품질 관련 46건 확인. 60/30 모의 29.93초 창에서 연속 누락 19장, 재사용 890장 구분.

### Codex · codex/optical-sync · 저장본 UE 리허설
- UEQ9 --camera --review --english 송신·실제 픽셀·임시 액터·ACK 30건. test_take_review 12건. UEQ8은 모의 설정 source 누락으로 실행 전 중단 후 수정.

### Codex · codex/optical-sync · UE 언어 비교
- UEQ7 --camera --dropout --english 68개 측정. 기본 언어 로그와 비교. 엔진 설정 파일은 수정하지 않음.

### Codex · codex/optical-sync · 회귀 점검
- 단일 stop.wait() 사용 시 중복 is_set() 검사로 모의 종료 신호 조기 감지. Node 21건 통과.

### Codex · codex/optical-sync · 종료 시 후면 보존
- 가상 ZED + 지연 120ms 후면과 디스크 실패 2건 확인. 실기 PTZ 정지 응답은 현장 점검 필요.

### Codex · codex/optical-sync · 테이크 검사
- tests/test_take_review.py 10건. 합성 테이크 시차 초과 및 손상, Tk 정지점 변경과 원본 보존 확인.

### Codex · codex/optical-sync · FreeD 영상 지연 추정
- bt/pose_sync.py와 pose_sync_ui.py에서 12초간 수신한 JPEG의 중앙부 이동을 D1 각도와 비교합니다. 동작은 측정에 한정됩니다. 테스트 16개, 합성 96조건 오차 중앙값 2ms, 최대 4ms. 센서 지연 분리와 현장 검증은 남았습니다.

### Codex · codex/optical-sync · 임시 UE 후면 카메라
- bt/ue_lens.py에서 주점과 왜곡을 보정한 중심 투영 및 광학 오프셋을 계산합니다. unreal/orbit_live.py의 --camera 옵션은 별도 transient CameraActor만 관리합니다.
- UE 5.8 격리 시험 UEQ4 정적 30건, UEQ5 장애 복구 67건, UEQ6 움직이는 줌 7단계 30건에서 텍스처와 자세를 검증했습니다. 시험용 합성 데이터입니다. 관련 Python 테스트 13개 통과.

### Codex · codex/optical-sync · UE 텍스처 응답 및 단절 복구
- UE 5.8 격리 프로젝트에서 4:3 정면과 16:9 후면 픽셀·FreeD 30쌍, 30응답. 2차 실행 전체 P95 167.605ms, 중간 시퀀스 5개 누락. 장애 시험 67건에서 5단계 확인. UE 시작 중 플러그인 실행 전 LogAutomationTest Condition failed 15건은 별도 원인 미확인. Python 445개, Node 21개 통과.

### Codex · codex/optical-sync · 광학 시차 측정
- bt/optical_sync.py와 optical_sync_ui.py에서 밝기 변화의 시차를 매칭하고 현재 세션의 다음 촬영에만 적용합니다. 고정 모드만 허용합니다. 관련 테스트 34개, 합성 조건 560건 통과. 실물 검증은 남았습니다.

### Codex · codex/live-framing · 배치별 동선 비교 및 최종 QA
- bt/motion_compare.py와 motion_compare_ui.py에서 후보를 비교하고 첫 누락 시점으로 이동합니다. tools/qa_motion.py로 docs/motion-qa.csv 144건 재현 완료. 기본 2인 교차 14 → 29/31, 앞뒤 이동 9 → 22/31. 정면 추가 거리 약 0.57m는 예시 화각에 한정합니다.
- 최종 Python 412개, Node 21개 통과. pytest 스레드 예외를 오류로 처리했습니다. 로컬 앱 화면은 ~/BulletTime/Framing01에 있습니다. 실물 카메라는 구동하지 않았습니다.

### Codex · codex/live-framing · FreeD 명령 대조
- bt/ptz_feedback.py와 ptz_feedback_ui.py에 비교, 정지 확인, 도달 오차, 오차 그래프와 CSV 추가. 장비에 이동 요청을 보내는 기능은 없습니다. 관련 테스트 19개 통과. UDP는 로컬 D1 패킷으로, 반응 시간은 합성 시계열로 시험했습니다.

### Codex · codex/live-framing · 추적 명령 검증
- bt/capture_zed.py의 CommandInbox는 저장 이벤트 순서를 유지하고 조준 업데이트를 합칩니다. bt/canon.py가 target_seq와 target_box를 반환합니다. 테스트 396 Python + 21 Node 통과. 장비 제어는 모의 테스트로 확인했습니다.

### Codex · codex/live-framing · 지연과 시야 진단
- bt/motion_review.py에서 초당 12번 자세를 계산하고 3Hz로 가시 시점을 집계합니다. 기본 P2의 250ms·30°/s 조건은 27/31, 1000ms·5°/s 조건은 7/31입니다. 실제 속도와 지연을 측정한 값은 아닙니다. 관련 테스트 24개 통과.

### Codex · codex/live-framing · 실시간 구도와 모의 동선
- bt/framing.py, framing_ui.py, framing_demo.py. guide on/off는 미리보기 깊이만 전환합니다. 검출 시퀀스로 깊이를 조회하고 0.45초 지연 시 폐기합니다. Shift 클릭은 PTZ 우클릭과 독립적입니다.
- 기본 배치와 추천안의 양쪽 고정 전신 시점은 0/31과 29/31. 저장된 ZED 두 테이크에서 실제 SSDLite로 52프레임 처리, 인물 검출 0건. 추적은 합성 입력으로 검증했으며 실기 검증은 남았습니다. Python 379개, Node 21개 통과.

### Codex · codex/rig-recommend · 촬영 목적별 설치 위치 추천
- bt/rig_search.py에서 격자 탐색과 고정 시드 진화 탐색을 결합했습니다. bt/rig_search_ui.py에서 비동기 계산, 입력 변경 시 결과 무효화, 취소, 후보 선택과 미리보기를 제공합니다. 모터에 연결하지 않습니다.
- 합성 6×4m, 4명, 기본 화각에서 335개 후보. 3D 재구성 35.7 → 88.7점, 세 높이 평균 겹침 34.4 → 82.4%. 앱 화면은 ~/BulletTime/RigSearch01/Recommend.png 및 Preview.png에 저장했습니다.
- 1·4·40명과 세 목적의 9조합을 추가 확인했습니다. 실물 검증은 남았습니다.
- Windows 감지 프로세스 종료 시 파이프 예외로 자원 정리가 중단되는 문제도 수정했습니다. 최종 Python 365개, Node 21개 경고 없이 통과.

### Codex · codex/rig-planner · 3D 배치와 사각지대 비교
- bt/rig_plan.py의 투영과 160×160 단면 계산을 bt/rig_plan_ui.py의 Tk 뷰에 연결했습니다. 기준 저장은 창 안에서만 유지합니다. 설치값 반영은 설정 초안만 수정합니다.
- 합성 예시로 카메라 높이의 6×4m 면, 수평 화각 100°/62°, 정면·후면 정렬, CR-N300 Z −6 → −8m에서 겹침 52.4 → 78.6%, 사각 3.8 → 0.0%. 화면은 ~/BulletTime/RigPlan01/RigPlan.png와 Top.png에 저장했습니다. 실제 현장, 가림, 깊이 품질은 미검증입니다.
- 해석적 면적 비교, 드래그 역투영, 비대칭 주점, 줌 보간, UI 복원 및 취소 포함 Python 354개, Node 21개 통과.

### Codex · codex/freed-zoom · D1 자동 각도 수집 및 줌 보정
- bt/freed.py의 stable_pose는 정지 구간의 중앙값을 사용합니다. 로컬 UDP와 Tk의 네 행에 모의 D1 패킷을 전송해 팬 기준 177.5°, 틸트 −1.2° 복원을 확인했습니다. 흔들림·줌 변경·취소도 검증했습니다.
- bt/lens.py와 rear_calibration, rear_fusion, rear_picker에서 줌별 내부 파라미터·왜곡·광학 중심 보정을 연결했습니다. 다중 JSON 선택 또는 CLI --lens 인자 여러 개를 지원합니다. calibration.json과 active_lens.json에 전체 보정과 적용값을 구분해 저장합니다.
- Python 347개, Node 21개 통과. 후면 CLI 회귀 테스트는 합성 깊이를 주입해 다른 줌에서의 재사용과 GLB 출력을 확인했습니다. 실제 카메라·실사 렌즈 및 ComfyUI 재추론은 이번 검증에 포함되지 않았습니다.

### Codex · codex/ptz-alignment · 라이브 팬·틸트 보정
- bt/canon_alignment.py에서 팬 기준 방향과 틸트 보정량을 추정합니다. 검증점 악화 등 품질 검사를 통과해야 설정 초안에 반영할 수 있습니다. 수동 명령과 프리셋에는 적용하지 않습니다.
- python -m tools.check_canon_alignment 합성 500개 중 498개 채택, 독립 검증점 오차 중앙값 2.81° → 0.18°. 검증점이 악화된 두 건은 차단했습니다. 실제 CR-N300 보정은 현장 검증표를 사용하세요.
- Tk 보정 창과 취소·적용, 부호·각도 래핑·검증점 오류 포함 Canon 42개, 전체 Python 342개와 Node 21개 통과.

### Codex · codex/canon-preflight · 모터 명령 없는 리허설
- bt/canon_preflight.py에서 Driver의 두 출력 경로를 메모리 기록으로 대체했습니다. 주소와 계정은 보고서에서 제외합니다. CR-N300 설정 창의 오프라인 점검으로 접근합니다.
- 이전에는 유효하지 않은 깊이 또는 각도도 인계로 이어질 수 있었습니다. ptz lost와 ptz hold를 분리하고 짧은 소실 시 같은 ID를 재추적하도록 변경했습니다.
- Canon 34개, 전체 Python 334개, Node 21개 통과. 모의 장비·Tk UI로 검증했으며 실제 모터 이동과 카메라 내부 상태는 검증하지 않았습니다.

### Codex · codex/canon-tracking · XC 프리셋 연동
- bt/canon_tracking.py에서 모터 명령을 직렬화합니다. ZED 소실 후 Canon에 한 방향으로 인계하고 복귀 시 OFF 프리셋 응답과 운영자 확인을 요구합니다. 펌웨어 1.8.0의 프리셋 연동 경로이며 카메라 내부 상태를 직접 조회하지 않습니다.
- 로컬 XC 응답, 시간 초과, 신호 손실, 각도 제한, 제어 차단, Tk 모드 선택 등 Canon 관련 27개 통과. 전체 Python 327개와 Node 21개 통과. 실제 카메라로 명령을 보내지 않았습니다.

### Codex · codex/concert-production · 인물 분리, 관객 녹화, UE 공간 음향
- bt/performer.py에서 뼈와 관절 주위의 점을 송출 전에 선택합니다. 미추적 시 빈 패킷을 전송합니다. ring4 고밀도 합성 스캔 30/30 프레임 성공. 실사 입력은 미검증입니다.
- Chrome 두 관객으로 tools/live_browser.cjs URL 출력폴더 --audio --record 실행. ~/BulletTime/OrbitProduction02/MyView.webm을 수신하고 MP4로 별도 변환했습니다. 약 3초간 카메라 전환과 음향을 테스트했습니다.
- UE 5.8의 unreal/test_live_cloud.py에 ORBIT_STAGE_VIEW=front, ORBIT_SPATIAL=1 사용. ~/BulletTime/ConcertUE06/frames.json에서 72프레임과 64개 음향 블록, 영상 나이 중앙값 466ms, 좌우 게인 0.74/0.47 → 0.47/0.74, 원래 카메라 복원과 임시 액터 정리를 확인했습니다. Windows WinMM을 쓰며 UE 엔진 믹서 및 현장 청취 검증은 별개입니다.
- 전체 Python 312개, Node 21개 통과. CR-N300 내장 자동 추적 제어는 기존 ZED 기반 XC 모터 제어와 구분해야 합니다. 이 변경에는 Canon 제어 수정이 없습니다.

### Codex · codex/live-audio · 실시간 웹 음향
- bt/live_sound.py는 80ms PCM 블록 최대 8개를 메모리에 보관합니다. sound/마지막번호 응답은 little-endian uint32 순번, float64 공연 시각, int16 모노 샘플로 구성됩니다. viewer/concert.js는 Web Audio 시계가 움직인 뒤 연속 재생을 예약합니다.
- Python 309개, Node 21개 통과. Chrome 두 관객의 서로 다른 시점에서 합성음 28개와 24개 블록의 예약 사이 2ms 초과 불연속은 모두 0건이었습니다. 측정 순간 영상 프레임 나이는 두 화면 모두 약 436ms였습니다. 음소거 후 저지연 전환과 스캔 음원 회귀 테스트도 통과했습니다.
- DirectShow 장치 1개 검색. 실제 마이크는 열지 않았습니다. FFmpeg 합성 사인파로 파이프 처리와 입력 중단을 검증했습니다. 음향 출력 장치에서의 실제 립싱크와 장시간 운영은 미검증입니다.

### Codex · codex/ue-concert-stage · UE 5.8 가상 공연장
- unreal/concert_stage.py의 LED 무대와 영역 필터를 concert_cloud.py에 연결했습니다. UI는 송출 ready 이벤트의 surround에 따라 시점을 제한합니다. 기존 명령은 raw로 동작합니다.
- Python 307개, Node 21개 통과. UE 5.8 에디터에서 ring4 고밀도 합성 리허설로 네 시점을 촬영했습니다(~/BulletTime/ConcertUE02). ConcertUE04/frames.json은 자동 회전 한 바퀴에서 수신한 164프레임, 평균 13.84fps, 마지막 수신 시점 359.76°, 카메라 복원 성공 및 잔존 Orbit 액터 0개를 기록합니다. 물리 ZED와 수동 키보드 조작은 미검증입니다.
- unreal/test_live_cloud.py는 테스트 프로세스 전용입니다. ORBIT_STAGE_VIEW 설정 시 저장하지 않고 빈 맵으로 전환하므로 작업 중인 에디터에서 실행하지 마세요.

### Codex · codex/concert-splats · 공연자 고밀도 샘플링과 가우시안 표현
- bt/concert.py의 cloud와 bt/concert_live.py의 publish가 원본 RGB-D에서 선택적으로 밀도를 높입니다. viewer/stage.js는 깊이 비교 후 색을 누적하며 프레임버퍼를 구성하지 못하면 원본 점으로 돌아갑니다. 학습형 3DGS와 UE 셰이더는 포함하지 않습니다.
- Python 306개와 Node 21개 통과. Chrome 두 관객의 독립 전환과 시점, 고밀도 30프레임 스캔과 음원, 4카메라 합성 리허설(짧은 구간 12.4~13.5fps)을 확인했습니다. Tk 1000/1280/1600px에서 옵션 표시와 선택을 확인했습니다.
- tools/splat_compare.py와 tools/splat_browser.cjs로 ~/BulletTime/ConcertSplat01/Compare.png를 생성했습니다. ring4 프레임 10 전체 포인트 변환 12회 중앙값은 기본 9.2ms, 고밀도 15.5ms였습니다. 파일 읽기, 전송, 화면 그리기는 제외했습니다.

### Codex · codex/live-concert · 실시간 포인트 클라우드 송출
- 전체 Python 305개, Node 21개 통과. 엄격한 검사에서 미정리된 HTTPError 및 테스트 파일을 확인해 명시적으로 닫도록 수정했고 최종 python -m pytest -W error 305개 통과. Start-Control.cmd가 선택하는 가상환경에서도 리허설을 확인했습니다. SDK 입력은 fake_pyzed를 사용했습니다.
- bt/concert_live.py는 ZED SDK와 테이크 리허설을 처리합니다. bt/concert.py의 Room 안에서 live/마지막번호 요청에 최신 한 프레임만 응답합니다. 4바이트 big-endian JSON 길이, UTF-8 메타데이터, 점당 10바이트의 기존 RGB-D 포맷입니다. viewer/concert.js와 stage.js는 개별 카메라, 키 기반 추적 거리와 원기둥 범위의 합성을 지원합니다.
- unreal/concert_cloud.py는 UE 5.8 LiDAR Point Cloud 플러그인과 임시 액터를 씁니다. ~/BulletTime/ConcertLive03/frames.json은 4대 합성 리허설에서 실제 UE가 받은 30개 프레임입니다. 147번에서 180번까지 약 2.08초, 4개 중간 번호를 건너뛰었습니다. 같은 폴더의 Concert.mp4는 웹 관객 화면, ~/BulletTime/ConcertLive02/preview.png는 데스크톱과 모바일 크기의 Chrome 화면입니다. 실기 카메라와 외부 기기는 미검증입니다.

### Codex · codex/concert-audio · 공연 음원 동기화와 UE 5.8
- bt/concert_sound.py의 음원 변환은 48kHz 스테레오, 합성 데모는 24kHz 모노입니다. viewer/concert.js는 AudioContext로 방 시각에 맞춰 재생합니다. 데모와 서로 다른 두 브라우저 창의 소리 시작·음소거, 오프라인 HTML, 2초 스캔 반복, 운영자 설정 및 내보내기 버튼을 확인했습니다. 실제 스피커 출력 지연은 미측정입니다.
- bt/concert_ue.py에서 준비된 스캔과 같은 테이크의 텍스처 메시를 생성하고 unreal/import_concert.py가 전용 맵과 시퀀스를 저장합니다. ~/BulletTime/ConcertQA03/Afterglow.html 및 ue/ue_result.json 참고. 4대 합성 스캔으로 2초, 30fps, 30개 메시, 60개 시퀀스 프레임, 멤버 0 팔로우, +100ms 지연을 반영한 60프레임 음원까지 확인했습니다. 실제 Unreal 5.8 맵 /Game/OrbitConcert/Concert_78a5c0ce46/Stage, 시퀀스 LS_Concert_78a5c0ce46. 에디터 로그 기준 가져오기에 약 3분이 걸렸습니다.
- 첫 전체 테스트에서 test_doctor_standard_8gb_usb2_fallback의 LaMa 추천 검증이 실패했습니다. 단독 검사에서는 통과하고 전체 실행에서 재현되어 GUI 테스트 종료 뒤 메인 스레드에서 Tk 순환 참조를 정리하도록 했습니다. 최종 Python 302개, Node 21개 통과. UE를 다시 열어 저장된 오디오 범위 0~60(끝 제외), 카메라 위치·회전 6개 채널에 각각 60개 키를 확인했습니다. ue/saved_result.json 참고.

### Codex · codex/concert · 스캔 기반 가상 카메라 관람
- 전체 회귀 테스트 Python 299개, Node 21개 통과.
- bt/concert_ui.py는 데모와 RGB-D 테이크, 신규 5초 ZED 촬영, 임시 스캔 및 관람방 제어를 맡습니다. bt/concert.py가 무대 중심 상대 좌표와 RGB, 점 크기를 10바이트씩 기록합니다. 전용 서버는 허용한 관람 자산만 제공합니다. viewer/concert.* 및 stage.js에서 서버 시간과 관객별 시점을 분리합니다.
- ~/BulletTime/ConcertQA02에 4대 합성 테이크 30프레임, stage.png, reverse.png, mobile.png, scan.png, Afterglow.html이 있습니다. Chrome 두 탭과 모바일 크기에서 독립 팔로우, 회전, 확대, 멀티뷰 스캔을 확인했습니다. 실제 휴대폰 LAN, 실물 ZED 신체 추적, 긴 공연 및 다중 접속 부하 검증은 남습니다.

### Codex · codex/mixed-fps · 혼합 FPS와 UE 동기 미리보기
- 전체 회귀 테스트 Python 295개, Node 21개 통과.
- bt/frame_sync.py와 bt/canon.py가 SDK·PTS 시각을 매핑하고 후면 최근접 프레임을 선택합니다. tools/canon_feed.py의 파이프 헤더가 <ddI로 바뀌어 두 모듈을 같이 배포해야 합니다. bt/ue_live.py와 unreal/orbit_live.py는 선택형 로컬 TCP JPEG 미리보기입니다. UE에서 자동으로 씬을 수정하지 않습니다.
- ~/BulletTime/SyncUE2/rates7.json은 7가지 10분 모의 결과, test.json은 실제 UE 5.8에서 30/59.94 합성 스트림을 받아 렌더 타깃 중심 픽셀 30쌍을 읽은 결과입니다. 59.94fps 파일로 OpenCV 수신 291장 확인. 명령줄은 README 참고. 실기 RTSP, 실제 노출 시차, 장시간 UE 처리량은 미검증입니다.
- 다음 단계는 고정 줌, 공통 LED, 유선망에서 30/59.94와 60/59.94의 실제 시차·재사용·누락·GPU 처리량을 측정하는 것입니다. 싱크 카드 추가만으로 ZED 2i 노출 동기화는 불가합니다.

### Codex · codex/camera-profiles · 카메라 구성과 렌즈 보정
- bt/camera_profiles.py에 LIVE와 저장 테이크 출력 정책을 분리했습니다. 후면 파일이 없는 정지점은 듀얼 자동 출력을 건너뜁니다. bt/freed.py는 한 ID를 고정하고 렌즈 상태 전환 시 보간을 중지합니다.
- tools/calibrate_lens.py는 OpenCV 별도 환경에서 실행합니다. bt/lens.py와 rear_calibration.py는 원본 픽셀 대응점과 보정된 MoGe 입력을 사용합니다. 줌 연속 보간은 지원하지 않습니다.
- ~/BulletTime/LensQA02에서 합성 체커보드 37장으로 측정한 RMS 0.117px. take/pairs.json 앞 40점으로 보정하고 뒤 20점을 원본 픽셀로 재투영해 평균 2.630 → 0.035px. 전체 60점으로 실제 ComfyUI MoGe와 UE 5.8에서 verified/ue/Fusion.mp4 생성, 1280×720 90프레임, 중간 시점 바닥과 벽에 빈 영역이 남습니다. 테스트 서버 종료. 실물 Canon의 회전 부호, 렌즈와 수신 지연은 미검증. Python 286개와 Node 21개 통과.

### Codex · codex/canon-reconstruct · 후면 통합
- bt/freed.py는 송신 IP·D1 체크섬을 검사하고 bt/canon.py에서 수신 시각을 맞춥니다. bt/rear_picker.py와 rear_calibration.py는 대응점 보정, rear_fusion.py는 로컬 MoGe와 정면 실측을 사용합니다. 기본적으로 캡처 후 운영자가 대응점을 지정합니다. 사용법은 README 참고.
- ~/BulletTime/RearQA01 아래 take는 합성 120° 장면, result는 첫 통합, verified는 최종 결과, quality.json은 각 시도 지표입니다. verified/compare.mp4는 초기(왼쪽)와 최종(오른쪽) 비교입니다. UE 맵 /Game/BulletTime/Fusion_001676804f/Map_Fusion_001676804f. 분리 액터 2개, 1280×720 30fps 90프레임입니다. 중간 버전 final 폴더 대신 verified를 사용하세요.
- 정면 15mm 초과 새 충돌 0, 후면 채움률 97.09%, 합성 인물·공 영역에서 정답 깊이 ±15cm 비율 64.44%. 실제 카메라에서는 미검증이며 동일한 합성 장면에서 튜닝한 수치입니다. Python 281개, Node 21개 통과. ComfyUI 테스트 서버를 종료했습니다.

### Codex · codex/canon-hybrid · ZED + CR-N300
- bt/canon.py, canon_ui.py, dual_replay.py, tools/canon_feed.py와 LIVE/DIRECTOR를 연결했습니다. ZED 원본과 후면은 별도 파일입니다. 제어 IP를 비워두면 각도만 미리 봅니다. 실제 후면 RGB로 3D를 생성하지 않습니다.
- ~/BulletTime/CanonQA_01/live/replay_20261219_193030_53f16/take_20261219_193041은 실물 ZED VGA 15fps와 합성 영상 파일을 쓴 테스트입니다. 60/60 매칭, 절대 수신 시각 잔차 중앙값 6.13ms, 최대 18.05ms. 서로 다른 장면이므로 노출 시각 검증은 아닙니다. 저텍스처/가림으로 ZED 자체 보정 생략 경고가 발생했습니다. Director_d1d46fa9/Highlight.mp4는 79프레임입니다. ~/BulletTime/CanonQA_01/UE/Highlight.mp4는 UE 5.8 맵 Fusion_dacbfcb6ed에서 렌더한 45프레임을 삽입한 124프레임 결과입니다.
- python -m tools.check_canon_rtsp로 로컬 H.264 RTSP 수신을 확인했습니다. 테스트에서는 로컬 HTTP XC 수신 및 명령 거부, 고정 설치 각도, 대상 소실, 창 숨김, 누락 프레임, 30/59.94fps 혼합 등을 확인했습니다. 전체 Python 274개, Node 21개 통과. 실제 Canon 카메라 모터, 펌웨어별 권한, 선수 추적 정밀도는 미확인입니다.

### Codex · codex/live-director · LIVE DIRECTOR
- bt/director.py의 규칙과 bt/director_ui.py의 운영 패널, tools/director_vision.py의 로컬 SSDLite 검출, tools/director_send.py의 선택 송출을 추가했습니다. 입력 mark의 seq는 1부터 시작하는 ring.pushed이고 테이크 event_frame은 0부터 시작합니다. 별도 프로세스에서 느린 분석은 건너뜁니다. bt/highlight.py가 출력 실행, bt/editor_pool.py와 unreal/render_fusion.py가 전용 UE를 관리합니다.
- 실PC 결과는 ~/BulletTime/DirectorQA_02. live 폴더는 실제 ZED 2i VGA에서 화면 분석과 F8 저장 버튼을 호출해 47프레임을 저장했고 MP4 91프레임과 재생 요청을 확인했습니다. rig는 기존 orbitA01 22번의 UE 및 ComfyUI 12뷰 비교에서 69.54% → 92.65%로 MRQ 알파 커버리지가 증가했습니다. 45프레임 UE 회전, 최종 92프레임. 최종 UE 맵 폴더는 Fusion_f0dc68b16b입니다.
- ring3는 합성 ring4, pose는 합성 MOCK_16으로 각 169프레임이며 UE 맵 폴더는 각각 Fusion_d65c2d2467, Fusion_c21d5d450f입니다. 90개 회전 프레임 평균 채움률은 기본 32.47%, 간격 조정 58.47%, 배경 추가 73.54%입니다. 측면 구멍과 질감 단절이 남습니다. 테스트용 전용 UE 1개로 8개 작업을 처리했고 유휴 종료도 확인했습니다. ComfyUI 테스트 서버를 종료했습니다.
- Python 262개, Node 21개 통과. 덩크와 점프 분류 및 자동 저장은 검출 상자 시퀀스로 검증했습니다. 실제 영상에 선수가 없어서 실제 검출 성능은 미확인입니다. 네트워크로 보내지 않고 NDI 전송 함수를 대체해 BGRA 169프레임을 검사했습니다. 로컬 Spout은 합성 169프레임 송신 호출 성공, 수신은 미확인입니다.

### Codex · codex/object-layers · 객체 분리와 UE 개별 액터
- `bt/object_layers.py`, `bt/object_picker.py`, `tools/slimsam_boxes.py` 추가. 앱에서 드래그한 상자 좌표를 명령으로 전달하는 것까지 확인했습니다. 실제 생성은 CLI로 실행했습니다. ComfyUI 테스트 서버를 종료했습니다.
- ~/BulletTime/captures/orbitA01/quality01/best.glb 기준. objects02는 2개 패널, objects03은 1개, objects05는 실측 보호 후 1개입니다. 최종본은 objects02/01_plane.png와 objects03/background.png를 재사용했습니다. UE 맵 /Game/BulletTime/Fusion_7347f878aa/Map_Fusion_7347f878aa. objects05에는 comparison.mp4, qa.json, scene.glb와 분리 파일이 있습니다.
- Python 248개, Node 21개 통과. 렌더 비교는 기존 색상 기준 탈락, 후방 오차 증가. README에 수치와 재현 방법을 기록했습니다. 일반 곡면은 합성 테스트만 완료했습니다.

### Codex · codex/rig-quality · 품질 보정 2회
- `bt/rig_quality.py`와 Studio 보정 횟수 및 저장된 리그 보정 버튼을 추가했습니다. 기존 실행은 보정 0회입니다. `tests/test_rig_quality.py`에 고립 면, 카메라 배치, 회귀 감지, 자동 복구, 색 변화와 면 ID 검사가 있습니다.
- 실제 orbitA01/rig45와 기존 왕복 렌더를 재사용해 단계별로 두 번 보정했습니다. 결과는 orbitA01/quality01/best.glb, sweep.mp4, comparison.png, result/Fusion.mp4입니다. UE 맵은 /Game/BulletTime/Fusion_d0bb72e739입니다. 통합 버튼 인자와 자동 거부 로직은 별도 테스트했습니다. ComfyUI 테스트 프로세스는 종료했습니다.
- 실측 대비 15mm 초과 앞쪽인 정면 픽셀은 전후 각 8개입니다. 전체 화면 손실 평균 0.081%p, 급격한 잔차 변화 1,237 / 37,155,632. 실측 측면은 없어 형상 정확도 검증은 남아 있습니다. 다음 실험은 실제 옆면 기준 영상으로 중복 표면과 모니터의 변형을 평가하는 것입니다.
- 전체 Python 242개, Node 21개 통과. 입력 일치 검사 추가 후 관련 16개와 양쪽 보정의 재현성 확인 완료.


### Codex · codex/rig-expansion · 30°에서 45°로 확장
- 실제 검증은 기존 orbitA01/rig01/rig.glb를 재사용해 rig45에 2차 리그를 실행하고 원본 스윕을 별도로 렌더했습니다. 자동 연결 경로는 모의 테스트로 확인했습니다. 기존 1차 결과가 있으면 그 파일로 `--arc 45 --sweep`만 실행하세요.
- rig45/three_stages.mp4는 이 실험용 3분할 영상입니다. 자동 비교본은 overall.mp4와 sweep_qa.mp4입니다. 최종 UE 시퀀스는 /Game/BulletTime/Fusion_15cf31b905입니다. 반복 시 합성 오차가 확대될 수 있어 실제 측면 기준 영상과 비교가 필요합니다.
- Python 232개, Node 21개 통과. 테스트용 ComfyUI 종료. 전체 입력 메시 배열 보존 확인, 2차 61,290면 추가, 498,422면.


### Codex · codex/virtual-rig · UE 가상 카메라 실험
- `bt/virtual_rig.py`, Studio AI 리그 β 버튼, 임포터의 고정 카메라 컷 분기, `tests/test_virtual_rig.py` 추가. 기존 렌더러의 실행 함수 공유. Python 230개 및 Node 21개 통과.
- 사용자 BulletTime/captures/orbitA01 아래 rig01(temporal_blend 기반, +30° 깊이 제외)과 rig_sensor(temporal_only 기반, 12대 채택)에서 원본 정점/색상/삼각형 보존 확인. rig01/sweep_qa.mp4는 4초 좌우 비교입니다. 맵은 /Game/BulletTime/Fusion_3919b12e72(리그), Fusion_a900215fd4(왕복), Fusion_fb5d4b141e(시간축 전용 입력의 리그)입니다. 로컬 테스트용 ComfyUI는 종료했습니다.
- 다음 실험은 실제 측면 실측과 비교하고 모니터 가장자리의 이중 표면과 오인식된 후면을 줄이는 것입니다. 점유율은 형상 정확도가 아닙니다.


### Codex · codex/temporal-depth · 정지점 결측 복원
- `bt/temporal.py`, fuse --temporal, Studio 옵션, `tools/temporal_qa.py` 추가. 합성 ring4 4개 마스크 결측 93개 중 53개 복원. orbitA01은 정면 혼합 1,839픽셀입니다.
- 최종 결과는 orbitA01/fusion/temporal_blend.glb, UEtemporal_blend/Fusion.mp4 및 qa_0/3/4.json, 레벨 /Game/BulletTime/Fusion_b5508724cf 입니다. UEtemporal8은 TSDF 직접 삽입 실험, UEtemporal_final은 중간 단계이며 최종본은 UEtemporal_blend입니다.
- 그룹 0~2로 혼합 가중치를 조정하고 3~4로 확인했습니다. 단독 시간축 필터는 그룹 3에서 단순 중앙값보다 5% 초과 오차 픽셀이 늘었습니다(391→460). 정면 혼합은 두 그룹 모두 중앙·평균·90백분위 오차가 감소했습니다. 별도 촬영과 유사한 색의 이동 물체에서 추가 검증이 필요합니다.


### Codex · codex/depth-quality · 정면 깊이 보완 및 UE 비교
- 단일 카메라에서 `--front-moge`로 원본 색상과 지역 스케일 보정 적용. UI는 정면만 처리하고 측면은 CLI로 지정합니다. 기존 실측과 측면 전용 경로 유지.
- `orbitA01/fusion` 아래 UE02(기존), UEquality8/4(격자 비교), UEdetail4(Nanite 해제), UElayered(정면 별도 레이어, 측면 뒤쪽 허용)를 비교했습니다. 최종 레벨은 `/Game/BulletTime/Fusion_b43d282e01`, 영상과 quality.json은 UElayered 아래에 있습니다.
- `tools/depth_qa.py`로 32/64픽셀 블록 교차검증 및 알파 점유율을 재현합니다. 다음 검증은 실제 측면 카메라를 정답으로 사용해 모니터 주변 가림과 중복 표면을 평가하는 것입니다.


### Codex · codex/fusion-render · 통합 메시 UE 5.8 자동화
- `bt/render_fusion.py`가 법선과 COLOR_0을 포함하는 GLB 및 정지 구간 전용 manifest를 준비합니다. `unreal/render_fusion.py`는 새 맵을 만들고 기존 임포터와 MRQ 모듈을 사용합니다. 실행 시 새 이름으로 저장합니다.
- 실제 orbitA01 22번 프레임은 `/Game/BulletTime/Fusion_30e66f84e7`, 합성 ring4는 `/Game/BulletTime/Fusion_0c4215b3c2`에 저장했습니다. 사용자 BulletTime 아래 `captures/orbitA01/fusion/UE02`, `RingUE01`에 영상과 보고서가 있습니다. 초기 UE01은 명령행 인용 오류로 중단했고 runpy 방식으로 수정했습니다.
- 45장과 90장의 연속 번호, 해상도, 단색 여부와 H.264 길이를 확인했습니다. 단일 카메라 미관측부는 검게 보입니다. 실제 다중 카메라는 아직 검증 전입니다.


### Codex · codex/multiview · 정지 프레임 융합
- 전체 테스트 Python 214개, Node 21개 통과.
- `bt/fusion.py`, GLB COLOR_0, Studio 3D 통합 버튼, `tests/test_fusion.py` 추가. 기존 UE 경로와 독립적입니다.
- ring4 합성 4대 30번 프레임에서 공유 격자점 12,509개. 실물 orbitA01 22번에서 실측 정점 26,232개의 위치와 색상 모두 유지. 좌우 MoGe 스케일 보정 후 겹침 구간 중앙 상대 오차 3.93%, 4.42%. 실측 51,094 → 보완 61,762 삼각형. 모델은 사용자 BulletTime/captures/orbitA01/fusion 아래에 두었으며 Git에 포함하지 않았습니다.


### Codex · LIVE 리플레이 · `codex/live-replay`

`bt/live.py`는 축소 프리뷰 및 상태 창을 담당합니다. `bt/capture_zed.py`에서 LIVE 이벤트 저장 완료를 수신해 `bt/control.py`가 별도 처리 큐로 웹 출력을 시작합니다. 테스트는 모의 4대에 대해 버퍼·카메라별 FPS, 이벤트 연속 2건, 자동 재생 URL과 이전 뷰어 접속, 저장 시각과 후속 구간을 확인합니다. 실제 4대 USB 대역폭, 동시 렌더 부하, 모션 정렬 및 브라우저 재생 육안 확인은 현장 QA 대상입니다.


### Codex · Orbit Studio · `codex/studio-ui`

`bt/studio.py`에 모니터·카메라 전환·썸네일 탐색·정지점 지정·설정/로그 UI를 구성했습니다. `bt/control.py`는 기존 CLI와 연결하며 새로운 테이크를 고르면 정지점과 AI 사용을 초기화합니다. 검토는 저장된 RGB 시퀀스를 사용하며 실제 불릿타임은 브라우저에서 재생합니다.


### Codex · 통합 컨트롤 앱 · `codex/control-app`

진입점은 `Start-Control.cmd` / `python -m bt control`, 구현은 `bt/control.py`입니다. GUI는 기존 CLI를 자식 프로세스로 실행하고 로그를 표시합니다. 합성 촬영, 뷰어 HTTP 응답, 모의 ComfyUI, MP4, UE 에셋 내보내기를 `tests/test_control.py`로 검증합니다. 리플레이 저장·종료도 모의 ZED로 확인했습니다. GUI를 통한 실장비 촬영 및 실모델 생성은 현장 검증 대상입니다.


### Codex · 코드 리뷰 8건 수정 · `codex/review-fixes`

ComfyUI 결과 보존, 혼합 FPS SVO 매 틱 정렬, 신뢰도 0 관절 제외, 부분 회전 후 동작 복원, AI 정지 프레임 검사, UE 큐 보존·스크린샷 콜백, 뷰어 텍스처 캐시를 반영했습니다. 전체 QA는 pytest 207개와 Node 21개 통과. 합성 테이크에서 WebP를 디코딩해 후반부 5프레임이 모두 다른 것도 확인했습니다. SVO와 UE는 모의 입력·API, 뷰어는 텍스처 생성·해제 모의 테스트 기준입니다. 실물 4카메라와 실제 UE·브라우저 GPU에서 변경 후 통합 검증이 남아 있습니다.


### 2026-12-19 · Antigravity (Gemini 4 Neon) · branch `main` · 외부 QA 지적 8건 팩트체크 및 QA 사각지대 방지 규칙 문서화 (코드 미수정)
- **요약**: 외부 감사에서 제기된 결함 5건 + 운용 위험 3건(총 8건)을 소스 코드와 1:1 대조해 **전부 사실**임을 확인했습니다. 사용자 지시에 따라 실제 코드 수정은 다음 AI에게 넘기고, 같은 유형의 사각지대가 반복되지 않도록 공통 규칙(`AGENTS.md`), 사용자·개발자 가이드(`README.md`), 인수인계 목록(`HANDOFF.md`)을 업데이트했습니다.
  - **`AGENTS.md` 5-1절 신설**: QA·테스트 사각지대 방지 7대 필수 체크리스트 추가(① 실패 시 기존 산출물/공용 상태 보존, ② 부분 회전·혼합 FPS 누적 드리프트 등 비대칭 파라미터 검증, ③ 명시적 `0` vs 누락/`NaN` 분리, ④ 단계 간 메타데이터 일치 검증, ⑤ 보조·인터랙티브 스크립트 분기 호출, ⑥ 4캠 60초 기준 RAM/VRAM 상한 계산, ⑦ Diff 외 전체 파이프라인 감사).
  - **`README.md` 테스트 섹션 보강**: 위 7대 QA·회귀 테스트 원칙 요약 및 `AGENTS.md 5-1절` 링크 추가.
  - **`HANDOFF.md` `다음 할 일` 0번 등록**: 다음 AI가 바로 착수할 수 있도록 확인된 미수정 8건(파일·라인·원인·수정 방향) 명시.
- **변경 파일**: `AGENTS.md`, `README.md`, `HANDOFF.md` (소스/테스트 코드 변경 없음)
- **테스트**: 문서 전용 변경(기존 커밋 `63bb2da` 기준 `pytest` 201 passed, `node` 20 passed).
- **규약 변경**: `AGENTS.md` 5-1절 QA·테스트 사각지대 방지 규칙 추가.
- **다음 작업자에게**: `HANDOFF.md` "다음 할 일" 0번의 미수정 8건을 `AGENTS.md` 5-1절 규칙에 맞춰 수정하고 각 항목의 회귀 테스트를 추가해 주세요.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `main` · 4× ZED 2i 360° 리그 5대 업그레이드 구현 및 독립 QA 1·2차 전수 검증·수정
- **요약**: ZED 2i 4대 동시 운용(ThinkStation P8 360° 링)을 가정해 식별한 5대 코드 보완 과제를 단계별로 구현하고, 독립 QA 리뷰 에이전트(1차 + 2차 재검증)를 실행해 포착된 **HIGH 5건·MEDIUM 7건·재발 1건·Nits 6건**을 전량 수정 및 회귀 테스트로 봉인했습니다.
  1. **5대 기능 업그레이드**:
     - `bt/export_video.py`: 4캠 `orbit 360°` AI 뷰 `315°→0°` 순환 보간(`_blend_ai_view(wrap_360=True)`) + 점구름 경로에 `InpaintScene(draw_shell=True, edge_jump=0.10, island_erosions=2)` 적용.
     - `bt/comfy_stage.py`: `assign_multiview_slots()`로 카메라 물리적 월드 방위각 기준 `front/left/back/right` 1:1 자동 배정(`index.json`에 `camera_slots` 기록, 2대 대향 배치 시 `front+back` 매핑) 및 `--cam` 유효성 검증 통일.
     - `bt/capture_zed.py` (+ `tests/fake_pyzed/pyzed/sl.py`): `--exposure`/`--gain`/`--whitebalance` 잠금, `--matte world:r[,ymin,ymax]` 3D 원통 매트, 혼합 USB 2.0/FPS 최저치 캡 가드, `--workers` 자동 스케일링(최대 16), 통합 `_SkewGuard`(`--max-skew-ms`/`--drop-skewed`), `--body-cameras all` 3D 신뢰도 융합(`fuse_bodies` + 프레임 간 지속 ID 추적 `prev_tracks`).
     - `bt/export_gs.py` + `bt/export_unreal.py` + `unreal/import_bullet_time.py`: `view_angle_overlap_mask` (`--dedup-overlap`, `--overlap-tol`) 4DGS/Unreal 양쪽 적용(4캠 E2E 실측: 4DGS 스플랫 **35.3% 절감**, Unreal GLB **29.8% 절감**·삼각형 **46.0% 절감**) + `bodies.people` 다중 인물 마네킹/스켈레톤 자동 베이크.
     - `bt/doctor.py`: Windows `pnputil`/PowerShell 기반 카메라별 USB 3.x/2.0 & PCI xHCI 컨트롤러 과부하(>2대) 진단 + `--calib zed360.json` 광축 교차점 기반 360° 사각지대·베이스라인·시리얼 교차 검증.
  2. **독립 QA 1·2차 리뷰에서 포착·수정한 핵심 결함**:
     - **H1 (`bt/doctor.py`)**: ZED 2i 하드웨어상 `PID_F881`(HID/IMU)는 정상 USB 3.0에서도 내부 `VID_0424&PID_2512` 허브 뒤에 붙는 구조 → UVC 비디오 루트(`PID_F880`)가 해당 허브를 공유할 때만 USB 2.0 폴백으로 판정하도록 수정(실물 ZED 2i 검증 완료).
     - **H2 (`bt/doctor.py`)**: 단순 위치 무게중심(`centroid`) 기준 시 2캠은 항상 180°·전면 군집 4캠은 90° 오판 → `world.rotation` Rodrigues 광축 최소제곱 교차점(`_estimate_capture_center`)으로 사각지대 정밀 계산.
     - **H3 (`bt/export_gs.py`)**: `angle_margin` 퍼지 비교의 3캠 Condorcet 순환(3대 모두 제거되어 구멍 발생) → 단일 스칼라 점수 `cos / max(d, 1e-3)` + `j < cam_idx` 엄격 전순서로 교체(구멍 0건 증명 테스트 추가).
     - **H4 (`bt/capture_zed.py`)**: 멀티 SVO `align_svo_units`에서 지연 카메라 catch-up 시 0프레임 다중 카메라 바디가 덮어쓰이거나 `[]`로 소거되던 버그 수정.
     - **H5 (`bt/capture_zed.py`)**: `fuse_bodies`의 `None` 키포인트 크래시 수정 + `prev_tracks` 기반 다중 인물 프레임 간 ID 유지(UE 마네킹 순간이동 방지).
     - **M1~M7 & 2차 QA 재발 1건**: `uncalibrated_serials` 시 `calib ok=False`(M1), 영구 스큐 30:1 1fps 스톨 방지 및 `replay`/초기 틱 적용(M2), 실패한 SDK 설정 기록 방지·SVO 경고·혼합 AEC/AGC 거부(M3), `overlap_tol` `NaN`/음수 검증(M4), `id=None`/음수 ID UE 에셋명 정규화 + 다중 인물 `add_skeleton` + 재실행 시 `Joint_P<id>` 정리 멱등성(M5 + 2차 QA), `hunyuan3d-mv --cam` 검증(M6), 중복 PowerShell 호출 제거(M7).
- **변경 파일**: `bt/capture_zed.py`, `bt/comfy_stage.py`, `bt/doctor.py`, `bt/export_gs.py`, `bt/export_unreal.py`, `bt/export_video.py`, `unreal/import_bullet_time.py`, `tests/fake_pyzed/pyzed/sl.py`, `tests/test_capture_zed.py`, `tests/test_comfy.py`, `tests/test_doctor.py`, `tests/test_export_gs.py`, `tests/test_export_unreal.py`, `tests/test_export_video.py`, `README.md`, `HANDOFF.md`, `CLAUDE.md`
- **테스트**: `python tools/handoff.py check` **ALL GREEN** (`pytest` 201 passed, `node` 20 passed, Python 3.8 AST 통과, 4캠 통합 E2E 통과, 실PC `bt doctor` 통과).
- **규약 변경**: 없음(모든 신규 옵션 기본값 하위 호환 유지).
- **다음 작업자에게**: 소프트웨어·멀티캠 준비 완료. 남은 항목은 실물 하드웨어 의존 2건(USB 3.0 케이블 교체 후 고해상도/실인물 촬영, ThinkStation P8 48GB 4캠 실리그·모델 실행)뿐입니다.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `main` · 3회 심도 테스트(4캠 링·실물 ZED 4옵션·8GB 4모델 연속 전환·퍼징·UE 5.8·브라우저) 및 TripoSplat 빈 마스크 자동 폴백 수정
- **요약**: 전 파이프라인을 대상으로 3라운드 심도 스트레스 테스트를 수행하고, 포착된 실사용 결함 2건을 즉시 수정·회귀 테스트했습니다.
  1. **테스트 1 (4카메라 360° 링 풀 파이프라인 & 원거리 쉘 이음새)**: 4대 링 8방위 검증(정면 `0/90/180/270°` 마스크 0.0%, 이음새 `45/135/225/315°` 11.2~11.5%, 아티팩트 0건) + `export-web`(AI 8뷰)·`export-gs`(43,550 스플랫, 쿼터니언 노름 `1.000000`)·`export-unreal`(12 GLB, 18본 리타게팅)·`export-video`(MP4/비교 GIF) 전 단계 일치 통과.
  2. **테스트 2 (실물 ZED 2i 4옵션 동시 실촬영 & 8GB 단일 세션 4모델 전환)**:
     - 실물 ZED 2i에서 `--usb2-fallback + --body BODY_38 + --matte auto-fixed + --stream-save` 4옵션 동시 실행 통과(30프레임 2.3초, 유효 깊이 83.0%, 매트 81.6~83.8% 안정).
     - 실물 ZED 구/신 마스크 정책 실측: LaMa 마스크 `28.7% → 4.5%`(5.83→4.07초), SD1.5 마스크 `28.7% → 4.5%`(14.10→8.55초, 구 정책의 계단·베개 환각 완전 제거 육안 확인).
     - 단일 `D:\ComfyUI` 8GB 서버에서 `SD1.5 (8.31s) → MoGe-2 (2.72s) → TripoSplat --bg-removal matte (37.40s, 17.83 MB PLY)` 연속 전환 OOM 0건 통과.
  3. **테스트 3 (적대적 퍼징 + 실UE 5.8.4 4캠 링 임포트 + 실제 브라우저 WebGL2 뷰어)**:
     - 홀수 해상도(`101×57`), 4캠 중 1캠 렌즈 완전 가림, 전면 깊이 0%, 극단 피치(`±85°`)·주점 오프셋, 단일 픽셀 깊이 통과.
     - 실제 UE 5.8.4에서 4캠 링 12 GLB + 101프레임 360° 시퀀스 + 18본 마네킹 리타게팅 9.9초 임포트(축 오차 **0.0 cm**, 카메라 키 오차 **2.4e-5**, 오류 0).
     - 실제 브라우저(`bt view`)에서 새 `far shell` 인페인트 5시점(15 PNG HTTP 200), 비교 모드 3종, 깊이 클리핑(`0.8–4.5 m`), 3D 오빗, 패널 비겹침, 콘솔 오류 0건 확인.
  4. **포착 결함 2건 수정 (`bt/comfy_stage.py`, `tests/test_comfy.py`)**:
     - `triposplat --bg-removal matte`에서 마스크·깊이가 모두 빈 경우 업로드 전 `UsageError`로 사전 차단.
     - `--bg-removal auto`(기본) 추가: 배경 위주 실촬영 장면에서 BiRefNet이 빈 마스크를 반환하면 ZED 깊이 매트(`matte`)로 자동 재시도하고, 명시적 `birefnet` 실패 시 `--bg-removal matte` 안내 출력.
- **변경 파일**: `bt/comfy_stage.py`, `tests/test_comfy.py`, `README.md`, `HANDOFF.md`
- **테스트**: `python tools/handoff.py check` **ALL GREEN** (`pytest` 186 passed, `node` 20 passed, Python 3.8 AST 통과).
- **규약 변경**: 없음(하위 호환 옵션 확장).
- **다음 작업자에게**: 남은 항목은 하드웨어 의존 2건(USB 3.0 케이블 교체 후 고해상도 실촬영, ThinkStation P8 48GB 모델 실행)뿐입니다.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `antigravity/p8-setup-and-features` → `main` 머지 · Claude 인페인트 WIP 인수·완성·실검증 및 중복 작업 방지
- **요약**: 사용자 요청으로 Claude가 주간 사용량 한도로 중단했던 `wip/claude-inpaint`(`ebe6cd5`)을 분석·인수해 버그 수정, 전용 단위 테스트, 실제 GPU 육안 검증까지 완성하고, `main`에 `--no-ff` 머지한 뒤 구 WIP 브랜치를 종료하고 `CLAUDE.md`에 재작업 금지 가드를 추가했습니다.
  1. **마스크 정책 통합 (`bt/comfy_stage.py`, `bt/comfy_workflows.py`, `comfy/workflows/{inpaint,flux_fill}_api.json`)**:
     - `default_shell_depth`, `shell_region`, `build_shell`, `coverage_mask`, `hole_depth_hint`, `classify_holes`, `InpaintScene`, CLI `--outside fill|ai|keep` · `--shell-depth` · `--no-shell` 및 반환각 배경 연장 프롬프트를 기존 멀티 백엔드(`--backend auto|sd15|lama|flux-fill`) 및 스테레오 잡음 필터와 완전 통합.
  2. **결함 2건 근본 해결**:
     - `InpaintScene.render()` 1px `splat=1` 경계 번짐(halo)을 `real_core = erode(~holes, 1)`(정확한 `splat=0` 히트의 모폴로지 클로징)으로 해결 — `yaw=0` 일치율 `0.9699 → 0.9960`(640×360), 짧은 `--shell-depth 0.5m` 회전 시점에서도 실물 기하 100% 우선.
     - `_inpaint_point_cloud`에서 `island_erosions`를 `filter_depth_edges` 전 원본 유효 깊이에 선적용하고 기본 `--edge-jump`를 `0.10`(`RENDER_DEPTH_TOL` 일치)으로 조정해 기울어진 바닥면 연쇄 손실 해소.
  3. **테스트 & 실제 GPU(RTX 3070, `D:\ComfyUI` 0.46) 육안 검증**:
     - 전용 단위 테스트 4건 추가(`test_shell_region_and_default_shell_depth`, `test_coverage_mask_and_classify_holes`, `test_inpaint_scene_far_shell_halo_fix_and_short_shell_depth`, `test_inpaint_cli_mask_policy_options`) → `tests/test_comfy.py` **38/38 통과**.
     - `captures/demo` SD1.5 5시점 **43.33초**: `yaw=0°` 마스크 0.0%(AI 생략, 하늘 1px halo 0건), `yaw=±30°` AI 마스크 4.5~4.7%(화각 밖 28.2% 자연 확산, 환각 물체 0건 육안 확인).
     - 실물 ZED 2i `captures/zed_live_test` `--backend auto`→LaMa 5시점 **8.91초**: `yaw=0°` 마스크 0.0%(결손 26.8%인 검은 재킷·모니터 원본 RGB 선명 보존), `yaw=-30°` AI 마스크 4.3%·플라잉 픽셀 0건 육안 확인.
  4. **중복 작업 방지 & 브랜치 정리**: `CLAUDE.md` 최상단에 **완료된 작업 — 재작업 금지(Anti-Duplication Guard)** 섹션 추가, `antigravity/p8-setup-and-features`를 `main`에 `--no-ff` 머지 후 `wip/claude-inpaint` 로컬·원격 브랜치 삭제.
- **변경 파일**: `bt/comfy_stage.py`, `bt/comfy_workflows.py`, `comfy/workflows/inpaint_api.json`, `comfy/workflows/flux_fill_api.json`, `tests/test_comfy.py`, `CLAUDE.md`, `README.md`, `HANDOFF.md`
- **테스트**: `python tools/handoff.py check` **ALL GREEN** (`pytest` 185 passed, `node` 20 passed, Python 3.8 AST 통과).
- **규약 변경**: 없음(기존 `DESIGN.md` 규약 유지; `comfy inpaint`의 `mask_policy` 및 `--outside`/`--shell-depth`/`--no-shell`은 하위 호환 확장).
- **다음 작업자에게 (특히 Claude)**: `301c7e9` 기준 계획 항목과 구 `wip/claude-inpaint` 작업은 **전부 완료되어 `main`에 머지됨**. 절대 재작업하지 말고, 남은 하드웨어 의존 항목(USB 3.0 케이블 교체 후 고해상도 실촬영, ThinkStation P8 48GB 모델 실행)만 진행하세요.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `antigravity/p8-setup-and-features` · ComfyUI 0.46 네이티브 3D 재구성(MoGe-2·TripoSplat 실검증 + P8 48GB 3D 모델 키트)
- **요약**: ComfyUI 0.46 코어에 기본 내장된 최신 로컬 3D 영역 재생성 모델들을 리서치·URL 검증하고, 8GB 현재 PC용 2종(`MoGe-2`, `TripoSplat 3DGS + BiRefNet`)을 실제 다운로드해 RTX 3070 8GB에서 실생성 검증했으며, ThinkStation P8(48GB)용 플래그십 3D 모델(TRELLIS.2/Pixal3D 싱글·멀티뷰, Hunyuan3D 2.0-mv-turbo/2.1, UltraTex, Wan 2.2 Fun Camera 14B, SAM 3D Body 등)까지 원클릭 설치 키트와 CLI로 git에 반영했습니다.
  1. **8GB/48GB 3D 모델 카탈로그 & 원클릭 설치기**: `setup/manifest_3d_models.json`(12개 모델, 공개 링크 전부 HTTP 200 확인), `setup/install_comfy_3d_models.ps1`(이어받기·자동 재시도·프로필 `rtx3070_8gb_quick`/`rtx3070_8gb`/`p8_48gb`), `setup/README_COMFY_3D_MODELS.md`, `setup/README_P8_SETUP.md` 갱신.
  2. **`bt comfy 3d` CLI & API 워크플로**: `bt/comfy_client.py`(`run_outputs` / `"3d"` 출력 다운로드·3D 로더 경로 안내), `bt/comfy_workflows.py`(`moge_3d_workflow`, `triposplat_3dgs_workflow`, `hunyuan3d_mv_workflow`), `bt/comfy_stage.py`(`bt comfy 3d`), `comfy/workflows/{moge_3d,triposplat_3dgs,hunyuan3d_mv}_api.json`, `tests/fake_comfy_server.py`, `tests/test_comfy.py`.
  3. **RTX 3070 8GB 실생성 검증**:
     - `bt comfy 3d --take captures/zed_live_test --model moge2`: **4.84초**, 2.96 MB glTF 2.0 `.glb` + 고밀도 깊이·법선 맵(ZED 스테레오 결손 부위까지 복원).
     - `bt comfy 3d --take captures/demo --model triposplat --bg-removal birefnet --views 12`: **43.07초**(8GB OOM 없음), 262,144 가우시안 `.ply`(17.83 MB, `read_gs_ply` 파싱 통과) + 360° 12시점 렌더(`triposplat_360.mp4`).
     - `hunyuan3d-mv` 워크플로 17노드 실서버 스키마 검증 통과.
- **변경 파일**: `bt/comfy_client.py`, `bt/comfy_workflows.py`, `bt/comfy_stage.py`, `comfy/workflows/{moge_3d,triposplat_3dgs,hunyuan3d_mv}_api.json`(신규), `setup/manifest_3d_models.json`(신규), `setup/install_comfy_3d_models.ps1`(신규), `setup/README_COMFY_3D_MODELS.md`(신규), `setup/README_P8_SETUP.md`, `tests/fake_comfy_server.py`, `tests/test_comfy.py`, `README.md`, `HANDOFF.md`
- **테스트**: `python tools/handoff.py check` **ALL GREEN** (`pytest` 181 passed, `node` 20 passed, Python 3.8 AST 통과).
- **규약 변경**: 없음(기존 `DESIGN.md` 규약 유지; `bt comfy 3d`는 추가 서브명령).
- **다음 작업자에게**: ThinkStation P8에서 `git pull` 후 `.\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile p8_48gb`를 실행하면 TRELLIS.2/Pixal3D·Hunyuan3D 2.0 MV/2.1·UltraTex·Wan 2.2 14B·SAM 3D Body가 한 번에 배치됩니다.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `antigravity/p8-setup-and-features` · 현재 PC 기능 보완(인페인트 잡음 제거·`doctor`·USB 2.0 폴백·`export-video`·뷰어 UX) 및 실검증
- **요약**: 현재 PC(RTX 3070 8GB, ZED 2i USB 2.0 폴백, ComfyUI 0.46, UE 5.8.4, FFmpeg 9.1) 기준으로 실사용 기능 보완점 4개 축을 구현하고 실제 장비·서버·브라우저로 전부 검증했습니다.
  1. **실촬영 ComfyUI 인페인트 품질·편의 보완** (`bt/comfy_stage.py`, `bt/comfy_client.py`, `bt/comfy_workflows.py`, `tests/test_comfy.py`): 투영 전 `filter_depth_edges` + 유효 깊이 모폴로지 오프닝(`--edge-jump 0.04 --island-erosions 2`)으로 실물 ZED 2i의 벽면 플라잉 픽셀 점(45→0건)과 허공 잡음 완전 제거. GPU VRAM/설치 모델 기반 `--backend auto` 추가, 로더별 모델 폴더 안내 수정, `dump_workflows` LF 정규화. `D:\ComfyUI` 실서버에서 `zed_live_test` 9시점 `--backend auto`→`lama` **9.06초** 실생성·육안 검증.
  2. **환경 진단 `bt doctor` & ZED USB 2.0 자동 폴백** (`bt/doctor.py`, `bt/capture_zed.py`, `tests/test_doctor.py`, `tests/test_capture_zed.py`, `tests/fake_pyzed/pyzed/sl.py`): `bt doctor`로 Python/GPU/ZED USB 2.0 폴백(`VID_0424&PID_2512`)/ComfyUI/FFmpeg/UE5 일괄 진단. `bt capture --usb2-fallback`으로 실물 ZED 2i에서 `HD720@30` 실패 후 `VGA@15` 자동 복구 5프레임 실촬영 통과.
  3. **직접 영상/GIF 내보내기 `bt export-video`** (`bt/export_video.py`, `tests/test_export_video.py`): `pointcloud`(`--use-ai` AI 시점 보간 포함), `inpaint`/`sv3d`(`--boomerang`, `--compare` 전후 비교), `--frames-dir`(UE5 MRQ PNG→MP4) 지원. 실물 ZED 2i `bullet_pc.mp4`, `bullet_ai.mp4`, `lama_compare.mp4`/`.gif`, 실UE 5.8.4 `ue5_mrq_zed_live.mp4` 전부 생성 검증.
  4. **WebGL2 뷰어 UX 업그레이드 & `bt view` 로컬 서버** (`bt/export_web.py`, `bt/preview.py`, `viewer/{index.html,viewer.js,style.css}`, `tests/test_export_web.py`): 실시간 GPU 깊이 범위 클리핑(`uDepthRange`), AI 패널 `AI 결과`/`원본 렌더`/`마스크` 전환 및 3D 시점 회전 자동 연동, `MediaRecorder` WebM 녹화(`● REC`), 원커맨드 `bt view` 서버 추가. 실제 브라우저에서 `zed_live_test` 30프레임 + LaMa 9시점 전 기능·콘솔 오류 0건 검증(1280×800 패널 겹침도 AI 패널 좌하단 배치로 해결).
- **변경 파일**: `bt/__main__.py`, `bt/comfy_client.py`, `bt/comfy_workflows.py`, `bt/comfy_stage.py`, `bt/capture_zed.py`, `bt/doctor.py`(신규), `bt/export_video.py`(신규), `bt/export_web.py`, `bt/preview.py`(신규), `viewer/index.html`, `viewer/viewer.js`, `viewer/style.css`, `tests/fake_pyzed/pyzed/sl.py`, `tests/test_comfy.py`, `tests/test_capture_zed.py`, `tests/test_doctor.py`(신규), `tests/test_export_video.py`(신규), `tests/test_export_web.py`, `README.md`, `HANDOFF.md`
- **테스트**: `python tools/handoff.py check` **ALL GREEN** (`pytest` 180 passed, `node` 20 passed, Python 3.8 AST 15/15 통과).
- **규약 변경**: 없음(`DESIGN.md` 기존 규약 유지; 신규 명령 `doctor`, `export-video`, `view` 및 하위 호환 옵션 추가).
- **다음 작업자에게**: 현재 PC에서 가능한 모든 소프트웨어 기능과 실장비/브라우저 검증을 마쳤습니다. 남은 것은 USB 3.0 케이블 교체 후 고해상도 실촬영과 ThinkStation P8 48GB에서 FLUX.1 Fill / SV3D 모델 실생성입니다.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `antigravity/p8-setup-and-features` · UE5 주점 오프셋·실물 ZED MRQ·LaMa/FLUX Fill 백엔드·BODY_38 실촬영 검증
- **요약**: `HANDOFF.md`의 다음 계획 항목들을 실제 장비(UE 5.8.4, `D:\ComfyUI` 0.46, ZED 2i `S/N 37719865`)까지 포함해 구현·검증했습니다.
  1. **UE5 CineCamera 주점(`cx, cy`) 센서 오프셋 확정·적용** (`bt/export_unreal.py`, `unreal/import_bullet_time.py`, `tests/fake_unreal.py`, `tests/test_export_unreal.py`): UE 5.8.4 `MinimalViewInfo.calculate_projection_matrix`로 `sensor_horizontal_offset` / `sensor_vertical_offset` 부호 규약을 실측 증명하고 적용.
  2. **실물 ZED 2i 촬영본 → UE 5.8.4 임포트 & MRQ 실GPU 렌더**: `captures/zed_live_test`를 실측 주점 오프셋(`0.655 mm, 0.115 mm`)과 함께 `/Game/Smoke/BT_ZedLiveLevel`로 임포트 후 MRQ 실GPU 1280×720 PNG 3장 출력·육안 검증 완료.
  3. **ComfyUI 멀티 백엔드 (`--backend sd15 | lama | flux-fill`)** (`bt/comfy_workflows.py`, `bt/comfy_stage.py`, `comfy/workflows/{lama_inpaint,flux_fill}_api.json`, `tests/fake_comfy_server.py`, `tests/test_comfy.py`): 4종 워크플로 전부 `D:\ComfyUI` 0.46 실서버 `GET /object_info` 스키마 통과. `--backend lama`(`big-lama.pt`) 실생성 검증(`demo` 5시점 ~11.2s, 실물 `zed_live_test` 3시점 ~3.2s — 환각 객체 0건 육안 확인).
  4. **실물 ZED 2i `BODY_38` + `--stream-save` 실촬영 검증**: `captures/zed_live_body` 22프레임 스트리밍 저장 통과(`skeleton_body38_3.5` TensorRT 최적화 완료, 38개 관절/37개 본 정상 기록).
- **변경 파일**: `bt/export_unreal.py`, `unreal/import_bullet_time.py`, `bt/comfy_workflows.py`, `bt/comfy_stage.py`, `comfy/workflows/lama_inpaint_api.json`(신규), `comfy/workflows/flux_fill_api.json`(신규), `tests/fake_unreal.py`, `tests/test_export_unreal.py`, `tests/fake_comfy_server.py`, `tests/test_comfy.py`, `README.md`, `HANDOFF.md`
- **테스트**: `python tools/handoff.py check` **ALL GREEN** (`pytest` 168 passed, `node` 20 passed, Python 3.8 AST 통과).
- **규약 변경**: 없음(기존 `DESIGN.md` 규약 유지; `cine_camera` 및 `comfy inpaint --backend`는 하위 호환 확장).
- **다음 작업자에게**: USB 3.0 케이블 교체 후 고해상도 실촬영과 P8 48GB에서 FLUX.1 Fill / SV3D 모델 실생성만 남았습니다.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `main` (Claude WIP 보존) · ZED SDK 5.6.1 + `pyzed` 실촬영 검증 및 `zed-UE5 v5.6.0` UE 5.8.4 빌드·탑재
- **요약**: 사용자가 관리자 권한으로 CUDA 13.0.88과 ZED SDK 5.6.1 설치 및 재부팅을 마친 뒤, `pyzed 5.6` 설치·실물 ZED 2i 첫 라이브 촬영·UE 5.8.4 `zed-UE5` 플러그인 빌드를 모두 완료했습니다.
  - **`pyzed 5.6` & ZED 2i 실촬영**: `C:\Users\MFC\venvs\zed-bt`(Python 3.15.2)에 `pyzed 5.6` 설치 성공. `ZED Diagnostic` 결과 GPU/CUDA 13.0.88/TensorRT 10.13.3 전부 OK, 단 연결 케이블이 USB 2.0(`VID_0424&PID_2512`)으로 폴백되어 `HD720`은 `CAMERA_FAILED_TO_SETUP`. `VGA 15fps` + `NEURAL` 깊이(최초 TensorRT 최적화 완료) + `--matte auto-fixed`로 `captures/zed_live_test` 30프레임 실촬영 성공(유효 깊이 70.3%, 팩토리 캘리브레이션 실측 **4mm 렌즈** `HFOV 68.5°`), `export-web`(12.0 MB) · `export-gs`(36.0 MB) · `export-unreal`(16.1 MB) 전 파이프라인 연쇄 통과.
  - **UE 5.8.4 `Stereolabs` (`zed-UE5` v5.6.0) 빌드·탑재**: `RunUAT.bat BuildPlugin`으로 Editor/Game/Shipping 전 타깃 빌드 성공(ExitCode=0, 9m10s) → `D:\UnrealProjects58\ZedBulletTime\Plugins\Stereolabs` 설치 및 `.uproject` 활성화 → 헤드리스 기동 검증 통과(`Stereolabs` 292개 에셋 + `SlCameraProxy`/`ZEDCamera`/`ZEDFunctionLibrary`/`SpatialMappingManager` 클래스 모두 `True`, `ZEDLiveLink`와 공존 정상).
- **변경 파일**: `setup/`(신규 P8 설치 키트 5종), `README.md`, `HANDOFF.md` *(외부: `D:\UnrealProjects58\ZedBulletTime\Plugins\Stereolabs`, `ZedBulletTime.uproject`, `C:\Users\MFC\venvs\zed-bt`; GitHub Release `p8-setup-v1`에 CUDA/ZED SDK/`pyzed` 설치 파일 백업)*
- **검증 안 됨 / 주의**: USB 3.0 케이블 교체 후 `HD720/HD1080` 및 `--body BODY_38` 실촬영 재검증 필요. `captures/zed_live_test`는 gitignore 대상.
- **다음 작업자에게**: USB 3.0 케이블 연결 시 바로 `HD720 60fps --body BODY_38` 실촬영 가능. Claude 미커밋 인페인트 WIP 3개 파일은 그대로 보존되어 있음.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `main` (Claude WIP 보존) · 계획 기능 3대 축 구현(멀티 ZED·4DGS·UE5 마네킹/MRQ) 및 실UE 5.8.4 검증
- **요약**: Claude의 미커밋 인페인트 WIP 3개 파일은 전혀 건드리지 않고, `HANDOFF.md`의 나머지 계획 항목들을 병렬 하위 에이전트 3개로 구현·통합했습니다.
  1. **멀티 ZED 성능 개선** (`bt/capture_zed.py`, `tests/test_capture_zed.py`, `tests/fake_pyzed/pyzed/sl.py`): 카메라별 병렬 `grab` 스레드(`ThreadPoolExecutor`, `parallel_grab`), 유한 큐 백프레셔 기반 스트리밍 디스크 저장(`--stream-save`), 고정 자동 매트(`--matte auto-fixed`), 쉼표 구분 멀티 SVO 타임스탬프 정렬 재생(`--svo a.svo2,b.svo2 --calib ...`) 구현. 52/52 통과.
  2. **4DGS / 3DGS 출력 단계** (`bt/export_gs.py`, `bt/__main__.py`, `tests/test_export_gs.py`): `python -m bt export-gs` 신규 등록. 깊이 법선 기반 이방성 3DGS 바이너리 PLY(17×float32) 시퀀스, 불릿타임 `manifest.json`, Nerfstudio/4DGS OpenGL `transforms.json`, `--matte-only` 구현. 12/12 통과 + `demo`(18.4만 스플랫)·`ring4`(73.5만 스플랫) 실제 출력 검증.
  3. **UE5 마네킹 리타게팅 & Movie Render Queue 자동 렌더** (`bt/body_retarget.py`, `bt/export_unreal.py`, `unreal/import_bullet_time.py`, `unreal/render_bullet_time.py`, `tests/fake_unreal.py`, `tests/test_export_unreal.py`, `tests/test_body_retarget.py`): `BODY_38`/`34`/`18`/`MOCK_16` → UE5 마네킹(`SKM_Manny_Simple` / `SKM_ZED_Manny`) `AS_BulletTime_<take>` `AnimSequence` 베이크 및 MRQ 자동 렌더(`pie` + `save_queue` / `-game -MoviePipelineConfig=...`) 구현. 36/36 통과 + **실제 UE 5.8.4(`D:\UnrealProjects58\ZedBulletTime`)**에서 마네킹 베이크(149프레임/18본, 점프 +45.0 cm) 및 1280×720 실GPU PNG 렌더(`0:5` 5장, `50:53` 3장) 육안 검증 완료.
- **변경 파일**: `bt/__main__.py`, `bt/capture_zed.py`, `bt/export_gs.py`(신규), `bt/body_retarget.py`(신규), `bt/export_unreal.py`, `unreal/import_bullet_time.py`, `unreal/render_bullet_time.py`(신규), `tests/fake_pyzed/pyzed/sl.py`, `tests/fake_unreal.py`, `tests/test_capture_zed.py`, `tests/test_export_gs.py`(신규), `tests/test_export_unreal.py`, `tests/test_body_retarget.py`(신규), `README.md`, `HANDOFF.md` *(Claude WIP 3개 파일 미수정)*
- **테스트**: `pytest --ignore=tests/test_comfy.py` **136 passed**, `node --test` **20 passed**, Python 3.8 AST 13/13 통과, 실 UE 5.8.4 마네킹 임포트·MRQ PNG 렌더 통과.
- **규약 변경**: 없음(기존 `DESIGN.md` 좌표·단위·데이터 규약 100% 유지; `bodies.retarget`와 `export-gs`는 추가 확장).
- **검증 안 됨 / 주의**: 실제 ZED 2i 멀티캠/SVO 촬영(SDK UAC 설치 대기), 외부 4DGS 학습기(gsplat/4DGaussians) 실학습 실행. `main`에 Claude 미커밋 WIP가 있어 커밋/브랜치 전환은 보류함.
- **다음 작업자에게**: Claude가 미커밋 `bt/comfy_stage.py` WIP를 마무리하고 전체 `pytest`(136 + comfy)를 통과시킨 뒤 리뷰·커밋하시면 됩니다.

### 2026-12-18 · Antigravity (Gemini 4 Neon) · branch `main` (미커밋 문서 갱신) · 3개 파트(UE·ZED·ComfyUI) SDK/플러그인 점검·설치 및 코드 감사
- **요약**: 병렬 하위 에이전트 3개로 언리얼·ZED·ComfyUI 파트의 SDK/플러그인을 점검·설치하고, 기존 코드베이스를 감사했습니다.
  - **언리얼(`D:\UnrealProjects58\ZedBulletTime`, UE 5.8.4)**: `MovieRenderPipeline`, `LiveLink`, `LiveLinkCamera`, `LidarPointCloud` 활성화(백업 `.uproject.bak`). `ZEDLiveLink`를 UE 5.8.4용으로 빌드(Game 타깃 누락 IWYU 헤더 4건 보완)해 `Plugins/ZEDLiveLink` 설치 및 헤드리스 기동 검증(오류 0). `stereolabs/zed-UE5`(v5.6.0)는 `D:\UnrealProjects58\ZedPluginsStaging\zed-UE5`에 스테이징.
  - **ZED(`ZED 2i` 시리얼 `37719865`)**: ZED SDK `5.6.1`(CUDA 13.0, Python 3.15 공식 지원) 확인. 전용 venv `C:\Users\MFC\venvs\zed-bt` 구축(`pytest -k "capture or zed"` 37 passed), `ZED_SDK_Windows_cuda13.0_tensorrt10.13_v5.6.1.exe`·`cuda_13.0.2_windows_network.exe`·`pyzed-5.6-cp315-cp315-win_amd64.whl`을 `C:\Users\MFC\Downloads\zed-setup\`에 다운로드·서명 검증 및 `post_install_pyzed.ps1` 작성(UAC 설치·재부팅만 사용자 대기).
  - **ComfyUI(`D:\ComfyUI` 0.46.0, `torch 2.14.1+cu130`)**: 필수 노드 11종 + 향후 내장 노드 확인. `ComfyUI-Manager v4.2.2`, `ComfyUI-Inpaint-CropAndStitch`, `comfyui-inpaint-nodes`(+ `opencv-python-headless 5.1.0.95`), `big-lama.pt`(196 MB) 설치 후 실서버 기동(`IMPORT FAILED` 0, 1,108 노드) 및 GPU 스모크 테스트 통과.
  - **코드 감사**: AST 오류 0, node 20/20 통과. Claude의 미커밋 WIP 3개 파일(`bt/comfy_stage.py`, `bt/comfy_workflows.py`, `comfy/workflows/inpaint_api.json`)은 사용자 요청으로 건드리지 않고 그대로 두었으며, `test_same_plan_args_as_exports_and_yaw0_render_is_cam0` 실패 원인(`InpaintScene.render()` 1차 `splat=1`이 `d==0` 하늘 경계로 1px 번지는 230px halo)을 기록했습니다.
- **변경 파일**: `README.md`, `HANDOFF.md` (코드 파일 변경 없음; `main`의 Claude 미커밋 WIP와 섞이지 않도록 커밋/브랜치 전환 보류)
- **검증 안 됨 / 주의**: ZED SDK 5.6.1 및 CUDA 13.0 실설치(비관리자 셸 제한으로 UAC 설치 대기), SV3D/FLUX Fill(HF 라이선스 게이트 미인증), `zed-UE5` 빌드(ZED SDK 선행 필요).
- **다음 작업자에게**: Claude가 이어서 작업할 때 (1) 미커밋 WIP(`bt/comfy_stage.py`의 `splat=1` 1px halo) 마무리 및 커밋, (2) 사용자가 ZED SDK UAC 설치·재부팅·`post_install_pyzed.ps1` 완료 후 실촬영 검증을 진행하면 됩니다.

### 2026-12-18 · Claude (Opus 5.5, Claude Code) · branch `main` · ComfyUI 실제 생성
- **요약**: 사용자 동의를 받고 `sd-v1-5-inpainting.ckpt`(HF stable-diffusion-v1-5/stable-diffusion-inpainting, 4.27GB)를 `D:\ComfyUI\models\checkpoints`에 설치했습니다. `comfy inpaint --views 5`를 실제로 실행해 성공했습니다(28초). 화각 밖 영역의 환각 문제를 발견해 다음 할 일에 기록했습니다. 운용 PC(ThinkStation P8) 정보도 추가했습니다.
- **변경 파일**: README.md, HANDOFF.md (코드 변경 없음)
- **다음 작업자에게**: 다음 할 일 2번(마스크 범위 제한)이 품질 개선 효과가 가장 클 것으로 봅니다.

### 2026-12-18 · Claude (Opus 5.5, Claude Code) · branch `main` · 실제 환경 검증
- **요약**: 사용자 요청("사용량 한도까지 테스트")에 따라 이 PC의 실제 도구로 검증했습니다. UE 5.8 새 프로젝트를 만들어 실제 에디터에서 임포트와 시퀀스를 확인했고,
  실제 ComfyUI 서버로 연동을 확인했으며, Khronos 검증기와 vermin도 돌렸습니다. 결함은 발견되지 않았습니다.
  README에 "큰 개발 후 README 갱신" 규칙과 검증 현황 표를 추가했고, AGENTS.md 체크리스트에도 넣었습니다.
- **변경 파일**: README.md, AGENTS.md, HANDOFF.md, tools/handoff.py(테스트 요약 파싱), tools/ue_smoke.py(신규), .gitattributes
- **테스트**: pytest 119, node 20 · UE 5.8.4 실제 실행 통과 · ComfyUI 0.46 연동 통과 · glTF Validator 오류 0
- **규약 변경**: 없음
- **검증 안 됨 / 주의**: ZED 실촬영(SDK 없음), ComfyUI 생성(모델 없음). UE 5.8은 `-ExecutePythonScript` 실행 후 (`-unattended`가 없어도) 에디터를 닫으므로 tick 콜백, 즉 스크린샷이 돌지 않습니다. 에디터 안에서 `py`로 실행하세요.
- **다음 작업자에게**: "다음 할 일" 1~2번은 설치(사용자 동의 필요)부터입니다.

### 2026-12-18 · Claude (Opus 5.5, Claude Code) · branch `main` · 초기 구축
- **요약**: RT 360(알리바바, 카메라 64대) 조사 대화를 바탕으로 ZED 2i 한 대 기준 불릿타임 프로토타입을 처음부터 구축했습니다.
  코어(테이크 형식, 기하, 타임라인, 매트, 합성 데이터)는 직접 작성했습니다. ZED 캡처, ComfyUI, 웹 뷰어, 언리얼 모듈은 병렬 에이전트 4개가 만들었고,
  모듈마다 리뷰어 에이전트가 공식 소스(pyzed sl.pyx, ComfyUI 소스, UE C++ 소스와 Python API 문서)와 대조해 결함을 고쳤습니다.
  통합 에이전트가 전체 파이프라인과 모듈 간 일관성을 검사했습니다. 브라우저 뷰어는 Claude가 직접 열어 1대와 4대 테이크를 확인했습니다.
- **리뷰에서 고친 주요 결함**: SDK 5.x 경고 코드(`grab() <= SUCCESS`)를 실패로 처리하던 문제, UE 5.5 이상에서 제거된 `SequenceTimeUnit` 때문에 스크립트가 중단되던 문제,
  가시성 트랙 속성(`bHidden`), SV3D 프레임과 각도 매핑 및 CFG 형태, 뷰어 투영이 주점과 fx≠fy를 무시하던 문제, file://로 열면 빈 화면이던 문제,
  inpaint 렌더의 1px 밀림(`render_points`에 `depth_tol`과 `priority` 추가)
- **변경 파일**: 전체 신규(bt/, viewer/, unreal/, tests/, tools/, comfy/workflows/, 문서)
- **테스트**: pytest 119 passed, node 20 passed
- **규약 변경**: 없음(DESIGN.md가 최초 규약)
- **검증 안 됨 / 주의**: 위 "현재 상태"의 검증 안 됨 항목 전부. Windows에서 PYTHONPATH를 여러 개 줄 때 구분자는 `;`입니다(예: `".deps;tests/fake_pyzed"`).
- **다음 작업자에게**: "다음 할 일" 1~3번은 실물 장비가 있어야 하는 검증입니다. 장비가 없다면 4~5번부터 하세요.
  좌표 변환(geometry.py, viewer/btmath.js, export_unreal.py)은 세 곳이 같은 수식을 공유하니 테스트와 함께만 고치세요.
