# Siki — 기억 궁전 (Memory Palace) & Episode Assembler 아키텍처

> 상시 녹음의 조각난 VAD 발화(`AudioChunk` / `Transcript`)를 **주제 단위 대화(`ConversationEpisode`)**로 조립하고, 시간이 지나도 잊히지 않는 **주제별 살아있는 기억 방(`MemoryRoom` / `MemoryFact`)**으로 축적하는 Siki의 3계층 메모리 아키텍처 문서입니다.

---

## 1. 3계층 파이프라인 (Raw → Episode → Memory Palace)

1. **1층 — 원재료 (`AudioChunk` → `Transcript`)**:
   - 클라이언트는 녹음 무손실을 위해 기존처럼 VAD 조각(1.5초~60초)을 업로드합니다.
   - 서버는 즉시 디스크·SQLite에 원자 저장하고 STT + 본인 음성(`isSelf`) 판별만 수행합니다.
2. **2층 — 대화 조립기 (`EpisodeAssembler` / `ConversationEpisode`)**:
   - 의미 있는 발화는 `OPEN` 상태의 활성 Episode에 누적됩니다.
   - 침묵 윈도우(`SIKI_EPISODE_SILENCE_SECONDS`, 기본 `75초`)가 지나거나 최대 길이(`SIKI_EPISODE_MAX_DURATION_SECONDS`, 기본 `900초`)에 도달하면 대화를 마감합니다.
   - 마감 시 **`DecisionGate.assess_continuity()`**가 직전 대화(`SIKI_EPISODE_CONTINUITY_WINDOW_MINUTES`, 기본 `60분` 이내)와 비교해 3가지 중 하나를 결정합니다:
     - **`CONTINUE`**: 잠깐 쉬었다 이어진 같은 주제 → 직전 Episode에 병합 후 요약·사실·브리핑 최신화.
     - **`SPLIT`**: 쉬지 않고 대화 중간에 주제가 전환된 경우 → 경계 인덱스에서 두 개의 독립 Episode로 분할.
     - **`NEW`**: 새 주제 Episode로 확정.
   - 완성된 Episode 전체 원문으로 분석(`AnalysisEngine`)을 **단 1회** 실행합니다.
3. **3층 — 기억 궁전 (`MemoryRoom` & `MemoryFact`)**:
   - **`DecisionGate.route_topic()`**가 확정된 Episode를 기존 주제 방(`MemoryRoom`)에 연결하거나 새 방을 생성합니다.
   - 대화에서 추출된 사실(`fact`), 결정(`decision`), 취향/제약(`preference`), 미결 질문(`open_question`)을 `MemoryFact`로 저장합니다.
   - 같은 방에서 동일한 의미 슬롯(`fact_key`, 예: `여행지`, `예산`, `일정`)의 새 결정이 들어오면 이전 사실은 자동으로 `superseded` 상태로 이력화되어 **항상 최신 상태**를 유지합니다.
   - Claude Duet 등 외부 에이전트가 `report_prep_result`로 조사 결과를 보고하면 해당 방의 `prep_result` 사실로 자동 기록됩니다(양방향 순환).

---

## 2. Claude Duet Context Pack (맥락 있는 위임)

Episode에서 생성된 Tier 2(`proactive_prep`) / Tier 3(`commit_action`) Handoff에는 `structured_payload.memory_context`가 자동 첨부됩니다.
- `room_title` / `room_domain`: 기억 궁전 주제 방 이름
- `continuity_action`: `continue`일 경우 *"직전 대화 이어짐 · 조건 업데이트"* 안내
- `episode_summary`: 완성된 이번 대화 전체 결론
- `active_facts`: 기존 기억 궁전에 누적된 확정 사실·취향·제약조건
- `prior_prep_results`: 이전 Duet 조사 결과 요약 (중복 조사 방지)

---

## 3. Jev (System One) & 실시간 Fast Lane (`DecisionGate`)

`server/src/siki/decision/`은 **System 1 (Fast Lane — 즉각 반응)**과 **System 2 (Deep Lane — 기억 궁전 정리)**를 연결하는 플러그인 판정 계층입니다.
- **`JevDecisionGate`** (`server/src/siki/decision/jev_gate.py`): TypeSafe AI `POST /v1/systemone` (`noul` / `choice`)을 호출해 발화 즉석 궁금증·긴급 실행·연속성·방 라우팅을 수백 ms 내 병렬 판정합니다. 키가 없거나 API 오류가 발생하면 `DefaultDecisionGate`로 자동 폴백합니다.
- **`FastLaneService`** (`server/src/siki/decision/fast_lane.py`):
  - *"메구미가 한국어로 뭐지?"*, *"거기 브레이크 타임 몇 시지?"* 같은 즉석 궁금증은 침묵 75초를 기다리지 않고 현재 열려 있는 Episode의 직전 3~4문장 맥락을 붙여 **즉시 Claude Duet(`⚡ Fast Lane`)**으로 전달합니다.
  - 같은 문장 반복에 대한 쿨다운(`SIKI_FAST_LANE_COOLDOWN_SECONDS`)과 Episode 마감 시 중복 발사 방지(dedup)를 내장합니다.
  - 긴급 실세계 실행 명령(*"지금 바로 예약해줘"*)은 Episode 버퍼링 중에도 즉시 `PENDING` Tier 3 승인 요청을 생성합니다(승인 전 Duet 자동 실행 금지 불변식 유지).
- **활성화 방법 (`.env`)**:
  ```bash
  SIKI_JEV_API_KEY=<your-typesafe-jev-key>
  SIKI_DECISION_BACKEND=auto      # auto(키 있으면 Jev 자동 활성) | jev | default
  SIKI_FAST_LANE_ENABLED=true
  ```
- **한국어 실시간 평가 하네스**: `benchmarks/jev_curiosity_eval.py` 및 `POST /v1/decision/evaluate` 엔드포인트로 실제 한국어 구어체 문장의 판정 정확도·지연시간을 즉시 확인할 수 있습니다.

---

## 4. 주요 MCP 도구, Mac 앱 및 REST API

- **macOS 네이티브 앱 (`Siki.app`)**: 메뉴바 `기억 궁전 열기` 또는 메인 창의 `기억 궁전` 탭에서 주제 방(`Rooms`), 대화 묶음(`Episodes`), 원문 교정·음성 메모리(`Transcripts`)를 웹 콘솔 없이 바로 조회·검색·편집할 수 있습니다.
- **MCP 도구**: `list_memory_rooms`, `get_memory_room`, `search_memory_palace`, `list_episodes` (+ `report_prep_result` 자동 기억 궁전 기록)
- **REST API**:
  - `GET /v1/episodes`, `GET /v1/episodes/{id}`, `POST /v1/episodes/flush`, `POST /v1/episodes/{src}/merge/{dst}`
  - `GET /v1/memory/palace/rooms`, `GET /v1/memory/palace/rooms/{id}`, `PATCH /v1/memory/palace/rooms/{id}`, `POST /v1/memory/palace/rooms/{src}/merge/{dst}`
  - `GET /v1/memory/palace/search`, `DELETE /v1/memory/palace/facts/{id}`
- **프라이버시 불변식**: `/v1/forget` 호출 시 최근 N분 청크·전사뿐만 아니라 해당 전사로만 구성된 Episode와 `MemoryFact`도 함께 정리됩니다.
