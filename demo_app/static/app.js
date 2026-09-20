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
  if (tabBtns && tabBtns.length > 0 && dropZone && audioFileInput && runInferenceBtn) {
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
  }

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

  // --------------------------------------------------------------------------
  // SEAP-AUDIO-VERIFY00-UI Dashboard Controller
  // --------------------------------------------------------------------------
  if (document.getElementById('caseSelector')) {
    initVerify00Dashboard();
  }

  function initVerify00Dashboard() {
    let currentCaseId = null;
    try {
      const urlParams = new URLSearchParams(window.location.search);
      currentCaseId = urlParams.get('case_id') || urlParams.get('case');
    } catch (e) {}
    let currentCaseData = null;
    let casesList = [];

    const audioState = {
      BEFORE: { file: null, blob: null, isFixture: false, isRecording: false, mediaRecorder: null, chunks: [] },
      AFTER: { file: null, blob: null, isFixture: false, isRecording: false, mediaRecorder: null, chunks: [] }
    };

    // DOM Elements - Case Nav
    const caseSelector = document.getElementById('caseSelector');
    const openNewCaseModalBtn = document.getElementById('openNewCaseModalBtn');
    const closeNewCaseModalBtn = document.getElementById('closeNewCaseModalBtn');
    const cancelNewCaseBtn = document.getElementById('cancelNewCaseBtn');
    const newCaseModal = document.getElementById('newCaseModal');
    const newCaseForm = document.getElementById('newCaseForm');
    const caseWorkflowStatusPill = document.getElementById('caseWorkflowStatusPill');

    // Section A Elements
    const caseIdBadge = document.getElementById('caseIdBadge');
    const speakerGroupBadge = document.getElementById('speakerGroupBadge');
    const intendedScriptDisplay = document.getElementById('intendedScriptDisplay');
    const targetSpansList = document.getElementById('targetSpansList');
    const cloudAsrConsentCheck = document.getElementById('cloudAsrConsentCheck');

    // Section B (BEFORE) Elements
    const beforeRunStatusTag = document.getElementById('beforeRunStatusTag');
    const beforeAudioPlayer = document.getElementById('beforeAudioPlayer');
    const beforeFileInput = document.getElementById('beforeFileInput');
    const beforeUploadBtn = document.getElementById('beforeUploadBtn');
    const beforeRecordBtn = document.getElementById('beforeRecordBtn');
    const beforeFixtureBtn = document.getElementById('beforeFixtureBtn');
    const beforeRetakeBtn = document.getElementById('beforeRetakeBtn');
    const beforeSelectedFileName = document.getElementById('beforeSelectedFileName');
    const runBeforeAsrBtn = document.getElementById('runBeforeAsrBtn');
    const beforeAsrProvenance = document.getElementById('beforeAsrProvenance');
    const beforeAsrText = document.getElementById('beforeAsrText');
    const beforeQaStatus = document.getElementById('beforeQaStatus');
    const beforeDuration = document.getElementById('beforeDuration');
    const beforeWordCount = document.getElementById('beforeWordCount');
    const beforeHvRevisionBadge = document.getElementById('beforeHvRevisionBadge');
    const beforeHumanTranscriptInput = document.getElementById('beforeHumanTranscriptInput');
    const beforeUncertainSpansList = document.getElementById('beforeUncertainSpansList');
    const addBeforeUncertainSpanBtn = document.getElementById('addBeforeUncertainSpanBtn');
    const beforeUnresolvedNotesList = document.getElementById('beforeUnresolvedNotesList');
    const addBeforeNoteBtn = document.getElementById('addBeforeNoteBtn');
    const saveBeforeHumanBtn = document.getElementById('saveBeforeHumanBtn');
    const newRevisionBeforeHumanBtn = document.getElementById('newRevisionBeforeHumanBtn');

    // Section C (Reviewer Assessment) Elements
    const feedbackRevisionBadge = document.getElementById('feedbackRevisionBadge');
    const feedbackToSpeakerInput = document.getElementById('feedbackToSpeakerInput');
    const reviewerAliasInput = document.getElementById('reviewerAliasInput');
    const saveFeedbackBtn = document.getElementById('saveFeedbackBtn');
    const newRevisionFeedbackBtn = document.getElementById('newRevisionFeedbackBtn');

    // Section D (AFTER) Elements
    const afterRunStatusTag = document.getElementById('afterRunStatusTag');
    const afterAudioPlayer = document.getElementById('afterAudioPlayer');
    const afterFileInput = document.getElementById('afterFileInput');
    const afterUploadBtn = document.getElementById('afterUploadBtn');
    const afterRecordBtn = document.getElementById('afterRecordBtn');
    const afterFixtureBtn = document.getElementById('afterFixtureBtn');
    const afterRetakeBtn = document.getElementById('afterRetakeBtn');
    const afterSelectedFileName = document.getElementById('afterSelectedFileName');
    const runAfterAsrBtn = document.getElementById('runAfterAsrBtn');
    const afterAsrProvenance = document.getElementById('afterAsrProvenance');
    const afterAsrText = document.getElementById('afterAsrText');
    const afterQaStatus = document.getElementById('afterQaStatus');
    const afterDuration = document.getElementById('afterDuration');
    const afterWordCount = document.getElementById('afterWordCount');
    const afterHvRevisionBadge = document.getElementById('afterHvRevisionBadge');
    const afterHumanTranscriptInput = document.getElementById('afterHumanTranscriptInput');
    const afterUncertainSpansList = document.getElementById('afterUncertainSpansList');
    const addAfterUncertainSpanBtn = document.getElementById('addAfterUncertainSpanBtn');
    const afterUnresolvedNotesList = document.getElementById('afterUnresolvedNotesList');
    const addAfterNoteBtn = document.getElementById('addAfterNoteBtn');
    const saveAfterHumanBtn = document.getElementById('saveAfterHumanBtn');
    const newRevisionAfterHumanBtn = document.getElementById('newRevisionAfterHumanBtn');

    // Section E (Comparison) Elements
    const generateComparisonBtn = document.getElementById('generateComparisonBtn');
    const comparisonEmptyNotice = document.getElementById('comparisonEmptyNotice');
    const comparisonContentBox = document.getElementById('comparisonContentBox');
    const compRevisionBadge = document.getElementById('compRevisionBadge');
    const compBeforeProvenanceBadge = document.getElementById('compBeforeProvenanceBadge');
    const compAfterProvenanceBadge = document.getElementById('compAfterProvenanceBadge');
    const compFeedbackProvenanceBadge = document.getElementById('compFeedbackProvenanceBadge');
    const compBeforeRunId = document.getElementById('compBeforeRunId');
    const compBeforeAsrText = document.getElementById('compBeforeAsrText');
    const compBeforeHumanText = document.getElementById('compBeforeHumanText');
    const compBeforeClassification = document.getElementById('compBeforeClassification');
    const compAfterRunId = document.getElementById('compAfterRunId');
    const compAfterAsrText = document.getElementById('compAfterAsrText');
    const compAfterHumanText = document.getElementById('compAfterHumanText');
    const compAfterStatus = document.getElementById('compAfterStatus');
    const targetSpansTableBody = document.getElementById('targetSpansTableBody');

    // Section F (CVD Advisory) Elements
    const cvdCandidatesList = document.getElementById('cvdCandidatesList');

    // Section G (Inspector) Elements
    const inspectorSegmentsTableBody = document.getElementById('inspectorSegmentsTableBody');
    const inspectorRawJsonCode = document.getElementById('inspectorRawJsonCode');
    const copyJsonBtn = document.getElementById('copyJsonBtn');

    // Stepper Items
    const stepperItems = document.querySelectorAll('.workflow-stepper .step-item');

    // Load Cases on Startup
    loadCases();

    async function loadCases() {
      try {
        const res = await fetch('/api/verify00/cases');
        if (!res.ok) throw new Error('Không thể tải danh sách ca kiểm chứng');
        const data = await res.json();
        casesList = data.cases || [];

        if (caseSelector) {
          caseSelector.innerHTML = '';
          if (casesList.length === 0) {
            const opt = document.createElement('option');
            opt.value = '';
            opt.textContent = '-- Chưa có ca nào. Hãy tạo ca mới --';
            caseSelector.appendChild(opt);
            return;
          }

          casesList.forEach(c => {
            const opt = document.createElement('option');
            opt.value = c.case_id;
            opt.textContent = `${c.case_id} (${c.workflow_status || 'NOT_STARTED'})`;
            caseSelector.appendChild(opt);
          });

          const targetCaseId = currentCaseId && casesList.some(c => c.case_id === currentCaseId)
            ? currentCaseId
            : casesList[0].case_id;

          caseSelector.value = targetCaseId;
          selectCase(targetCaseId);
        }
      } catch (err) {
        console.error('Error loading cases:', err);
      }
    }

    if (caseSelector) {
      caseSelector.addEventListener('change', (e) => {
        const selectedId = e.target.value;
        if (selectedId) selectCase(selectedId);
      });
    }

    async function selectCase(caseId) {
      currentCaseId = caseId;
      try {
        const res = await fetch(`/api/verify00/cases/${encodeURIComponent(caseId)}`);
        const jsonResp = await res.json();
        currentCaseData = jsonResp.case || jsonResp;
        renderCaseData(currentCaseData);
      } catch (err) {
        console.error('Error selecting case:', err);
      }
    }

    function setTextSafe(el, text) {
      if (el) {
        el.textContent = text != null ? String(text) : '';
      }
    }

    function renderCaseData(data) {
      if (!data) return;

      const manifest = data.manifest || {};
      const status = data.workflow_status || 'NOT_STARTED';

      setTextSafe(caseWorkflowStatusPill, status);
      if (caseWorkflowStatusPill) {
        caseWorkflowStatusPill.className = `badge-status ${status === 'COMPLETED' ? 'badge-green' : 'badge-amber'}`;
      }
      setTextSafe(caseIdBadge, `Mã ca: ${manifest.case_id || '--'}`);
      setTextSafe(speakerGroupBadge, `Nhóm: ${manifest.speaker_group || 'PILOT-A'}`);

      setTextSafe(intendedScriptDisplay, manifest.intended_script || '(Chưa có văn bản chuẩn)');
      renderTargetSpans(manifest.target_spans || []);

      const beforePhase = (data.phases && data.phases.BEFORE) || {};
      const afterPhase = (data.phases && data.phases.AFTER) || {};

      const beforeRun = beforePhase.run || (data.runs && data.runs.BEFORE);
      const beforeNorm = beforePhase.normalized_asr;
      const beforeHv = beforePhase.latest_human_verbatim || (beforePhase.human_verbatims && beforePhase.human_verbatims[beforePhase.human_verbatims.length - 1]) || (data.human_verbatims && data.human_verbatims.BEFORE);

      const afterRun = afterPhase.run || (data.runs && data.runs.AFTER);
      const afterNorm = afterPhase.normalized_asr;
      const afterHv = afterPhase.latest_human_verbatim || (afterPhase.human_verbatims && afterPhase.human_verbatims[afterPhase.human_verbatims.length - 1]) || (data.human_verbatims && data.human_verbatims.AFTER);

      const feedback = data.latest_feedback || (data.feedbacks && data.feedbacks[data.feedbacks.length - 1]) || data.reviewer_feedback;

      updateWorkflowStepper(status, {
        beforeRun,
        beforeHv,
        feedback,
        afterRun,
        afterHv,
        comparison: data.comparison
      });

      renderPhaseRun('BEFORE', beforeRun, beforeNorm);
      renderHumanVerbatim('BEFORE', beforeHv);

      renderReviewerAssessment(feedback);

      renderPhaseRun('AFTER', afterRun, afterNorm);
      renderHumanVerbatim('AFTER', afterHv);

      renderComparison(data.comparison);
      renderCvdAdvisory(data);
      renderInspector(data);
    }

    function renderTargetSpans(spans) {
      if (!targetSpansList) return;
      targetSpansList.innerHTML = '';
      if (!spans || spans.length === 0) {
        const emptyBadge = document.createElement('span');
        emptyBadge.className = 'badge badge-blue';
        emptyBadge.textContent = 'Chưa có từ khóa mục tiêu';
        targetSpansList.appendChild(emptyBadge);
        return;
      }
      spans.forEach(span => {
        const chip = document.createElement('span');
        chip.className = 'span-chip';
        chip.textContent = span;
        targetSpansList.appendChild(chip);
      });
    }

    function updateWorkflowStepper(status, ctx) {
      stepperItems.forEach(item => {
        const step = parseInt(item.getAttribute('data-step'), 10);
        item.classList.remove('active', 'completed');

        const hasBeforeRun = Boolean(ctx.beforeRun && ctx.beforeRun.run_id);
        const hasBeforeHv = Boolean(ctx.beforeHv && (ctx.beforeHv.transcript || ctx.beforeHv.verbatim_text));
        const hasFeedback = Boolean(ctx.feedback && (ctx.feedback.overall_classification || ctx.feedback.error_classification || ctx.feedback.classification));
        const hasAfterRun = Boolean(ctx.afterRun && ctx.afterRun.run_id);
        const hasAfterHv = Boolean(ctx.afterHv && (ctx.afterHv.transcript || ctx.afterHv.verbatim_text));
        const hasComparison = Boolean(ctx.comparison && ctx.comparison.before_run_id);

        if (step === 1) {
          item.classList.add('completed');
        } else if (step === 2) {
          if (hasBeforeRun && hasBeforeHv) item.classList.add('completed');
          else item.classList.add('active');
        } else if (step === 3) {
          if (hasFeedback) item.classList.add('completed');
          else if (hasBeforeRun && hasBeforeHv) item.classList.add('active');
        } else if (step === 4) {
          if (hasAfterRun && hasAfterHv) item.classList.add('completed');
          else if (hasFeedback) item.classList.add('active');
        } else if (step === 5) {
          if (hasComparison) item.classList.add('completed');
          else if (hasAfterRun && hasAfterHv) item.classList.add('active');
        }
      });
    }

    function renderPhaseRun(phase, runData, normData) {
      const isBefore = phase === 'BEFORE';
      const statusTag = isBefore ? beforeRunStatusTag : afterRunStatusTag;
      const player = isBefore ? beforeAudioPlayer : afterAudioPlayer;
      const provenanceTag = isBefore ? beforeAsrProvenance : afterAsrProvenance;
      const asrTextEl = isBefore ? beforeAsrText : afterAsrText;
      const qaStatusEl = isBefore ? beforeQaStatus : afterQaStatus;
      const durEl = isBefore ? beforeDuration : afterDuration;
      const wcEl = isBefore ? beforeWordCount : afterWordCount;
      const retakeBtn = isBefore ? beforeRetakeBtn : afterRetakeBtn;

      if (!runData || !runData.run_id) {
        setTextSafe(statusTag, 'Chưa có dữ liệu');
        setTextSafe(provenanceTag, '--');
        setTextSafe(asrTextEl, 'Chưa có kết quả nhận dạng.');
        setTextSafe(qaStatusEl, '--');
        setTextSafe(durEl, '0.0s');
        setTextSafe(wcEl, '0');
        if (retakeBtn) retakeBtn.classList.add('hidden');
        if (player) player.removeAttribute('src');
        return;
      }

      const phaseName = runData.phase || phase;
      setTextSafe(statusTag, `Đã chạy (${phaseName})`);
      const prov = runData.provider || (runData.is_simulated ? 'SIMULATED / FIXTURE' : (runData.provenance && runData.provenance.provider ? runData.provenance.provider.toUpperCase() : 'LIVE CLOUD'));
      setTextSafe(provenanceTag, prov);

      const resolvedText = (normData && normData.text) || runData.text || runData.asr_transcript || '(Transcript rỗng)';
      setTextSafe(asrTextEl, resolvedText);

      const qaStat = runData.audio_qa_status || 'PASS';
      setTextSafe(qaStatusEl, qaStat);

      const durVal = runData.duration_sec || runData.duration_seconds || (normData && normData.duration_sec) || 0;
      setTextSafe(durEl, `${Number(durVal).toFixed(1)}s`);

      const wcVal = runData.word_count || (normData && normData.word_count) || (resolvedText.split(/\s+/).filter(Boolean).length);
      setTextSafe(wcEl, String(wcVal));

      if (retakeBtn) retakeBtn.classList.remove('hidden');

      if (player && currentCaseId) {
        player.src = `/api/verify00/cases/${encodeURIComponent(currentCaseId)}/phases/${phase}/audio?t=${Date.now()}`;
      }
    }

    function renderHumanVerbatim(phase, hvData) {
      const isBefore = phase === 'BEFORE';
      const badge = isBefore ? beforeHvRevisionBadge : afterHvRevisionBadge;
      const input = isBefore ? beforeHumanTranscriptInput : afterHumanTranscriptInput;
      const spansList = isBefore ? beforeUncertainSpansList : afterUncertainSpansList;
      const notesList = isBefore ? beforeUnresolvedNotesList : afterUnresolvedNotesList;
      const newRevBtn = isBefore ? newRevisionBeforeHumanBtn : newRevisionAfterHumanBtn;

      if (spansList) spansList.innerHTML = '';
      if (notesList) notesList.innerHTML = '';

      if (!hvData) {
        setTextSafe(badge, 'Bản rà soát: R1');
        if (input) input.value = '';
        if (newRevBtn) newRevBtn.classList.add('hidden');
        return;
      }

      setTextSafe(badge, `Bản rà soát: R${hvData.revision || 1}`);
      if (input) input.value = hvData.transcript || hvData.verbatim_text || '';
      if (newRevBtn) newRevBtn.classList.remove('hidden');

      if (spansList && hvData.uncertain_spans && Array.isArray(hvData.uncertain_spans)) {
        hvData.uncertain_spans.forEach(s => addSpanRow(spansList, s));
      }

      if (notesList && hvData.unresolved_notes && Array.isArray(hvData.unresolved_notes)) {
        hvData.unresolved_notes.forEach(n => addNoteRow(notesList, n));
      }
    }

    function renderReviewerAssessment(fbData) {
      if (!fbData) {
        setTextSafe(feedbackRevisionBadge, 'Bản đánh giá: R1');
        if (feedbackToSpeakerInput) feedbackToSpeakerInput.value = '';
        if (reviewerAliasInput) reviewerAliasInput.value = 'Thẩm định viên 1';
        if (newRevisionFeedbackBtn) newRevisionFeedbackBtn.classList.add('hidden');
        return;
      }

      setTextSafe(feedbackRevisionBadge, `Bản đánh giá: R${fbData.revision || 1}`);
      if (feedbackToSpeakerInput) feedbackToSpeakerInput.value = fbData.feedback_to_speaker || '';
      if (reviewerAliasInput) reviewerAliasInput.value = fbData.reviewer_id_or_alias || fbData.reviewer_alias || 'Thẩm định viên 1';

      const cls = fbData.overall_classification || fbData.error_classification || fbData.classification;
      if (cls) {
        const radio = document.querySelector(`input[name="errorClassification"][value="${cls}"]`);
        if (radio) radio.checked = true;
      }
      if (newRevisionFeedbackBtn) newRevisionFeedbackBtn.classList.remove('hidden');
    }

    function renderComparison(comp) {
      if (!comparisonEmptyNotice || !comparisonContentBox) return;

      if (!comp || !comp.before_run_id) {
        comparisonEmptyNotice.classList.remove('hidden');
        comparisonContentBox.classList.add('hidden');
        return;
      }

      comparisonEmptyNotice.classList.add('hidden');
      comparisonContentBox.classList.remove('hidden');

      if (compRevisionBadge) {
        setTextSafe(compRevisionBadge, `Bản đối chứng: R${comp.revision || 1}`);
      }

      setTextSafe(compBeforeRunId, comp.before_run_id);
      setTextSafe(compBeforeAsrText, comp.before_asr || comp.before_asr_text || '--');
      setTextSafe(compBeforeHumanText, comp.before_human_verbatim || '--');
      setTextSafe(compBeforeClassification, comp.before_classification || comp.reviewer_classification || '--');

      if (compBeforeProvenanceBadge) {
        const bRev = comp.before_human_revision || 1;
        const bFile = comp.before_human_evidence_file || 'human_verbatim.json';
        setTextSafe(compBeforeProvenanceBadge, `Human: R${bRev} (${bFile})`);
      }

      setTextSafe(compAfterRunId, comp.after_run_id);
      setTextSafe(compAfterAsrText, comp.after_asr || comp.after_asr_text || '--');
      setTextSafe(compAfterHumanText, comp.after_human_verbatim || '--');
      setTextSafe(compAfterStatus, comp.paired_status || 'COMPLETED');

      if (compAfterProvenanceBadge) {
        const aRev = comp.after_human_revision || 1;
        const aFile = comp.after_human_evidence_file || 'human_verbatim.json';
        setTextSafe(compAfterProvenanceBadge, `Human: R${aRev} (${aFile})`);
      }

      if (compFeedbackProvenanceBadge) {
        const fbRev = comp.feedback_revision || 1;
        const fbFile = comp.feedback_evidence_file || 'reviewer_assessment.json';
        setTextSafe(compFeedbackProvenanceBadge, `Đánh giá: R${fbRev} (${fbFile})`);
      }

      if (targetSpansTableBody) {
        targetSpansTableBody.innerHTML = '';
        const tableData = comp.target_span_outcomes || comp.target_spans_table || [];

        if (tableData.length === 0) {
          const row = document.createElement('tr');
          const td = document.createElement('td');
          td.setAttribute('colspan', '6');
          td.className = 'text-center';
          td.textContent = 'Chưa có từ khóa mục tiêu để kiểm chứng tiến độ.';
          row.appendChild(td);
          targetSpansTableBody.appendChild(row);
          return;
        }

        tableData.forEach(item => {
          const tr = document.createElement('tr');

          const tdSpan = document.createElement('td');
          tdSpan.style.fontWeight = '600';
          tdSpan.textContent = item.target_span || item.span || '';
          tr.appendChild(tdSpan);

          const tdBHv = document.createElement('td');
          tdBHv.textContent = item.before_in_human ? '✅ Có' : '❌ Không';
          tr.appendChild(tdBHv);

          const tdBAsr = document.createElement('td');
          tdBAsr.textContent = item.before_in_asr ? '✅ Có' : '❌ Không';
          tr.appendChild(tdBAsr);

          const tdAHv = document.createElement('td');
          tdAHv.textContent = item.after_in_human ? '✅ Có' : '❌ Không';
          tr.appendChild(tdAHv);

          const tdAAsr = document.createElement('td');
          tdAAsr.textContent = item.after_in_asr ? '✅ Có' : '❌ Không';
          tr.appendChild(tdAAsr);

          const tdProg = document.createElement('td');
          const badgeProg = document.createElement('span');
          const improved = item.improved_in_after ?? item.improved;
          badgeProg.className = improved ? 'badge badge-green' : (item.after_in_human ? 'badge badge-blue' : 'badge badge-amber');
          badgeProg.textContent = improved ? 'TIẾN BỘ / ĐÃ KHẮC PHỤC' : (item.after_in_human ? 'ĐẠT / CHUẨN' : 'CHƯA ĐỔI / CẦN LUYỆN THÊM');
          tdProg.appendChild(badgeProg);
          tr.appendChild(tdProg);

          targetSpansTableBody.appendChild(tr);
        });
      }
    }

    function renderCvdAdvisory(data) {
      if (!cvdCandidatesList) return;
      cvdCandidatesList.innerHTML = '';
      const beforePhase = (data.phases && data.phases.BEFORE) || {};
      const cvd = beforePhase.cvd_result || data.cvd_result || {};
      const candidateItems = cvd.candidate_items || [];

      if (candidateItems.length > 0) {
        candidateItems.forEach(itemData => {
          const item = document.createElement('div');
          item.className = 'cvd-candidate-item';

          const info = document.createElement('div');
          info.className = 'cvd-candidate-info';

          const strong = document.createElement('strong');
          strong.textContent = itemData.token || itemData.span || '';
          info.appendChild(strong);

          const spanSub = document.createElement('span');
          spanSub.textContent = itemData.note || 'Mục kiểm tra phương ngữ / phát âm đặc thù (Khuyến nghị nghe lại)';
          info.appendChild(spanSub);

          const badge = document.createElement('span');
          badge.className = 'badge-shadow-mode';
          badge.textContent = 'ADVISORY ONLY';

          item.appendChild(info);
          item.appendChild(badge);
          cvdCandidatesList.appendChild(item);
        });
        return;
      }

      const manifest = data.manifest || {};
      const spans = manifest.target_spans || [];

      if (spans.length === 0) {
        const p = document.createElement('p');
        p.className = 'empty-hint';
        p.textContent = 'Không có từ khóa nghi vấn nào từ CVD trong ca thẩm định này.';
        cvdCandidatesList.appendChild(p);
        return;
      }

      spans.forEach(word => {
        const item = document.createElement('div');
        item.className = 'cvd-candidate-item';

        const info = document.createElement('div');
        info.className = 'cvd-candidate-info';

        const strong = document.createElement('strong');
        strong.textContent = word;
        info.appendChild(strong);

        const spanSub = document.createElement('span');
        spanSub.textContent = 'Mục kiểm tra phương ngữ / phát âm đặc thù (Khuyến nghị nghe lại)';
        info.appendChild(spanSub);

        const badge = document.createElement('span');
        badge.className = 'badge-shadow-mode';
        badge.textContent = 'ADVISORY ONLY';

        item.appendChild(info);
        item.appendChild(badge);
        cvdCandidatesList.appendChild(item);
      });
    }

    function renderInspector(data) {
      if (inspectorSegmentsTableBody) {
        inspectorSegmentsTableBody.innerHTML = '';
        const beforePhase = (data.phases && data.phases.BEFORE) || {};
        const segments = (beforePhase.normalized_asr && beforePhase.normalized_asr.segments) || (beforePhase.run && beforePhase.run.segments) || (data.runs && data.runs.BEFORE && data.runs.BEFORE.segments) || [];

        if (segments.length === 0) {
          const tr = document.createElement('tr');
          const td = document.createElement('td');
          td.setAttribute('colspan', '4');
          td.className = 'text-center';
          td.textContent = 'Chưa có dữ liệu segment từ mô hình.';
          tr.appendChild(td);
          inspectorSegmentsTableBody.appendChild(tr);
        } else {
          segments.forEach((seg, idx) => {
            const tr = document.createElement('tr');

            const tdIdx = document.createElement('td');
            tdIdx.textContent = String(idx + 1);
            tr.appendChild(tdIdx);

            const tdTime = document.createElement('td');
            tdTime.textContent = `${(seg.start || 0).toFixed(2)}s ➔ ${(seg.end || 0).toFixed(2)}s`;
            tr.appendChild(tdTime);

            const tdDur = document.createElement('td');
            tdDur.textContent = `${((seg.end || 0) - (seg.start || 0)).toFixed(2)}s`;
            tr.appendChild(tdDur);

            const tdText = document.createElement('td');
            tdText.textContent = seg.text || '';
            tr.appendChild(tdText);

            inspectorSegmentsTableBody.appendChild(tr);
          });
        }
      }

      if (inspectorRawJsonCode) {
        inspectorRawJsonCode.textContent = JSON.stringify(data, null, 2);
      }
    }

    function addSpanRow(container, initial = {}) {
      if (!container) return;
      const row = document.createElement('div');
      row.className = 'span-row';

      const inputText = document.createElement('input');
      inputText.type = 'text';
      inputText.className = 'span-input-text';
      inputText.placeholder = 'Đoạn từ nghi vấn';
      inputText.value = initial.span_text || initial.token || initial.span || '';

      const inputStart = document.createElement('input');
      inputStart.type = 'number';
      inputStart.step = '0.1';
      inputStart.className = 'span-input-time';
      inputStart.placeholder = 'Bắt đầu(s)';
      inputStart.value = initial.start_sec != null ? initial.start_sec : (initial.start != null ? initial.start : '');

      const inputEnd = document.createElement('input');
      inputEnd.type = 'number';
      inputEnd.step = '0.1';
      inputEnd.className = 'span-input-time';
      inputEnd.placeholder = 'Kết thúc(s)';
      inputEnd.value = initial.end_sec != null ? initial.end_sec : (initial.end != null ? initial.end : '');

      const inputReason = document.createElement('input');
      inputReason.type = 'text';
      inputReason.className = 'span-input-reason';
      inputReason.placeholder = 'Lý do chưa chắc chắn';
      inputReason.value = initial.reason || initial.human_note || initial.note || '';

      const removeBtn = document.createElement('button');
      removeBtn.type = 'button';
      removeBtn.className = 'btn-remove-row';
      removeBtn.textContent = '✕';
      removeBtn.addEventListener('click', () => row.remove());

      row.appendChild(inputText);
      row.appendChild(inputStart);
      row.appendChild(inputEnd);
      row.appendChild(inputReason);
      row.appendChild(removeBtn);

      container.appendChild(row);
    }

    function addNoteRow(container, noteText = '') {
      if (!container) return;
      const row = document.createElement('div');
      row.className = 'note-row';

      const input = document.createElement('input');
      input.type = 'text';
      input.className = 'note-input-text';
      input.placeholder = 'Ghi chú thẩm định chưa định vị thời gian...';
      input.value = typeof noteText === 'string' ? noteText : (noteText.note || '');

      const removeBtn = document.createElement('button');
      removeBtn.type = 'button';
      removeBtn.className = 'btn-remove-row';
      removeBtn.textContent = '✕';
      removeBtn.addEventListener('click', () => row.remove());

      row.appendChild(input);
      row.appendChild(removeBtn);
      container.appendChild(row);
    }

    if (addBeforeUncertainSpanBtn) addBeforeUncertainSpanBtn.addEventListener('click', () => addSpanRow(beforeUncertainSpansList));
    if (addAfterUncertainSpanBtn) addAfterUncertainSpanBtn.addEventListener('click', () => addSpanRow(afterUncertainSpansList));
    if (addBeforeNoteBtn) addBeforeNoteBtn.addEventListener('click', () => addNoteRow(beforeUnresolvedNotesList));
    if (addAfterNoteBtn) addAfterNoteBtn.addEventListener('click', () => addNoteRow(afterUnresolvedNotesList));

    function bindAudioControls(phase) {
      const isBefore = phase === 'BEFORE';
      const fileInput = isBefore ? beforeFileInput : afterFileInput;
      const uploadBtn = isBefore ? beforeUploadBtn : afterUploadBtn;
      const recordBtn = isBefore ? beforeRecordBtn : afterRecordBtn;
      const fixtureBtn = isBefore ? beforeFixtureBtn : afterFixtureBtn;
      const fileLabel = isBefore ? beforeSelectedFileName : afterSelectedFileName;
      const player = isBefore ? beforeAudioPlayer : afterAudioPlayer;
      const state = audioState[phase];

      if (uploadBtn && fileInput) {
        uploadBtn.addEventListener('click', () => fileInput.click());
        fileInput.addEventListener('change', (e) => {
          const file = e.target.files && e.target.files[0];
          if (file) {
            state.file = file;
            state.blob = null;
            state.isFixture = false;
            setTextSafe(fileLabel, `📁 Đã chọn: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`);
            if (player) player.src = URL.createObjectURL(file);
          }
        });
      }

      if (fixtureBtn) {
        fixtureBtn.addEventListener('click', () => {
          state.isFixture = true;
          state.file = null;
          state.blob = null;
          setTextSafe(fileLabel, '🎯 Sử dụng Benchmark Fixture đối chứng chuẩn SEAP');
          if (player) player.src = '/static/fixtures/seap_intro_fixture.wav';
        });
      }

      if (recordBtn) {
        recordBtn.addEventListener('click', async () => {
          if (!state.isRecording) {
            try {
              const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
              let selectedMime = 'audio/webm';
              if (typeof MediaRecorder !== 'undefined' && typeof MediaRecorder.isTypeSupported === 'function') {
                for (const mime of ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']) {
                  if (MediaRecorder.isTypeSupported(mime)) {
                    selectedMime = mime;
                    break;
                  }
                }
              }
              state.mediaRecorder = new MediaRecorder(stream, selectedMime ? { mimeType: selectedMime } : undefined);
              state.chunks = [];

              state.mediaRecorder.ondataavailable = (e) => {
                if (e.data.size > 0) state.chunks.push(e.data);
              };

              state.mediaRecorder.onstop = () => {
                const mime = state.mediaRecorder.mimeType || 'audio/webm';
                const ext = resolveRecordingExtension(mime);
                const blob = new Blob(state.chunks, { type: mime });
                state.blob = blob;
                state.file = new File([blob], `recording_${phase}.${ext}`, { type: mime });
                state.isFixture = false;
                setTextSafe(fileLabel, `🎙️ Bản thu mic (${(blob.size / 1024).toFixed(1)} KB)`);
                if (player) player.src = URL.createObjectURL(blob);
                stream.getTracks().forEach(t => t.stop());
              };

              state.mediaRecorder.start();
              state.isRecording = true;
              recordBtn.textContent = '⏹️ Dừng thu';
              recordBtn.className = 'btn btn-danger btn-sm';
            } catch (err) {
              console.error('Microphone error:', err);
              alert('Không thể truy cập Microphone: ' + err.message);
            }
          } else {
            if (state.mediaRecorder && state.mediaRecorder.state !== 'inactive') {
              state.mediaRecorder.stop();
            }
            state.isRecording = false;
            recordBtn.textContent = `🎙️ Thu mic Lần ${isBefore ? '1' : '2'}`;
            recordBtn.className = 'btn btn-secondary btn-sm';
          }
        });
      }
    }

    bindAudioControls('BEFORE');
    bindAudioControls('AFTER');

    async function executePhaseAsr(phase) {
      if (!currentCaseId) {
        alert('Vui lòng chọn hoặc tạo Ca thẩm định trước.');
        return;
      }

      const isBefore = phase === 'BEFORE';
      const state = audioState[phase];
      const btn = isBefore ? runBeforeAsrBtn : runAfterAsrBtn;
      const consent = cloudAsrConsentCheck ? cloudAsrConsentCheck.checked : false;

      if (btn) {
        btn.disabled = true;
        btn.textContent = `⏳ Đang xử lý nhận dạng ${phase}...`;
      }

      try {
        let res;
        if (state.file) {
          const fd = new FormData();
          fd.append('audio_file', state.file);
          fd.append('cloud_asr_consent', consent ? 'true' : 'false');
          fd.append('is_fixture', 'false');

          res = await fetch(`/api/verify00/cases/${encodeURIComponent(currentCaseId)}/phases/${phase}`, {
            method: 'POST',
            body: fd
          });
        } else {
          res = await fetch(`/api/verify00/cases/${encodeURIComponent(currentCaseId)}/phases/${phase}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              is_fixture: true,
              cloud_asr_consent: consent
            })
          });
        }

        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `Lỗi chạy ASR ${phase}`);
        }

        await selectCase(currentCaseId);
      } catch (err) {
        console.error(`Error running ASR for ${phase}:`, err);
        alert(`Lỗi nhận dạng: ${err.message}`);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = `⚡ Chạy Nhận dạng ASR Lần ${isBefore ? '1 (BEFORE)' : '2 (AFTER)'}`;
        }
      }
    }

    if (runBeforeAsrBtn) runBeforeAsrBtn.addEventListener('click', () => executePhaseAsr('BEFORE'));
    if (runAfterAsrBtn) runAfterAsrBtn.addEventListener('click', () => executePhaseAsr('AFTER'));

    function collectSpans(container) {
      if (!container) return [];
      const rows = container.querySelectorAll('.span-row');
      const spans = [];
      rows.forEach(r => {
        const text = r.querySelector('.span-input-text').value.trim();
        const start = parseFloat(r.querySelectorAll('.span-input-time')[0].value);
        const end = parseFloat(r.querySelectorAll('.span-input-time')[1].value);
        const reason = r.querySelector('.span-input-reason').value.trim();
        if (text) {
          spans.push({
            span_text: text,
            start_sec: isNaN(start) ? null : start,
            end_sec: isNaN(end) ? null : end,
            reason: reason || 'Chưa rõ âm'
          });
        }
      });
      return spans;
    }

    function collectNotes(container) {
      if (!container) return [];
      const rows = container.querySelectorAll('.note-row');
      const notes = [];
      rows.forEach(r => {
        const text = r.querySelector('.note-input-text').value.trim();
        if (text) notes.push(text);
      });
      return notes;
    }

    async function saveHumanVerbatim(phase, isNewRevision = false) {
      if (!currentCaseId) return;

      const isBefore = phase === 'BEFORE';
      const input = isBefore ? beforeHumanTranscriptInput : afterHumanTranscriptInput;
      const spansContainer = isBefore ? beforeUncertainSpansList : afterUncertainSpansList;
      const notesContainer = isBefore ? beforeUnresolvedNotesList : afterUnresolvedNotesList;

      const currentHv = currentCaseData && currentCaseData.human_verbatims && currentCaseData.human_verbatims[phase];
      const curRev = currentHv ? currentHv.revision : 1;
      const targetRev = isNewRevision ? curRev + 1 : curRev;

      const payload = {
        phase: phase,
        verbatim_text: input ? input.value.trim() : '',
        reviewer_alias: reviewerAliasInput ? reviewerAliasInput.value.trim() || 'Thẩm định viên 1' : 'Thẩm định viên 1',
        uncertain_spans: collectSpans(spansContainer),
        unresolved_notes: collectNotes(notesContainer),
        expected_revision: targetRev
      };

      try {
        const res = await fetch(`/api/verify00/cases/${encodeURIComponent(currentCaseId)}/human-verbatim`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });

        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Không thể lưu Human Verbatim');
        }

        await selectCase(currentCaseId);
        alert(`✅ Đã lưu Human Verbatim ${phase} (R${targetRev}) thành công!`);
      } catch (err) {
        console.error('Error saving Human Verbatim:', err);
        alert(`Lỗi: ${err.message}`);
      }
    }

    if (saveBeforeHumanBtn) saveBeforeHumanBtn.addEventListener('click', () => saveHumanVerbatim('BEFORE', false));
    if (newRevisionBeforeHumanBtn) newRevisionBeforeHumanBtn.addEventListener('click', () => saveHumanVerbatim('BEFORE', true));
    if (saveAfterHumanBtn) saveAfterHumanBtn.addEventListener('click', () => saveHumanVerbatim('AFTER', false));
    if (newRevisionAfterHumanBtn) newRevisionAfterHumanBtn.addEventListener('click', () => saveHumanVerbatim('AFTER', true));

    async function saveReviewerFeedback(isNewRevision = false) {
      if (!currentCaseId) return;

      const selectedRadio = document.querySelector('input[name="errorClassification"]:checked');
      const classification = selectedRadio ? selectedRadio.value : 'BOTH_POSSIBLE';
      const feedback = feedbackToSpeakerInput ? feedbackToSpeakerInput.value.trim() : '';
      const alias = reviewerAliasInput ? reviewerAliasInput.value.trim() || 'Thẩm định viên 1' : 'Thẩm định viên 1';

      const curRev = (currentCaseData && currentCaseData.reviewer_feedback && currentCaseData.reviewer_feedback.revision) || 1;
      const targetRev = isNewRevision ? curRev + 1 : curRev;

      const payload = {
        classification: classification,
        feedback_to_speaker: feedback,
        reviewer_alias: alias,
        expected_revision: targetRev
      };

      try {
        const res = await fetch(`/api/verify00/cases/${encodeURIComponent(currentCaseId)}/feedback`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });

        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Không thể lưu đánh giá thẩm định');
        }

        await selectCase(currentCaseId);
        alert(`✅ Đã lưu Đánh giá & Góp ý Thẩm định (R${targetRev}) thành công!`);
      } catch (err) {
        console.error('Error saving Reviewer Feedback:', err);
        alert(`Lỗi: ${err.message}`);
      }
    }

    if (saveFeedbackBtn) saveFeedbackBtn.addEventListener('click', () => saveReviewerFeedback(false));
    if (newRevisionFeedbackBtn) newRevisionFeedbackBtn.addEventListener('click', () => saveReviewerFeedback(true));

    if (generateComparisonBtn) {
      generateComparisonBtn.addEventListener('click', async () => {
        if (!currentCaseId) return;

        generateComparisonBtn.disabled = true;
        const origText = generateComparisonBtn.textContent;
        generateComparisonBtn.textContent = '⏳ Đang tạo bảng đối chiếu...';

        try {
          const res = await fetch(`/api/verify00/cases/${encodeURIComponent(currentCaseId)}/comparison`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({})
          });

          if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || 'Không thể tạo so sánh đối chứng');
          }

          await selectCase(currentCaseId);
        } catch (err) {
          console.error('Error generating comparison:', err);
          alert(`Lỗi đối chứng: ${err.message}`);
        } finally {
          generateComparisonBtn.disabled = false;
          generateComparisonBtn.textContent = origText;
        }
      });
    }

    if (openNewCaseModalBtn && newCaseModal) {
      openNewCaseModalBtn.addEventListener('click', () => {
        newCaseModal.classList.remove('hidden');
      });
    }

    function closeModal() {
      if (newCaseModal) newCaseModal.classList.add('hidden');
    }

    if (closeNewCaseModalBtn) closeNewCaseModalBtn.addEventListener('click', closeModal);
    if (cancelNewCaseBtn) cancelNewCaseBtn.addEventListener('click', closeModal);

    if (newCaseForm) {
      newCaseForm.addEventListener('submit', async (e) => {
        e.preventDefault();

        const caseId = document.getElementById('newCaseIdInput').value.trim();
        const intendedScript = document.getElementById('newCaseScriptInput').value.trim();
        const targetSpansRaw = document.getElementById('newCaseTargetSpansInput').value.trim();
        const speakerGroup = document.getElementById('newCaseSpeakerGroupInput').value.trim() || 'PILOT-A';
        const notes = document.getElementById('newCaseNotesInput').value.trim();

        const targetSpans = targetSpansRaw
          ? targetSpansRaw.split(',').map(s => s.trim()).filter(Boolean)
          : [];

        const payload = {
          case_id: caseId,
          intended_script: intendedScript,
          target_spans: targetSpans,
          speaker_group: speakerGroup,
          notes: notes
        };

        try {
          const res = await fetch('/api/verify00/cases', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
          });

          if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || 'Không thể tạo ca mới');
          }

          closeModal();
          newCaseForm.reset();
          await loadCases();
          selectCase(caseId);
        } catch (err) {
          console.error('Error creating new case:', err);
          alert(`Lỗi tạo ca: ${err.message}`);
        }
      });
    }

    if (copyJsonBtn) {
      copyJsonBtn.addEventListener('click', () => {
        if (currentCaseData) {
          navigator.clipboard.writeText(JSON.stringify(currentCaseData, null, 2));
          const origText = copyJsonBtn.textContent;
          copyJsonBtn.textContent = '✅ Đã chép!';
          setTimeout(() => { copyJsonBtn.textContent = origText; }, 2000);
        }
      });
    }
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

