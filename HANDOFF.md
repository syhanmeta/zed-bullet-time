# HANDOFF: 작업 인수인계 로그

> 이 파일은 작업자(AI 또는 사람)가 바뀔 때마다 갱신합니다. 규칙은 [AGENTS.md](AGENTS.md) 6~7절에 있습니다.
> **위의 세 절(현재 상태, 다음 할 일, 열린 질문)은 항상 최신으로 덮어쓰고, 세션 로그는 맨 위에 추가만 합니다.**

## 현재 상태

- **기준 브랜치**: `main` · 마지막 갱신: 2026-12-18 · Claude (Opus 5.5, Claude Code)
- **동작 확인됨(이 PC, 하드웨어 없이)**
  - 합성 테이크 → 브라우저 뷰어: 1대(±30° sweep), 4대 링(360° orbit), 스켈레톤 오버레이, AI 패널, 콘솔 오류 없음
  - `capture`(가짜 pyzed로 실시간, SVO, 바디, 리플레이 버퍼, 멀티캠 + ZED360 보정 경로)
  - `comfy inpaint/sv3d`(가짜 ComfyUI 서버와 `--dry-run`), `export-web`, `export-unreal`(GLB 구조 검증 + 가짜 unreal로 스크립트 실행)
  - 같은 옵션이면 웹, 언리얼, ComfyUI의 샷(plan)이 동일함. 언리얼 카메라 키를 되돌리면 궤도 포즈와 3e-6 m 이내로 일치
  - 테스트: `python tools/handoff.py check` → **pytest 119 passed, node 20 passed**
- **검증 안 됨(실물 필요)**
  - 실제 ZED 2i, ZED SDK 4.x/5.x, CUDA: pyzed 소스와 공식 샘플을 대조해 이름과 의미만 확인
  - 실제 ComfyUI 서버와 모델(`sd-v1-5-inpainting.ckpt`, `sv3d_u/p.safetensors`): 결과 품질, **SV3D 회전 방향**(index.json의 `yaw_direction_verified: false`)
  - 실제 언리얼 에디터: glTF 임포트, Level Sequence 생성, 메시와 카메라 정렬을 눈으로 확인하지 못함(좌표 매핑 `UE = 100·(x, z, y)`은 엔진 소스로 확인)
  - Python 3.8 실제 실행(문법만 3.8 기준으로 검사), Firefox와 Safari, 저사양 GPU

## 다음 할 일 (우선순위)

1. **실제 ZED 2i 촬영 테스트**: `python -m bt capture --out captures/take01 --seconds 3` → `export-web` → 뷰어로 확인합니다.
   깊이 부호 확인 로그, 자동 피벗과 매트 품질을 봅니다. 문제가 생기면 `--matte near,far`, `--pivot x,y,z`로 우회하고 기록합니다.
2. **실제 ComfyUI**: `comfy inpaint --take captures/take01` 품질을 확인합니다. `comfy sv3d` 결과로 SV3D 회전 방향을 정하고
   `bt/comfy_stage.py`의 `SV3D_YAW_SIGN`을 확정합니다(뷰어에서 yaw가 반대로 돌면 -1).
3. **실제 언리얼(5.3 이상, 가능하면 5.5)**: `export-unreal` → `unreal/import_bullet_time.py`를 실행합니다.
   메시와 카메라 정렬, 가시성 트랙, 다시 실행했을 때 교체 동작(Interchange 재임포트 대화상자 여부)을 확인합니다.
4. 멀티 ZED 성능: 카메라별 grab 스레드, 캡처 중 스트리밍 저장(지금은 RAM에 모았다가 끝나면 PNG로 저장)
5. 접근 ② 강화: BODY_38을 UE 마네킹에 리타게팅(ZED UE5 플러그인 Live Link), 멀티캠 바디 퓨전(`sl.Fusion`)
6. 장기: 4D Gaussian Splatting 출력, 처리 지연을 RT 360 수준(15~20초)으로 줄이기

## 열린 질문 / 결정 필요

- 자동 매트가 프레임마다 깊이 범위를 다시 잡아서 깜빡일 수 있습니다. 카메라별로 가운데 프레임의 범위로 고정할까요?
- 링 리그의 카메라별 SVO 여러 개를 타임스탬프로 맞춰 재생하는 기능이 필요할까요? 지금 `--svo`는 파일 하나만 받습니다.
- 언리얼 CineCamera는 주점(cx, cy)을 반영하지 않습니다. 5.4 이상의 센서 오프셋으로 맞출지는 부호 규약 확인이 필요합니다.
- `export-web --frames a:b`의 기본 정지 프레임은 구간의 가운데이고, 다른 단계는 테이크 전체의 가운데입니다. 구간만 내보낼 때는 모든 단계에 `--freeze`를 같이 주세요.

---

## 세션 로그 (최신이 위)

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
