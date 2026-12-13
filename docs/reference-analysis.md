# Siki — 오픈소스 레퍼런스 아키텍처 분석

Siki(Apache 2.0)의 기반 설계를 탄탄하게 다지기 위해, 상시 녹음·음성 메모리·온디바이스 오디오 분야의 대표 오픈소스 3종을 직접 분석하여 **가져올 설계(Adopt)**와 **피할 함정(Avoid)**을 정리한 문서입니다.

---

## 1. 분석 대상 요약 (모두 Apache 2.0 호환 허용 라이선스)

| 프로젝트 | 라이선스 | 핵심 강점 | Siki에서의 활용 방식 |
| :--- | :--- | :--- | :--- |
| **[BasedHardware/omi](https://github.com/BasedHardware/omi)** | MIT | 가장 성숙한 상시 녹음 제품 경험(UX), 오프라인 무손실 WAL 큐, 화자 매칭 수학/정책, 풍부한 공식 MCP 도구 | **제품 UX·화자 매칭·MCP 스키마·Android 권한 패턴 참조** (Firebase/Flutter 강결합은 채택하지 않음) |
| **[SimpleOpenSoftware/chronicle](https://github.com/SimpleOpenSoftware/chronicle)** | MIT | Self-hosted Python/Docker 파이프라인, **녹음 보존 vs 대화 생성 상태머신 분리**, Tailscale 자동 HTTPS(Caddy), 독립 화자 인식 서비스 | **Self-hostable 서버 아키텍처·상태머신·Tailscale 배포 패턴 참조** |
| **[k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)** | Apache 2.0 | Android Kotlin용 **Silero VAD**, **화자 임베딩(Speaker ID)**, **Wear OS** 공식 예제 및 경량 온디바이스 런타임 | **Android 앱의 온디바이스 VAD·화자 특징 추출 핵심 라이브러리로 직접 채택** |

---

## 2. 프로젝트별 핵심 배울 점 (Why They Work)

### 2.1 Omi (`BasedHardware/omi`) — 왜 유명한가?
1. **신뢰 최우선 원칙 ("Trust over cleverness") & 오프라인 WAL 큐**
   - 상시 녹음 앱에서 가장 치명적인 버그는 "조용히 녹음이 유실되는 것"입니다.
   - Omi는 앱 내부에 `wals/`(Write-Ahead Log) 계층을 두어 네트워크가 끊겨도 기기에 안전하게 세그먼트를 저장하고 복구·재전송합니다.
2. **자연스러운 '내 목소리 등록' UX (`PRODUCT.md`)**
   - 딱딱한 테스트 문장을 읽게 하는 대신, **"이번 주에 있었던 일을 편하게 30초간 말해 주세요"**처럼 자연스럽게 말하게 하면서 실시간 전사를 보여주고, 그 녹음 자체가 첫 번째 대화 카드이자 본인 음성 프로필(Voiceprint)이 됩니다.
   - 실제 구어체 톤이 등록되므로 일상 대화에서의 본인 인식률이 훨씬 높습니다.
3. **실전 화자 매칭 정책 (`speaker_embedding.py`, `speaker_match.py`)**
   - **최소 길이 가드**: `0.5초` 미만 짧은 오디오는 화자 임베딩 모델에서 크래시/오판이 나므로 제외합니다.
   - **Threshold + Margin 이중 기준**: 단순히 "유사도가 기준치 이상"만 보는 게 아니라, **1등 후보와 2등 후보의 거리 차이(`margin`)**까지 확인해 애매한 목소리를 본인으로 오판하지 않도록 막습니다.
   - 단순 `True/False`가 아니라 `best_distance`, `runner_up_distance`를 함께 기록해 추후 임계값 튜닝이 가능합니다.
4. **배경 소음·TV/유튜브 필터링 (`kind`)**
   - 상시 녹음은 TV 소리나 옆 테이블 대화를 자주 잡아냅니다. 대화 카드에 `conversation` / `monologue` / `media` / `background` 구분을 두어 내 대화가 아닌 배경 소리를 노이즈로 걸러냅니다.
5. **표준화된 MCP 도구 설계 (`backend/utils/mcp_server/registry.py`)**
   - `get_conversations`, `search_transcripts`, `get_memories`, `search_memories`, `get_action_items`, `get_daily_summaries`, `get_people` 등 외부 에이전트가 바로 쓰기 좋은 도구 세트와 **`summary_only` 옵션**(에이전트 컨텍스트 절약), **도구별 읽기/쓰기 스코프**를 체계적으로 분리합니다.
6. **Android 14+ 백그라운드 녹음 권한 패턴 (`AndroidManifest.xml`)**
   - `FOREGROUND_SERVICE_MICROPHONE`, `FOREGROUND_SERVICE_DATA_SYNC`, `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`, `POST_NOTIFICATIONS` 및 추후 BLE용 `FOREGROUND_SERVICE_CONNECTED_DEVICE` 구성이 실전 검증되어 있습니다.

### 2.2 Chronicle (`SimpleOpenSoftware/chronicle`) — Self-hosted 모범 사례
1. **핵심 불변식: "녹음 저장은 절대 전사(STT)나 대화 생성을 기다리지 않는다"** (`conversation-creation-state-machine.md`)
   - 오디오 수신·저장과 AI 전사/요약 파이프라인을 **서로 독립된 상태 머신**으로 분리합니다.
   - STT 서버가 잠시 죽거나 API 한도에 걸려도 **원본 녹음 청크는 절대 유실되지 않고 안전하게 저장된 뒤 재처리**됩니다.
2. **유효 발화 게이트 (Meaningful-Speech Gate)**
   - 녹음은 보존하되, 실제 의미 있는 발화가 감지된 구간만 사용자 화면에 보이는 '대화(Conversation)'로 승격합니다. 빈 소음·기침 소리 등으로 타임라인이 도배되는 현상을 막습니다.
3. **Self-hostable 원격 접속 (Caddy + Tailscale)**
   - 외부 이동 중(LTE/5G) Android 폰이 집/사무실의 로컬 서버로 안전하게 HTTPS 업로드할 수 있도록 **Tailscale(`*.ts.net`) 자동 인증서(Caddy)** 조합을 표준으로 제공합니다.
4. **모듈형 화자 인식 서비스 (`extras/speaker-recognition`)**
   - CPU/GPU 프로파일 분리 Docker 구성 및 화자 등록·검증·벤치마크 구조를 잘 갖추고 있습니다.

### 2.3 Sherpa-ONNX (`k2-fsa/sherpa-onnx`) — Android Kotlin 실전 부품
1. **검증된 Android Kotlin 코드 그대로 활용 가능**
   - `AudioRecord` (16kHz, Mono, PCM 16-bit, 512 samples frame) → `Silero VAD (silero_vad.onnx)` 실시간 음성 구간 검출이 약 170줄의 간결한 Kotlin 코드로 검증되어 있습니다.
2. **온디바이스 화자 임베딩 & 추후 Wear OS 확장 경로**
   - `SherpaOnnxSpeakerIdentification` 및 `SherpaOnnxSimulateStreamingAsrWearOs` 예제가 있어, Siki의 1차 Android 앱뿐 아니라 추후 v0.3 Wear OS 확장까지 같은 엔진 계통으로 이어갈 수 있습니다.

---

## 3. Siki가 취합해 적용할 최종 기반 설계

| 계층 | 채택할 패턴 | 출처 |
| :--- | :--- | :--- |
| **Android 녹음·VAD** | `AudioRecord`(16kHz) + `sherpa-onnx` Silero VAD + `FOREGROUND_SERVICE_MICROPHONE` + 로컬 오프라인 큐(WAL 방식) | Sherpa-ONNX + Omi |
| **내 목소리 등록 UX** | 30초 자연스러운 자유 발화 온보딩 (실시간 상태 표시 + 첫 음성 프로필 등록) | Omi |
| **서버 수신·저장** | **저장 파이프라인(즉시 디스크/SQLite 커밋)과 전사/분석 워커의 완전 분리** + 7일 자동 만료 정리 잡 | Chronicle |
| **한국어 전사(초기 기본)** | 로컬 기본 `faster-whisper (large-v3-turbo)` + 클라우드 플러그인(`ReturnZero VITO` / `Naver Clova Speech` 등) → 실사용 녹음 확보 후 `benchmarks/` 튜닝 | Siki 전략 |
| **화자 인식 (`isSelf`)** | `>= 0.5s` 오디오 가드 + 코사인 거리 `threshold + margin` 이중 판정 + 거리 로그 저장(튜닝용) | Omi + Chronicle |
| **MCP 서버 + 3단계 인계** | Omi 스타일의 깔끔한 조회/검색 도구(`summary_only` 포함) + **Siki 고유 3단계 Handoff(`record` / `proactive_prep` / `commit_action` 원탭 승인)** | Omi + Siki 고유 설계 |
| **원격 Self-hosting** | 단일 `docker compose` + LAN / Tailscale(`*.ts.net`) HTTPS 지원 | Chronicle |
