# AGENTS.md — 이 저장소를 이어받는 모든 AI를 위한 공통 지침

Claude, ChatGPT/Codex, Gemini, Cursor, Copilot 등 **어떤 AI가 이어받아도 같은 방식으로 일하고,
다음 AI(또는 Claude)가 그 결과를 그대로 받아서 계속할 수 있도록** 만든 규칙입니다. 사람이 읽어도 됩니다.
(`CLAUDE.md`, `GEMINI.md`는 이 파일을 불러오기만 합니다. 규칙은 여기 한 곳에만 씁니다.)

---

## 1. 먼저 읽을 것 (이 순서대로)

1. **이 파일**
2. **[HANDOFF.md](HANDOFF.md)**: "현재 상태", "다음 할 일", 세션 로그 맨 위 항목(직전 작업자가 남긴 메모)
3. **[DESIGN.md](DESIGN.md)**: 좌표계, 단위, 데이터 형식 계약. 어기면 모듈 사이 결과가 어긋납니다.
4. **[README.md](README.md)**: 사용자용 사용법(명령어)

## 2. 프로젝트 한 줄 요약

ZED 2i(스테레오 깊이 카메라)로 RGB-D를 캡처합니다 → 한 순간을 멈추고 가상 카메라를 피사체 주위로 돌리는
"불릿타임" 리플레이를 만듭니다 → ComfyUI로 비어 보이는 시점을 AI로 채웁니다 → 언리얼 엔진 Level Sequence나
브라우저 뷰어로 재생합니다. 알리바바 **RT 360**(카메라 64대)을 카메라 1~4대 규모로 줄인 프로토타입입니다.

## 3. 환경

| 항목 | 내용 |
|---|---|
| Python | **3.8 이상 호환 유지**(ZED SDK 휠이 최신 CPython을 늦게 지원). 의존성은 numpy, Pillow(+ 테스트용 pytest) |
| 설치 | `pip install -r requirements.txt`. 원래 작업 PC에는 `.deps/`에 설치돼 있어 `PYTHONPATH=.deps`로 실행 |
| Node | 18 이상, 선택 사항(뷰어 수학 테스트 `node --test tests/js/`) |
| 하드웨어 | **없어도 전부 동작**: `python -m bt mock`이 합성 테이크를 만듭니다. 실제 촬영에는 ZED SDK와 NVIDIA GPU(CUDA)가 필요 |

## 4. 시작할 때 (필수)

```bash
git status && git log --oneline -5          # 어디서부터 이어받는지 확인
python tools/handoff.py check               # 전체 테스트 + git 상태 + 직전 인수인계 메모
git switch -c <도구명>/<주제>                # 예: codex/gaussian-splat, gemini/zed-live-link
```

`check`가 **처음부터 실패하면** 고치기 전에 HANDOFF.md에 그 사실을 먼저 적으세요. 그래야 다음 사람이
"원래 깨져 있던 것"과 "내가 깨뜨린 것"을 구분할 수 있습니다.

## 5. 작업 규칙

- **브랜치**: `<도구명>/<주제>`에서 작업합니다. `main`에 직접 커밋하지 않습니다. 머지는 다음 리뷰어(보통 Claude)가 합니다.
- **커밋**: 작게 자주 합니다. 메시지 앞에 `[도구명]`을 붙입니다(예: `[codex] add 4DGS export`).
- **규약**: 좌표(카메라=OpenCV, 월드=오른손 Y-up, 미터), 포즈(`world_from_cam` 4x4), 깊이(광축 Z, mm uint16)는
  DESIGN.md를 그대로 따릅니다. 바꿔야 한다면 DESIGN.md와 테스트를 **같은 커밋에서** 고치고, HANDOFF에 `규약 변경`으로 적습니다.
- **코어 파일**(`bt/bundle.py`, `geometry.py`, `timeline.py`, `matte.py`, `mock_capture.py`)을 바꾸면 `tests/test_core.py`가 반드시 통과해야 합니다.
- **의존성**: numpy, Pillow, 표준 라이브러리만 씁니다(HTTP는 urllib). 새 의존성이 필요하면 HANDOFF의 "결정 필요"에 먼저 제안합니다.
- **외부 API**(pyzed, ComfyUI, Unreal Python)를 확신 없이 썼다면 `# VERIFY:` 주석을 남깁니다. 공식 문서로 확인했다면 `verified: <출처>`로 바꿉니다.
- **새 파이프라인 단계**: `bt/<name>.py`에 `register(subparsers)`와 `main(args) -> int`를 만들고 → `bt/__main__.py`의 `STAGES`에 추가하고 → `tests/test_<name>.py`를 만듭니다.
- **커밋 금지**: `captures/`(테이크 데이터), `.deps/`, `handoff_bundle.md`(모두 .gitignore에 있음). 데이터는 `python -m bt mock`으로 다시 만듭니다.
- **정직하게 기록**: 실제 ZED, 실제 ComfyUI 서버, 실제 언리얼 에디터에서 돌려보지 않은 것은 "검증됨"이라고 쓰지 않습니다.

## 6. 끝낼 때 (필수: 인수인계)

```bash
python tools/handoff.py check                         # 반드시 통과
python tools/handoff.py entry --agent "<도구/모델명>"   # 세션 로그 템플릿(변경 파일 자동 기입)
```

1. 출력된 템플릿을 HANDOFF.md **"세션 로그" 맨 위**에 붙이고 채웁니다(무엇을, 왜, 검증 안 된 것, 다음 할 일).
2. HANDOFF.md의 **"현재 상태"**, **"다음 할 일"**, **"열린 질문"**을 갱신합니다.
3. **큰(major) 개발을 했다면 README.md도 갱신합니다**(필수). 새 기능이나 단계, 명령과 옵션 변경, 실제 장비 검증 결과, 규약 변경, 한계 변경이 대상입니다. README만 읽어도 현재 사용법과 상태가 맞아야 합니다.
4. 커밋합니다(브랜치 유지). 작업 폴더를 다음 사람에게 그대로 넘기거나 원격 저장소에 push합니다.

## 7. 다른 AI의 작업을 받아서 이어갈 때 (리뷰어 역할: 보통 Claude)

```bash
git branch -a                                   # 넘어온 브랜치 확인
git log --oneline main..<브랜치>                 # 무엇을 했는지
git diff --stat main...<브랜치>                  # 어디를 바꿨는지
git switch <브랜치> && python tools/handoff.py check
```

HANDOFF의 최신 항목과 실제 diff가 맞는지 대조합니다(적힌 것과 실제 변경이 다르면 그것부터 기록).
규약(DESIGN.md) 위반, 테스트 없는 좌표 수정, 새 의존성을 확인합니다. 문제가 없으면 `git switch main && git merge --no-ff <브랜치>`를 하고,
HANDOFF에 "리뷰/머지" 세션 항목을 추가합니다.

## 8. 파일 접근이 안 되는 채팅형 AI라면

- 사람이 `python tools/handoff.py bundle`을 실행 → 생성된 `handoff_bundle.md`(문서와 소스 전체가 한 파일, 기준 커밋 해시 포함)를 채팅에 첨부합니다.
- AI는 변경 사항을 **unified diff(`git diff` 형식)** 로 답합니다. 기준은 번들 맨 위의 커밋입니다. 새 파일은 `--- /dev/null`로 씁니다.
- 사람이 `git switch -c <도구명>/<주제>` → `git apply 받은.patch` → `python tools/handoff.py check` → HANDOFF 기록 → 커밋.

## 9. 모듈 지도

| 단계 | 파일 | 명령 | 테스트 |
|---|---|---|---|
| 데이터 형식 | `bt/bundle.py` | `python -m bt info <take>` | `tests/test_core.py` |
| 기하/궤도/렌더 | `bt/geometry.py`, `bt/timeline.py`, `bt/matte.py` | – | `tests/test_core.py` |
| 합성 데이터 | `bt/mock_capture.py` | `python -m bt mock` | `tests/test_core.py` |
| ZED 2i 캡처 | `bt/capture_zed.py` | `python -m bt capture` | `tests/test_capture_zed.py` (가짜 pyzed: `tests/fake_pyzed/`) |
| ComfyUI | `bt/comfy_client.py`, `bt/comfy_workflows.py`, `bt/comfy_stage.py`, `comfy/workflows/*.json` | `python -m bt comfy {inpaint,sv3d,dump-workflows}` | `tests/test_comfy.py` (가짜 서버: `tests/fake_comfy_server.py`) |
| 웹 뷰어 | `bt/export_web.py`, `viewer/*` | `python -m bt export-web` | `tests/test_export_web.py`, `tests/js/*.mjs` |
| 언리얼 | `bt/gltf.py`, `bt/export_unreal.py`, `unreal/import_bullet_time.py` | `python -m bt export-unreal` | `tests/test_export_unreal.py` (가짜 unreal: `tests/fake_unreal.py`) |
| 인수인계 도구 | `tools/handoff.py` | `python tools/handoff.py {check,entry,bundle}` | – |

## 10. 하지 말 것

- 테스트 없이 좌표 변환(`world_to_ue`, `look_at`, 뷰어 `btmath.js`)을 고치는 것. 세 곳(Python, JS, 언리얼 매니페스트)이 같은 수식을 공유합니다.
- 대용량 바이너리(테이크, glb, 모델 가중치)를 커밋하는 것
- HANDOFF.md의 지난 세션 기록을 지우거나 고쳐 쓰는 것. 정정은 새 항목으로 추가합니다.
