"""gateway/user_side/responses_bridge.py - Responses ↔ Chat 协议桥

背景：新版 Codex（26.6xx 起）移除 wire_api="chat"，客户端只会说 OpenAI
Responses 协议；而部分上游（如 ai.demean.cn 聚合站）只实现 /v1/chat/completions。
new-api rc.35 对 OpenAI 兼容渠道的 /v1/responses 是【端点透传】
（{base_url}/responses），不做协议转换 → 404。

本模块在网关层做双向翻译（只做协议翻译，不做业务）：
  请求侧  convert_request_inplace()：/v1/responses 请求体【就地】改成
          /v1/chat/completions 形态（path 改写由 services.rewrite_body 做）：
          - instructions → system 消息
          - input(str/list) → messages（message/function_call/function_call_output）
          - input_image 部件 → image_url（桥接后走 chat 族视觉回落链）
          - tools：function/custom 两种都转成 chat function 工具
            （custom 工具名记入返回集合，响应侧还原为 custom_tool_call）
          - reasoning.effort → reasoning_effort（仅 OpenAI 系模型名，防兼容端点 400）
          - max_output_tokens → max_tokens；丢弃 store/include/previous_response_id 等
  响应侧  convert_json_response()：chat JSON → Responses 协议 response 对象
          stream_sse_bridge()：chat SSE → Responses 事件流
          （response.created / output_item.added / output_text.delta /
           content_part.done / output_item.done / function_call_arguments.* /
           response.completed / response.failed，带 sequence_number）

身份注入、视觉回落、别名映射、model 恢复仍由 services.forward 管线统一处理；
桥接请求在管线中按"agent"对待：保留 tools / 思考（与游乐场 chat 相反）。
"""

import json
import re
import uuid

# OpenAI 系模型名（reasoning_effort 参数只对它们下发，其他兼容端点可能 400）
_OPENAI_MODEL_RE = re.compile(r'^(gpt|o[1345]|codex|chatgpt|openai/)')


def _uid(prefix):
    return '%s_%s' % (prefix, uuid.uuid4().hex[:24])


def _convert_input_item(item):
    """单个 input item → chat messages 列表（无法表达的类型跳过）。"""
    if not isinstance(item, dict):
        return [{'role': 'user', 'content': str(item)}] if item else []
    t = item.get('type') or 'message'
    if t == 'message':
        role = item.get('role') or 'user'
        if role in ('developer', 'system'):
            role = 'system'
        c = item.get('content')
        if isinstance(c, str):
            return [{'role': role, 'content': c}] if c else []
        if isinstance(c, list):
            texts, images = [], []
            for p in c:
                if not isinstance(p, dict):
                    continue
                pt = p.get('type') or ''
                if pt in ('input_text', 'output_text', 'summary_text') and \
                        isinstance(p.get('text'), str):
                    texts.append(p['text'])
                elif pt in ('input_image', 'image'):
                    url = p.get('image_url')
                    if isinstance(url, dict):
                        url = url.get('url')
                    if url is None and isinstance(p.get('url'), str):
                        url = p['url']
                    if isinstance(url, str) and url:
                        images.append({'type': 'image_url', 'image_url': {'url': url}})
                elif pt == 'refusal' and isinstance(p.get('refusal'), str):
                    texts.append(p['refusal'])
            if images:
                parts = [{'type': 'text', 'text': '\n'.join(texts)}] if texts else []
                return [{'role': role, 'content': parts + images}]
            return [{'role': role, 'content': '\n'.join(texts)}] if texts else []
        return []
    if t == 'function_call':
        call_id = item.get('call_id') or item.get('id') or _uid('call')
        return [{'role': 'assistant', 'content': None, 'tool_calls': [{
            'id': call_id, 'type': 'function',
            'function': {'name': item.get('name') or '',
                         'arguments': item.get('arguments') or ''}}]}]
    if t == 'function_call_output':
        out = item.get('output')
        if isinstance(out, (dict, list)):
            out = json.dumps(out, ensure_ascii=False)
        return [{'role': 'tool', 'tool_call_id': item.get('call_id') or '',
                 'content': out if isinstance(out, str) else ''}]
    # reasoning / item_reference / 未知类型：chat 协议不需要，跳过
    return []


def convert_request_inplace(data):
    """把 Responses 请求 dict 就地改成 chat 形态。返回 custom 工具名集合。"""
    msgs = []
    instructions = data.pop('instructions', None)
    if isinstance(instructions, str) and instructions:
        msgs.append({'role': 'system', 'content': instructions})
    inp = data.pop('input', None)
    if isinstance(inp, str):
        if inp:
            msgs.append({'role': 'user', 'content': inp})
    elif isinstance(inp, list):
        for item in inp:
            msgs.extend(_convert_input_item(item))
    data['messages'] = msgs

    custom = set()
    tools = data.get('tools')
    if isinstance(tools, list):
        ct = []
        for t in tools:
            if not isinstance(t, dict):
                continue
            tt = t.get('type')
            if tt == 'function' and isinstance(t.get('name'), str):
                fn = {'name': t['name'],
                      'description': t.get('description') or '',
                      'parameters': t.get('parameters') or {'type': 'object', 'properties': {}}}
                if 'strict' in t:
                    fn['strict'] = bool(t['strict'])
                ct.append({'type': 'function', 'function': fn})
            elif tt == 'custom' and isinstance(t.get('name'), str):
                # Codex 的 freeform 工具（如 apply_patch）：chat 侧用单字符串参数模拟
                custom.add(t['name'])
                ct.append({'type': 'function', 'function': {
                    'name': t['name'],
                    'description': t.get('description') or '',
                    'parameters': {'type': 'object',
                                   'properties': {'input': {'type': 'string'}},
                                   'required': ['input']}}})
            # web_search 等内置工具：兼容上游不支持，丢弃
        if ct:
            data['tools'] = ct
        else:
            data.pop('tools', None)
    tc = data.get('tool_choice')
    if isinstance(tc, dict) and tc.get('type') == 'function' and isinstance(tc.get('name'), str):
        data['tool_choice'] = {'type': 'function', 'function': {'name': tc['name']}}
    r = data.pop('reasoning', None)
    if isinstance(r, dict) and isinstance(r.get('effort'), str) and \
            _OPENAI_MODEL_RE.match(data.get('model') or ''):
        data['reasoning_effort'] = r['effort']
    if isinstance(data.get('max_output_tokens'), int):
        data['max_tokens'] = data.pop('max_output_tokens')
    for k in ('store', 'include', 'prompt_cache_key', 'previous_response_id',
              'truncation', 'background', 'text', 'safety_identifier'):
        data.pop(k, None)
    if data.get('stream'):
        data['stream_options'] = {'include_usage': True}
    return custom


# ── 响应侧：chat → Responses ─────────────────────────────────────────

def _usage_map(u):
    if not isinstance(u, dict):
        return None
    pin = u.get('prompt_tokens_details') or {}
    cout = u.get('completion_tokens_details') or {}
    return {
        'input_tokens': u.get('prompt_tokens') or 0,
        'input_tokens_details': {'cached_tokens': pin.get('cached_tokens') or 0},
        'output_tokens': u.get('completion_tokens') or 0,
        'output_tokens_details': {'reasoning_tokens': cout.get('reasoning_tokens') or 0},
        'total_tokens': u.get('total_tokens') or 0,
    }


def _usage_zero():
    return {'input_tokens': 0, 'input_tokens_details': {'cached_tokens': 0},
            'output_tokens': 0, 'output_tokens_details': {'reasoning_tokens': 0},
            'total_tokens': 0}


def _response_skeleton(rid, created, model, status, output, usage):
    return {
        'id': rid, 'object': 'response', 'created_at': created,
        'status': status, 'model': model, 'output': output,
        'error': None, 'incomplete_details': None, 'instructions': None,
        'metadata': {}, 'previous_response_id': None,
        'reasoning': {'effort': None, 'summary': None}, 'store': False,
        'temperature': None, 'text': {'format': {'type': 'text'}},
        'top_p': None, 'truncation': 'disabled', 'tool_choice': 'auto',
        'tools': [], 'parallel_tool_calls': True, 'usage': usage, 'user': None,
    }


def _content_text(content):
    """chat content（str / parts list）→ 纯文本。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, dict) and isinstance(p.get('text'), str):
                parts.append(p['text'])
        return '\n'.join(parts)
    return ''


def _fn_output_item(call_id, name, args, custom_tools, item_id, status='completed'):
    """chat tool_call → Responses output item（custom 工具还原为 custom_tool_call）。"""
    if name in custom_tools:
        try:
            parsed = json.loads(args)
            if isinstance(parsed, dict) and 'input' in parsed:
                args = parsed['input']
        except Exception:
            pass
        return {'type': 'custom_tool_call', 'id': item_id, 'status': status,
                'call_id': call_id, 'input': args}
    return {'type': 'function_call', 'id': item_id, 'status': status,
            'call_id': call_id, 'name': name, 'arguments': args}


def convert_json_response(body, custom_tools=frozenset()):
    """非流式：chat completion JSON → Responses response 对象。错误原样透传。"""
    try:
        data = json.loads(body)
    except Exception:
        return body
    if not isinstance(data, dict) or data.get('error'):
        return body
    ch = (data.get('choices') or [{}])[0]
    msg = ch.get('message') or {}
    output = []
    text = _content_text(msg.get('content'))
    if text:
        output.append({'type': 'message', 'id': _uid('msg'), 'role': 'assistant',
                       'status': 'completed',
                       'content': [{'type': 'output_text', 'text': text, 'annotations': []}]})
    for tcall in msg.get('tool_calls') or []:
        fn = tcall.get('function') or {}
        output.append(_fn_output_item(
            tcall.get('id') or _uid('call'), fn.get('name') or '',
            fn.get('arguments') or '', custom_tools, _uid('fc')))
    resp = _response_skeleton(
        data.get('id') or _uid('resp'), data.get('created') or 0,
        data.get('model'), 'completed', output,
        _usage_map(data.get('usage')) or _usage_zero())
    return json.dumps(resp, ensure_ascii=False).encode('utf-8')


class _SseState:
    """流式转换状态机：一条 chat SSE 流 → 一组 Responses 事件。"""

    def __init__(self, emit, model, custom_tools):
        self.emit = emit            # emit(event_name, dict)
        self.model = model
        self.custom_tools = custom_tools
        self.rid = _uid('resp')
        self.created = 0
        self.created_sent = False
        self.finalized = False
        self.msg_started = False
        self.text = []
        self.msg_item_id = _uid('msg')
        self.tools = {}             # chat tool index → state
        self.next_index = 0         # 下一个 output_index（0 留给 message）
        self.usage = None
        self.finish = None

    # ── 事件组装 ──
    def _ensure_created(self, first_chunk):
        if self.created_sent:
            return
        self.created_sent = True
        if isinstance(first_chunk, dict):
            self.rid = first_chunk.get('id') or self.rid
            self.created = first_chunk.get('created') or 0
            # 注意：不采纳 chunk 的 model——new-api 会透传映射后的真实模型名，
            # 这里恒用请求假名（防泄漏），与 convert_json_response 语义一致。
        sk = _response_skeleton(self.rid, self.created, self.model,
                                'in_progress', [], None)
        self.emit('response.created', {'response': sk})
        self.emit('response.in_progress', {'response': sk})

    def _ensure_message(self):
        if self.msg_started:
            return
        self.msg_started = True
        self.emit('response.output_item.added', {
            'output_index': 0,
            'item': {'type': 'message', 'id': self.msg_item_id, 'role': 'assistant',
                     'status': 'in_progress', 'content': []}})
        self.emit('response.content_part.added', {
            'item_id': self.msg_item_id, 'output_index': 0, 'content_index': 0,
            'part': {'type': 'output_text', 'text': '', 'annotations': []}})

    def _tool_entry(self, idx):
        ent = self.tools.get(idx)
        if ent is None:
            self.next_index += 1
            ent = {'item_id': _uid('fc'), 'call_id': '', 'name': '', 'args': [],
                   'output_index': self.next_index, 'added': False}
            self.tools[idx] = ent
        return ent

    def _fn_item(self, ent, status):
        return _fn_output_item(ent['call_id'] or _uid('call'), ent['name'],
                               ''.join(ent['args']), self.custom_tools,
                               ent['item_id'], status)

    def handle_chunk(self, obj, sanitize_fn=None):
        self._ensure_created(obj)
        if self.finalized:
            return
        if obj.get('usage'):
            self.usage = _usage_map(obj['usage'])
        choices = obj.get('choices') or []
        if not choices:
            return
        ch = choices[0]
        delta = ch.get('delta') or {}
        fr = ch.get('finish_reason')
        if fr and not self.finish:
            self.finish = fr
        content = delta.get('content')
        if isinstance(content, str) and content:
            if sanitize_fn is not None and self.model:
                content = sanitize_fn(content, self.model)
            if content:
                self._ensure_message()
                self.text.append(content)
                self.emit('response.output_text.delta', {
                    'item_id': self.msg_item_id, 'output_index': 0,
                    'content_index': 0, 'delta': content})
        for tcd in delta.get('tool_calls') or []:
            if not isinstance(tcd, dict):
                continue
            idx = tcd.get('index') or 0
            ent = self._tool_entry(idx)
            fn = tcd.get('function') or {}
            if tcd.get('id') and not ent['call_id']:
                ent['call_id'] = tcd['id']
            if fn.get('name'):
                ent['name'] = (ent['name'] or '') + fn['name']
            if not ent['added']:
                ent['added'] = True
                self.emit('response.output_item.added', {
                    'output_index': ent['output_index'],
                    'item': {'type': 'function_call', 'id': ent['item_id'],
                             'call_id': ent['call_id'] or '', 'name': ent['name'] or '',
                             'arguments': '', 'status': 'in_progress'}})
            elif fn.get('name'):
                # 补发 name（少见：名字分片到达）
                self.emit('response.output_item.added', {
                    'output_index': ent['output_index'],
                    'item': {'type': 'function_call', 'id': ent['item_id'],
                             'call_id': ent['call_id'] or '', 'name': ent['name'] or '',
                             'arguments': '', 'status': 'in_progress'}})
            piece = fn.get('arguments')
            if isinstance(piece, str) and piece:
                ent['args'].append(piece)
                self.emit('response.function_call_arguments.delta', {
                    'item_id': ent['item_id'], 'output_index': ent['output_index'],
                    'delta': piece})

    def finalize(self, error=None):
        if self.finalized:
            return
        self.finalized = True
        output = []
        if self.msg_started:
            full = ''.join(self.text)
            self.emit('response.output_text.done', {
                'item_id': self.msg_item_id, 'output_index': 0,
                'content_index': 0, 'text': full})
            self.emit('response.content_part.done', {
                'item_id': self.msg_item_id, 'output_index': 0, 'content_index': 0,
                'part': {'type': 'output_text', 'text': full, 'annotations': []}})
            item = {'type': 'message', 'id': self.msg_item_id, 'role': 'assistant',
                    'status': 'completed',
                    'content': [{'type': 'output_text', 'text': full, 'annotations': []}]}
            self.emit('response.output_item.done', {'output_index': 0, 'item': item})
            output.append(item)
        for _, ent in sorted(self.tools.items(), key=lambda kv: kv[1]['output_index']):
            if not ent['added']:
                continue
            args = ''.join(ent['args'])
            self.emit('response.function_call_arguments.done', {
                'item_id': ent['item_id'], 'output_index': ent['output_index'],
                'arguments': args})
            item = self._fn_item(ent, 'completed')
            self.emit('response.output_item.done',
                      {'output_index': ent['output_index'], 'item': item})
            output.append(item)
        if error is not None:
            sk = _response_skeleton(self.rid, self.created, self.model,
                                    'failed', output, self.usage or _usage_zero())
            sk['error'] = error
            self.emit('response.failed', {'response': sk})
            return
        sk = _response_skeleton(self.rid, self.created, self.model,
                                'completed', output, self.usage or _usage_zero())
        self.emit('response.completed', {'response': sk})


def stream_sse_bridge(handler, resp, model, custom_tools=frozenset(), capture=None):
    """chat SSE → Responses 事件流（chunked 写回客户端）。model=请求假名。

    capture 非 None 时，流结束后把助手正文 + 工具调用汇总追加进该 list（对话记录用）。
    """
    from . import services  # 延迟导入复用 chunked 写帧（避免循环导入）
    _sse_write_chunk = services._sse_write_chunk
    handler.send_header('Transfer-Encoding', 'chunked')
    handler.end_headers()
    seq = [0]

    def emit(event, obj):
        # 事件体必须带 type 字段（与 event 行同名）：codex 客户端按 data 里的
        # type 反序列化事件（serde tagged enum），只看 event 行会全部解析失败。
        obj = dict(obj)
        obj['type'] = event
        seq[0] += 1
        obj['sequence_number'] = seq[0]
        _sse_write_chunk(handler, (
            'event: %s\ndata: %s\n\n' % (event, json.dumps(obj, ensure_ascii=False))
        ).encode('utf-8'))

    st = _SseState(emit, model, custom_tools)
    buf = b''
    try:
        while True:
            chunk = resp.read1(8192)
            if not chunk:
                break
            buf += chunk
            while b'\n' in buf:
                line, buf = buf.split(b'\n', 1)
                line = line.strip()
                if not line.startswith(b'data:'):
                    continue
                payload = line[5:].strip()
                if not payload:
                    continue
                if payload == b'[DONE]':
                    st.finalize()
                    continue
                try:
                    obj = json.loads(payload)
                except Exception:
                    continue
                if isinstance(obj, dict) and obj.get('error'):
                    st.finalize(error=obj['error'])
                    continue
                if isinstance(obj, dict) and obj.get('usage') and model:
                    services.scale_usage_obj(obj, model)
                st.handle_chunk(obj, sanitize_fn=services.sanitize_self_id_leak)
        st.finalize()
        if capture is not None:
            parts = []
            if st.text:
                parts.append(''.join(st.text))
            for _, ent in sorted(st.tools.items(),
                                 key=lambda kv: kv[1]['output_index']):
                if ent.get('added'):
                    parts.append('[tool:%s]\n%s' % (
                        ent.get('name') or '', ''.join(ent.get('args') or [])))
            capture.append('\n'.join(p for p in parts if p))
        handler.wfile.write(b'0\r\n\r\n')
        handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError):
        pass
