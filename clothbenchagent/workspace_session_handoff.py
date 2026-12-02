"""Cooperative model closure, not a new grant or solver cancellation.

The transport sends this guidance once with turn/steer and repeats it on
subsequent tool results/resume input. The workspace's existing finalization
guard remains the executable authority. Old frozen policies are unchanged.
"""
import json


VERSION = 'cooperative-handoff-v4'
INSTRUCTION = (
    'The owner has reserved the remainder of the ORIGINAL grant for factual handoff. '
    'Stay in the SAME task, thread and workspace. Stop new investigation, asset generation '
    'and simulation launches. Do not cancel or restart an existing job. Await its original '
    'result, use retained evidence, write work/handoff.md with completed work and unmet '
    'obligations, then finish this turn. If a tool returns OWNER_TOOL_PENDING, yield this '
    'turn immediately; the owner waits and resumes this same thread with the actual result '
    'and these same restrictions. A warning is not a failed simulation, and closure is '
    'not acceptance. No budget, repair count or uncertain token tail is reset.')


def control():
    return dict(owner_workflow_control=dict(control='COOPERATIVE_HANDOFF',
        instruction=INSTRUCTION, budget_extended=False, scene_accepted=False))


def attach(result):
    return dict(result, contentItems=list(result['contentItems']) +
        [dict(type='inputText', text=json.dumps(control()))])


def inputs():
    return [dict(type='text', text=INSTRUCTION, text_elements=[])]
