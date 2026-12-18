# ZED 2i 불릿타임 리플레이 프로토타입: "RT 360 미니"

ZED 2i 스테레오 카메라로 장면을 **컬러와 깊이(RGB-D)** 로 캡처합니다. 그 위에서 **시간을 멈춘 채 가상 카메라를
피사체 주위로 돌려 보는 불릿타임 리플레이**를 만들고, **ComfyUI**로 카메라가 못 본 부분을 AI로 채운 뒤,
**언리얼 엔진**(Level Sequence)이나 **브라우저 뷰어**로 재생합니다.

> **다른 AI가 이어서 작업한다면** [AGENTS.md](AGENTS.md)부터 읽고, 작업이 끝나면 [HANDOFF.md](HANDOFF.md)에 기록하세요.
> 자세한 절차는 아래 [AI 간 인수인계](#ai-간-인수인계-다른-ai--claude)에 있습니다.
>
> **README 갱신 규칙**: 큰(major) 개발을 마칠 때마다, 즉 새 기능이나 단계, 명령과 옵션 변경, 실제 장비 검증 결과, 규약 변경이 생기면 **이 README를 반드시 함께 업데이트하세요.**
> 사람이든 AI든 README만 읽고 현재 상태와 사용법을 알 수 있어야 합니다.

---

## 배경: RT 360과 "카메라 한 대" 버전

- **RT 360** = 알리바바 *Real-Time 360° Replay*. 2026-27 시즌부터 Brooklyn Nets 홈구장 Barclays Center에서 운영 중입니다.
  스위트석 높이에 카메라 **64대**를 둘러 설치하고, 클라우드 AI가 영상을 합쳐 **15~20초 안에** 3D 리플레이를 만듭니다.
- **ZED 2i 한 대**로는 그대로 따라 할 수 없습니다. 한쪽 방향만 보이므로 뒷면 데이터가 없습니다. 그래서 아래 네 가지를 조합했습니다.

| 접근 | 돌려볼 수 있는 범위 | 실제 픽셀? | 이 저장소에서 |
|---|---|---|---|
| ① 깊이 기반 미니 회전: 멈춘 프레임의 RGB-D 점구름 주위로 가상 카메라 이동 | ±20~30° (기본 `sweep` ±30°) | 예 | 브라우저 뷰어, 언리얼 |
| ② 스켈레톤 리플레이: ZED 바디 트래킹(BODY_18/34/38) | 360° | 아니요(아바타) | `capture --body`, 뷰어와 언리얼의 스켈레톤 |
| ③ 생성형 AI로 채우기: 빈 시점 인페인트, SV3D 360° 생성 | 360° (추측) | 일부 | `comfy inpaint`, `comfy sv3d` |
| ④ ZED 2i를 여러 대 링으로 배치(ZED360 보정) | 360° | 예 | 모든 단계가 멀티 카메라 테이크 지원 (`mock --cameras 4`로 체험) |

**실제 운용 PC(예정)**: ThinkStation P8(RTX 6000 Ada 48GB, RAM 128GB). 개발 PC(RTX 3070 8GB)에서는 가벼운 모델(SD1.5)을 쓰고, P8에서는 더 큰 모델(FLUX.1 Fill 등)로 올릴 예정입니다(HANDOFF 참고).

ZED 2i 사양 참고: 1080p 30fps, 2K 15fps, 깊이 0.3~20m(2.1mm 렌즈), 롤링 셔터. ZED SDK는 **NVIDIA GPU(CUDA)** 가 필요합니다.

## 전체 흐름

```
ZED 2i (실시간 / SVO2 녹화본) ──bt capture──▶ captures/<take>/  (RGB · 깊이 · 매트 · 스켈레톤 · take.json)
또는 bt mock (합성, 하드웨어 불필요)              │
                                                 ├─ bt export-web ────▶ <take>/web/     ─▶ viewer/index.html (WebGL2)
                                                 ├─ bt comfy inpaint ─▶ <take>/bullet/inpaint/ (빈 곳 AI로 채운 시점들)
                                                 ├─ bt comfy sv3d ────▶ <take>/bullet/sv3d/    (21장 생성형 360°)
                                                 └─ bt export-unreal ─▶ <take>/unreal/ (프레임별 glTF + 매니페스트)
                                                                          └─▶ unreal/import_bullet_time.py → Level Sequence
```

`--mode / --orbit-deg / --freeze / --orbit-seconds / --pitch` 옵션은 `export-web`, `export-unreal`, `comfy inpaint`에서
**같은 의미**입니다. 같은 값을 주면 세 결과물이 똑같은 불릿타임 샷을 보여 줍니다.

---

## 1. 하드웨어 없이 바로 보기 (합성 데이터)

```powershell
pip install -r requirements.txt
```

> 패키지를 `pip install --target .deps`로 폴더에 설치했다면(원래 작업 PC가 이렇게 돼 있음) 먼저 `$env:PYTHONPATH = ".deps"`를 실행합니다.
> Windows에서 경로를 여러 개 줄 때는 `;`로 구분합니다(예: `".deps;tests/fake_pyzed"`는 ZED 없이 캡처 경로를 테스트할 때 씀).

```powershell
python -m bt mock --out captures/demo
```

```powershell
python -m bt export-web --take captures/demo
```

```powershell
python -m http.server 8765
```

브라우저에서 `http://localhost:8765/viewer/index.html?take=../captures/demo/web/manifest.json`을 엽니다.

- **불릿타임 (B)**: 재생 → 점프 정점에서 정지 → 카메라 회전 → 다시 재생
- 왼쪽 드래그 = 회전, 휠 = 줌, 오른쪽(또는 Shift) 드래그 = 이동, 더블클릭 = 원래 카메라 시점
- Space = 재생/정지, ←/→ = 한 프레임씩
- 토글: 점구름 / 스켈레톤 / 캡처 카메라 위치. AI 결과가 있으면 AI 패널이 함께 표시됩니다.

**진짜 360°(카메라 4대 링) 체험:**

```powershell
python -m bt mock --out captures/ring4 --cameras 4
```

```powershell
python -m bt export-web --take captures/ring4
```

→ `...viewer/index.html?take=../captures/ring4/web/manifest.json`

## 2. ZED 2i로 촬영하기

**준비**: NVIDIA GPU, CUDA, [ZED SDK](https://www.stereolabs.com/developers/release) 4.x 또는 5.x를 설치합니다.
그다음 SDK 폴더의 `get_python_api.py`를 실행해 `pyzed`를 설치합니다. 파이썬은 SDK가 지원하는 버전이어야 합니다.
카메라는 USB 3.0 포트에 연결합니다.

```powershell
python -m bt capture --out captures/take01 --seconds 3
```

| 하고 싶은 것 | 옵션 |
|---|---|
| **인스턴트 리플레이** (RT 360처럼 계속 녹화하다가 Enter를 누르면 직전 N초 저장, `q`+Enter로 종료) | `--out captures/replays --replay-buffer 4` |
| 스켈레톤(바디 트래킹) 함께 저장 | `--body BODY_38` (`--body-model FAST/MEDIUM/ACCURATE`) |
| ZED Explorer로 녹화한 파일 변환 | `--svo recording.svo2 [--start-frame 120]` |
| 촬영하면서 SVO도 남기기 | `--record-svo take01.svo2` |
| 해상도, fps, 깊이 모드 | `--resolution HD720 --fps 60 --depth-mode NEURAL` |
| 피사체 매트 범위 수동 지정(m) | `--matte 1.5,3.5` |
| 같은 폴더에 다시 촬영 | `--force` |
| **여러 대** (ZED360으로 보정 후) | `--serials all --calib zed360_calib.json` |

촬영 팁: 피사체는 1.5~4m 거리에 두고 배경과 1m 이상 떨어뜨립니다. 조명은 밝게 합니다(롤링 셔터 번짐 감소).
빠른 동작이 많다면 HD720 60fps를 권장합니다.

## 3. ComfyUI: AI로 빈 시점 채우기

1. ComfyUI를 실행합니다(`python main.py`, 기본 주소 `http://127.0.0.1:8188`). 다른 주소면 `--server URL` 또는 환경변수 `COMFYUI_URL`을 씁니다.
2. `ComfyUI/models/checkpoints/`에 모델을 넣습니다.
   - 인페인트: `sd-v1-5-inpainting.ckpt`(SD 1.5 인페인팅 계열이면 아무거나, `--ckpt 이름`으로 지정)
   - 생성형 360°: `sv3d_u.safetensors` 또는 `sv3d_p.safetensors`(Stability AI *Stable Video 3D*, Hugging Face에서 라이선스 동의 후 내려받기)
3. 실행합니다.

```powershell
python -m bt comfy inpaint --take captures/take01 --views 9
```

```powershell
python -m bt comfy sv3d --take captures/take01
```

- 서버 없이 입력 이미지와 워크플로 JSON만 만들려면 `--dry-run`을 붙입니다. inpaint는 간단한 로컬 채우기 결과를 함께 만들어 뷰어에서 볼 수 있습니다. sv3d의 dry-run은 입력만 만듭니다.
- SV3D 모델 종류(`sv3d_u` / `sv3d_p`)는 파일 이름에서 자동으로 판단합니다(`--variant u|p`로 지정 가능). 시점별 각도 매핑이 모델마다 달라서 필요합니다.
  SV3D의 회전 방향은 아직 실제 결과로 확인하지 못했습니다(HANDOFF.md 참고).
- ComfyUI 화면에서 직접 열어 보려면 `python -m bt comfy dump-workflows`를 실행한 뒤 `comfy/workflows/*.json`을 ComfyUI 창에 끌어다 놓습니다.
- 결과는 `<take>/bullet/inpaint/`, `<take>/bullet/sv3d/`에 저장됩니다. `export-web`을 **다시 실행하면** 뷰어 AI 패널에 표시됩니다.
- 사용하는 노드는 모두 **ComfyUI 기본 노드**입니다(커스텀 노드 불필요).
- **실제 ComfyUI 0.46 서버로 확인함**: 노드, 입력 이름, 링크 타입이 서버 정의와 모두 일치하고, 업로드 → 실행 → 결과 다운로드도 정상입니다. 이미지 생성 품질은 모델이 아직 없어 확인하지 못했습니다.

## 4. 언리얼 엔진

**준비**: UE 5.3 이상(5.1~5.6 호환을 목표로 작성). *Python Editor Script Plugin*을 켭니다. glTF 가져오기(Interchange)는 기본으로 켜져 있습니다.

```powershell
python -m bt export-unreal --take captures/take01 --stride 2
```

언리얼 에디터 **Output Log → Cmd** 입력창에서 다음을 실행합니다.

```
py "C:/경로/zed-bullet-time/unreal/import_bullet_time.py" "C:/경로/zed-bullet-time/captures/take01/unreal/manifest.json"
```

- 결과는 `/Game/BulletTime/<take>/`에 만들어집니다. 프레임별 메시와 **`LS_BulletTime_<take>` 레벨 시퀀스**가 생깁니다.
  시퀀스에는 프레임 가시성 트랙, 궤도 시네 카메라, 카메라 컷, 스켈레톤 관절 구가 들어 있습니다.
- Sequencer에서 재생하고, Movie Render Queue로 영상을 뽑습니다.
- 다시 실행하면 같은 테이크의 이전 액터와 시퀀스를 교체합니다.
- **UE 5.8.4에서 실제로 확인함**(테스트 프로젝트 `D:\UnrealProjects58\ZedBulletTime`): GLB 60개 임포트(약 106초), 149프레임 시퀀스 생성,
  메시와 카메라 좌표 정렬 오차 0.0 cm. 같은 검사를 다시 하려면 `tools/ue_smoke.py`를 씁니다. `-ExecutePythonScript`로 실행하면 검사만 하고 에디터가 바로 닫히고, 에디터 안에서 `py`로 실행하면 스크린샷까지 찍습니다.

## 테이크 데이터 형식

```
captures/<take>/
  take.json                 카메라 내부/외부 파라미터, fps, 피벗, 스켈레톤 형식
  cam0/000000_rgb.png       ZED 왼쪽 영상 (8-bit RGB)
  cam0/000000_depth.png     깊이 (16-bit, mm, 0 = 무효)
  cam0/000000_mask.png      피사체 매트 (선택)
  bodies/000000.json        스켈레톤 관절 (월드 좌표 m, 선택)
  web/  bullet/  unreal/    각 단계의 출력
```

좌표 규약(카메라 = OpenCV, 월드 = 오른손 Y-up, 미터)은 [DESIGN.md](DESIGN.md)에 있습니다.

---

## AI 간 인수인계 (다른 AI ↔ Claude)

이 폴더는 **git 저장소**이고, 어느 AI든 같은 절차를 따르도록 문서가 준비돼 있습니다.

| 파일 | 역할 |
|---|---|
| [AGENTS.md](AGENTS.md) | **모든 AI 공통 규칙**: 시작과 끝의 체크, 브랜치와 커밋 규칙, 규약, 리뷰 절차. Codex, Cursor, Copilot 등이 자동으로 읽습니다 |
| [CLAUDE.md](CLAUDE.md) / [GEMINI.md](GEMINI.md) | 각 도구가 자동으로 읽는 파일. AGENTS.md를 불러옵니다 |
| [HANDOFF.md](HANDOFF.md) | **현재 상태, 다음 할 일, 세션 로그**(최신이 위). 작업자가 바뀔 때마다 기록 |
| [DESIGN.md](DESIGN.md) | 좌표, 데이터 형식 계약 |
| `tools/handoff.py` | `check`(테스트, git, 직전 메모) / `entry`(로그 템플릿) / `bundle`(채팅 AI용 한 파일 묶음) |

**다른 AI에게 넘길 때**

1. 이 폴더를 통째로 넘기거나(압축 또는 공유 폴더) GitHub 같은 원격 저장소에 push합니다.
2. 그 AI에게 이렇게 말합니다: *"AGENTS.md를 읽고 그대로 따라. HANDOFF.md의 '다음 할 일' 1번부터 해줘."*
3. 그 AI는 `<도구명>/<주제>` 브랜치에서 작업하고, 끝나면 HANDOFF.md에 세션 항목을 쓰고 커밋합니다.
4. **파일을 열 수 없는 채팅형 AI**(웹 ChatGPT 등)라면 `python tools/handoff.py bundle`로 만든 `handoff_bundle.md`를 첨부합니다.
   AI가 `git diff` 형식으로 답하면 `git apply 받은.patch`로 적용합니다.

**Claude로 다시 가져올 때**

Claude Code에서 이 폴더를 열고 *"HANDOFF 보고 이어서 해줘"* 라고 하면 됩니다. `CLAUDE.md`가 규칙을 불러옵니다.
Claude는 넘어온 브랜치의 diff를 HANDOFF 기록과 대조하고, 테스트를 돌린 뒤 리뷰하고 머지한 다음 이어서 작업합니다.

## 테스트

```powershell
python tools/handoff.py check
```

pytest 전체(코어, 캡처는 가짜 pyzed로, ComfyUI는 가짜 서버로, 웹, 언리얼은 가짜 unreal로)와
`node --test tests/js/*.mjs`(뷰어 수학)를 실행하고, git 상태와 직전 인수인계 메모를 보여 줍니다.

## 한계와 다음 단계

- **카메라 한 대**: ±30°를 넘으면 뒷면이 비고, 그 부분은 AI가 추측해서 그립니다. 진짜 360°는 ④(여러 대)가 필요합니다.
- **동기화**: ZED 2i 여러 대는 하드웨어 동기화가 없어 약 1프레임 오차가 생길 수 있습니다.
- **속도**: RT 360은 15~20초 안에 나오지만, 이 프로토타입은 PNG 저장 후 오프라인으로 처리합니다(인페인트는 시점당 수 초~수십 초).
- **실물 미검증**: ZED 2i 실제 촬영(SDK 미설치), SV3D(모델 미설치).
- **AI 채우기 품질**: SD1.5는 원래 화각 밖의 넓은 빈 영역에 엉뚱한 물체를 그립니다. 마스크를 피사체 주변 구멍으로 제한하고, P8에서 FLUX.1 Fill로 바꾸는 것이 다음 과제입니다. 아래 검증 현황 표를 참고하세요.
- 다음 후보: 4D Gaussian Splatting 출력, ZED 언리얼 플러그인 Live Link로 실시간 미리보기, 바디 트래킹을 UE 마네킹에 리타게팅,
  MV-Performer류 다시점 생성 모델.

## 검증 현황 (2026-12-18 기준, 이 표는 실제 검증이 늘어날 때마다 갱신)

| 항목 | 상태 | 어떻게 확인했나 |
|---|---|---|
| 코어와 전체 파이프라인 | ✅ | pytest 119개, node 20개 (`python tools/handoff.py check`) |
| 브라우저 뷰어 | ✅ | 앱 내장 Chromium에서 1대와 4대 테이크, 불릿타임, 스켈레톤, AI 패널, 콘솔 오류 없음 |
| **언리얼 5.8.4** | ✅ | 새 프로젝트에서 실제 에디터 실행: 임포트, 시퀀스, 축 매핑 오차 0.0 cm, 카메라 키 오차 6e-6, 가시성 트랙 정상 |
| glTF 규격 | ✅ | Khronos 공식 glTF Validator: 오류 0, 경고 0 (1대와 4대 GLB 모두) |
| **ComfyUI 인페인트 생성** | ✅ | 실제 0.46 서버, RTX 3070, `sd-v1-5-inpainting.ckpt`: 5개 시점 28초. 피사체 뒤 구멍은 자연스럽게 채움. 원래 화각 밖의 큰 영역은 SD1.5가 엉뚱한 물체를 그려 넣음(개선 과제) |
| ComfyUI SV3D | ⏳ | `sv3d_u/p` 모델 미설치(라이선스 동의 필요) |
| Python 3.8 호환 | ✅ | vermin: 최소 요구 버전 3.8 |
| **ZED 2i 실제 촬영** | ⏳ | 카메라는 USB로 인식됨. ZED SDK가 없어 가짜 pyzed로만 테스트함 |

## 폴더 구조

```
bt/            파이프라인 (python -m bt ...)
  bundle.py geometry.py timeline.py matte.py mock_capture.py   ← 코어
  capture_zed.py                                               ← ZED 2i
  comfy_client.py comfy_workflows.py comfy_stage.py            ← ComfyUI
  export_web.py                                                ← 브라우저 뷰어용
  gltf.py export_unreal.py                                     ← 언리얼용
viewer/        WebGL2 불릿타임 뷰어 (외부 라이브러리 없음)
unreal/        언리얼 에디터용 파이썬 스크립트
comfy/workflows/  ComfyUI API 형식 워크플로 JSON
tests/         pytest + node 테스트, 가짜 pyzed/ComfyUI/unreal
tools/         인수인계 도구(handoff.py), 언리얼 실제 검증 스크립트(ue_smoke.py)
```
