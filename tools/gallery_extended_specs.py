"""Prospective development defaults for the next registered gallery scenes.

No optimizer or outcome-dependent tolerance/geometry changes. Failed runs keep
their own frozen specifications. These are engineering choices, not measured
material properties or paper holdout protocols.
"""
import math


def matrix(center=(0,0,0),angle_z=0):
    c,s=math.cos(angle_z),math.sin(angle_z)
    return [[c,-s,0,center[0]],[s,c,0,center[1]],[0,0,1,center[2]],[0,0,0,1]]


def cloth(oid,n,size=(1.,1.),center=(0,1.,0),boxes=None,angle_z=0):
    return {'object_id':oid,'kind':'cloth','shape':'rectangle','size':list(size),'segments':[n,n],
        'matrix':matrix(center,angle_z),'mode':'dynamic_constraint' if boxes else 'free_dynamics',
        'constraint_boxes':boxes or []}


def edge(right):
    x=1 if right else 0
    # Native AABB arithmetic low + 1*(high-low) can miss high by one ULP.
    # Explicit v5 padding is 1e-12 of the component extent, many orders below
    # one mesh row. Actual selected material IDs are still checked exactly.
    epsilon=1e-12
    return {'minimum':[x-epsilon,-epsilon,-epsilon],'maximum':[x+epsilon,1+epsilon,1+epsilon],
        'coordinate_space':'native_normalized_component_bounds'}


def box(oid,size,center,radius=.025,angle_z=0):
    return {'object_id':oid,'kind':'rigid_surface','shape':'rounded_box','size':list(size),
        'rounding_radius':radius,'rounding_segments':6,'mesh_profile':'rounded-box-surface-v1',
        'matrix':matrix(center,angle_z),'mode':'static'}


def cylinder(oid,center=(0,.5,0),radius=.2,length=1.2,tilt=0,vertical=False):
    c,s=math.cos(tilt),math.sin(tilt)
    transform=matrix(center) if vertical else [[1,0,0,center[0]],[0,s,-c,center[1]],[0,c,s,center[2]],[0,0,0,1]]
    return {'object_id':oid,'kind':'rigid_surface','shape':'cylinder','radius':radius,'height':length,
        'segments':80,'matrix':transform,'mode':'static'}


def track(region,times,points,oid='cloth'):
    return {'object_id':oid,'region_index':region,'steps':times,'displacements':points}


def specification(cid,n,material,name):
    tracks=[]; observe_only=[]; mu=.1; notes=[]; duration=1.2; steps=60
    if cid=='S09':
        objects=[cloth('cloth',n,(1,.8),(0,.575,0),[edge(True)]),box('edge',[.65,.12,1.1],(0,.5,0),.04)]
        pairs=[['cloth','edge']]
        tracks=[track(0,[0,10,50,60],[[0,0,0],[0,0,0],[.35,0,0],[.35,0,0]])]
    elif cid=='S10':
        objects=[cloth('cloth',n,(1,.8),(0,1,0),[edge(False),edge(True)])]; pairs=[]
        tracks=[track(1,[0,10,50,60],[[0,0,0],[0,0,0],[.03,0,0],[.03,0,0]])]
        notes=['3 cm prescribed extension across a 1 m rest width; not a target stress or material calibration.']
    elif cid=='S11':
        objects=[cloth('cloth',n,(1.4,.8),(0,.82,0),[edge(False),edge(True)]),cylinder('cylinder')]
        pairs=[['cloth','cylinder']]
        tracks=[track(i,[0,10,50,60],[[0,0,0],[0,0,0],[dx,-.45,0],[dx,-.45,0]]) for i,dx in ((0,.25),(1,-.25))]
    elif cid=='S12':
        objects=[cloth('cloth',n,(1,.8),(0,1,0),[edge(False)])]; pairs=[]
        tracks=[track(0,[0,20,40,60],[[0,0,0],[.15,0,0],[.15,0,0],[0,0,0]])]
        notes=['Pull 0-.4 s, hold .4-.8 s, return .8-1.2 s. Equal endpoints must not erase the excursion.']
    elif cid=='S13':
        angle=math.radians(25); normal=(-math.sin(angle),math.cos(angle),0)
        center=(normal[0]*.085,.5+normal[1]*.085,0)
        objects=[cloth('cloth',n,center=center,angle_z=angle),box('incline',[3.,.12,2.],(0,.5,0),.025,angle)]
        pairs=[['cloth','incline']]; mu=.2
        notes=['25 degree slope; no imposed cloth motion and no mandatory sliding speed.']
    elif cid=='S14':
        objects=[cloth('cloth',n,(.8,.8),(0,.575,0),[edge(False)]),box('plane',[2.,.12,1.3],(0,.5,0))]
        pairs=[['cloth','plane']]; mu=.5
        tracks=[track(0,[0,10,50,60],[[0,0,0],[0,0,0],[-.4,0,0],[-.4,0,0]])]
    elif cid=='S15':
        gap=.012; height=.05
        objects=[cloth('cloth',n,(1.2,.2),(-.3,.5,0),[edge(True)]),
            box('lower_rail',[.16,height,.45],(0,.5-(gap+height)/2,0),.01),
            box('upper_rail',[.16,height,.45],(0,.5+(gap+height)/2,0),.01)]
        pairs=[['cloth','lower_rail']]; observe_only=[['cloth','upper_rail']]
        tracks=[track(0,[0,10,50,60],[[0,0,0],[0,0,0],[.6,0,0],[.6,0,0]])]
        notes=['Frozen 12 mm slit, 0.318 mm cloth; record BOTH pairs including a true zero upper-rail contact count. No requirement to fabricate simultaneous two-sided contact or change the gap.']
    elif cid=='S16':
        objects=[cloth('cloth',n,center=(0,1.1,0)),cylinder('cylinder',length=1.4,tilt=math.radians(25))]
        pairs=[['cloth','cylinder']]; mu=.15
    elif cid=='S19':
        objects=[cloth('cloth',n,center=(0,1,0)),cloth('upper_cloth',n,center=(.1,1.14,.08)),
            box('support',[.65,.12,.65],(0,.5,0),.04)]
        pairs=[['cloth','upper_cloth'],['cloth','support']]; observe_only=[['upper_cloth','support']]
    elif cid=='S20':
        objects=[cloth('cloth',n,(.8,.8),(0,.6,0),[edge(True)]),
            cloth('lower_cloth',n,(.8,.8),(0,.58,0)),cloth('upper_cloth',n,(.8,.8),(0,.62,0)),
            box('support',[1.3,.12,1.1],(0,.5,0))]
        pairs=[['cloth','lower_cloth'],['cloth','upper_cloth'],['lower_cloth','support']]
        tracks=[track(0,[0,15,50,60],[[0,0,0],[0,0,0],[.15,0,0],[.15,0,0]])]
        notes=['Only the middle layer clamp is driven; no shared vertex IDs or cross-layer welding.']
    elif cid=='S24':
        objects=[cloth('cloth',n,(1.4,1.4),(0,1.,0)),
            {'object_id':'ball','kind':'rigid_surface','shape':'sphere','radius':.15,'segments':64,'rings':32,
                'matrix':matrix((-.28,.5,-.18)),'mode':'static'},
            box('box',[.28,.24,.32],(.23,.4,.2),.03),
            cylinder('can',(.24,.43,-.22),.12,.35,vertical=True)]
        pairs=[['cloth',o['object_id']] for o in objects[1:]]
        notes=['Generated daily-shape proxies: ball, rounded box, cylindrical can; not scanned consumer assets.',
            'Self contact is measured from same-component native IPC stencils, not assumed positive.']
    else:
        raise ValueError('extended engineering protocol is not yet implemented: '+cid)
    material=dict(material); material['mu']=mu
    return {'candidate_id':cid,'name':name,'segments':n,'dt':.02,'steps':steps,'duration':duration,
        'objects':objects,'contact_pairs':pairs,'observe_only_pairs':observe_only,'material':material,
        'clamp_motion':{'schema':'partial-clamp-linear-keyframes-v1','trajectories':tracks} if tracks else None,
        'clamp_acceptance':{'profile':'cipc-moving-dbc-l2-v1','target_tolerance_m':1e-6,
            'relative_position_residual':.01,'absolute_l2_floor_m':1e-6,
            'absolute_vertex_cap_m':min(min(o['size'])/n for o in objects if o['kind']=='cloth')*.1,
            'source':'Library/FEM/Shell/IMPLICIT_EULER.h: moving DBC progress >= 0.99; DIRICHLET.h: unweighted squared distance',
            'interpretation':'Exact membership and target; source-defined global L2 progress plus independent 0.1 rest-cell per-vertex safety cap.'} if tracks else None,
        'physical_scope':'Native dynamic shells, fully fixed rigid surfaces, and only declared partial-clamp trajectories.',
        'notes':notes,'limits':{'solver_seconds':3600 if cid in ('S19','S20') else 1800,
            'address_space_bytes':12*1024**3,'output_bytes':2*1024**3}}
