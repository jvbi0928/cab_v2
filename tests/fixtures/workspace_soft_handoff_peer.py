"""Synthetic protocol peer. No model, solver, geometry or acceptance claim."""
import json
import sys


case = sys.argv[1]
number = 0
previous = 0
delayed_steer = None
thread = 'synthetic-thread'


def send(value):
    print(json.dumps(value), flush=True)


def event(method, params):
    send(dict(method=method, params=params))


def usage(value):
    global previous
    def counter(i):
        return dict(inputTokens=i, outputTokens=0, cachedInputTokens=0,
                    reasoningOutputTokens=0, totalTokens=i)
    event('thread/tokenUsage/updated', dict(threadId=thread, turnId=turn,
        tokenUsage=dict(total=counter(value), last=counter(value-previous))))
    previous = value


def call(name, arguments):
    send(dict(id=name, method='item/tool/call', params=dict(threadId=thread,
        turnId=turn, callId=name, tool='workspace', arguments=arguments)))


def handoff():
    call('tool-handoff', dict(op='write', path='work/handoff.md',
        content='Synthetic handoff only. No native target executed.', expected_sha256=None))


def finish(value):
    event('item/completed', dict(item=dict(type='agentMessage', phase='final_answer',
        text='Synthetic closure, not a completed simulation.')))
    usage(value)
    event('turn/completed', dict(turn=dict(id=turn, status='completed')))


for line in sys.stdin:
    row = json.loads(line)
    method = row.get('method')
    ident = row.get('id')
    if method == 'initialize':
        send(dict(id=ident, result={}))
    elif method in ('thread/start', 'thread/resume'):
        send(dict(id=ident, result=dict(thread=dict(id=thread))))
    elif method == 'turn/start':
        number += 1
        turn = 'synthetic-turn-'+str(number)
        send(dict(id=ident, result=dict(turn=dict(id=turn))))
        event('turn/started', dict(turn=dict(id=turn)))
        if case in ('slow', 'slow_hard', 'late_ack', 'idle_stop') and number == 1:
            usage(1000)
            call('tool-slow', dict(op='read', path='source/example/api.py'))
            if case != 'idle_stop':usage(210000 if case=='slow_hard' else 40000)
        elif number == 2:
            assert case in ('slow','late_ack')
            if delayed_steer:send(dict(id=delayed_steer,result=dict(turnId='synthetic-turn-1')))
            text = '\n'.join(item.get('text', '') for item in row['params']['input'])
            assert 'Owner wait completed' in text and 'factual handoff' in text
            usage(45000)
            handoff()
        else:
            usage(40000)
            if case == 'race':finish(42000)
    elif method == 'turn/steer':
        assert row['params']['threadId'] == thread
        assert row['params']['expectedTurnId'] == turn
        if case == 'late_ack':delayed_steer=ident
        elif case == 'unsupported':
            send(dict(id=ident, error=dict(code=-32601, message='Synthetic unsupported steer')))
        else:
            send(dict(id=ident, result=dict(turnId='foreign' if case == 'foreign' else turn)))
        if case == 'hard':usage(210000)
        elif case == 'disconnect':sys.exit(3)
        elif case == 'new_work':
            call('tool-new-work', dict(op='write', path='work/new_experiment.py',
                content='print(1)', expected_sha256=None))
        elif case not in ('slow', 'late_ack', 'idle_stop', 'race', 'foreign', 'ignore'):
            handoff()
    elif method == 'turn/interrupt':
        send(dict(id=ident, result={}))
        event('turn/completed', dict(turn=dict(id=turn, status='interrupted')))
    elif ident == 'tool-slow':
        result = row['result']
        primary = json.loads(result['contentItems'][0]['text'])
        assert primary['control'] == 'OWNER_TOOL_PENDING'
        finish(185000 if case == 'idle_stop' else 42000)
    elif ident == 'tool-new-work':
        assert not row['result']['success']
        handoff()
    elif ident == 'tool-handoff':
        result = row['result']
        assert result['success']
        assert any('COOPERATIVE_HANDOFF' in item.get('text', '') for item in result['contentItems'])
        finish(46000 if number == 2 else 42000)
