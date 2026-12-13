# Siki Korean STT & Speaker Identification Benchmarks

이 디렉터리는 Siki Android 앱으로 수집한 **실제 일상 한국어 녹음 샘플**(구어체·혼잣말·한영 혼용·카페/길거리 소음)을 바탕으로 아래 항목을 정량 비교하기 위한 벤치마크 하네스 공간입니다.

1. **한국어 STT 모델 비교**: `faster-whisper (large-v3-turbo)` vs 클라우드 한국어 STT(`ReturnZero VITO`, `Naver Clova Speech`, `OpenAI`)의 CER/WER, 한영 혼용 정확도, 처리 속도(RTF).
2. **내 목소리 인식(`isSelf`) 튜닝**: 등록된 본인 음성 대비 `SIKI_SPEAKER_MATCH_THRESHOLD` 및 `SIKI_SPEAKER_MATCH_MARGIN` 최적값 도출.

> ⚠️ **프라이버시 주의**: `benchmarks/samples/` 및 `benchmarks/results/`는 `.gitignore`에 등록되어 있으며, 개인 녹음 파일은 절대 저장소에 커밋하지 않습니다.
