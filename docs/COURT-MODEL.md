# 농구공과 골대 중심 검출

## 자동 관절 검출

아래 학습 절차에서 감지기 Python과 BT_COURT_WEIGHTS를 설정한 뒤 실행합니다. 첫 명령은 무료 TorchVision 가중치를 공식 캐시에 한 번 내려받습니다. 리허설은 캐시를 확인하며 영상을 외부로 전송하지 않습니다.

```powershell
& $py -c "from torchvision.models.detection import KeypointRCNN_ResNet50_FPN_Weights as W; W.DEFAULT.get_state_dict(progress=False,check_hash=True)"
python -m bt rehearse --video game.mp4 --court --pose --hz 10 --out captures/pose01
```

--pose를 선택하면 사람 검출기가 전체 화면 Keypoint R-CNN으로 바뀝니다. 공과 골대에는 기존 CourtNet을 사용합니다. tracks.jsonl의 players[].keypoints에는 최대 17개 관절을 이름별 [정규화 x, 정규화 y, 모델 원점수]로 기록합니다. 사람 점수 0.8 이상, 관절 원점수 2 이상을 채택합니다. 원점수는 확률이 아닙니다. 수동 광류 점은 joints에 따로 기록합니다.

가림 시 마지막 두 관측에서 최대 0.3초 동안 수평 이동을 추정해 ID를 연결합니다. 관측 간격이 0.5초 이상이면 새 ID를 발급합니다. 단, 2Hz에서 연속한 두 표본은 0.5초 간격이어도 연결을 시도합니다. 관중 필터와 장기 재식별은 없습니다. LIVE에는 적용하지 않습니다. 프레임 단위로 추론하므로 GPU 메모리는 영상 길이에 비례해 늘지 않습니다. 동시 렌더링 시 최대 점유량은 미측정입니다.

## 회귀 검증 범위

E-BARD 정지 화면 한 장을 4초간 반복한 영상에서 2·10·30Hz로 각각 8·40·120개 표본을 분석했습니다. 모두 17개 ID를 사용했습니다. 수정 전 2Hz는 136개였습니다. 별도 정지 화면 18장의 공·골대·예측 좌표는 관절 모드 사용 전후에 일치했습니다. 이 검사는 움직이는 선수의 신원 유지나 하이라이트 정확도를 측정하지 않습니다.

합성 추적 검사는 4개 스트림을 각각 60초씩 실행합니다. 30Hz라면 7,200회 갱신이며 선수당 관측 기록은 40개로 제한됩니다. 4대 동시 GPU 추론은 검증하지 않았습니다.

## 선택 기능과 리허설 출력

- PowerShell에서 `$env:BT_COURT_FLIP='1'`로 공 채널에 좌우 반전 추론을 추가합니다. CourtNet을 두 번 실행합니다. 검증 180장 원본 입력 F1은 0.5840에서 0.6167로, 같은 시험 180장의 JPEG 입력 TP/FP/FN은 90/15/59에서 95/11/54로 변했습니다. 골대 결과는 동일했습니다. 새 경기 일반화는 추가 확인이 필요합니다.
- restored는 앞뒤 실측 간격이 0.2초 이내이고 이동량이 작은 구간의 선형 보간입니다. 판정에는 쓰지 않습니다. backboard는 골대 주변의 사각 윤곽 후보이며 광고판 오탐과 측면 누락이 가능합니다.
- 리허설 전에 `$env:BT_COURT_JOINTS='{"p1_wrist":[0.42,0.33]}'`처럼 첫 화면의 정규화 좌표를 지정합니다. 좌상단 원점입니다. 광류로 추적하고 한 선수 상자에만 속하는 점을 players의 임시 ID에 연결합니다. 영상 변경 전 `Remove-Item Env:BT_COURT_JOINTS`로 해제하세요.
- --scoreboard 설정의 home, away, clock이 모두 안정적으로 읽히고 3점 차 이내, 01:00 이하이면 기존 후보 중요도에 5점을 더합니다(최대 100). 쿼터 구분 없이 적용합니다.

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
