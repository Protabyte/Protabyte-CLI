# SPDX-FileCopyrightText: 2026 Protabyte, LLC
# SPDX-License-Identifier: Apache-2.0

"""Black-box CLI checks against expectations derived from the public draft.

No use of jsonschema or CLI implementation in expected values. Official inputs
must be supplied from the pinned, exported public draft (not a git checkout).
"""
from __future__ import annotations
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
from collections import Counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PIN = (HERE / 'oracle.sha256').read_text().split()[0]
ORACLE = HERE / 'oracle.json'

def sha_bytes(data): return hashlib.sha256(data).hexdigest()
def sha_file(path): return sha_bytes(path.read_bytes())

def read_oracle():
    assert sha_file(ORACLE) == PIN, 'oracle digest mismatch'
    o = json.loads(ORACLE.read_bytes())
    assert sha_file(ROOT / 'specification/CONTRACT.md') == o['contract_sha256'], 'contract digest mismatch'
    return o

O = read_oracle()
PROBE = {x['id']:x for x in O['local_probes']}

def snapshot(root):
    """Observe directory entries and content/mode/mtime without following links."""
    out = {}
    for d,dirs,files in os.walk(root, followlinks=False):
        for p in sorted([Path(d)/x for x in dirs+files]):
            st = p.lstat(); mode = st.st_mode
            name=p.relative_to(root).as_posix()
            if stat.S_ISLNK(mode): out[name] = ['symlink',mode,st.st_mtime_ns,os.readlink(p)]
            elif stat.S_ISREG(mode): out[name]=['file',mode,st.st_mtime_ns,sha_file(p)]
            elif stat.S_ISDIR(mode): out[name]=['directory',mode,st.st_mtime_ns]
            else: out[name]=['special',mode,st.st_mtime_ns]
    return out

def verify_draft_bytes(draft):
    manifest=draft/'MANIFEST.sha256'
    assert sha_file(manifest)==O['manifest_sha256'], 'public manifest digest mismatch'
    rows={p:h for h,p in (line.split('  ',1) for line in manifest.read_text().splitlines())}
    present={p.relative_to(draft).as_posix() for p in draft.rglob('*') if p.is_file()}
    assert present==set(rows)|{'MANIFEST.sha256'}, 'draft is not exact export'
    for p,h in rows.items():
        assert sha_file(draft/p)==h, f'official source digest mismatch: {p}'
    cases = O['official_fixture_cases']
    examples = {p.relative_to(draft).as_posix() for p in (draft/'schemas/examples').glob('*.json')}
    assert len(cases) == len(examples), 'unexpected number of official examples'
    assert {case['path'] for case in cases} == examples, 'fixture inventory differs from draft'
    for case in cases:
        name = case['path']
        assert rows[name] == case['sha256'], f'fixture digest differs from oracle: {name}'
    return rows

def environment(trap, marker):
    e=os.environ.copy()
    e['PYTHONDONTWRITEBYTECODE']='1'
    e['PYTHONPATH']=str(trap)
    e['PROTABYTE_TEST_NETWORK_MARKER']=str(marker)
    return e

def write_trap(trap):
    # Instrument Python socket connect, DNS and related methods for the actual subprocesses.
    # This is not a kernel-level network audit; attempted Python-level calls are blocked and marked.
    (trap/'sitecustomize.py').write_text('''import os, socket\nfrom pathlib import Path\ndef forbid(*args, **kwargs):\n    p=Path(os.environ['PROTABYTE_TEST_NETWORK_MARKER'])\n    with p.open('a') as f: f.write('network attempt\\n')\n    raise RuntimeError('independent verifier forbids networking')\nsocket.create_connection=forbid\nsocket.getaddrinfo=forbid\nsocket.socket.connect=forbid\nsocket.socket.connect_ex=forbid\nsocket.socket.sendto=forbid\n''')

def invoke(args, env, subject):
    cmd=[sys.executable,'-m','protabyte_cli',*map(str,args)]
    try:
        p=subprocess.run(cmd,cwd=subject,env=env, capture_output=True,timeout=15)
        raw=p.stdout.decode('utf8'); err=p.stderr.decode('utf8',errors='replace')
        try: data=json.loads(raw) if raw else None
        except ValueError: data=None
        return {'exit':p.returncode,'stdout':raw,'stderr':err,'data':data}
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        return {'harness_error':type(exc).__name__+': '+str(exc),'exit':None,'stdout':'','stderr':'','data':None}

def common(actual, expected):
    result={'exit':actual['exit']==expected['expected_exit'],'no_traceback':'Traceback (most recent call last)' not in actual['stderr']+actual['stdout']}
    data=actual['data']
    if expected['expected_status'] is None and data is None:
        result['argument_error_no_stdout']=actual['stdout']==''
    else:
        result['one_json_line']=isinstance(data,dict) and actual['stdout'].endswith('\n') and bool(actual['stdout'].strip())
        if not isinstance(data,dict): return result
        result['scope']=isinstance(data.get('scope'),str) and ((expected['expected_scope'] is None) or data.get('scope')==expected['expected_scope'])
        result['status']=data.get('status')==(expected['expected_status'] or 'error')
        result['not_conformance']=data.get('conformance_assessed') is False
        if data.get('status')=='error': result['runtime_message']=isinstance(data.get('message'),str) and bool(data['message'].strip())
    return result

def schema_metadata(checks,data,kind,record,rows,draft,valid):
    if not isinstance(data,dict): return
    schema_path=f'schemas/{kind}.schema.json'
    schema_id=json.loads((draft/schema_path).read_bytes())['$id']
    checks['schema_kind']=data.get('schema')==kind
    checks['schema_id']=data.get('schema_id')==schema_id
    checks['schema_sha256']=data.get('schema_sha256')==rows[schema_path]
    checks['record_sha256']=data.get('record_sha256')==sha_file(record)
    if not valid is None:
        errors=data.get('errors')
        checks['errors']=isinstance(errors,list) and ((not errors) if valid else bool(errors) and all(isinstance(x,dict) and isinstance(x.get('message'),str) and bool(x['message']) and any(k in x for k in ('path','pointer','json_pointer','instance_path','jsonPointer')) for x in errors))

def compact(actual, checks, id, expected):
    return {'id':id,'expected':expected,'actual':{'exit':actual['exit'],'data':actual['data'],'stderr':actual['stderr'],'stdout_if_unparsed':actual['stdout'] if actual['data'] is None else None},'checks':checks,'matched':all(checks.values())}

def official_case(case,draft,rows,env,subject):
    record=draft/case['path']; act=invoke(['spec','validate','--draft',draft,'--schema',case['kind'],record],env,subject)
    e={**case,'expected_scope':'schema-structure-only'}
    checks=common(act,e); schema_metadata(checks,act['data'],case['kind'],record,rows,draft,case['expected_exit']==0)
    return compact(act,checks,case['path'],e)

def manifest_data(paths):
    return ''.join(f'{sha_bytes(data)}  {name}\n' for name,data in sorted(paths.items())).encode()

def fixtures_for_probe(tmp):
    # Independent synthetic draft: unpinned check must accept internally consistent local manifests.
    target=tmp/'small'; target.mkdir()
    files={'a.txt':b'alpha\n','dir/b.txt':b'beta\n'}
    for path,data in files.items():
        p=target/path; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(data)
    (target/'MANIFEST.sha256').write_bytes(manifest_data(files)); return target

def verify_probe(id, draft,rows,env,subject):
    expected=PROBE[id]; notes={}
    valid_spec=[x for x in O['official_fixture_cases'] if x['kind']=='specification' and x['expected_exit']==0]
    first=draft/valid_spec[0]['path']
    invalid=draft/next(x['path'] for x in O['official_fixture_cases'] if x['kind']=='specification' and x['expected_exit']==1)
    case_valid=draft/next(x['path'] for x in O['official_fixture_cases'] if x['kind']=='case' and x['expected_exit']==0)
    with tempfile.TemporaryDirectory(prefix='protabyte-cli-probe-') as d:
        tmp=Path(d); extras=[]; check_meta=None; snapshot_target=None; expected_lists=None; checked=None
        def check_cmd(target,*args): return ['draft','check','--draft',target,*args]
        def validate_cmd(target,record,kind='specification'): return ['spec','validate','--draft',target,'--schema',kind,record]
        if id in ('full-export','full-export-pinned','wrong-pin','malformed-pin'):
            args=[]
            if id=='full-export-pinned': args=['--expected-manifest-sha256',O['manifest_sha256']]
            if id=='wrong-pin': args=['--expected-manifest-sha256','0'*64]
            if id=='malformed-pin': args=['--expected-manifest-sha256','not-a-digest']
            cmd=check_cmd(draft,*args)
            if id.startswith('full-export'): expected_lists={'missing':[],'extra':[],'changed':[]}; checked=len(rows)
            manifest_target=draft
        elif id in ('changed','missing','extra','combined-drift','empty-directory','git-directory-with-file','symlink-file','symlink-directory','symlink-root','symlink-manifest','fifo-extra','manifest-malformed-row','manifest-duplicate-path','manifest-absolute-path','manifest-traversal','manifest-self-entry','manifest-missing'):
            small=fixtures_for_probe(tmp); mp=small/'MANIFEST.sha256'; target=small
            checked=2; expected_lists={'missing':[],'extra':[],'changed':[]}
            if id=='changed':(small/'a.txt').write_bytes(b'changed'); expected_lists['changed']=['a.txt']
            elif id=='missing':(small/'a.txt').unlink(); expected_lists['missing']=['a.txt']; checked=1
            elif id=='extra':(small/'extra.txt').write_bytes(b'new'); expected_lists['extra']=['extra.txt']
            elif id=='combined-drift':
                (small/'a.txt').write_bytes(b'changed'); (small/'dir/b.txt').unlink(); (small/'new.txt').write_bytes(b'new')
                expected_lists={'missing':['dir/b.txt'],'extra':['new.txt'],'changed':['a.txt']}; checked=1
            elif id=='empty-directory': (small/'empty').mkdir()
            elif id=='git-directory-with-file': (small/'.git').mkdir(); (small/'.git/config').write_bytes(b'not a repo'); expected_lists['extra']=['.git/config']
            elif id=='symlink-file': (small/'a.txt').unlink(); (small/'a.txt').symlink_to(first)
            elif id=='symlink-directory': (small/'elsewhere').symlink_to(draft/'schemas',target_is_directory=True)
            elif id=='symlink-root': target=tmp/'linked'; target.symlink_to(small,target_is_directory=True)
            elif id=='symlink-manifest': dst=tmp/'saved-manifest'; mp.rename(dst); mp.symlink_to(dst)
            elif id=='fifo-extra': os.mkfifo(small/'unexpected-fifo')
            elif id=='manifest-malformed-row': mp.write_text(mp.read_text()+'not valid\n')
            elif id=='manifest-duplicate-path': mp.write_text(mp.read_text()+mp.read_text().splitlines()[0]+'\n')
            elif id=='manifest-absolute-path': mp.write_text(mp.read_text()+'0'*64+'  '+str((tmp/'outside.txt').absolute())+'\n')
            elif id=='manifest-traversal': mp.write_text(mp.read_text()+'0'*64+'  ../outside.txt\n')
            elif id=='manifest-self-entry': mp.write_text(mp.read_text()+'0'*64+'  MANIFEST.sha256\n')
            elif id=='manifest-missing': mp.unlink()
            cmd=check_cmd(target); manifest_target=small; snapshot_target=tmp
        elif id in ('manifest-tampered-validate','schema-tampered','schema-missing','schema-symlink','schema-external-ref-tampered','validate-selected-schema-only-no-full-draft-check'):
            # Minimal local copy of pinned manifest and selected schema. Validation checks only selected schema.
            target=tmp/'draft'; (target/'schemas').mkdir(parents=True)
            shutil.copyfile(draft/'MANIFEST.sha256',target/'MANIFEST.sha256')
            schema=target/'schemas/specification.schema.json'; shutil.copyfile(draft/'schemas/specification.schema.json',schema)
            if id=='manifest-tampered-validate': (target/'MANIFEST.sha256').write_bytes((target/'MANIFEST.sha256').read_bytes()+b'\n')
            elif id=='schema-tampered': schema.write_bytes(schema.read_bytes()+b'\n')
            elif id=='schema-missing': schema.unlink()
            elif id=='schema-symlink': schema.unlink(); schema.symlink_to(draft/'schemas/specification.schema.json')
            elif id=='schema-external-ref-tampered': schema.write_text('{"$schema":"https://json-schema.org/draft/2020-12/schema","$ref":"http://127.0.0.1:1/never-fetch"}')
            cmd=validate_cmd(target,first); snapshot_target=tmp
            if id=='validate-selected-schema-only-no-full-draft-check': check_meta=('specification',first,True)
        elif id=='unknown-schema': cmd=validate_cmd(draft,first,'arbitrary')
        elif id in ('malformed-json','duplicate-json-member','nested-duplicate-json-member','nan-json','infinity-json','trailing-json','bad-utf8','missing-record'):
            malformed={'malformed-json':b'{','duplicate-json-member':b'{"format":1,"format":2}','nested-duplicate-json-member':b'{"nested":{"x":1,"x":2}}','nan-json':b'{"x":NaN}','infinity-json':b'{"x":Infinity}','trailing-json':b'{}{}','bad-utf8':b'{"x":"\xff"}'}
            record=tmp/'bad.json'
            if id in malformed: record.write_bytes(malformed[id])
            cmd=validate_cmd(draft,record); snapshot_target=tmp
        elif id=='inspect-valid-all':
            outcomes=[]
            for x in valid_spec:
                f=draft/x['path']; act=invoke(['spec','inspect','--draft',draft,f],env,subject); checks=common(act,expected); data=act['data']
                schema_metadata(checks,data,'specification',f,rows,draft,None)
                raw=json.loads(f.read_bytes())
                if isinstance(data,dict):
                    for key in ('id','version','clauses','observationPoints','assumptions','exclusions'): checks['projection_'+key]=data.get(key)==raw[key]
                    checks['projection_effects']=data.get('effects')==raw.get('effects',[])
                    checks['projection_resolutionPoints']=data.get('resolutionPoints')==raw.get('autonomy',{}).get('resolutionPoints',[])
                    checks['no_invented_verdict']=not any(k in data for k in ('verdict','coverage','verified','conformant','acceptance'))
                outcomes.append(compact(act,checks,x['path'],expected))
            return {'id':id,'expected':expected,'subcases':outcomes,'matched':all(x['matched'] for x in outcomes)}
        elif id=='inspect-invalid':cmd=['spec','inspect','--draft',draft,invalid]; check_meta=('specification',invalid,False)
        elif id=='validate-wrong-kind-allowed':cmd=validate_cmd(draft,case_valid); check_meta=('specification',case_valid,False)
        else: raise ValueError(id)
        before=snapshot(snapshot_target) if snapshot_target else None
        act=invoke(cmd,env,subject); checks=common(act,expected); data=act['data']
        if before is not None: checks['no_path_changes']=before==snapshot(snapshot_target)
        if expected['expected_status'] in ('intact','mismatch') and isinstance(data,dict):
            checks['manifest_digest']=data.get('manifest_sha256')==sha_file(manifest_target/'MANIFEST.sha256')
            for k,v in expected_lists.items(): checks[k]=data.get(k)==sorted(v)
            checks['checked_files']=data.get('checked_files')==checked
        if check_meta: schema_metadata(checks,data,check_meta[0],check_meta[1],rows,draft,check_meta[2])
        return compact(act,checks,id,expected)

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--draft',type=Path,required=True); parser.add_argument('--output',type=Path,required=True); parser.add_argument('--workers',type=int,default=8); parser.add_argument('--subject',type=Path,default=ROOT); parser.add_argument('--fixture',action='append',default=[]); parser.add_argument('--probe',action='append',default=[])
    a=parser.parse_args()
    if not __debug__: parser.error('verification requires Python assertions enabled')
    draft=a.draft.resolve(); subject=a.subject.resolve(); rows=verify_draft_bytes(draft); before=snapshot(draft)
    requested=bool(a.fixture or a.probe)
    fixtures=[x for x in O['official_fixture_cases'] if not requested or x['path'] in a.fixture]; probes=[x['id'] for x in O['local_probes'] if not requested or x['id'] in a.probe]
    if requested and len(fixtures)+len(probes) != len(set(a.fixture or []))+len(set(a.probe or [])):
        parser.error('unknown fixture or probe')
    with tempfile.TemporaryDirectory(prefix='protabyte-cli-verifier-') as td:
        trap=Path(td); marker=trap/'attempts.txt'; write_trap(trap); env=environment(trap,marker)
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool: official=list(pool.map(lambda c:official_case(c,draft,rows,env,subject),fixtures))
        local=[verify_probe(id,draft,rows,env,subject) for id in probes]
        attempts=marker.read_text().splitlines() if marker.exists() else []
    unchanged=snapshot(draft)==before
    report={'scope':'Black-box local CLI structural/integrity tests, no actual conformance assessed; network instrumentation covers Python-level socket/DNS calls, not a kernel-level sandbox.','oracle_sha256':PIN,'manifest_sha256':O['manifest_sha256'],'source_commit':O['draft_commit'],'verified_public_source_files':len(rows),'subject_sha256':{p.relative_to(subject).as_posix():sha_file(p) for p in sorted((subject/'protabyte_cli').glob('*.py'))},'python_version':sys.version.split()[0],'official_fixtures':official,'local_probes':local,'network_attempts':attempts,'official_draft_unchanged':unchanged,'summary':{'official_total':len(official),'official_matched':sum(x['matched'] for x in official),'local_total':len(local),'local_matched':sum(x['matched'] for x in local),'inspect_subcases':sum(len(x.get('subcases',[])) for x in local),'inspect_subcases_matched':sum(sum(y['matched'] for y in x.get('subcases',[])) for x in local)}}
    with a.output.open('x') as f: json.dump(report,f,indent=2); f.write('\n')
    print(json.dumps(report['summary']), 'network attempts',len(attempts),'draft unchanged',unchanged)
    for x in official+local:
        if not x['matched']: print('MISMATCH',x['id'],{k:v for k,v in x.get('checks',{}).items() if not v},str(x.get('actual'))[:200])
    return 0 if unchanged and not attempts and all(x['matched'] for x in official+local) else 1
if __name__=='__main__': raise SystemExit(main())
