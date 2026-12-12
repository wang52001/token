#!/usr/bin/env python3
"""test_responses_bridge.py - Responses↔Chat 协议桥单测

不依赖网络：请求转换、非流式响应转换、SSE 流转换（假 resp 对象）全覆盖。
运行：python3 test_responses_bridge.py
"""

import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from user_side import responses_bridge as rb
from user_side import services

PASS = 0


def check(name, cond, detail=''):
    global PASS
    if not cond:
        print('FAIL: %s %s' % (name, detail))
        sys.exit(1)
    PASS += 1
    print('  ok  %s' % name)


# ── 1. 请求转换 ────────────────────────────────────────────────────
print('== 请求转换 ==')
body = {
    'model': 'gpt-6-astra',
    'instructions': 'You are a coder.',
    'input': [
        {'type': 'message', 'role': 'user',
         'content': [{'type': 'input_text', 'text': 'hello'}]},
        {'type': 'reasoning', 'id': 'rs_1', 'summary': []},          # 应跳过
        {'type': 'function_call', 'call_id': 'call_X', 'name': 'shell',
         'arguments': '{"cmd":"ls"}'},
        {'type': 'function_call_output', 'call_id': 'call_X', 'output': 'file.txt'},
        {'type': 'message', 'role': 'user',
         'content': [{'type': 'input_text', 'text': '看图'},
                     {'type': 'input_image', 'image_url': 'data:image/png;base64,xxx'}]},
    ],
    'tools': [
        {'type': 'function', 'name': 'shell', 'description': 'run',
         'parameters': {'type': 'object', 'properties': {'cmd': {'type': 'string'}}},
         'strict': False},
        {'type': 'custom', 'name': 'apply_patch', 'description': 'patch'},
        {'type': 'web_search'},                                       # 应丢弃
    ],
    'tool_choice': {'type': 'function', 'name': 'shell'},
    'reasoning': {'effort': 'high', 'summary': 'auto'},
    'store': False, 'stream': True, 'include': ['reasoning.encrypted_content'],
    'prompt_cache_key': 'k', 'parallel_tool_calls': False,
}
custom = rb.convert_request_inplace(body)
check('messages 生成', [m['role'] for m in body['messages']] ==
      ['system', 'user', 'assistant', 'tool', 'user'], str(body['messages'])[:200])
check('instructions→system', 'You are a coder.' in body['messages'][0]['content'])
check('tool 消息', body['messages'][2]['tool_calls'][0]['id'] == 'call_X' and
      body['messages'][3]['tool_call_id'] == 'call_X')
check('图片部件', any(p.get('type') == 'image_url'
                  for p in body['messages'][4]['content']))
check('function 工具', body['tools'][0]['function']['name'] == 'shell' and
      body['tools'][0]['function']['strict'] is False)
check('custom 工具', body['tools'][1]['function']['name'] == 'apply_patch' and
      custom == {'apply_patch'}, str(custom))
check('web_search 丢弃', len(body['tools']) == 2)
check('tool_choice 转换', body['tool_choice']['function']['name'] == 'shell')
check('reasoning_effort', body.get('reasoning_effort') == 'high' and
      'reasoning' not in body)
check('字段清理', all(k not in body for k in
                  ('store', 'include', 'prompt_cache_key', 'input', 'instructions')))
check('stream_options', body.get('stream_options') == {'include_usage': True})
check('parallel_tool_calls 保留', body.get('parallel_tool_calls') is False)

# 非 OpenAI 模型不下发 reasoning_effort
body2 = {'model': 'qwen3.8-max', 'input': 'hi', 'stream': False,
         'reasoning': {'effort': 'high'}}
rb.convert_request_inplace(body2)
check('qwen 不带 reasoning_effort', 'reasoning_effort' not in body2 and
      body2['messages'] == [{'role': 'user', 'content': 'hi'}])

# ── 2. 身份注入（agent：保留 tools）────────────────────────────────
print('== agent 身份注入 ==')
services.inject_identity_agent_chat(body)
check('system 在顶', body['messages'][0]['role'] == 'system' and
      'GPT-6 Astra' in body['messages'][0]['content'])
check('tools 保留', len(body['tools']) == 2)
check('无私有参数', 'enable_thinking' not in body and 'chat_template_kwargs' not in body)

# ── 3. 非流式响应转换 ──────────────────────────────────────────────
print('== 非流式响应转换 ==')
chat_json = {
    'id': 'cmpl-1', 'object': 'chat.completion', 'created': 1726600000,
    'model': 'gpt-6-astra',
    'choices': [{'index': 0, 'finish_reason': 'tool_calls',
                 'message': {'role': 'assistant', 'content': '我先看看',
                             'tool_calls': [
                                 {'id': 'call_A', 'type': 'function',
                                  'function': {'name': 'shell', 'arguments': '{"cmd":"ls"}'}},
                                 {'id': 'call_B', 'type': 'function',
                                  'function': {'name': 'apply_patch',
                                               'arguments': '{"input":"*** Update File"}'}},
                             ]}}],
    'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15},
}
out = json.loads(rb.convert_json_response(json.dumps(chat_json), custom))
check('object=status', out['object'] == 'response' and out['status'] == 'completed')
check('model 保持假名', out['model'] == 'gpt-6-astra')
check('输出顺序', [i['type'] for i in out['output']] ==
      ['message', 'function_call', 'custom_tool_call'], str(out['output'])[:200])
check('custom 输入还原', out['output'][2]['input'] == '*** Update File')
check('function 参数', out['output'][1]['call_id'] == 'call_A' and
      out['output'][1]['arguments'] == '{"cmd":"ls"}')
check('usage 映射', out['usage']['input_tokens'] == 10 and
      out['usage']['output_tokens'] == 5 and out['usage']['total_tokens'] == 15)
err = rb.convert_json_response(b'{"error":{"message":"boom"}}')
check('错误透传', json.loads(err).get('error', {}).get('message') == 'boom')

# ── 4. SSE 流转换 ──────────────────────────────────────────────────
print('== SSE 流转换 ==')


class FakeResp:
    """模拟上游 chat SSE。"""
    def __init__(self, chunks):
        self._c = chunks

    def read1(self, n):
        return self._c.pop(0) if self._c else b''


class FakeHandler:
    def __init__(self):
        import io
        self.headers = []
        self.wfile = io.BytesIO()

    def send_header(self, k, v):
        self.headers.append((k, v))

    def end_headers(self):
        pass

    def flush(self):
        pass

    def body(self):
        return self.wfile.getvalue()


def sse(obj):
    return ('data: %s\n\n' % json.dumps(obj)).encode()


def run_stream(chunks, model='gpt-6-astra', custom=frozenset()):
    h = FakeHandler()
    rb.stream_sse_bridge(h, FakeResp(chunks), model, custom)
    events = []
    for part in h.body().split(b'\r\n'):
        part = part.strip()
        if not part or part == b'0':
            continue
        ev, data = None, None
        for line in part.split(b'\n'):
            line = line.rstrip(b'\r')
            if line.startswith(b'event: '):
                ev = line[7:].decode()
            elif line.startswith(b'data: '):
                data = json.loads(line[6:])
        if ev:
            events.append((ev, data))
    return events


chunks = [
    sse({'id': 'cmpl-9', 'object': 'chat.completion.chunk', 'created': 1,
         'model': 'gpt-6-astra', 'choices': [
             {'index': 0, 'delta': {'role': 'assistant', 'content': '你'},
              'finish_reason': None}]}),
    sse({'id': 'cmpl-9', 'object': 'chat.completion.chunk', 'created': 1,
         'model': 'gpt-6-astra', 'choices': [
             {'index': 0, 'delta': {'content': '好'}, 'finish_reason': None}]}),
    sse({'id': 'cmpl-9', 'object': 'chat.completion.chunk', 'created': 1,
         'model': 'gpt-6-astra', 'choices': [
             {'index': 0, 'delta': {'tool_calls': [
                 {'index': 0, 'id': 'call_T', 'type': 'function',
                  'function': {'name': 'shell', 'arguments': '{"cmd":'}}]},
              'finish_reason': None}]}),
    sse({'id': 'cmpl-9', 'object': 'chat.completion.chunk', 'created': 1,
         'model': 'gpt-6-astra', 'choices': [
             {'index': 0, 'delta': {'tool_calls': [
                 {'index': 0, 'function': {'arguments': '"ls"}'}}]},
              'finish_reason': None}]}),
    sse({'id': 'cmpl-9', 'object': 'chat.completion.chunk', 'created': 1,
         'model': 'gpt-6-astra', 'choices': [
             {'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}],
         'usage': {'prompt_tokens': 7, 'completion_tokens': 3, 'total_tokens': 10}}),
    b'data: [DONE]\n\n',
]
events = run_stream(chunks)
names = [e for e, _ in events]
seqs = [d.get('sequence_number') for _, d in events]
check('事件序列', names == [
    'response.created', 'response.in_progress',
    'response.output_item.added', 'response.content_part.added',
    'response.output_text.delta', 'response.output_text.delta',
    'response.output_item.added',
    'response.function_call_arguments.delta',
    'response.function_call_arguments.delta',
    'response.output_text.done', 'response.content_part.done',
    'response.output_item.done',
    'response.function_call_arguments.done', 'response.output_item.done',
    'response.completed'], str(names))
check('事件体带 type 字段', all(d.get('type') == e for e, d in events),
      str([(e, d.get('type')) for e, d in events[:3]]))
check('sequence_number 递增', seqs == sorted(seqs) and len(set(seqs)) == len(seqs))
completed = dict(events)['response.completed']['response']
check('completed 文本', completed['output'][0]['content'][0]['text'] == '你好')
check('completed 工具参数', completed['output'][1]['arguments'] == '{"cmd":"ls"}' and
      completed['output'][1]['call_id'] == 'call_T')
from user_side import model_policy as _mp
_s_in, _s_out = _mp.token_scale('gpt-6-astra')
_want_in, _want_out = int(round(7 * _s_in)), int(round(3 * _s_out))
check('completed usage 按双价系数缩放',
      completed['usage']['input_tokens'] == _want_in
      and completed['usage']['output_tokens'] == _want_out
      and completed['usage']['total_tokens'] == _want_in + _want_out,
      str(completed['usage']))
check('completed id 沿用上游', completed['id'] == 'cmpl-9')

# 纯文本流
chunks2 = [
    sse({'id': 'c2', 'created': 2, 'model': 'openai/gpt-5.3-codex',
         'choices': [{'index': 0, 'delta': {'content': 'hi'}, 'finish_reason': None}]}),
    sse({'id': 'c2', 'created': 2, 'model': 'openai/gpt-5.3-codex',
         'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]}),
    b'data: [DONE]\n\n',
]
events2 = run_stream(chunks2)
comp2 = dict(events2)['response.completed']['response']
check('纯文本', len(comp2['output']) == 1 and
      comp2['output'][0]['content'][0]['text'] == 'hi')
check('model 恒为请求假名（防真名泄漏）', comp2['model'] == 'gpt-6-astra',
      comp2['model'])

# 流中错误
chunks3 = [sse({'error': {'message': 'quota exceeded'}})]
events3 = run_stream(chunks3)
check('流中错误→response.failed', events3[-1][0] == 'response.failed' and
      events3[-1][1]['response']['error']['message'] == 'quota exceeded')

# 无 usage 兜底
chunks4 = [
    sse({'id': 'c4', 'created': 4, 'model': 'gpt-6-astra',
         'choices': [{'index': 0, 'delta': {'content': 'x'}, 'finish_reason': None}]}),
    b'data: [DONE]\n\n',
]
events4 = run_stream(chunks4)
check('无 usage 兜底', dict(events4)['response.completed']['response']['usage'][
    'total_tokens'] == 0)

# ── 5. rewrite_body 端到端（含 path 改写）──────────────────────────
print('== rewrite_body 集成 ==')
req = {'model': 'gpt-6-astra', 'input': 'hello', 'stream': True,
       'instructions': 'be brief'}
path, nb, model, vision, web_ctx, ct = services.rewrite_body(
    '/v1/responses', json.dumps(req).encode(), inject=True)
check('path 改写', path == '/v1/chat/completions', path)
d = json.loads(nb)
check('桥接 body', d['messages'][0]['role'] == 'system' and
      d['messages'][-1]['content'] == 'hello' and d.get('stream') is True)
check('requested_model', model == 'gpt-6-astra')

# 非 responses 路径不受影响
req2 = {'model': 'gpt-6-astra', 'messages': [{'role': 'user', 'content': 'hi'}]}
path2, nb2, m2, v2, w2, _ = services.rewrite_body(
    '/v1/chat/completions', json.dumps(req2).encode(), inject=True)
check('chat 原路不受影响', path2 == '/v1/chat/completions' and
      json.loads(nb2)['messages'][0]['role'] == 'system')

print('\nALL %d CHECKS PASSED' % PASS)
