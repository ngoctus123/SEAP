"""Run the reviewed CVD offline suites on Linux 3.11; preserve prior evidence."""
import contextlib
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import platform
import runpy
import socket
import sys
from unittest.mock import patch

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[4]
if platform.system() != 'Linux' or sys.version_info[:2] != (3, 11):
    raise SystemExit('Required runtime: Linux Python 3.11; no tests started.')
if (OUT/'environment.json').exists():
    (OUT/'environment.json').unlink()
manifest = json.loads((OUT/'source_hashes.json').read_text())
changed = [p for p,h in manifest.items() if hashlib.sha256((ROOT/p.replace('\\', '/')).read_bytes()).hexdigest() != h]
if changed:
    raise SystemExit('Source changed since safety review; read changed files before running: ' + ', '.join(changed))
try:
    dependency = importlib.metadata.version('jsonschema')
except importlib.metadata.PackageNotFoundError:
    raise SystemExit('Missing test dependency jsonschema==4.26.0; no tests started.')
if dependency != '4.26.0':
    raise SystemExit('Expected jsonschema==4.26.0; found ' + dependency + '; no tests started.')
os.chdir(ROOT)
environment = {'system':platform.system(),'release':platform.release(),'python':sys.version,
               'executable':sys.executable,'jsonschema':dependency,'source_hashes_match':True,
               'cloud_calls':'prohibited by mocks','temp_directory':os.getenv('TMPDIR','/tmp')}
(OUT/'environment.json').write_text(json.dumps(environment,indent=2),encoding='utf-8')
with patch.dict(os.environ, {'GROQ_API_KEY':'','SEAP_CVD_ENABLED':'false'}), \
     patch('urllib.request.urlopen', side_effect=AssertionError('NETWORK_PROHIBITED')), \
     patch.object(socket.socket,'connect',side_effect=AssertionError('NETWORK_PROHIBITED')):
    for name in ('review.py','flow_probes.py','extended_probes.py','generalization_probes.py'):
        capture=io.StringIO()
        with contextlib.redirect_stdout(capture):
            runpy.run_path(str(OUT/name),run_name='__main__')
        (OUT/(name+'.stdout.log')).write_text(capture.getvalue(),encoding='utf-8')
unit=json.loads((OUT/'probes.json').read_text(encoding='utf-8'))
flow=json.loads((OUT/'flow_probes.json').read_text(encoding='utf-8'))
extended=json.loads((OUT/'extended_probes.json').read_text(encoding='utf-8'))
generalization=json.loads((OUT/'generalization_probes.json').read_text(encoding='utf-8'))
summary={'unit':{k:unit[k] for k in ('tests_run','failures','errors','skips')},
         'flow':{k:flow[k] for k in ('passed','failed','not_applicable')},
         'extended':{k:extended[k] for k in ('passed','failed')},
         'generalization':{k:generalization[k] for k in ('passed','failed')},
         'python':sys.version,'scope':'Linux offline CVD only; no accuracy/cloud/DB/broker acceptance'}
(OUT/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
print(json.dumps(summary,indent=2))
failed = unit['failures'] or unit['errors'] or unit['skips'] or flow['failed'] or extended['failed'] or generalization['failed']
raise SystemExit(1 if failed else 0)
