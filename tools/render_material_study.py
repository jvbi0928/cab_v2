"""Side-by-side native frames and diagnostic curves, with immutable provenance.

Uses a fixed view/scale for each scene, exact sampled states, no smoothing or
interpolation. Red dots are annotations of native constrained nodes, not props.
"""
import argparse
import io
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json, digest
from clothbenchagent.contracts.strict_io import load, loads


def load_series(root, case_id):
    import numpy as np
    root=Path(root).absolute(); plan=load(root/'plan.json'); summary=load(root/'summary.json')
    if summary['plan_sha256']!=file_digest(root/'plan.json') or summary['agent_closed_loop_success'] is not False:
        raise ValueError('study identity differs or false autonomous label')
    entry=next(r for r in summary['results'] if r['id']==case_id)
    folder=root/case_id
    if entry['result_sha256']!=file_digest(folder/'result.json'):
        raise ValueError('study result changed')
    result=load(folder/'result.json'); case=next(c for c in plan['cases'] if c['id']==case_id)
    if result['status']!='PASS':
        raise ValueError('only validated diagnostic runs may be presented as completed comparisons')
    config=load(folder/'config.json')
    if digest(config)!=case['config_sha256'] or file_digest(folder/'config.json')!=result['config_sha256']:
        raise ValueError('study configuration changed')
    for name in ('execution/observations/observations.jsonl','metrics.json','execution/child_result.json'):
        if file_digest(folder/name)!=result['artifacts'][name]:
            raise ValueError('study evidence changed: '+name)
    metrics=load(folder/'metrics.json')['frames']; frames=[]
    stride=int(round(.1/case['dt']))
    with (folder/'execution/observations/observations.jsonl').open() as stream:
        for step,line in enumerate(stream):
            row=loads(line)
            if row['run_id']!=case_id or abs(row['time']-step*case['dt'])>1e-10:
                raise ValueError('raw clock or identity mismatch')
            if step%stride==0:
                raw=row['native_snapshot']; points=np.array([n['position'] for n in raw['nodes']])
                faces=np.array([r[1:] for r in raw['triangles']],dtype=int)
                fixed=[int(r[1]) for r in raw['constraints']]
                frames.append({'time':row['time'],'points':points[:,[0,2,1]],'faces':faces,'fixed':fixed})
    if step+1!=case['steps']+1 or len(frames)!=21:
        raise ValueError('complete two-second diagnostic window required')
    return {'case':case,'frames':frames,'metrics':metrics,
        'source':{'root':str(root),'case':case_id,'plan_sha256':summary['plan_sha256'],
            'result_sha256':entry['result_sha256'],'raw_sha256':result['artifacts']['execution/observations/observations.jsonl']}}


def render(study, output, inset_study=None):
    import numpy as np
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    from PIL import Image
    output=Path(output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('new nonredirected preview directory required')
    output.mkdir(parents=True)
    sources=[]; rendered=[]
    boundary_mode=load(Path(study)/'plan.json').get('study_family')=='s02_boundaries'
    if boundary_mode and inset_study:
        raise ValueError('boundary comparison already declares its own support trajectories')
    labels={'baseline':'Original material','bend_0p1':'Bending x 0.1','stretch_0p1':'Stretching x 0.1; same bending',
            'mesh_40':'Fine mesh: 40 x 40','dt_0p01':'Time step: 0.01 s','support_inset':'NEW TASK: supports move inward',
            'static_patch8':'Fixed: 4 nodes per corner (original)', 'static_edge4':'Fixed: 2 nodes per corner',
            'static_pins2':'Fixed: 1 node per corner (new)',
            'inset_patch8':'Inward motion: 4 nodes per corner', 'inset_edge4':'Inward motion: 2 nodes per corner',
            'inset_pins2':'Inward motion: 1 node per corner (new)'}
    for scene in (('s02',) if boundary_mode else ('s01','s02')):
        if boundary_mode:
            group=[load_series(study,'s02_'+mode+'_'+size)
                   for mode in ('static','inset') for size in ('patch8','edge4','pins2')]
        else:
            group=[load_series(study,scene+'_'+name) for name in ('baseline','bend_0p1','stretch_0p1','mesh_40','dt_0p01')]
        if scene=='s02' and inset_study:
            group.append(load_series(inset_study,'s02_support_inset'))
        sources.extend(g['source'] for g in group)
        all_points=np.concatenate([f['points'] for g in group for f in g['frames']])
        low=all_points.min(axis=0); high=all_points.max(axis=0); center=(low+high)/2
        radius=max(high-low)*.56
        images=[]; panels=[]
        for index in range(21):
            fig=plt.figure(figsize=(12,8),dpi=100)
            for j,g in enumerate(group):
                ax=fig.add_subplot(2,3,j+1,projection='3d'); frame=g['frames'][index]
                points=frame['points']; triangles=points[frame['faces']]
                normals=np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0])
                normals/=np.linalg.norm(normals,axis=1)[:,None]
                brightness=.4+.6*np.abs(np.dot(normals,np.array([.3,-.4,.8660254])))
                color=brightness[:,None]*np.array([[.10,.64,.72]])
                mesh=Poly3DCollection(triangles,facecolors=color,edgecolors=(.06,.16,.19,.23),linewidths=.18)
                ax.add_collection3d(mesh)
                fixed=points[frame['fixed']]
                ax.scatter(fixed[:,0],fixed[:,1],fixed[:,2],s=5,c='#bd3434',depthshade=False)
                ax.set_xlim(center[0]-radius,center[0]+radius)
                ax.set_ylim(center[1]-radius,center[1]+radius)
                ax.set_zlim(center[2]-radius,center[2]+radius)
                ax.view_init(elev=18,azim=-58); ax.set_axis_off()
                key=g['case']['id'][4:]
                ax.set_title(labels[key],fontsize=10,pad=-7,color='#9a3900' if key=='support_inset' else '#173c51')
            if len(group)==5:
                ax=fig.add_subplot(2,3,6)
                for g in group:
                    ax.plot([r['time_s'] for r in g['metrics']],
                            [r['mass_weighted_rms_speed_m_s'] for r in g['metrics']],label=labels[g['case']['id'][4:]],linewidth=1)
                ax.axvline(index*.1,color='black',linewidth=.7); ax.set_xlabel('Time (s)'); ax.set_ylabel('Mass-weighted RMS speed (m/s)')
                ax.legend(fontsize=7); ax.grid(alpha=.2)
            topic='support-area controls' if boundary_mode else 'material controls'
            fig.suptitle('{} {} | native t = {:.1f} s'.format(scene.upper(),topic,index*.1),fontsize=15)
            footer=('Within each row, only support area changes. Top: fixed, dt=.02 s. Bottom: same inward motion, dt=.01 s.'
                    if boundary_mode else 'Engineering diagnostics, no model calls. Fixed view; exact native geometry. Red dots: support-node annotations.')
            fig.text(.5,.016,footer,ha='center',fontsize=9)
            fig.subplots_adjust(left=.015,right=.985,bottom=.075,top=.91,wspace=.04,hspace=.08)
            buf=io.BytesIO(); fig.savefig(buf,format='png'); plt.close(fig); buf.seek(0)
            im=Image.open(buf).convert('RGB'); images.append(im.copy())
            if index in (0,6,20):
                name='{}_t{:03d}.png'.format(scene,index); im.save(output/name)
                panels.append({'time_s':index*.1,'path':name,'sha256':file_digest(output/name)})
            buf.close()
        name=scene+'_comparison.gif'
        images[0].save(output/name,save_all=True,append_images=images[1:],duration=200,loop=0,optimize=False)
        rendered.append({'scene':scene,'animation':name,'sha256':file_digest(output/name),'panels':panels})
        print(json.dumps({'rendered':scene,'frames':21,'output':str(output/name)}),flush=True)
    manifest={'schema_version':'material-study-preview-v1','sources':sources,'rendered':rendered,
        'comparison_family':'s02_boundaries' if boundary_mode else 'materials',
        'renderer_sha256':file_digest(__file__),'agent_closed_loop_success':False,'formal_ready':False,
        'geometry_modifiers':[],'coordinates':'display (x,z,y) of world Y-up geometry; lengths unchanged',
        'playback':'exact native samples every 0.1 s, displayed every 0.2 s (half speed); no interpolated frames',
        'annotations':'Red points mark actual native constrained nodes; they are not extra simulated support objects.'}
    immutable_json(output/'render_manifest.json',manifest)
    html='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>S01/S02 材料诊断</title>
<style>body{font:17px sans-serif;max-width:1280px;margin:24px auto;background:#f4f7fa;color:#153449}img{width:100%}section{background:white;padding:18px;margin:18px 0}p{line-height:1.7}</style>
<h1>S01 / S02 原生材料对照</h1><p>工程诊断，复用原来的生成网格；没有调用模型，不是新的 Agent 自主闭环或正式论文样本。全部图像使用原生顶点和三角面，同一场景共用相机与尺度，无平滑、插值或增厚。红点只是实际支撑节点的标注。</p>
<p>动画为半速播放：每 0.1 秒取一个真实原生状态，每帧显示 0.2 秒。所有组保持重力 −9.81 m/s²。弯曲和拉伸对照分别降低对应物理因素，拉伸对照同时补偿倍率，保持弯曲基准不变。</p>
<section><h2>S01：单边固定，仍在运动</h2><img src="s01_comparison.gif"><p>比较原材料、弯曲降低、拉伸降低、细化网格和减小时间步。2 秒仍非静止保证；形状和速度的数值敏感性需要保留，不能只挑最平整的一帧宣称材料正确。</p><a href="s01_t006.png">0.6 秒静帧</a> · <a href="s01_t020.png">2 秒静帧</a></section>
<section><h2>S02：原任务保持平面</h2><img src="s02_comparison.gif"><p>前五格保持原场景。若第六格出现，它是明确独立的“支撑在 0.5 秒内各向内移动 7.5 厘米”新任务，不是原场景的修复，也没有改变静止形状来伪造松量。</p><a href="s02_t006.png">0.6 秒静帧</a> · <a href="s02_t020.png">2 秒静帧</a></section>
<p>参数、有效材料、伸长、速度、支撑误差及失败实验均保留在实验目录。图像和通用检查通过不等于真实布料已经校准。</p></html>'''
    if boundary_mode:
        html='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>S02 缩小固定范围</title>
<style>body{font:17px sans-serif;max-width:1280px;margin:24px auto;background:#f4f7fa;color:#153449}img{width:100%}p{line-height:1.7}</style>
<h1>S02：每侧 4 点 → 2 点 → 1 点</h1>
<p>只缩小固定范围，材料、重力、布网格和其余条件在每一行内保持一致。上排：原位悬挂，dt=0.02 s；下排：上一轮的支撑收拢场景，原动作不变，dt=0.01 s。不要把两行当成仅固定范围不同的同一任务。</p>
<img src="s02_comparison.gif"><p>每行从左至右：原来每侧固定 2×2 网格节点（共 8 点）；只固定上边每侧 2 点（共 4 点）；只固定左右上角各 1 点（共 2 点）。最后一列是这次最小固定范围版本。</p>
<p>每侧 2 点时，实际固定段长约 5 cm；每侧 1 点是理想位置钉点，不是有面积的夹具。红点只是原生约束节点标注；没有增加支撑物。使用原生顶点/三角面，无平滑、增厚或补帧，同一固定相机和尺度，半速播放。</p>
<p><a href="s02_t006.png">0.6 秒静帧</a> · <a href="s02_t020.png">2 秒静帧</a></p>
<p>这轮复用原始生成网格进行工程调整，不是新的 Agent 自主构建，也没有覆盖旧实验或改写旧验收结果。</p></html>'''
    (output/'index.html').write_text(html,encoding='utf-8')
    return manifest


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--study',required=True); p.add_argument('--output',required=True); p.add_argument('--inset-study')
    a=p.parse_args(); render(a.study,a.output,a.inset_study)
