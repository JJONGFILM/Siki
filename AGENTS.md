# Siki — AGENTS.md

이 문서는 오픈소스 프로젝트 **Siki**의 제품 비전, 확정된 아키텍처, 설계 원칙 및 에이전트·기여자 작업 기준을 정의합니다. 이 저장소에서 작업하는 모든 사람과 AI 에이전트는 아래 방향성과 확정 결정을 기준으로 설계·구현합니다.

---

## 1. 제품 개요 (What is Siki?)

**Siki**는 스마트폰, 스마트워치, 스마트 안경 등 사용자가 상시 착용·휴대하는 기기를 통해 일상의 대화와 혼잣말을 **상시 녹음(Ambient Audio Capture)**하고, 이를 **로컬 또는 개인 클라우드 서버(Self-Hostable)**로 전송한 뒤 **사용자가 지정한 AI 에이전트**로 분석·가공하여 다음을 자동화하는 **오픈소스(Apache 2.0) 음성 인텔리전스 및 에이전트 허브**입니다.

1. **자동 정리 및 선제적 준비**: 대화·혼잣말에서 요약, 일정, 할 일(Task), 메모, 가벼운 아이디어를 추출해 자동으로 기록하거나 실행 직전 상태로 준비합니다.
2. **한국어 특화 전사 & 본인 목소리 인식**: 한국어 구어체, 혼잣말, 한영 혼용(코드스위칭), 일상 소음 환경에서 높은 정확도를 확보하고, **내 목소리와 타인의 목소리를 처음부터 구분**합니다.
3. **MCP 기반 외부 에이전트 인계(Handoff)**: 분석·가공된 구조화 컨텍스트와 작업 요청을 **Grok Bot**, **Claude Duet**, **피클(Pickle Desktop)**, **Dot** 등 MCP를 지원하는 외부 AI 에이전트가 즉시 활용하고 선제적으로 제안·실행할 수 있게 연결합니다.

---

## 2. 확정된 핵심 아키텍처 결정 (Confirmed Decisions)

| 항목 | 확정 내용 | 비고 |
| :--- | :--- | :--- |
| **프로젝트 성격 / 라이선스** | **오픈소스 / Apache 2.0** | Self-hostable, 벤더 종속 없음, 플러그인 확장 지향 |
| **배포 / 실행 구조** | **Self-Hostable 단일 서버 (`docker compose`)** | 사용자의 로컬 머신(Mac/Linux 홈서버) 또는 개인 클라우드 VPS에 동일하게 배포, 앱이 서버 주소로 연결 |
| **1차 클라이언트 스택** | **Android 네이티브 (Kotlin + Jetpack Compose)** | 상시 녹음·BLE·Wear OS 안정성 최우선. 서버 API 표준화로 추후 iOS(SwiftUI) 확장 |
| **서버 / 에이전트 런타임** | **Python (FastAPI + Docker)** | 오디오 파이프라인, 한국어 STT 벤치마크, 분석 에이전트, 내장 MCP 서버를 단일 생태계로 통합 |
| **기본 상시 녹음 방식** | **온디바이스 VAD 세그먼트 캡처** | 사람 목소리가 감지될 때만 Opus 압축 세그먼트로 로컬 큐 저장 → 자동 전송 (실사용 테스트 후 감도·모드 조정) |
| **원본 음성 보관 정책** | **기본 7일 보관 후 자동 삭제** | 사용자 설정으로 기간 변경 가능 (전사 텍스트·요약은 영구 보관) |
| **한국어 STT 선정 방식** | **벤치마크 하네스 테스트 후 결정** | 실제 한국어 샘플(구어체·혼잣말·한영 혼용·소음)로 로컬 모델과 클라우드 API 비교 평가 |
| **화자 구분 (1차 필수)** | **내 목소리 등록(약 30초) + 본인 자동 인식** | Phase 1부터 다화자 분리 + 본인 음성 매칭(`isSelf`) 필수 포함 |
| **분석 에이전트 연결** | **3가지 모드 모두 지원 (+ 선택 CLI 플러그인)** | ① 무료 로컬 AI(Ollama 등) ② API 키 ③ 패스스루(구독 중인 외부 에이전트가 MCP로 직접 읽어 분석) |
| **외부 에이전트 인계 1순위** | **Siki 내장 MCP 서버** | Grok Bot · Claude Duet · 피클(데스크탑) · Dot 공통 표준 연결. 웹훅/캘린더/모바일 공유는 보조 어댑터 |
| **실행·승인 정책** | **위험도 3단계 (자동 기록 / 선제적 준비 자동 전달 / 실세계 실행 원탭 승인)** | 가벼운 언급은 선제적 조사·제안용으로 자동 전달, 예약·결제·발송은 Android 알림 원탭 승인 필수 |

---

## 3. 핵심 사용자 흐름 (End-to-End Pipeline)

```text
[1. Ambient Capture]      Android (추후 Wear OS / 스마트 안경 / iOS)
                          └─ 온디바이스 VAD 세그먼트 녹음 + Opus 압축 + 오프라인 큐 + 일시정지/즉시 삭제
        │
        ▼ (LAN / Tailscale / HTTPS)
[2. Self-Hostable Server] Docker 단일 서버 (로컬 머신 또는 개인 클라우드 VPS)
        │
        ▼
[3. Korean STT & Voice]   한국어 특화 전사 + 다화자 분리 + 등록된 내 목소리 본인 인식(isSelf)
        │
        ▼
[4. Analysis Layer]       사용자 선택: 로컬 AI / API 키 / 공식 CLI 플러그인 / 패스스루(외부 에이전트 위임)
                          └─ 요약 · 일정 · 할 일 · 위험도 3단계(record / proactive_prep / commit_action) 분류
        │
        ▼
[5. Action & MCP Handoff] ├─ Tier 1 (자동 기록): 앱 내 요약·일정·할 일·기억 자동 저장
                          ├─ Tier 2 (선제적 준비 자동 전달): MCP로 조사/초안 전용 전달 → Duet·Dot·Grok Bot이 먼저 제안
                          └─ Tier 3 (실세계 실행): Android 알림 원탭 승인 후 MCP로 실행 권한 전달 → 피클·Duet·Grok Bot
```

---

## 4. 시스템 계층별 상세 요구사항

### 4.1 수집 계층 (Capture Layer — Android 1차)
- **온보딩 내 목소리 등록**: 최초 설정 시 약 30초간 한국어 문장을 읽어 본인 음성 특징(Voiceprint)을 로컬/서버에 등록합니다.
- **저전력·상시 녹음 (`Foreground Service`)**:
  - 온디바이스 VAD로 사람 목소리가 감지된 구간만 Opus 압축 세그먼트로 저장합니다.
  - 네트워크가 끊겨도 녹음이 유실되지 않는 로컬 오프라인 큐(Offline-first Buffering)와 자동 재전송을 보장합니다.
  - 상단 알림바에서 녹음 상태를 명확히 표시하고, **원탭 일시정지** 및 **최근 N분 즉시 삭제(Forget)** 버튼을 제공합니다.
- **확장성**: 추후 Wear OS 스마트워치, BLE 스마트 안경, iOS(SwiftUI) 클라이언트가 동일한 업로드/동기화 API 규격을 사용하도록 설계합니다.

### 4.2 전송 및 Self-Hostable 실행 모드
- 단일 `docker compose up`으로 개인 Mac/Linux 홈서버(로컬 모드)와 개인 클라우드 VPS(클라우드 모드) 모두에서 동일하게 동작합니다.
- 원본 음성 파일은 **기본 7일 보관 후 자동 만료 삭제**(사용자 설정으로 변경 가능)하며, 전사본·요약·구조화 데이터만 영구 보관합니다.
- 특정 OS/하드웨어에 종속되지 않도록 크로스플랫폼 런타임(CPU/CUDA/ONNX 등)을 기본 지원하고, Apple Silicon(MLX) 등 하드웨어 가속은 선택적 플러그인 백엔드로 연결합니다.

### 4.3 한국어 특화 전사 & 본인 음성 인식 계층
- **핵심 품질 목표**:
  - 한국어 구어체, 축약어, 사투리, 작은 목소리·혼잣말 인식.
  - 한국어 문장 내 영어/IT/고유명사 혼용(코드스위칭) 정확도 확보.
  - 다화자 분리(Speaker Diarization) + 등록된 내 목소리 대조(`isSelf: true/false`)로 본인 발화와 타인 발화 구분.
  - **적응형 음성 메모리 & 첫 1주일 집중 튜닝 (Adaptive Speech Memory & Week-1 Calibration)**:
    - 정적 단어장 설정 대신, 사용자가 전사문에서 틀린 단어를 고쳐주면(예: `중국어/중국반 → 중급반`) Siki가 **혼동 쌍과 개인 핵심 용어를 음성 메모리로 자동 학습**해 이후 모든 STT 호출(`initial_prompt` / `keywords` / `boostings`)에 자동 주입합니다.
    - 첫 1주일 집중 튜닝 기간 동안 "내 목소리 맞음/아님" 피드백을 통해 본인 음성 프로필(Voiceprint)을 다양한 환경에 맞게 점진적으로 정교화합니다.
    - 사용자가 교정한 전사 기록은 별도 라벨링 없이 그대로 `benchmarks/`의 **실제 정답지(Ground Truth)**로 축적됩니다.
- **엔진 선정 원칙**:
  - `Transcriber` / `SpeakerIdentifier` 인터페이스로 추상화합니다.
  - `benchmarks/` 하네스로 실제 한국어 테스트 샘플을 비교 평가하여 기본 추천 로컬 모델과 클라우드 API 옵션을 선정합니다.

### 4.4 사용자 지정 분석 에이전트 계층 (Pluggable Analysis Layer)
사용자의 비용·프라이버시·기존 구독 환경에 따라 4가지 경로를 선택할 수 있습니다.
1. **로컬 AI 모드**: Ollama / OpenAI-compatible 로컬 엔드포인트 (비용 0원, 완전 로컬 처리).
2. **API 키 모드**: Claude, GPT, Gemini, Grok 등 사용자 본인 API 키(BYOK) 연결.
3. **패스스루(Passthrough) 모드**: Siki 내부에서 별도 유료 분석을 돌리지 않고, 전사본과 기본 메타데이터를 그대로 **MCP 서버**에 노출해 사용자가 이미 구독 중인 외부 에이전트(Claude Duet, Grok Bot, Dot 등)가 직접 읽어 분석하도록 위임.
4. **로컬 공식 CLI 플러그인 (선택)**: 사용자가 로컬에 구독 로그인해 둔 공식 AI CLI 도구가 있을 경우 어댑터로 연결.

### 4.5 외부 에이전트 연동 계층 (MCP-First Handoff Hub)
- **1순위 표준 통로 — Siki 내장 MCP 서버**:
  - **Grok Bot**, **Claude Duet**, **피클(Pickle Desktop)**, **Dot** 등 데스크탑·클라우드 에이전트가 공통으로 연결할 수 있는 MCP 서버(stdio / Streamable HTTP)를 기본 내장합니다.
  - 주요 MCP 인터페이스(초안):
    - 조회 리소스/도구: 최근 대화 전사본, 요약·맥락 검색(`search_voice_memory`), 내 발화 필터링, 대기 중인 인계 작업 목록(`list_pending_handoffs`).
    - 선제적 준비 도구: `proactive_prep` 항목 수신 및 준비 결과 보고(`report_prep_result`).
    - 승인 실행 도구: 사용자가 원탭 승인한 `commit_action` 항목 수령(`claim_approved_handoff`) 및 실행 결과 보고(`report_handoff_result`).
- **2순위 보조 어댑터 (v0.2+)**: Google Calendar 등 외부 캘린더/할 일 직접 연동, Webhook/REST, Android Share/Intent 브리지.

| 대상 에이전트 | 대표 활용 시나리오 | 기본 연동 경로 |
| :--- | :--- | :--- |
| **Claude Duet** | 가벼운 언급 기반 선제적 조사·브리핑 제안, 문서 업데이트, 회의 후속 처리 | Siki MCP Server |
| **Dot** | 일상 대화·취향·장기 기억 축적, 맥락 기반 선제적 제안 및 팔로업 | Siki MCP Server |
| **Grok Bot** | 실시간 리서치, 업무 자동화, 슬랙·메일·캘린더 기반 멀티봇 협업 | Siki MCP Server (+ Webhook) |
| **피클 (Pickle)** | 식당/병원 전화 예약, 예매·주문, 지인 약속 조율 등 실세계 행동 대행 (Tier 3 승인 후 실행) | Siki MCP Server (Pickle Desktop) (+ 모바일 공유 보조) |

---

## 5. 3단계 위험도 및 승인 정책 (Proactive Magic + Safety)

Siki는 외부 에이전트의 **선제적 유용함**과 **실세계 실행의 안전성**을 동시에 지키기 위해 모든 추출 결과를 3단계로 분류합니다.

1. **Tier 1 — 자동 기록 (`record`)**
   - 대상: 대화 요약, 개인 메모, 비공개 할 일, 개인 기억 동기화.
   - 동작: **승인 없이 자동 저장** 및 MCP 메모리 노출.
2. **Tier 2 — 선제적 준비·조사 전달 (`proactive_prep`)**
   - 대상: 가벼운 언급·아이디어·조사거리 (예: *"도쿄 여행이나 갈까?"*, *"저 책 나중에 찾아봐야지"*).
   - 동작: **`executionAllowed: false` (조사·초안·제안 전용, 실세계 실행 금지)** 계약을 명시해 **승인 없이 자동 전달**. Claude Duet·Dot·Grok Bot 등이 미리 항공권/숙소/자료를 조사해 두고 사용자에게 먼저 제안할 수 있게 합니다.
3. **Tier 3 — 실세계 실행 승인 (`commit_action`)**
   - 대상: 실제 예약(피클 전화/예매), 결제, 외부 메시지·이메일 발송, 타인 초대 일정 확정.
   - 동작: **`requiresApproval: true`** 상태로 보류하고 **Android 알림으로 원탭 승인/수정/거절**을 요청합니다. 사용자가 승인한 건만 MCP 실행 대기열(`approved`)로 전환되어 외부 에이전트가 수행할 수 있습니다.

---

## 6. 표준 도메인 데이터 모델 (초안)

모든 계층은 아래 4가지 핵심 도메인 계약을 중심으로 느슨하게 결합합니다.

1. **`CaptureSession` / `AudioChunk`**
   - `sessionId`, `deviceType` (`android_phone` | `wear_os` | `smart_glasses` | `ios_phone`), `startedAt`, `endedAt`, `audioUri`, `expiresAt` (기본 +7일), `encryptionMeta`
2. **`Transcript`**
   - `transcriptId`, `sessionId`, `sttEngine`, `language` (`ko-KR`), `segments[]` (`speakerId`, `isSelf`, `selfConfidence`, `startMs`, `endMs`, `text`, `confidence`)
3. **`AnalyzedContext`**
   - `analysisId`, `transcriptId`, `analysisMode` (`local_llm` | `byok_api` | `cli_plugin` | `passthrough`), `summary`, `entities[]`, `scheduleItems[]`, `taskItems[]`, `sensitivityLevel` (`low` | `medium` | `high`)
4. **`AgentHandoffEnvelope`**
   - `handoffId`, `targetAgent` (`claude_duet` | `dot` | `grok_bot` | `pickle` | `any`), `actionTier` (`record` | `proactive_prep` | `commit_action`), `executionAllowed` (`boolean`), `requiresApproval` (`boolean`), `approvalState` (`not_required` | `pending` | `approved` | `rejected`), `instruction`, `structuredPayload` (`memory_context` 포함), `sourceExcerpt`, `deliveryStatus`
5. **`ConversationEpisode` / `MemoryRoom` / `MemoryFact` (기억 궁전)**
   - 조각난 VAD `Transcript`를 침묵 윈도우 + 직전 주제 연속성 판단(`continue` / `split` / `new`)으로 하나의 `ConversationEpisode`로 조립한 뒤, 주제별 살아있는 방(`MemoryRoom`)과 이력 관리되는 사실(`MemoryFact`, `fact_key` 기반 자동 `superseded`)로 축적합니다. 상세 스펙은 [docs/memory-palace.md](docs/memory-palace.md)를 참고합니다.

---

## 7. 핵심 설계 원칙 (Non-Negotiable Principles)

1. **Capture Durability First (녹음 무손실 불변식)**: 오디오 수집·저장은 절대 STT·LLM·대화 생성 파이프라인의 성공/응답을 기다리지 않습니다. 전사 서버 장애가 발생해도 앱의 로컬 WAL 큐와 서버의 원본 청크 저장은 유실 없이 동작해야 합니다.
2. **Privacy & Consent First**: 상시 녹음 상태 명확 표시, 원탭 일시정지 및 즉시 삭제(Forget), 원본 오디오 자동 만료(기본 7일), 최소 데이터 전달(Data Minimization).
3. **Proactive-First, Commit-Safe**: 조사·초안·제안은 마찰 없이 선제적으로 흐르게 하되, 실세계에 영향을 주는 행동은 반드시 사용자 원탭 승인을 거칩니다.
4. **Open-Source Modularity & Zero Lock-in**: 수집기, STT, 화자 인식, 분석 에이전트, MCP/외부 어댑터를 모두 명확한 인터페이스로 분리하여 커뮤니티가 플러그인을 쉽게 추가할 수 있게 합니다.
5. **Offline-Resilient & Battery-Conscious**: 모바일·웨어러블 환경에서 녹음 유실 방지와 배터리 효율을 기능 추가보다 우선합니다.

> 오픈소스 레퍼런스(`Omi`, `Chronicle`, `Sherpa-ONNX`) 상세 분석은 [docs/reference-analysis.md](docs/reference-analysis.md)를 참고합니다.

---

## 8. 저장소 구조 (Monorepo Blueprint)

```text
Siki/
├── AGENTS.md                  # 제품 비전, 확정 아키텍처, 에이전트 작업 규칙
├── LICENSE                    # Apache-2.0
├── README.md                  # 프로젝트 소개 및 Quick Start (docker compose)
├── docker-compose.yml         # Self-hostable 서버 원클릭 실행 구성
├── docs/                      # ADR(아키텍처 결정), MCP 프로토콜 스펙, 기여 가이드
├── benchmarks/                # 한국어 STT + 본인 목소리 인식 벤치마크 하네스
├── server/                    # Python (FastAPI) 코어 서버 + 오디오/STT + 분석 + 내장 MCP 서버
└── clients/
    └── android/               # Kotlin + Jetpack Compose Android 앱 (1차 클라이언트)
```

---

## 9. 단계별 로드맵

- **Phase 0 — 스펙 확정 및 저장소 부트스트랩 (현재 단계)**
  - `AGENTS.md` 확정, `LICENSE`(Apache 2.0), `README.md`, 기본 모노레포 디렉터리 및 CI/개발 규칙 세팅.
- **v0.1 (Phase 1) — 상시 녹음 우선 구축 → 실사용 기반 한국어 벤치마크 & MCP MVP**
  1. `server/` (1차 기반) + `clients/android/` (1차 상시 녹음):
     - **Android 앱**: 30초 자유 발화 내 목소리 등록, `sherpa-onnx`(Silero VAD) 온디바이스 음성 감지 세그먼트 녹음 + 오프라인 무손실 큐(WAL), 알림바 일시정지/즉시 삭제, 서버 자동 업로드.
     - **Python(FastAPI) 서버**: 오디오 수신·즉시 영구 저장(전사 파이프라인과 완전 분리, 7일 자동 만료), 초기 기본 한국어 STT(`faster-whisper large-v3-turbo` + 클라우드 플러그인 인터페이스), 화자 분리 + 본인 음성 매칭(`>= 0.5s` 가드, `threshold + margin` 이중 판정).
  2. `benchmarks/` (실사용 녹음 기반 튜닝):
     - 위 상시 녹음으로 수집한 실제 일상 한국어 샘플(구어체·혼잣말·한영 혼용·소음)을 이용해 로컬/클라우드 한국어 STT 및 본인 음성 임계값을 비교 평가하고 기본값을 고도화.
  3. `server/` (분석 + 3단계 Handoff + MCP) + `clients/android/` (요약·승인 UX):
     - 다중 분석 모드(로컬 AI / API 키 / 패스스루 / CLI 플러그인), 배경 미디어(`media/background`) 필터링, 3단계 Handoff 엔진, **내장 MCP 서버**, 앱 내 요약·일정·할 일 목록 및 Tier 3 원탭 승인 알림.
- **v0.2 (Phase 2) — 외부 도구 어댑터 & 커뮤니티 확장**
  - Google Calendar/할 일 직접 연동 어댑터, 웹 설정 대시보드, 에이전트별(Duet/Dot/Grok Bot/피클) MCP 연결 가이드 및 플러그인 SDK 문서화.
- **v0.3+ (Phase 3) — 멀티 웨어러블 & 멀티 OS**
  - Wear OS 스마트워치·BLE 스마트 안경 오디오 수집 연동, iOS(SwiftUI) 클라이언트 확장.

---

## 10. 저장소 작업 규칙 (For Coding Agents)

- 새로운 모듈이나 기능을 추가할 때는 **계층 경계(Capture / Sync / STT+Voice / Analysis / Handoff·MCP)**를 침범하지 않도록 인터페이스를 먼저 정의합니다.
- API 키, 개인 오디오 샘플, Voiceprint 데이터, 실제 전사 로그는 절대 저장소에 커밋하지 않습니다(`.gitignore` 철저 관리).
- 확정된 아키텍처 결정(ADR)이나 스펙 변경이 생기면 반드시 `AGENTS.md`와 관련 문서를 함께 갱신합니다.
- 모든 코드는 실행 및 테스트로 검증된 상태만 완료로 보고합니다.

### 병렬 개발

AGV와 OmO를 동시에 쓰는 예시입니다. Siki 원본 폴더에서 작업별로 한 번만 실행합니다.

```bash
bash scripts/new-task.sh android-sync  # 출력된 폴더를 AGV에서 열기
bash scripts/new-task.sh server-api    # 출력된 폴더를 OmO에서 열기
```

각 도구에 “이 폴더의 `AGENTS.md` 10절을 읽고 현재 브랜치에서만 작업해”라고 요청합니다. 다시 시작할 때는 같은 명령을 반복하지 말고 `~/.local/share/siki/tasks/` 아래에 만들어진 해당 폴더를 엽니다.

- 작업 하나에 세션 하나, `origin/main`에서 시작하는 `task/<짧은-영문-이름>` 브랜치 하나, 독립 폴더 하나를 사용합니다. GOAT에서는 작업별 관리형 워크트리를 사용합니다. 다른 도구에서는 `bash scripts/new-task.sh audio-sync`를 실행하고 출력된 **새 폴더**에서 작업합니다. 원본 폴더나 다른 세션의 변경을 옮기거나 정리하지 않습니다.
- 작업 전 담당 파일과 범위를 정합니다. 같은 파일을 동시에 수정해야 하면 먼저 소유 세션과 순서를 정합니다. `main`에 직접 쓰지 않습니다.
- `bash scripts/dev-server.sh`로 로컬 서버를 시작합니다. 터미널에 표시되는 `127.0.0.1`의 임시 포트를 사용하고 Ctrl+C로 종료합니다. 테스트 데이터는 작업 폴더의 `build/siki-dev/data/`에만 남습니다. 합성 입력만 사용하며 운영 `.env`, DB, 녹음, 키를 가져오지 않습니다. 공용 서버를 재시작하지 않습니다.
- `bash scripts/check.sh server`, `android`, `macos` 중 변경한 부분을 검사합니다. 공통 설정과 도구 변경은 세 가지 모두 검사합니다. PR에 변경 범위와 결과를 남기고, 미완성 작업은 초안으로 유지합니다.
- 저장소 소유자가 같은 저장소의 `task/*`에서 `main`으로 연 PR만 준비 완료 및 검사 통과 후 자동 병합 대상입니다. 충돌하거나 기준이 뒤처지면 **해당 PR을 연 세션**이 자기 브랜치에 최신 `origin/main`을 병합하고 충돌을 해결한 뒤 다시 검사합니다. 다른 세션이 대신 덮어쓰지 않습니다.
- 최초 설정: `main`에 PR을 의무화하고 GitHub Actions의 `Siki gate`를 최신 기준 브랜치 반영이 필요한 필수 검사로 지정합니다. 자동 병합은 이 보호 규칙을 우회하지 않습니다.
- 실기기 설치 및 공유 업데이트는 병합 후 요청받은 경우에만 한 세션씩 진행합니다. `publish-android.sh`, `build-macos-app.sh`, `build-duet-bridge.sh`는 같은 Mac 사용자 계정의 공용 잠금을 자동으로 잡습니다. 직접 설치 명령은 `bash scripts/with-device-lock.sh <명령> [인자...]`로 실행합니다. 한 번에 한 대의 배포용 Mac에서만 진행하고, 이미 잠그는 스크립트를 다시 감싸지 않습니다.
