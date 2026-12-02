"""Bounded navigation of visible JSON; no expressions, execution or raw arrays.

Pointers follow RFC 6901. Every page binds the bytes it actually parsed, and
container children are summaries rather than recursively expanded geometry.
"""
import hashlib
import json
import re

from .contracts.strict_io import loads
from .contracts.tool_feedback import ToolContractError

MAX_BYTES = 32 * 1024**2
MAX_COUNT = 32


def describe(value):
    if isinstance(value, dict):return dict(type='object',length=len(value))
    if isinstance(value, list):return dict(type='array',length=len(value))
    if isinstance(value, str):
        raw=value.encode('utf-8');part=raw[:1024].decode('utf-8','ignore')
        return dict(type='string',value=part,bytes=len(raw),truncated=len(raw)>1024)
    return dict(type='null' if value is None else 'boolean' if type(value) is bool else 'number',value=value)


def child_pointer(parent,key):
    return parent+'/'+str(key).replace('~','~0').replace('/','~1')


def page(value,pointer,offset,count):
    result=dict(summary=describe(value),offset=offset,entries=[],next_offset=None)
    if isinstance(value,(dict,list)):
        keys=list(value) if isinstance(value,dict) else range(len(value))
        used=0
        for key in keys[offset:offset+count]:
            row=dict(key=key,pointer=child_pointer(pointer,key),summary=describe(value[key]))
            cost=len(json.dumps(row,ensure_ascii=False).encode())
            if cost>12000 and not result['entries']:
                raise ValueError('JSON member name exceeds navigation feedback limit')
            if used+cost>12000:break
            result['entries'].append(row);used+=cost
        end=offset+len(result['entries'])
        result['next_offset']=end if end<len(value) else None
    return result


def read(workspace,path,pointer='',offset=0,count=16):
    if (not isinstance(pointer,str) or len(pointer.encode())>2048 or
            pointer and (not pointer.startswith('/') or re.search(r'~(?![01])',pointer))):
        raise ValueError('pointer must be empty or a bounded JSON pointer; escape ~ as ~0 and / as ~1')
    if type(offset) is not int or offset<0 or type(count) is not int or not 1<=count<=MAX_COUNT:
        raise ToolContractError('json_read offset >= 0 and count 1..{} required'.format(MAX_COUNT),
            code='JSON_PAGE_RANGE_INVALID',expected=dict(offset='integer >= 0',count='integer 1..'+str(MAX_COUNT)),
            next_action='Request at most {} children, then follow next_offset. This is a page size, not a file or simulation limit.'.format(MAX_COUNT))
    p=workspace.file(path)
    if not p.is_file() or p.stat().st_size>MAX_BYTES:
        raise ValueError('json_read accepts visible JSON up to 32 MiB; use bounded analysis for larger data')
    with p.open('rb') as stream:raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('JSON grew beyond input limit')
    try:value=loads(raw.decode('utf-8'))
    except RecursionError:raise ValueError('JSON nesting exceeds parser limit')
    current=''
    for token in pointer.split('/')[1:] if pointer else []:
        key=token.replace('~1','/').replace('~0','~')
        if isinstance(value,dict) and key in value:value=value[key]
        elif isinstance(value,list) and re.fullmatch(r'0|[1-9][0-9]*',key) and len(key)<12 and int(key)<len(value):value=value[int(key)]
        else:
            raise ToolContractError('JSON pointer does not address an existing value',
                code='JSON_PATH_NOT_FOUND',field=current,actual=describe(value),
                parent=dict(path=path,sha256=hashlib.sha256(raw).hexdigest(),pointer=current,
                    **page(value,current,0,16)),
                next_action='Use an existing child pointer in parent.entries; follow parent.next_offset for more. The requested field is still missing, not substituted.')
        current=child_pointer(current,key)
    result=dict(path=path,sha256=hashlib.sha256(raw).hexdigest(),pointer=pointer,**page(value,pointer,offset,count),
        scope='JSON navigation only, not validation or acceptance. Containers are not expanded; use child pointers. Array order and indices are original.')
    result['next']=(dict(op='json_read',path=path,pointer=pointer,offset=result['next_offset'],count=count)
                    if result['next_offset'] is not None else None)
    return result
