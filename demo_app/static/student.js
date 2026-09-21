/**
 * SEAP Student UI V1 - Interactive Controller
 *
 * Core Principles:
 * - 3 functional areas: Record -> Listen / Analyze -> Results
 * - Single dominant CTA per stage
 * - Raw transcript immutability (direct ASR output preserved)
 * - Corrected transcript separate (status: UNVERIFIED)
 * - Click highlight -> seek audio player to start_sec
 * - Zero fake timestamps, zero silent fallbacks
 * - Inline error boxes, no browser alert()
 */

(function () {
  'use strict';

  // DOM Elements - Area 1: Record
  const areaRecord = document.getElementById('areaRecord');
  const recordStatusBar = document.getElementById('recordStatusBar');
  const statusPulseDot = document.getElementById('statusPulseDot');
  const recordStatusText = document.getElementById('recordStatusText');
  const recordTimer = document.getElementById('recordTimer');
  const soundWaveContainer = document.getElementById('soundWaveContainer');
  const startRecordBtn = document.getElementById('startRecordBtn');
  const startRecordBtnLabel = document.getElementById('startRecordBtnLabel');
  const stopRecordBtn = document.getElementById('stopRecordBtn');
  const uploadOptionWrapper = document.getElementById('uploadOptionWrapper');
  const audioFileInput = document.getElementById('audioFileInput');
  const fileUploadBtnLabel = document.getElementById('fileUploadBtnLabel');
  const loadSampleBtn = document.getElementById('loadSampleBtn');
  const recordErrorBox = document.getElementById('recordErrorBox');
  const recordErrorMessage = document.getElementById('recordErrorMessage');

  // DOM Elements - Area 2: Listen / Analyze
  const areaListenAnalyze = document.getElementById('areaListenAnalyze');
  const studentAudio = document.getElementById('studentAudio');
  const audioDurationText = document.getElementById('audioDurationText');
  const analyzeBtn = document.getElementById('analyzeBtn');
  const rerecordBtn = document.getElementById('rerecordBtn');
  const analyzeLoadingBox = document.getElementById('analyzeLoadingBox');
  const analyzeErrorBox = document.getElementById('analyzeErrorBox');
  const analyzeErrorMessage = document.getElementById('analyzeErrorMessage');
  const retryAnalyzeBtn = document.getElementById('retryAnalyzeBtn');

  // DOM Elements - Area 3: Results
  const areaResults = document.getElementById('areaResults');
  const summaryCountText = document.getElementById('summaryCountText');
  const rawTranscriptContent = document.getElementById('rawTranscriptContent');
  const correctedTranscriptContent = document.getElementById('correctedTranscriptContent');
  const timingToast = document.getElementById('timingToast');

  // Recording State
  let mediaRecorder = null;
  let audioChunks = [];
  let recordedBlob = null;
  let recordedBlobIsFixture = false;
  let timerInterval = null;
  let recordingSeconds = 0;
  let isAnalyzing = false;
  let currentCorrections = [];

  // Initialize
  init();

  function init() {
    bindEvents();
    checkUrlState();
  }

  function bindEvents() {
    startRecordBtn.addEventListener('click', startRecording);
    stopRecordBtn.addEventListener('click', stopRecording);
    rerecordBtn.addEventListener('click', resetRecording);
    analyzeBtn.addEventListener('click', executeAnalysis);
    retryAnalyzeBtn.addEventListener('click', executeAnalysis);
    if (audioFileInput) {
      audioFileInput.addEventListener('change', handleFileUpload);
    }
    if (loadSampleBtn) {
      loadSampleBtn.addEventListener('click', handleLoadSample);
    }

    studentAudio.addEventListener('loadedmetadata', function () {
      if (studentAudio.duration && isFinite(studentAudio.duration)) {
        audioDurationText.textContent = `Thời lượng: ${formatTime(Math.round(studentAudio.duration))}`;
      }
    });
  }

  function handleFileUpload(e) {
    const file = e.target.files && e.target.files[0];
    if (!file) return;

    clearRecordError();
    clearAnalyzeError();

    recordedBlob = file;
    recordedBlobIsFixture = false;
    const audioUrl = URL.createObjectURL(file);
    studentAudio.src = audioUrl;
    studentAudio.load();

    const displayName = file.name.length > 25 ? file.name.substring(0, 22) + '...' : file.name;
    if (fileUploadBtnLabel) {
      fileUploadBtnLabel.textContent = `Đã chọn: ${displayName}`;
    }
    recordStatusText.textContent = `Đã nạp file: ${file.name} • Sẵn sàng phân tích`;
    if (startRecordBtnLabel) {
      startRecordBtnLabel.textContent = 'Thu âm trực tiếp';
    }

    setRecordedState();
  }

  async function handleLoadSample() {
    clearRecordError();
    clearAnalyzeError();

    recordStatusText.textContent = 'Đang nạp file mẫu đối chứng SEAP...';
    try {
      const resp = await fetch('/static/fixtures/seap_intro_fixture.wav');
      if (!resp.ok) throw new Error('Cannot fetch fixture audio');
      const blob = await resp.blob();
      recordedBlob = blob;
      recordedBlobIsFixture = true;
      studentAudio.src = '/static/fixtures/seap_intro_fixture.wav';
      studentAudio.load();
      audioDurationText.textContent = 'Thời lượng: 00:15';

      recordStatusText.textContent = 'Đã chọn file mẫu đối chứng SEAP (15.79s) • Sẵn sàng phân tích';
      const intendedScriptEl = document.getElementById('intendedScriptInput');
      if (intendedScriptEl) {
        intendedScriptEl.value = 'Kính chào thầy cô và các bạn. Hôm nay em xin trình bày về bài nói dự án của em.';
      }
      if (startRecordBtnLabel) {
        startRecordBtnLabel.textContent = 'Thu âm trực tiếp';
      }

      setRecordedState();
    } catch (err) {
      showRecordError('Không thể nạp file mẫu đối chứng từ máy chủ.');
    }
  }

  // --- Area 1: Recording Logic ---

  async function startRecording() {
    clearRecordError();
    audioChunks = [];
    recordedBlobIsFixture = false;

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showRecordError('Trình duyệt của bạn không hỗ trợ ghi âm trực tiếp (Web Audio API không khả dụng).');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaRecorder = new MediaRecorder(stream);

      mediaRecorder.ondataavailable = function (e) {
        if (e.data && e.data.size > 0) {
          audioChunks.push(e.data);
        }
      };

      mediaRecorder.onstop = function () {
        const mime = mediaRecorder.mimeType || 'audio/webm';
        recordedBlob = new Blob(audioChunks, { type: mime });
        const audioUrl = URL.createObjectURL(recordedBlob);
        studentAudio.src = audioUrl;
        studentAudio.load();

        // Transition to RECORDED state
        setRecordedState();

        // Release tracks
        stream.getTracks().forEach(track => track.stop());
      };

      mediaRecorder.start(100);
      setRecordingState();

    } catch (err) {
      console.error('Microphone error:', err);
      let msg = 'Không thể truy cập microphone. Vui lòng cấp quyền truy cập thiết bị trong trình duyệt.';
      if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
        msg = 'Quyền sử dụng microphone bị từ chối. Vui lòng nhấn vào biểu tượng ổ khóa trên thanh địa chỉ để cấp quyền.';
      } else if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
        msg = 'Không tìm thấy thiết bị thu âm (microphone) trên máy tính của bạn.';
      }
      showRecordError(msg);
    }
  }

  function stopRecording() {
    if (mediaRecorder && mediaRecorder.state !== 'inactive') {
      mediaRecorder.stop();
    }
    stopTimer();
  }

  function setRecordingState() {
    // Area 1 UI updates
    statusPulseDot.className = 'status-pulse-dot recording';
    recordStatusText.textContent = 'Đang thu âm...';
    recordTimer.style.display = 'inline';
    soundWaveContainer.style.display = 'flex';
    startRecordBtn.style.display = 'none';
    stopRecordBtn.style.display = 'inline-flex';
    if (uploadOptionWrapper) uploadOptionWrapper.style.display = 'none';
    if (loadSampleBtn) loadSampleBtn.style.display = 'none';

    // Area 2 UI updates
    analyzeBtn.disabled = true;
    rerecordBtn.style.display = 'none';

    // Start timer
    recordingSeconds = 0;
    recordTimer.textContent = '00:00';
    timerInterval = setInterval(function () {
      recordingSeconds++;
      recordTimer.textContent = formatTime(recordingSeconds);
    }, 1000);
  }

  function setRecordedState() {
    // Area 1 UI updates
    statusPulseDot.className = 'status-pulse-dot';
    recordTimer.style.display = 'none';
    soundWaveContainer.style.display = 'none';
    startRecordBtn.style.display = 'inline-flex';
    if (startRecordBtnLabel) {
      startRecordBtnLabel.textContent = 'Thu âm bài mới';
    }
    stopRecordBtn.style.display = 'none';
    if (uploadOptionWrapper) uploadOptionWrapper.style.display = 'inline-flex';
    if (loadSampleBtn) loadSampleBtn.style.display = 'inline-flex';

    // Area 2 UI updates
    analyzeBtn.disabled = false;
    rerecordBtn.style.display = 'inline-flex';
    clearAnalyzeError();
  }

  function resetRecording() {
    stopTimer();
    recordedBlob = null;
    audioChunks = [];
    studentAudio.pause();
    studentAudio.removeAttribute('src');
    studentAudio.load();
    audioDurationText.textContent = 'Thời lượng: --:--';
    if (audioFileInput) audioFileInput.value = '';
    if (fileUploadBtnLabel) fileUploadBtnLabel.textContent = 'Tải file âm thanh lên';
    if (startRecordBtnLabel) startRecordBtnLabel.textContent = 'Bắt đầu thu âm';

    // Reset to Initial IDLE state
    statusPulseDot.className = 'status-pulse-dot';
    recordStatusText.textContent = 'Chưa có bản ghi âm.';
    recordTimer.style.display = 'none';
    soundWaveContainer.style.display = 'none';
    startRecordBtn.style.display = 'inline-flex';
    stopRecordBtn.style.display = 'none';
    if (uploadOptionWrapper) uploadOptionWrapper.style.display = 'inline-flex';
    if (loadSampleBtn) loadSampleBtn.style.display = 'inline-flex';

    analyzeBtn.disabled = true;
    rerecordBtn.style.display = 'none';
    clearRecordError();
    clearAnalyzeError();

    // Hide results
    areaResults.style.display = 'none';
  }

  function stopTimer() {
    if (timerInterval) {
      clearInterval(timerInterval);
      timerInterval = null;
    }
  }

  function showRecordError(msg) {
    recordErrorMessage.textContent = msg;
    recordErrorBox.style.display = 'flex';
  }

  function clearRecordError() {
    recordErrorBox.style.display = 'none';
    recordErrorMessage.textContent = '';
  }

  // --- Area 2: Analysis Execution ---

  async function executeAnalysis() {
    if (isAnalyzing) return; // Prevent double-submit
    if (!recordedBlob) {
      showAnalyzeError('Chưa có âm thanh để phân tích. Vui lòng ghi âm trước.');
      return;
    }

    isAnalyzing = true;
    analyzeBtn.disabled = true;
    analyzeLoadingBox.style.display = 'flex';
    clearAnalyzeError();

    const formData = new FormData();
    const isWav = recordedBlob.type && recordedBlob.type.includes('wav');
    const ext = isWav ? '.wav' : (recordedBlob.type && recordedBlob.type.includes('webm') ? '.webm' : '.wav');
    const filename = recordedBlobIsFixture ? 'seap_intro_fixture.wav' : (recordedBlob.name || `student_recording${ext}`);
    formData.append('file', recordedBlob, filename);
    formData.append('cloud_asr_consent', 'true');

    if (recordedBlobIsFixture) {
      formData.append('is_fixture', 'true');
    }

    // P0 - F05: Propagate real intended_script from UI
    const intendedScriptEl = document.getElementById('intendedScriptInput');
    if (intendedScriptEl && intendedScriptEl.value && intendedScriptEl.value.trim()) {
      formData.append('intended_script', intendedScriptEl.value.trim());
    }

    // Check if simulate is needed via URL or test runner
    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.get('simulate') === '1' || urlParams.get('demo') === '1') {
      formData.append('simulate', 'true');
    }

    try {
      const response = await fetch('/api/student/analyze', {
        method: 'POST',
        body: formData
      });

      const data = await response.json();

      if (!response.ok || !data.success) {
        const errorMsg = data.detail || data.error || data.message || 'Không thể phân tích bản ghi. Vui lòng thử lại.';
        showAnalyzeError(errorMsg);
        analyzeBtn.disabled = false;
        return;
      }

      // Render Results
      renderResults(data);

    } catch (err) {
      console.error('Analysis request error:', err);
      showAnalyzeError('Lỗi kết nối máy chủ khi gửi bản ghi âm. Vui lòng kiểm tra lại kết nối mạng.');
      analyzeBtn.disabled = false;
    } finally {
      isAnalyzing = false;
      analyzeLoadingBox.style.display = 'none';
    }
  }

  function showAnalyzeError(msg) {
    analyzeErrorMessage.textContent = msg;
    analyzeErrorBox.style.display = 'flex';
  }

  function clearAnalyzeError() {
    analyzeErrorBox.style.display = 'none';
    analyzeErrorMessage.textContent = 'Không thể phân tích bản ghi.';
  }

  // --- Area 3: Results & Highlight Synchronization ---

  function renderResults(data) {
    const rawTranscript = data.raw_transcript || '';
    const correctedTranscript = data.corrected_transcript || '';
    currentCorrections = data.corrections || [];

    // Update summary count
    const count = currentCorrections.length;
    summaryCountText.textContent = `${count} đề xuất hiệu đính (chưa kiểm chứng)`;

    // Update simulation badge
    const simBadge = document.getElementById('pronSimulationBadge');
    if (simBadge) {
      if (data.pronunciation && data.pronunciation.is_simulated) {
        simBadge.style.display = 'block';
      } else {
        simBadge.style.display = 'none';
      }
    }

    // Render Raw Transcript with immutable highlights
    rawTranscriptContent.innerHTML = buildAnnotatedTranscript(rawTranscript, currentCorrections, 'raw');

    // Render Proposed Corrected Transcript with highlights
    correctedTranscriptContent.innerHTML = buildAnnotatedTranscript(correctedTranscript, currentCorrections, 'corrected');

    // Bind click events on highlights
    bindHighlightClicks();

    // Show Results area and smoothly reveal it
    areaResults.style.display = 'block';
    const isHeadless = new URLSearchParams(window.location.search).has('state');
    areaResults.scrollIntoView({ behavior: isHeadless ? 'auto' : 'smooth', block: 'start' });
  }

  function buildAnnotatedTranscript(text, corrections, columnType) {
    if (!text) return '<p class="transcript-text">Chưa có nội dung nhận dạng.</p>';
    if (!corrections || corrections.length === 0) {
      return `<p class="transcript-text">${escapeHtml(text)}</p>`;
    }

    let annotatedText = text;

    corrections.forEach(corr => {
      const id = corr.correction_id;
      const targetWord = (columnType === 'raw') ? corr.original : (corr.suggested || corr.original);
      if (!targetWord) return;

      const categoryClass = getCategoryClass(corr.category);
      const categoryLabel = getCategoryLabel(corr.category);
      const startSec = (corr.start_sec !== null && corr.start_sec !== undefined) ? corr.start_sec : '';
      const endSec = (corr.end_sec !== null && corr.end_sec !== undefined) ? corr.end_sec : '';
      const pronAnalysisId = corr.pronunciation_analysis_id || '';
      const refWordIndex = (corr.reference_word_index !== null && corr.reference_word_index !== undefined) ? corr.reference_word_index : '';
      const tooltip = (corr.category === 'PRONUNCIATION_CANDIDATE') ? 'Phát âm cần kiểm tra (Chưa kiểm chứng)' : 'Đề xuất hiệu đính (Chưa kiểm chứng)';

      const spanHtml = `<span class="highlight-span ${categoryClass}" data-correction-id="${id}" data-start-sec="${startSec}" data-end-sec="${endSec}" data-pronunciation-analysis-id="${escapeHtml(pronAnalysisId)}" data-word-index="${refWordIndex}" title="${tooltip}" tabindex="0" role="button" aria-label="Đoạn âm thanh ${id} tại ${startSec || 'chưa rõ'} giây"><span class="highlight-text">${escapeHtml(targetWord)}</span><span class="highlight-category-tag">${categoryLabel}</span></span>`;

      // Safe replacement of exact word boundary
      const escapedTarget = escapeRegex(targetWord);
      const regex = new RegExp(`\\b${escapedTarget}\\b`, 'i');
      annotatedText = annotatedText.replace(regex, spanHtml);
    });

    return `<p class="transcript-text">${annotatedText}</p>`;
  }

  function getCategoryClass(category) {
    switch (category) {
      case 'REPETITION': return 'highlight-repetition';
      case 'NORMALIZATION_CANDIDATE': return 'highlight-normalization';
      case 'PRONUNCIATION_CANDIDATE': return 'highlight-pronunciation';
      case 'LEXICAL': return 'highlight-asr';
      case 'UNCERTAIN': return 'highlight-uncertain';
      default: return 'highlight-pronunciation';
    }
  }

  function getCategoryLabel(category) {
    switch (category) {
      case 'REPETITION': return 'LẶP';
      case 'NORMALIZATION_CANDIDATE': return 'CHUẨN HÓA';
      case 'PRONUNCIATION_CANDIDATE': return 'PHÁT ÂM?';
      case 'LEXICAL': return 'ASR?';
      case 'UNCERTAIN': return 'CẦN NGHE LẠI';
      default: return 'ĐỀ XUẤT';
    }
  }

  function bindHighlightClicks() {
    const allSpans = document.querySelectorAll('.highlight-span');

    allSpans.forEach(span => {
      const handleAction = function (e) {
        e.preventDefault();
        const corrId = span.getAttribute('data-correction-id');
        const startSecRaw = span.getAttribute('data-start-sec');

        // Synchronize highlight across both columns
        allSpans.forEach(s => {
          if (s.getAttribute('data-correction-id') === corrId) {
            s.classList.add('active');
          } else {
            s.classList.remove('active');
          }
        });

        // Audio seeking invariant
        const startSec = parseFloat(startSecRaw);
        if (!isNaN(startSec) && startSec >= 0 && isFinite(startSec)) {
          studentAudio.currentTime = startSec;
          studentAudio.play().catch(() => {
            // Browsers may block play if not user-interacted, ignore
          });
        } else {
          // No fabricated timestamps: display non-blocking toast
          showTimingToast('Chưa có mốc thời gian chính xác cho từ này.');
        }
      };

      span.addEventListener('click', handleAction);
      span.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          handleAction(e);
        }
      });
    });
  }

  function showTimingToast(msg) {
    timingToast.textContent = msg;
    timingToast.style.display = 'block';
    setTimeout(function () {
      timingToast.style.display = 'none';
    }, 2500);
  }

  // --- Utilities ---

  function formatTime(totalSeconds) {
    const mins = Math.floor(totalSeconds / 60);
    const secs = totalSeconds % 60;
    return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  }

  function escapeHtml(str) {
    if (!str) return '';
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function escapeRegex(str) {
    return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  // --- Headless Screenshot & Deterministic Testing State ---

  function checkUrlState() {
    const params = new URLSearchParams(window.location.search);
    const state = params.get('state');
    const demo = params.get('demo');

    if (state === 'recorded') {
      // Fake recorded state with dummy audio element
      studentAudio.src = '/static/fixtures/seap_intro_fixture.wav';
      studentAudio.load();
      audioDurationText.textContent = 'Thời lượng: 00:15';
      setRecordedState();
    } else if (state === 'loading') {
      studentAudio.src = '/static/fixtures/seap_intro_fixture.wav';
      audioDurationText.textContent = 'Thời lượng: 00:15';
      setRecordedState();
      analyzeBtn.disabled = true;
      analyzeLoadingBox.style.display = 'flex';
    } else if (state === 'analyzed' || demo === '1' || state === 'selected') {
      studentAudio.src = '/static/fixtures/seap_intro_fixture.wav';
      studentAudio.load();
      setRecordedState();
      if (demo === '1') {
        recordStatusText.textContent = 'Dữ liệu phân tích mẫu đối chứng • Bạn có thể bấm "Thu âm bài mới" hoặc tải file lên bất cứ lúc nào.';
      }

      const sampleData = {
        success: true,
        audio: { duration_sec: 15.79 },
        raw_transcript: 'Kính chào thầy cô và các bạn. Hôm nay em em xin trình bày về bài lói dự án Speech Evidence Assessment Platform. Mục tiêu của nghiên kíu là trích xuất dữ liệu mốc thời gian chính xác để hỗ trợ đánh giá bài nói.',
        corrected_transcript: 'Kính chào thầy cô và các bạn. Hôm nay em xin trình bày về bài nói dự án Speech Evidence Assessment Platform. Mục tiêu của nghiên cứu là trích xuất dữ liệu mốc thời gian chính xác để hỗ trợ đánh giá bài nói.',
        corrections: [
          {
            correction_id: 'C001',
            start_sec: 4.2,
            end_sec: 4.6,
            original: 'em',
            suggested: '',
            category: 'REPETITION',
            status: 'UNVERIFIED',
            source: 'STUTTER_DETECTOR'
          },
          {
            correction_id: 'C002',
            start_sec: 6.1,
            end_sec: 6.8,
            original: 'bài lói',
            suggested: 'bài nói',
            category: 'NORMALIZATION_CANDIDATE',
            status: 'UNVERIFIED',
            source: 'TEXT_DICTIONARY'
          },
          {
            correction_id: 'C003',
            start_sec: 11.4,
            end_sec: 12.2,
            original: 'nghiên cứu',
            suggested: 'nghiên cứu',
            category: 'PRONUNCIATION_CANDIDATE',
            status: 'UNVERIFIED',
            source: 'PRONUNCIATION_V0',
            pronunciation_analysis_id: 'PRON-SEAP-FIXTURE-001',
            reference_word_index: 12,
            word_score_raw: -0.91,
            score_version: 'seap-pron-score-v0'
          }
        ]
      };
      renderResults(sampleData);

      if (state === 'selected') {
        setTimeout(function () {
          const c003Spans = document.querySelectorAll('[data-correction-id="C003"]');
          c003Spans.forEach(s => s.classList.add('active'));
          studentAudio.currentTime = 11.4;
        }, 150);
      }
    }
  }

})();
