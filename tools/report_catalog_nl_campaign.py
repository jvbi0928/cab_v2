"""Read-only evidence export for a settled development campaign, not a leaderboard."""
import argparse
import csv
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load


def summarize(root):
    terminal=load(root/'result.json');request=load(root/'request.json')
    budget=terminal['proposal_budget'];accounting=budget.get('token_accounting',{})
    record=dict(case_id=root.name,trial_id=root.parent.name+'__'+root.name,
        original_text=request['original_text'],status=terminal['status'],
        error=terminal.get('error'),natural_language_parent=terminal.get('natural_language_only_scene_input',False),
        model_calls=budget['totals']['calls'],accounted_tokens=budget['totals']['tokens'],
        confirmed_tokens=accounting.get('confirmed_total_tokens'),token_usage_complete=accounting.get('complete',False),
        human_candidate_takeover=terminal.get('candidate_takeover',False),
        data_split='development_not_held_out',formal_scientific_acceptance=False,
        evidence={str(root/n):file_digest(root/n) for n in ('request.json','result.json','authority.json')})
    for name in ('normalized_plan.json','primary_provenance.json','independent_provenance.json','compiled_proposal.json',
            'native_binding.json','workflow_acceptance.json','production/garment_dimensions.json','production/body_profile_receipt.json',
            'production/production_receipt.json'):
        p=root/name
        if p.is_file():record['evidence'][str(p)]=file_digest(p)
    path=root/'simulation/dynamics_audit.json'
    if path.exists():
        audit=load(path);execution=root/'simulation/execution.json'
        if audit['execution_sha256']!=file_digest(execution):raise ValueError('execution no longer bound by audit')
        record['evidence'][str(path)]=file_digest(path);record['evidence'][str(execution)]=file_digest(execution)
        rows=[r for r in audit['samples'] if r['phase']=='body_motion']
        if len(rows)!=audit['motion_steps']:raise ValueError('motion counts disagree')
        record.update(actual_motion_steps=audit['motion_steps'],motion_duration_s=audit['motion_duration_s'],
            continuous_stable_seconds=audit['accepted_static_duration_s'],audit_errors=audit['errors'],
            engineering_gate_passed=audit['dynamics_gate_passed'],
            motion_seam_peak_mm=1000*max((r['seam_max_m'] for r in rows),default=0.) if rows else None,
            motion_frames_over_2mm=sum(r['seam_max_m']>.002 for r in rows),
            motion_frames_over_3mm=sum(r['seam_max_m']>.003 for r in rows),
            body_coordinate_error_peak_mm=1000*max((r['body_max_error_m'] for r in rows),default=0.) if rows else None,
            body_intersections=sum(r['geometry']['body_triangle_intersections'] for r in rows),
            cloth_intersections=sum(r['geometry']['nonadjacent_cloth_intersections'] for r in rows))
        if terminal['status']=='ACCEPTED':
            acceptance=load(root/'workflow_acceptance.json')
            if audit['errors'] or not audit['dynamics_gate_passed'] or acceptance['native_audit_sha256']!=file_digest(path):
                raise ValueError('accepted parent disagrees with audit')
    delivery=root/'delivery/receipt.json'
    if delivery.exists():
        receipt=load(delivery)
        if receipt['native_result_sha256']!=file_digest(root/'result.json'):raise ValueError('video terminal binding changed')
        for name,sha in receipt['videos'].items():
            p=root/'delivery'/(name+'.mp4')
            if file_digest(p)!=sha:raise ValueError('delivered video changed')
            record['evidence'][str(p)]=sha
        record['evidence'][str(delivery)]=file_digest(delivery)
    return record


def report(root,output):
    if output.exists() or output!=output.resolve():raise ValueError('fresh supplement output required')
    plan=load(root/'campaign_plan.json');result=load(root/'campaign_result.json');records=[]
    if not result.get('cases'):raise ValueError('no terminal campaign cases')
    for row in result['cases']:
        case=root/row['case_id']
        if not (case/'result.json').exists():continue
        record=summarize(case);text=root/'inputs'/(row['case_id']+'.txt')
        if file_digest(text)!=plan['input_hashes'][row['case_id']] or text.read_text().strip()!=record['original_text']:
            raise ValueError('original text changed')
        records.append(record)
    output.mkdir(parents=True)
    immutable_json(output/'records.json',dict(records=records,campaign_plan_sha256=file_digest(root/'campaign_plan.json'),
        campaign_result_sha256=file_digest(root/'campaign_result.json'),reporter_sha256=file_digest(__file__),
        publication_review_required=True,
        limitations=['Development/calibration cases, not an unbiased success-rate denominator.',
            'Body/motion/third-party license and local-path sanitization required before public supplement.',
            'Intersection sums count detected triangle-pair events, not independent incidents or penetration depths.',
            'Confirmed token counts are provider telemetry including cached input, not independently verified billing.',
            'No file was uploaded by this exporter.']))
    columns=['trial_id','case_id','status','model_calls','accounted_tokens','confirmed_tokens','token_usage_complete',
        'actual_motion_steps','continuous_stable_seconds','motion_seam_peak_mm','motion_frames_over_2mm',
        'motion_frames_over_3mm','body_coordinate_error_peak_mm','body_intersections','cloth_intersections','error']
    with (output/'summary.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore');writer.writeheader();writer.writerows(records)
    return dict(records=len(records),output=str(output))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();print(report(a.root.resolve(),a.output.absolute()))
