# Siki MCP 외부 에이전트 연결 가이드

Siki 서버는 **Streamable HTTP MCP**(`http://<SERVER>:8765/mcp`)와 **로컬 stdio MCP**를 모두 기본 내장하고 있어, **Claude Duet · Grok Bot · 피클 데스크탑(Pickle Desktop) · Dot** 등 MCP를 지원하는 모든 에이전트와 바로 연결됩니다.

---

## 1. Streamable HTTP 연결 (원격 / 데스크탑 공통 추천)

- **Endpoint URL**: `http://127.0.0.1:8765/mcp` (로컬 Mac) 또는 `http://<TAILSCALE_IP>:8765/mcp` (원격 기기)
- JSON 설정 예시:

```json
{
  "mcpServers": {
    "siki": {
      "url": "http://127.0.0.1:8765/mcp"
    }
  }
}
```

---

## 2. 로컬 stdio 연결 (Claude Desktop / 데스크탑 에이전트)

```json
{
  "mcpServers": {
    "siki": {
      "command": "uv",
      "args": [
        "--directory",
        "/Users/mac/Projects/Siki/server",
        "run",
        "python",
        "-m",
        "siki.mcp.server"
      ],
      "env": {
        "SIKI_DATA_DIR": "/Users/mac/Projects/Siki/data"
      }
    }
  }
}
```

---

## 3. 제공되는 MCP 도구 & 안전 계약

| 도구 이름 | 용도 | 안전 규칙 |
| :--- | :--- | :--- |
| `get_recent_transcripts` | 최근 한국어 전사·요약·일정·할 일 조회 (`self_only`, `summary_only` 지원) | 읽기 전용 |
| `search_voice_memory` | 과거 대화 키워드 검색 | 읽기 전용 |
| `get_speech_memory` | 1주일 튜닝으로 학습된 개인 용어·혼동 쌍 조회 | 읽기 전용 |
| `list_proactive_prep_items` | **Tier 2** 선제적 조사·초안 준비 항목 조회 | **`execution_allowed=false` (실세계 실행 금지, 조사·제안 전용)** |
| `report_prep_result` | 조사·초안 준비 결과 보고 (Duet · Dot · Grok Bot) | 준비 상태 갱신 |
| `list_approved_actions` | **Tier 3** 사용자 원탭 승인이 완료된 실행 요청만 조회 | 승인 전 항목 비노출 |
| `claim_approved_handoff` | 승인된 Tier 3 항목을 1회 원자적으로 수령 (중복 예약·발송 방지) | 승인 완료 건만 허용 |
| `report_handoff_result` | 실행 결과 보고 (피클 · Duet · Grok Bot) | 실행 완료/실패 기록 |
| `create_handoff_proposal` | 패스스루 모드에서 외부 에이전트가 분석한 Tier 2/3 제안을 Siki에 등록 | Tier 3는 Android 원탭 승인 대기함으로 이동 |
