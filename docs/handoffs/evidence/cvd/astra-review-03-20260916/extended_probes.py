"""Run 03 independent negative probes; temporary synthetic files, no network."""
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
results={}

def resp(text, tokens=None):
    return {'text':text,'words':[{'word':w,'start':i*.2,'end':(i+1)*.2} for i,w in enumerate(tokens or text.split())]}

class Scripted:
    is_simulation=True
    def __init__(self, responses): self.responses=responses; self.calls=[]
    def transcribe(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses[min(len(self.calls)-1,len(self.responses)-1)]

def record(name, passed, actual): results[name]={'invariant_pass':bool(passed),'actual':actual}
def compact(r): return {'status':r.pipeline_status.value,'baseline':r.baseline_transcript,'resolved':r.resolved_transcript,'decisions':[d.to_dict() for d in r.decisions]}

with patch('urllib.request.urlopen',side_effect=AssertionError('NETWORK_PROHIBITED')), \
     patch.object(socket.socket,'connect',side_effect=AssertionError('NETWORK_PROHIBITED')), \
     patch.dict(os.environ,{'GROQ_API_KEY':'','SEAP_CVD_ENABLED':'false'}), \
     tempfile.TemporaryDirectory(prefix='seap_cvd_r03_') as tmp:
    audio=Path(tmp)/'synthetic.wav'
    with wave.open(str(audio),'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
        wav.writeframes(struct.pack('<h',6000)*80000)
    def run(base,challenger,**kwargs):
        adapter=Scripted([base,challenger])
        r=CVDRunner(adapter).process(CVDInput('probe',str(audio),'en',**kwargs))
        return r,adapter

    r,a=run(resp('mine friend'),resp('my'),is_shadow=False)
    record('context_does_not_invent_confidence',r.resolved_transcript=='mine friend',compact(r))

    r,a=run(resp('mine friend'),{'text':'my','segments':[{'text':'my','start':0,'end':.2}]},is_shadow=False)
    record('segment_only_no_unaligned_auto_edit',r.resolved_transcript=='mine friend',compact(r))

    base={'text':'mine friend','words':[{'word':'mine','start':0,'end':.2},{'word':'friend','start':.2,'end':.4}]}
    challenger={'text':'mine my','words':[{'word':'mine','start':0,'end':.2},{'word':'my','start':.21,'end':.3}]}
    r,a=run(base,challenger,is_shadow=False)
    record('near_neighbor_outside_target_not_selected',r.resolved_transcript=='mine friend',compact(r))

    r,a=run(resp('mineral friend',['mine','friend']),resp('my'),is_shadow=False)
    record('source_token_substring_not_replaced',r.resolved_transcript=='mineral friend',compact(r))

    r,a=run({'text':None,'words':[]},resp('my'))
    record('nonstring_text_is_malformed',r.pipeline_status.value=='FAILED',compact(r))

    r,a=run(resp('hello'),resp('my'),tenant_id='unverified-tenant')
    record('missing_provenance_rejected_before_asr',len(a.calls)==0,{'calls':len(a.calls),'tenant':r.tenant_id,'hash':r.asset_hash,'status':r.pipeline_status.value})

    cli_args=['cli.py','--audio',str(audio),'--live']
    with patch.dict(os.environ,{'GROQ_API_KEY':'SYNTHETIC_NONSECRET'}), \
         patch.object(GroqAdapter,'_live_transcribe',return_value=resp('hello')) as transport, \
         patch.object(sys,'argv',cli_args),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        try: runpy.run_path(str(ROOT/'tools/cvd/cli.py'),run_name='__main__')
        except SystemExit as exc: code=exc.code
    record('live_flag_requires_consent_and_session_budget',transport.call_count==0,{'transport_calls':transport.call_count,'exit_code':code})

    with patch.dict(os.environ,{'GROQ_API_KEY':'SYNTHETIC_NONSECRET'}), \
         patch.object(GroqAdapter,'_live_transcribe',return_value=resp('hello')) as transport:
        r=CVDRunner().process(CVDInput('direct',str(audio),'en'))
    record('library_default_no_live_without_authorization',transport.call_count==0,{'transport_calls':transport.call_count,'shadow':r.is_shadow,'status':r.pipeline_status.value})

    # Change only an owned synthetic audio path after baseline to expose missing immutable snapshot.
    original=audio.read_bytes()
    replacement=io.BytesIO()
    with wave.open(replacement,'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
        wav.writeframes(struct.pack('<h',-6000)*80000)
    class Mutating(Scripted):
        def transcribe(self,**kwargs):
            result=super().transcribe(**kwargs)
            if len(self.calls)==1: audio.write_bytes(replacement.getvalue())
            return result
    adapter=Mutating([resp('mine friend'),resp('my')])
    r=CVDRunner(adapter).process(CVDInput('snapshot',str(audio),'en',asset_hash=hashlib.sha256(original).hexdigest(),is_shadow=False))
    with wave.open(io.BytesIO(adapter.calls[1]['audio_bytes']),'rb') as wav:
        challenger_first_sample=struct.unpack('<h',wav.readframes(1))[0]
    record('challenger_uses_verified_audio_snapshot',challenger_first_sample==6000,{'challenger_sample':challenger_first_sample,'verified_baseline_sample':6000,**compact(r)})

summary={'python':sys.version,'scope':'offline fake transport and synthetic audio',
         'passed':sum(v['invariant_pass'] for v in results.values()),
         'failed':sum(not v['invariant_pass'] for v in results.values()),'probes':results}
(OUT/'extended_probes.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'passed':summary['passed'],'failed':summary['failed'],'failed_names':[k for k,v in results.items() if not v['invariant_pass']]},indent=2))
