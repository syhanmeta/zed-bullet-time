# 농구공과 골대 중심 검출

기존 감지기 환경과 캐시된 SSDLite를 사용합니다. CourtNet은 E-BARD all.zip에서 직접 학습하며 데이터와 가중치는 Git에 포함하지 않습니다. PowerShell에서 경로와 새 출력 이름을 맞춰 실행하세요. 기존 run1이 있으면 학습 명령을 건너뜁니다.

```powershell
$py = "D:/ComfyUI/venv/Scripts/python.exe"
$env:BT_DIRECTOR_PYTHON = $py
& $py tools/train_court.py --data captures/ebard/all.zip --epochs 24 --out captures/ebard/run1
$env:BT_COURT_WEIGHTS = (Resolve-Path captures/ebard/run1/court_net.npz).Path
& $py tools/qa_court.py --data captures/ebard/all.zip --out captures/ebard/check.csv
python -m bt rehearse --video game.mp4 --court --out captures/game02
```

추가 학습에는 --extra CourtLabels/세션번호를 붙입니다. 다른 경기의 저장본은 감지기 Python으로 tools/train_court.py --review CourtLabels/다른세션번호 --out captures/review01 로 평가합니다. 로컬 폴더 간 중복은 직접 확인하세요.

경기 ID 정렬 후 시드 42로 섞어 48/6/6으로 분리했습니다. 검증 F1 합으로 선택한 run1을 시험 경기 180장에서 JPEG 품질 85로 평가했습니다. 640×352 기준 신뢰도 0.55에서 공은 반경 8px 내 TP 90, FP 15, FN 59, 골대는 14px 내 TP 155, FP 1, FN 4였습니다. 클래스별 최대 한 점입니다. 정지 사진 시험으로 연속 추적과 하이라이트 정확도는 알 수 없습니다.

tracks.jsonl의 ball과 hoop은 정규화 중심과 신뢰도입니다. predicted는 표시 전용이며 판정과 PTZ에서 제외합니다. 4대 × 30fps × 60초는 7,200장입니다. RGB 전체를 쌓으면 640×352×3×7,200로 약 4.53 GiB입니다. LIVE는 분석기당 대기 1장과 결과 2개로 제한합니다. 학습은 전체 분할을 메모리에 올리므로 긴 영상 전체를 추가하지 마세요.
