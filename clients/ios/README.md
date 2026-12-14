# Siki iOS (SwiftUI)

iOS 17+ 네이티브 Siki 클라이언트입니다. Android 앱(`v0.6.0`)과 동일한 **Acoustic Paper** 3탭 UI(`녹음 · 기록 · 설정`), 화면 꺼짐 백그라운드 상시 녹음(`UIBackgroundModes: audio`), 오프라인 무손실 WAL 큐, 화자 분리 대화 표시(`[나]` / `[상대방]`), 그리고 **QR 코드 PC 연결**을 지원합니다.

## 아이폰에 설치하기 (Mac + 무료 Apple ID)

1. 맥북에서 [Siki.xcodeproj](Siki.xcodeproj)를 **Xcode**로 엽니다.
2. 왼쪽 프로젝트 **Siki → Signing & Capabilities**에서 본인 Apple ID(Personal Team)를 선택하고, Bundle Identifier를 고유하게 바꿉니다 (예: `com.yourname.siki`).
3. 아이폰을 케이블로 연결하고 상단 실행 버튼(**▶**)을 누릅니다. *(최초 1회: 아이폰 `설정 → 일반 → VPN 및 기기 관리`에서 개발자 앱 신뢰 허용)*
4. 앱을 열고 **`설정 → QR 코드로 PC 연결`**을 눌러 맥 `Siki.app` 화면의 QR 코드를 스캔하면 연결이 끝납니다!

## 구조

- `SikiCore/` — 플랫폼 중립 Swift Package (API 클라이언트, `siki://pair` QR 파서, 16kHz PCM 음성 구간 감지기 + WAV 인코더, 오프라인 WAL 업로드 큐, 대화 포맷터)
  - 테스트 실행: `cd clients/ios/SikiCore && swift run SikiCoreSelfTest`
- `SikiApp/` — iOS SwiftUI UI (`ContentView.swift`, `SikiTheme.swift`), 백그라운드 녹음 (`AudioCaptureManager.swift`), 카메라 QR 스캐너 (`QrScannerSheet.swift`)
- `Siki.xcodeproj` / `project.yml` — 바로 열 수 있는 Xcode 프로젝트
