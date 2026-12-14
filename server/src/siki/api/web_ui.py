# ruff: noqa: E501
"""Lightweight built-in browser console for voice enrollment, Week-1 calibration, and live testing."""

from __future__ import annotations

WEB_UI_HTML = """<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Siki — 음성 메모리 & 1주일 튜닝 콘솔</title>
  <style>
    :root { color-scheme: dark; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    body { max-width: 820px; margin: 24px auto; padding: 0 16px; background: #0f1115; color: #e8ecf1; line-height: 1.5; }
    h1 { margin: 0 0 6px; font-size: 1.6rem; }
    .sub { color: #9aa4b2; margin-bottom: 20px; font-size: 0.95rem; }
    .card { background: #171a21; border: 1px solid #262b36; border-radius: 12px; padding: 16px 18px; margin-bottom: 16px; }
    .card h2 { margin: 0 0 8px; font-size: 1.1rem; }
    .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-top: 10px; }
    input, textarea { background: #0f1115; border: 1px solid #303746; color: #e8ecf1; border-radius: 8px; padding: 8px 10px; font-size: 0.94rem; font-family: inherit; }
    textarea { width: 100%; box-sizing: border-box; min-height: 76px; margin-top: 8px; resize: vertical; }
    button { background: #3b82f6; color: #fff; border: 0; border-radius: 8px; padding: 8px 13px; font-size: 0.9rem; cursor: pointer; font-weight: 600; }
    button.secondary { background: #262b36; color: #d5dce6; }
    button.success { background: #16a34a; }
    button.danger { background: #dc2626; }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
    .status { margin-top: 10px; padding: 10px 12px; background: #11141a; border-radius: 8px; font-size: 0.92rem; color: #b7c4d6; white-space: pre-wrap; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 700; margin-right: 6px; }
    .badge.ok { background: #14532d; color: #86efac; }
    .badge.warn { background: #713f12; color: #fde047; }
    .badge.tier2 { background: #1e3a8a; color: #93c5fd; }
    .badge.tier3 { background: #7f1d1d; color: #fca5a5; }
    .chip { display: inline-block; background: #1e2430; border: 1px solid #313a4d; border-radius: 999px; padding: 4px 10px; margin: 4px 6px 0 0; font-size: 0.84rem; }
    .item { border-top: 1px solid #262b36; padding-top: 12px; margin-top: 12px; }
    .muted { color: #8b95a5; font-size: 0.85rem; }
  </style>
</head>
<body>
  <h1>Siki — 음성 메모리 & 1주일 튜닝 콘솔</h1>
  <div class="sub">틀린 단어를 고쳐주면 Siki가 내 말투와 자주 쓰는 용어를 기억해 매 전사마다 자동으로 더 똑똑해집니다.</div>

  <div class="card">
    <h2>0. 서버 상태 & API 키</h2>
    <div class="row">
      <input id="apiKey" type="password" value="change-me-local-dev-key" style="flex:1; min-width:220px;" placeholder="SIKI_API_KEY" />
      <button class="secondary" onclick="refreshAll()">상태 새로고침</button>
      <a href="/v1/app/android/latest.apk" style="text-decoration:none;"><button type="button" class="success">📱 최신 Android APK 다운로드</button></a>
    </div>
    <div id="healthStatus" class="status">확인 중...</div>
  </div>

  <div class="card">
    <h2>1. 🎯 내 음성 메모리 (1주일 집중 튜닝 현황)</h2>
    <div class="muted">아래 전사 결과에서 틀린 단어를 수정해 저장하면 혼동 패턴과 개인 용어가 자동으로 학습되어 다음 전사에 바로 적용됩니다.</div>
    <div id="memoryBox" class="status">불러오는 중...</div>
  </div>

  <div class="card">
    <h2>2. 내 목소리 등록 (자유 발화 10~30초, 선택)</h2>
    <div class="muted">처음 한 번 등록해 두고, 이후 1주일간 전사 카드에서 <b>"내 목소리 맞음"</b>을 눌러주면 내 목소리 인식이 점점 정교해집니다.</div>
    <div class="row">
      <button id="btnEnrollStart" onclick="startRecording('enroll')">🎤 내 목소리 녹음 시작</button>
      <button id="btnEnrollStop" class="danger" onclick="stopRecording()" disabled>⏹ 녹음 종료 및 등록</button>
      <span id="enrollTimer" class="muted"></span>
    </div>
    <div id="enrollStatus" class="status">대기 중</div>
  </div>

  <div class="card">
    <h2>3. 한국어 전사 · 본인 인식 · 3단계 Handoff 테스트</h2>
    <div class="muted">예시: <i>"도쿄 여행이나 갈까? 내일 오후 3시에 강남역 식당 예약해줘."</i> 또는 평소 혼잣말을 자유롭게 녹음해 보세요.</div>
    <div class="row">
      <button id="btnTestStart" onclick="startRecording('chunk')">🎙 테스트 녹음 시작</button>
      <button id="btnTestStop" class="danger" onclick="stopRecording()" disabled>⏹ 녹음 종료 및 전송</button>
      <button class="secondary" onclick="forgetRecent5m()">🗑 최근 5분 삭제</button>
      <span id="testTimer" class="muted"></span>
    </div>
    <div id="testStatus" class="status">대기 중</div>
  </div>

  <div class="card">
    <h2>4. 🏛 나의 기억 궁전 (주제별 정리) & 대화 묶음</h2>
    <div class="muted">조각난 발화를 주제별 대화(Episode)로 묶고, 주제 방(Memory Room)에 결정사항·취향·조사 결과를 누적합니다.</div>
    <div class="row">
      <input id="palaceQuery" type="text" style="flex:1; min-width:200px;" placeholder="기억 궁전 검색 (예: 도쿄, 예산, 숙소)..." />
      <button class="secondary" onclick="refreshAll()">🔎 검색</button>
      <button onclick="flushEpisodesNow()">✨ 열린 대화 지금 정리하기</button>
    </div>
    <div id="palaceBox" class="status">불러오는 중...</div>
  </div>

  <div class="card">
    <h2>5. 최근 전사 교정(튜닝) & 3단계 Handoff 승인함</h2>
    <div id="resultsBox" class="muted">아직 기록이 없습니다.</div>
  </div>

<script>
let audioCtx = null;
let mediaStream = null;
let processorNode = null;
let pcmChunks = [];
let activeMode = null;
let startedAtMs = 0;
let timerId = null;

function headers() {
  return { "X-API-Key": document.getElementById("apiKey").value.trim() };
}

function escapeHtml(text) {
  return String(text || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function downsampleBuffer(buffer, inputRate, outputRate) {
  if (outputRate === inputRate) return buffer;
  const ratio = inputRate / outputRate;
  const newLen = Math.round(buffer.length / ratio);
  const result = new Float32Array(newLen);
  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < result.length) {
    const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
    let accum = 0, count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer && i < buffer.length; i++) {
      accum += buffer[i];
      count++;
    }
    result[offsetResult] = count > 0 ? accum / count : 0;
    offsetResult++;
    offsetBuffer = nextOffsetBuffer;
  }
  return result;
}

function encodeWav16k(floatChunks, inputRate) {
  let totalLen = 0;
  for (const c of floatChunks) totalLen += c.length;
  const merged = new Float32Array(totalLen);
  let offset = 0;
  for (const c of floatChunks) { merged.set(c, offset); offset += c.length; }
  const samples = downsampleBuffer(merged, inputRate, 16000);

  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true);
  view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, samples.length * 2, true);
  let idx = 44;
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(idx, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    idx += 2;
  }
  return { blob: new Blob([view], { type: "audio/wav" }), durationSec: samples.length / 16000 };
}

async function startRecording(mode) {
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const source = audioCtx.createMediaStreamSource(mediaStream);
    processorNode = audioCtx.createScriptProcessor(4096, 1, 1);
    pcmChunks = [];
    activeMode = mode;
    startedAtMs = Date.now();

    processorNode.onaudioprocess = (e) => {
      pcmChunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    };
    source.connect(processorNode);
    processorNode.connect(audioCtx.destination);

    document.getElementById("btnEnrollStart").disabled = true;
    document.getElementById("btnTestStart").disabled = true;
    document.getElementById(mode === "enroll" ? "btnEnrollStop" : "btnTestStop").disabled = false;

    const timerEl = document.getElementById(mode === "enroll" ? "enrollTimer" : "testTimer");
    const statusEl = document.getElementById(mode === "enroll" ? "enrollStatus" : "testStatus");
    statusEl.textContent = "🔴 녹음 중... 편하게 말씀해 주세요.";
    timerId = setInterval(() => {
      const sec = ((Date.now() - startedAtMs) / 1000).toFixed(1);
      timerEl.textContent = sec + "초";
    }, 200);
  } catch (err) {
    alert("마이크 권한을 허용해 주세요: " + err.message);
  }
}

async function stopRecording() {
  if (!activeMode) return;
  const mode = activeMode;
  activeMode = null;
  clearInterval(timerId);

  const inputRate = audioCtx ? audioCtx.sampleRate : 48000;
  if (processorNode) processorNode.disconnect();
  if (mediaStream) mediaStream.getTracks().forEach(t => t.stop());
  if (audioCtx) await audioCtx.close();

  document.getElementById("btnEnrollStart").disabled = false;
  document.getElementById("btnTestStart").disabled = false;
  document.getElementById("btnEnrollStop").disabled = true;
  document.getElementById("btnTestStop").disabled = true;

  const { blob, durationSec } = encodeWav16k(pcmChunks, inputRate);
  const statusEl = document.getElementById(mode === "enroll" ? "enrollStatus" : "testStatus");
  statusEl.textContent = `업로드 및 처리 중 (${durationSec.toFixed(1)}초)...`;

  try {
    const fd = new FormData();
    if (mode === "enroll") {
      fd.append("label", "self");
      fd.append("is_self", "true");
      fd.append("audio", blob, "self_enroll.wav");
      const resp = await fetch("/v1/voice-profile/enroll", { method: "POST", headers: headers(), body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || resp.status);
      statusEl.textContent = `✅ 내 목소리 등록 완료! (${data.sample_duration_seconds}초)`;
      await refreshAll();
    } else {
      const nowIso = new Date().toISOString();
      const startIso = new Date(startedAtMs).toISOString();
      fd.append("session_id", "web_console");
      fd.append("started_at", startIso);
      fd.append("ended_at", nowIso);
      fd.append("duration_seconds", durationSec.toFixed(2));
      fd.append("audio", blob, "test_utterance.wav");
      const resp = await fetch("/v1/chunks/upload", { method: "POST", headers: headers(), body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || resp.status);
      statusEl.textContent = `📥 저장 완료 (chunk: ${data.chunk_id}). 한국어 전사·본인 인식 중...`;
      await pollChunk(data.chunk_id, statusEl);
      await refreshAll();
    }
  } catch (err) {
    statusEl.textContent = "❌ 오류: " + err.message;
  }
}

async function pollChunk(chunkId, statusEl) {
  for (let i = 0; i < 180; i++) {
    await new Promise(r => setTimeout(r, 1000));
    const resp = await fetch(`/v1/chunks/${chunkId}`, { headers: headers() });
    if (!resp.ok) break;
    const data = await resp.json();
    if (data.status === "transcribed") {
      statusEl.textContent = "✅ 전사 및 분석 완료! 아래에서 틀린 단어가 있으면 고쳐서 학습시켜 보세요.";
      return;
    }
    if (data.status === "failed") {
      statusEl.textContent = "⚠️ 전사 실패 (원본 녹음은 안전하게 보존됨): " + (data.error_message || "");
      return;
    }
  }
}

async function calibrate(transcriptId, isSelfConfirmed) {
  const editor = document.getElementById("edit_" + transcriptId);
  const msgEl = document.getElementById("msg_" + transcriptId);
  const correctedText = editor ? editor.value.trim() : null;
  msgEl.textContent = "음성 메모리 학습 중...";

  const payload = {};
  if (correctedText !== null) payload.corrected_text = correctedText;
  if (isSelfConfirmed !== null) payload.is_self_confirmed = isSelfConfirmed;

  const resp = await fetch(`/v1/transcripts/${transcriptId}/calibrate`, {
    method: "POST",
    headers: { ...headers(), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await resp.json();
  if (!resp.ok) {
    msgEl.textContent = "❌ 학습 실패: " + (data.detail || resp.status);
    return;
  }
  const learnedStr = (data.learned_pairs || []).map(p => `${p.wrong} → ${p.right}`).join(", ");
  const vpStr = data.voiceprint_updated ? " · 내 목소리 프로필 누적 학습됨" : "";
  msgEl.textContent = `✅ 학습 완료! ${learnedStr ? "기억한 단어: " + learnedStr : "정답 기록 저장됨"}${vpStr}`;
  await refreshAll();
}

async function retranscribe(transcriptId) {
  const msgEl = document.getElementById("msg_" + transcriptId);
  msgEl.textContent = "🧠 학습된 음성 메모리로 다시 전사 중...";
  const resp = await fetch(`/v1/transcripts/${transcriptId}/retranscribe`, {
    method: "POST",
    headers: headers(),
  });
  const data = await resp.json();
  if (!resp.ok) {
    msgEl.textContent = "❌ 재전사 실패: " + (data.detail || resp.status);
    return;
  }
  msgEl.textContent = "✅ 재전사 완료! 적용된 메모리: " + (data.active_memory_terms || []).join(", ");
  await refreshAll();
}

async function forgetRecent5m() {
  const resp = await fetch("/v1/forget", {
    method: "POST",
    headers: { ...headers(), "Content-Type": "application/json" },
    body: JSON.stringify({ minutes: 5 }),
  });
  const data = await resp.json();
  document.getElementById("testStatus").textContent = `🗑 최근 5분 삭제 완료 (${data.deleted_chunks}건 삭제)`;
  await refreshAll();
}

async function playChunkAudio(chunkId, transcriptId) {
  const slot = document.getElementById("audio_" + transcriptId);
  const msgEl = document.getElementById("msg_" + transcriptId);
  if (!slot) return;
  msgEl.textContent = "🔊 녹음 불러오는 중...";
  const resp = await fetch(`/v1/chunks/${chunkId}/audio`, { headers: headers() });
  if (!resp.ok) {
    msgEl.textContent = resp.status === 404
      ? "⚠️ 보관 기간(7일)이 지나 원본 음성이 삭제되었습니다."
      : "❌ 음성 불러오기 실패: HTTP " + resp.status;
    return;
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  slot.innerHTML = `<audio controls autoplay src="${url}" style="width:100%; margin-top:8px;"></audio>`;
  msgEl.textContent = "";
}

async function runPrepNow(handoffId) {
  const btn = document.getElementById("prepbtn_" + handoffId);
  if (btn) { btn.disabled = true; btn.textContent = "🔍 Claude가 조사 중..."; }
  await fetch(`/v1/handoffs/${handoffId}/run-prep`, {
    method: "POST",
    headers: headers(),
  });
  await refreshAll();
}

async function decide(handoffId, approve) {
  await fetch(`/v1/handoffs/${handoffId}/${approve ? "approve" : "reject"}`, {
    method: "POST",
    headers: headers(),
  });
  await refreshAll();
}

async function flushEpisodesNow() {
  await fetch("/v1/episodes/flush", {
    method: "POST",
    headers: { ...headers(), "Content-Type": "application/json" },
    body: JSON.stringify({ force: true }),
  });
  await refreshAll();
}

async function refreshAll() {
  const hResp = await fetch("/health");
  const h = await hResp.json();
  document.getElementById("healthStatus").innerHTML =
    `<span class="badge ${h.self_voice_enrolled ? "ok" : "warn"}">${h.self_voice_enrolled ? "내 목소리 등록됨" : "목소리 미등록"}</span>` +
    `STT: <b>${h.stt_backend}</b> · 분석 모드: <b>${h.analysis_mode}</b> · 원본 보관: <b>${h.audio_retention_days}일</b>`;

  const pq = (document.getElementById("palaceQuery")?.value || "").trim();
  const roomsUrl = pq
    ? `/v1/memory/palace/rooms?limit=20&query=${encodeURIComponent(pq)}`
    : "/v1/memory/palace/rooms?limit=20";

  const [mResp, tResp, hoResp, rResp, epResp] = await Promise.all([
    fetch("/v1/memory/speech?limit=30", { headers: headers() }),
    fetch("/v1/transcripts?limit=10", { headers: headers() }),
    fetch("/v1/handoffs?limit=20", { headers: headers() }),
    fetch(roomsUrl, { headers: headers() }),
    fetch("/v1/episodes?limit=10&include_open=true", { headers: headers() }),
  ]);
  if (!mResp.ok || !tResp.ok || !hoResp.ok) {
    document.getElementById("memoryBox").textContent = "API 키를 확인해 주세요.";
    document.getElementById("palaceBox").textContent = "API 키를 확인해 주세요.";
    document.getElementById("resultsBox").textContent = "API 키를 확인해 주세요.";
    return;
  }
  const mData = await mResp.json();
  const tData = await tResp.json();
  const hoData = await hoResp.json();
  const rData = rResp.ok ? await rResp.json() : { items: [] };
  const epData = epResp.ok ? await epResp.json() : { items: [] };

  let palaceHtml = "";
  if (rData.items.length) {
    palaceHtml += "<b>주제 방 (" + rData.items.length + "개)</b>";
    for (const row of rData.items) {
      const rm = row.room;
      const facts = (row.active_facts || []).map(f => `<div class="muted">• [${escapeHtml(f.kind)}] ${escapeHtml(f.content)}</div>`).join("");
      palaceHtml += `<div class="item">
        <span class="badge tier2">${escapeHtml(rm.domain)}</span>
        <b>${escapeHtml(rm.title)}</b>
        <span class="muted">· 대화 ${rm.episode_count}건</span>
        <div style="margin-top:4px">${escapeHtml(rm.living_summary)}</div>
        ${facts}
      </div>`;
    }
  }
  if (epData.items.length) {
    palaceHtml += "<div style='margin-top:12px'><b>최근 대화 묶음 (Episodes)</b></div>";
    for (const row of epData.items) {
      const ep = row.episode;
      const badgeCls = ep.status === "open" ? "warn" : "ok";
      palaceHtml += `<div class="item">
        <span class="badge ${badgeCls}">${escapeHtml(ep.status)}</span>
        <b>${escapeHtml(ep.title || "(진행 중인 대화)")}</b>
        <span class="muted">· 조각 ${ep.transcript_ids.length}개${ep.continuity_action ? " · " + escapeHtml(ep.continuity_action) : ""}</span>
        <div class="muted">${escapeHtml(ep.summary || ep.combined_text.slice(0, 140))}</div>
      </div>`;
    }
  }
  document.getElementById("palaceBox").innerHTML = palaceHtml || "<span class='muted'>아직 정리된 기억 궁전 주제가 없습니다.</span>";

  let memHtml = `누적 교정: <b>${mData.total_corrections}회</b> · 벤치마크 정답지: <b>${mData.ground_truth_samples}건</b> · 내 목소리 누적: <b>${mData.self_voice_seconds}초</b>`;
  if (mData.terms.length) {
    memHtml += "<div style='margin-top:8px'>";
    for (const term of mData.terms) {
      const confused = term.confused_forms.length ? ` <span class="muted">(${escapeHtml(term.confused_forms.join("/"))} →)</span>` : "";
      memHtml += `<span class="chip">${confused} <b>${escapeHtml(term.term)}</b></span>`;
    }
    memHtml += "</div>";
  } else {
    memHtml += "<div class='muted' style='margin-top:6px'>아직 학습된 단어가 없습니다. 아래 전사문에서 틀린 단어를 고쳐 저장해 보세요!</div>";
  }
  document.getElementById("memoryBox").innerHTML = memHtml;

  let html = "";
  if (hoData.items.length) {
    html += "<h3>Handoff 목록 (외부 에이전트 인계)</h3>";
    for (const item of hoData.items) {
      const cls = item.action_tier === "commit_action" ? "tier3" : "tier2";
      html += `<div class="item">
        <span class="badge ${cls}">${item.action_tier}</span>
        <span class="muted">대상: ${item.target_agent} · 상태: ${item.delivery_status} · 승인: ${item.approval_state}</span>
        <div>${escapeHtml(item.instruction)}</div>
        ${item.result_summary ? `<div class="status">${escapeHtml(item.result_summary)}</div>` : ""}
        ${item.action_tier === "proactive_prep" ? `<div class="row">
          <button id="prepbtn_${item.handoff_id}" onclick="runPrepNow('${item.handoff_id}')">🔍 Claude로 지금 조사하기</button>
        </div>` : ""}
        ${item.approval_state === "pending" ? `<div class="row">
          <button onclick="decide('${item.handoff_id}', true)">✅ 원탭 승인</button>
          <button class="secondary" onclick="decide('${item.handoff_id}', false)">거절</button>
        </div>` : ""}
      </div>`;
    }
  }
  if (tData.items.length) {
    html += "<h3 style='margin-top:16px'>최근 전사 기록 (수정하면 음성 메모리에 자동 학습됨)</h3>";
    for (const row of tData.items) {
      const tr = row.transcript;
      html += `<div class="item">
        <span class="badge ${tr.has_self_speech ? "ok" : "warn"}">${tr.has_self_speech ? "내 목소리 확인됨" : "타인/미확인"}</span>
        <span class="muted">${tr.kind} · ${tr.stt_engine}</span>
        <textarea id="edit_${tr.transcript_id}">${escapeHtml(tr.full_text)}</textarea>
        <div id="audio_${tr.transcript_id}"></div>
        <div class="row">
          <button onclick="playChunkAudio('${tr.chunk_id}', '${tr.transcript_id}')">▶️ 녹음 듣기</button>
          <button class="success" onclick="calibrate('${tr.transcript_id}', true)">✅ 수정 저장 + 내 목소리 맞음</button>
          <button class="secondary" onclick="calibrate('${tr.transcript_id}', null)">📝 글자만 교정 학습</button>
          <button class="secondary" onclick="calibrate('${tr.transcript_id}', false)">👤 남의 목소리</button>
          <button class="secondary" onclick="retranscribe('${tr.transcript_id}')">🧠 메모리로 다시 전사</button>
        </div>
        <div id="msg_${tr.transcript_id}" class="muted" style="margin-top:6px"></div>
      </div>`;
    }
  }
  document.getElementById("resultsBox").innerHTML = html || "<span class='muted'>아직 기록이 없습니다.</span>";
}

refreshAll();
</script>
</body>
</html>
"""
