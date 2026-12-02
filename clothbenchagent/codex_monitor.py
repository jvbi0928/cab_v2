"""Bounded read tools and live usage control for the installed Codex app-server.

Stdlib-only: runs in the same isolated provider as codex_proposal.py. Cancellation
is responsive to usage notifications, NOT a provider-side exact token cap. The
current upstream response can overshoot; incomplete usage remains a lower bound.
"""
import hashlib
import ast
import copy
import json
import io
import math
import os
from pathlib import Path
import select
import subprocess
import time
import tokenize

if __package__:
    from .model_context import project_execution_inventories
else:  # The isolated adapter mounts these exact hash-bound stdlib modules.
    from model_context import project_execution_inventories


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


def write(path, value):
    path = Path(path)
    temporary = path.with_name(path.name+'.tmp')
    with temporary.open('w') as stream:
        stream.write(dump(value))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(str(temporary), str(path))


class ReadBudgetExceeded(RuntimeError):
    pass


class DeliveryPreflightError(ReadBudgetExceeded):
    def __init__(self, report):
        self.report = report
        super().__init__('model delivery preflight failed: '+report['reason'])


READ_TOOL = {'type': 'function', 'name': 'read_evidence', 'description':
    'Read approved model context by JSON pointer, or catalogued text files by line. '
    'Batch related reads. Outputs are byte-bounded. No shell, arbitrary paths or raw geometry. '
    'Use kind=symbols on approved Python files for a paged function/class index, then read exact lines. '
    'Use kind=search with query for a literal, case-sensitive search across approved text; '
    'path is an approved file path/alias or repository-relative prefix, not a host directory. Search hits are navigation, '
    'not delivered source evidence: follow with kind=file to inspect context. '
    'Use kind=catalog with path as a filename substring and start/count to page approved paths. '
    'For a list or symbol index, start is zero-based and count is items; for files start is one-based lines. '
    'At most 300 items/lines are returned per page even if count is larger. '
    'File lines and context selections already delivered in this invocation are referenced, not sent twice; '
    'use reread:true only if you genuinely need those bytes again. '
    'Optional fields selects dictionary fields (also for each list entry). Oversized results '
    'return navigation metadata, NOT silently truncated evidence.',
    'inputSchema': {'type': 'object', 'properties': {'requests': {'type': 'array', 'maxItems': 16,
        'items': {'type': 'object', 'properties': {
            'kind': {'type': 'string', 'enum': ['context', 'file', 'symbols', 'catalog', 'search']},
            'path': {'type': 'string'}, 'start': {'type': 'integer', 'minimum': 0},
            'query': {'type': 'string', 'minLength': 1, 'maxLength': 256},
            'count': {'type': 'integer', 'minimum': 1, 'maximum': 10000},
            'reread': {'type': 'boolean'},
            'fields': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 30}},
            'required': ['kind', 'path'], 'additionalProperties': False}}},
        'required': ['requests'], 'additionalProperties': False}}


class BoundedReader:
    def __init__(self, context, config, per_call=24576, total=196608, max_calls=32):
        self.context = context
        self.files = {}
        self.per_call, self.total, self.max_calls = per_call, total, max_calls
        self.bytes = self.calls = 0
        self.delivered_lines = {}
        self.delivered_context = set()
        self.bootstrap_context = {}
        for item in context.get('source_view', {}).get('files', {}).values():
            self.files[item['view_path']] = dict(path=item['view_path'], sha256=item['sha256'],
                original_path=item['path'], repository_relative=item['repository_relative'])
        for path in config['documentation_paths']:
            self.files[path] = dict(path=path, sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest())
        if context.get('skill_mode') == 'on':
            for name, sha in context['skill']['file_hashes'].items():
                self.files['/skill/'+name] = dict(path='/skill/'+name, sha256=sha)
        # Aliases refer ONLY to already-authorized snapshots. Never open the
        # original host path or normalize a requested ../ path into permission.
        self.aliases = {}
        ambiguous = set()
        for path, entry in self.files.items():
            for alias in (entry.get('original_path'), entry.get('repository_relative')):
                if not alias or alias in self.files:
                    continue
                if alias in self.aliases and self.aliases[alias] != path:
                    ambiguous.add(alias)
                else:
                    self.aliases[alias] = path
        for alias in ambiguous:
            self.aliases.pop(alias, None)

    def catalog(self, start=0, count=None, path=''):
        entries = [v for _, v in sorted(self.files.items()) if not path or
                   path in v.get('repository_relative', v['path'])]
        selected = entries[start:] if count is None else entries[start:start+count]
        cursor = start+len(selected)
        return {'context_keys': list(self.context), 'files': selected,
            'total_files':len(entries), 'start':start, 'next_start':cursor if cursor<len(entries) else None,
            'limits': {'per_tool_bytes': self.per_call, 'total_tool_bytes': self.total,
                'max_tool_calls': self.max_calls}, 'used': {'bytes': self.bytes, 'calls': self.calls}}

    def search(self, prefix, query, start, count):
        if not isinstance(query, str) or not 1 <= len(query) <= 256 or '\n' in query or '\r' in query:
            raise ValueError('bounded single-line literal search query required')
        # Never resolve a host path, run a shell/regex, or follow repository code.
        # Only already-authorized immutable snapshots may be searched.
        hits, matching_files, scanned, cursor, more = [], 0, 0, 0, False
        selected_path = self.aliases.get(prefix,prefix)
        exact_path = selected_path if selected_path in self.files else None
        for path, entry in sorted(self.files.items()):
            relative = entry.get('repository_relative', path)
            if exact_path and path != exact_path or not exact_path and prefix and not relative.startswith(prefix):
                continue
            scanned += 1
            payload = self._file_payload(path)
            if hashlib.sha256(payload).hexdigest() != entry['sha256']:
                raise ValueError('catalogued file changed')
            found = False
            for line_number, line in enumerate(payload.decode('utf-8').splitlines(), 1):
                if query not in line:
                    continue
                if not found: matching_files += 1; found = True
                if cursor >= start:
                    if len(hits) == count:
                        more = True
                        break
                    offset = max(0, line.index(query)-80)
                    excerpt = line[offset:offset+400]
                    hits.append(dict(path=path, repository_relative=relative, sha256=entry['sha256'],
                        line=line_number, excerpt=excerpt, excerpt_start_column=offset+1,
                        excerpt_truncated=offset>0 or offset+len(excerpt)<len(line)))
                cursor += 1
            if more: break
        if not scanned:
            raise ValueError('search path matches no approved file; use catalog to select an authorized path/prefix')
        return dict(matches=hits, start=start, next_start=start+len(hits) if more else None,
            scanned_files=scanned, matching_files_scanned=matching_files,
            search_complete=not more, query=query, prefix=prefix,
            notice='Literal search in the approved text scope only; no hit is not proof of unsupported capability. '
                   'Excerpts are navigation, not delivered source evidence; read surrounding lines before citing.')

    def source_read_receipt(self, context_digest):
        return dict(schema_version='source-read-receipt-v1', context_digest=context_digest,
            source_view_digest=self.context.get('source_view',{}).get('manifest_digest'),
            files=[dict(path=path, sha256=sha, repository_relative=self.files[path].get('repository_relative'),
                        delivered_ranges=self._ranges(lines))
                   for (path,sha),lines in sorted(self.delivered_lines.items())],
            notice='Actual delivered source lines, not proof of model understanding or runtime correctness.')

    def _file_payload(self, path):
        # Called only AFTER resolving an existing catalog entry. Offline tools
        # may map this same authorized path to a copied snapshot, not grant it.
        return Path(path).read_bytes()

    def _context_value(self, path):
        if not isinstance(path, str) or path and not path.startswith('/'):
            raise ValueError('context path must be a JSON pointer')
        value = self.context
        for part in path.split('/')[1:] if path else []:
            part = part.replace('~1', '/').replace('~0', '~')
            value = value[int(part)] if isinstance(value, list) else value[part]
        return value

    def mark_context_bootstrap(self, delivered, path=''):
        """Cache only complete, exactly reconstructible context subtrees."""
        original = self._context_value(path)
        decoded = delivered
        if dump(original) == dump(delivered):
            self.bootstrap_context[path] = hashlib.sha256(dump(original).encode()).hexdigest()
            return
        if isinstance(delivered, dict) and delivered.get('encoding') == 'factored-records-v1':
            decoded = decode_factored_records(delivered)
        elif (isinstance(delivered, dict) and delivered.get('encoding') == 'columnar-records-v1'
                and isinstance(original, list)):
            decoded = [None]*delivered['count']
            for group in delivered['groups']:
                for index, row in zip(group['indices'], group['rows']):
                    decoded[index] = dict(zip(group['columns'], row))
        if dump(original) == dump(decoded):
            self.bootstrap_context[path] = hashlib.sha256(dump(original).encode()).hexdigest()
        elif isinstance(delivered, dict) and isinstance(original, dict):
            for key, value in delivered.items():
                if key in original:
                    self.mark_context_bootstrap(value, path+'/'+key.replace('~', '~0').replace('/', '~1'))

    def _context_seen(self, path, selection_hash, start, count, fields):
        if (path, selection_hash, start, count, dump(fields)) in self.delivered_context:
            return True
        for pointer, sha in self.bootstrap_context.items():
            if pointer == path or path.startswith(pointer+'/') or pointer == '':
                if hashlib.sha256(dump(self._context_value(pointer)).encode()).hexdigest() == sha:
                    return True
        return False

    def read_one(self, request):
        if not isinstance(request, dict) or not set(request).issubset({'kind', 'path', 'start', 'count', 'fields', 'reread', 'query'}):
            raise ValueError('invalid bounded read request')
        kind, path = request['kind'], request['path']
        if not isinstance(path,str) or 'query' in request and kind != 'search':
            raise ValueError('text path required; query is for literal search only')
        start, count = request.get('start', 0), request.get('count', 80)
        if type(start) is not int or start < 0 or type(count) is not int or not 1 <= count <= 10000:
            raise ValueError('invalid read window')
        reread = request.get('reread', False)
        if type(reread) is not bool or reread and kind not in ('file', 'context'):
            raise ValueError('reread is a boolean option for file/context reads only')
        requested_count, count = count, min(count, 300)
        if kind == 'catalog':
            return dict(self.catalog(start,count,path), requested_count=requested_count, effective_count=count)
        if kind == 'search':
            return dict(self.search(path,request.get('query'),start,count),
                        requested_count=requested_count,effective_count=count)
        if kind == 'context':
            if path in ('/source_inventory','/source_view','/source_view/files') and 'source_view' in self.context:
                # This metadata is already accessible through the paged catalog.
                # Do not replay two full copies of a repository manifest into
                # every later model turn. Individual original entries remain
                # addressable; no source permission or owner data is changed.
                value=self._context_value(path)
                return dict(path=path,delivery_status='use_paged_catalog',
                    source_metadata_sha256=hashlib.sha256(dump(value).encode()).hexdigest(),
                    notice='Use kind=catalog (path filters filenames) and kind=search, then kind=file. '
                        'The catalog has paths and hashes. If a particular original inventory field is needed, '
                        'read /source_inventory/<file_id> or /source_view/files/<file_id>; bulk metadata is not replayed.')
            value = self._context_value(path)
            is_list = isinstance(value, list)
            total = len(value) if isinstance(value, (list, dict)) else None
            if isinstance(value, list):
                value = value[start:start+count]
            fields = request.get('fields')
            if fields is not None:
                if not isinstance(fields, list) or len(fields) > 30 or any(not isinstance(k, str) for k in fields):
                    raise ValueError('invalid field projection')
                def project(item):
                    if not isinstance(item, dict):
                        raise ValueError('fields projection requires objects')
                    return {k: item[k] for k in fields if k in item}
                value = [project(v) for v in value] if isinstance(value, list) else project(value)
            sha = hashlib.sha256(dump(value).encode()).hexdigest()
            if not reread and self._context_seen(path, sha, start, count, fields):
                return {'path':path, 'delivery_status':'already_delivered', 'value_sha256':sha,
                    'notice':'Exact selection already delivered in this invocation; reread:true requests it again.'}
            if len(dump(value).encode()) > self.per_call-2048:
                return {'path': path, 'error': 'selection too large; choose fields or narrower pointer/window',
                    'keys': list(value) if isinstance(value, dict) else None, 'total_items': total}
            return {'path': path, 'value': value, 'total_items': total, 'start': start,
                    'value_sha256':sha, 'returned_items':len(value) if is_list else None,
                    'selection_fields':fields,
                    'requested_count':requested_count, 'effective_count':count, 'page_limited':requested_count>count}
        requested_path = path
        if kind in ('file', 'symbols'):
            path = self.aliases.get(path, path)
        if kind not in ('file', 'symbols') or path not in self.files:
            raise ValueError('file is not in the owner-approved text catalog')
        entry = self.files[path]
        payload = self._file_payload(path)
        if hashlib.sha256(payload).hexdigest() != entry['sha256']:
            raise ValueError('catalogued file changed')
        lines = payload.decode('utf-8').splitlines()
        # Original/repository-relative aliases are already in the catalog.
        # Keep the binding hash and canonical path on every receipt, but do not
        # repeat the entire catalog row or the same tool instructions per file.
        header = {'path':entry['path'],'sha256':entry['sha256'],'requested_path':requested_path}
        if kind == 'symbols':
            # Snapshots are commonly named by file_id, without an extension.
            # Type comes from owner-approved provenance, never the requested
            # alias. Read and parse only the hash-checked snapshot bytes.
            source_name = entry.get('original_path') or entry.get('repository_relative') or entry['path']
            if Path(source_name).suffix != '.py':
                raise ValueError('symbol navigation supports approved Python text only; use line reads for other formats')
            # Parse text, never import or execute it. On Python 3.7 end_lineno
            # is absent, so give conservative source windows bounded by the
            # next statement in the enclosing body, not guessed exact AST ends.
            parser = 'ast'
            try:
                tree = ast.parse(payload.decode('utf-8'))
            except (SyntaxError, ValueError, RecursionError):
                tree = None
                parser = 'tokenize-fallback'
            symbols = []
            def walk(body, prefix, end):
                for i,node in enumerate(body):
                    stop = body[i+1].lineno-1 if i+1<len(body) else end
                    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        name = prefix+node.name
                        symbols.append({'name':name, 'kind':'class' if isinstance(node,ast.ClassDef) else 'function',
                            'start_line':node.lineno,'window_end_line':stop})
                        walk(node.body,name+'.',stop)
            if tree is not None:
                walk(tree.body,'',len(lines))
            else:
                # A host running Python 3.7 may read a repository using 3.10
                # syntax. A lexical index is sufficient for navigation, NOT
                # syntax validation or qualified scope/behavior claims. Never
                # execute/import the repository or install its dependencies.
                try:
                    tokens = list(tokenize.generate_tokens(io.StringIO(payload.decode('utf-8')).readline))
                except (tokenize.TokenError, IndentationError, SyntaxError):
                    raise ValueError('source cannot be lexically indexed; use line reads')
                if any(token.type == tokenize.ERRORTOKEN and token.string.strip() for token in tokens):
                    raise ValueError('source contains lexical errors; use line reads')
                for i, token in enumerate(tokens[:-1]):
                    if token.type == tokenize.NAME and token.string in ('def','class') and tokens[i+1].type == tokenize.NAME:
                        symbols.append(dict(name=tokens[i+1].string,
                            kind='class' if token.string=='class' else 'function',
                            start_line=token.start[0],window_end_line=len(lines)))
                for i in range(len(symbols)-1):
                    symbols[i]['window_end_line']=symbols[i+1]['start_line']-1
            selected, cursor = [], start
            for item in symbols[start:start+count]:
                if len(dump(selected+[item]).encode()) > self.per_call-2048: break
                selected.append(item); cursor+=1
            return dict(header, symbols=selected, total_symbols=len(symbols), navigation_parser=parser,
                start=start, next_start=cursor if cursor<len(symbols) else None,
                requested_count=requested_count, effective_count=count, page_limited=requested_count>count,
                notice='Navigation only; conservative source windows, not behavior proof or delivered source lines. '
                       'Read the consumer/activation lines before making capability claims. Conditional definitions may require line reads. '
                       'tokenize-fallback uses unqualified names and windows ending at the next definition; it does not validate syntax or scope.')
        start = max(1, start)
        selected, used, delivered, reused = [], 0, [], []
        seen = self.delivered_lines.get((entry['path'], entry['sha256']), set())
        cursor = start
        for index in range(start-1, min(len(lines), start-1+count)):
            if not reread and index+1 in seen:
                reused.append(index+1)
                cursor = index+2
                continue
            line = '{}: {}'.format(index+1, lines[index])
            size = len(line.encode())+1
            if size > self.per_call-2048:
                if not selected:
                    return {'path': path, 'error': 'single line exceeds byte cap; raw line not delivered',
                        'line': index+1, 'line_bytes': size, 'sha256': entry['sha256']}
                break
            if used+size > self.per_call-2048:
                break
            selected.append(line)
            delivered.append(index+1)
            cursor = index+2
            used += size
        return dict(header, text='\n'.join(selected), start=start, total_lines=len(lines),
            next_line=cursor if cursor <= len(lines) else None,
            delivered_ranges=self._ranges(delivered), already_delivered_ranges=self._ranges(reused),
            requested_count=requested_count, effective_count=count, page_limited=requested_count>count)

    @staticmethod
    def _ranges(indices):
        result = []
        for index in sorted(set(indices)):
            if result and result[-1][1]+1 == index:
                result[-1][1] = index
            else:
                result.append([index,index])
        return result

    def mark_delivered(self, rows):
        """Commit only bytes actually included in a bootstrap/tool response.

        A prepared-but-withheld response or batch-overflow entry must not make
        future reads say that the model has already seen its contents.
        """
        if isinstance(rows, str): rows = json.loads(rows)
        if isinstance(rows, dict) and rows.get('error'):
            return  # Invalid tool arguments return one error object, no sources.
        if not isinstance(rows, list):
            raise ValueError('delivered response must contain source rows or an error')
        for row in rows:
            if 'value' in row and not row.get('error'):
                sha = hashlib.sha256(dump(row['value']).encode()).hexdigest()
                if sha != row.get('value_sha256'):
                    raise ValueError('delivered context selection hash differs')
                self.delivered_context.add((row['path'], sha, row['start'], row['effective_count'],
                                           dump(row['selection_fields'])))
            if row.get('error') or not row.get('delivered_ranges'):
                continue
            path, sha = row['path'], row['sha256']
            if path not in self.files or sha != self.files[path]['sha256']:
                raise ValueError('delivered file differs from the approved catalog')
            lines = self.delivered_lines.setdefault((path,sha), set())
            for lo,hi in row['delivered_ranges']:
                if type(lo) is not int or type(hi) is not int or not 1 <= lo <= hi <= row['total_lines']:
                    raise ValueError('invalid delivered source range')
                lines.update(range(lo,hi+1))

    def _fit_read(self, request, allowance, index):
        """Fit one request in its fair share, retaining an explicit continuation.

        No file/type/scenario-specific hint. Trial pages never mark delivery.
        Even when a single line cannot fit, later requests still get a turn.
        """
        if not isinstance(request, dict):
            raise ValueError('invalid bounded read request')
        def page(count=None):
            selected = dict(request)
            if count is not None:
                selected['count'] = count
            row = self.read_one(selected)
            row['request_index'] = index
            if 'requested_count' in row:
                # Internal byte-fitting probes are not the model's request.
                row['requested_count'] = request.get('count',80)
                row['page_limited'] = row['requested_count'] > row['effective_count']
            if row.get('error'):
                row['delivery_status'] = 'unavailable'
            else:
                row.setdefault('delivery_status', 'complete')
                next_start = None
                if request['kind'] == 'file' and row.get('next_line') is not None:
                    next_start = row['next_line']
                elif request['kind'] in ('symbols','catalog','search'):
                    next_start = row.get('next_start')
                elif request['kind'] == 'context' and row.get('returned_items') is not None:
                    next_start = row['start']+row['returned_items']
                    if next_start >= row['total_items']:
                        next_start = None
                start = max(1, request.get('start', 0)) if request['kind'] == 'file' else request.get('start', 0)
                end = start+request.get('count', 80)
                if next_start is not None and next_start < end:
                    row['delivery_status'] = 'partial'
                    row['next_request'] = dict(request, start=next_start, count=end-next_start)
            return row
        row = page()
        if len(dump(row).encode()) <= allowance and not row.get('error'):
            return row
        best, low, high = None, 1, min(request.get('count', 80), 300)
        while low <= high:
            mid = (low+high)//2
            candidate = page(mid)
            if len(dump(candidate).encode()) <= allowance and not candidate.get('error'):
                best = candidate
                low = mid+1
            else:
                high = mid-1
        if best is not None:
            return best
        if len(dump(row).encode()) <= allowance:
            return row
        return {'request_index':index, 'delivery_status':'deferred',
            'error':'batch byte share too small for this selection; use a narrower pointer/window or a separate read'}

    def call(self, arguments, commit=True):
        if self.calls >= self.max_calls:
            raise ReadBudgetExceeded('bounded read tool call limit reached')
        self.calls += 1
        if (not isinstance(arguments, dict) or set(arguments) != {'requests'} or
                not isinstance(arguments['requests'], list) or not 1 <= len(arguments['requests']) <= 16):
            raise ValueError('one to sixteen bounded read requests required')
        rows = []
        committed = self.delivered_lines
        committed_context = self.delivered_context
        self.delivered_lines = {key:set(value) for key,value in committed.items()}
        self.delivered_context = set(committed_context)
        try:
            requests = arguments['requests']
            for index, request in enumerate(requests):
                # Deterministic fair shares, redistributing unused bytes forward.
                # Reserve JSON separators; return one receipt for EVERY request.
                allowance = (self.per_call-len(dump(rows).encode())-2*len(requests))//(len(requests)-index)
                try:
                    row = self._fit_read(request, allowance, index)
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    row = {'error': str(exc)[:256], 'request_index':index, 'delivery_status':'unavailable'}
                rows.append(row)
                self.mark_delivered([row])  # speculative within this batch only
            # Fair first pages protect later requests. Then give unused space
            # back to earlier partial pages: a small later file must not force
            # another model round trip just because its reserved share was idle.
            # Rebuild against the pre-batch cache, in order, so overlapping reads
            # deduplicate truthfully and withheld trials never become evidence.
            for index in range(len(requests)):
                if rows[index]['delivery_status'] not in ('partial', 'deferred'):
                    continue
                spare = self.per_call-len(dump(rows).encode())-2*len(requests)
                if spare < 256:
                    break
                allowances = [len(dump(row).encode()) for row in rows]
                allowances[index] += spare
                self.delivered_lines = {key:set(value) for key,value in committed.items()}
                self.delivered_context = set(committed_context)
                expanded = []
                for j, (request, allowance) in enumerate(zip(requests, allowances)):
                    try:
                        row = self._fit_read(request, allowance, j)
                    except (ValueError, KeyError, IndexError, TypeError) as exc:
                        row = {'error':str(exc)[:256], 'request_index':j, 'delivery_status':'unavailable'}
                    expanded.append(row)
                    self.mark_delivered([row])
                rows = expanded
        finally:
            self.delivered_lines = committed
            self.delivered_context = committed_context
        result = dump(rows)
        size = len(result.encode())
        if size > self.per_call or self.bytes+size > self.total:
            raise ReadBudgetExceeded('bounded read output byte limit reached')
        self.bytes += size
        if commit: self.mark_delivered(rows)
        return result


def columnar_records(records):
    """Losslessly encode repeated dictionary keys, retaining missing vs null.

    Group by exact key set so no task parameter, dependency or evidence
    requirement is discarded. This is delivery compression, not a new check.
    """
    groups = []
    for index, record in enumerate(records):
        columns = sorted(record)
        group = next((g for g in groups if g['columns'] == columns), None)
        if group is None:
            group = {'columns': columns, 'indices': [], 'rows': []}
            groups.append(group)
        group['indices'].append(index)
        group['rows'].append([record[key] for key in columns])
    return {'encoding': 'columnar-records-v1', 'count': len(records), 'groups': groups,
            'decode': 'For each row, zip columns with values; indices restore original order. '
                      'All values and original key presence are retained.'}


def factored_records(value):
    """An exact record table: shared fields once, remaining columns per row.

    This codec has no solver, field-name, default or tolerance knowledge. Group
    by key presence; JSON equality (not Python's True == 1) decides sharing.
    Values are literal JSON, never interpreted as reference/encoding markers.
    """
    mapping = isinstance(value, dict)
    keys = sorted(value) if mapping else None
    records = [value[key] for key in keys] if mapping else value
    if (not isinstance(records, list) or len(records) < 2 or
            not all(isinstance(row, dict) for row in records)):
        return value
    def group_rows(columns, rows, indices):
        common_indices = [i for i in range(len(columns))
                          if all(dump(row[i]) == dump(rows[0][i]) for row in rows)]
        return {'indices':indices, 'common':{columns[i]:rows[0][i] for i in common_indices},
            'columns':[key for i,key in enumerate(columns) if i not in common_indices],
            'rows':[[v for i,v in enumerate(row) if i not in common_indices] for row in rows]}

    def split_group(columns, rows, indices):
        # Repeated checks across phases often share more than the whole table.
        # Select splits strictly by encoded byte gain, not by known predicates,
        # solver names, phases or roles. Explicit groups avoid implicit defaults.
        best = [group_rows(columns, rows, indices)]
        best_size = len(dump(best).encode())
        chosen = None
        for col in range(len(columns)):
            buckets = {}
            for index, row in zip(indices, rows):
                bucket = buckets.setdefault(dump(row[col]), ([],[]))
                bucket[0].append(index); bucket[1].append(row)
            if not 1 < len(buckets) <= min(32,len(rows)//2):
                continue
            proposed = [group_rows(columns,r,i) for i,r in buckets.values()]
            size = len(dump(proposed).encode())
            if size+128 < best_size:
                best, best_size, chosen = proposed, size, list(buckets.values())
        if chosen is not None:
            return [group for indices,rows in chosen for group in split_group(columns,rows,indices)]
        return best

    groups = [part for group in columnar_records(records)['groups']
              for part in split_group(group['columns'],group['rows'],group['indices'])]
    result = {'encoding':'factored-records-v1', 'count':len(records), 'record_keys':keys,
        'groups':groups, 'decode':'For each group and row: merge common with zip(columns,row). '
        'Place at indices; record_keys=null means a list, otherwise key records by record_keys[index]. '
        'Common fields apply to EVERY row in that group. Values are literal, not nested encodings. '
        'Missing keys, nulls, units, scopes and all restrictions are retained.'}
    raw_size, packed_size = len(dump(value).encode()), len(dump(result).encode())
    return result if packed_size+256 < raw_size and packed_size < raw_size*0.9 else value


def decode_factored_records(value):
    """Strict inverse, also used before crediting an exact delivered subtree."""
    if (set(value) != {'encoding','count','record_keys','groups','decode'} or
            value['encoding'] != 'factored-records-v1' or type(value['count']) is not int or
            not 2 <= value['count'] <= 100000 or not isinstance(value['groups'], list)):
        raise ValueError('invalid factored record table')
    count, keys = value['count'], value['record_keys']
    if keys is not None and (not isinstance(keys,list) or len(keys)!=count or
            any(not isinstance(k,str) for k in keys) or len(set(keys))!=count):
        raise ValueError('invalid factored record keys')
    restored, seen = [None]*count, set()
    for group in value['groups']:
        if not isinstance(group,dict) or set(group) != {'common','columns','indices','rows'}:
            raise ValueError('invalid factored record group')
        common, columns, indices, rows = (group[k] for k in ('common','columns','indices','rows'))
        if (not isinstance(common,dict) or not isinstance(columns,list) or
                any(not isinstance(k,str) for k in columns) or len(set(columns))!=len(columns) or
                set(columns).intersection(common) or not isinstance(indices,list) or
                not isinstance(rows,list) or not rows or len(indices)!=len(rows)):
            raise ValueError('invalid factored record columns')
        for index, row in zip(indices, rows):
            if (type(index) is not int or not 0 <= index < count or index in seen or
                    not isinstance(row,list) or len(row)!=len(columns)):
                raise ValueError('invalid factored record row')
            seen.add(index)
            restored[index] = copy.deepcopy(dict(common, **dict(zip(columns,row))))
    if len(seen)!=count:
        raise ValueError('incomplete factored record table')
    return dict(zip(keys,restored)) if keys is not None else restored


def factor_context_records(value, receipts, path=''):
    """Pack profitable record collections; never nest codecs inside a table."""
    if isinstance(value, (dict,list)):
        if isinstance(value,dict) and value.get('encoding') in ('columnar-records-v1','factored-records-v1'):
            return value
        packed = factored_records(value)
        if packed is not value:
            if dump(decode_factored_records(packed)) != dump(value):
                raise ValueError('factored context round trip differs')
            receipts.append({'path':path, 'encoding':'factored-records-v1',
                'original_bytes':len(dump(value).encode()), 'delivered_bytes':len(dump(packed).encode()),
                'original_sha256':hashlib.sha256(dump(value).encode()).hexdigest()})
            return packed
        if isinstance(value,dict):
            return {k:factor_context_records(v,receipts,path+'/'+k.replace('~','~0').replace('/','~1'))
                    for k,v in value.items()}
        # Keep heterogeneous/non-profitable lists literal; no hidden codec in
        # a cell and no change to existing list paging semantics.
        return value
    return value


def registered_source_windows(reader):
    """Navigation from existing public anchors, intersected with read authority.

    An anchor is NOT a read grant or a behavior proof. No solver name, suggested
    configuration, historical output or task-specific line number lives here.
    """
    anchors = []
    def collect(value):
        if not isinstance(value, dict):
            return
        for key, child in value.items():
            if key == 'registered_source_anchors' and isinstance(child, dict):
                anchors.extend(child.values())
            elif isinstance(child, dict):
                collect(child)
    collect(reader.context)
    windows, seen = [], set()
    for anchor in anchors:
        if not isinstance(anchor, dict) or not {'path','sha256','line','symbol'}.issubset(anchor):
            raise ValueError('malformed registered source anchor')
        if type(anchor['line']) is not int or anchor['line'] < 1 or not isinstance(anchor['symbol'], str) or not anchor['symbol']:
            raise ValueError('invalid registered source line/symbol')
        matches = [path for path, item in reader.files.items() if item['sha256'] == anchor['sha256'] and
            (item.get('repository_relative') == anchor['path'] or
             path.endswith('/'+anchor['path']) or path == anchor['path'])]
        if not matches:
            continue  # Profile provenance never broadens the authorized catalog.
        path = sorted(matches)[0]
        payload = reader._file_payload(path)
        if hashlib.sha256(payload).hexdigest() != anchor['sha256']:
            raise ValueError('registered source snapshot changed')
        lines = payload.decode('utf-8').splitlines()
        line = anchor['line']
        if line > len(lines) or anchor['symbol'] not in lines[line-1]:
            raise ValueError('registered source anchor differs from approved bytes')
        if (path,line) in seen:
            continue
        seen.add((path,line))
        windows.append({'kind':'file', 'path':path, 'start':line, 'count':60})
    return windows


def initial_briefing(reader, max_bytes=128*1024):
    """Preload *existing* task data and sources, never a candidate solution.

    Avoid many model round trips merely to read mandatory small documents. The
    same byte ledger accounts for bootstrap and subsequent tool output. Omitted
    fields/files remain discoverable through bounded reads, with no raw fallback.
    """
    context = copy.deepcopy(reader.context)
    inventory_projection = project_execution_inventories(context, context.get('source_view', {}).get('files', {}))
    construction = context.get('task_type') == 'initial_scene_construction'
    contract_first = construction and bool(context.get('mapping_contract'))
    production = context.get('task_type') == 'initial_production_recipe'
    text_authoring = context.get('task_type') == 'repository_independent_text_authoring'
    investigation = context.get('task_type') in ('repository_interface_investigation', 'repository_interface_probe', 'native_target_composition')
    text_compilation = (text_authoring and context.get('response_schema_version') == 'intent-compilation-v2'
                        and isinstance(context.get('canonical_intent'), dict))
    initial = construction or production
    # One finite delivery ceiling for all tasks. The working allowance is chosen
    # below from actual context size, not a solver/task-name exception.
    max_bytes = min(max_bytes, 96*1024)
    deferred = [row['json_pointer'] for row in inventory_projection]
    deferred_payloads=[]
    correction=context.get('protocol_correction')
    if isinstance(correction,dict) and isinstance(correction.get('invalid_response'),(dict,list)):
        value=correction['invalid_response']; payload=dump(value).encode()
        if len(payload)>16*1024:
            pointer='/protocol_correction/invalid_response'
            correction.pop('invalid_response')
            deferred.append(pointer)
            deferred_payloads.append(dict(path=pointer,bytes=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),delivery_status='not_delivered',
                keys=sorted(value) if isinstance(value,dict) else None,
                instruction='Prior failed proposal, not an accepted answer. Read relevant subtrees through bounded context reads before repairing them. The full original remains available; no fields were discarded.'))
    if text_authoring:
        # A reread must start with the original task, not two complete long
        # answers replayed in every input. Keep the exact interpretations in
        # the bounded reader; expose explicit pointers instead of deleting
        # information or changing the scientific requirements.
        for key in ('prior_extraction', 'independent_interpretation'):
            if key in context:
                context.pop(key)
                deferred.append('/'+key)
    if text_compilation and isinstance(context['canonical_intent'].get('facts'), list):
        context['canonical_intent']['facts'] = columnar_records(context['canonical_intent']['facts'])
        deferred.append('/canonical_intent/facts')
    for key in ('source_inventory', 'model_delivery', 'procedures'):
        if key in context:
            value = context.pop(key)
            if value and '/'+key not in deferred:
                deferred.append('/'+key)
    if investigation and 'source_view' in context:
        context.pop('source_view')
        deferred.append('/source_view')
    if investigation and len(dump(context.get('candidate_knowledge',{})).encode())>8192:
        knowledge=context.pop('candidate_knowledge')
        deferred.append('/candidate_knowledge')
        context['candidate_knowledge_notice']={k:knowledge[k] for k in ('status','source_result_sha256') if k in knowledge}
        context['candidate_knowledge_notice']['access']='Retained unverified clues are available by bounded context reads of /candidate_knowledge/proposal/facts and /candidate_knowledge/proposal/gaps. Not a required full reread or verified mapping.'
    if context.get('skill'):
        context['skill'] = {k:v for k,v in context['skill'].items()
                            if k in ('name','version','bundle_digest','initial_programs','loaded_resource_paths')}
        if construction and 'loaded_resource_paths' in context['skill']:
            context['skill'].pop('loaded_resource_paths')
            deferred.append('/skill/loaded_resource_paths')
    policy = context.get('construction_policy')
    if construction:
        # The prompt already contains the complete approved file catalog. Keep
        # one copy of its paths/hashes, not a second source manifest in every
        # subsequent model input. Nothing is removed from reader.context.
        if 'source_view' in context:
            context.pop('source_view')
            deferred.append('/source_view')
        if policy and isinstance(policy.get('plan'), dict):
            for key in ('execution_budget','production_binding','execution_environment','repair_policy'):
                if key in policy['plan']:
                    policy['plan'].pop(key)
                    deferred.append('/construction_policy/plan/'+key)
    view = context.get('construction_view')
    if view:
        for key in (('metrics','references','parameter_provenance','sources') if contract_first else
                    ('metrics','references','parameter_provenance')):
            if key in view and (not construction or view[key]):
                view.pop(key)
                deferred.append('/construction_view/'+key)
        if construction and isinstance(view.get('checks'), list):
            if not contract_first:
                keys = ('check_id', 'predicate_id', 'predicate_version', 'subjects', 'stage', 'phase_ref',
                        'parameters', 'mandatory', 'dependencies', 'evidence_requirements')
                view['checks'] = [{k:c[k] for k in keys if k in c} for c in view['checks']]
            deferred.append('/construction_view/checks')
    factored = []
    # Delivery encoding depends on structure, not the workflow stage. Repairs
    # need the same exact checks/permissions as construction, often plus errors.
    context = factor_context_records(context, factored)
    if construction:
        # Small or highly heterogeneous check tables retain the old lossless
        # columnar format when factoring would actually enlarge delivery.
        checks = context.get('construction_view',{}).get('checks')
        if contract_first and isinstance(checks,list):
            context['construction_view']['checks'] = columnar_records(checks)
    briefing = {'context':context, 'deferred_context_pointers':deferred, 'files':[]}
    if factored:
        briefing['lossless_record_tables'] = factored
    if deferred_payloads:briefing['deferred_payloads']=deferred_payloads
    if text_authoring:
        briefing['delivery_profile'] = 'text-authoring-progressive-v1'
        briefing['notice'] = ('The original text, contract and issues are delivered first. Prior readings '
            'remain available at the listed pointers; read only relevant requirement/coverage entries '
            'with bounded context reads. No prior reading is approval or ground truth.')
        if text_compilation:
            briefing['delivery_profile'] = 'text-compilation-contract-first-v2'
            briefing['notice'] = ('The complete canonical facts are losslessly columnar encoded. '
                'Decode columns/rows/indices; the original facts remain at /canonical_intent/facts. '
                'The full registered compiler grammar and predicate cards are supplied together. '
                'Do not reread already delivered rules; use bounded reads only for a specific missing section. '
                'No expected answer, review labels or acceptance is supplied.')
    required_bytes = len(dump(briefing).encode())
    if required_bytes > max_bytes:
        raise DeliveryPreflightError({'status':'BLOCKED', 'model_started':False,
            'reason':'required_context_exceeds_bootstrap_cap', 'required_bytes':required_bytes,
            'limit_bytes':max_bytes, 'context_keys':list(context),
            'next_action':'Revise lossless delivery or explicitly partition the task; never omit required fields.'})
    max_bytes = min(max_bytes, max(48*1024, required_bytes+32*1024))
    paths = []
    if reader.context.get('skill_mode') == 'on':
        paths += (['/skill/SKILL.md'] if initial else
                  ['/skill/'+name for name in reader.context['skill']['loaded_resource_paths']])
        # Initial programs refer to three short generic mechanism cards. Supply
        # them once too, instead of requiring a model replay to open each card.
        if not initial:
            paths += [p for p in reader.files if p.startswith('/skill/references/procedures/') and p not in paths]
    sources = [p for p in reader.files if p.startswith('/inputs/')]
    docs = [p for p in reader.files if not p.startswith(('/inputs/','/skill/'))]
    source_windows = registered_source_windows(reader)
    entrypoint = source_windows[0]['path'] if source_windows else sources[0] if sources else None
    if construction:
        # Public APIs/task documents first; one source excerpt as an entry
        # point. Extra code and Skill cards are available on demand, not replayed
        # in every reasoning turn before they are needed.
        paths += [p for p in docs if Path(p).suffix.lower() not in ('.py', '.cpp', '.h', '.hpp')]
        paths += list(dict.fromkeys(row['path'] for row in source_windows)) if source_windows else sources[:1]
        briefing['delivery_profile'] = ('initial-construction-contract-first-v4' if contract_first else
                                       'initial-construction-progressive-v2')
        # Different registered construction adapters have different contracts.
        # Navigation must describe the actual context, not send every adapter
        # to keys belonging only to the original file-authoring workflow.
        inputs = {}
        candidates = {
            'return_fields':('/proposal_contract','/response_schema'),
            'generated_files_and_limits':('/construction_policy',),
            'frozen_roles_assets_phases_checks':('/construction_view',),
            'versioned_operations':('/capability_contract',),
            'owner_command_arguments':('/construction_policy/plan/stages',),
            'mapping_and_capability_layout':('/mapping_contract',),
            'registered_parameters':('/registered_parameters',),
            'interpreted_intent':('/normalized_plan',),
        }
        for label, pointers in candidates.items():
            for pointer in pointers:
                try:
                    reader._context_value(pointer)
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
                inputs[label] = pointer
                break
        inputs.update(source_navigation='Use kind=symbols with an approved Python source snapshot (even when its file_id has no extension) and zero-based start; '
            'then kind=file with the returned one-based source window. No import or execution.',
            boundary='Follow the actual return contract; no accepted candidate or runtime PASS is supplied.')
        briefing['authoring_inputs'] = inputs
        briefing['source_entrypoint'] = {'path':entrypoint,
            'status':'not_delivered' if entrypoint else 'no_approved_source', 'delivered_ranges':[]}
        briefing['notice'] = ('Read the delivered requirements/parameters and public proposal API first. '
            'The complete check definitions and all catalogued sources remain available unchanged. '
            'Read deferred sections only for a specific unresolved question, not as a checklist. '
            'A runtime dependency is not automatically a readable file; use the approved catalog. '
            'Source original_path/repository_relative aliases resolve only to approved read-only snapshots. '
            'A shorter briefing is NOT a complete runtime or physics proof.')
    elif investigation:
        paths += docs
        briefing['delivery_profile'] = 'repository-investigation-progressive-v1'
        briefing['notice'] = ('No source excerpt or target adapter is preselected. Page the approved catalog, '
            'search literal symbols, then read relevant source windows and their callers/consumers. '
            'The checkout may contain external modifications. Source citations are not execution validation. '
            'Empty search results mean unresolved within this scope, not unsupported physics.')
    else:
        paths += sources+docs
        if production:
            briefing['delivery_profile'] = 'initial-production-progressive-v1'
            briefing['notice'] = ('Read the original task, geometry specification and production API first. '
                'Only the Skill entry point is preloaded. All approved Skill references and diagnostic '
                'cards remain in the catalog for bounded reads when relevant; no task requirement is relaxed.')
    if construction:
        briefing['file_delivery'] = [{'path':p,'status':'not_delivered'} for p in paths]
    requests = []
    for path in paths:
        windows = [row for row in source_windows if row['path'] == path]
        requests.extend(windows or [{'kind':'file','path':path,'start':1,'count':300}])
    # Re-deliver bounded previously read evidence from current immutable source
    # snapshots. Model prose/history is never itself a source-read receipt.
    replay=reader.context.get('retained_source_windows',[])
    if not isinstance(replay,list) or len(replay)>16:
        raise ValueError('bounded retained source windows required')
    for row in replay:
        if (not isinstance(row,dict) or set(row)!={'path','sha256','start','count'} or
                type(row['start']) is not int or row['start']<1 or type(row['count']) is not int or not 1<=row['count']<=64):
            raise ValueError('invalid retained source window')
        path=reader.aliases.get(row['path'],row['path']);entry=reader.files.get(path)
        if not entry or entry['sha256']!=row['sha256'] or not path.startswith('/inputs/'):
            raise ValueError('retained source window is stale or outside approved snapshots')
        requests.append(dict(kind='file',path=path,start=row['start'],count=row['count']))
    if replay:
        briefing['retained_source_notice']='These are actual hash-rechecked source excerpts previously read in this campaign, not prewritten task answers. Only snippets present in files below count as delivered; omitted windows must still be read before citation.'
    for request in requests:
        path = request['path']
        item = reader.read_one(request)
        def with_item(item):
            candidate = dict(briefing, files=briefing['files']+[item])
            if construction:
                covered = set()
                for row in candidate['files']:
                    if row.get('path') == path:
                        for lo, hi in row.get('delivered_ranges', []):
                            covered.update(range(lo, hi+1))
                status = ('unavailable' if item.get('error') else 'complete'
                          if len(covered) == item['total_lines'] else 'partial')
                candidate['file_delivery'] = [dict(row,status=status) if row['path']==path else row
                                              for row in briefing['file_delivery']]
                if path == entrypoint:
                    candidate['source_entrypoint'] = {'path':path,'status':status,
                        'delivered_ranges':item.get('delivered_ranges',[]),'next_line':item.get('next_line')}
            return candidate
        candidate = with_item(item)
        if construction and path == entrypoint and len(dump(candidate).encode()) > max_bytes and not item.get('error'):
            # Use the remaining bytes for a declared partial source window
            # instead of silently losing the entire entrypoint. Trial reads do
            # NOT mark the withheld lines as delivered.
            low, high, best = 1, min(request['count'], item['total_lines']-request['start']+1), None
            while low <= high:
                count = (low+high)//2
                page = reader.read_one(dict(request, count=count))
                attempt = with_item(page)
                if len(dump(attempt).encode()) <= max_bytes:
                    best = attempt; low = count+1
                else:
                    high = count-1
            if best is not None: candidate = best
        if len(dump(candidate).encode()) <= max_bytes:
            briefing = candidate
    result = dump(briefing)
    size = len(result.encode())
    if size > max_bytes:
        raise ReadBudgetExceeded('initial evidence briefing exceeds bootstrap cap')
    if reader.bytes+size > reader.total:
        raise ReadBudgetExceeded('initial evidence briefing exceeds shared delivery cap')
    reader.bytes += size
    reader.mark_delivered(briefing['files'])
    reader.mark_context_bootstrap(briefing['context'])
    return result


class LiveBudget:
    def __init__(self, allowance, enforce=True):
        if type(allowance) is not int or allowance < (1 if enforce else 0):
            raise ValueError('positive token allowance required')
        self.enforce = enforce
        self.allowance = allowance
        self.stop_at = max(1, allowance-max(1, min(16384, allowance//5))) if enforce else None
        self.input = self.output = self.cached = self.reasoning = self.last_input = self.updates = 0
        self.last_output = self.settled_rounds = self.delivered_bytes = self.anchor_bytes = 0
        self.initial_input_bound = 0
        self.pending = []
        self.partial_last_updates = 0

    def usage_quality(self):
        return dict(cumulative_counters_validated=self.updates > 0,
            last_breakdown_complete=self.partial_last_updates == 0,
            unchanged_total_partial_last_notifications=self.partial_last_updates,
            scope='Observed cumulative input+output, not a provider billing reconciliation. '
                'A total-only last notification with unchanged cumulative counters is retained '
                'as incomplete detail, not charged again or treated as a settled response.')

    @property
    def response_reserve(self):
        return min(8192, max(1, self.allowance//10))

    def start(self, prompt_bytes):
        if type(prompt_bytes) is not int or prompt_bytes <= 0 or self.pending or self.updates:
            raise ValueError('fresh positive prompt byte estimate required')
        self.initial_input_bound = prompt_bytes
        self.pending = [0]

    def forecast(self, next_bytes=0):
        """Conservative reservation, never a fabricated usage charge.

        Usage can follow tool-result release. Keep every released request
        outstanding until a distinct cumulative notification settles one.
        Multiple tools in one response/coalesced notifications may overreserve;
        absent response IDs, never assume they safely cancelled each other.
        Byte bounds and output reserves are estimates, not a service hard cap.
        """
        if type(next_bytes) is not int or next_bytes < 0:
            raise ValueError('nonnegative tool byte estimate required')
        anchors = self.pending+[self.delivered_bytes+next_bytes]
        base = self.last_input if self.settled_rounds else self.initial_input_bound
        growth = max(self.last_output, self.response_reserve)
        costs = [base+max(0, n-self.anchor_bytes)+
                 (i+(1 if self.settled_rounds else 0))*growth+self.response_reserve
                 for i,n in enumerate(anchors)]
        return dict(settled_tokens=self.input+self.output, unsettled_requests=len(self.pending),
            unsettled_reserve_tokens=sum(costs[:-1]), next_request_reserve_tokens=costs[-1],
            projected_tokens=self.input+self.output+sum(costs),
            basis='conservative input replay and output reservations; not observed usage or upstream hard cap')

    def released(self, byte_count):
        if type(byte_count) is not int or byte_count < 0:
            raise ValueError('nonnegative released bytes required')
        self.delivered_bytes += byte_count
        self.pending.append(self.delivered_bytes)

    def update(self, usage):
        total, last = usage['total'], usage['last']
        partial_last = False
        for name, row in (('total',total), ('last',last)):
            for key in ('inputTokens', 'cachedInputTokens', 'outputTokens', 'totalTokens', 'reasoningOutputTokens'):
                if type(row.get(key)) is not int or row[key] < 0:
                    raise ValueError('invalid live token counters')
            if (row['totalTokens'] != row['inputTokens']+row['outputTokens'] or
                    row['cachedInputTokens'] > row['inputTokens'] or row['reasoningOutputTokens'] > row['outputTokens']):
                # Some app-server notifications carry a total-only `last`
                # snapshot while the fully decomposed cumulative total stays
                # unchanged. It is NOT evidence of another billable response.
                # Admit only this bounded case after a validated notification;
                # never normalize corrupt totals or guess missing increments.
                partial_last = (name == 'last' and self.updates > 0 and last['totalTokens'] > 0 and
                    all(last[k] == 0 for k in ('inputTokens','outputTokens','cachedInputTokens','reasoningOutputTokens')) and
                    last.get('cacheWriteInputTokens',0) == 0 and
                    (total['inputTokens'],total['outputTokens'],total['cachedInputTokens'],total['reasoningOutputTokens']) ==
                    (self.input,self.output,self.cached,self.reasoning))
                if not partial_last:
                    raise ValueError('inconsistent live token counters')
        if total['inputTokens'] < self.input or total['outputTokens'] < self.output:
            raise ValueError('live cumulative usage decreased')
        advanced = total['inputTokens']+total['outputTokens'] > self.input+self.output
        if advanced:
            # An identical notification is not another completed request.
            # Settling just one on coalesced updates errs toward reservation.
            self.anchor_bytes = self.pending.pop(0) if self.pending else self.anchor_bytes
            self.settled_rounds += 1
            self.last_input, self.last_output = last['inputTokens'], last['outputTokens']
        self.input, self.output, self.cached = total['inputTokens'], total['outputTokens'], total['cachedInputTokens']
        self.reasoning = total['reasoningOutputTokens']
        self.partial_last_updates += int(partial_last)
        self.updates += 1

    def reason(self, next_bytes=0, before_tool=False):
        if not self.enforce:
            return None
        used = self.input+self.output
        if used >= self.stop_at:
            return 'live_token_stop_line'
        if before_tool and self.forecast(next_bytes)['projected_tokens'] >= self.allowance:
            return 'insufficient_reserve_for_next_model_response'
        return None


def response_time_reserve(call_window):
    if type(call_window) not in (int,float) or not math.isfinite(call_window) or call_window<=0:
        raise ValueError('positive finite model call window required')
    return min(90,call_window*.15)


def evidence_close_reason(budget, reader, next_bytes=0, seconds_remaining=None, seconds_reserve=90):
    """Leave a model response for an honest partial handoff, not a fake PASS.

    This is an early advisory phase transition, not an extra budget grant.
    Hard live admission/cancellation still applies to the small closing reply.
    The same rule applies to investigation, construction and repair.
    """
    if reader.calls >= reader.max_calls-1:
        return 'read_call_reserve'
    if reader.bytes >= reader.total-reader.per_call:
        return 'read_byte_reserve'
    if seconds_remaining is not None and seconds_remaining <= seconds_reserve:
        return 'wall_clock_response_reserve'
    if budget.enforce:
        forecast=budget.forecast(next_bytes)
        # The current tool release already reserves one future response; keep
        # another response-sized margin before accepting more evidence.
        if forecast['projected_tokens']+forecast['next_request_reserve_tokens'] >= budget.allowance:
            return 'token_response_reserve'
    return None


def evidence_close_message(reason):
    return dump([dict(control='EVIDENCE_COLLECTION_CLOSED',reason=reason,
        requested_evidence_delivered=False,
        instruction='Do not request more tools. Return the declared task response now using ONLY evidence already '
            'delivered, with explicit unresolved items where information is missing. Do not invent references, '
            'claim a probe was run, loosen task requirements, or assert acceptance. This is a partial handoff, '
            'not proof of task completion. The current tool request has NOT been delivered.')])


def server_command(config):
    overrides = {'model': config['model'], 'model_reasoning_effort': config['reasoning_effort'],
        'approval_policy': 'never', 'sandbox_mode': 'read-only', 'web_search': 'disabled',
        'tool_output_token_limit': 7000,
        'features.code_mode_host': True, 'features.shell_tool': False,
        'features.unified_exec': False, 'features.view_image': False,
        'features.multi_agent': False, 'features.apps': False, 'features.plugins': False,
        'features.hooks': False, 'features.browser_use': False, 'features.image_generation': False,
        'features.unbounded_connection_retries': False, 'features.shell_snapshot': False}
    command = [config['cli']]
    for key, value in overrides.items():
        command += ['-c', key+'='+json.dumps(value)]
    return command+['app-server', '--listen', 'stdio://']


def proposal_serialization_instructions():
    """One transport envelope, then the task's own object, without invented keys."""
    return '''Return only {"proposal_json":"JSON of the task response object"}.
Serialize the exact task response object into proposal_json exactly ONCE. After
decoding the outer envelope its value must parse as that object, not another
string. Use only fields required by the task's response_json_schema or contract.
Do not add type, response, proposal or investigation wrappers unless that task
explicitly requires them. Construction/repair contracts may require type;
intent extraction, compilation and other data contracts need not require it.
JSON object key order is irrelevant. Never guess a protocol from an earlier task.
'''


def run_monitored(config, context, env, work, output, schema):
    output = Path(output)
    token_mode = config.get('token_mode','enforce')
    if token_mode not in ('enforce','observe_only'):
        raise ValueError('unknown token accounting mode')
    budget = LiveBudget(int(os.environ['CBA_TOKEN_ALLOWANCE']), enforce=token_mode=='enforce')
    context_digest = os.environ['CBA_CONTEXT_DIGEST']
    try:
        reader = BoundedReader(context, config)
        briefing = initial_briefing(reader)
    except (ReadBudgetExceeded, ValueError, OSError) as exc:
        report = dict(getattr(exc, 'report', {'status':'BLOCKED',
            'reason':'invalid_or_unavailable_delivery', 'detail':str(exc)}),
            schema_version='model-delivery-preflight-v1', context_digest=context_digest, model_started=False)
        write(output/'delivery_preflight.json', report)
        write(output/'provider_stop.json', {'context_digest':context_digest,
            'kind':'protocol', 'reason':'delivery_preflight: '+report['reason']})
        write(os.environ['CBA_USAGE_PATH'], {'input_tokens':0, 'output_tokens':0,
            'source':'delivery preflight failed before app-server/model start', 'context_digest':context_digest})
        write(output/'codex_usage_audit.json', {'model_started':False, 'complete':True,
            'context_digest':context_digest, 'input_tokens':0, 'output_tokens':0,
            'error':report['reason'], 'service_hard_cap':False})
        raise
    # Finish ourselves before the outer owner deadline, allowing a usage receipt.
    call_window=max(1, float(os.environ.get('CBA_CALL_SECONDS', 900))-20)
    deadline = time.monotonic()+call_window
    evidence_time_reserve=response_time_reserve(call_window)
    prompt = '''You are the independent proposal agent for ClothBenchAgent. Use only read_evidence
to inspect owner-approved context and source. Read the declared task response contract
and task-specific requirements, policy and feedback. Use /proposal_contract only when
it exists in the catalog. Read /skill/SKILL.md if skill_mode is on. Catalog paths
are exact. Batch concise reads. Numeric array summaries are not acceptance evidence;
the owner keeps full arrays and evaluates the unchanged checks. Source evidence uses
original repository-relative paths and original SHA256, not delivery paths.
Author the requested response yourself.
No accepted examples, historical outputs, shell, network, file edits, model calls or
subagents. Do not run a solver, modify checks, assert PASS, or write output files.
The owner alone generates assets and runs simulations. For an asset recipe request,
return the recipe contract; for construction, author files/mapping/capabilities; for
repair follow allowed operations. Explain genuine unsupported gaps, do not fabricate.
Live usage cancellation and bounded read tools are active. Batch related reads to avoid
replaying context. If enough evidence is available, return the final proposal promptly.
The owner may close evidence collection while reserving a final response. On
EVIDENCE_COLLECTION_CLOSED, make no more tool calls; return source-backed findings
and explicit unresolved gaps in the declared response contract. Never invent completion.
'''
    prompt += proposal_serialization_instructions()
    if not budget.enforce:
        prompt = prompt.replace('Live usage cancellation and bounded read tools are active.',
            'Token usage is recorded only, with no token-based stopping. Bounded read tools remain active.')
    prompt += '\nTask: '+str(context.get('task_type'))+'; Skill: '+str(context.get('skill_mode'))
    prompt += '\nCatalog (paged; kind=catalog for further entries): '+dump(reader.catalog(count=24))
    prompt += ('\nThe following is your already-delivered initial evidence. Read it directly; '
        'do NOT call tools to reread the same fields/files. It contains task inputs and '
        'approved source, not an accepted candidate. Consult deferred parts only when '
        'needed for this task. Initial construction is not a repair; do not scan every '
        'diagnostic procedure before a problem exists. Source excerpts have exact '
        'line numbers and hashes; next_line indicates where an excerpt ends.\n'+briefing)
    admission_floor = max(16384, len(prompt.encode('utf-8'))+12288)
    write(output/'delivery_preflight.json', {'schema_version':'model-delivery-preflight-v1',
        'status':'READY' if not budget.enforce or budget.allowance >= admission_floor else 'BLOCKED',
        'reason':None if not budget.enforce or budget.allowance >= admission_floor else 'initial_response_reserve_unavailable',
        'model_started':False, 'context_digest':context_digest, 'bootstrap_bytes':len(briefing.encode()),
        'prompt_bytes':len(prompt.encode()), 'admission_floor_tokens':admission_floor,
        'remaining_tool_bytes':reader.total-reader.bytes, 'token_allowance':budget.allowance,
        'complete_context_subtrees':sorted(reader.bootstrap_context),
        'notice':'Delivery readiness only, not task success. Byte-based admission is conservative, not actual token usage. '
                 'Future tool round trips and unknown in-flight usage are still charged by the existing live ledger.'})
    invocation = {'schema_version': 'codex-monitored-invocation-v1', 'model': config['model'],
        'reasoning_effort': config['reasoning_effort'], 'cli_sha256': config['cli_sha256'],
        'cli_version': config['cli_version'], 'context_digest': context_digest,
        'skill_mode': context['skill_mode'], 'token_allowance': budget.allowance,
        'stop_line': budget.stop_at, 'prompt': prompt,
        'admission_floor_tokens': admission_floor,
        'bootstrap_bytes':len(briefing.encode()),
        'token_mode':token_mode,
        'token_enforcement': ('live usage interrupt + held bounded tools + response reserve; not exact upstream hard cap'
            if budget.enforce else 'explicit owner-authorized observation only; no token cutoff'),
        'proposal_authorship': 'autonomous_codex_app_server; no retained answer',
        'filesystem': 'isolated-v4; compact context; approved read-only sources; no shell tool',
        'authentication': 'existing account copied to ephemeral home; original never modified'}
    write(output/'codex_invocation.json', invocation)
    if budget.enforce and budget.allowance < admission_floor:
        write(output/'provider_stop.json', {'context_digest':context_digest,
            'kind':'budget','reason':'initial_response_reserve_unavailable'})
        write(os.environ['CBA_USAGE_PATH'], {'input_tokens':0, 'output_tokens':0,
            'source':'owner admission: allowance below conservative initial response reserve; no model invoked',
            'context_digest':context_digest})
        write(output/'codex_usage_audit.json', {'model_started':False, 'complete':False,
            'input_tokens':0, 'output_tokens':0, 'error':'initial response reserve unavailable',
            'admission_floor_tokens':admission_floor, 'service_hard_cap':False})
        raise RuntimeError('insufficient token allowance before model invocation')
    budget.start(len(prompt.encode('utf-8')))
    events_path = output/'codex_events.jsonl'
    thread_id = turn_id = None
    request_id = 0
    replies, final_messages = {}, []
    interrupted, interrupted_at, terminal, error = None, None, None, None
    evidence_closed = None
    model_started = False
    process = None
    with events_path.open('x') as log, (output/'codex_stderr.txt').open('xb') as err:
        process = subprocess.Popen(server_command(config), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=err, env=env, cwd=str(work), bufsize=0)
        buffer = b''

        def send(method, params, notification=False):
            nonlocal request_id
            message = {'method': method, 'params': params}
            if not notification:
                request_id += 1
                message['id'] = request_id
            process.stdin.write((dump(message)+'\n').encode())
            process.stdin.flush()
            return message.get('id')

        def interrupt(reason):
            nonlocal interrupted, interrupted_at
            if interrupted is None:
                interrupted, interrupted_at = reason, time.monotonic()
                if thread_id and turn_id:
                    send('turn/interrupt', {'threadId': thread_id, 'turnId': turn_id})
                write(output/'codex_interrupt.json', {'reason': reason, 'thread_id': thread_id,
                    'turn_id': turn_id, 'observed_tokens': budget.input+budget.output,
                    'allowance': budget.allowance, 'stop_line': budget.stop_at})
                budget_reason = reason in ('live_token_stop_line','insufficient_reserve_for_next_model_response') or reason.startswith('bounded read')
                write(output/'provider_stop.json', {'context_digest':context_digest,
                    'kind':'budget' if budget_reason else 'timeout' if reason=='wall_clock_stop' else 'protocol',
                    'reason':reason})

        def checkpoint():
            write(output/'usage_checkpoint.json', {'context_digest': context_digest,
                'input_tokens': budget.input, 'output_tokens': budget.output,
                'source': 'app-server cumulative live notifications; interrupted tail may be unreported',
                'complete': False, 'updates': budget.updates})

        def receive():
            nonlocal buffer, thread_id, turn_id, terminal, evidence_closed
            while b'\n' not in buffer:
                now = time.monotonic()
                if now >= deadline:
                    interrupt('wall_clock_stop')
                if interrupted_at is not None and now-interrupted_at > 5:
                    raise TimeoutError('interrupted app-server did not finish within grace period')
                if not select.select([process.stdout], [], [], .1)[0]:
                    if process.poll() is not None:
                        raise RuntimeError('app-server exited before terminal receipt')
                    continue
                part = os.read(process.stdout.fileno(), 65536)
                if not part:
                    raise RuntimeError('app-server stream closed before terminal receipt')
                buffer += part
                if len(buffer) > 4*1024**2:
                    raise ValueError('oversized app-server protocol line')
            raw, buffer = buffer.split(b'\n', 1)
            row = json.loads(raw)
            log.write(dump(row)+'\n')
            log.flush()
            method, params = row.get('method'), row.get('params', {})
            if method == 'turn/started':
                turn_id = params['turn']['id']
            if method == 'thread/tokenUsage/updated':
                if params['threadId'] != thread_id or turn_id and params['turnId'] != turn_id:
                    raise ValueError('usage belongs to a different thread/turn')
                budget.update(params['tokenUsage'])
                checkpoint()
                reason = budget.reason()
                # A final message was already completed before this usage
                # notification. There is no next model request to stop. Keep
                # its measured receipt; outer budget still rejects real overrun.
                if reason and not final_messages:
                    interrupt(reason)
            elif method == 'item/tool/call':
                if params.get('threadId') != thread_id or params.get('turnId') != turn_id or params.get('tool') != 'read_evidence':
                    interrupt('unapproved_tool_request')
                    return row
                if interrupted:
                    return row  # Withhold response: never release another model request.
                if evidence_closed:
                    interrupt('further_read_after_evidence_closure')
                    return row
                close = evidence_close_reason(budget,reader,seconds_remaining=deadline-time.monotonic(),
                    seconds_reserve=evidence_time_reserve)
                if close:
                    value = evidence_close_message(close)
                else:
                    try:
                        value = reader.call(params['arguments'], commit=False)
                    except ReadBudgetExceeded as exc:
                        # The finite evidence allowance is not permission to
                        # invent a result. Offer one bounded partial handoff.
                        close = 'bounded_read_reserve'
                        value = evidence_close_message(close)
                    except ValueError as exc:
                        value = dump({'error': str(exc), 'instruction': 'Use the registered bounded read schema.'})
                    if close is None:
                        close=evidence_close_reason(budget,reader,len(value.encode()),deadline-time.monotonic(),
                            evidence_time_reserve)
                        if close: value=evidence_close_message(close)
                reason = budget.reason(len(value.encode()), before_tool=True)
                log.write(dump({'method':'cba/toolBudget', 'params':dict(
                    budget.forecast(len(value.encode())), call_id=params['callId'],
                    allowance=budget.allowance, released=reason is None)})+'\n')
                log.flush()
                if reason:
                    interrupt(reason)
                    return row
                if close:
                    evidence_closed=close
                    log.write(dump(dict(method='cba/evidenceCollectionClosed',params=dict(reason=close,
                        call_id=params['callId'],requested_evidence_delivered=False)))+'\n')
                    log.flush()
                response = {'id': row['id'], 'result': {'contentItems': [{'type': 'inputText', 'text': value}], 'success': True}}
                budget.released(len(value.encode()))
                process.stdin.write((dump(response)+'\n').encode())
                process.stdin.flush()
                reader.mark_delivered(value)
                # Store only tool data, never the initialize/auth exchanges.
                log.write(dump({'method': 'cba/toolResult', 'params': {'callId': params['callId'],
                    'bytes': len(value.encode()), 'text': value}})+'\n')
                log.flush()
            elif method == 'item/completed':
                item = params.get('item', {})
                if item.get('type') == 'agentMessage' and item.get('phase') in (None, 'final_answer'):
                    final_messages.append(item['text'])
                if item.get('type') in ('commandExecution', 'fileChange', 'webSearch', 'collabAgentToolCall'):
                    interrupt('unexpected_builtin_tool')
            elif method == 'turn/completed':
                terminal = params['turn']
            elif method and 'id' in row:
                # Do not grant permissions, user input, auth refresh or opaque
                # server requests. The task is unattended and read-only.
                process.stdin.write((dump({'id': row['id'], 'error': {'code': -32601,
                    'message': 'owner did not authorize this server request'}})+'\n').encode())
                process.stdin.flush()
                interrupt('unexpected_server_request:'+method)
            elif 'id' in row:
                replies[row['id']] = row
            return row

        def rpc(method, params):
            ident = send(method, params)
            while ident not in replies:
                receive()
            response = replies.pop(ident)
            if 'error' in response:
                raise RuntimeError('app-server '+method+': '+dump(response['error']))
            return response['result']

        try:
            rpc('initialize', {'clientInfo': {'name': 'clothbenchagent', 'version': '1.0'},
                'capabilities': {'experimentalApi': True}})
            send('initialized', {}, notification=True)
            result = rpc('thread/start', {'model': config['model'], 'cwd': str(work),
                'ephemeral': True, 'approvalPolicy': 'never', 'sandbox': 'read-only',
                'dynamicTools': [READ_TOOL], 'environments': [], 'allowProviderModelFallback': False})
            thread_id = result['thread']['id']
            # A fresh ephemeral thread must not contain prior accumulated cost.
            model_started = True
            result = rpc('turn/start', {'threadId': thread_id, 'effort': config['reasoning_effort'],
                'input': [{'type': 'text', 'text': prompt, 'text_elements': []}], 'outputSchema': schema})
            turn_id = result['turn']['id']
            while terminal is None:
                receive()
        except Exception as exc:
            error = '{}: {}'.format(type(exc).__name__, exc)
            if model_started:
                checkpoint()
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    complete = bool(terminal and terminal.get('status') == 'completed' and budget.updates and not interrupted and not error)
    read_receipt = reader.source_read_receipt(context_digest)
    write(output/'source_reads.json', read_receipt)
    audit = {'complete': complete, 'terminal': terminal, 'interruption_reason': interrupted,
        'evidence_collection_closed':evidence_closed,
        'error': error, 'input_tokens': budget.input, 'output_tokens': budget.output,
        'cached_input_tokens': budget.cached, 'reasoning_output_tokens': budget.reasoning,
        'uncached_input_tokens': budget.input-budget.cached, 'usage_updates': budget.updates,
        'tool_calls': reader.calls, 'tool_output_bytes': reader.bytes,
        'observed_overrun_tokens': max(0, budget.input+budget.output-budget.allowance) if budget.enforce else None,
        'token_mode':token_mode,
        'service_hard_cap': False, 'unknown_inflight_tail': model_started and not complete,
        'reservation_state': budget.forecast(),
        'usage_quality': budget.usage_quality(),
        'source': 'codex app-server thread/tokenUsage/updated; cumulative input includes cached input',
        'context_digest': context_digest, 'model_started': model_started,
        'events_sha256': hashlib.sha256(events_path.read_bytes()).hexdigest()}
    write(output/'codex_usage_audit.json', audit)
    if complete or not model_started:
        write(os.environ['CBA_USAGE_PATH'], {'input_tokens': budget.input, 'output_tokens': budget.output,
            'source': audit['source'] if complete else 'app-server setup failed before turn/start; no inference',
            'context_digest': context_digest})
    if not complete:
        raise RuntimeError('monitored Codex stopped: '+str(error or interrupted or terminal))
    if not final_messages:
        raise ValueError('completed turn has no structured final answer')
    # Strict embedded parsing remains in codex_proposal; no answer synthesis.
    (output/'codex_last_message.json').write_text(final_messages[-1])
