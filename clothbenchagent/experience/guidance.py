"""Lossless indexing of existing guidance; does not change its delivery switches."""
from pathlib import Path
from ..general_engineering_knowledge import general_engineering_knowledge
from ..contracts.scene_package import file_digest
from .records import upgrade,validate

MODULES={
    'intent_and_defaults':['assembly_constraints'],
    'source_to_behavior':['material_mapping','runtime_environment'],
    'asset_geometry_and_resolution':['mesh_discretization','geometry_coordinates'],
    'coordinates_and_constraints':['geometry_coordinates','assembly_constraints'],
    'physical_and_numerical_parameters':['material_mapping','numerics'],
    'parameter_transfer_and_controls':['material_mapping','numerics'],
    'time_motion_and_completion':['motion_and_time'],
    'contact_and_initialization':['contact_friction','initialization'],
    'garment_fit_and_seams':['seams_and_fit'],
    'initialization_dissipation_and_release':['initialization','seams_and_fit','numerics'],
    'minimal_experiments_and_native_types':['runtime_environment'],
    'fault_localization_and_repair':['runtime_environment','evidence_delivery'],
    'checks_and_uncertainty':['evidence_delivery','numerics'],
    'reusable_knowledge_and_working_notes':['evidence_delivery'],
    'resources_and_incremental_work':['runtime_environment'],
    'presentation_and_truthful_handoff':['evidence_delivery'],
}


def cards(dataset_id='framework_development_docs',group='engineering_guidance'):
    pack=general_engineering_knowledge();source=Path(__file__).parents[1]/'general_engineering_knowledge.py'
    if set(MODULES)!={row['id'] for row in pack['lessons']}:raise ValueError('guidance inventory changed; review migration mapping')
    result=[]
    for row in pack['lessons']:
        card=dict(schema_version='engineering-experience-v1',kind='method',title=row['id'],statement=row['guidance'],
            modules=MODULES[row['id']],tags=[row['id'],'general_engineering'],conditions=row['when'],limitations=row['avoid'],
            status='observed',origin=dict(author='external_agent',description=pack['origin']+'; version='+pack['version']+'; content='+pack['content_digest']),
            evidence=[dict(dataset_id=dataset_id,path='clothbenchagent/general_engineering_knowledge.py',sha256=file_digest(source))],
            applicability=dict(stages=['PREPARING','READY','RUNNING','EVALUATING','REPAIRING','PACKAGING'],
                source_groups=[group],runtime_identity_digest=None),case_record=None)
        card=upgrade(card,'general_guidance:'+row['id'],'lossless owner migration of existing guidance '+pack['version'])
        card['guidance_channel']='existing_general_guidance'
        card['details']['actions']=[dict(description=row['guidance'],tool='Choose available authorized tools; no executable grant.',
            parameters=[],preserved_conditions='User requirements, original guidance channel and independent acceptance are unchanged.',verification=row['evidence'])]
        card['details']['dependencies']=[dict(kind='source',identity=file_digest(source),relevance='Exact existing guidance version; no new learned result.')]
        result.append(validate(card))
    return result
