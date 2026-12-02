"""Synthetic JSON-RPC peer for controller tests. Never invokes a model."""
import json
import sys

case = sys.argv[1]
def send(value):
    print(json.dumps(value),flush=True)
def event(method,params):
    send({'method':method,'params':params})
def usage(i,o):
    row={'inputTokens':i,'cachedInputTokens':0,'outputTokens':o,
        'reasoningOutputTokens':0,'totalTokens':i+o}
    event('thread/tokenUsage/updated',{'threadId':'thread','turnId':'turn','tokenUsage':{'total':row,'last':row}})
for line in sys.stdin:
    message=json.loads(line)
    method=message.get('method')
    if method=='initialize': send({'id':message['id'],'result':{}})
    elif method=='thread/start': send({'id':message['id'],'result':{'thread':{'id':'thread'}}})
    elif method=='turn/start':
        send({'id':message['id'],'result':{'turn':{'id':'turn'}}})
        event('turn/started',{'threadId':'thread','turn':{'id':'turn'}})
        if case in ('complete','final_above_stop_line'):
            event('item/completed',{'item':{'type':'agentMessage','phase':'final_answer',
                'text':json.dumps({'proposal_json':json.dumps({'type':'investigation'})})}})
            usage(26000 if case=='final_above_stop_line' else 8000,200)
            event('turn/completed',{'turn':{'id':'turn','status':'completed'}})
        elif case=='interrupt': usage(26000,2000)
        elif case=='reserve':
            usage(14000,1000)
            event('item/tool/call',{'threadId':'thread','turnId':'turn','callId':'call','tool':'read_evidence',
                'arguments':{'requests':[{'kind':'context','path':'/probe'}]}})
        elif case=='invalid_read_arguments':
            usage(4000,100)
            send({'id':'invalid-read','method':'item/tool/call',
                'params':{'threadId':'thread','turnId':'turn','callId':'invalid-read','tool':'read_evidence',
                          'arguments':{'requests':[]}}})
        elif case=='symbol_navigation':
            usage(4000,100)
            send({'id':'symbol-index','method':'item/tool/call',
                'params':{'threadId':'thread','turnId':'turn','callId':'symbol-index','tool':'read_evidence',
                    'arguments':{'requests':[{'kind':'symbols','path':sys.argv[2]}]}}})
        elif case in ('close_evidence','ignore_close'):
            usage(11000,100)
            send({'id':'closing-read','method':'item/tool/call',
                'params':{'threadId':'thread','turnId':'turn','callId':'closing-read','tool':'read_evidence',
                    'arguments':{'requests':[{'kind':'context','path':'/probe'}]}}})
        elif case=='failed':
            usage(8000,200)
            event('turn/completed',{'turn':{'id':'turn','status':'failed','error':{'message':'synthetic failure'}}})
        elif case=='closed': sys.exit(3)
    elif method=='turn/interrupt':
        send({'id':message['id'],'result':{}})
        event('turn/completed',{'turn':{'id':'turn','status':'interrupted'}})
    elif case in ('close_evidence','ignore_close') and message.get('id')=='closing-read':
        reply=json.loads(message['result']['contentItems'][0]['text'])
        assert reply[0]['control']=='EVIDENCE_COLLECTION_CLOSED'
        assert reply[0]['requested_evidence_delivered'] is False
        if case=='ignore_close':
            send({'id':'unallowed-read','method':'item/tool/call',
                'params':{'threadId':'thread','turnId':'turn','callId':'unallowed-read','tool':'read_evidence',
                    'arguments':{'requests':[{'kind':'context','path':'/probe'}]}}})
        else:
            event('item/completed',{'item':{'type':'agentMessage','phase':'final_answer',
                'text':json.dumps({'proposal_json':json.dumps({'type':'investigation','gaps':['synthetic partial handoff']})})}})
            usage(18000,400)
            event('turn/completed',{'turn':{'id':'turn','status':'completed'}})
    elif case=='invalid_read_arguments' and message.get('id')=='invalid-read':
        reply=json.loads(message['result']['contentItems'][0]['text'])
        assert reply.get('error') and message['result']['success']
        event('item/completed',{'item':{'type':'agentMessage','phase':'final_answer',
            'text':json.dumps({'proposal_json':json.dumps({'type':'investigation'})})}})
        usage(8000,200)
        event('turn/completed',{'turn':{'id':'turn','status':'completed'}})
    elif case=='symbol_navigation' and message.get('id')=='symbol-index':
        reply=json.loads(message['result']['contentItems'][0]['text'])
        assert [s['name'] for s in reply[0]['symbols']]==['public_api']
        assert 'text' not in reply[0] and 'delivered_ranges' not in reply[0]
        event('item/completed',{'item':{'type':'agentMessage','phase':'final_answer',
            'text':json.dumps({'proposal_json':json.dumps({'type':'investigation'})})}})
        usage(8000,200)
        event('turn/completed',{'turn':{'id':'turn','status':'completed'}})
