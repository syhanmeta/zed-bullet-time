@AGENTS.md

## ⛔ 완료된 작업 — 재작업 금지 (Anti-Duplication Guard)

> **중요 (2026-12-18 갱신)**: 이 저장소에서 Claude가 주간 사용량 한도로 중단했던 작업과 `301c7e9` 기준 계획 항목 전부를 **Antigravity (Gemini 4 Neon)가 이미 인수·완성·검증하고 `main`에 머지**했습니다.
> **사용자가 명시적으로 수정·재구현을 요청하지 않는 한 아래 항목을 절대 다시 시작하거나 덮어쓰지 마세요.**

### 이미 완료 및 `main` 머지됨 (재작업 금지 목록)
1. **구 `wip/claude-inpaint` (`ebe6cd5`, 인페인트 far-shell + 화각 커버리지 마스크 정책 + 프롬프트 개선)**
   - Antigravity가 전부 인수해 `bt/comfy_stage.py`, `bt/comfy_workflows.py`, `comfy/workflows/{inpaint,flux_fill}_api.json`에 통합 완료.
   - 미완성이던 `splat=1` 1px halo 버그(`erode(~holes, 1)`)와 `edge_jump` 연쇄 손실 버그(`island_erosions` 선적용 + 기본 `edge_jump=0.10`)를 수정하고, 전용 단위 테스트 4건 + 실제 RTX 3070 GPU(SD1.5·LaMa) 육안 검증까지 완료.
   - `wip/claude-inpaint` 브랜치는 로컬·원격(`origin`) 모두 종료(삭제)됨.
2. **ZED SDK 5.6.1 + CUDA 13.0.88 + `pyzed 5.6` 설치 및 실물 ZED 2i 촬영 검증** (`--stream-save`, `--matte auto-fixed`, `--body BODY_38`, `--usb2-fallback`, 멀티 ZED 병렬 `grab`/멀티 SVO).
3. **4DGS / 3DGS 출력 (`bt export-gs`)** 및 **직접 영상/GIF 내보내기 (`bt export-video`)**.
4. **UE 5.8.4 전 파이프라인 실검증**: `ZEDLiveLink` + `Stereolabs(zed-UE5 v5.6.0)` 빌드·탑재, CineCamera 주점(`cx, cy`) 센서 오프셋, `BODY_38`→마네킹 리타게팅(`bt/body_retarget.py`), MRQ 자동 렌더(`unreal/render_bullet_time.py`).
5. **ComfyUI 멀티 백엔드 (`--backend auto|sd15|lama|flux-fill`) & 네이티브 3D 재구성 (`bt comfy 3d`: MoGe-2·TripoSplat·Hunyuan3D MV)** + ThinkStation P8 48 GB 원클릭 설치 키트(`setup/`).
6. **환경 진단 (`bt doctor` + USB 토폴로지/ZED360 `--calib` 사전 점검) & WebGL2 뷰어 업그레이드 + 로컬 서버 (`bt view`)**.
7. **4× ZED 2i 360° 리그 5대 업그레이드 + 2차 독립 QA 검증 완료**:
   - `export-video` 360° AI 순환 보간(`wrap_360=True`) + 원거리 쉘 `InpaintScene` 통합.
   - `comfy 3d --model hunyuan3d-mv` 월드 방위각 기반 `front/left/back/right` 자동 슬롯 매핑(`assign_multiview_slots`).
   - `capture` 4캠 색감/노출 잠금(`--exposure`/`--gain`/`--whitebalance`), 3D 월드 원통 매트(`--matte world:r[,ymin,ymax]`), 혼합 FPS/해상도 가드, `--workers` 스케일링, `_SkewGuard`(`--max-skew-ms`/`--drop-skewed`), 다중 카메라 3D 바디 융합 + 지속 ID 추적(`--body-cameras all`).
   - `export-gs` & `export-unreal` 엄격 전순서 중복 제거(`--dedup-overlap`, `--overlap-tol`) + 다중 인물 `people` 마네킹/스켈레톤 자동 베이크(`unreal/import_bullet_time.py`).
   - `doctor` UVC 비디오 루트(`PID_F880`) 기준 USB 2.0/3.x 및 xHCI 컨트롤러 과부하 진단 + `--calib` 광축 교차점 기반 360° 커버리지 검증.

### 남아 있는 실제 할 일 (하드웨어·외부 토큰 필요 항목만)
- **ZED 2i USB 3.0 케이블 교체 후** 고해상도(`HD720`/`HD1080`) + 실인물 `BODY_38` 촬영 검증.
- **ThinkStation P8 (RTX 6000 Ada 48 GB) 이전 후** `setup/install_comfy_3d_models.ps1 -Profile p8_48gb` 실행 및 HF 라이선스 동의 후 FLUX.1 Fill [dev] / SV3D 실생성 검증.

## Claude 전용 메모

- 세션을 시작하면 **반드시** `git status && git log --oneline -5`, `python tools/handoff.py check`, 그리고 `HANDOFF.md` 맨 위 항목을 먼저 확인합니다.
- 위 **재작업 금지 목록**에 포함된 기능은 이미 구현·테스트·머지가 끝났으므로 절대 중복 구현하지 않습니다.
- 향후 다른 AI 브랜치가 새로 넘어온 경우에만 AGENTS.md 7절(리뷰어 역할) 절차대로 검토·머지합니다.
- 채팅형 AI가 보낸 패치는 `git apply --check`로 먼저 확인한 뒤 브랜치에 적용합니다.
