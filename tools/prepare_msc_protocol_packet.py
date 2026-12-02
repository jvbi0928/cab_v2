"""Prepare an explicit MSC generated-seven-assets protocol candidate.

No owner approval is fabricated, no original draft/experiment is overwritten,
and no changed physical threshold is inferred from a successful simulation.
"""
import argparse
import copy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.package_review import review_scene_package, review_markdown
from clothbenchagent.scene_production import verified_production_binding


def prepare(baseline, output):
    baseline, output = Path(baseline).resolve(), Path(output).absolute()
    instance = load(baseline/'frozen_instance.json')
    construction = load(baseline/'construction/construction_record.json')
    if load(baseline/'construction/build_summary.json')['status'] != 'ACCEPTED':
        raise ValueError('actual accepted engineering lineage required')
    verified_production_binding(construction['candidate']['plan']['production_binding'], instance)
    source = baseline/'production/scene_package.draft.json'
    proposal = load(source)
    if len(proposal['assets']) != 7 or len(proposal['checks']) != 52:
        raise ValueError('expected the explicitly scoped seven-asset, 52-check development profile')
    candidate = copy.deepcopy(proposal)
    candidate.update(package_id='multilayer_sphere_compression_generated7', package_version='0.4.0', definition_status='draft')
    candidate['notes'] = ('Owner-review candidate for the generated seven-asset MSC variant. Same checks, thresholds, physical settings and discretization as the recorded development instance. '
                          'Not approved for formal scientific evaluation; not a general remeshing or canonical Houdini-asset equivalence claim.')
    assert candidate['checks'] == proposal['checks'] and candidate['parameters'] == proposal['parameters']
    review = review_scene_package(candidate)
    unresolved = [key for key, value in candidate['parameters'].items() if value.get('required') and 'default' not in value]
    frozen_config = load(construction['candidate']['input_files']['config']['path'])
    decisions = [
        {'id': 'profile_scope', 'proposed': 'Use this exact generated-cloth/6000-tet-ball variant as the first MSC protocol; discretization changes require a new reviewed variant.', 'status': 'OWNER_REVIEW'},
        {'id': 'acceptance_scope', 'proposed': 'Engineering scene/motion integrity at 0.1 s probe and 1.2 s formal window, not a universal physical-accuracy ground truth.', 'status': 'OWNER_REVIEW'},
        {'id': 'formal_evaluation', 'proposed': 'Keep scientific evaluation unapproved until independent labels, model budgets and on/off protocol are frozen.', 'status': 'NOT_READY'},
    ]
    summary = {'schema_version': 'msc-protocol-review-packet-v1', 'candidate_package_digest': digest(candidate),
        'source': {'path': str(source), 'sha256': file_digest(source), 'instance_digest': instance['instance_digest']},
        'asset_root': str(baseline/'production'), 'checks': len(candidate['checks']),
        'mandatory_checks': sum(c['mandatory'] for c in candidate['checks']),
        'unresolved_required_parameters': unresolved, 'missing_budgets': [k for k, v in candidate['budgets'].items() if v is None],
        'checks_changed': False, 'parameters_changed': False, 'owner_confirmation_written': False,
        'formal_scientific_acceptance': False, 'decisions': decisions,
        'registration_instruction': 'Do not register automatically. Owner confirmation must bind the exact final package digest.'}
    output.mkdir(parents=True, exist_ok=False)
    immutable_json(output/'proposed_scene_package.json', candidate)
    immutable_json(output/'review.json', review)
    immutable_json(output/'summary.json', summary)
    immutable_json(output/'effective_config.reference.json', frozen_config)
    rows = ['# MSC 七资产协议审阅稿', '',
        '这是已有成功开发实例的正式化候选，不是自动签署的正式协议。原场景包、阈值和实验记录未修改。', '',
        '## 固定的任务范围', '',
        '自由弹性球 + 五层自由布 + 整张固定底布，要求初始居中。七资产由框架生成；球为 1331 节点、6000 四面体。',
        '探针 0.1 秒，完整开发观察窗 1.2 秒；51 项必需检查、1 项诊断检查。接触按已登记的原生 IPC 约束口径判定，不等价于接触力或连续无穿透证明。', '',
        '## 参数建议值及来源', '',
        '沿用执行前已冻结的开发参数，不根据本次成功倒推阈值。完整 source_refs 保留在候选 JSON 中。', '',
        '| 参数 | 建议值 | 单位 |', '|---|---|---|']
    for key, value in sorted(candidate['parameters'].items()):
        rows.append('| {} | {} | {} |'.format(key, value.get('default', '未确定'), value.get('unit', '—')))
    rows += ['', '## 尚需确认', '',
             '1. 是否把此特定离散版本作为首个正式 MSC 工程协议；不能默认它等同于旧标准网格。',
             '2. 是否采用上述时间窗和工程验收口径；物理准确性与论文评价另行定义。',
             '3. 正式评价仍需模型、预算、独立标签与 Skill 对照计划，当前不授权科研结论。', '',
             '## 使用方式', '',
             '先审阅 proposed_scene_package.json 与 effective_config.reference.json；任何变更都生成新摘要，再由所有者明确确认登记。',
             '当前没有生成 confirmation，没有新冻结正式任务，没有启动原生求解器或模型。', '']
    with (output/'审阅说明.md').open('x', encoding='utf-8') as stream:
        stream.write('\n'.join(rows))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = prepare(args.baseline, args.output)
    print('Prepared review candidate: {} mandatory checks; no owner approval written.'.format(result['mandatory_checks']))
