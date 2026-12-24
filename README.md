# Siki

**Siki** is an open-source (Apache 2.0), self-hostable **ambient voice intelligence & MCP agent hub** tailored for Korean conversations and monologues.

스마트폰·스마트워치·스마트 안경 등 상시 휴대 기기로 일상 대화와 혼잣말을 녹음하고, 내 로컬 머신 또는 개인 클라우드 서버(`docker compose`)로 전송해 **한국어 특화 전사 + 내 목소리 자동 인식**을 수행한 뒤, **Grok Bot · Claude Duet · 피클(Pickle Desktop) · Dot** 등 MCP 지원 에이전트에게 안전하게 인계합니다.

---

## 핵심 특징

- **녹음 무손실 우선 (Capture Durability First)**: 오디오 저장과 AI 전사·분석을 완전히 분리해 네트워크 단절이나 STT 장애 시에도 녹음이 유실되지 않습니다.
- **내 목소리 자동 인식 (Self Voiceprint)**: 30초 자유 발화로 본인 목소리를 등록하고, 대화 중 내 발화(`isSelf`)와 타인 발화를 처음부터 구분합니다.
- **프라이버시 기본값**: 온디바이스 음성 감지(VAD) 구간만 전송, 알림바 원탭 일시정지·최근 N분 즉시 삭제(Forget), 원본 오디오 기본 7일 보관 후 자동 삭제.
- **구독 친화 분석 + MCP 허브**: 무료 로컬 AI(Ollama), BYOK API 키, 또는 **패스스루 모드**(이미 구독 중인 Claude Duet·Grok Bot·Dot 등이 Siki 내장 MCP 서버로 직접 읽어 분석) 지원.
- **3단계 위험도 정책**:
  1. `record` — 요약·메모·개인 할 일 자동 저장
  2. `proactive_prep` — 가벼운 언급("도쿄 여행 갈까?")은 실행 금지·조사 전용으로 자동 전달 → 에이전트가 선제 제안
  3. `commit_action` — 실제 예약·결제·외부 발송은 **Android 알림 원탭 승인 후**에만 실행 권한 전달

---

## 빠른 시작 (Quick Start)

### 1. macOS 데스크탑 앱으로 원클릭 설치 (추천)

터미널 없이 **Siki 메뉴바 앱**으로 서버 실행, QR 폰 연결, MCP 주소 복사까지 한 번에 끝낼 수 있습니다.

```bash
./scripts/build-macos-app.sh
# data/releases/Siki-macOS.dmg 생성 → Siki.app을 응용 프로그램 폴더로 드래그
```

1. 상단 메뉴바의 **Siki** 앱을 열고 **음성 인식** 탭에서 원하는 엔진(Microsoft MAI, Gemini 또는 무료 로컬 MLX/Whisper)을 선택합니다.
2. **저장 및 서버 적용**을 누르면 백그라운드 서버가 자동으로 시작됩니다.
3. **폰 연결 (QR)** 탭의 QR 코드를 Android Siki 앱(`설정 → QR 코드로 PC 연결`)으로 스캔하면 집 Wi-Fi·외출 주소·보안 키가 자동 입력됩니다.
4. **외부 에이전트** 탭에서 MCP 주소를 원클릭 복사해 Claude Duet · Dot · Grok Bot · 피클에 붙여넣습니다.

### 2. Docker Compose / CLI로 실행 (Linux · VPS · 고급 사용자)

```bash
cp .env.example .env
# .env에서 SIKI_API_KEY 및 원하는 STT/분석 모드를 설정하세요.
docker compose up --build
```

또는 로컬에서 `uv`로 바로 실행:

```bash
cd server
uv sync
uv run uvicorn siki.main:app --host 0.0.0.0 --port 8765 --reload
```

서버 상태 확인: `http://localhost:8765/health`

### 3. Android 앱 (`clients/android/`)

1. Android Studio 또는 `./scripts/publish-android.sh`로 APK를 빌드해 설치합니다.
2. 앱 `설정` 탭에서 **`QR 코드로 PC 연결`**을 눌러 맥 Siki 앱의 QR 코드를 스캔하거나, `siki://pair?...` 링크를 열어 바로 연결합니다.
3. **내 목소리 30초 등록**을 완료한 뒤 상시 녹음을 켭니다.

---

## 저장소 구조

```text
Siki/
├── AGENTS.md                  # 제품 비전, 확정 아키텍처, 에이전트 작업 기준
├── docs/reference-analysis.md # Omi · Chronicle · Sherpa-ONNX 구조 분석
├── docker-compose.yml         # Self-hostable 서버 원클릭 실행
├── scripts/                   # macOS DMG 패키징, Android OTA 배포, Duet 브리지 빌드
├── server/                    # Python (FastAPI) 코어 서버 + STT + 화자 인식 + 내장 MCP 서버
├── clients/
│   ├── macos/                 # Native SwiftUI macOS 메뉴바 앱 (Siki.app / Siki-macOS.dmg)
│   ├── android/               # Kotlin + Jetpack Compose Android 앱 (QR 페어링 + 대화 분리 UI)
│   └── ios/                   # Native SwiftUI iOS 앱 (Siki.xcodeproj + SikiCore + QR 페어링)
└── benchmarks/                # 실사용 녹음 기반 한국어 STT & 화자 인식 벤치마크 하네스
```

## 라이선스

Apache License 2.0 — 자세한 내용은 [LICENSE](LICENSE) 및 [NOTICE](NOTICE)를 참고하세요.
