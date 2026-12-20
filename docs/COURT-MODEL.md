# 농구공과 골대 중심 검출

## 코트 영역과 선수 ID 검증

**하이라이트 → 경기 리허설**에서 MP4를 선택하고 **관절 · 이동 추적**을 켭니다. **코트 4점 지정**을 누르고 고정 카메라 화면에서 코트 경계를 따라 네 모서리를 차례대로 클릭합니다. 시계 방향과 반시계 방향을 모두 지원합니다. 네 점이 교차하면 다시 지정하세요. 영역 해제로 전체 화면을 사용합니다. 림 양 끝은 별도로 드래그합니다. 카메라가 이동하거나 화면이 전환되는 영상에서는 고정 영역을 사용하지 마세요.

```powershell
python -m bt rehearse --video game.mp4 --court --pose --hz 10 --zone 0.46 0.285 1 0.35 1 0.955 0.145 0.79 --out captures/zone01
python tools/qa_player_ids.py captures/zone01/tracks.jsonl truth.jsonl
```

--zone 값은 예시이며 각 점의 x와 y를 화면 너비와 높이로 나눈 값입니다. 인물 검출 상자의 하단 중앙이 영역 밖이면 ID 배정과 이벤트 판정 전에 제외합니다. 경계에 있는 선수의 점프가 잘리지 않도록 약간의 여유를 둡니다. 영역만 지정하면 코트 안의 심판은 남습니다. tracks.jsonl의 outside_zone은 프레임별 제외 검출 수이고 report.json은 그 합계입니다. 중복과 작은 상자가 포함되므로 고유 관중 수가 아닙니다. --pose에서는 선수별 예상 위치와 크기를 바탕으로 모든 상자의 일대일 대응을 함께 계산합니다.

정답 파일은 분석과 같은 Hz의 1부터 시작하는 sample 번호와 같은 선수에 대한 고정 id, 정규화된 [left,top,right,bottom]을 씁니다. 표본 번호가 증가하는 순서로 기록합니다. 지정한 표본에서는 평가할 모든 선수를 표시합니다. 미기록 표본은 평가에서 제외합니다.

```json
{"sample":1,"players":[{"id":"A","box":[0.25,0.2,0.35,0.62]}]}
{"sample":2,"players":[]}
{"sample":3,"players":[{"id":"A","box":[0.32,0.2,0.42,0.62]}]}
```

겹침 비율(IoU) 0.5 이상에서 일대일 매칭 수를 최대화하고 같은 수일 때 총 겹침을 최대화합니다. tp는 일치, fp는 남는 검출, fn은 누락입니다. id_switches는 동일한 정답 선수의 직전 일치 ID와 다른 경우를 셉니다. 가림 후 재등장도 포함합니다. 장면 전환이 있으면 구간별로 나눠 평가하세요.

위 영역으로 E-BARD 정지 화면 4초 반복 자료를 다시 검사했습니다. 2·10·30Hz에서 각각 8·40·120개 표본 모두 10개 ID를 유지했고 영역 없이 추적한 기존 결과는 17개였습니다. 교차와 가림은 합성 좌표로 검사했습니다. 현장 정확도는 별도 검증이 필요합니다.

## 자동 관절 검출

아래 학습 절차에서 감지기 Python과 BT_COURT_WEIGHTS를 설정한 뒤 실행합니다. 첫 명령은 무료 TorchVision 가중치를 공식 캐시에 한 번 내려받습니다. 리허설은 캐시를 확인하며 영상을 외부로 전송하지 않습니다.

```powershell
& $py -c "from torchvision.models.detection import KeypointRCNN_ResNet50_FPN_Weights as W; W.DEFAULT.get_state_dict(progress=False,check_hash=True)"
python -m bt rehearse --video game.mp4 --court --pose --hz 10 --out captures/pose01
```

--pose를 선택하면 사람 검출기가 전체 화면 Keypoint R-CNN으로 바뀝니다. 공과 골대에는 기존 CourtNet을 사용합니다. tracks.jsonl의 players[].keypoints에는 최대 17개 관절을 이름별 [정규화 x, 정규화 y, 모델 원점수]로 기록합니다. 사람 점수 0.8 이상, 관절 원점수 2 이상을 채택합니다. 원점수는 확률이 아닙니다. 수동 광류 점은 joints에 따로 기록합니다.

가림 시 마지막 두 관측에서 최대 0.3초 동안 수평 이동을 추정해 ID를 연결합니다. 관측 간격이 0.5초 이상이면 새 ID를 발급합니다. 단, 2Hz에서 연속한 두 표본은 0.5초 간격이어도 연결을 시도합니다. 관중 전용 분류와 장기 재식별은 없습니다. LIVE에는 적용하지 않습니다. 프레임 단위로 추론하므로 GPU 메모리는 영상 길이에 비례해 늘지 않습니다. 동시 렌더링 시 최대 점유량은 미측정입니다.

## 회귀 검증 범위

E-BARD 정지 화면 한 장을 4초간 반복한 영상에서 2·10·30Hz로 각각 8·40·120개 표본을 분석했습니다. 모두 17개 ID를 사용했습니다. 수정 전 2Hz는 136개였습니다. 별도 정지 화면 18장의 공·골대·예측 좌표는 관절 모드 사용 전후에 일치했습니다. 이 검사는 움직이는 선수의 신원 유지나 하이라이트 정확도를 측정하지 않습니다.

합성 추적 검사는 4개 스트림을 각각 60초씩 실행합니다. 30Hz라면 7,200회 갱신이며 선수당 관측 기록은 40개로 제한됩니다. 4대 동시 GPU 추론은 검증하지 않았습니다.

## 선택 기능과 리허설 출력

- PowerShell에서 `$env:BT_COURT_FLIP='1'`로 공 채널에 좌우 반전 추론을 추가합니다. CourtNet을 두 번 실행합니다. 검증 180장 원본 입력 F1은 0.5840에서 0.6167로, 같은 시험 180장의 JPEG 입력 TP/FP/FN은 90/15/59에서 95/11/54로 변했습니다. 골대 결과는 동일했습니다. 새 경기 일반화는 추가 확인이 필요합니다.
- restored는 앞뒤 실측 간격이 0.2초 이내이고 이동량이 작은 구간의 선형 보간입니다. 판정에는 쓰지 않습니다. backboard는 골대 주변의 사각 윤곽 후보이며 광고판 오탐과 측면 누락이 가능합니다.
- 리허설 전에 `$env:BT_COURT_JOINTS='{"p1_wrist":[0.42,0.33]}'`처럼 첫 화면의 정규화 좌표를 지정합니다. 좌상단 원점입니다. 광류로 추적하고 한 선수 상자에만 속하는 점을 players의 임시 ID에 연결합니다. 영상 변경 전 `Remove-Item Env:BT_COURT_JOINTS`로 해제하세요.
- --scoreboard 설정의 home, away, clock이 모두 안정적으로 읽히고 3점 차 이내, 01:00 이하이면 기존 후보 중요도에 5점을 더합니다(최대 100). 쿼터 구분 없이 적용합니다.

기존 감지기 환경과 캐시된 SSDLite를 사용합니다. CourtNet은 E-BARD all.zip에서 직접 학습하며 데이터와 가중치는 Git에 포함하지 않습니다. PowerShell에서 경로와 새 출력 이름을 맞춰 실행하세요. 기존 run1이 있으면 학습 명령을 건너뜁니다. Orbit Studio와 리허설은 BT_COURT_WEIGHTS가 지정되면 해당 경로만 사용합니다. 미지정 시 tools/court_net.npz, captures/ebard/run1/court_net.npz 순서로 찾습니다. 독립 QA 도구 실행 시에는 아래 환경 변수를 설정하세요.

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

## 가림 후 ID 복원 (실험)

농구 리허설에서 `--court --pose --teams --reid`로 켭니다. 앱에서 가림 후 ID 복원을 선택하면 필요한 옵션이 켜집니다. 팀 구분 또는 관절 추적을 끄면 복원도 꺼집니다. LIVE에는 적용되지 않습니다.

1. 기존 위치·크기·팀 비용에 마지막 검출 이후 경과 시간(초)의 0.4배를 더하고 1.2로 나눕니다. 위치가 비슷하면 최근까지 보이던 선수가 유리합니다.
2. 여기서 연결되지 않은 검출만 최대 1.5초 전까지의 만료된 ID와 비교합니다. 최근 이동에서 예상한 가로 위치, 세로 위치, 키 비율, 팀과 몸통 RGB 중앙값을 사용합니다. 같은 팀의 색 관측이 3회 미만이거나 양쪽 어느 한쪽에 비슷한 후보가 여럿이면 연결하지 않습니다.
3. 재연결하면 ID를 이어 쓰고 점프 판정용 궤적은 다시 시작합니다. 가림 구간에 검출을 추가하지 않습니다. `report.json`의 `teams.reconnections`는 만료된 ID를 다시 사용한 횟수입니다. 잘못된 연결도 포함될 수 있습니다.

같은 팀 선수가 가까이 있거나 화면이 전환될 때 잘못 연결될 수 있습니다. 빠른 이동이나 색을 읽기 힘든 장면에서는 새 ID가 생길 수 있습니다. 고정 카메라의 연속 구간별로 분석하세요.

### 복원 옵션 검증

[SportsMOT 검증 세트](https://huggingface.co/datasets/MCG-NJU/SportsMOT)에서 25 Hz, `--court --pose --teams --roles --sideline`을 고정하고 `--reid` 사용 전후를 비교했습니다. 같은 구간에서 검출 상자가 모두 일치했습니다.

| 경기 구간 | ID 전환 전 → 후 | 누락 전후 동일 | 오탐 전후 동일 | 만료 ID 재연결 |
|---|---:|---:|---:|---:|
| v_BgwzTUxJaeU_c008 전체 500장 | 130 → 125 | 717 | 1,250 | 2 |
| v_00HRwkvvjtQ_c001 첫 300장 | 57 → 43 | 413 | 220 | 1 |

저장한 검출을 다시 입력하고 만료 ID 재연결만 끈 경우에도 각각 125회, 43회였습니다. 이번 감소는 최근 검출을 우선하는 처리에서 나왔습니다. 재연결 3건은 전후 모두 정답 상자와 일치하지 않아(IoU 0.5 기준) 실제 선수 복원 여부를 확인하지 못했습니다.

## 유니폼 팀 구분 (실험)

한 경기를 담은 농구 리허설 전용 옵션입니다. UI에서 선택하면 농구 분할 분석과 관절 추적이 켜집니다. 관절 추적을 끄면 팀 구분도 해제됩니다. 심판·관중 제외는 선택 사항이며 팀 구분 전에 적용합니다.

```powershell
python -m bt rehearse --video game.mp4 --court --pose --teams --roles --sideline --hz 25 --out captures/game-teams
```

- 어깨와 골반 네 점 사이의 중앙부에서 RGB 중앙값을 구합니다. 최소 12개 관측을 모은 뒤 두 색상군이 충분히 떨어지고 각각 23% 이상이면 영상 전체에 쓸 두 기준색을 고정합니다. A와 B는 영상별 임시 명칭입니다. 홈·원정 구분이나 실제 팀명은 제공하지 않습니다.
- 최근 7회 이내 관측에서 2회 이상이면서 과반인 색이 현재 색과 일치할 때만 팀으로 표시합니다. 색을 읽지 못하거나 일치하지 않으면 null입니다. ID 연결에는 직전까지의 과반 팀을 사용합니다. 현재 색이 알려진 팀과 다를 때만 연결 비용에 0.1을 더한 후 모든 비용을 1.1로 나눕니다. 거리와 크기 제한은 동일합니다.
- tracks.jsonl의 players[].team과 report.json의 events[].team에 추정값을 기록합니다. 팀별 RGB 기준색은 teams.colors_rgb, 반복 관측 수는 teams.observations에 있습니다. 같은 선수가 여러 프레임에 반복 집계되므로 인원수로 쓰면 안 됩니다.
- 같은 색의 유니폼, 심한 조명 변화, 화면 전환, 초반 관중 클로즈업에서는 분류가 왜곡될 수 있습니다. 유니폼이 바뀌는 경기는 나눠 분석하세요. 이 옵션은 LIVE에 영향을 주지 않습니다.

### 동일 영상 비교

SportsMOT `v_BgwzTUxJaeU_c008` 500프레임(25 Hz)에 심판·관중 제외를 적용했습니다. 동일 검출 상자에서 ID 전환은 팀 미사용 131회, 초기 고가중치 133회, 최종 130회였습니다. 세 경우 모두 정답과 일치한 검출은 3,758건, 누락 717건, 오탐 1,250건입니다. 가중치를 조정한 영상이므로 다른 경기에서 개선을 재확인해야 합니다.

`python tools/qa_player_ids.py captures/qa-sportsmot/teams-verified/tracks.jsonl captures/qa-sportsmot/truth.jsonl`로 로컬 결과를 평가합니다. 정답 ID별로 추적 ID가 바뀌어도 함께 집계합니다.

- 일치한 검출 중 2,406건(64.0%)에 팀을 표시했습니다(`team_classified`). 그중 2,297건(95.5%)은 각 선수에게 가장 자주 배정된 팀과 일치했습니다(`team_majority_agreement`). 현재 색과의 일치를 요구하기 전에는 각각 72.8%, 92.9%였습니다.
- 팀을 한 번이라도 표시한 선수 10명 모두 두 팀에 번갈아 배정된 적이 있습니다(`team_mixed_ids` / `team_classified_ids`). 실제 팀 정답이 없어 정확도는 알 수 없습니다. 이벤트 팀은 정점 프레임 기준입니다.

## 관중·벤치 제외 (실험)

경기 리허설에서 관중·벤치 제외를 선택하면 농구 분할 분석과 관절 추적이 켜집니다. 관절 추적을 끄면 이 필터도 해제됩니다. 심판 제외는 독립 옵션입니다. LIVE에는 적용하지 않습니다.

```powershell
python -m bt rehearse --video game.mp4 --court --pose --roles --sideline --hz 25 --out captures/game-sideline
```

코트 영역과 심판 필터를 적용한 뒤 무릎·발목 4점 중 3점 이상이 보이고 높이가 화면의 8% 이상인 사람을 기준으로 삼습니다. 3명 미만이면 건너뜁니다. 기준 높이 중앙값의 85% 미만이거나 하단에 잘린 인물 중 다리 관절이 하나도 안 보이는 경우, 또는 65% 미만이고 한 점만 보이는 경우를 제외합니다. 최근 0.25초 안에 기준 상자와 IoU가 0.4를 넘으면 유지합니다. tracks.jsonl의 sideline에 상자, 다리 관절 수, 상대 높이를 기록하고 report.json의 sideline_detections에 추적 전 제외 건수를 합산합니다.

아래 SportsMOT 구간에서 조건을 정하고 같은 구간으로 재실행했습니다. 심판 제외와 함께 사용 시 일치 3,758건, 오탐 1,250건, 누락 717건, ID 변경 131회, 후보 10건이었습니다. 심판 제외만 쓸 때보다 오탐은 70.6% 줄었지만 선수 재현율은 85.63%에서 83.98%로 떨어졌습니다. 이 결과는 독립 평가가 아닙니다. 앉아 있거나 가려진 선수는 누락될 수 있고 서 있는 관중은 남을 수 있습니다. 낮은 분석 주파수에서는 보호 시간보다 표본 간격이 길어집니다.

## 농구 리허설에서 심판 제외 (실험)

경기 리허설에서 **심판 제외 (실험)** 를 선택하면 농구 분할 분석도 켜집니다. 관절 추적과 코트 4점 지정은 각각 선택할 수 있습니다. LIVE와 PTZ 제어에는 적용하지 않습니다. 카메라가 움직이는 중계는 고정 영역을 지정하지 마세요.

```powershell
python -m bt rehearse --video game.mp4 --court --pose --roles --hz 25 --out captures/game-roles
```

코트 영역 판정 후 심판 점수가 0.90 이상인 상자를 ID 배정과 이벤트 분석에서 제외합니다. 너무 작은 상자는 점수를 null로 남기고 유지합니다. tracks.jsonl의 referees와 players[].referee_score로 판단을 확인하세요. report.json의 referee_detections는 프레임마다 반복 집계하며 실제 심판 수를 나타내지 않습니다.

가중치는 captures/ebard/roles1/roles.npz 또는 환경 변수 BT_ROLE_WEIGHTS에서 찾습니다. Git에 포함되지 않습니다. 다른 PC에서는 로컬 파일을 지정하거나 PyTorch, OpenCV가 설치된 감지기 환경에서 [E-BARD](https://huggingface.co/datasets/GabrieleGiudici/E-BARD-detection)의 YOLO 자료로 학습하세요. 출력 폴더는 새 경로여야 합니다.

```powershell
python tools/train_roles.py --data captures/ebard/all.zip --out captures/ebard/roles1
```

경기 단위로 학습 48, 검증 6, 평가 6을 분리했습니다. 평가용 정답 상자에서 심판 373개 중 351개를 제외했고 선수 1,536개 중 2개를 잘못 제외했습니다. 실제 검출 상자에서는 가림과 배경 때문에 결과가 달라질 수 있습니다.

### 연속 영상 검증

[SportsMOT](https://huggingface.co/datasets/MCG-NJU/SportsMOT) 검증 세트 v_BgwzTUxJaeU_c008 한 구간을 비상업 평가에만 사용했습니다. 1280×720, 25fps, 20초, 선수 정답 4,475개입니다. 원본 프레임을 순서대로 묶고 영역 지정 없이 동일한 500프레임을 비교했습니다. 입력과 분석 주파수를 맞춰야 합니다.

```powershell
python tools/mot_labels.py seqinfo.ini gt.txt truth.jsonl
python tools/qa_player_ids.py captures/game-roles/tracks.jsonl truth.jsonl
```

| 모드 | 일치 | 오탐 | 누락 | ID 전환 | 분석 시간 |
|---|---:|---:|---:|---:|---:|
| 관절 | 3832 | 5552 | 643 | 142 | 97.24초 |
| 관절 + 심판 제외 | 3832 | 4246 | 643 | 142 | 96.98초 |

IoU 0.5 이상 일대일 연결 기준으로 오탐이 23.5% 감소했습니다. 심판 후보 제외 1,602건과 오탐 감소 1,306건은 집계 단계가 다릅니다. 선수 검출 정밀도는 40.84%에서 47.44%로 여전히 낮고 재현율은 85.63%입니다. 두 실행 모두 하이라이트 후보 10건이며 실제 득점 판정 정확도는 평가하지 않았습니다. 이 설정은 오프라인 분석용입니다.
