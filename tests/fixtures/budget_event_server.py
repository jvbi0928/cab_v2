"""Synthetic stdio fixture: never calls a model or reads credentials."""
import json
import sys


def emit(value):
    print(json.dumps(value),flush=True)


def event(method, **params):
    emit(dict(method=method,params=params))


def receive():
    return json.loads(sys.stdin.readline())


def meter(total_i,total_o,last_i,last_o):
    def row(i,o):
        return dict(inputTokens=i,outputTokens=o,totalTokens=i+o,cachedInputTokens=0,reasoningOutputTokens=0)
    event('thread/tokenUsage/updated',threadId='synthetic-thread',turnId='synthetic-turn',
        tokenUsage=dict(total=row(total_i,total_o),last=row(last_i,last_o)))


def tool(index):
    emit(dict(id=100+index,method='item/tool/call',params=dict(threadId='synthetic-thread',
        turnId='synthetic-turn',callId=str(index),tool='read_evidence',
        arguments={'requests':[dict(kind='context',path='/small',reread=True)]})))


mode=sys.argv[1]
while True:
    message=receive();method=message.get('method')
    if method=='initialize':emit(dict(id=message['id'],result={}))
    elif method=='initialized':pass
    elif method=='thread/start':emit(dict(id=message['id'],result={'thread':{'id':'synthetic-thread'}}))
    elif method=='turn/start':
        event('turn/started',turn={'id':'synthetic-turn'})
        emit(dict(id=message['id'],result={'turn':{'id':'synthetic-turn'}}))
        break
if mode=='partial':
    event('item/completed',item=dict(type='agentMessage',phase='partial_answer',text='Synthetic partial answer'))
    meter(90000,1000,90000,1000)
    assert receive()['method']=='turn/interrupt'
    event('turn/completed',turn={'status':'interrupted'})
else:
    tool(1);assert 'result' in receive()
    meter(39000 if mode=='stop' else 1000,1000,39000 if mode=='stop' else 1000,1000)
    tool(2);response=receive()
    if mode=='stop':
        assert response['method']=='turn/interrupt'
        meter(78000,2000,39000,1000)
        event('turn/completed',turn={'status':'interrupted'})
    else:
        assert 'result' in response
        meter(2100,1100,1100,100)
        event('item/completed',item=dict(type='agentMessage',phase='final_answer',text='{"proposal_json":"{}"}'))
        meter(3300,1200,1200,100)
        event('turn/completed',turn={'status':'completed'})
