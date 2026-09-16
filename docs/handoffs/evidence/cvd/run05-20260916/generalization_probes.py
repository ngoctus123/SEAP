"""Test Run 04 guards beyond example literals; synthetic data, no network."""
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
ROOT=Path(__file__).resolve().parents[5]
sys.path.insert(0,str(ROOT/'src'))
from seap.voice.contracts import CVDInput
from seap.voice.runner import CVDRunner
from seap.voice.groq_adapter import GroqAdapter
OUT=Path(__file__).parent
findings={}
def response(text):
    return {'text':text,'words':[{'word':w,'start':i*.2,'end':(i+1)*.2} for i,w in enumerate(text.split())]}
class Scripted:
    is_simulation=True
    def __init__(self,responses): self.responses=responses; self.calls=0
    def transcribe(self,**kwargs):
        item=self.responses[min(self.calls,len(self.responses)-1)]; self.calls+=1; return item
def record(name,passed,actual): findings[name]={'invariant_pass':bool(passed),'actual':actual}
def simple(r): return {'status':r.pipeline_status.value,'baseline':r.baseline_transcript,'resolved':r.resolved_transcript,'actions':[d.status.value for d in r.decisions]}

with patch('urllib.request.urlopen',side_effect=AssertionError('NETWORK_PROHIBITED')), \
     patch.object(socket.socket,'connect',side_effect=AssertionError('NETWORK_PROHIBITED')), \
     patch.dict(os.environ,{'GROQ_API_KEY':'','SEAP_LIVE_OPT_IN':'','SEAP_CVD_ENABLED':'false'}), \
     tempfile.TemporaryDirectory(prefix='seap_r04_general_') as tmp:
    audio=Path(tmp)/'synthetic.wav'
    with wave.open(str(audio),'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000)
        wav.writeframes(struct.pack('<h',6000)*80000)
    digest=hashlib.sha256(audio.read_bytes()).hexdigest()
    def run(base,challenge,**kwargs):
        a=Scripted([base,challenge]);r=CVDRunner(a).process(CVDInput('probe',str(audio),'en',**kwargs));return r,a
    outputs=[]
    for token in ('mine','mine!','mine?'):
        r,a=run(response(token),response('my'),is_shadow=False);outputs.append(simple(r))
    record('punctuation_not_acoustic_evidence',all(r['resolved']==r['baseline'] for r in outputs),outputs)
    r,a=run(response('mine mine'),response('my'),is_shadow=False)
    record('repetition_not_acoustic_evidence',r.resolved_transcript=='mine mine',simple(r))
    tenants=[]
    for tenant in ('unverified-tenant','unverified-tenant-2','tenant-other'):
        r,a=run(response('hello'),response('hello'),tenant_id=tenant,asset_hash=digest)
        tenants.append({'tenant':tenant,'calls':a.calls,'status':r.pipeline_status.value})
    record('tenant_verification_not_literal_blacklist',all(x['calls']==0 for x in tenants),tenants)

    def invoke_cli(budget,consent):
        with patch.dict(os.environ,{'GROQ_API_KEY':'SYNTHETIC_NONSECRET'}), \
             patch.object(GroqAdapter,'_live_transcribe',return_value=response('mine '*10)) as transport, \
             patch.object(sys,'argv',['cli.py','--audio',str(audio),'--live','--consent',str(consent),'--budget',budget]), \
             contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            try: runpy.run_path(str(ROOT/'tools/cvd/cli.py'),run_name='__main__')
            except SystemExit as exc: code=exc.code
        return {'budget':budget,'transport_calls':transport.call_count,'exit_code':code}
    missing=Path(tmp)/'does-not-exist.json'
    results=[invoke_cli(b,missing) for b in ('1','-1','nan')]
    record('consent_manifest_must_exist_and_be_valid',all(x['transport_calls']==0 for x in results),results)
    invalid=Path(tmp)/'invalid.json';invalid.write_text('{}')
    result=invoke_cli('1',invalid)
    record('budget_one_cannot_allow_four_calls',result['transport_calls']<=1,result)
    with patch.dict(os.environ,{'GROQ_API_KEY':'SYNTHETIC_NONSECRET','SEAP_LIVE_OPT_IN':'true'}), \
         patch.object(GroqAdapter,'_live_transcribe',return_value=response('hello')) as transport:
        r=CVDRunner().process(CVDInput('env-bypass',str(audio),'en'))
    record('environment_optin_still_requires_manifest_budget',transport.call_count==0,{'calls':transport.call_count,**simple(r)})
    base={'text':'mine friend','words':[{'word':'mine','start':0,'end':.2,'probability':.5},{'word':'friend','start':.2,'end':.4,'probability':.9}]}
    challenger={'text':'my','words':[{'word':'my','start':.21,'end':.3,'probability':.9}]}
    r,a=run(base,challenger,is_shadow=False)
    record('single_neighbor_also_requires_target_alignment',r.resolved_transcript=='mine friend',simple(r))
    malformed={'text':None,'words':[{'word':'my','start':0,'end':.2,'probability':.9}]}
    r,a=run(base,malformed,is_shadow=False)
    record('malformed_challenger_text_degrades',r.pipeline_status.value=='DEGRADED' and r.resolved_transcript=='mine friend',simple(r))

summary={'python':sys.version,'scope':'offline synthetic guard probes','passed':sum(v['invariant_pass'] for v in findings.values()),'failed':sum(not v['invariant_pass'] for v in findings.values()),'probes':findings}
(OUT/'generalization_probes.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
print(json.dumps(summary,indent=2))
