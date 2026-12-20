# Orbit Studio 동기화 검증 · 2026-12-20

**판정**　로컬 리허설 통과. 실물 카메라와 공연장 환경 검증은 남아 있습니다. [측정 집계 JSON](sync-results.json)과 [현장 검증표](CR-N300-FIELD-QA.md)를 함께 사용하세요.

## 어떤 조건을 확인했나

| 검증 | 결과 | 해석 |
|---|---|---|
| 회귀 검사 | Python 508개, Node 21개 통과 | 스레드 예외를 실패로 처리 |
| [공통 표시등](optical-qa.csv) | 합성 560건. 절대 오차 중앙값 4.5ms, P95 11.81ms, 최대 18ms | 입력 시차를 알고 있는 모의 시험 |
| [팬 동작과 FreeD](pose-qa.csv) | 합성 96건. 절대 오차 중앙값 2ms, P95 3ms, 최대 4ms | 무늬 있는 고정 배경을 이동한 JPEG |
| 혼합 FPS | 7개 조합 각 10분, 171,000장 중 매칭 누락 0장 | 모의 시계에 지터·편차 부여. 후면 재사용 포함 |
| 로컬 H.264 RTSP와 FreeD UDP | 수정 후 3회 모두 최초 56/56, 저장 후 56/56 | 모의 정면 30fps, 후면 15fps. 매회 후면 27장 재사용 |
| MP4 | 매회 1280×720 30fps 100장. 주입한 공백 5장 표시 | FFprobe 프레임 수와 FFmpeg 디코딩으로 확인 |
| UE 5.8.4 저장본 탐색 | 30개 응답. 후면 15장 표시, 15장 소거 | 전후 이동과 카메라 적용 여부 확인 |
| UE 5.8.4 신호 중단 | 한국어·영어 각각 68회 관측 | 표시 응답 67개와 전체 소거 1회. 정상 → 자세 중단 → 후면 중단 → 전체 소거 → 복귀 |

RTSP 초기 묶음 수신으로 15fps가 125fps로 오인돼 허용 시차가 지나치게 작아지는 현상을 재현했습니다. 영상 시각이 수신보다 앞서면 시계를 보정하고, 후면 속도 추정 시 1/120초 미만 간격을 제외했습니다. 지연 도착 수는 최초 누락 가운데 1초 안에 같은 기준으로 다시 매칭된 수입니다.

UE 한국어 시작 로그에서 Python 실행 전에 `LogAutomationTest: Error: Condition failed`가 15줄 발생합니다. 영어 실행에서는 0줄입니다. 엔진 테스트의 영어 문자열 비교가 관련됐을 가능성이 있지만 원인을 확정하지 않았습니다. 엔진 파일과 기본 언어 설정은 변경하지 않았습니다.

## 재현

저장소에서 실행합니다. 새 출력 폴더 이름을 사용하세요. 실시간 송신기를 종료하고 UE용 환경변수 `BT_UE_PROJECT`에 테스트용 5.8 프로젝트 경로를 설정합니다. UE 검사는 별도 에디터를 시작하고 종료합니다.

```powershell
$env:PYTHONPATH=".deps"
$env:PYTEST_ADDOPTS="-W error::pytest.PytestUnhandledThreadExceptionWarning"
python tools/handoff.py check
python tools/sync_benchmark.py
python tools/qa_optical_sync.py --out optical.csv
python tools/qa_pose_sync.py pose.csv
python tools/qa_hybrid.py captures/TestRTSP
python tools/test_ue_sync.py captures/TestReplay --camera --review --english
python tools/test_ue_sync.py captures/TestDrop --camera --dropout
python tools/test_ue_sync.py captures/TestDropEN --camera --dropout --english
```

테스트 영상의 앞뒤 장면은 독립적으로 만든 모의 입력입니다. 3D 정합 정확도, 센서 노출 동기, 물리적 PTZ 응답은 현장에서 별도 검증해야 합니다.
