"""Frozen, source-reviewed literal slots in a Python scene driver.

This is NOT arbitrary source rewriting. The owner authorizes exact files,
immutable surrounding code, semantic fields, values and related checks before
the run. New control flow, native kernels, readers and code templates require
offline review/new registrations. Slot approval is an authority decision, not
something inferred from an innocent-looking Python variable name.
"""
import ast
import hashlib
import re
from pathlib import Path

from ..contracts.strict_io import exact_fields, canonical


def _value(value):
    if type(value) not in (bool,int,float,str,list,type(None)):
        raise ValueError('driver slot requires a bounded JSON literal')
    if isinstance(value,list) and (len(value)>16 or any(type(v) not in (int,float,bool,str) for v in value)):
        raise ValueError('driver slot supports only small flat vectors')
    if len(canonical(value)) > 4096:
        raise ValueError('driver literal exceeds bound')
    return repr(value)


def inspect_slots(text, names):
    if len(text.encode('utf-8')) > 1024*1024 or '\r' in text:
        raise ValueError('bounded LF UTF-8 Python driver required')
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as exc:
        raise ValueError('invalid Python driver: '+str(exc))
    lines, found = text.splitlines(True), {}
    for statement in tree.body:
        if (not isinstance(statement,ast.Assign) or len(statement.targets)!=1 or
                not isinstance(statement.targets[0],ast.Name) or statement.targets[0].id not in names):
            continue
        name = statement.targets[0].id
        if name in found:
            raise ValueError('ambiguous duplicate driver slot')
        line = lines[statement.lineno-1]
        match = re.fullmatch(r'('+re.escape(name)+r'\s*=\s*)([^\n]+)(\n?)',line)
        if not match:
            raise ValueError('slot must be one unindented assignment, without inline statements')
        try:
            value = ast.literal_eval(match.group(2))
        except (ValueError,SyntaxError):
            raise ValueError('driver slot is not a standalone literal')
        _value(value)
        # Reject semicolon statements and trailing comments, including an
        # expression whose text happens to contain the proposed literal.
        parsed_line = ast.parse(line)
        if len(parsed_line.body)!=1 or '#' in match.group(2):
            raise ValueError('ambiguous driver slot line')
        found[name] = {'index':statement.lineno-1,'prefix':match.group(1),'suffix':match.group(3),'value':value}
    if set(found)!=set(names):
        raise ValueError('every approved driver slot must exist exactly once at module level')
    masked = list(lines)
    for name,slot in found.items():
        masked[slot['index']] = slot['prefix']+'<owner-approved-literal:'+name+'>'+slot['suffix']
    return found,hashlib.sha256(''.join(masked).encode('utf-8')).hexdigest()


def validate_policy(policy, files, instance, repository_root):
    records = policy.get('python_driver_slots')
    if records is None:
        return {}
    if not isinstance(records,list) or not records or len(records)>16:
        raise ValueError('bounded nonempty driver patch policy required')
    checks = {c['check_id'] for c in instance['checks'] if c['mandatory']}
    result = {}
    framework = Path(__file__).resolve().parents[1]
    for record in records:
        exact_fields(record,{'file_id','path','skeleton_sha256','approved_by','slots','source_review'})
        if not record['approved_by'] or not record['source_review'] or not isinstance(record['slots'],dict) or not record['slots']:
            raise ValueError('driver slots need explicit owner review and semantic scope')
        fid = record['file_id']
        if fid in result or fid not in files or files[fid]['category']!='source':
            raise ValueError('unique inventoried driver source required')
        path = Path(files[fid]['path']).absolute()
        expected = Path(repository_root).resolve()/record['path']
        if (not path.is_file() or path.suffix!='.py' or
                any(p.is_symlink() for p in (path,)+tuple(path.parents)) or
                path.resolve()!=expected or '..' in Path(record['path']).parts or Path(record['path']).is_absolute() or
                framework==path or framework in path.parents):
            raise ValueError('only explicit task-local Python drivers may be patched; never framework/native core')
        from .skill_handoff import _protected_path
        for name,slot in record['slots'].items():
            exact_fields(slot,{'semantic_field','allowed_values','check_ids'})
            if (not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',name) or not slot['semantic_field'] or
                    _protected_path((name,slot['semantic_field']),{},fid) or
                    any(re.search(r'(^|[^a-z0-9])'+word+r'([^a-z0-9]|$)',(name+' '+slot['semantic_field']).lower())
                        for word in ('kernel','precision','backend','algorithm','integrator','solver','checker','reader'))):
                raise ValueError('protected solver/physical setting cannot become a mutable driver slot')
            if (not isinstance(slot['allowed_values'],list) or not 1<=len(slot['allowed_values'])<=32 or
                    not isinstance(slot['check_ids'],list) or not slot['check_ids'] or
                    not set(slot['check_ids']).issubset(checks)):
                raise ValueError('bounded approved values and related mandatory checks required')
            for value in slot['allowed_values']: _value(value)
        text = path.read_text(encoding='utf-8')
        actual,skeleton = inspect_slots(text,record['slots'])
        if skeleton != record['skeleton_sha256']:
            raise ValueError('driver code outside approved literal slots changed; offline re-audit required')
        for name,value in actual.items():
            if not any(canonical(value['value'])==canonical(v) for v in record['slots'][name]['allowed_values']):
                raise ValueError('current driver value outside frozen approval domain')
        result[fid] = {'path':str(path),'before':text,'record':record,'actual':actual}
    return result


def prepare_operations(operations,policy,files,instance,repository_root,targets):
    records = validate_policy(policy,files,instance,repository_root)
    documents,seen = {},set()
    for op in operations:
        exact_fields(op,{'operation','file_id','slot','before','after'})
        fid,name = op['file_id'],op['slot']
        if fid not in records or name not in records[fid]['record']['slots'] or (fid,name) in seen:
            raise ValueError('driver patch targets an unapproved or repeated source slot')
        seen.add((fid,name))
        record = records[fid]
        slot = record['record']['slots'][name]
        actual = record['actual'][name]
        if not targets.intersection(slot['check_ids']):
            raise ValueError('driver edit unrelated to supported diagnosis')
        if canonical(actual['value'])!=canonical(op['before']):
            raise ValueError('driver original literal differs from proposal')
        if not any(canonical(op['after'])==canonical(v) for v in slot['allowed_values']):
            raise ValueError('driver replacement outside frozen semantic permission')
        if canonical(op['before'])==canonical(op['after']):
            continue
        lines = documents.setdefault(fid,record['before'].splitlines(True))
        lines[actual['index']] = actual['prefix']+_value(op['after'])+actual['suffix']
    changes = []
    for fid,lines in documents.items():
        text = ''.join(lines)
        record = records[fid]
        if inspect_slots(text,record['record']['slots'])[1]!=record['record']['skeleton_sha256']:
            raise ValueError('driver patch changed protected surrounding code')
        if text!=record['before']:
            changes.append({'file_id':fid,'path':record['path'],'before':record['before'],'after':text})
    return changes
