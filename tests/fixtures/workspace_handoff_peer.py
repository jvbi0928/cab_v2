"""Synthetic protocol peer, never a real model or solver success."""
import json
import sys
import time

case=sys.argv[1]
n=0
def send(value):print(json.dumps(value),flush=True)
def event(method,params):send(dict(method=method,params=params))
def usage(value):
    if case=='missing_resume_usage' and n==2:return
    total=dict(inputTokens=value,outputTokens=n*10,cachedInputTokens=0,
               reasoningOutputTokens=0,totalTokens=value+n*10)
    last=dict(total) if n==1 else dict(inputTokens=100,outputTokens=10,cachedInputTokens=0,
                                      reasoningOutputTokens=0,totalTokens=110)
    event('thread/tokenUsage/updated',dict(threadId='synthetic-thread',turnId=turn,
        tokenUsage=dict(total=total,last=last)))
def finish():
    event('item/completed',dict(item=dict(type='agentMessage',phase='final_answer',text='Synthetic peer acknowledgement.')))
    usage(n*100+50)
    event('turn/completed',dict(turn=dict(id=turn,status='completed')))
for line in sys.stdin:
    row=json.loads(line);method=row.get('method')
    if method=='initialize':send(dict(id=row['id'],result={}))
    elif method in ('thread/start','thread/resume'):
        send(dict(id=row['id'],result=dict(thread=dict(id='synthetic-thread'))))
    elif method=='turn/start':
        n+=1;turn='synthetic-turn-'+str(n)
        send(dict(id=row['id'],result=dict(turn=dict(id=turn))))
        event('turn/started',dict(turn=dict(id=turn)))
        usage(n*100)
        if n==1 or (case=='two_waits' and n==2):
            send(dict(id='call-'+str(n),method='item/tool/call',params=dict(threadId='synthetic-thread',
                turnId=turn,callId='call-'+str(n),tool='workspace',arguments=dict(op='read',path='source/example/api.py'))))
            # Must be received before the deliberately slow tool finishes.
            usage(n*100+25)
        else:
            assert row['params']['threadId']=='synthetic-thread'
            assert 'Owner wait completed' in row['params']['input'][0]['text']
            assert 'result_path' in row['params']['input'][0]['text']
            finish()
    elif method=='turn/interrupt':
        send(dict(id=row['id'],result={}))
        event('turn/completed',dict(turn=dict(id=turn,status='interrupted')))
    elif row.get('id','').startswith('call-'):
        value=json.loads(row['result']['contentItems'][0]['text'])
        assert value['control']=='OWNER_TOOL_PENDING' and not value['operation_complete']
        if case=='ignore':
            for i in range(8):
                send(dict(id='extra-'+str(i),method='item/tool/call',params=dict(threadId='synthetic-thread',
                    turnId=turn,callId='extra-'+str(i),tool='workspace',arguments=dict(op='exec',argv=['python3','dup.py']))))
        elif case=='disconnect':sys.exit(3)
        else:
            finish()
            if case=='late_usage':
                time.sleep(.1)
                usage(n*100+75)
