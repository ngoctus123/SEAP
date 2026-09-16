"""Reviewer-only probes. Synthetic audio, fake credentials, network prohibited."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import socket
import struct
import sys
import tempfile
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / 'src'))
from seap.voice.contracts import CVDInput
from seap.voice.runner import CVDRunner
from seap.voice.groq_adapter import GroqAdapter, GroqASRError
from seap.voice.quality import analyze_audio_file

OUT = Path(__file__).parent
findings = {}

def response(text, words=None):
    return {'text': text, 'words': words if words is not None else [
        {'word': w, 'start': i*.2, 'end': (i+1)*.2} for i,w in enumerate(text.split())]}

class Scripted:
    is_simulation = True
    def __init__(self, responses):
        self.responses = responses
        self.calls = []
    def transcribe(self, **kwargs):
        self.calls.append(kwargs)
        item = self.responses[min(len(self.calls)-1, len(self.responses)-1)]
        if isinstance(item, Exception):
            raise item
        return item

def compact(r):
    return {'status': r.pipeline_status.value, 'baseline': r.baseline_transcript,
            'resolved': r.resolved_transcript, 'decisions': [d.to_dict() for d in r.decisions]}

def record(name, passed, actual):
    findings[name] = {'invariant_pass': bool(passed), 'actual': actual}

def cli(args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with patch.object(sys, 'argv', ['cli.py'] + args), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        try:
            runpy.run_path(str(ROOT/'tools/cvd/cli.py'), run_name='__main__')
        except SystemExit as exc:
            return exc.code, stdout.getvalue(), stderr.getvalue()

with patch('urllib.request.urlopen', side_effect=AssertionError('NETWORK_PROHIBITED')), \
     patch.object(socket.socket, 'connect', side_effect=AssertionError('NETWORK_PROHIBITED')), \
     patch.dict(os.environ, {'GROQ_API_KEY': '', 'SEAP_CVD_ENABLED': 'false'}), \
     tempfile.TemporaryDirectory(prefix='seap_cvd_astra02_') as tmp:
    audio = Path(tmp)/'synthetic.wav'
    with wave.open(str(audio), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(struct.pack('<h', 6000)*16000*5)
    original_hash = hashlib.sha256(audio.read_bytes()).hexdigest()

    def run(base, challenger=None, **kwargs):
        a = Scripted([base, challenger or response('my')])
        r = CVDRunner(a).process(CVDInput('probe', str(audio), 'en', **kwargs))
        return r, a

    r,a = run(response('mine'), response('my'), is_shadow=False)
    record('no_auto_select_without_evidence', r.decisions[0].status.value != 'SELECT_ALTERNATIVE', compact(r))

    r,a = run(response('mine'), response('my', [{'word':'friend','start':0,'end':.2}]), is_shadow=False)
    record('precise_timing_requires_candidate_word', r.decisions[0].timing_status.value != 'PRECISE_ALIGNED', compact(r))

    r,a = run(response('mine'), response('my', [{'word':'my','start':99,'end':100}]), is_shadow=False)
    record('reject_challenger_outside_crop', r.decisions[0].status.value != 'SELECT_ALTERNATIVE', compact(r))

    r,a = run(response('mine'), response('mine my', [
        {'word':'mine','start':0,'end':.2}, {'word':'my','start':.4,'end':.6}]), is_shadow=False)
    record('neighbor_token_must_not_replace_target', r.resolved_transcript == 'mine', compact(r))

    # Run 05 update per P1-01: decouple evidence requirement from apply-edit punctuation/spacing logic.
    # Provide valid acoustic evidence (confidence_delta >= 0.15) to authorize edit so that
    # punctuation and spacing preservation formatting is tested against an authorized replacement.
    base = {
        'text': 'Well,  mine!\nfriend.',
        'words': [
            {'word': 'Well,', 'start': 0.0, 'end': 0.2, 'probability': 0.95},
            {'word': 'mine!', 'start': 0.2, 'end': 0.4, 'probability': 0.50},
            {'word': 'friend.', 'start': 0.4, 'end': 0.6, 'probability': 0.95}
        ]
    }
    challenger = {
        'text': 'my',
        'words': [
            {'word': 'my', 'start': 0.2, 'end': 0.4, 'probability': 0.90}
        ]
    }
    r, a = run(base, challenger, is_shadow=False)
    record('preserve_punctuation_and_spacing_on_edit', r.resolved_transcript == 'Well,  my!\nfriend.', compact(r))

    r,a=run(response('  hello  \n'), is_shadow=True)
    record('baseline_exact_preservation', r.baseline_transcript == '  hello  \n', compact(r))

    r,a=run({'text':'hello friend mine','segments':[{'text':'hello friend mine','start':3,'end':4}]}, is_shadow=False)
    record('no_crop_at_zero_for_missing_word_timing', len(a.calls)==1, {'calls':len(a.calls), **compact(r)})

    r,a=run(response('hello'), asset_hash='INCORRECT_HASH', tenant_id='unverified-tenant')
    record('verify_asset_before_asr', len(a.calls)==0, {'calls':len(a.calls), 'accepted_hash':r.asset_hash, 'status':r.pipeline_status.value})

    try:
        r,a=run([])
        actual={'status':r.pipeline_status.value}
        passed=r.pipeline_status.value=='FAILED'
    except Exception as e:
        actual={'uncaught':type(e).__name__}; passed=False
    record('structured_failure_for_nonobject_provider_json', passed, actual)

    r,a=run(response('mine'), {'text':'my','words':[{'word':'my','start':'bad','end':1}]}, is_shadow=False)
    record('malformed_challenger_degrades_and_abstains', r.pipeline_status.value=='DEGRADED' and r.resolved_transcript=='mine', compact(r))

    r,a=run(response('mine',[{'word':'mine','start':20,'end':21}]))
    record('crop_failure_not_completed', r.pipeline_status.value!='COMPLETED', compact(r))

    r,a=run(response('Mine'), response('my'), is_shadow=False)
    record('possible_named_entity_requires_review', r.resolved_transcript=='Mine', compact(r))

    truncated=Path(tmp)/'truncated.wav'
    truncated.write_bytes(audio.read_bytes()[:-4])
    qa=analyze_audio_file(str(truncated))
    record('reject_truncated_wav_four_bytes', not qa.is_valid, qa.to_dict())

    with patch.dict(os.environ, {'GROQ_API_KEY':'SYNTHETIC_NONSECRET'}), \
         patch.object(GroqAdapter, '_live_transcribe', return_value=response('hello')) as transport:
        code,stdout,stderr=cli(['--audio',str(audio)])
        record('cli_requires_live_consent_budget', transport.call_count==0,
               {'exit_code':code,'live_transport_attempts':transport.call_count,'no_live_flag':True})

    fixture=Path(tmp)/'fixture.json'
    fixture.write_text(json.dumps({'baseline':response('hello')}), encoding='utf-8')
    with patch.dict(os.environ, {'GROQ_API_KEY':'SYNTHETIC_NONSECRET'}), \
         patch.object(GroqAdapter, '_live_transcribe', side_effect=AssertionError('LIVE_FORBIDDEN')) as transport:
        code,stdout,stderr=cli(['--audio',str(audio),'--mock-fixture',str(fixture)])
        record('replay_blocks_live_with_key', code==0 and transport.call_count==0 and json.loads(stdout)['cvd_result']['simulation'],
               {'exit_code':code,'live_attempts':transport.call_count})

    r=CVDRunner(GroqAdapter()).process(CVDInput('nokey',str(audio),'en'))
    record('no_key_live_fails',r.pipeline_status.value=='FAILED' and not r.resolved_transcript, compact(r))
    r,a=run(response('mine'),response('my'))
    record('default_shadow_keeps_baseline',r.resolved_transcript=='mine',compact(r))
    r,a=run(response('seat'),response('situation'),is_shadow=False)
    record('substring_rejected',r.resolved_transcript=='seat',compact(r))
    # Run 05 update per P1-01: provide valid acoustic evidence for first occurrence so replacement is
    # authorized by acoustic evidence (delta >= 0.15), while second occurrence times out and degrades.
    repeat_base = {
        'text': 'mine and mine',
        'words': [
            {'word': 'mine', 'start': 0.0, 'end': 0.2, 'probability': 0.50},
            {'word': 'and', 'start': 0.2, 'end': 0.4, 'probability': 0.95},
            {'word': 'mine', 'start': 0.4, 'end': 0.6, 'probability': 0.50}
        ]
    }
    chal1 = {
        'text': 'my',
        'words': [{'word': 'my', 'start': 0.0, 'end': 0.2, 'probability': 0.90}]
    }
    a = Scripted([repeat_base, chal1, GroqASRError('synthetic timeout', is_degraded=True)])
    r = CVDRunner(a).process(CVDInput('repeat', str(audio), 'en', is_shadow=False))
    record('repeated_occurrence_and_timeout', r.resolved_transcript == 'my and mine' and r.pipeline_status.value == 'DEGRADED', compact(r))
    r,a=run(response('mine '*10),response('my'))
    record('challenger_call_cap',len(a.calls)==4,{'calls':len(a.calls)})

    # Only a disposable copy can be overwritten by this negative preservation probe.
    disposable=Path(tmp)/'caseguard.wav'
    disposable.write_bytes(audio.read_bytes())
    case_alias = disposable.with_name('CASEGUARD.WAV').exists() and disposable.samefile(disposable.with_name('CASEGUARD.WAV'))
    before=hashlib.sha256(disposable.read_bytes()).hexdigest()
    code,stdout,stderr=cli(['--audio',str(disposable),'--mock-fixture',str(fixture),
                          '--output',str(disposable.with_name('CASEGUARD.WAV')),'--force'])
    unchanged=before==hashlib.sha256(disposable.read_bytes()).hexdigest()
    record('windows_case_alias_cannot_overwrite_audio',unchanged,{'exit_code':code,'raw_preserved':unchanged,'disposable_only':True})
    findings['windows_case_alias_cannot_overwrite_audio']['applicable'] = case_alias
    record('review_source_audio_unchanged',original_hash==hashlib.sha256(audio.read_bytes()).hexdigest(),{})

summary={'python':sys.version,'scope':'offline synthetic probes; no real provider calls',
         'passed':sum(v['invariant_pass'] for v in findings.values() if v.get('applicable', True)),
         'failed':sum(not v['invariant_pass'] for v in findings.values() if v.get('applicable', True)),'not_applicable':sum(not v.get('applicable', True) for v in findings.values()),'probes':findings}
(OUT/'flow_probes.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'passed':summary['passed'],'failed':summary['failed'],
                  'failed_names':[k for k,v in findings.items() if not v['invariant_pass']]},indent=2))
