"""Read-only independent provenance audit before releasing local duplicates."""
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.archive_completed_msc import SOURCE,RECORDS,NAMES,manifest,mounted,write_new,digest_file
from tools.report_msc_from_zero import audit as fresh_audit
from tools.report_msc_reliability import audit_repair
from tools.build_handoff_evidence import junit_cases


if __name__=='__main__':
    for name in NAMES:
        manifest(name); mounted(name)
    main=SOURCE/NAMES[0]
    proofs={}
    for arm in ('on','off'):
        for number in range(1,4):
            name='fresh_{}_{:02d}'.format(arm,number)
            result=fresh_audit(main/name)
            if not result['engineering_full_flow_success']:
                raise ValueError('fresh provenance failed after migration')
            proofs[name]={'passed':True,'steps':next(e['completed_steps'] for e in result['executions'] if e['stage']=='formal')}
            name='faults_{}/repair_{:02d}'.format(arm,number)
            result=audit_repair(main/name,ROOT/'output/msc_interface_repair_20260929_r01/fresh_01')
            if not result['real_model_repair_succeeded']:
                raise ValueError('repair provenance failed after migration')
            proofs[name]={'passed':True}
    env=dict(os.environ)
    env.update(CBA_COMPLETION_PILOT_REPORT=str(main/'completion_report_002.json'),
        CBA_COMPLETION_BOUNDARY_ROOT=str(SOURCE/NAMES[1]),CBA_COMPLETION_RECOVERY_ROOT=str(SOURCE/NAMES[2]),
        CBA_TRANSLATION_EXTENSION_ROOT=str(SOURCE/NAMES[3]))
    junit=RECORDS/'post_mount_tests.xml'
    if junit.exists(): raise ValueError('preserve old audit runs, do not overwrite')
    completed=subprocess.run([sys.executable,'-m','pytest','-q','--tb=short','tests/test_msc_archive.py',
        'tests/test_msc_pilot_evidence.py','tests/test_msc_translation_evidence.py',
        'tests/test_msc_completion_evidence.py','--junitxml='+str(junit)],cwd=str(ROOT),env=env)
    suite=junit_cases(junit)
    passed=completed.returncode==0 and set(suite['summary'])=={'PASS'}
    write_new(RECORDS/'post_mount_audit.json',{'passed':passed,'source_provenance':proofs,
        'tests':{k:v for k,v in suite.items() if k!='cases'},
        'manifest_sha256':{name:digest_file(RECORDS/(name+'.manifest.json')) for name in NAMES},
        'new_model_calls':0,'new_solver_executions':0})
    sys.exit(0 if passed else 1)
