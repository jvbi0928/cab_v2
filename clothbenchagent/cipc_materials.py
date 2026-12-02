"""Static C-IPC material survey; never import/execute a native demo.

Local native source snapshots are public construction evidence, not Skill
contents or transferable numerical defaults for other solvers.
"""
import ast
from pathlib import Path

from .contracts.scene_package import file_digest, immutable_json


SOURCES = {
    'native_material_base.py': 'Python/Drivers/FEMDiscreteShellBase.py',
    'native_material_stack.py': 'Projects/FEMShell/18_sphere_on_cloth_stack.py',
    'native_material_pull.py': 'Projects/FEMShell/1_table_cloth_pull.py',
    'native_material_twist.py': 'Projects/FEMShell/2_twisted_cylinder.py',
    'native_material_shell.h': 'Library/FEM/Shell/DISCRETE_SHELL.h',
    'native_material_bending.h': 'Library/FEM/Shell/BENDING.h',
}


def literal_assignments(path, attribute=False):
    results = {}
    for node in ast.walk(ast.parse(Path(path).read_text())):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if attribute and isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == 'self':
            name = target.attr
        elif not attribute and isinstance(target, ast.Name):
            name = target.id
        else:
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, TypeError, SyntaxError):
            continue
        # The first literal default, not later command-line overrides.
        results.setdefault(name, {'value': value, 'line': node.lineno})
    return results


def survey(repository):
    repository = Path(repository).absolute()
    sources = {}
    for key, relative in SOURCES.items():
        path = repository / relative
        if any(p.is_symlink() for p in (path,)+tuple(path.parents)):
            raise ValueError('native material survey does not follow symlinks')
        sources[key] = {'path': str(path), 'sha256': file_digest(path), 'bytes': path.stat().st_size,
                        'repository_relative': relative}
    defaults = literal_assignments(repository/SOURCES['native_material_base.py'], True)
    fields = {'density': 'cloth_density_iso', 'thickness': 'cloth_thickness_iso',
              'base_youngs_modulus': 'cloth_Ebase_iso', 'poisson_ratio': 'cloth_nubase_iso',
              'strain_limit': 'cloth_SL_iso', 'listed_membrane_multiplier': 'cloth_membEMult_iso'}
    names = ('cotton', 'wool', 'wool_lycra', 'polyester', 'paper')
    if any(len(defaults[field]['value']) != len(names) for field in fields.values()):
        raise ValueError('native preset layout changed; review extraction')
    presets = [dict({'index': i, 'native_label': name}, **{k: defaults[v]['value'][i] for k,v in fields.items()})
               for i,name in enumerate(names)]
    demos = {}
    for key in ('native_material_stack.py', 'native_material_pull.py', 'native_material_twist.py'):
        values = literal_assignments(repository/SOURCES[key])
        demos[key] = {k: values[k] for k in ('clothI', 'membEMult', 'bendEMult')}
    laws = {}
    markers = {'native_material_shell.h': 'k = E * std::pow(thickness, 3)',
               'native_material_bending.h': 'const T k = bendingStiffMult *'}
    for key, marker in markers.items():
        lines = (repository/SOURCES[key]).read_text().splitlines()
        found = [(i+1, text.strip()) for i,text in enumerate(lines) if marker in text]
        if not found:
            raise ValueError('native constitutive expression changed; review required')
        laws[key] = [{'line': line, 'expression': text} for line,text in found]
    return {'schema_version': 'cipc-material-source-survey-v1', 'repository': str(repository),
            'sources': sources, 'isotropic_presets': presets, 'preset_locations': {k: defaults[v]['line'] for k,v in fields.items()},
            'demo_defaults': demos, 'bending_law_locations': laws,
            'range_status': 'example_values_not_validated_range', 'solver_executions': 0,
            'limitations': ['Native labels are not independent real-fabric calibration.',
                'Demo multipliers are example values, not safe bounds or universal defaults.',
                'Membrane E and bending multiplier are coupled; bending scales as E * thickness^3 * multiplier.',
                'Physical shell thickness and IPC contact distance have different meanings.']}


def export_sources(repository, output):
    """Copy a bounded allowlist inside the framework root for its source reader."""
    report = survey(repository)
    output = Path(output).absolute()
    if any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('redirected native source snapshot destination')
    output.mkdir(parents=True, exist_ok=False)
    dependencies = {}
    for key, record in report['sources'].items():
        if record['bytes'] > 128*1024:
            raise ValueError('native source exceeds bounded reader allowance')
        path = output/key
        with path.open('xb') as stream:
            stream.write(Path(record['path']).read_bytes())
        if file_digest(path) != record['sha256']:
            raise ValueError('native source changed while snapshotting')
        dependencies[key] = {'path': str(path), 'sha256': record['sha256'], 'category': 'source'}
    immutable_json(output/'survey.json', report)
    return report, dependencies


def prescribed_review(profile, dependencies, report):
    """Historical development contract: explicit selection, suitability unproved."""
    units = {'density': 'kg/m^3', 'youngs_modulus': 'Pa', 'poisson_ratio': '1',
             'thickness': 'm', 'bending_multiplier': '1', 'strain_limit': '1'}
    meanings = {'density': 'volume density; areal mass = density * shell thickness',
                'youngs_modulus': 'membrane Young modulus; also enters base hinge stiffness',
                'poisson_ratio': 'isotropic plane-stress Poisson ratio',
                'thickness': 'physical shell thickness, not IPC collision thickness',
                'bending_multiplier': 'multiplies hinge stiffness based on E * thickness^3',
                'strain_limit': 'native singular-value strain barrier limit'}
    parameters = []
    preset_fields = {'density':'density', 'youngs_modulus':'base_youngs_modulus',
                     'poisson_ratio':'poisson_ratio', 'thickness':'thickness', 'strain_limit':'strain_limit'}
    for key, value in profile['cloth'].items():
        refs = ['native_material_base.py', 'native_material_stack.py']
        if key == 'bending_multiplier':
            refs += ['native_material_shell.h', 'native_material_bending.h']
        locators = {'native_material_base.py': 'FEMDiscreteShellBase.__init__, line '+str(report['preset_locations'][preset_fields.get(key,'base_youngs_modulus')]),
            'native_material_stack.py': 'lines 60-67: isotropic initialize; bendingStiffMult = bendEMult / membEMult',
            'native_material_shell.h': 'line '+str(report['bending_law_locations']['native_material_shell.h'][0]['line'])+': hinge k initialization',
            'native_material_bending.h': 'line '+str(report['bending_law_locations']['native_material_bending.h'][0]['line'])+': bendingStiffMult consumer'}
        parameters.append({'file_id': 'config', 'pointer': '/cloth/'+key, 'value': value, 'unit': units[key],
            'meaning': meanings[key], 'selection_basis': 'task_prescribed',
            'source_refs': [{'dependency_id': r, 'sha256': dependencies[r]['sha256'],
                'locator': locators[r]} for r in refs],
            'example_values': [value], 'range_status': report['range_status'],
            'rationale': 'Retained explicit development contract, not autonomous material selection. '
                'Cotton index 0, membrane scale .01, bending scale 1; report suitability gaps, do not tune during repair.'})
    return {'schema_version': 'material-selection-v1', 'profile_id': 'cipc-isotropic-cotton-development-prescribed-v1',
            'selected_by': 'engineering owner before construction', 'parameters': parameters,
            'validation': {'status': 'not_evaluated', 'evidence_refs': [],
                'limitations': ['Mapping/integration checks do not validate target fabric behavior.',
                               'Source example is not a scene-specific calibration or physical ground truth.']}}


def prepare_material_inputs(repository, root, profile):
    """Survey before task freeze; recheck the SAME evidence at construction."""
    from .contracts.strict_io import load
    from .material_review import validate_material_review
    root = Path(root).absolute(); folder = root/'native_material_sources'
    if folder.exists():
        if any(p.is_symlink() for p in (folder,)+tuple(folder.parents)):
            raise ValueError('redirected material source snapshot')
        report = survey(repository)
        if load(folder/'survey.json') != report or {p.name for p in folder.iterdir()} != set(SOURCES)|{'survey.json'}:
            raise ValueError('material survey changed since pre-freeze preparation')
        dependencies = {}
        for key, entry in report['sources'].items():
            path = folder/key
            if path.is_symlink() or file_digest(path) != entry['sha256']:
                raise ValueError('pre-freeze material source snapshot changed')
            dependencies[key] = {'path':str(path),'sha256':entry['sha256'],'category':'source'}
    else:
        report, dependencies = export_sources(repository, folder)
    review = prescribed_review(profile, dependencies, report)
    validate_material_review(review,dependencies,{'config':{'category':'config','path':'config.json'}})
    immutable_json(root/'material_review.json',review)
    return review, dependencies
