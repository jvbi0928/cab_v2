"""Versioned fresh-paper provenance at the parent/native-child boundary."""
from pathlib import Path

from .contracts.scene_package import file_digest
from .contracts.strict_io import load


def validate_parent_production(base):
    receipt_path=Path(base['production_receipt']);request_path=Path(base['production_request'])
    if any(p!=p.resolve() for p in (receipt_path,request_path)):
        raise ValueError('redirected parent production evidence')
    if (file_digest(receipt_path)!=base['production_receipt_sha256'] or
            file_digest(request_path)!=base['production_request_sha256']):
        raise ValueError('parent production evidence changed')
    receipt=load(receipt_path);schema=receipt.get('schema_version');stage=receipt_path.parent/'mesh/stage.obj'
    if (schema not in ('registered-paper-production-v1','registered-paper-production-v2') or
            receipt.get('newly_generated') is not True or receipt.get('reused_garment') is not False or
            receipt.get('source_garment_assets')!=[] or receipt.get('request_sha256')!=file_digest(request_path) or
            receipt.get('artifacts',{}).get('mesh/stage.obj')!=file_digest(stage) or
            base['inputs'].get(str(stage))!=file_digest(stage)):
        raise ValueError('unbound parent fresh paper production')
    if schema=='registered-paper-production-v2':
        from .sewn_catalog_production import verify_production
        request=load(request_path)
        if not isinstance(request.get('binding',{}).get('parameters',{}).get('items'),list):
            raise ValueError('v2 production requires explicit bound catalog items')
        verify_production(receipt_path.parent,request_path,request['binding'])
    record=dict(receipt=str(receipt_path),sha256=file_digest(receipt_path),
        generated_in_parent_workflow=True,generated_inside_this_native_child=False)
    return record,{str(p):file_digest(p) for p in (receipt_path,request_path,stage)}
