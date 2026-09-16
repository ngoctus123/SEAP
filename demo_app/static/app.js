function updateEngineStatusUI(data, elements = null) {
  const getEl = (id) => (typeof document !== 'undefined' ? document.getElementById(id) : null);
  const indicator = (elements && elements.headerStatusIndicator) || getEl('headerStatusIndicator');
  const text = (elements && elements.headerStatusText) || getEl('headerStatusText');
  const badge = (elements && elements.engineModeBadge) || getEl('engineModeBadge');
  const title = (elements && elements.engineNoticeTitle) || getEl('engineNoticeTitle');
  const desc = (elements && elements.engineNoticeDesc) || getEl('engineNoticeDesc');

  if (!data) return;

  if (data.groq_verified === true) {
    // Trạng thái 3: Đã xác minh — Chỉ trạng thái này mới hiển thị "Sẵn sàng"
    if (indicator) indicator.className = 'status-indicator live';
    if (text) text.textContent = 'Live Cloud Engine Sẵn sàng';

    if (badge) {
      badge.textContent = 'SẴN SÀNG';
      badge.className = 'notice-badge live';
    }
    if (title) title.innerHTML = '<strong>Chế độ:</strong> Whisper Large-v3-Turbo (Groq Cloud) — Sẵn sàng';
    if (desc) desc.textContent = 'Máy chủ đã cấu hình và xác minh kết nối GROQ_API_KEY thành công. Sẵn sàng xử lý các tệp âm thanh tải lên và thu âm trực tiếp.';
  } else if (data.groq_configured) {
    // Trạng thái 2: Đã cấu hình nhưng chưa xác minh — Bảo đảm tuyệt đối không báo sẵn sàng
    if (indicator) indicator.className = 'status-indicator configured';
    if (text) text.textContent = 'Đã cấu hình (Chưa xác minh)';

    if (badge) {
      badge.textContent = 'CHƯA XÁC MINH';
      badge.className = 'notice-badge configured';
    }
    if (title) title.innerHTML = '<strong>Chế độ:</strong> Live Cloud Engine (Chưa xác minh)';
    if (desc) desc.textContent = 'Máy chủ đã ghi nhận biến môi trường GROQ_API_KEY nhưng kết nối dịch vụ chưa được xác minh trực tiếp. Hệ thống chưa xác minh kết nối.';
  } else {
    // Trạng thái 1: Chưa cấu hình — Chế độ mô phỏng đối chứng
    if (indicator) indicator.className = 'status-indicator simulation';
    if (text) text.textContent = 'Chưa cấu hình (Mô phỏng)';

    if (badge) {
      badge.textContent = 'MÔ PHỎNG / FIXTURE';
      badge.className = 'notice-badge simulation';
    }
    if (title) title.innerHTML = '<strong>Chế độ:</strong> Mẫu Thử Nghiệm Đối Chứng (Benchmark Fixture)';
    if (desc) desc.textContent = 'Backend chưa cấu hình GROQ_API_KEY. Để bảo đảm tính trung thực khoa học, hệ thống vô hiệu hóa việc tạo transcript giả lập cho file người dùng tải lên. Bạn có thể kiểm chứng luồng xử lý qua Mẫu Đối Chứng SEAP Intro.';
  }
}

if (typeof document !== 'undefined') {
  document.addEventListener('DOMContentLoaded', () => {
  // DOM Elements
  const tabBtns = document.querySelectorAll('.tab-btn');
  const tabContents = document.querySelectorAll('.tab-content');
  
  const headerStatusIndicator = document.getElementById('headerStatusIndicator');
  const headerStatusText = document.getElementById('headerStatusText');
  const engineNoticeBanner = document.getElementById('engineNoticeBanner');
  const engineModeBadge = document.getElementById('engineModeBadge');
  const engineNoticeTitle = document.getElementById('engineNoticeTitle');
  const engineNoticeDesc = document.getElementById('engineNoticeDesc');

  const dropZone = document.getElementById('dropZone');
  const audioFileInput = document.getElementById('audioFileInput');
  const fileSelectedInfo = document.getElementById('fileSelectedInfo');
  const selectedFileName = document.getElementById('selectedFileName');
  const selectedFileSize = document.getElementById('selectedFileSize');
  const removeFileBtn = document.getElementById('removeFileBtn');
  
  const micRecordBtn = document.getElementById('micRecordBtn');
  const micPulsingRing = document.getElementById('micPulsingRing');
  const micStatusText = document.getElementById('micStatusText');
  const micTimer = document.getElementById('micTimer');
  const micPreviewWrapper = document.getElementById('micPreviewWrapper');
  const micAudioPreview = document.getElementById('micAudioPreview');

  const loadFixtureBtn = document.getElementById('loadFixtureBtn');
  const fixtureAudioPreview = document.getElementById('fixtureAudioPreview');
  const cloudAsrConsentCheck = document.getElementById('cloudAsrConsentCheck');

  const runInferenceBtn = document.getElementById('runInferenceBtn');
  const loadingProgress = document.getElementById('loadingProgress');
  const progressStatusTitle = document.getElementById('progressStatusTitle');
  const resultsWrapper = document.getElementById('resultsWrapper');

  // Metrics Elements
  const resModelName = document.getElementById('resModelName');
  const resLatency = document.getElementById('resLatency');
  const resProviderBadge = document.getElementById('resProviderBadge');
  const resDuration = document.getElementById('resDuration');
  const resWordCount = document.getElementById('resWordCount');
  const resWpm = document.getElementById('resWpm');

  // Results Elements
  const mainAudioPlayer = document.getElementById('mainAudioPlayer');
  const interactiveTranscript = document.getElementById('interactiveTranscript');
  const segmentsTableBody = document.getElementById('segmentsTableBody');
  const rawJsonCode = document.getElementById('rawJsonCode');
  const copyJsonBtn = document.getElementById('copyJsonBtn');
  const downloadJsonBtn = document.getElementById('downloadJsonBtn');

  // State
  let currentFile = null;
  let isFixtureSelected = false;
  let currentCaptureMetadata = { client_metadata_provided: false };
  let recordedBlob = null;
  let mediaRecorder = null;
  let audioChunks = [];
  let recordTimerInterval = null;
  let recordSeconds = 0;
  let isRecording = false;
  let currentRawJson = null;

  // G0.7 Security Migration: Remove previously saved API key from localStorage
  // strictly removes only 'seap_groq_api_key' without affecting any other keys.
  if (localStorage.getItem('seap_groq_api_key') !== null) {
    localStorage.removeItem('seap_groq_api_key');
    console.info('[Security Migration] Removed deprecated seap_groq_api_key from localStorage.');
  }

  // Check Backend Engine Status on Load
  checkEngineStatus();

  async function checkEngineStatus() {
    try {
      const res = await fetch('/api/status');
      if (res.ok) {
        const data = await res.json();
        updateEngineStatusUI(data);
      } else {
        headerStatusText.textContent = 'Lỗi kết nối Backend';
        headerStatusIndicator.className = 'status-indicator offline';
      }
    } catch (err) {
      console.warn('Cannot fetch engine status:', err);
      headerStatusText.textContent = 'Không có kết nối';
      headerStatusIndicator.className = 'status-indicator offline';
    }
  }

  // updateEngineStatusUI is defined at module level and available globally


  // Tab Switching
  tabBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      tabBtns.forEach(b => b.classList.remove('active'));
      tabContents.forEach(c => c.classList.remove('active'));
      btn.classList.add('active');
      const targetId = btn.getAttribute('data-tab');
      const targetEl = document.getElementById(targetId);
      if (targetEl) targetEl.classList.add('active');
    });
  });

  // File Drag & Drop
  dropZone.addEventListener('click', () => audioFileInput.click());

  dropZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropZone.classList.add('dragover');
  });

  dropZone.addEventListener('dragleave', () => {
    dropZone.classList.remove('dragover');
  });

  dropZone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropZone.classList.remove('dragover');
    if (e.dataTransfer.files.length > 0) {
      handleFileSelected(e.dataTransfer.files[0], false);
    }
  });

  audioFileInput.addEventListener('change', (e) => {
    if (e.target.files.length > 0) {
      handleFileSelected(e.target.files[0], false);
    }
  });

  function handleFileSelected(file, isFixture = false) {
    currentFile = file;
    isFixtureSelected = isFixture;
    currentCaptureMetadata = { client_metadata_provided: false };
    recordedBlob = null;
    selectedFileName.textContent = file.name + (isFixture ? ' [MẪU ĐỐI CHỨNG]' : '');
    selectedFileSize.textContent = `(${formatBytes(file.size)})`;
    fileSelectedInfo.classList.remove('hidden');
    dropZone.classList.add('hidden');
  }

  removeFileBtn.addEventListener('click', () => {
    currentFile = null;
    isFixtureSelected = false;
    currentCaptureMetadata = { client_metadata_provided: false };
    audioFileInput.value = '';
    fileSelectedInfo.classList.add('hidden');
    dropZone.classList.remove('hidden');
  });

  // Load Benchmark Fixture
  if (loadFixtureBtn) {
    loadFixtureBtn.addEventListener('click', async () => {
      try {
        loadFixtureBtn.disabled = true;
        loadFixtureBtn.textContent = '⏳ Đang nạp...';
        const res = await fetch('/static/fixtures/seap_intro_fixture.wav');
        if (!res.ok) throw new Error('Không tải được audio fixture từ static/fixtures/');
        const blob = await res.blob();
        const fixtureFile = new File([blob], 'seap_intro_fixture.wav', { type: 'audio/wav' });
        handleFileSelected(fixtureFile, true);
        // Switch back to upload view to show selected file
        tabBtns.forEach(b => b.classList.remove('active'));
        tabContents.forEach(c => c.classList.remove('active'));
        const uploadTabBtn = document.querySelector('[data-tab="upload-tab"]');
        if (uploadTabBtn) uploadTabBtn.classList.add('active');
        const uploadTab = document.getElementById('upload-tab');
        if (uploadTab) uploadTab.classList.add('active');
        loadFixtureBtn.textContent = '✅ Đã nạp mẫu!';
        setTimeout(() => {
          loadFixtureBtn.disabled = false;
          loadFixtureBtn.textContent = '▶️ Nạp Mẫu Đối Chứng Này';
        }, 1500);
      } catch (err) {
        alert('Lỗi nạp fixture: ' + err.message);
        loadFixtureBtn.disabled = false;
        loadFixtureBtn.textContent = '▶️ Nạp Mẫu Đối Chứng Này';
      }
    });
  }

  // G0.6 Microphone Recording with Correct MIME Detection
  micRecordBtn.addEventListener('click', async () => {
    if (!isRecording) {
      startRecording();
    } else {
      stopRecording();
    }
  });

  async function startRecording() {
    try {
      const requestedConstraints = { audio: true };
      const stream = await navigator.mediaDevices.getUserMedia(requestedConstraints);
      audioChunks = [];

      // Extract client capture metadata from active media stream tracks
      const audioTrack = stream.getAudioTracks()[0];
      const trackSettings = audioTrack && typeof audioTrack.getSettings === 'function' ? audioTrack.getSettings() : {};

      // Detect genuine supported browser recording MIME type
      let selectedMime = '';
      if (typeof MediaRecorder !== 'undefined' && typeof MediaRecorder.isTypeSupported === 'function') {
        const candidates = [
          'audio/webm;codecs=opus',
          'audio/webm',
          'audio/ogg;codecs=opus',
          'audio/mp4'
        ];
        for (const mime of candidates) {
          if (MediaRecorder.isTypeSupported(mime)) {
            selectedMime = mime;
            break;
          }
        }
      }

      const recorderOptions = selectedMime ? { mimeType: selectedMime } : {};
      mediaRecorder = new MediaRecorder(stream, recorderOptions);
      const actualMime = mediaRecorder.mimeType || selectedMime || null;

      currentCaptureMetadata = {
        client_metadata_provided: true,
        device_label: audioTrack ? (audioTrack.label || null) : null,
        sample_rate: trackSettings.sampleRate ?? null,
        channel_count: trackSettings.channelCount ?? null,
        echo_cancellation: trackSettings.echoCancellation ?? null,
        noise_suppression: trackSettings.noiseSuppression ?? null,
        auto_gain_control: trackSettings.autoGainControl ?? null,
        requested_constraints: requestedConstraints,
        actual_mime_type: actualMime,
        client_user_agent: navigator.userAgent
      };
      
      mediaRecorder.ondataavailable = (e) => {
        if (e.data.size > 0) {
          audioChunks.push(e.data);
        }
      };

      mediaRecorder.onstop = () => {
        recordedBlob = new Blob(audioChunks, actualMime ? { type: actualMime } : {});
        const ext = resolveRecordingExtension(actualMime);
        const fileOpts = actualMime ? { type: actualMime } : {};
        currentFile = new File([recordedBlob], `live_recording_${Date.now()}.${ext}`, fileOpts);
        isFixtureSelected = false;
        const audioUrl = URL.createObjectURL(recordedBlob);
        micAudioPreview.src = audioUrl;
        micPreviewWrapper.classList.remove('hidden');
        micStatusText.textContent = `✅ Đã ghi âm xong (${actualMime || 'unknown format'})! Bạn có thể nghe lại hoặc bấm nút Gửi bên dưới`;
      };

      mediaRecorder.start();
      isRecording = true;
      micPulsingRing.classList.add('recording');
      micStatusText.textContent = '🔴 Đang ghi âm... Nhấn lại để Dừng';
      micTimer.classList.remove('hidden');
      recordSeconds = 0;
      micTimer.textContent = '00:00';
      recordTimerInterval = setInterval(() => {
        recordSeconds++;
        const mins = String(Math.floor(recordSeconds / 60)).padStart(2, '0');
        const secs = String(recordSeconds % 60).padStart(2, '0');
        micTimer.textContent = `${mins}:${secs}`;
      }, 1000);
    } catch (err) {
      alert('Không thể truy cập Microphone. Vui lòng cấp quyền micro trên trình duyệt.');
      console.error(err);
    }
  }

  function stopRecording() {
    if (mediaRecorder && isRecording) {
      mediaRecorder.stop();
      mediaRecorder.stream.getTracks().forEach(track => track.stop());
      clearInterval(recordTimerInterval);
      isRecording = false;
      micPulsingRing.classList.remove('recording');
    }
  }

  // G0.4 File Request Snapshot & Run Inference
  runInferenceBtn.addEventListener('click', async () => {
    if (!currentFile) {
      alert('Vui lòng chọn hoặc ghi âm một tệp âm thanh trước khi gửi!');
      return;
    }

    // Snapshot the file at submit time to prevent race conditions or mismatched file if changed in-flight
    const fileToSubmit = currentFile;
    const isFixture = isFixtureSelected;

    // Lock UI controls while inference request is in-flight
    loadingProgress.classList.remove('hidden');
    resultsWrapper.classList.add('hidden');
    runInferenceBtn.disabled = true;
    audioFileInput.disabled = true;
    removeFileBtn.disabled = true;
    micRecordBtn.disabled = true;

    const formData = appendTranscribeFields(new FormData(), {
      file: fileToSubmit,
      isFixture: isFixture,
      cloudAsrConsent: Boolean(cloudAsrConsentCheck && cloudAsrConsentCheck.checked),
      captureMetadata: currentCaptureMetadata
    });

    try {
      progressStatusTitle.textContent = isFixture
        ? 'Đang tải dữ liệu Mẫu Đối Chứng SEAP Intro...'
        : 'Đang chuẩn hoá và kiểm định chất lượng âm thanh...';

      const response = await fetch('/api/transcribe', {
        method: 'POST',
        body: formData
      });

      if (!response.ok) {
        const errData = await response.json().catch(() => ({ error: 'Lỗi máy chủ (' + response.status + ')' }));
        if (errData.code === 'AUDIO_QA_REJECTED') {
          const issuesList = (errData.quality_report && errData.quality_report.issues) ? errData.quality_report.issues.join(', ') : 'N/A';
          alert(`[AUDIO QA GATE - TỪ CHỐI ÂM THANH]\n\nCổng kiểm định chất lượng âm thanh SEAP đã từ chối tệp âm thanh này và ngắt luồng trước khi gửi đến model ASR.\n\nLý do: ${issuesList}\nSố lượt gọi adapter/model: ${errData.adapter_calls}\nChi tiết: ${errData.error}`);
        } else if (errData.code === 'LIVE_ASR_UNAUTHORIZED') {
          alert(`[CHƯA CẤP QUYỀN ĐỒNG THUẬN ASR]\n\n${errData.error}\n\nVui lòng tích chọn ô "Cho phép gửi âm thanh tới dịch vụ ASR đám mây" trước khi gửi.`);
        } else if (errData.code === 'BUDGET_EXHAUSTED') {
          alert(`[NGÂN SÁCH ASR ĐÃ HẾT]\n\n${errData.error}`);
        } else if (errData.code === 'LIVE_ASR_KEY_MISSING') {
          alert(`[THÔNG BÁO TRUNG THỰC NCKH]\n\n${errData.error}`);
        } else {
          alert(`Lỗi: ${errData.error || 'Lỗi khi gọi API'}`);
        }
        return;
      }

      const data = await response.json();
      currentRawJson = data;

      // Pass the snapshotted fileToSubmit to renderResults
      renderResults(data, fileToSubmit);
    } catch (error) {
      alert(`Đã xảy ra lỗi: ${error.message}`);
      console.error(error);
    } finally {
      loadingProgress.classList.add('hidden');
      runInferenceBtn.disabled = false;
      audioFileInput.disabled = false;
      removeFileBtn.disabled = false;
      micRecordBtn.disabled = false;
    }
  });

  // G0.5 Safe Transcript Rendering (Zero HTML injection)
  function renderResults(data, audioFile) {
    // 1. Metrics Banner
    resModelName.textContent = data.model || 'whisper-large-v3-turbo';
    
    // Invariant: Never present fake provider latency for simulation
    if (data.is_simulation) {
      resLatency.textContent = 'Không áp dụng (Mô phỏng)';
      resLatency.className = 'metric-value badge badge-purple';
    } else if (data.provider_round_trip_ms !== null && data.provider_round_trip_ms !== undefined) {
      resLatency.textContent = `⚡ ${data.provider_round_trip_ms} ms (${(data.provider_round_trip_ms / 1000).toFixed(2)}s)`;
      resLatency.className = 'metric-value badge badge-green';
    } else {
      resLatency.textContent = 'N/A';
      resLatency.className = 'metric-value badge';
    }

    if (resProviderBadge) {
      resProviderBadge.textContent = data.is_simulation ? 'MẪU FIXTURE ĐỐI CHỨNG' : 'LIVE GROQ CLOUD';
      resProviderBadge.className = data.is_simulation ? 'metric-value badge badge-purple' : 'metric-value badge badge-green';
    }

    resDuration.textContent = `⏱️ ${data.duration_sec}s`;
    resWordCount.textContent = `📝 ${data.word_count} từ`;
    resWpm.textContent = `🎯 ${data.wpm} WPM`;

    // 1b. Audio QA & Provenance Information
    const qa = data.quality_report;
    const prov = data.provenance;
    const qaBadge = document.getElementById('resQaStatusBadge');
    const qaIssues = document.getElementById('resQaIssuesText');
    const snrVal = document.getElementById('resSnrVal');
    const clipVal = document.getElementById('resClippingVal');
    const speechVal = document.getElementById('resSpeechRatioVal');
    const callsVal = document.getElementById('resAdapterCallsVal');
    const canonHash = document.getElementById('resCanonicalHash');
    const metaStatus = document.getElementById('resCaptureMetaStatus');

    if (qa) {
      const status = qa.quality_status || (qa.is_valid ? 'PASS' : 'REJECT');
      if (qaBadge) {
        qaBadge.textContent = status;
        qaBadge.className = status === 'PASS' ? 'badge badge-green' : (status === 'WARN' ? 'badge badge-yellow' : 'badge badge-red');
      }
      if (qaIssues) {
        qaIssues.textContent = (qa.issues && qa.issues.length > 0) ? `(Cảnh báo: ${qa.issues.join(', ')})` : '(Đạt chuẩn chất lượng)';
      }
      if (snrVal) snrVal.textContent = qa.estimated_snr_db !== null ? `${qa.estimated_snr_db} dB` : 'N/A';
      if (clipVal) clipVal.textContent = `${((qa.global_clipping_ratio || 0.0) * 100).toFixed(2)}%`;
      if (speechVal) speechVal.textContent = `${((qa.speech_ratio || 1.0) * 100).toFixed(1)}%`;
    }
    if (callsVal) callsVal.textContent = String(data.adapter_calls !== undefined ? data.adapter_calls : (data.is_simulation ? 0 : 1));
    if (canonHash && prov) canonHash.textContent = prov.canonical_sha256 || 'N/A';
    if (metaStatus) {
      metaStatus.textContent = (data.audio_capture_metadata && data.audio_capture_metadata.client_metadata_provided)
        ? `Đã ghi nhận (${data.audio_capture_metadata.device_label || 'Mic'})`
        : 'Không cung cấp (Mặc định)';
    }


    // 2. Audio Player (using snapshotted audio file)
    const audioUrl = URL.createObjectURL(audioFile);
    mainAudioPlayer.src = audioUrl;

    // 3. Interactive Transcript (Safe textContent)
    interactiveTranscript.innerHTML = '';
    const segments = data.segments || [];
    
    if (segments.length === 0 && data.text) {
      interactiveTranscript.textContent = data.text;
    } else {
      segments.forEach((seg, idx) => {
        const span = document.createElement('span');
        span.className = 'transcript-segment';
        span.id = `seg-span-${idx}`;
        span.dataset.start = seg.start;
        span.dataset.end = seg.end;
        // Strict textContent prevents any markup execution
        span.textContent = seg.text + ' ';
        
        span.addEventListener('click', () => {
          mainAudioPlayer.currentTime = seg.start;
          mainAudioPlayer.play();
        });
        interactiveTranscript.appendChild(span);
      });
    }

    // 4. Segments Table (Safe DOM nodes with textContent, no innerHTML for text)
    segmentsTableBody.innerHTML = '';
    segments.forEach((seg, idx) => {
      const tr = document.createElement('tr');
      tr.id = `seg-row-${idx}`;
      
      const duration = (seg.end - seg.start).toFixed(2);
      const startFormatted = formatTime(seg.start);
      const endFormatted = formatTime(seg.end);

      // Col 1: Index
      const tdIdx = document.createElement('td');
      const idxStrong = document.createElement('strong');
      idxStrong.textContent = `#${idx + 1}`;
      tdIdx.appendChild(idxStrong);

      // Col 2: Time badge
      const tdTime = document.createElement('td');
      const timeBadge = document.createElement('span');
      timeBadge.className = 'time-badge';
      timeBadge.textContent = `${startFormatted} ➔ ${endFormatted}`;
      tdTime.appendChild(timeBadge);

      // Col 3: Duration
      const tdDur = document.createElement('td');
      tdDur.textContent = `${duration}s`;

      // Col 4: Segment text (CRITICAL G0.5: textContent strictly prevents XSS/markup execution)
      const tdText = document.createElement('td');
      tdText.className = 'segment-text-content';
      tdText.textContent = seg.text;

      // Col 5: Play button
      const tdPlay = document.createElement('td');
      const playBtn = document.createElement('button');
      playBtn.type = 'button';
      playBtn.className = 'btn-play-seg';
      playBtn.textContent = '🔊 Nghe';
      playBtn.addEventListener('click', () => {
        mainAudioPlayer.currentTime = seg.start;
        mainAudioPlayer.play();
      });
      tdPlay.appendChild(playBtn);

      tr.appendChild(tdIdx);
      tr.appendChild(tdTime);
      tr.appendChild(tdDur);
      tr.appendChild(tdText);
      tr.appendChild(tdPlay);

      segmentsTableBody.appendChild(tr);
    });

    // Audio Playback Sync
    mainAudioPlayer.ontimeupdate = () => {
      const curTime = mainAudioPlayer.currentTime;
      segments.forEach((seg, idx) => {
        const span = document.getElementById(`seg-span-${idx}`);
        const row = document.getElementById(`seg-row-${idx}`);
        if (curTime >= seg.start && curTime <= seg.end) {
          if (span) span.classList.add('active-playing');
          if (row) row.style.backgroundColor = '#FEF08A';
        } else {
          if (span) span.classList.remove('active-playing');
          if (row) row.style.backgroundColor = '';
        }
      });
    };

    // 5. Raw JSON Inspector
    rawJsonCode.textContent = JSON.stringify(data.raw_json || data, null, 2);

    resultsWrapper.classList.remove('hidden');
    resultsWrapper.scrollIntoView({ behavior: 'smooth' });
  }

  // Copy JSON
  copyJsonBtn.addEventListener('click', () => {
    if (currentRawJson) {
      navigator.clipboard.writeText(JSON.stringify(currentRawJson, null, 2));
      const origText = copyJsonBtn.textContent;
      copyJsonBtn.textContent = '✅ Đã chép!';
      setTimeout(() => copyJsonBtn.textContent = origText, 2000);
    }
  });

  // Download JSON
  downloadJsonBtn.addEventListener('click', () => {
    if (currentRawJson) {
      const blob = new Blob([JSON.stringify(currentRawJson, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `whisper_turbo_result_${Date.now()}.json`;
      a.click();
      URL.revokeObjectURL(url);
    }
  });

  // Helpers
  function formatBytes(bytes, decimals = 1) {
    if (bytes === 0) return '0 Bytes';
    const k = 1024;
    const dm = decimals < 0 ? 0 : decimals;
    const sizes = ['Bytes', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
  }

  function formatTime(seconds) {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    const ms = Math.floor((seconds % 1) * 100);
    return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${String(ms).padStart(2, '0')}`;
  }
});
}

function resolveRecordingExtension(actualMime) {
  const mimeForLogic = actualMime || '';
  return mimeForLogic.includes('ogg') ? 'ogg'
    : mimeForLogic.includes('mp4') ? 'mp4'
    : mimeForLogic.includes('webm') ? 'webm'
    : 'bin';
}

function appendTranscribeFields(formData, { file = null, isFixture = false, cloudAsrConsent = false, captureMetadata = null } = {}) {
  if (file) {
    if (typeof formData.append === 'function') {
      if (file.name) {
        formData.append('file', file, file.name);
      } else {
        formData.append('file', file);
      }
    }
  }
  if (isFixture) {
    formData.append('is_fixture', 'true');
  }
  formData.append('cloud_asr_consent', (cloudAsrConsent === true || cloudAsrConsent === 'true') ? 'true' : 'false');
  formData.append(
    'audio_capture_metadata',
    typeof captureMetadata === 'string' ? captureMetadata : JSON.stringify(captureMetadata || { client_metadata_provided: false })
  );
  return formData;
}

function serializeTranscribeRequest(options = {}) {
  const mockFormData = {
    _fields: {},
    append: function(k, v, filename) {
      if (k === 'file') {
        this._fields[k] = { name: (v && v.name) || filename || 'file.wav', size: v && v.size, type: v && v.type };
      } else {
        this._fields[k] = v;
      }
    }
  };
  appendTranscribeFields(mockFormData, options);
  return mockFormData._fields;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { updateEngineStatusUI, resolveRecordingExtension, appendTranscribeFields, serializeTranscribeRequest };
}
if (typeof window !== 'undefined') {
  window.updateEngineStatusUI = updateEngineStatusUI;
  window.resolveRecordingExtension = resolveRecordingExtension;
  window.appendTranscribeFields = appendTranscribeFields;
  window.serializeTranscribeRequest = serializeTranscribeRequest;
}

