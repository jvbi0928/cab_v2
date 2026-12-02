"""Summarize completed engineering dynamics evidence without upgrading its scope."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.garment_dynamics import validate_motion_accuracy
from clothbenchagent.garment_seam_quality import geometry_tolerance,quality_history


def report(root):
    root=Path(root).resolve()
    req=json.loads((root/'request.json').read_text());ex=json.loads((root/'execution.json').read_text())
    audited=json.loads((root/'dynamics_audit.json').read_text())
    if audited['execution_sha256']!=file_digest(root/'execution.json'):raise ValueError('audit belongs to different execution')
    motion=req['dynamics']['motion'];validate_motion_accuracy(motion)
    closure=geometry_tolerance(req);quality=req['dynamics'].get('seam_quality_policy')
    rows=[json.loads(p.read_text()) for p in sorted((root/'dynamics').glob('sample_*.json'))]
    groups={phase:[row for row in rows if row['phase']==phase] for phase in ('settling','static_validation','body_motion')}
    phases={}
    for phase,items in groups.items():
        phases[phase]=dict(completed_steps=len(items),duration_s=len(items)*req['dynamics']['motion']['dt'],
            checks_pass=bool(items) and all(all(row['checks'].values()) for row in items))
        if items:
            phases[phase].update(first_step=items[0]['step'],last_step=items[-1]['step'],
                maxima={k:max(row[k] for row in items) for k in ('seam_max_m','body_max_error_m','maximum_stretch','cloth_max_speed_m_s')},
                geometry_maxima={k:max(row['geometry'][k] for row in items) for k in
                    ('body_triangle_intersections','nonadjacent_cloth_intersections','raw_separate_panel_intersections','closed_seam_logical_adjacencies')},
                dbc_relative_error_max=max(row['dbc_progress']['target_relative_error'] for row in items),
                failed_steps=[dict(step=row['step'],checks=[k for k,v in row['checks'].items() if not v]) for row in items if not all(row['checks'].values())])
    result=dict(initialization_gate_passed=audited['initialization_gate_passed'],static_window_passed=audited['static_window_passed'],
        dynamics_gate_passed=audited['dynamics_gate_passed'],wall_seconds=ex['wall_seconds'],phases=phases,
        response=audited['response'],audit_errors=audited['errors'],execution_status=ex['status'],
        source_hashes={str(root/name):file_digest(root/name) for name in ('request.json','execution.json','dynamics_audit.json')},
        physics_accepted=False,autonomous_nl=False,model_calls=0,
        motion_accuracy=dict(policy=motion.get('motion_accuracy_policy'),
            body_max_error_m=motion['body_max_error_m'],body_relative_l2_error=motion['body_relative_l2_error']))
    if 'stability_window' in audited:
        result.update(stability_window=audited['stability_window'],
            accepted_static_steps=audited['accepted_static_steps'],
            accepted_static_duration_s=audited['accepted_static_duration_s'],
            nonstationary_steps=audited['nonstationary_steps'])
    if quality is not None:
        result['seam_quality']=dict(policy=quality,geometry_seam_tolerance_m=closure,
            motion_history=quality_history(groups['body_motion'],motion['dt']))
        if result['seam_quality']!=audited.get('seam_quality'):
            raise ValueError('seam quality report differs from independent audit')
    immutable_json(root/'summary.json',result)
    lines=['# 服装连续静止与动作验证结果','',
        '- 初始化通过：%s。'%result['initialization_gate_passed'],
        '- 完整静止窗口通过：%s。'%result['static_window_passed'],
        '- 完整动作试验通过：%s。'%result['dynamics_gate_passed'],
        '- 墙钟 %.2f s；模型调用 0。本次是工程验证，不是自然语言自主全流程。'%result['wall_seconds'],
        '- 从生成平面裁片重新开始，没有复用已垂落衣服；原生人体和配置好的求解器复用。',
        '- 同进程保留状态；初始化结束后没有速度清零，原生 Rayleigh 阻尼保留。','']
    lines+=['- 人体动作精度策略：%s；最大坐标误差上限 %.6f mm；整体相对 L2 误差上限 %.4f。'%(
        (motion.get('motion_accuracy_policy') or {}).get('name','历史请求显式数值（不套用新默认）'),
        1000*motion['body_max_error_m'],motion['body_relative_l2_error']),
        '- 此策略仅是工程验收容差，不修改人体动作、缝合或碰撞求解，也不等同于论文认证精度。','']
    if 'stability_window' in result:
        lines+=['- 自然稳定等待和失效窗口均保留；不能把它们合计成通过的连续静止时长。',
            '- 最终通过的连续静止窗口：%d 步，%.2f s；失效窗口数 %d。'%(result['accepted_static_steps'],
                result['accepted_static_duration_s'],result['stability_window']['rejected_windows']),'']
    if quality is not None:
        history=result['seam_quality']['motion_history']
        lines+=['- 接缝策略：%s；静止 %.1f mm，动作上限 %.1f mm，碰撞闭合分类仍为 %.1f mm。'%(
            quality['name'],1000*quality['static_max_m'],1000*quality['motion_max_m'],1000*closure),
            '- 动作质量警告：%d 步，累计 %.2f s，最长连续 %.2f s；警告保留，不等于无瑕疵。'%(
                len(history['warning_steps']),history['warning_duration_s'],history['longest_warning_streak_s']),
            '- 每帧 sample 文件保存全部约束缝隙、P95/P99、最大值位置和各缝线统计；按约束计数，不按缝线长度加权。','']
    for phase,item in phases.items():
        lines+=['## '+phase,'','完成 %d 步，%.2f s。'%(item['completed_steps'],item['duration_s'])]
        if item['completed_steps']:
            m=item['maxima'];g=item['geometry_maxima']
            lines+=['','- 最大缝口 %.4f mm；最大主拉伸 %.6f。'%(1000*m['seam_max_m'],m['maximum_stretch']),
                '- 最大人体目标误差 %.4f mm；最大布料速度 %.6f m/s。'%(1000*m['body_max_error_m'],m['cloth_max_speed_m_s']),
                '- 人体表面相交最大 %d；非邻接布料相交最大 %d。'%(g['body_triangle_intersections'],g['nonadjacent_cloth_intersections']),
                '- 原始分片相交最大 %d，已闭合接缝逻辑邻接最大 %d（保留原始计数）。'%(g['raw_separate_panel_intersections'],g['closed_seam_logical_adjacencies']),
                '- 未通过步骤：`%s`。'%json.dumps(item['failed_steps'],ensure_ascii=False)]
        lines+=['']
    lines+=['## 边界','',
        '仅本次服装、人体和原生序列。开放人体表面没有穿插不等于闭合实体包含性证明。',
        '尚未接入正式自然语言能力注册/自主重试，也没有进行跨款式泛化或正式论文协议验收。',
        '`physics_accepted=False`、`autonomous_nl=False` 继续保留。','']
    with (root/'RESULTS.md').open('x',encoding='utf-8') as stream:stream.write('\n'.join(lines))
    print(json.dumps(result,ensure_ascii=False))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);report(p.parse_args().root)
