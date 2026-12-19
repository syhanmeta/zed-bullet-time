# ZED 2i 불릿타임 리플레이 프로토타입: "RT 360 미니"

## Orbit Studio · Windows 통합 컨트롤 앱

[Start-Control.cmd](Start-Control.cmd)를 더블클릭하거나 프로젝트에서 `python -m bt control`을 실행합니다. 실행기는 프로젝트의 `.venv`, 사용자 폴더의 `venvs/zed-bt`, PATH의 Python 순으로 선택합니다. Tk 및 프로젝트 의존성이 필요합니다.

- **모니터** — 테이크를 선택하고 썸네일을 드래그해 원하는 순간을 찾습니다. 모니터에서 Space로 재생·정지, ← →로 프레임 이동, F로 정지점을 지정합니다. 흰 선은 현재 위치, 보라색 삼각형은 출력 정지점입니다. CAM 선택은 검토용 시점만 전환합니다. 새 테이크를 선택하면 정지점은 중앙으로 돌아갑니다.
- **처음 사용** — 촬영 길이를 선택하고 **합성 촬영 → 불릿타임 보기**를 누릅니다. 기본 브라우저 뷰어에서 드래그로 시점을 돌리고 B 키로 불릿타임을 재생합니다. 뷰어 사용 중 컨트롤 창을 열어 두세요.
- **현장 촬영** — 장치 진단 뒤 해상도를 고르고 **ZED 촬영**을 누릅니다. 리플레이 모드에서는 **리플레이 시작 → 최근 구간 저장 → 리플레이 종료** 순으로 누릅니다. 버퍼를 채운 후 저장하면 설정한 길이의 최근 구간을 얻습니다. 멀티 리그는 ZED360 캘리브레이션 JSON이 필요합니다.
- **후처리** — 촬영 · 출력 설정에서 정지 프레임을 직접 입력하거나 비워서 중앙으로 되돌릴 수 있습니다. 작업 기록에서 상세 로그를 확인합니다. **AI 채우기**에는 모델이 준비된 실행 중인 ComfyUI 서버가 필요합니다. MP4는 FFmpeg로 저장합니다. Unreal 내보내기는 선택 테이크의 `unreal/`에 임포트용 에셋과 매니페스트를 만듭니다.
- **파일 위치** — 새 테이크는 사용자 폴더의 `BulletTime/captures/` 아래에 생성합니다. 기존 촬영은 **테이크 폴더 열기**로 `take.json`이 있는 폴더를 선택합니다.


## 정지 프레임 3D 통합

Orbit Studio에서 테이크와 정지점을 고르고 **3D 통합**을 누르면 테이크 안의 `fusion/000022.glb`와 같은 이름의 JSON 보고서가 생성됩니다. 번호는 0부터 시작합니다. 기본 출력은 같은 프레임을 다시 처리하면 갱신됩니다. 여러 버전을 보관하려면 CLI의 `--out`으로 별도 파일을 지정하세요.

```powershell
python -m bt fuse --take captures/ring4 --frame 30 --matte-only --voxel 0.015
$p = "$HOME/BulletTime/captures/orbitA01"
python -m bt fuse --take $p --frame 22 --voxel 0.008 --moge 0 "$p/minus18.glb" --moge 12 "$p/plus18.glb" --out "$p/fusion/hybrid.glb"
```

- 카메라가 여러 대라면 동기화와 외부 보정이 끝난 테이크를 사용합니다. 같은 시점의 깊이를 월드 좌표의 희소 TSDF에 누적하고 Surface Nets로 정점 색상이 있는 단일 GLB를 만듭니다. 기본 격자는 15 mm이며 작을수록 메모리 사용량이 늘어납니다. 피사체 마스크만 사용하려면 모든 카메라에 마스크가 필요합니다.
- 단일 카메라에서는 기본적으로 실측만 사용합니다. 측면 AI 입력은 CLI에서 지정합니다. 같은 프레임의 `bullet/inpaint/index.json` 시점 번호와 해당 이미지로 만든 MoGe-2 GLB를 짝지어 전달하세요. 카메라 로컬 좌표, 규칙적인 UV 격자, 음의 Z축 전방을 가정합니다. 겹치는 픽셀이 500개 미만이거나 스케일 정렬 후 중앙 상대 오차가 10%를 넘으면 중단합니다.
- AI는 마스크 내부의 미관측 영역만 보완합니다. 실제 가려진 면의 정확도는 알 수 없습니다. JSON의 `ai_influenced_quads`는 삼각분할 전 AI가 관여한 사각형 수입니다. 아래 UE 렌더 기능은 선택한 한 순간을 기준으로 카메라를 움직입니다.
- orbitA01 22번 실험에서 좌우 18°의 전면 삼각형 투영 면적은 실측 72.40% / 68.57%에서 보완 후 85.96% / 81.03%로 늘었습니다. 모니터 경계의 빈틈과 잘못 생성된 표면이 남습니다. 이 비율은 화면 점유율이며 3D 정확도를 평가하지 않습니다.

### 고정 카메라 시간축 깊이 통합

Orbit Studio에서 **촬영 · 출력 설정 → 고정 카메라 · 앞뒤 8프레임 깊이 통합**을 켠 뒤 **3D 통합**을 누릅니다. 기본은 끔입니다. 정지 프레임의 유효한 실측과 원래 촬영 파일은 유지합니다. 수동 CLI 예시는 다음과 같습니다.

```powershell
$p = "$HOME/BulletTime/captures/orbitA01"
python -m bt fuse --take $p --frame 22 --temporal 8 --voxel .008
python -m bt fuse --take $p --frame 22 --temporal 8 --front-moge --voxel .004 --moge 0 "$p/minus18.glb" --moge 12 "$p/plus18.glb" --out "$p/fusion/temporal_blend.glb"
python tools/temporal_qa.py $p --frame 22 --radius 8 --fold 3
```

- 첫 명령은 AI 없이 사용 가능하며 `fusion/000022_t8.glb`와 JSON을 만듭니다. 두 번째는 하단의 정면 및 측면 MoGe 결과가 필요합니다. 앱은 측면 파일을 자동 지정하지 않으며 정면 병용 시 `000022_front_t8.glb`로 저장합니다.
- 반경 1~22, 0은 비활성입니다. 앞뒤가 없는 첫·끝 프레임은 CLI에서 원본을 유지합니다. 15fps에서 ±8프레임은 한쪽 약 0.53초입니다. 마스크 모드에서는 이웃 마스크도 검사합니다.
- 같은 카메라의 동일 좌표에서 색 변화와 인접 픽셀, 시각 간격, 양쪽 깊이 합의와 공간 지지도를 확인합니다. 정지점의 결측에만 중앙값을 적용합니다. 정면 MoGe 병용 시 두 값의 차이가 2%에 가까워질수록 시간축 가중치를 줄입니다. 보고서의 `temporal[].filled`는 시간축 단독 복원 수, `front_used`는 정면 혼합에 사용한 수입니다.
- **고정 촬영 전용**입니다. 카메라 이동 보정, 움직이는 피사체 추적, 시퀀스 전체의 떨림 제거는 지원하지 않습니다. 같은 색의 움직임이나 반복되는 센서 오차는 남을 수 있습니다.
- orbitA01 22번 프레임에서 결측 42,329개 중 3,135개 복원, 정면 혼합에는 1,839개 반영. 32×32 실측 블록을 숨기는 평가에서 별도 검증 그룹 3/4의 중앙 상대 오차는 정면 MoGe 0.278%/0.244%에서 혼합 0.168%/0.158%로 감소했습니다. 자연 결측에는 정답이 없습니다. UE 45장 평균 알파 점유율은 전후 모두 91.15%입니다.
- QA는 5개 그룹 중 하나를 `--fold 0`~`4`로 지정합니다. 고정 카메라의 실측값을 기준으로 검증하고 합성 점프 장면의 이동 경계도 검사합니다. 합성 장면에서 10,339개 중 5,091개만 채웠고 이 중 상대 오차 5% 초과는 0개였습니다. 나머지는 보류했습니다.
- 참고한 자료는 [시간·공간 깊이 필터 연구](https://pmc.ncbi.nlm.nih.gov/articles/PMC4570333/)와 [ZED 깊이 설정](https://docs.stereolabs.com/docs/development/zed-sdk/modules/depth-sensing/depth-settings)입니다. 이 기능은 기존 녹화본을 후처리하며 SDK 설정을 바꾸지 않습니다.

### 정면 RGB 기반 깊이 보완

ZED 한 대로 촬영하고 색상은 있지만 깊이가 누락된 곳을 보완합니다. 같은 프레임으로 만든 ComfyUI MoGe-2 결과가 필요합니다. 결과가 없다면 먼저 ComfyUI 서버를 실행하고 `python -m bt comfy 3d --take $p --model moge2 --frame 22`를 실행합니다. 기존 결과가 있으면 재사용하세요.

Orbit Studio의 **촬영 · 출력 설정 → 3D 통합에 정면 MoGe 사용 (4 mm)** 을 켜고 **3D 통합**을 누르면 `fusion/000022_front.glb`가 생성됩니다. 기본값은 끔입니다. 정면만 보완하며, 아래 CLI 예시는 orbitA01의 별도 좌우 GLB까지 사용합니다. 다른 테이크에서는 각 시점에 맞는 파일과 번호가 필요합니다.

```powershell
$p = "$HOME/BulletTime/captures/orbitA01"
python -m bt fuse --take $p --frame 22 --front-moge --voxel .004 --moge 0 "$p/minus18.glb" --moge 12 "$p/plus18.glb" --out "$p/fusion/layered.glb"
python -m bt render-fusion --take $p --mesh "$p/fusion/layered.glb" --project "D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject"
python tools/depth_qa.py $p "$p/fusion/UE02" "$p/fusion/UElayered"
```

마지막 명령은 동일 카메라 경로의 기존/신규 렌더 폴더를 비교합니다. 새로 실행했다면 경로를 해당 출력 폴더로 바꾸세요. PNG에 유효한 알파 채널이 있어야 합니다.

- RGB와 프레임이 일치하는지 확인하고, 색상 경계와 깊이 차이를 반영해 MoGe 깊이를 확대합니다. 32픽셀 타일별 거리 비율을 측정하고 이웃 타일과 함께 보정합니다. 원본 ZED 깊이가 없는 위치에만 원본 RGB로 별도 삼각형을 추가합니다. 6% 이상 급변하는 경계는 연결을 제한합니다.
- 측면 생성 데이터는 원본 시야 바깥이나 앞면 뒤에만 허용합니다. 단일 GLB 안에 여러 표면이 존재할 수 있으며 완전히 닫힌 메시를 보장하지 않습니다. UE 렌더는 새로 임포트한 통합 메시에서만 Nanite를 끄고 `import.json`에 상태를 기록합니다.
- orbitA01 프레임 22에서 64×64 블록을 5개 그룹으로 나눠 순차적으로 실측 깊이를 숨겼습니다. 정면 MoGe 전역 스케일 대비 지역 보정의 중앙 상대 오차는 2.81% → 0.42%, 90백분위는 7.80% → 1.69%였습니다. 겹치는 실측 209,832픽셀 기준이며 깊이 자체가 없는 곳의 정답은 모릅니다.
- UE 5.8 45장 평균 알파 점유율(알파 > 127)은 기존 8mm hybrid에서 86.51%, 개선된 4mm layered에서 91.15%였습니다. 여러 변경이 결합된 결과이며 구멍과 측면 왜곡이 남습니다. 이전 소프트웨어 투영 면적과 측정 방식이 다릅니다.

## 통합 메시의 Unreal Engine 5.8 자동 렌더링

Orbit Studio에서 테이크를 고르고 **3D 통합 → UE 렌더** 순서로 실행합니다. 파일 창에서 해당 테이크의 GLB를 선택하세요. 같은 이름의 JSON이 필요하며 프레임은 JSON을 따릅니다. AI 보완 결과는 미리 만든 `hybrid.glb`를 선택합니다. **Unreal 출력**은 기존 프레임별 에셋 내보내기입니다.

- 기본 프로젝트는 `D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject`입니다. 다른 프로젝트는 환경 변수 `BT_UE_PROJECT`로 지정합니다. 경로가 없으면 선택 창이 열립니다. PythonScriptPlugin, EditorScriptingUtilities, SequencerScripting, Interchange, MovieRenderPipeline이 필요합니다.
- 새 에디터 프로세스에서 실행마다 `/Game/BulletTime/Fusion_<ID>`에 빈 맵, Static Mesh, 정점 색상을 사용하는 Unlit 머티리얼, CineCamera와 Level Sequence를 저장합니다. 반복 실행 시 에셋이 누적됩니다.
- 앱은 촬영 라이브러리의 `renders/Fusion_<ID>`를 엽니다. `import.json`에 레벨과 시퀀스 경로가 있습니다. MRQ가 1280×720 PNG를 만든 뒤 파일 누락·단색·크기를 확인합니다. PATH에 FFmpeg가 있으면 H.264 MP4도 생성합니다. 오류는 `editor.log`와 `render.json`에서 확인합니다.
- CLI는 기본적으로 메시 옆에 새 출력 폴더를 만듭니다. `--out`은 아직 없는 경로를 지정하고 설치 경로가 다르면 `--editor`로 UnrealEditor.exe를 지정하세요.

```powershell
$p = "$HOME/BulletTime/captures/orbitA01"
python -m bt render-fusion --take $p --mesh "$p/fusion/hybrid.glb" --project "D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject" --seconds 3 --degrees 18
```

실제 UE 5.8에서 orbitA01 1대의 ±18° 왕복 45장과 합성 ring4의 360° 회전 90장을 확인했습니다. 둘 다 3초입니다. 원본 메시가 없는 부분은 검은 배경으로 남습니다.

## AI 리그 β · 단일 ZED용 가상 카메라 실험

Orbit Studio의 **AI 리그 β** 버튼에서 선택한 테이크에 맞는 통합 GLB와 같은 이름의 JSON이 필요합니다. 정지 프레임은 JSON을 따릅니다. 기존 UE 렌더 버튼은 종전대로 동작합니다.

1. 로컬 ComfyUI를 127.0.0.1:8188에 실행하고 LaMa(big-lama.pt), MoGe-2 및 GLB 출력 노드를 준비합니다. UE 5.8 프로젝트와 FFmpeg는 위 UE 렌더 절을 참조하세요. 앱은 ComfyUI를 직접 시작하지 않습니다.
2. 단일 ZED 테이크를 선택하고 **3D 통합**으로 메시를 준비합니다. **AI 리그 β**에서 이 GLB를 고릅니다. CLI는 새 출력 폴더를 지정합니다.
3. UE에서 좌우 5°~30°를 5° 간격으로 12대의 CineCamera에 배정해 한 프레임씩 렌더링합니다. MRQ의 RGB와 알파 마스크를 사용하며 광축 깊이와 월드 법선은 같은 카메라 행렬로 GLB 삼각형을 소프트웨어에서 투영해 계산합니다.
4. LaMa가 빈 영역을 채우고 MoGe-2가 추정한 깊이를 원본과 정렬합니다. 겹치는 픽셀 500개 미만 또는 전역 보정 후 중앙 상대 오차 10% 초과인 시점의 깊이는 버립니다. 적어도 다른 한 시점과 거리(5% 이내) 및 색상이 비슷하고 원본 표면을 가리지 않는 후보만 추가합니다. 안쪽 각도부터 이미 추가된 표면을 다시 투영해 중복을 줄입니다.
5. 새 GLB를 UE에 다시 가져와 같은 12대에서 비교합니다. 앱은 추가로 4초 왕복 렌더도 실행합니다. 전체 실행 시 UE에 네 개의 고유 맵과 시퀀스가 생성됩니다. 출력은 촬영 라이브러리의 `renders/Rig_<ID>` 아래에 보관합니다.

```powershell
$p = "$HOME/BulletTime/captures/orbitA01"
python -m bt virtual-rig --take $p --mesh "$p/fusion/temporal_blend.glb" --project "D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject" --out "$p/rig_new" --arc 30 --sweep
```

- `--arc`는 좌우 각각의 최대 각도이며 기본 30°, 상한 60°입니다. `--sweep`을 빼면 정적 12시점 비교까지만 진행합니다. `rig.glb`와 `rig.json`이 통합 결과입니다. `view_XX`에는 RGB, 마스크, 원본 깊이(mm), 월드 법선, 생성 이미지, 생성 깊이와 채택 후보가 있습니다. `rig_qa.json`과 `sweep_qa.json`은 알파 점유율과 기존 가시 부분의 RGB 변화를 기록합니다. FFmpeg가 있으면 비교 MP4 왼쪽은 입력, 오른쪽은 결과입니다.
- orbitA01 22번의 시간축 전용 GLB로 12시점 평균 점유율 70.99% → 93.83%, 기존 AI 혼합 GLB로 84.94% → 92.00%, 후자의 60프레임 왕복 영상에서 86.25% → 92.31%였습니다. 같은 장면의 서로 다른 입력입니다. 점유율은 알파가 127을 넘는 비율입니다.
- 한 번의 생성·재투영 실험입니다. 생성된 시점은 독립된 관측이 아니며 모니터 주변과 좌우 경계에 잘못 생성된 형상, 겹침과 빈틈이 남습니다. 실측 360°나 자유로운 후면 시점은 지원하지 않습니다.

### 2단계 확장 실험

**촬영 · 출력 설정 → AI 리그 β · ±30° → ±45° 2단계 복원**을 켠 뒤 **AI 리그 β**를 실행합니다. 기본값은 꺼짐입니다. 로컬 ComfyUI가 실행 중이어야 합니다. 기존 1차 명령에 `--expand-to 45`를 추가해도 됩니다.

```powershell
$p = "$HOME/BulletTime/captures/orbitA01"
python -m bt virtual-rig --take $p --mesh "$p/fusion/temporal_blend.glb" --project "D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject" --out "$p/rig_two_new" --arc 30 --expand-to 45 --sweep
```

- 첫 리그의 메시를 `inner/rig.glb`에 저장하고 두 번째 리그에 입력합니다. 2차 각도는 1차보다 크고 60° 이하여야 합니다. 최종 파일은 출력 루트의 `rig.glb`입니다.
- 앱 또는 `--sweep` 사용 시 UE에 총 7개 맵과 시퀀스가 생성됩니다. `sweep_original`, `sweep_before`, `sweep_after`는 같은 2차 카메라 경로에서 각각 입력, 1차, 2차를 렌더링합니다. `overall.mp4`는 입력과 최종 결과의 비교입니다. `expansion.json`은 원본 정점·색상·면 보존 여부와 전체 및 외곽 구간별 점유율을 기록합니다.
- orbitA01 22번 프레임에서 기존 1차 결과를 재사용해 ±45°로 확장했습니다. 60프레임 평균 점유율은 입력 79.90%, 1차 86.65%, 2차 89.53%입니다. 우측 30° 초과 구간은 각각 56.40%, 67.32%, 75.39%입니다. 2차 +22.5° 추정은 정렬 오차로 제외했습니다. 생성된 벽과 모니터 뒤쪽의 실제 깊이는 확인할 수 없습니다.

### AI 리그 품질 보정 · 기존 메시 보호 및 자동 재검사

**촬영 · 출력 설정 → AI 리그 보정 횟수**에서 0(기존 동작), 1~3회를 선택합니다. **AI 리그 β**로 촬영된 테이크를 처리할 때 마지막 리그에서만 실행됩니다. 2단계 확장 시 1차 결과를 보호합니다. 기존 리그는 설정의 **저장된 리그만 보정**으로 최소 1회 처리할 수 있습니다. 이때 동일한 테이크를 선택하고 `rig.glb`, `rig.json`, `before`, `after`, `view_XX`가 남아 있는 폴더를 지정합니다. 입력 파일은 갱신하지 않습니다.

```powershell
$p = "$HOME/BulletTime/captures/orbitA01"
python -m bt refine-rig --take $p --rig "$p/rig45" --passes 2 --project "D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject" --out "$p/quality_new" --sweep
```

기존 `virtual-rig` CLI에서는 `--quality-passes 2 --sweep`을 추가합니다. 로컬 ComfyUI와 UE 5.8이 필요합니다. 매회 추가 시점용 맵과 검사 맵이 생성되며 영상 검증 시 보정 전후 렌더가 추가됩니다. 출력 폴더는 새 경로를 사용하세요.

- 새 리그는 출력의 `quality/`, 저장된 리그 보정은 출력 루트의 **best.glb** 및 **quality.json**이 최종 선택 결과입니다. 승인되지 않은 후보도 진단용으로 남습니다. 별도 명령에서 `--sweep` 사용 시 `sweep.mp4` 좌측은 보정 전, 우측은 후보입니다. `motion.json`이 거부를 표시하면 `baseline` 영상을 사용하세요.
- `pass_N/confidence_XX.png`는 해당 회차의 보정 **전** 검사 지도입니다. 파랑은 보호 입력(기존 AI 포함), 초록은 투영 또는 다중 시점으로 지지된 면, 주황은 증거 부족, 빨강은 충돌·제거 후보, 검정은 결측입니다. 점수는 휴리스틱입니다. `evidence.npz`의 scores, votes, dissent는 보호 정점 이후의 정점 순서이고 drop은 보호 면 이후의 면 순서입니다.
- 원본 실측보다 15mm 이상 앞선 생성 정점, 중복 삼각형, 8면 미만의 고립 조각, 복수 시점의 강한 충돌을 검사합니다. 정면 실측과 8mm 이내로 정렬된 생성 정점에는 원본 색을 투영합니다. 나머지는 깊이 5% 이내와 색상 조건을 만족하는 시점의 색을 혼합합니다. 입력에서 이미 합쳐진 실측·시간축·AI 출처를 역으로 구분하지 않습니다.
- `error_XX.png`로 오류가 많은 방향을 찾고 최대 8개의 새 카메라를 배치합니다. 정리한 메시를 다시 렌더링하고 실제 알파 결손만 LaMa로 채웁니다. MoGe-2 깊이를 정렬하고 다중 시점 합의와 기존 12시점 가림 검사를 거쳐 재투영합니다. `audit.json`은 위치와 제거·색상 보정 통계, `view_XX/mask.png`는 실제 생성 대상입니다.
- 승인 조건은 평균 점유율 +0.1%p 이상, 각 시점 기존 가시 영역 손실이 화면의 0.5% 이하, 점유율 감소 0.2%p 이하, 기존 영역 RGB 평균 절대 변화 1.5/255 이하입니다. 98% 도달 또는 거부 시 중지하고 직전 승인본을 유지합니다. 왕복 영상에서는 원래 안정적이던 픽셀의 큰 색상 잔차 변화 비율도 검사합니다(0.2% 초과 시 보정 전 기준으로 복구). 움직이는 물체의 실제 잔상이나 가려진 면의 정확성을 증명하는 검사는 아닙니다.
- orbitA01 22번 실험에서 고정 12시점 평균 88.78% → 91.43% → 92.04%, ±45° 60프레임 왕복 평균 89.53% → 92.52%였습니다. 우측 모니터 뒤의 빈 공간과 늘어난 형상이 남습니다.

## 객체 분리 β · 단일 카메라용 선택 기능

1. Orbit Studio에서 촬영한 테이크를 고르고 재생 바의 **객체 분리 β**를 클릭합니다. 같은 테이크의 통합 GLB 또는 AI 리그 보정본 `best.glb`와 같은 이름의 JSON이 필요합니다. 앱은 메시의 정지 프레임을 엽니다. 다른 촬영본도 프레임 번호가 같을 수 있으니 원본을 확인하세요.
2. 모니터처럼 평평한 물체는 기본 상태에서, 사람이나 가구는 **일반 물체**를 체크한 뒤 각각 드래그합니다. 겹치면 평면이 먼저이고 같은 종류는 먼저 선택한 영역이 우선입니다. **평면 뒷판 12mm**는 모든 평면에 가상의 어두운 뒷면과 옆면을 붙입니다. 벽에는 끄세요.
3. **분리 시작**을 누릅니다. 기본 배경 보정은 로컬 ComfyUI(127.0.0.1:8188)의 LaMa를 사용합니다. 서버가 없으면 **ComfyUI 없이 채우기**를 선택하세요. 이 옵션도 드래그 분할에는 SlimSAM이 필요합니다.
4. 결과 폴더의 PNG를 확인하고 **UE 렌더**에서 `scene.glb`를 선택합니다. 같은 폴더의 `scene.json`, `background.glb`, 번호별 GLB를 유지하세요. 각 메시를 합쳐 원본 장면과 일치하는지 검사하고 UE에 개별 액터로 만듭니다. 조정은 렌더 후 생성된 맵에서 하세요. 결과는 새 폴더에 저장하며 기존 AI 리그 결과를 교체하지 않습니다.

SlimSAM은 [고정 버전](https://huggingface.co/Zigeng/SlimSAM-uniform-77/tree/79c09c1ce6b4ae51f00634ed171d9b8e888f6911)의 config.json, preprocessor_config.json, model.safetensors를 `~/BulletTime/models/SlimSAM-77`에 둡니다. 별도 Python 환경에 torch, transformers(테스트 5.24.1), numpy, Pillow가 필요합니다. 기본값은 D:/ComfyUI/venv/Scripts/python.exe이며 BT_SAM_PYTHON으로 변경할 수 있습니다. 기본 가중치는 SHA-256 검사 후 오프라인으로 로드합니다.

~~~powershell
$p = "$HOME/BulletTime/captures/orbitA01"
python -m bt object-layers --take $p --mesh "$p/quality01/best.glb" --plane 408 207 671 375 --panel-mm 12 --out "$p/object_new"
~~~

좌표는 원본 RGB의 왼쪽 위 기준 픽셀입니다. `--surface x1 y1 x2 y2`는 일반 물체입니다. `--plane` 대신 `--mask plane mask.png` 또는 `--mask surface mask.png`로 원본 크기의 흰색 전경 마스크를 주면 SlimSAM을 생략할 수 있습니다. `--local-fill`은 배경을 주변 색으로 채웁니다. 출력 경로는 새 폴더여야 합니다.

- 평면 내부의 유효 깊이가 60% 미만이면 기존 메시에서 평면을 추정합니다. 일반 물체에는 실측 깊이를 우선 사용합니다. 배경은 주변 40픽셀에서 단일 평면을 추정하므로 벽과 바닥이 함께 보이거나 가려진 영역이 크면 잘못될 수 있습니다. 전경은 원본 RGB, LaMa는 가려진 배경의 색만 담당합니다. 사람의 뒷모습이나 완전한 360° 형상을 복원하지 않습니다.
- 정면에서 유효한 깊이보다 15mm 이상 앞을 가리는 새 면은 제거합니다. `scene.json`의 reference_depth에 전후 깊이 통계를 기록합니다. 화면 채움률은 MRQ 알파 기준이며 실측 정확도와 다릅니다.
- orbitA01 22번 프레임, UE 5.8.4, 1280×720, ±45°, 60프레임 비교에서 모니터 하나만 분리한 결과는 평균 92.52% → 94.74%였습니다. 모니터 38,018픽셀 중 유효 깊이는 2,166개뿐이어서 메시로 평면을 추정했습니다. 정면 15mm 초과 앞쪽 오차 8 → 4개, 뒤쪽 오차 1,128 → 1,366개, 미표현 3,464 → 2,940개입니다. 기존 리그의 색 차이 한도를 34프레임에서 초과해 자동 채택하지 않았습니다. 뒤 패널까지 분리하면 95.05%지만 떠 보이는 문제가 있어 단일 모니터 결과부터 비교하세요.

## Canon CR-N300 + ZED 2i · 하이브리드 촬영 베타

**첫 연결**  ·  [Start-Control.cmd](Start-Control.cmd) → 상단 **CR-N300** → 카메라에서 설정한 RTSP 전체 주소 입력 → **다음 LIVE에 적용** → **LIVE DIRECTOR · 시작**. 첫 테스트는 XC 사용자, 비밀번호와 제어 IP를 비워두세요. 주소와 XC 설정은 앱 종료 후 유지하지 않습니다. 설정을 바꿀 때는 촬영을 먼저 종료하세요. ZED 한 대 전용으로 멀티 ZED 체크를 끄세요.

1. 영상만 확인하려면 RTSP를 켜고 두 화면의 구도와 끊김을 확인합니다. 실제 카메라가 없으면 **테스트 영상 선택**으로 MP4를 반복 재생할 수 있습니다. 파일 입력은 XC 모터 제어를 허용하지 않습니다. 시뮬레이션 표시는 출력에도 남습니다.
2. 두 카메라에서 공통으로 보이는 LED 점멸 등의 시점 차이를 측정합니다. Canon 쪽이 120ms 늦게 도착한다면 후면 지연 보정에 120을 입력합니다. 시작값 0ms, 매칭 허용 오차 40ms입니다. 보정은 영상 시각을 PC의 수신 시계에 맞추는 방식이며 센서 노출 동기화를 보장하지 않습니다. 카메라나 네트워크 설정을 바꾸면 다시 측정하세요.
3. **수평·정립 설치**를 가정합니다. ZED 광학 중심을 (0,0,0)m로 두고 ZED 기준 오른쪽 +X, 위쪽 +Y, 전방 −Z입니다. Canon 회전 중심 위치를 m 단위로 입력합니다. 팬 0°의 바라보는 방향을 ZED 전방 0°, 오른쪽 90°, 정반대 180°로 입력합니다. 예시 (0,0,−6), 180°는 ZED 앞 6m에서 ZED를 향하는 배치입니다. 현장 실측값으로 교체하세요. 천장 반전 설치·기울어진 베이스·렌즈 중심 이동 보정은 지원하지 않습니다.
4. AI Assist에서 CAM 01의 **사람 상자를 우클릭**합니다. 해당 분석 프레임의 깊이에서 몸통 중심을 추정해 예상 팬·틸트를 표시합니다. 중앙과 좌우에서 예상값을 먼저 확인하세요. 줌은 고정하고 넓은 화각으로 시작하세요.
5. 실제 제어가 필요하면 촬영을 종료하고 카메라의 XC 제어 IPv4, 사용자 및 비밀번호를 로컬 설정에 입력합니다. 다시 LIVE를 시작하고 선수를 우클릭한 다음 **추적 켜기**를 누릅니다. 카메라가 회전할 수 있으니 첫 기동 전 가동 영역과 방향을 확인하세요. XC는 HTTP Digest, 기본 HTTP 포트 80 및 절대각 명령을 사용합니다. 신뢰하는 촬영망에서만 사용하세요. 버튼으로 추적을 끄거나 모니터를 숨기면 추적을 해제합니다. 깊이·영상이 오래되면 이동을 중단하고 정지 명령을 시도합니다. 통신 장애 시 물리적 정지는 보장할 수 없습니다. 표시 각도는 명령 목표이며 실제 엔코더 값이 아닙니다.
6. **ZED + Canon · 듀얼 리플레이**를 선택해 F8 또는 후보 승인으로 저장합니다. 진입 → 선택 순간 정지 → 이후 동작을 양쪽에서 비교합니다. **ZED + Canon · UE 회전 삽입**은 같은 편집 중간에 ZED 기반 ±18° UE 5.8 회전을 삽입합니다. Auto 모드도 같은 경로를 사용합니다. 저장 후 자동 불릿타임을 껐다면 기본값은 원본만 저장입니다.

후면 영상은 별도 OpenCV 프로세스에서 수신·재연결합니다. BT_DIRECTOR_PYTHON 환경에 OpenCV가 필요합니다. 입력은 가로 최대 1920px JPEG로 변환하며 RAM 버퍼는 최대 400MB 또는 설정 길이+4초입니다. 긴 고해상도 구간에서는 오래된 후면 프레임이 먼저 만료될 수 있습니다. 일반 ZED 원본은 기존 형식 그대로 보존합니다. 테이크의 `canon/sync.json`에 정면 프레임별 후면 파일과 보정 후 영상 시각 차이를, `canon/*.jpg`에 대응 영상을 기록합니다. 매칭되지 않은 후면은 NO MATCHED FRAME으로 표시합니다. **후면 RGB를 깊이로 간주하지 않습니다.** 저장 후 아래 **후면 통합**에서 두 시점을 보정하고 후면 깊이를 추정할 수 있습니다.

~~~powershell
python -m tools.check_canon_rtsp
python -m pytest tests/test_canon.py
python -m bt highlight --take "테이크경로" --mode hybrid --out "새출력경로"
python -m bt highlight --take "테이크경로" --mode dual-ue --out "다른새경로"
~~~

재생성할 때는 실제 경로로 바꾸세요. 첫 명령은 FFmpeg로 만든 H.264를 루프백 RTSP에서만 송수신합니다. 프로토콜 참고 문서는 [Canon 제품 안내](https://www.usa.canon.com/shop/p/cr-n300) 및 [XC 사양서](https://output.nl/u/images/canon-xc-control-protocol-specifications-005.pdf)입니다.

## Orbit Studio 두 가지 작업 공간

`Start-Control.cmd`를 실행하면 상단의 **3D 재생성**과 **가상 콘서트**를 전환할 수 있습니다. 기존 촬영·리플레이·ComfyUI·Unreal·후면 통합은 3D 재생성에 모았습니다. LIVE DIRECTOR가 실행 중이면 먼저 종료하세요. 콘서트 관람방은 메뉴를 전환해도 유지됩니다.

### 가상 콘서트 · 스캔과 관객 참여

1. **가상 콘서트**에서 **3인 가상 무대 데모** 또는 **테이크 열기 → 선택한 테이크로 3D 스캔**을 고르세요. **ZED 2i · 5초 촬영 후 스캔**은 HD720 30fps와 BODY_18을 요청합니다. 실제 장비와 ZED SDK, 신체 추적 모델이 필요합니다.
2. 준비한 공연의 이름과 접속 범위를 확인한 뒤 **관람방 열기**를 누릅니다. 기본값은 이 PC에서만 접속입니다. 휴대폰 등은 같은 신뢰할 수 있는 사설망에서 PC의 해당 IP를 고르고 초대 링크를 복사해 전달합니다. 공유기 클라이언트 격리나 방화벽에 따라 접속이 제한될 수 있습니다.
3. 관객은 WebGL 2 브라우저에서 객석 2층, 무대 정면, 무대 위, 멤버 팔로우를 선택합니다. 1~4 키로도 전환합니다. 드래그와 방향키로 회전하고 두 손가락, 휠, +/− 버튼으로 거리를 조절합니다. 원위치는 현재 시점을 초기화합니다. 공연 시간은 서버 기준으로 반복되며 카메라 상태는 관객마다 독립적입니다.
4. **관람방 종료**로 송출을 중지합니다. 다시 열면 새 주소가 발급됩니다. 로그인이 없는 HTTP 방식이며 초대 링크를 가진 사람은 스캔 데이터를 내려받을 수 있습니다. 외부 공개나 유료 티켓 검증에는 사용하지 마세요. 새로운 스캔이나 데모로 교체하거나 앱을 정상 종료하면 임시 스캔은 삭제되며 원본 테이크는 유지됩니다.

**스캔 범위** — 저장한 RGB-D의 각 픽셀을 카메라 내·외부 보정값으로 3D에 배치해 최대 15fps로 재생합니다. 여러 ZED가 무대 중심을 둘러싸고 가장 큰 방위각 간격이 135° 이하인 경우 360° 회전을 엽니다. 그 밖에는 정면 ±25°로 제한합니다. 실제 가림과 빈 영역은 남을 수 있습니다. Canon RGB는 이 모드의 깊이 입력에 포함되지 않습니다. 멤버 팔로우에는 추적 ID와 유효한 관절 좌표가 필요합니다. 좌석과 상공은 가상 시점이며 실제 공연장의 좌석 측량 결과가 아닙니다.

**현재 범위** — 데모는 세 캐릭터가 움직이는 24초 합성 무대입니다. 촬영 후 공동 리플레이와 별도의 실시간 3D 송출을 지원합니다. 실시간 음향, 결제, 인터넷 배포는 포함하지 않습니다. 고대역폭의 실험적 로컬 방식으로 짧은 테이크와 소수 인원부터 테스트하세요.

**테스트와 재현** — `python -m bt concert --take captures/ring4 --out concert-scan`으로 새 출력 폴더에 독립 스캔을 생성합니다. `python tools/concert_demo.py Afterglow.html`은 서버가 필요 없는 단일 관객 체험 파일을 생성합니다. `python -m pytest tests/test_concert.py`로 스캔·접속·메뉴를 점검합니다. 별도 브라우저 테스트 `node tools/concert_browser.cjs DEMO_URL SCAN_URL OUTPUT_DIR`에는 실행 중인 데모와 관절 포함 스캔 관람방, Chrome, playwright-core가 필요합니다.

### 실시간 3D 송출 · ZED 2i와 관람 리허설

1. **가상 콘서트**에서 공연명과 접속 범위를 고릅니다. 먼저 이 PC에서만 시험하고 다른 기기는 신뢰하는 사설망에서만 연결하세요. 로그인 없는 HTTP 주소를 아는 사람은 배경을 포함한 RGB-D 기반 공연 데이터를 받을 수 있습니다. 화면의 가상 무대 합성은 데이터 익명화 기능이 아닙니다.
2. **실시간 3D 송출 → 저장 테이크로 송출 리허설**로 연습합니다. 저장 테이크를 실시간 속도로 읽고 반복하면서 3D 프레임을 바로 만듭니다. 미리 스캔할 필요가 없습니다. `captures/ring4`는 네 방향 합성 입력 예제입니다.
3. 실물 장비는 **ZED 2i 생중계 시작**을 선택합니다. 1대 HD720 30fps 입력, 3D 전송은 최대 15fps 목표입니다. 첫 유효 입력에서 무대 중심을 잡으므로 카메라를 고정하고 공연자를 중앙에 두세요. 멤버 팔로우는 시작 전에 ZED 신체 추적을 선택합니다. SDK 및 BODY_18 모델이 필요합니다. 추적을 끄면 수동 시점만 제공합니다.
4. 관객은 각자 카메라와 멤버를 고릅니다. **가상 무대 합성**은 무대 중심의 원기둥 안에 있는 점을 가상 무대에 보여 줍니다. 반경은 0.4~4 m입니다. 피사체가 잘리면 반경을 늘리거나 원본으로 돌아가세요. 바닥 높이와 중심은 고정된 근사값입니다. 단일 ZED는 전면 ±25°로 제한합니다.
5. **UE 수신 명령 복사**를 눌러 공연장과 시작 시점을 선택하세요. 아래 UE 5.8 가상 공연장 절을 참고하세요.
6. **송출 종료**로 카메라와 서버를 닫습니다. 재시작하면 링크가 바뀝니다. 브라우저는 1.2초 이상 끊긴 입력을 비우고 UE는 약 1초 후 숨기며 4초 후 수신을 종료합니다. 동영상·오디오는 자동 녹화하지 않습니다.

저지연을 위해 관객별 대기열을 누적하지 않습니다. 느린 수신자는 누락된 프레임을 건너뛰고 최신 데이터를 받습니다. 변환 ms는 PC 입력 또는 파일 읽기 시작부터 포인트 생성까지의 시간입니다. 네트워크와 화면 표시 지연은 별도입니다. 프레임당 36,000점, 15fps 기준 압축 전 약 43Mbps가 관객 한 명마다 필요합니다.

재현 명령은 `python -m bt concert-live --take captures/ring4`입니다. 출력에서 ready의 URL을 열고 q와 Enter로 종료합니다. `python tools/test_live_cloud.py 새결과폴더`는 전용 Unreal 에디터에서 수신 프레임과 표시 가능 점 수를 기록하고 종료합니다. `node tools/live_browser.cjs 관람주소 결과폴더`는 playwright-core와 Chrome으로 두 시점을 시험합니다.

### UE 5.8 가상 공연장

1. 에디터에서 Python Editor Script Plugin과 LiDAR Point Cloud 플러그인을 켭니다. 빈 레벨의 원근 뷰포트를 준비하고 실시간 갱신을 켜세요. 원점에 임시 무대가 들어오므로 기존 바닥이나 구조물이 있으면 겹칠 수 있습니다.
2. Orbit Studio → 가상 콘서트에서 실시간 송출이나 저장 테이크 리허설을 시작합니다. **UE 수신 명령 복사**에서 시작 시점과 공연자 반경(0.4~4m, 기본 1.4m)을 고른 뒤 복사한 명령을 UE 출력 로그 콘솔에 붙여넣습니다. 명령에 관람방 링크가 포함되므로 외부에 공유하지 마세요.
3. 정면·객석 2층은 공통입니다. 카메라 3대 이상이며 최대 방위각 간격이 135° 이하인 경우 측면·후면과 **자동 회전 · 12초**도 표시합니다. 수동 시점에서는 우클릭으로 시선을 바꾸고 우클릭 + WASD로 이동합니다. 자동 회전 중에는 카메라가 무대 중심을 바라봅니다. 단일 카메라의 측후면에는 관측되지 않은 빈 영역이 남습니다.
4. **같은 명령을 다시 실행**해 수신을 종료하세요. 임시 액터를 지우고 원래 에디터 카메라로 돌아갑니다. 시점·반경을 바꾸려면 종료 후 새 명령을 복사합니다. 레벨을 바꾸기 전에도 종료하세요.
5. **원본 전체 · 무대 끄기**는 기존 전체 장면 보기(최대 6,000점)입니다. 공연장 모드에서는 중심 기준 높이 -0.945~2.5m의 원기둥 안에서 최대 12,000점을 사용합니다. 배경물도 이 범위 안에서는 보입니다. UE 에디터의 로컬 카메라 한 대를 제어하고 웹 관객은 독립적으로 움직입니다. UE 무대는 LiDAR 포인트로 구성하며 실시간 음원이나 패키지 게임 실행은 지원하지 않습니다.

### 공연자 표현과 인물 고밀도

- 관객은 웹 화면의 **표현**에서 가우시안(기본)과 원본 점을 개별 전환합니다. 스캔 재생과 실시간 송출에 적용됩니다. 깊이가 가까운 점의 색을 화면에서 가중 평균합니다. 별도 학습이나 가려진 뒷면 생성은 없으며 UE 수신기는 기존 LiDAR 점 표현을 유지합니다.
- 운영자는 **가상 콘서트 → 인물 고밀도 · 스캔 / 송출**을 먼저 체크하고 다시 스캔하거나 송출을 시작합니다. CLI에서는 `concert`, `concert-live`에 `--detail`을 추가합니다. 추적 인물 최대 16명의 주변을 원본 깊이에서 촘촘히 읽습니다. 추적이 없으면 무대 중심을 사용하고 원본 해상도가 낮으면 기본 밀도를 유지합니다. 시청자가 원본 점으로 바꿔도 송출 데이터 크기는 그대로입니다.
- 고밀도는 기본 꺼짐입니다. 합성 4대 ring4 프레임 10에서 전체 데이터가 362,350 → 744,250바이트로 늘었습니다. 15fps 유지 시 관객당 약 43 → 89Mbps입니다. 무선망에서 끊기면 고밀도를 끄고 다시 송출하세요.
- 비교 재현은 Chrome과 playwright-core가 설치된 환경에서 `python -m tools.splat_compare captures/splat_qa`를 실행합니다. 기본 입력은 captures/ring4입니다. 무대 중심 반경 1.4m, 바닥 제외, 정면 960×540 합성 정답과 비교합니다. 원본 점 → 가우시안 → 고밀도 가우시안에서 실루엣 IoU는 73.2 → 73.2 → 81.1%, 피사체 RGB 평균 절대 오차(0~255)는 14.35 → 12.95 → 4.36이었습니다. 단일 합성 프레임 결과이며 실사 검증은 남아 있습니다.

### 공연 음원과 UE 5.8 시퀀스

- 데모는 120 BPM, 24초 길이의 자체 제작 음악을 포함합니다. 브라우저에서 **♫ 소리 켜기**를 눌러야 소리가 납니다. 입장 시간이 달라도 각 관객의 음원 재생은 공유 공연 시각에서 시작합니다. 2초 간격으로 재생 시계를 확인하고 65ms 넘게 어긋날 경우 위치를 다시 맞춥니다. 이 수치는 소프트웨어 보정 기준입니다. 블루투스 출력 지연이나 렌더링 부하에 따른 실제 오차는 장비마다 다릅니다.
- **가상 콘서트 → 테이크 스캔 → 음원 동기화 · UE 내보내기**에서 WAV·MP3·FLAC·M4A·OGG를 지정하세요. 데모도 음악 교체가 가능합니다. +100ms는 앞에 100ms 무음을 넣고 −100ms는 원곡 앞 100ms를 잘라냅니다. 공연보다 긴 부분은 잘라내고 짧으면 뒤에 무음을 붙입니다. 영상 길이는 최대 10분입니다. FFmpeg가 필요합니다.
- 음원은 관람방을 열기 전에 설정합니다. 원본 테이크는 그대로 유지되며, 새 스캔이나 데모로 바꾸면 음원도 초기화됩니다. 관객에게 변환된 PCM 오디오가 전송되므로 공유 권한을 확인하세요. 휴대폰은 짧은 곡부터 테스트하세요. 48kHz 스테레오 파일 전체를 다운로드하고 메모리에서 디코딩합니다.
- **UE 패키지**는 RGB-D 테이크에서만 생성할 수 있습니다. 음원을 적용한 뒤 설정을 다시 열고 정면, 객석 2층, 무대 위, 추적 가능한 멤버 중 하나를 골라 **현재 음원과 카메라로 UE 패키지 생성**을 누르세요. 기존 테이크 프레임률로 카메라 키를 기록하고 초당 최대 15개의 텍스처 메시를 표시합니다. 450개 메시 프레임까지만 지원합니다. 고해상도 멀티캠은 메시 임포트에 시간이 걸리므로 2초부터 시험하세요.
- 패키지는 테이크 라이브러리 아래 `renders/Concert_*`에 남습니다. UE 5.8에서는 변경 내용을 먼저 저장하고 Python Editor Script Plugin이 켜진 전용 프로젝트에서 작업 기록의 `py "…/import_concert.py"` 명령을 실행하세요. 새 레벨과 Level Sequence가 열립니다. 같은 이름의 기존 레벨은 덮어쓰지 않습니다. 음원이 있으면 SoundWave와 오디오 트랙이 추가됩니다. 저장한 맵과 시퀀스 경로, 가져오기 오류는 `ue_result.json`에 기록합니다. 브라우저 시청자의 개별 마우스 동작은 기록하지 않습니다.

## Orbit Studio 카메라 선택

오른쪽 **촬영 구성**에서 장비를 고릅니다. 촬영 중에는 구성이 잠깁니다. 저장 후 테이크와 정지점을 고르고 **카메라별 렌더 ↗**에서 사용할 영상과 출력을 선택하세요. 촬영 구성과 무관하게 해당 테이크의 실제 입력을 확인합니다.

| 촬영 구성 | 사용 방법 | 저장 후 출력 |
|---|---|---|
| ZED 2i 1대 | ZED 촬영 또는 LIVE DIRECTOR | 웹, MP4, UE ±18°, AI 리그 ±30°. 관절 데이터가 있으면 관절 360° |
| ZED 2i 1대 + CR-N300 | 상단 CR-N300 설정 후 LIVE DIRECTOR에서 F8 | 듀얼 화면 MP4, 듀얼 화면 + UE 회전, 후면 3D 통합 + UE. 같은 테이크에서 ZED 단독 출력도 가능 |
| ZED 2i 멀티 리그 | 촬영 설정에 ZED360 보정 파일 지정 | 웹, MP4, UE 멀티캠 360° 등 |

LIVE의 출력 목록에는 장비에 맞는 자동 출력과 원본 저장이 표시됩니다. 후면 3D 통합은 저장 뒤 대응점을 확인해야 합니다. 정지점에 매칭된 Canon JPEG가 없으면 듀얼 자동 출력은 원본만 저장하고, 카메라별 렌더에서는 ZED 단독만 선택할 수 있습니다. **듀얼 화면 + UE 회전**은 ZED 기반 회전을 삽입합니다. 후면 RGB까지 메시로 결합하려면 **후면 3D 통합 + UE**를 선택하세요.

### 다른 FPS 동기화와 Unreal 5.8 실시간 수신

**첫 설정**은 ZED 2i HD720 30fps와 CR-N300 IP 1080p 59.94fps를 권장합니다. 오른쪽 해상도 옆에서 ZED FPS를 선택하세요. 빠른 동작은 HD720 60fps로도 시험하되 깊이 처리 속도, USB 드롭과 메모리를 확인하세요. 해상도를 바꾸면 기본 FPS로 돌아갑니다. Canon의 프레임 주파수와 스트림 설정은 카메라에서 지정합니다.

1. **촬영 · 출력 설정 → LIVE · UE 5.8 동기 영상 전송**을 켭니다. **UE 수신 명령 복사**를 누른 뒤 LIVE DIRECTOR를 시작하세요.
2. 같은 PC의 UE 5.8 에디터에서 Python Editor Script Plugin을 켜고 출력 로그의 콘솔에 복사한 `py "…/unreal/orbit_live.py"` 명령을 실행합니다. UE 로그에 `Orbit Studio received live video`가 뜨면 첫 영상을 받은 상태입니다. 같은 명령을 다시 실행하면 수신기가 종료됩니다. 레벨을 바꾸기 전에 종료하세요.
3. UE Python 콘솔의 `import builtins; print(builtins.orbit_live.meta)`로 프레임 번호와 시차, 후면 유무, FreeD 값을 확인합니다. `builtins.orbit_live.targets[0]`은 첫 ZED, `targets[1]`은 Canon용 640×360 렌더 타깃입니다. 머티리얼 인스턴스의 텍스처 파라미터에 연결할 수 있습니다. 수신기가 자동으로 레벨이나 머티리얼을 변경하지 않습니다.
4. 전송은 기본 꺼짐이며 활성화하면 로컬 TCP 127.0.0.1:19858에서 한 클라이언트에 JPEG 미리보기와 메타데이터를 보냅니다. 신뢰할 수 있는 PC에서만 사용하세요. 매칭 실패 시 후면을 비우고, 0.75초 이상 수신이 없으면 두 타깃을 비웁니다. 에디터가 느릴 때 최신 쌍을 우선하므로 매 프레임 출력을 보장하지 않습니다. 깊이 원본과 고품질 재구성은 기존 테이크 저장 경로를 사용하세요. 패키지 런타임, Live Link 포즈 자동 적용, 하드웨어 젠록은 이 미리보기의 범위에 포함되지 않습니다.

**동기화 원리** — ZED SDK 시각과 Canon 영상 PTS를 PC 단조 시계에 매핑합니다. 최근 120개 오프셋의 하위 10% 지점으로 수신 지터를 줄이며, 사용할 수 없는 타임스탬프는 수신 시각으로 대체합니다. 입력 FPS를 정수로 반올림하거나 같은 프레임 번호끼리 연결하지 않습니다. ZED 시각마다 후면 지연을 뺀 가장 가까운 프레임을 고릅니다. 최근 프레임 간격 중앙값의 55%와 운영자 허용 오차 중 작은 쪽을 사용합니다. 59.94fps는 최대 약 9.18ms, 29.97fps는 약 18.35ms입니다. 프레임이 부족하면 운영자 설정만 적용합니다. FreeD는 선택된 후면 영상 시각에 맞춥니다.

일반 LIVE 모니터는 각 카메라의 저지연 미리보기입니다. 헤더에 최근 매칭 시차를 별도로 표시합니다. UE와 저장 테이크는 페어링을 위해 후면 지연과 허용 오차만큼 기다립니다. 저장 후 로그와 `canon/sync.json`에서 입력 FPS, 재사용 수, 누락 수, 매칭된 쌍의 절대 시차 95백분위수를 확인하세요. 후면이 느리면 한 장을 두 번 쓸 수 있고 이때 `reused`가 표시됩니다. 이 시차는 센서의 실제 노출 차이를 측정한 값이 아닙니다.

**현장 검증** — 두 화면에 공통 LED 또는 빠른 전자 스톱워치를 넣고 시작, 5분, 10분에 각각 여러 번 촬영하세요. Canon이 늦으면 후면 지연에 양수를 넣습니다. 전송 지연과 FreeD 지연은 따로 조정하세요. 공의 위치와 LED 전환이 실제로 맞는지 확인하고, 누락·재사용·P95와 함께 기록하세요. 30/59.94와 60/59.94를 비교하고 지연이 변하면 네트워크 버퍼와 스트림 설정부터 확인하세요.

**장비** — 같은 PC의 USB ZED와 IP Canon을 사용하는 이 경로에는 싱크 카드가 필요 없습니다. [ZED 2i 사양](https://docs.stereolabs.com/docs/products/cameras/zed/specifications)에 따르면 하드웨어 트리거가 없습니다. [Canon 공식 사양](https://www.usa.canon.com/bin/canon/downloadasset?path=%2Fcontent%2Fdam%2Fcanon-assets%2Fdata-sheets%2Fpro%2FCR-N300_Datasheet_web.pdf)에서 출력별 주파수를 확인하세요. SDI 직접 수신이나 방송 기준에 UE 출력 주기를 고정하려면 [Epic의 타임코드 및 젠록 문서](https://dev.epicgames.com/documentation/en-us/unreal-engine/timecode-and-genlock-in-unreal-engine)를 참고해 지원되는 영상 I/O 장비와 기준 신호를 별도로 검토하세요.

**재현** — `python tools/sync_benchmark.py`로 조합별 10분, 지연 120ms, 수신 지터 0~6ms, 간헐적 14ms 지연, 클럭 편차 65ppm을 모의합니다. 30/59.94의 P95는 7.944ms, 30/29.97은 15.868ms였습니다. `python tools/test_ue_sync.py 새결과폴더`는 별도 UE 5.8 에디터를 실행해 합성 영상 두 장의 렌더 타깃 픽셀을 30쌍 검사한 뒤 해당 에디터를 닫습니다. 테스트 전에 LIVE 송신을 종료하세요.

### FreeD 시간 보정과 렌즈 프로필

- 후면 지연을 먼저 맞춘 뒤 **FreeD 지연**에 보정된 영상 시각 대비 패킷 도착 지연을 ms로 입력합니다. 패킷이 20ms 늦으면 +20, 빠르면 −20입니다. 기본 0, 범위 ±1000입니다. 호스트 수신 시각 기준이므로 하드웨어 동기화까지 보장하지 않습니다.
- 수신을 시작하면 최초 유효 ID로 고정합니다. 양옆 패킷 간격이 100ms 이내이고 ID·줌·초점이 같을 때 각도를 보간합니다. 급격한 각도 점프와 렌즈 전환 경계는 제외합니다. 한쪽만 있으면 50ms 이내 최근접 패킷을 허용합니다. canon/sync.json에서 freed_matched와 프레임별 method를 확인하세요.
- Canon의 최종 스트림 해상도와 크롭, 전자식 보정 설정, 줌과 초점을 고정하세요. 화면 가장자리까지 골고루 덮도록 체커보드를 상하좌우로 기울여 최소 10장, 권장 20장 이상 PNG/JPG를 준비합니다. LIVE에 표시되는 ID, Z와 F 원시값을 기록합니다. 아래는 내부 교차점 9×6과 예시 값입니다. NumPy와 OpenCV가 설치된 별도 Python에서 실행하세요.

```powershell
$env:PYTHONPATH = ""
D:/ComfyUI/venv/Scripts/python.exe tools/calibrate_lens.py --images D:/boards --cols 9 --rows 6 --camera-id 1 --zoom 0 --focus 123 --out D:/canon_lens.json
```

- 회전축에서 광학 중심까지 실측한 경우에만 같은 명령에 `--nodal-mm 0 0 85`처럼 오른쪽·아래·전방 순서로 mm를 입력하세요. 기본값은 0입니다. 팬·틸트가 하나의 고정 축 교점에서 회전한다고 가정합니다.
- 후면 통합 창의 **렌즈 프로필**에서 JSON을 선택한 뒤 원본 영상의 대응점을 지정하고 **오차 확인**을 누릅니다. 프로필은 FreeD ID·줌·초점·해상도가 일치해야 합니다. 설정이 바뀌면 별도 프로필을 측정하세요. CLI에서는 rear-fusion의 `--pairs`와 `--lens D:/canon_lens.json`을 함께 사용합니다.
- Brown–Conrady 모델로 대응점을 보정하고 측정한 내부 파라미터를 고정해 자세를 추정합니다. MoGe 입력과 후면 메시 색상에 같은 보정을 적용합니다. 프로필을 생략하면 기존 핀홀 추정을 사용합니다.

**검증 범위** — 합성 체커보드 37장 RMS 0.117px, 별도 합성 대응점 20개 평균 재투영 오차 2.630 → 0.035px. 실제 ComfyUI와 UE 5.8로 720p 90프레임을 렌더했습니다. 중간 시점의 벽과 바닥에 빈 영역이 남습니다. 실물 CR-N300의 정확도와 지연은 현장 검증이 필요합니다.

## Canon 후면 통합 · FreeD, 공간 보정, AI 깊이와 UE

1. **FreeD 선택 설정** — CR-N300에서 FreeD D1의 전송 목적지를 촬영 PC와 UDP 포트로 지정합니다. Orbit Studio의 CR-N300 설정에서 송신 카메라의 IPv4와 동일한 포트(1024~65535)를 입력하세요. 0은 끔입니다. LIVE에서 각도와 원시 줌 값 또는 대기·포트 오류를 표시합니다. 지정한 IP의 29바이트 D1 패킷만 받으며 체크섬을 검사합니다. [D1 패킷 형식 참고](https://github.com/Aboutdept/AbotuDEPT_Omniverse_Tracking_Extensions/blob/main/README.en.md). 보정한 후면 수신 시각 기준 50ms 이내에 도착한 패킷만 canon/sync.json의 해당 프레임에 저장합니다. 자세 데이터만으로 설치 위치나 렌즈 왜곡이 결정되지는 않습니다.
2. **촬영** — ZED 한 대와 Canon이 같은 공간을 촬영해야 합니다. 각 카메라를 고정하고 초점과 줌을 유지한 상태에서 시작하세요. 두 화면 모두에서 보이는 고정 표식을 바닥과 벽, 높이가 다른 구조물에 넓게 분산합니다. 장면이 서로 다른 테스트 영상은 보정에 사용할 수 없습니다.
3. **공간 보정** — 동기화 테이크를 선택한 후 상단 **후면 통합**을 누릅니다. 명시한 정지 프레임이 없으면 이벤트 프레임을 씁니다. 왼쪽 ZED에서 깊이가 유효한 점, 오른쪽 Canon에서 동일한 점을 순서대로 10쌍 이상(권장 20쌍 이상) 지정합니다. **오차 확인**으로 일치점과 픽셀 오차를 검토합니다. 정면 3D와 후면 2D로 핀홀 카메라 내부·외부 파라미터를 추정합니다. 한 평면에 집중된 점, 과도한 오차, 누락된 프레임은 거부합니다. 줌 변경·강한 왜곡·심한 움직임이 있으면 새로 보정하세요.
4. **실행** — MoGe-2가 설치된 로컬 ComfyUI를 실행하세요. 필요하면 **UE 회전 렌더**를 체크하고 **후면 통합 시작**을 누릅니다. 작업 폴더는 테이크 아래 canon/Reconstruction_*입니다. 실행 전 저장한 같은 이름의 JSON이나 결과 안의 calibration.json은 **보정 불러오기**로 재사용할 수 있습니다. 같은 프레임은 입력 일치 검사를 합니다. 다른 프레임은 같은 테이크, 같은 카메라 ID와 줌·초점, 양쪽 FreeD 기록이 필요합니다. 측정한 광학 중심 오프셋과 팬·틸트 차이를 적용하며 보정점이 움직이면 오차가 발생합니다.
5. **검토** — combined.glb와 combined.json은 통합 결과입니다. front.glb, rear.glb를 같은 폴더에 유지하면 UE에서 별도 액터로 불러옵니다. UE 기본 경로는 피벗을 바라보며 정면에서 후면 카메라 위치로 짧은 방향으로 회전합니다. 렌즈 화각은 ZED 기준입니다. 두 카메라로 전 방향의 실측 정보를 확보할 수는 없습니다.

원본 MoGe 깊이(raw_depth_m.npy)를 ZED 대응점으로 미터 단위 보정하고 정면 영상과 색·깊이가 맞는 공통 표면을 우선합니다. 피사체 마스크가 유효하면 정면 실루엣 뒤의 연속된 영역으로 후면 깊이를 제한합니다. 좁은 배경 공백은 양쪽 깊이가 비슷할 때만 보간합니다. rear_depth_m.npy는 보정한 추정 깊이, shared.png는 공통 표면, rear_used.png는 삼각형 제거 전 후면 후보입니다. 정면 메시를 보존하고 정면에서 새로 15mm 초과 충돌이 발생하면 거부합니다. 이 검사는 후면 형상 정확도를 보장하지 않습니다.

~~~powershell
python -m tools.mock_canon captures/rear_demo
python -m bt rear-fusion --take captures/rear_demo --pairs captures/rear_demo/pairs.json --out captures/rear_result --render D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject
python -m pytest tests/test_rear_fusion.py
~~~

--render를 생략하면 GLB까지만 생성합니다. --pairs는 원본 픽셀 단위 [ZED x, ZED y, Canon x, Canon y] 배열의 목록입니다. --calibration을 대신 사용할 수 있습니다. 시뮬레이터는 120° 떨어진 카메라의 정답 깊이로 공통 가시점을 골라 대응점을 생성합니다. 재구성 코드는 truth.npy를 읽지 않습니다. 이 장면으로 알고리즘을 조정했으므로 아래 수치는 제어된 개발 사례이며 실전 성능 추정치가 아닙니다.

- 합성 후면 시점에서 정면 메시만 사용한 화면 채움률 40.84%, 통합 후 97.09%. 검은 공백을 채워도 깊이가 틀릴 수 있습니다.
- 피사체와 공에 해당하는 픽셀 중 정답과 15cm 이내인 비율은 초기 통합 8.18%, 보완 후 64.44%입니다. 보완 후 절대 깊이 오차 중앙값은 5.92cm입니다. 중간 시점의 벽 잔상, 바닥 경계와 팔다리 결손이 남습니다. 실제 CR-N300과 실제 경기 검증은 별도입니다.

## LIVE DIRECTOR · 하이라이트 리플레이

**먼저 시도할 설정** — [Start-Control.cmd](Start-Control.cmd) → VGA, 버퍼 5초 → **LIVE DIRECTOR · 시작** → 농구 / AI Assist → CAM 01 영상에서 림의 왼쪽 끝부터 오른쪽 끝까지 수평 드래그 → **웹 불릿타임**. 처음에는 골대와 선수 전신이 한 화면에 보이는 고정 구도를 사용하세요. 카메라를 옮겼다면 림을 다시 지정합니다.

- **AI Assist**에서는 후보를 클릭하고 **선택한 순간 저장**을 누릅니다. F8은 최근 2.5초 안에 감지한 유효한 최신 후보를 사용합니다. 없으면 버튼을 누른 시점을 저장합니다. 플레이어 옆 숫자는 추적 ID입니다.
- **Manual**은 분석을 끄고 F8 시점에 저장합니다. **Auto**는 점프도 포함해 후보마다 저장하고 선택한 출력을 실행합니다. 자동 송출은 없습니다. 모델을 실행할 수 없는 경우 F8을 사용하세요.
- 농구에서는 상승·하강하는 사람을 추적하고 림 부근에서 공이 위에서 아래로 통과하면 덩크 후보로 표시합니다. 림을 지정하지 않으면 점프만 감지합니다. 배구는 정점 근처의 공으로 스파이크 후보를, 댄스는 낮은 점프도 찾습니다. 각 종목은 검출 결과에 적용하는 규칙입니다. 실제 손과 공의 접촉, 득점, 선수 신원은 판정하지 않습니다. 카메라 이동·가림·멀리 있는 공·여러 선수의 교차에 취약합니다.
- 정지점은 분석한 프레임 중 선수 상자 중심이 가장 높았던 순간입니다. 몸통의 깊이가 충분히 일관되면 해당 위치가 회전 중심입니다. 나머지는 기존 테이크 기준을 사용합니다. 감지 시각의 원본 프레임 번호를 추적하며 만료된 후보를 다른 시점으로 바꿔 저장하지 않습니다. 재감지는 2초 동안 억제합니다. 후보는 최대 6개 표시합니다.
- **촬영 종료**를 누르면 남은 저장을 마칩니다. 창의 X는 모니터를 숨기며 상단 LIVE 모니터로 복귀합니다. 이벤트 전 구간은 RAM에서 순환하며 정지점 이후 약 1초까지 확보합니다. 저장 대기 한도는 3건입니다. 후처리는 순차 실행하며 대기 8건 초과분은 원본만 저장합니다. 입력 정보는 take.json의 extra.capture.director와 event_frame에 기록합니다.

### 출력 선택

| 저장할 때 실행 | 결과 및 조건 |
|---|---|
| 웹 불릿타임 | 기본 브라우저에서 재생 요청. 앱을 켜 두세요. 메인 창의 자동 불릿타임 체크는 LIVE 시작 시 초기값만 정합니다. |
| MP4 | 단일 카메라의 제한 회전 또는 멀티캠의 궤도 회전을 포인트 클라우드로 출력합니다. |
| UE 제한 회전 | ZED 단일 카메라 ±18°. 여러 대일 때는 18° 편도입니다. |
| AI 리그 | 단일 ZED, 가상 카메라 12개, ComfyUI LaMa 및 MoGe, ±30°. AI 리그 절의 사전 설정을 적용하고 로컬 서버를 실행하세요. 기존 리그 QA에서 거부되면 자동 영상 생성을 중단합니다. |
| UE 360° 멀티캠 | ZED360 보정된 여러 대가 필요합니다. 깊이 샘플 간격으로 복셀 크기를 정하고 중심에서 2m 이상 떨어진 배경에 실측 삼각형을 보충합니다. 시점이 부족한 장소는 구멍이 남습니다. |
| UE 360° 관절 추적 | 한 대로 가능. **촬영 · 출력 설정 → LIVE · 관절 추적 360°**를 먼저 켜고 LIVE를 시작합니다. BODY_18에서 정지점에 유효한 뼈가 5개 이상인 인물을 관절과 선으로 표시합니다. 선수 실사 뒷면이나 공은 생성하지 않습니다. 관절이 없으면 렌더를 중단하고 원본은 남깁니다. |
| 원본만 저장 | 캡처만 보관합니다. |

UE 하이라이트는 최대 3초의 진입, 정지점 전후 0.35초의 절반 속도, 3초의 회전, 최대 1초의 후속 동작으로 구성합니다. 무음이며 FFmpeg가 필요합니다. Studio는 첫 UE 작업에서 전용 5.8 에디터를 열고 120초 동안 추가 작업이 없으면 자동 종료합니다. 결과는 테이크 아래 Director_*/Highlight.mp4로 저장합니다. 완료 시 재생을 요청하며 **최근 MP4 재생**으로 다시 열 수 있습니다. 실패 시 작업 기록과 출력 폴더를 확인하세요.

~~~powershell
python -m bt highlight --take captures/ring4 --mode orbit --out captures/ring_demo_new
python -m bt highlight --take captures/demo --freeze 30 --mode pose --out captures/pose_demo_new
~~~

CLI 모드는 video, ue, rig, orbit, pose, hybrid, dual-ue입니다. 새 출력 경로를 사용하세요. --freeze 생략 시 이벤트 프레임, 없으면 중간 프레임입니다. UE 프로젝트는 BT_UE_PROJECT 또는 --project로 지정할 수 있습니다.

### 선택 설치 및 송출

분석은 CAM 01의 축소 JPEG만 별도 CPU 프로세스에 전달합니다. 카메라 영상은 외부 분석 서비스에 보내지 않습니다. BT_DIRECTOR_PYTHON 기본값은 D:/ComfyUI/venv/Scripts/python.exe입니다. 이 PC에서는 torch 2.14.1, torchvision 0.29.1, Pillow가 있는 Python 3.11 환경을 사용했습니다. 아래 첫 명령은 새 PC에서 공식 PyTorch 가중치 약 13.4MiB를 준비합니다. 두 번째는 선택 송출 모듈입니다. 해당 Python에 OpenCV와 NumPy도 필요합니다.

~~~powershell
$py = "D:/ComfyUI/venv/Scripts/python.exe"
& $py -E -c "from torchvision.models.detection import ssdlite320_mobilenet_v3_large as net; net(weights='DEFAULT')"
& $py -E -m pip install --target "$HOME/BulletTime/director-io" --no-deps SpoutGL==0.1.2 glfw==2.11.1 ndi-python==6.3.2.6
~~~

**Spout 송출**은 로컬, **NDI 송출**은 네트워크 출력입니다. 버튼을 누르고 MP4를 선택하면 Orbit Studio Replay 이름으로 한 번 재생합니다. 연결할 수신기를 먼저 준비하세요. 송출할 권한이 있는 영상만 선택하세요. Spout 송신 호출과 NDI 프레임 구성을 확인했으며 외부 수신 화면은 검증하지 않았습니다.

모니터는 초당 최대 약 12번 갱신합니다. 상단 fps는 장치 묶음의 실제 처리율이며 카메라별 fps는 타임스탬프 간격에서 추정합니다. 깊이는 샘플 중 유효한 비율이고 누락은 SDK 누적값입니다. 15ms 초과 시차나 시각 누락은 경고색으로 표시합니다. 카메라별 시각은 take.json의 extra.capture.camera_timestamps_ms에 저장합니다. 프리뷰 경고는 촬영을 중단하지 않습니다.

## 재실행과 긴 테이크 재생

ComfyUI 인페인트·SV3D·3D 재구성은 임시 폴더에서 결과를 만든 뒤 성공 시 게시합니다. 영상의 `--use-ai` 옵션을 사용할 때는 인페인트와 같은 정지 프레임을 지정하세요. 부분 회전이 끝난 뒤에는 마지막 카메라 각도에서 원래 동작이 이어집니다.

웹 뷰어는 재생 위치 주변의 RGB·깊이 텍스처를 최대 64프레임, 약 128 MiB 예산으로 캐싱합니다. 한 시점의 전체 카메라 텍스처가 이보다 크면 한 시점을 유지합니다. 혼합 FPS의 멀티 SVO는 유효한 타임스탬프가 있을 때 매 묶음에서 시간을 맞춥니다. UE 렌더는 기존 에디터 대기 작업을 보존하며, 이미 대기 작업이 있는 경우 PIE 렌더는 별도 큐에서 실행됩니다.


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

**실제 운용 PC(예정)**: ThinkStation P8(RTX 6000 Ada 48GB, RAM 128GB). 개발 PC(RTX 3070 8GB)에서는 가벼운 모델(SD1.5)을 쓰고, P8에서는 더 큰 모델(FLUX.1 Fill 등)로 올릴 예정입니다(HANDOFF 참고). 새 PC(ThinkStation P8) 원클릭 환경 복원은 **[setup/README_P8_SETUP.md](setup/README_P8_SETUP.md)**를 따르세요.

ZED 2i 사양 참고: 1080p 30fps, 2K 15fps, 깊이 0.3~20m(2.1mm 렌즈), 롤링 셔터. ZED SDK는 **NVIDIA GPU(CUDA)** 가 필요합니다.

## 전체 흐름

```
ZED 2i (실시간 / SVO2 녹화본) ──bt capture──▶ captures/<take>/  (RGB · 깊이 · 매트 · 스켈레톤 · take.json)
또는 bt mock (합성, 하드웨어 불필요)              │
                                                 ├─ bt export-web ────▶ <take>/web/     ─▶ bt view → viewer/index.html (WebGL2)
                                                 ├─ bt comfy inpaint ─▶ <take>/bullet/inpaint/ (빈 곳 AI로 채운 시점들)
                                                 ├─ bt comfy 3d ──────▶ <take>/bullet/3d_<model>/ (MoGe-2 GLB / TripoSplat 3DGS / Hunyuan3D MV)
                                                 ├─ bt comfy sv3d ────▶ <take>/bullet/sv3d/    (21장 생성형 360°)
                                                 ├─ bt export-video ──▶ bullet_time.mp4 / .gif (불릿타임·비교·MRQ 영상)
                                                 ├─ bt export-gs ─────▶ <take>/gs/      (3DGS/4DGS PLY + transforms.json)
                                                 └─ bt export-unreal ─▶ <take>/unreal/  (프레임별 glTF + 매니페스트 + 리타게팅)
                                                                          └─▶ unreal/import_bullet_time.py → Level Sequence + Mannequin AnimSequence
                                                                          └─▶ unreal/render_bullet_time.py → Movie Render Queue (PNG/EXR)
```

`--mode / --orbit-deg / --freeze / --orbit-seconds / --pitch` 옵션은 `export-web`, `export-video`, `export-unreal`, `export-gs`, `comfy inpaint`에서
**같은 의미**입니다. 같은 값을 주면 모든 결과물이 똑같은 불릿타임 샷을 보여 줍니다.

### 환경 진단 (`bt doctor`)

새 PC나 현재 PC에서 Python, GPU VRAM, ZED **카메라별 USB 3.x / USB 2.0 폴백 및 PCI xHCI 호스트 컨트롤러 부하 토폴로지**, 선택적 **ZED360 캘리브레이션 사전 점검(`--calib`)**, ComfyUI 사용 가능 백엔드, FFmpeg, 언리얼 엔진 설치 상태를 한 번에 점검하고 PC·리그 사양에 맞는 실행 명령을 추천받을 수 있습니다.

```powershell
python -m bt doctor
# ZED SDK(pyzed) + 4카메라 ZED360 캘리브레이션(시리얼 일치·베이스라인·360° 사각지대·Hunyuan3D 방위 슬롯)까지 점검:
C:\Users\MFC\venvs\zed-bt\Scripts\python.exe -m bt doctor --calib zed360_calib.json
```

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
python -m bt view --take captures/demo
```

(수동으로 `python -m http.server 8765`를 띄워 `http://localhost:8765/viewer/index.html?take=../captures/demo/web/manifest.json`으로 열어도 됩니다.)

- **불릿타임 (B)**: 재생 → 점프 정점에서 정지 → 카메라 회전 → 다시 재생
- 왼쪽 드래그 = 회전, 휠 = 줌, 오른쪽(또는 Shift) 드래그 = 이동, 더블클릭 = 원래 카메라 시점
- Space = 재생/정지, ←/→ = 한 프레임씩
- 토글: 점구름 / 스켈레톤 / 캡처 카메라 위치 / **실시간 GPU 깊이 범위 클리핑(`최소–최대 m`)** / **WebM 캔버스 녹화(`● REC`)**.
- AI 결과가 있으면 좌하단 AI 패널이 표시되며, **3D 시점 회전 자동 연동**과 **`AI 결과` / `원본 렌더` / `마스크` 전환 비교**를 지원합니다.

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
그다음 SDK 폴더의 `get_python_api.py`를 실행해 `pyzed`를 설치합니다. 파이썬은 SDK가 지원하는 버전이어야 합니다(ZED SDK 5.6부터 Python 3.8~3.15 지원).
카메라는 USB 3.0 포트에 연결합니다.

> **개발 PC 설치·검증 완료 상태 (2026-12-18)**
> - **CUDA 13.0.88** + **ZED SDK 5.6.1** + **`pyzed 5.6`** (`C:\Users\MFC\venvs\zed-bt`, Python 3.15.2) 설치 및 `ZED Diagnostic` GPU/CUDA/TensorRT 검증 완료.
> - **실물 ZED 2i(시리얼 `37719865`, FW 1523, 실측 4mm 렌즈 — `HFOV 68.5° / VFOV 41.7°`)** 실촬영 검증 완료:
>   - `captures/zed_live_test`(`VGA 15fps`, `NEURAL` 깊이, `--matte auto-fixed`, 30프레임) → `export-web` · `export-gs` · `export-unreal` → **UE 5.8.4 임포트·주점 오프셋·MRQ 실GPU 렌더(1280×720 PNG)** + **ComfyUI LaMa 실인페인트**까지 전 단계 통과.
>   - `captures/zed_live_body`(`--body BODY_38 --stream-save`, 22프레임): `skeleton_body38_3.5` TensorRT 최적화 및 38개 관절/37개 본 스트리밍 저장 실검증 통과.
> - 실행 시 `C:\Users\MFC\venvs\zed-bt\Scripts\python.exe -m bt capture ...`를 사용합니다.
> - *(주의: 현재 연결 케이블이 USB 2.0으로 폴백되어 `VGA 15fps`만 열림. `HD720/HD1080` 고해상도는 USB 3.0 지원 케이블로 교체 시 사용 가능)*

```powershell
python -m bt capture --out captures/take01 --seconds 3
```

| 하고 싶은 것 | 옵션 |
|---|---|
| **인스턴트 리플레이** (RT 360처럼 계속 녹화하다가 Enter를 누르면 직전 N초 저장, `q`+Enter로 종료) | `--out captures/replays --replay-buffer 4` |
| **장시간/멀티캠 스트리밍 저장** (RAM에 전 프레임을 쌓지 않고 백그라운드 큐로 즉시 디스크 저장) | `--stream-save` |
| 스켈레톤(바디 트래킹) 함께 저장 (**4캠 다중 카메라 3D 신뢰도 융합 + 프레임 간 ID 유지**) | `--body BODY_38` (`--body-model FAST/MEDIUM/ACCURATE`, `--body-cameras cam0|all`) |
| ZED Explorer로 녹화한 단일/멀티 SVO 변환 (쉼표 구분 시 타임스탬프 자동 정렬) | `--svo recording.svo2` 또는 `--svo cam0.svo2,cam1.svo2 --calib zed360_calib.json` |
| 촬영하면서 SVO도 남기기 | `--record-svo take01.svo2` |
| 해상도, fps, 깊이 모드 / USB 2.0 자동 폴백 / **혼합 해상도·FPS 안전 가드** | `--resolution HD720 --fps 60 --depth-mode NEURAL` (`--usb2-fallback`: USB 2.0 폴백 시 `VGA @ 15fps` 재시도; 혼합 시 최저 FPS 자동 제한) |
| **4캠 색감/노출 통일 잠금** (카메라 간 이음새 색차 방지, `-1`은 자동) | `--exposure 45 --gain 30 --whitebalance 5200` |
| 피사체 매트 (자동 / 프레임 고정 자동 / 수동 범위 m / **4캠 공통 3D 월드 원통 매트**) | `--matte auto` / `--matte auto-fixed` / `--matte 1.5,3.5` / `--matte world:1.5` (또는 `world:1.5,-0.5,2.2`) |
| **멀티캠 동기화 스큐 감시 / 드롭 가드** & PNG 인코딩 스레드 수 | `--max-skew-ms 25` (`--drop-skewed`), `--workers 16` (기본: CPU 코어 기반 최대 16 자동 스케일링) |
| 같은 폴더에 다시 촬영 | `--force` |
| **여러 대** (ZED360 보정 후, 카메라별 병렬 `grab` 스레드 자동 적용) | `--serials all --calib zed360_calib.json` |

촬영 팁: 피사체는 1.5~4m 거리에 두고 배경과 1m 이상 떨어뜨립니다. 조명은 밝게 합니다(롤링 셔터 번짐 감소).
빠른 동작이 많다면 HD720 60fps를 권장합니다.

## 3. ComfyUI: AI로 빈 시점 채우기

1. ComfyUI를 실행합니다(`python main.py`, 기본 주소 `http://127.0.0.1:8188`). 다른 주소면 `--server URL` 또는 환경변수 `COMFYUI_URL`을 씁니다.
2. 모델을 넣습니다(백엔드별 선택).
   - **인페인트 (`--backend sd15` 기본, 8GB)**: `ComfyUI/models/checkpoints/sd-v1-5-inpainting.ckpt` (`--ckpt 이름`)
   - **인페인트 (`--backend lama`, 8GB/48GB 고속·무환각 추천)**: `ComfyUI/models/inpaint/big-lama.pt` (`comfyui-inpaint-nodes` 필요, 설치 완료)
   - **인페인트 (`--backend flux-fill`, ThinkStation P8 48GB용)**: `models/diffusion_models/flux1-fill-dev.safetensors` + `models/vae/ae.safetensors` + `models/text_encoders/{clip_l,t5xxl_fp16}.safetensors` (ComfyUI 기본 노드만 사용, HF 라이선스 동의 필요)
   - **생성형 360° (`sv3d`)**: `ComfyUI/models/checkpoints/sv3d_u.safetensors` 또는 `sv3d_p.safetensors`(Stability AI *Stable Video 3D*, HF 라이선스 동의 후 내려받기)
3. 실행합니다.

```powershell
# 현재 PC GPU·서버에 맞는 최적 백엔드 자동 선택 (8GB → lama, 48GB P8 + 모델 설치 시 → flux-fill)
python -m bt comfy inpaint --take captures/take01 --backend auto --views 9

# 백엔드 직접 지정: lama (8GB 고속·무환각, 시점당 ~1초) / sd15 (기본) / flux-fill (48GB P8)
python -m bt comfy inpaint --take captures/take01 --backend lama --views 9
python -m bt comfy inpaint --take captures/take01 --backend sd15 --views 9
python -m bt comfy inpaint --take captures/take01 --backend flux-fill --views 9
```

- **마스크 정책 (실제 가림 영역만 AI에 전달)**:
  - **원거리 쉘(Far Shell)**: 깊이가 없는 원본 픽셀(하늘·유리·사거리 밖·어두운 물체 등)을 AI 구멍으로 비우지 않고 원거리 평면(기본 카메라 유효 깊이 95백분위수 × 1.5, `--shell-depth M`, `--no-shell`)에 원본 색상 그대로 투영합니다. 실물 기하는 짧은 `--shell-depth`에서도 항상 쉘보다 우선하며, 1px `splat=1` 경계 번짐도 자동 회수됩니다.
  - **화각 커버리지(`--outside`)**: 가상 카메라 회전으로 어떤 원본 카메라 화각에도 들어오지 않은 영역은 가림 구멍이 아닙니다. `--outside fill`(기본: 로컬 push-pull 확산으로 AI 환각 물체 0건), `--outside ai`(기존처럼 AI가 채움), `--outside keep`(검정 유지) 중 선택할 수 있습니다.
  - 스테레오 깊이 고립 잡음과 경계 플라잉 픽셀은 투영 전에 자동 필터링됩니다(`--edge-jump 0.10 --island-erosions 2`, `0`으로 해제 가능).

```powershell
python -m bt comfy sv3d --take captures/take01
```

### 3-1. ComfyUI 0.46+ 네이티브 3D 영역 재생성 (`bt comfy 3d`)

ComfyUI 0.46+ 코어에 기본 내장된 최신 로컬 3D 재구성 모델들을 별도 커스텀 CUDA 빌드 없이 바로 사용할 수 있습니다. 전체 카탈로그와 ThinkStation P8(48 GB) 플래그십 모델 목록은 **[setup/README_COMFY_3D_MODELS.md](setup/README_COMFY_3D_MODELS.md)** 및 **[setup/manifest_3d_models.json](setup/manifest_3d_models.json)**을 참고하세요.

```powershell
# 모델 원클릭 다운로드 (8GB 빠른 세트: MoGe-2 + TripoSplat / P8 48GB 전체: TRELLIS.2·Pixal3D·Hunyuan3D·UltraTex·Wan 2.2 14B 등)
powershell -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile rtx3070_8gb_quick
powershell -ExecutionPolicy Bypass -File .\setup\install_comfy_3d_models.ps1 -ComfyDir D:\ComfyUI -Profile p8_48gb

# 실행 예시 (CLI)
python -m bt comfy 3d --take captures/zed_live_test --model moge2                  # 8GB: 단일 RGB -> 메트릭 3D GLB + 깊이/법선 (<5초)
python -m bt comfy 3d --take captures/demo --model triposplat --views 12           # 8GB: 단일 이미지 -> 262K 3DGS .ply + 360° 12시점
python -m bt comfy 3d --take captures/ring4 --model hunyuan3d-mv                   # P8 48GB: 4×ZED 2i 링 -> 월드 방위각 기반 front/left/back/right 자동 매핑 후 3D GLB 메시
```

- 서버 없이 입력 이미지와 워크플로 JSON만 만들려면 `--dry-run`을 붙입니다. inpaint는 간단한 로컬 채우기 결과를 함께 만들어 뷰어에서 볼 수 있습니다. sv3d의 dry-run은 입력만 만듭니다.
- SV3D 모델 종류(`sv3d_u` / `sv3d_p`)는 파일 이름에서 자동으로 판단합니다(`--variant u|p`로 지정 가능). 시점별 각도 매핑이 모델마다 달라서 필요합니다.
  SV3D의 회전 방향은 아직 실제 결과로 확인하지 못했습니다(HANDOFF.md 참고).
- ComfyUI 화면에서 직접 열어 보려면 `python -m bt comfy dump-workflows`를 실행한 뒤 `comfy/workflows/*.json`(`inpaint_api.json`, `lama_inpaint_api.json`, `flux_fill_api.json`, `sv3d_api.json`, `moge_3d_api.json`, `triposplat_3dgs_api.json`, `hunyuan3d_mv_api.json`)을 ComfyUI 창에 끌어다 놓습니다.
- 결과는 `<take>/bullet/inpaint/`, `<take>/bullet/sv3d/`에 저장됩니다. `export-web`을 **다시 실행하면** 뷰어 AI 패널에 표시됩니다.
- `sd15`, `flux-fill`, `sv3d`는 모두 **ComfyUI 기본 노드**만 사용하며, `lama`는 `Acly/comfyui-inpaint-nodes`를 사용합니다.
- **실제 `D:\ComfyUI` 0.46.0 서버(Python 3.11.8, `torch 2.14.1+cu130`, RTX 3070 8GB) 검증 완료**:
  - 7개 API 워크플로(`sd15`, `lama`, `flux-fill`, `sv3d`, `moge2`, `triposplat`, `hunyuan3d-mv`) 전부 실서버 `GET /object_info` 스키마·링크 검증 통과.
  - **`--backend auto` → `lama` 실생성 통과**: `captures/demo` 5시점 ~11.2초, 실촬영 `captures/zed_live_test` 5시점 **8.91초**(원거리 쉘 + `--outside fill` 적용 후 `yaw=0°` 마스크 0.0%·깊이 결손 26.8% 원본 RGB 선명 유지, `yaw=-30°` AI 마스크 4.3%·벽면 플라잉 픽셀 점 0건·환각 객체 0건 육안 확인).
  - **`--backend sd15` 실생성 통과 (새 마스크 정책 적용)**: `captures/demo` 5시점 **43.33초** — `yaw=0°` 마스크 0.0%(AI 생략, 하늘 1px halo 0건), `yaw=±30°` AI 마스크 **4.5~4.7%**(피사체 뒤 실제 가림 구멍만 AI가 채움, 화각 밖 환각 물체 0건 육안 확인).
  - **`bt comfy 3d --model moge2` 실생성 통과**: 실촬영 `captures/zed_live_test` 프레임 → **4.84초**, 2.96 MB 텍스처 `.glb` + 고밀도 깊이·법선 맵 생성(ZED 스테레오 결손 영역까지 복원).
  - **`bt comfy 3d --model triposplat` 실생성 통과**: `captures/demo` 단일 프레임 + BiRefNet → **43.07초**(8GB OOM 없음), **262,144개 가우시안 `.ply`(17.83 MB)** + 360° 12시점 렌더(`triposplat_360.mp4`) 생성·육안 확인.
  - P8 48GB 전용 모델(`hunyuan3d-mv`, `hunyuan3d-2.1`, `trellis2/pixal3d`, `ultratex`, `wan22_camera_14b`, `flux_fill_dev`, `sv3d`)은 [setup/install_comfy_3d_models.ps1](setup/install_comfy_3d_models.ps1)로 원클릭 설치 가능.

## 4. 언리얼 엔진

**준비**: UE 5.3 이상(5.1~5.8 호환). 필수 내장 플러그인: *Python Editor Script Plugin*, *Editor Scripting Utilities*, *Sequencer Scripting*, *Movie Render Queue*(`MovieRenderPipeline`). glTF 가져오기(Interchange)는 기본으로 켜져 있습니다.

> **개발 PC 프로젝트 플러그인 구성 (`D:\UnrealProjects58\ZedBulletTime`, UE 5.8.4)**
> - 활성화 완료(내장): `PythonScriptPlugin`, `EditorScriptingUtilities`, `SequencerScripting`, `Interchange`, `MovieRenderPipeline`, `LiveLink`, `LiveLinkCamera`, `LidarPointCloud`.
> - 설치·검증 완료(커스텀):
>   - `Plugins/ZEDLiveLink` (UE 5.8.4용 직접 빌드·탑재, 66개 에셋 로드, 오류 0)
>   - `Plugins/Stereolabs` (`stereolabs/zed-UE5` v5.6.0, CUDA 13.0 + ZED SDK 5.6.1 연동으로 UE 5.8.4 전 타깃 빌드·탑재, 292개 에셋 및 `SlCameraProxy`/`ZEDCamera`/`SpatialMappingManager` 클래스 로드 검증 완료)

```powershell
python -m bt export-unreal --take captures/take01 --stride 2
# 4카메라 링 중복 메시 제거(시점 품질 cos/d 기준 1캠만 유지, 이중 겹침·용량 절감):
python -m bt export-unreal --take captures/ring4 --stride 2 --dedup-overlap
```

언리얼 에디터 **Output Log → Cmd** 입력창에서 다음을 실행합니다.

```
py "C:/경로/zed-bullet-time/unreal/import_bullet_time.py" "C:/경로/zed-bullet-time/captures/take01/unreal/manifest.json"
```

- 결과는 `/Game/BulletTime/<take>/`에 만들어집니다. 프레임별 메시와 **`LS_BulletTime_<take>` 레벨 시퀀스**가 생깁니다.
  시퀀스에는 프레임 가시성 트랙, 궤도 시네 카메라, 카메라 컷, 스켈레톤 관절 구(**다중 인물 `people` 지원**)가 들어 있습니다.
- **UE5 마네킹 자동 리타게팅**(`bt/body_retarget.py`): 테이크에 스켈레톤(`BODY_38` / `BODY_34` / `BODY_18` / `MOCK_16`)이 있고 프로젝트에 마네킹 에셋(`SKM_Manny_Simple`, `SKM_ZED_Manny` 등, `BT_MANNEQUIN` 환경변수로 지정 가능, `BT_MANNEQUIN=none`으로 비활성화)이 있으면 **`AS_BulletTime_<take>` `AnimSequence`**(18개 주요 본 트랙)를 베이크하고 `BT_<take>_Mannequin` 액터를 시퀀스에 자동 바인딩합니다. **2명 이상의 다중 인물** 테이크에서는 `BT_<take>_Mannequin_P<id>` 및 `AS_BulletTime_<take>_P<id>`로 모든 인물을 자동 베이크·바인딩합니다.
- **Movie Render Queue(MRQ) 자동 렌더**(`unreal/render_bullet_time.py`):
  - 에디터 내 PIE 렌더: `py "C:/경로/zed-bullet-time/unreal/render_bullet_time.py" "C:/경로/manifest.json" "D:/out"`
  - CLI/GPU 헤드리스 렌더: `BT_RENDER_MODE=save_queue`로 `MRQ_BulletTime_<take>` 큐 에셋을 저장한 뒤, `UnrealEditor-Cmd.exe <Project>.uproject <Level> -game -MoviePipelineConfig="/Game/BulletTime/<take>/MRQ_BulletTime_<take>.MRQ_BulletTime_<take>" -unattended -windowed -resx=1280 -resy=720`로 PNG/EXR 시퀀스 출력 (`BT_RENDER_RES`, `BT_RENDER_FORMAT=png|exr`, `BT_RENDER_FRAMES=start:end` 지원).
- 다시 실행하면 같은 테이크의 이전 액터와 시퀀스를 교체합니다.
- **CineCamera 주점(`cx, cy`) 센서 오프셋 자동 반영**: UE 5.4+ `CameraFilmbackSettings.sensor_{horizontal,vertical}_offset`으로 실제 ZED 카메라의 비대칭 주점을 정밀 재현합니다(UE 5.8.4 `MinimalViewInfo.calculate_projection_matrix` 부호 규약 실측 검증 완료).
- **UE 5.8.4에서 실제로 확인함**(테스트 프로젝트 `D:\UnrealProjects58\ZedBulletTime`):
  - 합성 `demo`: GLB 60개 임포트, 149프레임 시퀀스, 메시·카메라 정렬 오차 0.0 cm, `AS_BulletTime_demo` 마네킹 리타게팅(18본, 점프 +45.0 cm), MRQ 실GPU PNG 렌더(서 있는 구간 5장 + 점프·회전 3장) 육안 검증.
  - **실물 ZED 2i 촬영본(`zed_live_test`)**: 실측 주점 오프셋(`0.655 mm`, `0.115 mm`) 반영 임포트 + **MRQ 실GPU 1280×720 PNG 렌더(3장) 육안 검증 완료**.

## 5. 4DGS / 3DGS 출력 (`export-gs`)

RGB-D 프레임에서 깊이 법선 기반 이방성(anisotropic) 가우시안 디스크를 계산해 표준 바이너리 리틀엔디안 **3DGS `.ply` 시퀀스**(17×`float32`: `x..z, nx..nz, f_dc_0..2, opacity, scale_0..2, rot_0..3`)와 불릿타임 `manifest.json`, 그리고 Nerfstudio/4DGS 학습기용 `transforms.json`을 내보냅니다.

```powershell
python -m bt export-gs --take captures/demo --stride 1 --format 4dgs
```

| 하고 싶은 것 | 옵션 |
|---|---|
| 3DGS PLY 시퀀스만 출력(`transforms.json` 생략) | `--format 3dgs` |
| 피사체 매트 영역만 스플랫 추출 | `--matte-only` |
| **4카메라 중복 영역 제거** (카메라별 `cos/거리` 최고 시점 1대만 유지, 이중 스플랫 방지) | `--dedup-overlap` (`--overlap-tol 0.06`) |
| 해상도/프레임 간격 조절 | `--stride 2 --every 2` |
| 스플랫 크기·두께·불투명도 조절 | `--scale-mult 0.75 --normal-scale 0.15 --opacity 0.95` |

- 출력 위치: `<take>/gs/` (`frames/frame_000000.ply`, `manifest.json`, `transforms.json`). `captures/demo`(~18.4만 스플랫/프레임)와 `captures/ring4`(4대 합산 ~73.5만 스플랫/프레임)에서 정상 출력·법선/쿼터니언 정합 검증 완료.

## 6. 영상 / GIF 바로 내보내기 (`export-video`)

테이크 전체 불릿타임(원거리 쉘 `InpaintScene` 기반 점구름 또는 **360° 순환 보간 지원** AI 회전), ComfyUI 인페인트 전후 비교, 언리얼 MRQ PNG 시퀀스를 **H.264 `.mp4` / `.webm`**(FFmpeg 사용) 또는 **`.gif` / `.webp`**(Pillow 내장, FFmpeg 불필요)로 바로 인코딩합니다.

```powershell
# 1) 테이크 전체 불릿타임 (pre → 정지 회전 → post; --use-ai 붙이면 정지 구간을 bullet/inpaint 뷰로 보간)
python -m bt export-video --take captures/zed_live_test --use-ai --out captures/zed_live_test/bullet_ai.mp4

# 2) AI 인페인트 전후 비교(원본 렌더 | AI 결과) 왕복 부메랑 영상 / GIF
python -m bt export-video --take captures/zed_live_test --source inpaint --boomerang --compare --out compare.mp4
python -m bt export-video --take captures/zed_live_test --source inpaint --boomerang --compare --width 640 --out compare.gif

# 3) 언리얼 MRQ 렌더링 PNG 폴더 → MP4 변환
python -m bt export-video --frames-dir D:/UnrealProjects58/ZedBulletTime/Saved/MovieRenders/zed_live_smoke --fps 15 --out ue_mrq.mp4
```

## 테이크 데이터 형식

```
captures/<take>/
  take.json                 카메라 내부/외부 파라미터, fps, 피벗, 스켈레톤 형식
  cam0/000000_rgb.png       ZED 왼쪽 영상 (8-bit RGB)
  cam0/000000_depth.png     깊이 (16-bit, mm, 0 = 무효)
  cam0/000000_mask.png      피사체 매트 (선택)
  bodies/000000.json        스켈레톤 관절 (월드 좌표 m, 선택)
  web/ bullet/ unreal/ gs/  각 단계의 출력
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

### QA·회귀 테스트 필수 원칙 (사각지대 방지)

단순 정상 경로와 방금 고친 `git diff`만 테스트하면 기존 코드나 비대칭·실패·장시간 조건에서 결함을 놓칩니다. 새 기능 추가나 버그 수정 시 반드시 아래 항목을 점검하세요(세부 체크리스트는 [AGENTS.md 5-1절](AGENTS.md#5-1-qa테스트-사각지대-방지-규칙-필수-체크리스트)).

1. **실패 시 기존 상태 보존**: 기존 출력 파일이나 UE 공용 MRQ 큐가 있는 상태에서 연결 실패·예외가 발생해도 기존 결과/작업이 삭제되지 않는지 확인(스테이징 후 교체).
2. **비대칭·누적 드리프트 검증**: 기본값(`360°`/`sweep`, 동일 FPS) 외에 **부분 회전(`orbit 90°`/`180°`)의 `post` 구간 움직임**과 **혼합 FPS(30+15fps) 멀티 스트림의 15프레임 이상 시간 동기화**를 검증.
3. **명시적 `0` vs 누락/`NaN` 분리**: 좌표는 유한값인데 신뢰도(`confidence`)가 `0`인 경우처럼 명시적 `0`이 기본값(예: `50`)으로 오처리되지 않는지 단위 테스트.
4. **단계 간 메타데이터 일치 검사**: `index.json`/`manifest.json`의 생성 `frame` 등을 후속 단계(`export-video --use-ai` 등)에서 버리지 않고 `--freeze`와 대조.
5. **보조/인터랙티브 스크립트 분기 호출**: `tools/`·`unreal/` 스크립트의 스크린샷·콜백 분기도 최소 1회 직접 호출해 인자 충돌(`TypeError` 등) 차단.
6. **장시간 4캠 리소스 예산 점검**: 1~2초 데모뿐 아니라 `4카메라 × 30fps × 60초` 기준 RAM/GPU VRAM 상한(뷰어 텍스처 캐시 등)을 수식으로 확인.
7. **Diff 외 전체 파이프라인 감사**: 마일스톤 QA 시 변경 diff뿐 아니라 호출 경계·기존 보조 스크립트까지 함께 점검.

## 한계와 다음 단계

- **카메라 한 대**: ±30°를 넘으면 뒷면이 비고, 그 부분은 AI가 추측해서 그립니다. 진짜 360°는 ④(여러 대)가 필요합니다.
- **동기화**: ZED 2i 여러 대는 하드웨어 동기화가 없어 약 1프레임 오차가 생길 수 있습니다.
- **속도**: RT 360은 15~20초 안에 나오지만, 이 프로토타입은 PNG 저장 후 오프라인으로 처리합니다(인페인트는 시점당 수 초~수십 초).
- **실물 미검증**: ZED 2i USB 3.0 고해상도(HD720/HD1080) 촬영(현재 USB 2.0 케이블 폴백 → `VGA 15fps`만 실검증 완료), SV3D(모델 미설치).
- **AI 채우기 품질**: 원거리 쉘 + 화각 커버리지 정책(`--outside fill`) + 배경 연장 프롬프트 개선으로 SD1.5/LaMa의 화각 밖 환각 문제를 해결했습니다(실물 GPU 검증 완료). ThinkStation P8(48GB)에서는 `FLUX.1 Fill [dev]`와 `TRELLIS.2`/`Hunyuan3D` 등 대형 로컬 3D 모델로 추가 고품질화가 가능합니다. 아래 검증 현황 표를 참고하세요.
- 다음 후보: 실물 ZED 2i 촬영 후 전 단계 재검증, `zed-UE5` Live Link 실시간 프리뷰, 4DGS 학습기(gsplat/4DGaussians) 연동, MV-Performer류 다시점 생성 모델.

## 검증 현황 (2026-12-19 기준, 이 표는 실제 검증이 늘어날 때마다 갱신)

| 항목 | 상태 | 어떻게 확인했나 |
|---|---|---|
| Canon 후면 통합 | 베타 | FreeD 루프백 및 합성 120° 대응점, 실제 ComfyUI와 UE 5.8 90프레임 렌더 확인 |
| Canon CR-N300 | 베타 | ZED 실기 + 모의 후면 60/60 매칭. 로컬 RTSP 수신, 모의 XC, UE 45프레임 삽입 확인. 실제 Canon 제어 및 광학 동기화 미검증 |
| LIVE DIRECTOR | 베타 | 실제 ZED 2i VGA 47프레임 저장과 MP4 출력, 실촬영 AI 리그, 합성 4대 및 관절 360° UE 출력 확인. 실제 경기 감지율은 미측정 |
| 객체 분리 β | 실험 | 실촬영 모니터 분리 및 UE 별도 액터 렌더 완료. 색 변화 한도 초과로 기본 적용 보류 |
| 코어·전체 파이프라인 | ✅ | `python tools/handoff.py check` **ALL GREEN** (`pytest` 281개 + `node` 21개 통과) |
| 환경 진단·USB 토폴로지·캘리브레이션 (`doctor`, `capture`) | ✅ | 실PC `bt doctor`로 RTX 3070 8GB·FFmpeg 9.1·UE5·카메라별 USB 2.0/3.x(`PID_F880` UVC 기준)·PCI xHCI 컨트롤러 토폴로지 + `--calib` ZED360 360° 커버리지·광축 교차점 점검 + 실물 ZED 2i `--usb2-fallback` 실촬영 통과 |
| 멀티 ZED 성능 & 4캠 리그 기능 (`capture_zed.py`) | ✅ | pytest 59개 통과(노출/WB 통일 잠금·3D 월드 원통 매트·혼합 해상도/FPS 가드·`--max-skew-ms`/`--drop-skewed`·`--body-cameras all` 3D 융합+ID 유지·`--workers`) + **실물 ZED 2i `--stream-save`·`--matte auto-fixed`·`--body BODY_38` 실검증 통과** |
| **영상 / GIF 출력 (`export-video`)** | ✅ | pytest 6개 통과(360° AI 순환 보간·원거리 쉘 통합) + 실물 ZED 2i `bullet_pc.mp4`·`bullet_ai.mp4`·`lama_compare.mp4`/`.gif` + 실UE 5.8.4 MRQ PNG→`ue5_mrq_zed_live.mp4` 생성 검증 |
| **4DGS / 3DGS 출력 (`export-gs`)** | ✅ | pytest 14개 통과(`--dedup-overlap` 엄격 전순서 중복 제거, 4캠 35.3% 절감) + `demo`·`ring4`·실물 `zed_live_test` PLY/`transforms.json` 검증 통과 |
| 브라우저 뷰어 (`viewer/` + `bt view`) | ✅ | `bt view` 로컬 서버 + 실제 브라우저 검증: 실물 ZED 2i 30프레임 + LaMa 9시점, 실시간 깊이 클리핑, AI 원본/마스크 비교, 3D 시점 연동, REC 버튼, 콘솔 오류 0건 |
| **언리얼 5.8.4 (임포트·오프셋·다중 마네킹·MRQ·ZED)** | ✅ | pytest 24개 통과(`--dedup-overlap` 29.8% GLB 절감·다중 인물 `people` 마네킹/스켈레톤 재실행 멱등성) + `D:\UnrealProjects58\ZedBulletTime` 실에디터 검증(`demo`·실물 `zed_live_test` 주점 오프셋·MRQ 1280×720 PNG·`ZEDLiveLink`·`Stereolabs zed-UE5 v5.6.0`) |
| glTF 규격 | ✅ | Khronos 공식 glTF Validator: 오류 0, 경고 0 (1대와 4대 GLB 모두) |
| **ComfyUI 멀티 백엔드 & 마스크 정책 (`auto`/`sd15`/`lama`/`flux-fill`)** | ✅ | `D:\ComfyUI` 0.46.0 실서버: 4종 워크플로 스키마 통과 + 원거리 쉘·화각 커버리지(`--outside fill`)·1px halo 수정 실검증: **`sd15`(`demo` 5시점 43.3초, `yaw=0` 0% / `±30°` 4.5~4.7%, 환각 0건)** · **`--backend auto`→`lama`(`zed_live_test` 5시점 8.9초, 결손 26.8% 원본 RGB 보존, 플라잉 픽셀 0건)**. `flux-fill`은 P8 48GB 모델 배치 후 즉시 실행 가능 |
| **ComfyUI 네이티브 3D 재구성 (`bt comfy 3d`)** | ✅ | `D:\ComfyUI` 0.46.0 RTX 3070 8GB 실생성·연속 4모델 전환 통과(OOM 0): **MoGe-2**(2.7~4.8초, `.glb` + 깊이/법선), **TripoSplat 3DGS**(`--bg-removal auto`로 BiRefNet 빈 마스크 시 ZED 깊이 매트 자동 폴백; 262K `.ply` 17.83 MB + 360° 렌더), **Hunyuan3D 2.0 MV** 스키마 검증 + P8 48GB 설치 키트([setup/install_comfy_3d_models.ps1](setup/install_comfy_3d_models.ps1)) |
| ComfyUI SV3D | ⏳ | `sv3d_u/p` 모델 미설치(HF 라이선스 동의 필요) |
| Python 3.8~3.15 호환 | ✅ | Python 3.8 AST 통과 · ZED SDK 5.6.1 + `pyzed 5.6` Python 3.15.2(`C:\Users\MFC\venvs\zed-bt`) 실구동 검증 완료 |
| **ZED 2i 실제 촬영** | ✅ | **CUDA 13.0.88 + ZED SDK 5.6.1 + `pyzed 5.6` 실촬영 통과**(`S/N 37719865`, 4mm 렌즈 `HFOV 68.5°`, `NEURAL` 깊이 + `BODY_38` + `--stream-save` → 웹·4DGS·LaMa·UE5 MRQ 전 단계 통과; USB 3.0 케이블 교체 시 HD720/1080 가능) |

## 폴더 구조

```
bt/            파이프라인 (python -m bt ...)
  bundle.py geometry.py timeline.py matte.py mock_capture.py   ← 코어
  doctor.py                                                    ← PC 환경·GPU·ZED USB·ComfyUI·UE5·FFmpeg 진단
  capture_zed.py                                               ← ZED 2i (병렬 grab, 스트리밍 저장, 멀티 SVO, USB 2.0 폴백)
  comfy_client.py comfy_workflows.py comfy_stage.py            ← ComfyUI (auto/lama/sd15/flux-fill/sv3d/3d, far-shell·커버리지 마스크)
  export_web.py preview.py                                     ← 브라우저 뷰어용 데이터 + 로컬 미리보기 서버 (bt view)
  export_video.py                                              ← 불릿타임·AI 비교·MRQ PNG → MP4/WebM/GIF/WebP 출력
  gltf.py body_retarget.py export_unreal.py                    ← 언리얼 + 마네킹 리타게팅용
  export_gs.py                                                 ← 3DGS / 4DGS PLY + transforms.json 출력
viewer/        WebGL2 불릿타임 뷰어 (외부 라이브러리 없음)
unreal/        언리얼 에디터용 파이썬 스크립트 (import_bullet_time.py, render_bullet_time.py)
comfy/workflows/  ComfyUI API 형식 워크플로 JSON
tests/         pytest + node 테스트, 가짜 pyzed/ComfyUI/unreal
setup/         ThinkStation P8 원클릭 설치 키트 (CUDA·ZED SDK·pyzed·ComfyUI·UE 5.8 패치/빌드)
tools/         인수인계 도구(handoff.py), 언리얼 실제 검증 스크립트(ue_smoke.py)
```
