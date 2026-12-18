@AGENTS.md

## Claude 전용 메모

- 이 저장소는 다른 AI와 번갈아 작업합니다. 세션을 시작하면 먼저 `python tools/handoff.py check`를 실행하고,
  HANDOFF.md 세션 로그의 맨 위 항목을 읽습니다.
- `main`이 아닌 브랜치가 넘어왔다면 AGENTS.md 7절(리뷰어 역할) 절차대로 검토합니다:
  HANDOFF에 적힌 내용과 실제 diff를 대조 → 테스트 → 규약 확인 → `--no-ff` 머지 → HANDOFF에 리뷰 항목 추가.
- 채팅형 AI가 보낸 패치는 `git apply --check`로 먼저 확인한 뒤 브랜치에 적용합니다.
