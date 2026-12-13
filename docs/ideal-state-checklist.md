# Siki — 가장 이상적인 상태(Ideal State) 정의, Gap 분석 및 엄격 검증 체크리스트

> 이 문서는 Siki v0.1이 도달해야 할 **가장 이상적인 상태**를 엄격한 수치·동작 기준으로 정의하고, 현재 상태와의 모든 차이점(Gap)을 빠짐없이 나열한 뒤, 아토믹하게 구현·검증한 결과를 실시간으로 기록하는 마스터 체크리스트입니다.

---

## 1. 가장 이상적인 상태 (Ideal State & Strict Acceptance Criteria)

### A. Android 온디바이스 상시 녹음 & AI VAD (배터리·데이터·신뢰성)
- **A1. 진짜 AI 목소리 감지(Silero VAD ONNX)**: 단순 볼륨 크기가 아닌 `silero_vad_v6.onnx` (ONNX Runtime Android)로 32ms 프레임마다 사람 목소리 확률(`0.0~1.0`)을 계산한다. 시끄러운 카페·결혼식장·바람 소리·음악에서는 녹음을 트리거하지 않으며, 실제 사람 발화만 정확히 잘라낸다. *(ONNX 초기화 실패 시에만 안전 폴백)*
- **A2. 5G 모바일 데이터 절감(압축 업로드)**: 녹음 세그먼트를 원본 1.92MB/분 WAV 대신 Android 내장 하드웨어 인코더(`MediaCodec` AAC/M4A, 24~32kbps)로 압축해 **분당 ~200KB 이하(약 8~10배 절감)**로 전송한다. *(인코더 실패 시 WAV 무손실 폴백)*
- **A3. 화면 꺼짐·절전·재부팅 무중단**: `ForegroundService(microphone)` + `PARTIAL_WAKE_LOCK` + 배터리 최적화 제외 상태 실시간 갱신(`ON_RESUME` 시 자동 반영)으로 화면이 꺼져도 끊기지 않는다.
- **A4. 전화/타 앱 마이크 충돌 완벽 대응**: 일반 통화·보이스톡·카메라·음성 메모가 마이크를 잡으면 진행 중 발화를 먼저 저장한 뒤 즉시 마이크를 양보하고, 종료 후 1.5초 뒤 자동으로 마이크를 재획득해 상시 녹음을 재개한다.
- **A5. 오프라인 무손실 WAL 큐**: 네트워크가 끊겨도 디스크에 원자적으로 기록한 뒤 연결 복구 시 중복 없이(`client_chunk_id`) 100% 재전송한다.

### B. Android UX, 프라이버시 & Tier 3 원탭 승인 알림
- **B1. 무결점 UI 상태 표시**: 상태 문구 중복(`누적 2건 · 누적 2건` 등) 0건, 실시간 AI 음성 확률 바(`0%~100%`) 및 감지 임계값 슬라이더(`0.20~0.85`), 서버 연결 상태(Tailscale / 집 Wi-Fi 원탭 전환 포함) 즉시 표시.
- **B2. 알림바 원탭 프라이버시 & 실행 승인**:
  - 상시 녹음 알림바: 원탭 **일시정지/재개** + **최근 5분 삭제(로컬 WAL + 서버 동시 삭제)**.
  - **Tier 3(`commit_action`) 실제 Android 푸시/로컬 알림**: 새로운 승인 대기 항목이 생기면 Android 상단 알림이 뜨고, 앱을 열지 않고도 알림에서 바로 **`✅ 승인` / `❌ 거절`** 원탭 처리(`BroadcastReceiver` → 서버 API 호출).
- **B3. 앱 내 1주일 집중 튜닝 & 요약/일정/할 일 확인**: 최근 전사 카드에서 요약·일정·할 일 확인 + 틀린 단어 즉시 교정 학습 + 학습된 메모리로 재전사 + 학습된 음성 메모리 칩 확인.

### C. Self-Hostable Python 서버 & 범용 오디오 파이프라인
- **C1. 녹음 무손실 불변식**: 업로드(`/v1/chunks/upload`)는 어떤 형식(`.m4a`, `.opus`, `.ogg`, `.wav`)이든 즉시 디스크 원자 저장 + SQLite 커밋 후 `202 Accepted` 반환. STT/LLM 장애나 서버 재시작 시에도 절대 유실되지 않고 자동 재개.
- **C2. 범용 오디오 디코딩**: `faster-whisper`와 `SpeakerVerifier` 모두 WAV뿐 아니라 **M4A/AAC/Opus/OGG/MP3**를 `PyAV(av)`로 16kHz mono float32로 통일 디코딩한다.
- **C3. 원본 7일 자동 만료 & 즉시 삭제**: 7일 경과 원본 오디오는 디스크에서 자동 삭제하되 전사·요약·교정 정답지는 영구 보존; `/v1/forget`은 최근 N분 파일·DB를 완전 삭제.

### D. 한국어 특화 STT, 할루시네이션 차단 & 정밀 본인 음성 인식
- **D1. 한국어 전사 정제 & 할루시네이션 차단**:
  - 깨진 유니코드 문자(`\ufffd`, ``) 완전 제거.
  - Whisper 특유의 배경음 할루시네이션(`시청해주셔서 감사합니다`, `구독과 좋아요`, `MBC 뉴스`, `헤헤헤` 같은 1~3글자 의미 없는 잡음, `no_speech_prob > 0.65` 또는 `compression_ratio > 2.4` 반복 가사/노래 구간)을 자동 차단해 `background`로 격리한다.
- **D2. 정밀 본인 음성 인식 (`isSelf`)**:
  - 실제 측정된 본인 발화(`0.059~0.211`)와 배경 노래(`0.275~0.436`)·잡음(`0.391`)을 명확히 분리한다.
  - 기본 임계값 정밀화(`0.25` 기준 + `>=0.5s` 가드 + `margin` 이중 판정) 및 **세그먼트별 `no_speech_prob`·반복 노래 감지로 배경 음악 오판 0건**을 달성한다.
  - 기존 실제 녹음 6건(본인 혼잣말 1건 + 결혼식장 노래 1건 + 소음 4건) 재채점 시 **본인 혼잣말=100% `monologue/self`, 배경 노래·소음=100% `background`** 통과.

### E. 적응형 음성 메모리, 1주일 집중 튜닝 & 벤치마크
- **E1. 자동 차이 학습 & 자동 STT 주입**: 전사 교정 시 혼동 쌍(`중국어/중국반 → 중급반`) 자동 추출 → 다음 전사·재전사 시 자동 주입.
- **E2. 점진적 본인 보이스프린트 학습**: "내 목소리 맞음" 확인 시 누적 가중 평균으로 보이스프린트 정교화.
- **E3. 자동 벤치마크 채점기**: 실제 교정 정답지로 `메모리 없음` vs `메모리 적용` CER/RTF를 수치로 증명.

### F. 3단계 위험도 Handoff & MCP 외부 에이전트 연동
- **F1. 3단계 안전 불변식**: Tier 1(`record`) 자동 저장, Tier 2(`proactive_prep`) `execution_allowed=false` 자동 전달, Tier 3(`commit_action`) 승인 전 MCP 노출·실행 완전 차단 → 원탭 승인 후 1회 원자적 Claim.
- **F2. 실제 Streamable HTTP & stdio MCP 검증**: 로컬 서버(`http://127.0.0.1:8765/mcp`)에 실제 MCP 클라이언트로 접속해 `tools/list` 및 도구 호출이 정상 동작함을 실측 검증한다.
- **F3. 에이전트별 연결 가이드**: Claude Duet · Grok Bot · 피클 데스크탑 · Dot용 복붙 가능한 MCP 설정 가이드(`docs/mcp-setup.md`) 제공.

---

## 2. 현재 상태 정밀 감사 & 차이점 (Gap Analysis)

| ID | 영역 | 현재 상태 (실측 증거) | 이상적 상태와의 차이 (Gap) |
| :--- | :--- | :--- | :--- |
| **G1** | Android VAD | `EnergyVadDetector` (단순 RMS 볼륨 `0.018`). 실제 5G 로그에서 60초 빈 소음 3건을 계속 업로드함 | **`silero_vad_v6.onnx` (ONNX Runtime Android) 진짜 AI VAD로 교체 필요** |
| **G2** | Android 업로드 용량 | 무압축 16kHz WAV 업로드 (~1.92 MB/분) | **Android `MediaCodec` AAC/M4A 압축(~200KB/분, ~9배 절감) + 서버 `PyAV` 범용 디코딩 필요** |
| **G3** | 서버 배경음·노래 오분류 | 결혼식장 노래(`dist=0.275~0.436`)와 잡음(`헤헤헤`, `dist=0.391`)이 `threshold=0.45` 통과해 `monologue/self`로 오분류 | **깨진 문자(`\ufffd`) 제거, Whisper 할루시네이션/`no_speech_prob`/반복 가사 필터, 본인 매칭 임계값 정밀화(`0.25`) 필요** |
| **G4** | 서버 `SpeakerVerifier` | `.wav` 파일만 디코딩(`load_wav_mono` via `wave`). 압축 파일(`.m4a`/`.ogg`)이면 화자 검증 스킵됨 | **`PyAV(av)` 기반 범용 16kHz 디코더로 업그레이드해 `.m4a`/`.opus`/`.wav` 모두 본인 인식 동작 필요** |
| **G5** | Android UI 결함 | ① `상태: 전송 완료 ... · 누적 2건 · 누적 2건` 중복 표시 ② 배터리 최적화 허용 후 앱 복귀해도 버튼이 안 사라짐 ③ 서버 URL Tailscale/Wi-Fi 전환 불편 | **중복 문구 제거, `ON_RESUME` 라이프사이클 자동 갱신, Wi-Fi/Tailscale 원탭 전환, AI 음성 확률 바 및 1주일 메모리·일정/할 일 카드 추가 필요** |
| **G6** | Android Tier 3 알림 | 앱 내부 카드에서만 승인 가능 (알림바 원탭 승인 액션 없음) | **주기적 승인 대기 확인 + Android 알림바 원탭 `✅ 승인` / `❌ 거절` `BroadcastReceiver` 구현 필요** |
| **G7** | MCP HTTP 실동작 검증 | 단위 테스트(`mcp.call_tool`)만 실행, 실제 HTTP `/mcp` 엔드포인트 프로토콜 호출 및 에이전트 연결 문서 미검증 | **실제 MCP Streamable HTTP 클라이언트 실동작 테스트 + `docs/mcp-setup.md` 작성 필요** |
| **G8** | 서버 자동 시작 & APK 배포 | 현재 v0.1.1 배포됨 (`Siki-v0.1.1.apk`) | **모든 Gap 해소 후 테스트 전수 통과 → `launchd` 서버 리로드 → 기존 실녹음 6건 재검증 → `Siki-v0.2.0.apk` 구글 드라이브 업데이트 필요** |

---

## 3. 아토믹 구현 및 검증 체크리스트 (실시간 업데이트)

### Batch 1 — 서버 오디오 범용 디코딩 · 할루시네이션 차단 · 화자 임계값 정밀화 · MCP HTTP 검증
- [x] **B1-1**: `SpeakerVerifier` & `FasterWhisperTranscriber`에 `PyAV(av)` 범용 16kHz mono 디코더 적용 (`.wav`, `.m4a`, `.opus`, `.ogg`, `.mp3` 모두 지원) — `test_speaker_verifier_decodes_compressed_m4a_via_pyav` 통과
- [x] **B1-2**: 한국어 텍스트 정제기 (`\ufffd` 제거, `no_speech_prob`·`compression_ratio` 필터, 한국어 Whisper 할루시네이션 패턴 차단, 2글자 미만 의미 없는 감탄/잡음 격리) 구현 — `test_korean_sanitizer_and_hallucination_filter` 통과
- [x] **B1-3**: 본인 화자 매칭 임계값 정밀화(`SIKI_SPEAKER_MATCH_THRESHOLD=0.25`) + 실제 녹음 9건 재채점으로 **본인 실발화 2건=100% `monologue/self`, 결혼식장 노래 1건·깨진 잡음 1건·빈 소음 5건=100% `background/non-self` 분리** 실측 확인
- [x] **B1-4**: 실제 MCP Streamable HTTP(`/mcp`) 통합 테스트 통과(`POST /mcp` 리다이렉트·421 호스트 차단 버그 모두 수정) + `docs/mcp-setup.md` 작성 완료
- [x] **B1-5**: 서버 `ruff` 0 오류 + `pytest` 13/13 통과 + `launchd` 리로드 및 실제 Tailscale `POST http://<tailscale-ip>:8765/mcp` 200 OK 실측 완료

### Batch 2 — Android AI Silero VAD ONNX + M4A 압축 인코더 + Tier 3 알림 원탭 승인
- [x] **B2-1**: `silero_vad_v6.onnx` (1.19MB, MIT) 앱 `assets/` 탑재 + `com.microsoft.onnxruntime:onnxruntime-android:1.20.0` 연동 + `SileroOnnxVadDetector` 구현 (`floatBuffer` 직접 읽기로 경고·GC·캐스팅 크래시 0건, Python `onnxruntime` 단일 프레임 텐서 shape `((1,), (1,1,128), (1,1,128))` 일치 확인 + 실패 시 Energy VAD 자동 폴백)
- [x] **B2-2**: Android 내장 `MediaCodec` 기반 `AudioCompressor` (16kHz PCM → M4A/AAC 32kbps, ~8~10배 데이터 절감 + WAV 폴백) + `WalChunkQueue`/`SikiApiClient` 다중 포맷(`.m4a`/`.wav`) 지원
- [x] **B2-3**: `HandoffApprovalReceiver` (`BroadcastReceiver`) + `ApprovalPollingWorker` — Tier 3 승인 대기 건 발생 시 Android 상단 알림에서 바로 **`✅ 승인` / `❌ 거절`** 원탭 처리

### Batch 3 — Android UI/UX 무결점 마감 (결함 제거 · 1주일 메모리 · 일정/할 일)
- [x] **B3-1**: `누적 N건 · 누적 N건` 중복 텍스트 수정 + 실시간 AI 음성 확률(`0%~100%`) 미터 + Silero VAD 임계값 슬라이더(`20%~85%`, 기존 v0.1.1 임계값 자동 마이그레이션 포함)
- [x] **B3-2**: `LifecycleEventObserver(ON_RESUME)`로 배터리 최적화 허용 상태 자동 갱신 + Tailscale / 집 Wi-Fi 원탭 전환 버튼
- [x] **B3-3**: 앱 내 **학습된 음성 메모리 현황 칩 + 최근 전사(요약·일정·할 일·교정 학습·메모리 재전사 버튼 포함)** 완성

### Batch 4 — 최종 전수 감사, 실제 배포 및 체크리스트 완료 보고
- [x] **B4-1**: Android 단위 테스트 (`SpeechSegmenterTest` 3개 테스트) 통과 & 경고 0개 · 용량 최적화(`81MB → 41MB`, `arm64-v8a`+`armeabi-v7a`) `Siki-v0.2.0.apk` 빌드 성공
- [x] **B4-2**: Python 서버 전체 `ruff` 0 오류 + `pytest` 13/13 통과 + `launchd(com.siki.server)` 리로드 + 실제 녹음 9건 재분류 100% 정확도 검증 + 실제 Tailscale `POST http://<tailscale-ip>:8765/mcp` 200 OK 확인
- [x] **B4-3**: `Siki-v0.2.0.apk` 구글 드라이브(`내 드라이브/Siki/Siki-v0.2.0.apk`) 업로드 및 SHA-256(`2fb1a5e7...db54`) 일치 검증
- [x] **B4-4**: 모든 체크리스트 항목 직접 재확인 및 2차 검수 발견 사항(`floatBuffer` 전환·x86 ABI 제거)까지 수정 완료

---

## 4. 미검증 항목 (NOT RUN — 실기기 설치 후 확인 대상)
- 실기기(Z Fold / S23 Ultra) 설치 후 실제 야외·차량 환경에서의 `SileroOnnxVadDetector` 실시간 확률 반응 및 `MediaCodec` M4A 인코딩 실측 용량 (앱 설치 후 1분간 상시 녹음 시 알림/화면에 `저장 (X.X초 · XXKB .m4a)`로 즉시 확인 가능)
- 실기기에서 실제 전화 수신 시 마이크 양보 → 통화 종료 후 1.5초 뒤 자동 재개 동작 확인
- 실기기에서 실제 Tier 3 상단 알림 **`✅ 승인` / `❌ 거절`** 원탭 터치 확인
