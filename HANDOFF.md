# HANDOFF: 작업 인수인계 로그

> 이 파일은 작업자(AI 또는 사람)가 바뀔 때마다 갱신합니다. 규칙은 [AGENTS.md](AGENTS.md) 6~7절에 있습니다.
> **위의 세 절(현재 상태, 다음 할 일, 열린 질문)은 항상 최신으로 덮어쓰고, 세션 로그는 맨 위에 추가만 합니다.**

## 현재 상태

- **기준 브랜치**: `main` · 마지막 갱신: 2026-12-18 · Claude (Opus 5.5, Claude Code)
- **실제 환경으로 검증 완료**
  - **Unreal 5.8.4**(테스트 프로젝트 `D:\UnrealProjects58\ZedBulletTime`): `import_bullet_time.py`가 오류 없이 실행됨. GLB 60개 → StaticMesh 60개,
    149프레임 시퀀스(카메라 컷, 바인딩 77개), 메시 경계 기준 축 매핑 오차 **0.0 cm**, 카메라 키와 매니페스트 오차 6e-6, 가시성 키 정상.
    다시 실행해도 기존 에셋 위로 대화상자 없이 재임포트됨(2회 실행으로 확인). 재검증: `tools/ue_smoke.py`(파일 맨 위 주석)
  - **ComfyUI 0.46 실제 서버**(`D:\ComfyUI`, RTX 3070): 두 워크플로의 노드, 입력, 링크 타입이 서버 정의와 일치. 업로드 → 실행 → `/view` 왕복이 픽셀 단위로 동일.
    모델이 없을 때의 오류 메시지도 정상
  - Khronos glTF Validator: 오류 0, 경고 0 · vermin: Python 3.8 호환 · 테스트: pytest 119, node 20
- **아직 실물 미검증**
  - **ZED 2i 촬영**: 카메라는 이 PC에 USB로 인식됨(VID_2B03 PID_F880). **ZED SDK가 미설치**라 가짜 pyzed로만 테스트함
  - **SV3D**: `sv3d_u/p` 모델 미설치(HF 라이선스 동의 필요). 회전 방향(`SV3D_YAW_SIGN`) 미확정
- **ComfyUI 인페인트 실제 생성 확인**(`D:\ComfyUI\models\checkpoints\sd-v1-5-inpainting.ckpt`, 4.27GB 설치함): demo 5개 시점 28초(RTX 3070).
  피사체 뒤 구멍은 양호. **원래 화각 밖의 넓은 영역(하늘, 좌우 끝)은 SD1.5가 엉뚱한 물체를 그림**. 결과는 `captures/demo/bullet/inpaint/`에 있고 뷰어 AI 패널에도 반영됨
  - Firefox, Safari, 저사양 GPU. **시퀀스 렌더 결과 육안 확인**: UE 5.8은 `-ExecutePythonScript` 실행 직후 에디터를 닫아 스크린샷 tick이 돌지 않음. 에디터를 연 뒤 `py tools/ue_smoke.py`로 실행해야 함

## 다음 할 일 (우선순위)

> **실제 운용 PC(예정)**: Lenovo ThinkStation P8: Threadripper PRO 7985WX, **RTX 6000 Ada 48GB**, RAM 128GB. 지금 개발 PC는 RTX 3070 8GB입니다.
> 그 PC에서는 **더 좋은 모델로 테스트해도 됩니다**(사용자 허용). 후보는 인페인트에 FLUX.1 Fill [dev](새 워크플로 빌더 필요), 시점 생성에 sv3d_p나 카메라 제어 영상 모델이고,
> 캡처는 HD1080/HD2K, `export-web --max-width`와 `export-unreal --stride 1`을 씁니다. 8GB 경로(SD1.5)는 대체 경로로 유지합니다.

1. **ZED SDK 설치**(5.x + CUDA, 관리자 권한) → `get_python_api.py` → `python -m bt capture --out captures/take01 --seconds 3` → `export-web`과 뷰어로 확인
2. **인페인트 품질 개선**: (a) 마스크를 화각 안의 가림 구멍으로 제한하고 화각 밖은 잘라내거나 배경 처리, (b) 프롬프트를 장면에 맞추기, (c) P8에서 FLUX.1 Fill [dev] 빌더 추가. 그리고 SV3D 모델을 받아 `SV3D_YAW_SIGN` 확정
3. 실제 촬영 테이크로 언리얼 다시 검증(`export-unreal` → `tools/ue_smoke.py`, `BT_MANIFEST` 지정) → Movie Render Queue로 렌더
4. 멀티 ZED 성능(카메라별 grab 스레드, 스트리밍 저장), BODY_38을 UE 마네킹에 리타게팅, 4DGS 출력

## 열린 질문 / 결정 필요

- 자동 매트가 프레임마다 깊이 범위를 다시 잡아서 깜빡일 수 있습니다. 카메라별로 가운데 프레임의 범위로 고정할까요?
- 링 리그의 카메라별 SVO 여러 개를 타임스탬프로 맞춰 재생하는 기능이 필요할까요? 지금 `--svo`는 파일 하나만 받습니다.
- 언리얼 CineCamera는 주점(cx, cy)을 반영하지 않습니다. 5.4 이상의 센서 오프셋으로 맞출지는 부호 규약 확인이 필요합니다.
- `export-web --frames a:b`의 기본 정지 프레임은 구간의 가운데이고, 다른 단계는 테이크 전체의 가운데입니다. 구간만 내보낼 때는 모든 단계에 `--freeze`를 같이 주세요.

---

## 세션 로그 (최신이 위)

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
