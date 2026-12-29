# SPDX-FileCopyrightText: 2026 Protabyte, LLC
# SPDX-License-Identifier: Apache-2.0

"""Reproduce planted faults in isolated subject copies, never edit subject or draft."""
from pathlib import Path
import argparse, hashlib, json, shutil, subprocess, sys, tempfile
HERE=Path(__file__).resolve().parent; ROOT=HERE.parent

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    if not __debug__: raise SystemExit('verification requires Python assertions enabled')
    p=argparse.ArgumentParser();p.add_argument('--draft',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True);a=p.parse_args();a.output_dir.mkdir(parents=False,exist_ok=False); draft=a.draft.resolve()
    oracle=json.loads((HERE/'oracle.json').read_text()); target=next(x['path'] for x in oracle['official_fixture_cases'] if x['expected_exit']==1)
    controls=[('ignore-schema-digest','if digest != entries[path]:','if False and digest != entries[path]:','--probe','schema-tampered'),('always-schema-valid','invalid = bool(errors)','invalid = False','--fixture',target)]
    results=[]
    for label,needle,repl,flag,value in controls:
        with tempfile.TemporaryDirectory(prefix='protabyte-cli-negative-') as td:
            scratch=Path(td); shutil.copytree(ROOT/'protabyte_cli',scratch/'protabyte_cli',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            src=scratch/'protabyte_cli/cli.py'; original=src.read_text(); assert original.count(needle)==1,(label,'not exact one-line control'); src.write_text(original.replace(needle,repl,1))
            evidence=a.output_dir.resolve()/(label+'.json'); process=subprocess.run([sys.executable,'-B',str(HERE/'verify.py'),'--draft',str(draft),'--subject',str(scratch),'--output',str(evidence),flag,value],capture_output=True,text=True,timeout=45)
            report=json.loads(evidence.read_text()); record=(report['official_fixtures']+report['local_probes'])[0]; checks=record['checks']
            detected=process.returncode==1 and not record['matched'] and not checks['exit'] and record['actual']['exit'] is not None and report['official_draft_unchanged'] and not report['network_attempts']
            results.append({'name':label,'mutation':{'before':needle,'after':repl},'original_source_sha256':sha(ROOT/'protabyte_cli/cli.py'),'mutated_source_sha256':sha(src),'expected_observation':'independent verifier rejects altered subject','actual_verifier_exit':process.returncode,'record':record['id'],'detected':detected,'report_file':evidence.name,'report_sha256':sha(evidence),'stdout':process.stdout,'stderr':process.stderr})
    summary={'scope':'Two controlled defects on temporary copies, actual black-box mismatches not a binary conformance assessment.','controls':results,'detected':sum(r['detected'] for r in results),'total':len(results)}
    with (a.output_dir/'summary.json').open('x') as f: json.dump(summary,f,indent=2);f.write('\n')
    print(json.dumps({'detected':summary['detected'],'total':summary['total']})); return 0 if summary['detected']==summary['total'] else 1
if __name__=='__main__': raise SystemExit(main())
