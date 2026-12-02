"""Solver-neutral validation dispatch; compatibility names retain C-IPC scope."""
from pathlib import Path
from importlib import import_module
from .contracts import strict_io
from .adapter_validation_registry import provider,base_for_suite


def run(workspace,job,output,checkpoint):
    from .adapter_reference_validation import archived_probe
    probe=archived_probe(workspace,job)
    implementation=provider(probe['manifest'])['base']
    if implementation is None:raise ValueError('VALIDATION_CAPABILITY_GAP: provider currently supports explicitly authorized target validation, not reusable adapter qualification')
    return import_module(implementation).run(workspace,job,output,checkpoint)


def verify(output):
    plan=strict_io.load(Path(output)/'plan.json')
    return base_for_suite(plan.get('schema_version')).verify(output)


def extend(workspace,job,output,checkpoint,base_path,capabilities):
    from .adapter_reference_validation import archived_probe
    previous=verify(base_path);probe=archived_probe(workspace,job)
    missing=set(capabilities)-set(previous['decision']['capabilities'])
    available=provider(probe['manifest']).get('extensions',{})
    modules={available[c] for c in missing if c in available}
    if not missing or not missing<=set(available) or len(modules)!=1:
        raise ValueError('no single reviewed extension for the requested missing capability set')
    return import_module(next(iter(modules))).run(workspace,job,output,checkpoint,base_path)


def reassess(workspace,job,output,checkpoint,previous):
    module=base_for_suite(strict_io.load(Path(previous)/'plan.json')['schema_version'])
    if not hasattr(module,'reassess'):raise ValueError('no reviewed retained-evidence policy revision for this suite')
    return module.reassess(workspace,job,output,checkpoint,previous)


# Legacy finite-suite callers, not universal defaults or capability promises.
from .cipc_adapter_base_validation import fixture_cases,decide,check_case,SUITE,CAPABILITIES,LIMITATIONS
