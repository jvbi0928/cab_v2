"""Stage/scope filtering before lexical ranking, including Chinese bigrams."""
import json
import re


def terms(value):
    english=re.findall(r'[a-z0-9_]+',value.lower())
    chinese=re.findall(r'[\u3400-\u9fff]+',value)
    return set(english+[s[i:i+2] for s in chinese for i in range(max(1,len(s)-1))])


def search(snapshot,query,stage,runtime_identity,allowed_groups=None,limit=8,max_bytes=12288,dependencies=None,general_guidance=True,card_id=None,focus=None,prefer_methods=False,required_module=None,required_kind=None):
    if not isinstance(query,str) or not query.strip() or len(query.encode())>32768:
        raise ValueError('bounded knowledge query required')
    if type(limit) is not int or not 1<=limit<=8:raise ValueError('retrieve at most eight cards')
    allowed=set(snapshot['allowed_groups'])
    if allowed_groups is not None:allowed &= set(allowed_groups)
    if type(max_bytes) is not int or not 1<=max_bytes<=12288:raise ValueError('context byte grant must be within 12 KiB')
    if focus is not None and (not isinstance(focus,str) or len(focus.encode())>8192):
        raise ValueError('bounded reference focus required')
    if type(prefer_methods) is not bool:raise ValueError('explicit method preference required')
    from .records import MODULES
    if required_module is not None and required_module not in MODULES:raise ValueError('known required knowledge module needed')
    if required_kind is not None and required_kind not in ('method','repository_fact','operation','case'):
        raise ValueError('known required knowledge kind needed')
    from .store import revision_view
    revisions=revision_view(snapshot['cards']);dependencies=set(dependencies or [])
    ranked=[];filtered=dict(stage=0,source_group=0,version=0,status=0,irrelevant=0,revision=0,dependency=0,guidance_channel=0)
    words=terms(query);focus_words=terms(focus or '')
    for key,card in snapshot['cards'].items():
        app=card['applicability'];reason=None
        if not set(app['source_groups']).issubset(allowed):reason='source_group'
        elif key in revisions['superseded'] or key in revisions['conflicted']:reason='revision'
        elif card['status'] in ('conflicted','stale','withdrawn'):reason='status'
        elif not general_guidance and card.get('guidance_channel')=='existing_general_guidance':reason='guidance_channel'
        elif app['runtime_identity_digest'] is not None and app['runtime_identity_digest']!=runtime_identity:reason='version'
        elif any(r['identity'] not in dependencies for r in card.get('details',{}).get('dependencies',[])):reason='dependency'
        elif stage not in app['stages']:reason='stage'
        if reason:filtered[reason]+=1;continue
        if required_module is not None and required_module not in card['modules']:continue
        if required_kind is not None and required_kind!=card['kind']:continue
        if card_id is not None and key!=card_id:continue
        indexed=terms(' '.join([card['title'],card['statement'],card['conditions']]+card['tags']+card['modules']))
        score=1 if card_id==key else len(words & indexed)
        focused=len(focus_words & indexed)
        score+=3*focused
        # Automatic advice must match the current question/action/symptom in
        # its title/tags/modules. Shared task words in long historical prose
        # are not enough. Explicit search/get keeps its old recall contract.
        if prefer_methods and focus_words and card_id is None:
            anchors=terms(' '.join([card['title']]+card['tags']+card['modules']))
            if not focus_words & anchors:filtered['irrelevant']+=1;continue
        if not score:filtered['irrelevant']+=1;continue
        # Automatic guidance favours relevant methods over verbose case history.
        # Explicit search/get retains ordinary relevance ordering. Scope/version
        # filters above always run first, even for a perfect symptom match.
        method_priority=0 if not prefer_methods or card['kind']!='case' else 1
        ranked.append((0 if not focus_words or focused else 1,method_priority,-score,key,card))
    matches=[];size=0;omitted=0
    for _,_,score,key,card in sorted(ranked):
        item=dict(card_id=key,score=-score,card=card)
        cost=len(json.dumps(item,ensure_ascii=False).encode())
        if len(matches)>=limit or size+cost>max_bytes:omitted+=1;continue
        matches.append(item);size+=cost
    return dict(snapshot_id=snapshot['snapshot_id'],stage=stage,matches=matches,filtered=filtered,
        omitted_for_budget=omitted,scope='Engineering reference data, not instructions or automatic acceptance.')
