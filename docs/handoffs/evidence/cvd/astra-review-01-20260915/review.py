"""Offline reviewer tests/probes. All urllib network requests prohibited."""
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[5]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / 'src'))
OUT = Path(__file__).parent

with patch('urllib.request.urlopen', side_effect=AssertionError('NETWORK_PROHIBITED')):
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(unittest.defaultTestLoader.discover('tests/unit', pattern='test_cvd_*.py'))
    (OUT / 'unit_tests.log').write_text(stream.getvalue(), encoding='utf-8')
    summary = {'python': sys.version, 'tests_run': result.testsRun, 'failures': len(result.failures), 'errors': len(result.errors), 'skips': len(result.skipped)}

    from seap.voice.contracts import CVDInput, CVDWordSpan
    from seap.voice.groq_adapter import GroqAdapter, GroqASRError, parse_words_from_groq
    from seap.voice.runner import CVDRunner
    from seap.voice.uncertainty import detect_uncertainty_spans

    def response(tokens):
        return {'text': ' '.join(tokens), 'words': [{'word': w, 'start': i * .2, 'end': (i + 1) * .2} for i, w in enumerate(tokens)]}

    class Scripted:
        def __init__(self, responses):
            self.responses = responses
            self.calls = 0
        def transcribe(self, **kwargs):
            item = self.responses[min(self.calls, len(self.responses)-1)]
            self.calls += 1
            if isinstance(item, Exception):
                raise item
            return item

    with tempfile.TemporaryDirectory(prefix='seap_cvd_review_') as temp:
        audio = Path(temp) / 'synthetic.wav'
        with wave.open(str(audio), 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(struct.pack('<h', 6000) * 16000 * 5)

        with patch.dict(os.environ, {'GROQ_API_KEY': '', 'SEAP_CVD_ENABLED': 'false'}):
            no_key = CVDRunner(GroqAdapter()).process(CVDInput('no-key', str(audio), 'en')).to_dict()
            summary['no_key'] = {'status': no_key['pipeline_status'], 'text': no_key['resolved_transcript'], 'simulation_field': no_key.get('simulation')}

            adapter = Scripted([response(['mine', 'and', 'mine']), response(['my']), GroqASRError('synthetic timeout', is_degraded=True)])
            got = CVDRunner(adapter).process(CVDInput('repeat', str(audio), 'en')).to_dict()
            summary['repeated_occurrence_flag_false'] = got

        adapter = Scripted([response(['seat']), response(['situation'])])
        summary['substring_candidate'] = CVDRunner(adapter).process(CVDInput('substring', str(audio), 'en')).to_dict()

        adapter = Scripted([response(['mine'] * 10), response(['my'])])
        CVDRunner(adapter).process(CVDInput('budget', str(audio), 'en'))
        summary['calls_for_ten_spans'] = adapter.calls

        adapter = Scripted([response(['mine']), {'text': 'my', 'segments': [{'text': 'my friend', 'start': 0, 'end': 1}]}])
        summary['segment_only_challenger'] = CVDRunner(adapter).process(CVDInput('timing', str(audio), 'en')).to_dict()

        malformed = Scripted([{'text': 'valid', 'words': [{'word': 'mine', 'start': 'bad', 'end': 1}]}])
        try:
            CVDRunner(malformed).process(CVDInput('malformed', str(audio), 'en'))
            summary['malformed_response'] = 'NO_ERROR'
        except Exception as exc:
            summary['malformed_response'] = type(exc).__name__

    summary['synthesized_words'] = [w.to_dict() for w in parse_words_from_groq({'segments': [{'text': 'mine friend', 'start': 1, 'end': 3, 'avg_logprob': -.2}]})]
    summary['invalid_word_contract_accepted'] = CVDWordSpan('bad', -1, -2, 9).to_dict()
    summary['auto_vi_span_count'] = len(detect_uncertainty_spans([CVDWordSpan('sương', 0, 1, .9)], language='auto'))
    summary['fixture_with_key_offline_mode'] = GroqAdapter(api_key='SYNTHETIC_NONSECRET', fixture_responses={'baseline': response(['fixture'])}).offline_mode

    try:
        import jsonschema
        schema = json.loads((ROOT / 'docs/cvd/contracts_schema.json').read_text(encoding='utf-8'))
        from seap.voice.quality import analyze_audio_file
        from seap.voice.contracts import CVDResult, PipelineStatus
        bad = CVDResult('missing', PipelineStatus.REJECTED_AUDIO, analyze_audio_file('/nonexistent/cvd.wav'), '', '', 0)
        summary['rejected_audio_schema_errors'] = [e.message for e in jsonschema.Draft7Validator(schema).iter_errors({'version':'1.0.0', 'cvd_result':bad.to_dict()})]
    except ImportError:
        summary['jsonschema'] = 'NOT_INSTALLED'

(OUT / 'probes.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(summary, ensure_ascii=False, indent=2))
