"""Bounded UTF-8 source navigation, including lines longer than one response.

Continuation binds the original bytes, not an assumed unchanged work file.
Columns count Unicode code points; JSON/geometry should use structured readers.
"""
import hashlib
import json

MAX_INPUT = 2 * 1024**2
MAX_TEXT = 12000


def read(workspace, path, start=1, count=120, column=0, expected_sha256=None):
    if (type(start) is not int or start < 1 or type(count) is not int or count < 1 or
            type(column) is not int or column < 0):
        raise ValueError('read requires 1-based start >= 1, count >= 1, column >= 0; integer values only')
    p = workspace.file(path)
    if not p.is_file() or p.stat().st_size > MAX_INPUT:
        raise ValueError('read bounded text only; use json_read for JSON or bounded analysis')
    with p.open('rb') as stream:
        data = stream.read(MAX_INPUT + 1)
    if len(data) > MAX_INPUT or b'\0' in data:
        raise ValueError('binary or oversized text read rejected')
    identity = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and expected_sha256 != identity:
        raise ValueError('text changed between pages; restart the read using the current content')
    rows = data.decode('utf-8').splitlines()
    if column and (start > len(rows) or column >= len(rows[start-1])):
        raise ValueError('column must address a character in the requested line')
    selected = []
    line, col = start, column
    # Budget serialized text, so escapes and multibyte text cannot inflate a
    # small-looking page beyond the feedback envelope.
    def size(text):
        return len(json.dumps(text, ensure_ascii=False).encode('utf-8'))
    while line <= len(rows) and len(selected) < min(count, 200):
        source = rows[line-1][col:]
        prefix = str(line) + ': '
        before = '\n'.join(selected)
        joiner = '\n' if selected else ''
        if size(before + joiner + prefix + source) <= MAX_TEXT:
            selected.append(prefix + source)
            line += 1
            col = 0
            continue
        if selected:
            break
        low, high = 0, len(source)
        while low < high:
            middle = (low + high + 1) // 2
            if size(prefix + source[:middle]) <= MAX_TEXT:
                low = middle
            else:
                high = middle - 1
        if not low:
            raise ValueError('text prefix exceeds read envelope')
        selected.append(prefix + source[:low])
        col += low
        break
    cursor = dict(op='read', path=path, start=line, count=count,
                  column=col, expected_sha256=identity) if line <= len(rows) else None
    return dict(path=path, sha256=identity, text='\n'.join(selected), start=start, column=column,
                requested_count=count, returned_count=len(selected), next_line=line if cursor else None,
                next=cursor, partial_line=bool(col),
                scope='Numbered source text. Follow next exactly for byte-bound continuation; column counts Unicode characters.')
