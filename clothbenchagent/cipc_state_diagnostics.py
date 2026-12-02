"""Read-only diagnostic view of the audited fresh-shell witness.

No copied observation verdicts or requested settings are evidence. This reader
rederives the first native frame and matches the already checked state digest.
"""
from .contracts.strict_io import loads
from .native_cipc import snapshot_rows


def initial_input(path, run_id, row):
    with path.open(encoding='utf-8') as stream:
        text = stream.readline(32*1024*1024 + 1)
    if len(text) > 32*1024*1024 or not text.endswith('\n'):
        raise ValueError('initial witness exceeds diagnostic bound or is incomplete')
    data = loads(text)
    if (data.get('schema_version') != 'cipc-native-v1' or data.get('run_id') != run_id or
            data.get('time') != 0 or data.get('coordinate_space') != 'world' or data.get('length_unit') != 'm'):
        raise ValueError('initial native diagnostic identity mismatch')
    rows = snapshot_rows(data['native_snapshot'], data['components'], data['time'],
                         data['settings'], data['center_definition'])
    matches = [r for r in rows if r['kind']=='execution_state' and r['subjects']==row['subjects']]
    if (len(matches)!=1 or matches[0]['value']!=row['value'] or
            row['value'].get('state_scope')!='complete_integration_state_v1'):
        raise ValueError('initial diagnostic is not bound to the checked native state')
    return data['native_snapshot']['integration_input']
