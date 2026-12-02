"""Small provenance-bearing experience cards; no raw meshes or executable grants."""
import re
from pathlib import PurePosixPath

from ..contracts.strict_io import exact_fields,validate_data

MODULES = ('geometry_coordinates', 'mesh_discretization', 'material_mapping',
    'assembly_constraints', 'contact_friction', 'seams_and_fit', 'motion_and_time',
    'initialization', 'numerics', 'runtime_environment', 'evidence_delivery')
STATUSES = ('hypothesis', 'observed', 'validated_within_scope', 'conflicted', 'stale', 'withdrawn')


def text(value, label, limit=3000):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > limit:
        raise ValueError('bounded nonempty '+label+' required')
    return value


def strings(value, label, allowed=None, maximum=16):
    if not isinstance(value, list) or not value or len(value)>maximum:
        raise ValueError('bounded nonempty '+label+' required')
    for item in value:
        text(item, label, 256)
        if allowed is not None and item not in allowed:
            raise ValueError('unknown '+label+': '+item)
    if len(set(value))!=len(value):
        raise ValueError('duplicate '+label)


def validate(card):
    validate_data(card)
    version=card.get('schema_version') if isinstance(card,dict) else None
    optional={'revision','details','guidance_channel'} if version=='engineering-experience-v2' else set()
    exact_fields(card, {'schema_version', 'kind', 'title', 'statement', 'modules', 'tags',
        'conditions', 'limitations', 'status', 'origin', 'evidence', 'applicability', 'case_record'}|optional)
    if version not in ('engineering-experience-v1','engineering-experience-v2') or card['kind'] not in ('case', 'method', 'repository_fact','operation'):
        raise ValueError('unknown engineering reference schema or kind')
    for key in ('title', 'statement', 'conditions', 'limitations'):
        text(card[key], key)
    strings(card['modules'], 'modules', MODULES)
    strings(card['tags'], 'tags')
    if card['status'] not in STATUSES:
        raise ValueError('unknown evidence status')
    origin=card['origin'];exact_fields(origin, {'author', 'description'})
    if origin['author'] not in ('external_agent', 'internal_agent', 'human', 'native_documentation', 'unknown'):
        raise ValueError('explicit experience origin required')
    text(origin['description'], 'origin description')
    app=card['applicability'];exact_fields(app, {'stages', 'source_groups', 'runtime_identity_digest'},
        {'binding_scope'} if version=='engineering-experience-v2' else set())
    binding_scope=app.get('binding_scope','native_behavior')
    if binding_scope not in ('native_behavior','source_text_only'):raise ValueError('explicit source-only or native-behavior binding required')
    strings(app['stages'], 'stages', ('PREPARING', 'READY', 'RUNNING', 'EVALUATING', 'REPAIRING', 'PACKAGING'))
    strings(app['source_groups'], 'source_groups')
    identity=app['runtime_identity_digest']
    if identity is not None and (not isinstance(identity,str) or not re.fullmatch('[0-9a-f]{64}',identity)):
        raise ValueError('valid runtime identity required')
    if card['kind']=='repository_fact' and identity is None and binding_scope!='source_text_only':
        raise ValueError('repository facts must be bound to a runtime/source version')
    if not isinstance(card['evidence'],list) or not 1<=len(card['evidence'])<=16:
        raise ValueError('experience needs bounded evidence references')
    for ref in card['evidence']:
        exact_fields(ref, {'dataset_id', 'path', 'sha256'})
        text(ref['dataset_id'], 'dataset ID', 128);text(ref['path'], 'evidence path', 512)
        path=PurePosixPath(ref['path'])
        if path.is_absolute() or '..' in path.parts or path.as_posix()!=ref['path'] or '\\' in ref['path']:
            raise ValueError('dataset-relative evidence path required')
        if not isinstance(ref['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',ref['sha256']):
            raise ValueError('evidence content digest required')
    if card['kind']=='case':
        exact_fields(card['case_record'], {'raw_status', 'initialization_gate_passed', 'dynamics_gate_passed',
            'errors', 'source_schema', 'evidence_scope'})
        for key in ('initialization_gate_passed','dynamics_gate_passed'):
            if card['case_record'][key] is not None and type(card['case_record'][key]) is not bool:
                raise ValueError('gate outcome must be bool or unknown, not coerced')
        if card['status'] not in (('observed',) if version=='engineering-experience-v1' else ('observed','conflicted','stale','withdrawn')):
            raise ValueError('an imported case cannot self-promote into a general verified method')
        case=card['case_record']
        if case['raw_status'] is not None:text(case['raw_status'],'raw status',500)
        text(case['source_schema'],'source schema',256);text(case['evidence_scope'],'evidence scope')
        if case['errors'] is not None and not isinstance(case['errors'],list):raise ValueError('errors must be a retained list or unknown')
    elif card['case_record'] is not None:
        raise ValueError('only case cards carry a historical result')
    if version=='engineering-experience-v2':
        validate_details(card)
        if binding_scope=='source_text_only' and not any(d['kind']=='source' for d in card['details']['dependencies']):
            raise ValueError('source-only fact requires explicit source identity; it cannot assert runtime behavior')
    return card


def hashes(value,label,maximum=16):
    if not isinstance(value,list) or len(value)>maximum or len(set(value))!=len(value) or any(
            not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in value):
        raise ValueError('bounded distinct content identities required: '+label)


def validate_details(card):
    revision=card['revision'];exact_fields(revision,{'entry_id','number','supersedes','conflicts_with','editor'})
    key=revision['entry_id'];text(key,'logical entry ID',160)
    if not re.fullmatch('[A-Za-z0-9_.:-]+',key):raise ValueError('safe stable logical entry ID required')
    if type(revision['number']) is not int or not 1<=revision['number']<=10000:raise ValueError('positive bounded revision required')
    for name in ('supersedes','conflicts_with'):hashes(revision[name],name)
    if bool(revision['supersedes'])!=(revision['number']>1):raise ValueError('later revisions must explicitly retain their predecessors')
    text(revision['editor'],'revision editor',500)
    if card['status']=='conflicted' and not revision['conflicts_with']:raise ValueError('conflict needs an explicit counter-record')
    if card['guidance_channel'] not in ('engineering_reference','existing_general_guidance'):
        raise ValueError('explicit guidance channel required; migration does not alter switches')
    details=card['details'];exact_fields(details,{'observations','hypotheses','actions','dependencies'})
    n=len(card['evidence'])
    def refs(items):
        if not isinstance(items,list) or len(items)>16 or any(type(i) is not int or not 0<=i<n for i in items):
            raise ValueError('evidence indices must address this card')
    def quantities(items):
        if not isinstance(items,list) or len(items)>32:raise ValueError('bounded quantities required')
        seen={}
        for q in items:
            exact_fields(q,{'name','value','unit','scope','evidence_indices'})
            for name in ('name','unit','scope'):text(q[name],name,500)
            vals=q['value'] if isinstance(q['value'],list) else [q['value']]
            if not 1<=len(vals)<=16 or any(type(v) not in (int,float) for v in vals):raise ValueError('explicit finite numerical quantity required')
            if not q['evidence_indices']:raise ValueError('quantity requires a recorded source')
            refs(q['evidence_indices']);key=(q['name'],q['scope'])
            if key in seen and seen[key]!=q['unit']:raise ValueError('same quantity/scope has conflicting units; explicitly convert or separate scope')
            seen[key]=q['unit']
    quantities(details['observations'])
    for name in ('hypotheses','actions','dependencies'):
        if not isinstance(details[name],list) or len(details[name])>16:raise ValueError('bounded '+name+' required')
    for row in details['hypotheses']:
        exact_fields(row,{'claim','status','support','counterevidence','discriminating_check'})
        text(row['claim'],'hypothesis');text(row['discriminating_check'],'discriminating check')
        if row['status'] not in ('hypothesis','supported_within_scope','rejected'):raise ValueError('explicit hypothesis status required')
        refs(row['support']);refs(row['counterevidence'])
        if row['status']=='supported_within_scope' and not row['support']:raise ValueError('supported hypothesis needs evidence')
    for row in details['actions']:
        exact_fields(row,{'description','tool','parameters','preserved_conditions','verification'})
        for name in ('description','tool','preserved_conditions','verification'):text(row[name],name)
        quantities(row['parameters'])
    for row in details['dependencies']:
        exact_fields(row,{'kind','identity','relevance'})
        if row['kind'] not in ('source','build','asset','checker','tool'):raise ValueError('known dependency kind required')
        hashes([row['identity']],'dependency');text(row['relevance'],'dependency relevance')


def upgrade(card,entry_id,editor):
    """Explicit owner migration retaining all original content; no inferred facts."""
    import copy
    validate(card)
    if card['schema_version']!='engineering-experience-v1':raise ValueError('only a legacy card can be upgraded')
    value=copy.deepcopy(card);value.update(schema_version='engineering-experience-v2',
        revision=dict(entry_id=entry_id,number=1,supersedes=[],conflicts_with=[],editor=editor),
        details=dict(observations=[],hypotheses=[],actions=[],dependencies=[]),guidance_channel='engineering_reference')
    return validate(value)
