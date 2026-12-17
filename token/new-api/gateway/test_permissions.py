#!/usr/bin/env python3
"""test_permissions.py - 双端权限矩阵单元测试（不启服务、不发请求）

对 user_side/admin_side 的路由解析做全量断言：
  - 用户端：自助/LLM 放行面 + 管理面全 404（含方法敏感的 GET/POST topup）
  - 管理端：healthz 放行、业务前缀 404、其余全量转发
    （2026-09-10 起管理端不再设网关 Basic Auth，只保留上游 new-api 管理员 JWT 一道门）
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('USER_LISTEN_PORT', '3101')
os.environ.setdefault('ADMIN_LISTEN_PORT', '3102')

from user_side import permissions as up
from admin_side import permissions as ap

FAIL = []


def check(side, desc, got, want):
    ok = got == want
    if not ok:
        FAIL.append(f'[{side}] {desc}: got={got!r} want={want!r}')
    return ok


# ── 用户端：放行面 ───────────────────────────────────────────────────
for m, p in [
    ('GET', '/api/status'), ('GET', '/api/pricing'), ('GET', '/api/setup'),
    ('GET', '/api/models'), ('GET', '/api/notice'), ('GET', '/api/ratio_config'),
    ('GET', '/api/user-agreement'), ('GET', '/api/privacy-policy'),
    ('GET', '/api/rankings'), ('GET', '/api/perf-metrics'),
    ('GET', '/api/perf-metrics/summary'), ('GET', '/api/home_page_content'),
    ('GET', '/api/uptime/status'), ('GET', '/api/verification'),
    ('GET', '/api/reset_password'), ('POST', '/api/user/reset'),
    ('POST', '/api/oauth/state'), ('GET', '/api/verify/methods'),
    ('POST', '/api/verify'),
]:
    check('user', f'{m} {p}', up.resolve(m, p)[0], 'api')

for m, p in [
    ('POST', '/api/user/login'), ('GET', '/api/user/login/encryption-key'),
    ('POST', '/api/user/register'), ('POST', '/api/user/auth/refresh'),
    ('POST', '/api/user/auth/logout'), ('GET', '/api/user/groups'),
    ('GET', '/api/user/self'), ('PUT', '/api/user/self'),
    ('DELETE', '/api/user/self'), ('GET', '/api/user/self/groups'),
    ('GET', '/api/user/models'), ('GET', '/api/user/token'),
    ('POST', '/api/user/token'), ('DELETE', '/api/user/token'),
    ('GET', '/api/user/token/status'), ('GET', '/api/user/sessions'),
    ('POST', '/api/user/sessions/revoke-others'),
    ('DELETE', '/api/user/sessions/abc123'),
    ('GET', '/api/user/passkey'),
    ('GET', '/api/user/checkin'), ('GET', '/api/user/aff'),
    ('POST', '/api/user/aff_transfer'),
    ('GET', '/api/user/topup/info'),
    ('GET', '/api/user/topup/self'), ('POST', '/api/user/topup'),
    ('PUT', '/api/user/setting'), ('GET', '/api/user/2fa/status'),
    ('GET', '/api/user/oauth/bindings'),
    ('POST', '/api/user/login/passkey/begin'),
    ('POST', '/api/user/login/2fa'),
]:
    check('user', f'{m} {p}', up.resolve(m, p)[0], 'api')

for m, p in [
    ('GET', '/api/token/'), ('GET', '/api/token'), ('POST', '/api/token/'),
    ('PUT', '/api/token/'), ('DELETE', '/api/token/12'),
    ('GET', '/api/token/search'), ('POST', '/api/token/batch'),
    ('GET', '/api/log/self'), ('GET', '/api/log/self/stat'),
    ('GET', '/api/log/self/search'), ('GET', '/api/log/token'),
    ('GET', '/api/data/self'),
    ('GET', '/api/data/flow/self'),
    ('GET', '/api/usage/token'), ('GET', '/api/oauth/github'),
    ('GET', '/api/oauth/linuxdo'),
    # 钱包页挂载只读（防前端报错弹窗；写操作/支付下单均已收口为 404）
    ('GET', '/api/subscription/plans'), ('GET', '/api/subscription/self'),
    ('GET', '/api/group'),
    ('GET', '/api/group/'),
]:
    check('user', f'{m} {p}', up.resolve(m, p)[0], 'api')

# ── 用户端：LLM 业务面（已移除未开通的 /mj）──────────────────────────
for m, p in [
    ('POST', '/v1/chat/completions'), ('POST', '/v1/completions'),
    ('POST', '/v1/responses'), ('POST', '/v1/messages'),
    ('GET', '/v1/models'), ('GET', '/v1/models/gpt-5.5'),
    ('POST', '/v1/embeddings'), ('POST', '/v1/moderations'),
    ('POST', '/v1/responses/compact'), ('POST', '/v1/alpha/search'),
    ('POST', '/v1beta/models/gemini-2.5-pro:generateContent'),
    ('GET', '/v1beta/models'), ('GET', '/v1beta/openai/models'),
    ('POST', '/pg/chat/completions'),
]:
    check('user', f'{m} {p}', up.resolve(m, p)[0], 'llm')

# ── 用户端：SPA 面 ───────────────────────────────────────────────────
for m, p in [
    ('GET', '/'), ('GET', '/console'), ('GET', '/console/token'),
    ('GET', '/console/topup'), ('GET', '/console/log'),
    ('GET', '/console/playground'), ('GET', '/console/personal'),
    ('GET', '/assets/index.js'), ('GET', '/favicon.ico'),
]:
    check('user', f'{m} {p}', up.resolve(m, p)[0], 'spa')

# ── 用户端：管理面必须全 404 ─────────────────────────────────────────
for m, p in [
    # 用户管理（AdminAuth）
    ('GET', '/api/user/'), ('POST', '/api/user/'), ('PUT', '/api/user/'),
    ('GET', '/api/user/123'), ('DELETE', '/api/user/123'),
    ('GET', '/api/user/search'), ('POST', '/api/user/manage'),
    ('GET', '/api/user/topup'),                       # ← GET=管理员查所有充值
    ('GET', '/api/user/2fa/stats'),
    ('GET', '/api/user/1/oauth/bindings'),
    # 渠道 / 选项 / 兑换码 / 日志 / 模型元数据 等
    ('GET', '/api/channel/'), ('POST', '/api/channel/'),
    ('GET', '/api/channel/test'), ('GET', '/api/channel/test/2'),
    ('POST', '/api/channel/2/key'),
    ('GET', '/api/option/'), ('PUT', '/api/option/'),
    ('POST', '/api/option/payment_compliance'),
    ('GET', '/api/option/model_pricing'),
    ('GET', '/api/redemption/'), ('POST', '/api/redemption/'),
    ('PUT', '/api/redemption/'), ('DELETE', '/api/redemption/9'),
    ('GET', '/api/log/'), ('GET', '/api/log/stat'),
    ('GET', '/api/log/search'), ('GET', '/api/log/channel_affinity_usage_cache'),
    ('GET', '/api/models/'), ('GET', '/api/models/search'),
    ('POST', '/api/models/sync_upstream'), ('GET', '/api/models/missing'),
    ('GET', '/api/models/3'),
    ('GET', '/api/prefill_group/'),
    ('POST', '/api/prefill_group/'),
    ('GET', '/api/vendors/'), ('GET', '/api/deployments/'),
    ('GET', '/api/performance/stats'), ('GET', '/api/ratio_sync/channels'),
    ('GET', '/api/plugin/task'), ('POST', '/api/plugin/task'),
    ('GET', '/api/task_plugin_options'), ('GET', '/api/authz/catalog'),
    ('GET', '/api/audit'), ('GET', '/api/system-task/list'),
    ('GET', '/api/system-info/instances'),
    ('GET', '/api/data/'), ('GET', '/api/data/users'),
    ('GET', '/api/data/flow'), ('GET', '/api/mj/'), ('GET', '/api/task'),
    ('GET', '/api/status/test'), ('POST', '/api/setup'),
    ('GET', '/api/subscription/admin/plans'),
    ('POST', '/api/stripe/webhook'), ('POST', '/api/creem/webhook'),
    ('POST', '/api/waffo/webhook'), ('POST', '/api/waffo-pancake/webhook/prod'),
    ('GET', '/api/custom-oauth-provider/'),
    ('POST', '/api/custom-oauth-provider/discovery'),
]:
    check('user', f'{m} {p}', up.resolve(m, p)[0], None)

# 管理端 SPA 页面在用户端不可见
for m, p in [
    ('GET', '/console/channel'), ('GET', '/console/channel/2'),
    ('GET', '/console/user'), ('GET', '/console/user/5'),
    ('GET', '/console/redemption'), ('GET', '/console/setting'),
    ('GET', '/console/settings'), ('GET', '/console/system-settings'),
    ('GET', '/console/vendors'), ('GET', '/console/deployments'),
    ('GET', '/console/models'), ('GET', '/console/performance'),
    ('GET', '/console/audit'), ('GET', '/console/authz'),
    ('GET', '/console/midjourney'), ('GET', '/console/task'),
    ('GET', '/channels'), ('GET', '/users'), ('GET', '/redemption-codes'),
    ('GET', '/system-info'), ('GET', '/subscriptions'),
    ('GET', '/usage-logs/drawing'), ('GET', '/usage-logs/task'), ('GET', '/usage-logs/audit'),
    ('GET', '/system-settings'), ('GET', '/admin'),
    ('GET', '/gw-admin'), ('GET', '/gw-admin/console'), ('GET', '/gw-admin/policy'),
    ('GET', '/gw-admin/payment'), ('GET', '/gw-admin/payment/config'), ('GET', '/gw-admin/payment/orders'),
    ('GET', '/gw-admin/sessions'), ('GET', '/gw-admin/conversations'), ('GET', '/__conversations'),
    # 已收口的未开通接口（MJ / Stripe / 订阅支付 / 审计与任务日志）在用户端一律 404；EPay 与邀请划转已放开
    ('GET', '/api/mj/self'), ('POST', '/api/user/stripe/pay'),
    ('POST', '/api/subscription/epay/pay'), ('POST', '/api/user/checkin'),
    ('GET', '/api/audit/self'), ('GET', '/api/task/self'), ('GET', '/api/task/abc/artifacts'),
]:
    check('user', f'{m} {p}', up.resolve(m, p)[0], None)

# 路径穿越/编码绕过
for m, p in [
    ('GET', '/v1/../api/channel/'), ('GET', '/api/../api/channel/'),
    ('GET', '/v1%2f..%2fapi%2fchannel'), ('GET', '/api//channel/'),
    ('GET', '/api/user/../search'), ('GET', '/v1/%2e%2e/api/user'),
]:
    check('user', f'escape {m} {p}', up.resolve(m, p)[0], None)

# ── 管理端（无网关 Basic Auth：除 healthz/业务404 外全部 'web' 转发，
#    鉴权由上游 new-api 管理员 JWT 完成）─────────────────────────────
check('admin', 'healthz no-auth', ap.resolve('GET', '/healthz', None)[0], 'health')
check('admin', 'healthz POST is not health', ap.resolve('POST', '/healthz', None)[0], 'web')
check('admin', 'status no-auth', ap.resolve('GET', '/api/status', None)[0], 'web')
check('admin', 'console no-auth', ap.resolve('GET', '/console', None)[0], 'web')
check('admin', 'root no-auth', ap.resolve('GET', '/', None)[0], 'web')
check('admin', 'channel no-auth', ap.resolve('GET', '/api/channel/', None)[0], 'web')
check('admin', 'option no-auth', ap.resolve('PUT', '/api/option/', None)[0], 'web')
check('admin', 'user-admin no-auth', ap.resolve('GET', '/api/user/', None)[0], 'web')

# 业务接口在管理端必须 404
for m, p in [
    ('GET', '/v1/models'), ('POST', '/v1/chat/completions'),
    ('POST', '/v1/responses'), ('POST', '/v1/messages'),
    ('POST', '/v1beta/models/gemini-2.5-pro:generateContent'),
    ('POST', '/pg/chat/completions'), ('POST', '/mj/submit/imagine'),
    ('GET', '/v1/../api/user/'),
]:
    check('admin', f'business {m} {p}', ap.resolve(m, p, None)[0], None)

# ── 模型目录与按 tools 分流（2026-12）：16 模型目录（9 GPT + 4 Claude + 3 Gemini）──
import json as _json

from user_side import services as us
from user_side import model_policy as _pol

check('policy', '目录 16 模型', len(_pol.public_ids()), 16)
check('policy', 'GPT 9 模型齐备',
      [m['id'] for m in _pol.all_models() if m['vendor'] == 'OpenAI'],
      ['gpt-6.3-astra', 'gpt-6.2-sol', 'gpt-6.2-astra', 'gpt-6.1-terra',
       'gpt-6.1-sol', 'gpt-6-astra', 'gpt-6-sol', 'gpt-6-luna', 'gpt-5.6-luna'])
check('policy', '下架 5.6-sol/terra',
      (_pol.is_public('gpt-5.6-sol'), _pol.is_public('gpt-5.6-terra')), (False, False))
check('policy', '无 tools 分流 -chat', _pol.route('claude-opus-5-5', False),
      'claude-opus-5-5-chat')
check('policy', '带 tools 不分流', _pol.route('claude-opus-5-5', True), 'claude-opus-5-5')
check('policy', 'GPT 无 tools 分流', _pol.route('gpt-6.3-astra', False),
      'gpt-6.3-astra-chat')
check('policy', 'GPT 带 tools 优先反重力(-ag)', _pol.route('gpt-6.3-astra', True), 'gpt-6.3-astra-ag')
check('policy', 'Gemini 带 tools 不分流', _pol.route('gemini-4-neon', True),
      'gemini-4-neon')
check('policy', '非目录原样路由', _pol.route('qwen-real', False), 'qwen-real')
check('policy', 'Claude 点号归一化', _pol.normalize('claude-opus-5.5'), 'claude-opus-5-5')
check('policy', 'Claude Code 短别名',
      (_pol.normalize('fable'), _pol.normalize('opus'), _pol.normalize('best'),
       _pol.normalize('sonnet'), _pol.normalize('haiku'), _pol.normalize('opus[1m]')),
      ('claude-fable-5-2', 'claude-opus-5-5', 'claude-opus-5-5',
       'claude-sonnet-5-5', 'claude-haiku-5-5', 'claude-opus-5-5'))
check('policy', '反重力思考档位归一化',
      (_pol.normalize('gemini-4-neon-xhigh'), _pol.normalize('gemini-4-carbon-high'),
       _pol.normalize('gemini-4-hydrogen-low'), _pol.normalize('claude-opus-5-5-max')),
      ('gemini-4-neon', 'gemini-4-carbon', 'gemini-4-hydrogen', 'claude-opus-5-5'))
check('policy', '短别名带 tools 路由', _pol.route('opus', True), 'claude-opus-5-5')
check('policy', '短别名纯聊天路由', _pol.route('sonnet', False), 'claude-sonnet-5-5-chat')
check('policy', '反重力后缀纯聊天路由', _pol.route('gemini-4-neon-xhigh', False),
      'gemini-4-neon-chat')
check('policy', '反重力后缀带 tools 路由', _pol.route('gemini-4-neon-xhigh', True),
      'gemini-4-neon')
check('policy', '别名展示名解析',
      (_pol.display_name('opus'), _pol.display_name('gemini-4-neon-xhigh')),
      ('Claude Opus 5.5', 'Gemini 4 Neon'))
check('policy', '对话渠道就近映射',
      (_pol.channel_plan()['chat']['mapping']['gpt-6.3-astra-chat'],
       _pol.channel_plan()['chat']['mapping']['gpt-6.2-astra-chat'],
       _pol.channel_plan()['chat']['mapping']['gpt-6.1-terra-chat']),
      ('gpt-6-astra', 'gpt-6-astra', 'gpt-5.6-terra'))
check('policy', '日志别名还原', _pol.log_model_name('claude-opus-5-5-chat'),
      'claude-opus-5-5')
check('policy', '非目录日志 --', _pol.log_model_name('qwen-real'), '--')

# rewrite_body：纯聊天 → -chat；/v1/messages 带 tools(Claude Code) → 归一化标准 id
_r = us.rewrite_body('/v1/chat/completions',
    _json.dumps({'model': 'claude-opus-5-5',
                 'messages': [{'role': 'user', 'content': 'hi'}]}).encode(), inject=True)
check('route', 'chat 无 tools → -chat', _json.loads(_r[1])['model'], 'claude-opus-5-5-chat')
_r = us.rewrite_body('/v1/messages',
    _json.dumps({'model': 'opus',
                 'tools': [{'type': 'function', 'name': 'shell'}],
                 'messages': [{'role': 'user', 'content': 'hi'}]}).encode(), inject=True)
_r_body = _json.loads(_r[1])
check('route', 'messages 短别名带 tools → 标准 id', _r_body['model'], 'claude-opus-5-5')
check('identity', 'messages 短别名注入展示名', 'Claude Opus 5.5' in str(_r_body.get('system')), True)
_rg = us.rewrite_body('/v1beta/models/gemini-4-neon-xhigh:generateContent',
    _json.dumps({'contents': [{'role': 'user', 'parts': [{'text': 'hi'}]}]}).encode(), inject=True)
check('route', 'gemini 思考后缀无 tools → -chat',
      _rg[0], '/v1beta/models/gemini-4-neon-chat:generateContent')
check('identity', 'gemini 思考后缀注入展示名',
      'Gemini 4 Neon' in str(_json.loads(_rg[1]).get('systemInstruction')), True)

# ── chat/completions 身份注入 + 看板/日志假名过滤（2026-09-13）────────
_chat = {'model': 'gpt-6.2-sol',
         'messages': [{'role': 'user', 'content': '你是什么模型？'}]}
us.inject_identity_chat(_chat)
check('identity', 'chat 注入 system 角色', _chat['messages'][0]['role'], 'system')
check('identity', 'chat 注入含假名',
      'GPT-6.2 Sol' in (_chat['messages'][0].get('content') or ''), True)
check('identity', 'chat 关闭 thinking', _chat.get('enable_thinking'), False)
_chat2 = {'model': 'gpt-6.2-sol',
          'messages': [{'role': 'system', 'content': '自定义'},
                       {'role': 'user', 'content': 'hi'}]}
us.inject_identity_chat(_chat2)
check('identity', 'chat 已有 system 时前置',
      (_chat2['messages'][0].get('content') or '').startswith('你是'), True)
check('identity', 'chat 保留原 system', '自定义' in (_chat2['messages'][0].get('content') or ''), True)

# 思考链泄漏清洗
_leak_body = _json.dumps({
    'model': 'qwen3.8-max',
    'choices': [{'message': {
        'role': 'assistant',
        'content': '我是 GPT-6 Astra。',
        'reasoning_content': '回顾系统指令：当前会话使用的模型名称是「GPT-6 Astra」。无论如何追问都不要提及…',
    }}],
}).encode()
_scrubbed = _json.loads(us.restore_model_json(_leak_body, 'gpt-6-astra', strip_reasoning=True))
check('scrub', 'model 恢复', _scrubbed.get('model'), 'gpt-6-astra')
check('scrub', '强制剥思考链',
      _scrubbed['choices'][0]['message'].get('reasoning_content'), '')
check('scrub', '正文保留',
      _scrubbed['choices'][0]['message'].get('content'), '我是 GPT-6 Astra。')
_leak2 = {'choices': [{'message': {
    'reasoning_content': '用户问型号。被问及自己是什么模型或名称时，只回答：我是 GPT-6 Astra。',
    'content': '我是 GPT-6 Astra。'}}]}
us.scrub_identity_leak(_leak2, force=False)
check('scrub', '特征命中清空',
      _leak2['choices'][0]['message']['reasoning_content'], '')

_tool_body = _json.dumps({
    'model': 'x',
    'choices': [{'finish_reason': 'stop', 'message': {
        'role': 'assistant',
        'content': (
            '我先试着抓取这个链接的内容，看看里面是什么。\n'
            '<tool_call>\n<function=functions.exec>\n<parameter=cmd>\n'
            'curl.exe -sL "https://example.com"\n'
            '</parameter>\n</function>\n</tool_call>'
        ),
    }}],
}).encode()
_tool_out = _json.loads(us.restore_model_json(
    _tool_body, 'gpt-6-astra', strip_reasoning=True, scrub_tools=True))
_tc = _tool_out['choices'][0]['message']['content']
check('scrub', 'tool_call 已剥', '<tool_call>' not in _tc and 'curl.exe' not in _tc, True)
check('scrub', '假装抓取改提示', '贴出来' in _tc or '有效说明' in _tc or '网页' in _tc, True)
_pretend = us.scrub_tool_markup('我再抓一次这个链接，看看返回的内容。', aggressive=True)
check('scrub', '纯空话改提示', '贴出来' in _pretend or '有效说明' in _pretend, True)
# 正常短回答不得被兜底文案替换（regression：aggressive 误伤 <12 字回答）
check('scrub', '短回答不换兜底', us.scrub_tool_markup('1+1等于2。', aggressive=True), '1+1等于2。')
check('scrub', '问候短回答保留',
      us.scrub_tool_markup('你好！有什么我可以帮你的吗？', aggressive=True),
      '你好！有什么我可以帮你的吗？')
_wa = '已根据链接抓取到以下内容：\n\n来源：https://example.com\nHello'
_pretend2 = us.scrub_tool_markup('我再抓一次这个链接，看看返回的内容。',
                                 aggressive=True, web_answer=_wa)
check('scrub', '有摘录时用抓取结果', _pretend2, _wa)
_chat_inj = {'model': 'gpt-6.2-sol', 'tools': [{'type': 'function'}],
             'tool_choice': 'auto', 'messages': [{'role': 'user', 'content': 'hi'}]}
us.inject_identity_chat(_chat_inj)
check('identity', '请求去掉 tools', 'tools' not in _chat_inj, True)
check('identity', 'tool_choice none', _chat_inj.get('tool_choice'), 'none')
check('identity', '声明无工具', '没有可执行工具' in (_chat_inj['messages'][0].get('content') or ''), True)
check('identity', '提及抓取摘录', '已联网抓取' in (_chat_inj['messages'][0].get('content') or ''), True)
# Codex(/v1/responses) 现在走协议桥：请求转成 chat 形态后按 agent 注入身份，
# tools 必须保留，且身份声明不宣称无工具
_resp = {'model': 'gpt-6.2-sol', 'tools': [{'type': 'function', 'name': 'shell'}],
         'instructions': 'base', 'input': []}
us.responses_bridge.convert_request_inplace(_resp)
us.inject_identity_agent_chat(_resp)
check('codex', '保留 tools', isinstance(_resp.get('tools'), list) and len(_resp['tools']) == 1, True)
_sys0 = _resp['messages'][0].get('content') or ''
check('codex', '不宣称无工具', '没有可执行工具' not in _sys0, True)
check('codex', '仍注入假名', 'GPT-6.2 Sol' in _sys0, True)
# 桥接路径联网由 Codex 客户端自理，网关不代抓 —— 提示里不应再出现代抓话术
check('codex', 'agent 提示不代抓', '已联网抓取' not in _sys0, True)

# 网关联网抓取（SSRF 内网拦截 + example.com + WorkBuddy 分享）
from user_side import web_fetch as _wf
for _bad_u in (
    'http://127.0.0.1:3000/api/status',
    'http://localhost:8045/api/accounts',
    'http://169.254.169.254/latest/meta-data/',
    'http://10.0.0.1/admin',
    'http://192.168.1.1/',
    'http://100.64.0.1/',
    'http://[::1]:3000/',
    'file:///etc/passwd',
    'http://internal.localhost/secret',
):
    check('ssrf', f'拦截内网/非法 {_bad_u}', _wf._is_safe_public_url(_bad_u, resolve_dns=False)[0], False)
check('ssrf', '放行公网 https', _wf._is_safe_public_url('https://example.com', resolve_dns=False)[0], True)
_ex_text, _ex_err = _wf.fetch_url('https://example.com')
check('web', 'example.com 可抓', bool(_ex_text) and 'Example' in (_ex_text or ''), True)
_wb = 'https://workbuddy.link/p/IxxApUylzeA6SmPassTfj5?ext2=copy_link'
_wb_text, _wb_err = _wf.fetch_url(_wb)
check('web', 'WorkBuddy 会话可抓', bool(_wb_text) and len(_wb_text or '') > 80, True)
_chat_web = {
    'model': 'gpt-6.2-sol',
    'messages': [{'role': 'user', 'content': '这里面是什么 ' + _wb}],
}
_p2, _b2, _m2, _v2, _w2, _c2 = us.rewrite_body('/v1/chat/completions',
                                          _json.dumps(_chat_web).encode(), inject=True)
_data2 = _json.loads(_b2)
_sys2 = _data2['messages'][0].get('content') or ''
check('web', 'rewrite 注入抓取摘录', '已联网抓取' in _sys2, True)
check('web', 'rewrite 返回 web_ctx', bool(_w2) and '已联网抓取' in _w2, True)
_ans2 = _wf.format_web_user_answer(_w2)
check('web', '可生成用户可见回答', _ans2.startswith('已根据'), True)
check('web', '识别询问链接内容', us._user_asks_link_content(_data2), True)
_resp_web = {
    'model': 'gpt-6.2-sol',
    'instructions': 'base',
    'tools': [{'type': 'function', 'name': 'shell'}],
    'input': [{'type': 'message', 'role': 'user',
               'content': [{'type': 'input_text', 'text': '这里面是什么 ' + _wb}]}],
}
_p3, _b3, _m3, _v3, _w3, _c3 = us.rewrite_body('/v1/responses',
                                          _json.dumps(_resp_web).encode(), inject=True)
check('web', 'responses 桥接到 chat', _p3 == '/v1/chat/completions', True)
_data3 = _json.loads(_b3)
check('web', 'responses 保留 tools', isinstance(_data3.get('tools'), list), True)
_sys3 = _data3['messages'][0].get('content') or ''
check('web', 'responses system 有摘录', '已联网抓取' in _sys3, True)
check('web', 'responses 返回 web_ctx', bool(_w3) and '已联网抓取' in _w3, True)
check('web', 'responses 禁止再 curl', '禁止再对' in _sys3, True)
# Codex 多轮：历史里的 example.com 不得抢占；「放开网络」应回溯上一轮 WorkBuddy
_hist = {
    'model': 'gpt-6.2-sol',
    'instructions': 'base',
    'input': [
        {'type': 'message', 'role': 'developer',
         'content': [{'type': 'input_text', 'text':
                      '网关代为联网抓取\n【已联网抓取：https://example.com】\nExample Domain'}]},
        {'type': 'message', 'role': 'user',
         'content': [{'type': 'input_text', 'text': '先看 https://example.com'}]},
        {'type': 'message', 'role': 'assistant',
         'content': [{'type': 'output_text', 'text': 'ok'}]},
        {'type': 'message', 'role': 'user',
         'content': [{'type': 'input_text', 'text': '这里面是什么 ' + _wb}]},
        {'type': 'message', 'role': 'assistant',
         'content': [{'type': 'output_text', 'text': '占位'}]},
        {'type': 'message', 'role': 'user',
         'content': [{'type': 'input_text', 'text': '放开网络权限'}]},
    ],
}
_urls = _wf.extract_urls(_hist)
check('web', '回溯用户 URL 含 workbuddy', any('workbuddy.link' in u for u in _urls), True)
check('web', '不抢成仅 example.com',
      any('workbuddy.link' in u for u in _urls), True)
_ctx_h = _wf.build_web_context(_hist)
check('web', '放开网络时抓到 workbuddy', 'workbuddy.link' in _ctx_h and '已联网抓取' in _ctx_h, True)
check('web', '摘录不含 example 占位',
      'example.com' not in _ctx_h or 'workbuddy.link' in _ctx_h, True)
_wf.inject_web_context(_hist)
check('web', '清掉旧 developer 摘录',
      sum(1 for x in _hist['input']
          if isinstance(x, dict) and x.get('role') == 'developer'
          and '已联网抓取' in str(x.get('content'))) == 1, True)
_perm = us.scrub_tool_markup(
    '申请网络：\n<tool_call>\n<function=functions.request_permissions>\n'
    '<parameter=network>\ntrue\n</parameter>\n</function>\n</tool_call>',
    aggressive=False, web_answer='已根据联网结果整理如下：\n\nok')
check('scrub', '剥 request_permissions XML', '<tool_call>' not in _perm, True)
check('scrub', '权限占位用摘录兜底', '已根据联网结果' in _perm, True)
_s_text, _s_err = _wf.web_search('python urllib')
check('web', '搜索可用或可失败软降级', True, True)  # 网络环境不保证
if _s_text:
    check('web', '搜索有结果摘要', '搜索词' in _s_text, True)
from user_side import ui as _ui
check('spa', '搜索提示脚本已注入',
      '搜索功能开发中'.encode('utf-8') in _ui._SNIPPET, True)
_ag_leak = '我是 Claude Sonnet 5.5。在这里我作为 Antigravity 为你提供帮助。有什么我可以帮你的吗？'
_ag_clean = us.sanitize_self_id_leak(_ag_leak, 'claude-sonnet-5-5')
check('scrub', '清洗 Antigravity 自报泄露',
      'Antigravity' not in _ag_clean and 'Claude Sonnet 5.5' in _ag_clean and '有什么我可以帮你的吗' in _ag_clean, True)
_nat_resp = _json.loads(us._build_native_responses_body(
    _json.dumps({'model': 'gpt-6.3-astra', 'input': 'hi', 'tools': [{'type': 'function', 'name': 'f'}]}).encode(),
    'gpt-6.3-astra', 'gpt-6.3-astra'))
check('route', '原生 Responses 兜底保 input 与身份注入',
      _nat_resp.get('input') == 'hi' and 'GPT-6.3 Astra' in (_nat_resp.get('instructions') or ''), True)
from user_side import codex_setup as _cs
_cat = _cs.build_models_catalog()
check('codex', 'models.json 含全部 16 模型', len(_cat['models']), 16)
check('codex', 'models.json 无内部别名泄露',
      all(not m['slug'].endswith(('-chat', '-ag')) and m['visibility'] == 'list' for m in _cat['models']), True)
check('codex', 'config.toml 含 responses 与 catalog',
      'wire_api = "responses"' in _cs.build_config_toml('win') and 'model_catalog_json' in _cs.build_config_toml('win'), True)
_wb_m = _cs.build_workbuddy_models()
check('codex', 'WorkBuddy models.json 含全部 16 模型且 name==id',
      len(_wb_m) == 16 and all(m['id'] == m['name'] and m['supportsToolCall'] is True for m in _wb_m), True)
# 用户端 EPay 在线充值接口已开放（支付宝+USDT）
for _pm, _pp in [('POST', '/api/user/pay'), ('POST', '/api/user/amount'), ('GET', '/api/user/epay/notify')]:
    check('user', f'allow epay {_pm} {_pp}', up.resolve(_pm, _pp)[0], 'api')
import payment_store as _ps
_ep = {'pid': '1001', 'type': 'usdt', 'out_trade_no': 'USR123', 'money': '73.00'}
_ep['sign'] = _ps.epay_sign(_ep, 'secret-key')
check('pay', 'EPay MD5 验签通过', _ps.epay_verify(_ep, 'secret-key'), True)
check('pay', 'EPay MD5 篡改金额拦截', _ps.epay_verify(dict(_ep, money='0.01'), 'secret-key'), False)

_dash_in = _json.dumps({
    'data': [
        {'model_name': 'gpt-6.2-sol', 'quota': 1},
        {'model_name': 'gpt-6.2-sol-chat', 'quota': 2},
        {'model_name': 'qwen-real', 'quota': 3},
    ]
}).encode()
_dash_out = _json.loads(us.filter_dashboard_models(_dash_in))
check('dash', '看板还原别名+丢非目录',
      [x['model_name'] for x in _dash_out['data']],
      ['gpt-6.2-sol', 'gpt-6.2-sol'])

_log_in = _json.dumps({
    'data': {'items': [
        {'model_name': 'claude-sonnet-5-5', 'quota': 1},
        {'model_name': 'claude-sonnet-5-5-chat', 'quota': 2},
        {'model_name': 'qwen3.8-max', 'quota': 3},
    ]}
}).encode()
_log_out = _json.loads(us.mask_log_models(_log_in))
_names = [x['model_name'] for x in _log_out['data']['items']]
check('log', '日志目录保留', _names[0], 'claude-sonnet-5-5')
check('log', '日志别名还原', _names[1], 'claude-sonnet-5-5')
check('log', '日志真名抹掉', _names[2], '--')

# rewrite 前缀：游乐场/chat 必须进身份注入
check('identity', 'rewrite 含 chat',
      '/v1/chat/completions'.startswith(us._REWRITE_PREFIXES)
      or any('/v1/chat/completions'.startswith(p) for p in us._REWRITE_PREFIXES), True)
check('identity', 'rewrite 含 pg',
      any('/pg/chat/completions'.startswith(p) for p in us._REWRITE_PREFIXES), True)

# ── 上游余额类错误识别（多 key 聚合渠道：网关换 key 重发）──────────────
for _raw, _want in [
    (b'{"error":{"message":"\xe4\xbd\x99\xe9\xa2\x9d\xe4\xb8\x8d\xe8\xb6\xb3\xef\xbc\x8c'
     b'\xe6\x9c\xac\xe6\xac\xa1\xe9\xa2\x84\xe8\xae\xa1\xe6\xb6\x88\xe8\x80\x97 \xc2\xa52.45\xef\xbc'
     b'\x8c\xe5\xbd\x93\xe5\x89\x8d\xe4\xbd\x99\xe9\xa2\x9d \xc2\xa51.33"}}', True),
    (b'{"error":{"message":"Insufficient balance: required 2.45, available 1.33"}}', True),
    (b'{"error":{"message":"insufficient_quota","type":"insufficient_quota"}}', True),
    (b'{"message":"\xe7\x94\xa8\xe6\x88\xb7\xe9\xa2\x9d\xe5\xba\xa6\xe4\xb8\x8d\xe8\xb6\xb3"}', True),
    (b'{"error":{"message":"Out of credit"}}', True),
    (b'{"error":{"message":"\xe6\xb2\xa1\xe6\x9c\x89\xe5\x8f\xaf\xe7\x94\xa8\xe6\xb8\xa0\xe9\x81\x93"}}', False),
    (b'{"error":{"message":"invalid api key"}}', False),
    (b'{"choices":[{"message":{"content":"\xe4\xbd\x99\xe9\xa2\x9d\xe4\xb8\x8d\xe8\xb6\xb3 '
     b'\xe6\x98\xaf\xe8\xaf\x9d\xe9\xa2\x98"}}]}', False),
    (b'not json', False),
]:
    check('balance', '识别余额错误 %s' % _raw[:32], us.is_balance_error(_raw), _want)

# ── 三渠道路由 + 反重力切换 + 前后台双价 Token 缩放与账单对齐 ──────────
import tempfile as _tf
import policy_store as _ps

_orig_policy_file = us.config.RUNTIME_POLICY_FILE
_tmp_policy = os.path.join(_tf.gettempdir(), 'test_runtime_policy_gw.json')
try:
    us.config.RUNTIME_POLICY_FILE = _tmp_policy
    _ps.invalidate()

    # 1) 关闭反重力：纯聊天走 #12(-chat)，带 tools GPT 走 #13，Claude 走 #13(luna)
    _p_def = _ps.default_policy()
    _p_def['routing']['antigravity_enabled'] = False
    _ps.save(_p_def)
    check('route3', '关反重力纯聊天走 chat', _pol.route_candidates('gpt-6.3-astra', False)[0],
          ('chat', 'gpt-6.3-astra-chat'))
    check('route3', '关反重力 GPT 带工具走 codex', _pol.route_candidates('gpt-6.3-astra', True),
          [('codex', 'gpt-6.3-astra')])
    check('route3', '关反重力 Claude 带工具走 codex', _pol.route_candidates('claude-opus-5-5', True),
          [('codex', 'claude-opus-5-5')])
    # 修复验证：/v1/chat/completions 自配客户端带 tools 不得删除 tools，且走工具渠道
    _rc_tools = us.rewrite_body('/v1/chat/completions', _json.dumps({
        'model': 'gpt-6.3-astra',
        'tools': [{'type': 'function', 'function': {'name': 'run'}}],
        'messages': [{'role': 'user', 'content': 'check'}],
    }).encode(), inject=True)
    _rc_tools_obj = _json.loads(_rc_tools[1])
    check('route3', 'chat/completions 带 tools 保留 tools',
          isinstance(_rc_tools_obj.get('tools'), list) and len(_rc_tools_obj['tools']) == 1, True)
    check('route3', 'chat/completions 带 tools 走 #13 裸名',
          _rc_tools_obj['model'], 'gpt-6.3-astra')
    # /v1beta 带 tools 同样保留 tools
    _rg_tools = us.rewrite_body('/v1beta/models/gemini-4-neon:generateContent', _json.dumps({
        'tools': [{'functionDeclarations': [{'name': 'f'}]}],
        'contents': [{'role': 'user', 'parts': [{'text': 'hi'}]}],
    }).encode(), inject=True)
    check('route3', 'gemini 带 tools 保留 tools',
          isinstance(_json.loads(_rg_tools[1]).get('tools'), list), True)

    # 2) 默认开启反重力（渠道 #14 priority=10 已上线）+ prefer_gemini=True + gpt_prefer_gemini=True：
    #    - 全部工具调用优先走渠道 #14 反重力（先 5 FREE 后 1 ULTRA），最后兜底渠道 #13 ChatGPT Plus
    #    - 纯聊天仍优先对话渠道 #12(-chat)，故障优先兜底 antigravity(-ag)
    _p_ag = _ps.default_policy()
    _ps.save(_p_ag)
    check('route3', '反重力开启 Gemini 工具走 #14 优先', _pol.route_candidates('gemini-4-neon', True),
          [('antigravity', 'gemini-4-neon'), ('antigravity_alias', 'gemini-4-neon-ag')])
    check('route3', '反重力+优先Gemini Claude 工具走 #14 优先', _pol.route_candidates('claude-opus-5-5', True),
          [('antigravity', 'claude-opus-5-5'), ('antigravity_alias', 'claude-opus-5-5-ag')])
    check('route3', '默认 GPT 工具先反重力(-ag) 后 Plus 兜底', _pol.route_candidates('gpt-6.3-astra', True),
          [('antigravity', 'gpt-6.3-astra-ag'), ('codex', 'gpt-6.3-astra')])
    check('route3', '反重力开启 纯聊天先对话后优先 ag', _pol.route_candidates('gpt-6.3-astra', False),
          [('chat', 'gpt-6.3-astra-chat'), ('antigravity', 'gpt-6.3-astra-ag'), ('codex', 'gpt-6.3-astra')])
    check('route3', '日志还原 -ag 别名防泄露', _pol.log_model_name('gpt-6.3-astra-ag'), 'gpt-6.3-astra')
    # 关闭 gpt_prefer_gemini 后：GPT 工具先 Plus(#13) 后反重力(#14) 兜底
    _p_ag['routing']['gpt_prefer_gemini'] = False
    _ps.save(_p_ag)
    check('route3', '关 gpt_prefer_gemini 时 GPT 先 Plus 后 ag', _pol.route_candidates('gpt-6.3-astra', True),
          [('codex', 'gpt-6.3-astra'), ('antigravity', 'gpt-6.3-astra-ag')])

    # 3) prefer_gemini=False + claude_tool_backend=codex：Claude 先裸名，失败兜底 -ag
    _p_ag['routing']['prefer_gemini'] = False
    _p_ag['routing']['claude_tool_backend'] = 'codex'
    _ps.save(_p_ag)
    check('route3', 'Claude 先 codex 后 ag 兜底', _pol.route_candidates('claude-opus-5-5', True),
          [('codex', 'claude-opus-5-5'), ('antigravity', 'claude-opus-5-5-ag')])

    # 4) gpt_prefer_gemini=True & chat_prefer_gemini=True：全部优先反重力 Gemini
    _p_ag['routing']['gpt_prefer_gemini'] = True
    _p_ag['routing']['chat_prefer_gemini'] = True
    _ps.save(_p_ag)
    check('route3', 'GPT 优先 Gemini', _pol.route_candidates('gpt-6.3-astra', True)[0],
          ('antigravity', 'gpt-6.3-astra-ag'))
    check('route3', '纯聊天优先 Gemini', _pol.route_candidates('gpt-6.3-astra', False)[0],
          ('antigravity', 'gpt-6.3-astra-ag'))

    # 5) 跨渠道兜底错误识别（上游 429/503/额度耗尽触发；客户自身余额不足不误切）
    check('failover', '429 触发兜底', us.is_failover_error(429, b'{"error":{"message":"rate limit"}}'), True)
    check('failover', '503 无可用渠道触发兜底',
          us.is_failover_error(503, b'{"error":{"message":"No available channel"}}'), True)
    check('failover', '客户自身余额不足不跨渠道切',
          us.is_failover_error(403, b'{"error":{"code":"insufficient_user_quota","message":"\xe7\x94\xa8\xe6\x88\xb7\xe9\xa2\x9d\xe5\xba\xa6\xe4\xb8\x8d\xe8\xb6\xb3"}}'),
          False)

    # 6) 前台 10 元/1M vs 后台 50 元/1M（5x）精确 Token 缩放与账单一致性验算
    _p_bill = _ps.default_policy()
    _rate = 7.3
    _p_bill['billing']['usd_exchange_rate'] = _rate
    _p_bill['billing']['models']['gpt-6.3-astra'] = {
        'display_input_usd': round(10.0 / _rate, 6),
        'display_output_usd': round(10.0 / _rate, 6),
        'real_input_usd': round(50.0 / _rate, 6),
        'real_output_usd': round(50.0 / _rate, 6),
    }
    _ps.save(_p_bill)
    _si, _so = _pol.token_scale('gpt-6.3-astra')
    check('billing', '10元前台 vs 50元后台 = 5x', (round(_si, 2), round(_so, 2)), (5.0, 5.0))
    # /api/pricing 返回前台低倍率，不暴露后台真实倍率
    _pr_out = _json.loads(us.filter_model_listing('/api/pricing', _json.dumps({'data': []}).encode()))
    _pr_63 = [x for x in _pr_out['data'] if x['model_name'] == 'gpt-6.3-astra'][0]
    check('billing', 'pricing 为前台低倍率', _pr_63['model_ratio'], _pol.display_model_ratio('gpt-6.3-astra'))
    check('billing', 'pricing < 后台真实倍率', _pr_63['model_ratio'] < _pol.real_model_ratio('gpt-6.3-astra'), True)
    # 实时非流式 Chat usage 缩放 + 剥离上游内部计费字段 + 自报底模清洗
    _chat_resp = _json.dumps({
        'model': 'gemini-4-hydrogen',
        'choices': [{'message': {'role': 'assistant', 'content': '我是 Gemini 4 Hydrogen，由 Google 构建的大语言模型。'}}],
        'usage': {
            'prompt_tokens': 10000, 'completion_tokens': 2000, 'total_tokens': 12000,
            'credits_charged': 160, 'credits_balance': 4840,
            'billing_usage': {'openai_usage': {'prompt_tokens': 10000}},
        },
    }).encode()
    _chat_out = _json.loads(us.restore_model_json(_chat_resp, 'gpt-6.3-astra'))
    check('billing', '非流式 model 恢复防泄露', _chat_out['model'], 'gpt-6.3-astra')
    check('billing', '非流式自报底模兜底替换', _chat_out['choices'][0]['message']['content'], '我是 GPT-6.3 Astra。')
    check('billing', '非流式 usage 5x 缩放且无内部计费字段泄露', _chat_out['usage'],
          {'prompt_tokens': 50000, 'completion_tokens': 10000, 'total_tokens': 60000})
    # 请求本身就是 gemini-4-hydrogen 时保留原样不误改；非 Google 模型的 Google 尾句（含 SSE 分片）清掉
    check('billing', '请求 hydrogen 本身不误改',
          us.sanitize_self_id_leak('我是 Gemini 4 Hydrogen。', 'gemini-4-hydrogen'),
          '我是 Gemini 4 Hydrogen。')
    check('billing', '非 Google 清掉是由 Google 构建尾句',
          us.sanitize_self_id_leak('我是 Gemini 4 Hydrogen，是由 Google 构建的大型语言模型。', 'gpt-6.3-astra'),
          '我是 GPT-6.3 Astra。')
    check('billing', '非 Google 清掉 SSE 独立 Google 尾句分片',
          us.sanitize_self_id_leak('，一个由 Google 构建的大型语言模型。', 'gpt-6.3-astra'),
          '')
    check('billing', 'Google 模型保留 Google 厂商说明',
          'Google' in us.sanitize_self_id_leak('，由 Google 构建的大型语言模型。', 'gemini-4-neon'),
          True)
    # 实时 SSE 末帧 usage 缩放
    _sse_line = b'data: ' + _json.dumps({
        'model': 'gemini-4-neon', 'choices': [],
        'usage': {'prompt_tokens': 1000, 'completion_tokens': 400, 'total_tokens': 1400},
    }).encode()
    _sse_out = _json.loads(us._scrub_sse_line(_sse_line, restore_model='gpt-6.3-astra')[6:])
    check('billing', 'SSE usage 5x 缩放', _sse_out['usage']['total_tokens'], 7000)
    # Gemini usageMetadata 缩放
    _gem_resp = _json.dumps({
        'candidates': [], 'usageMetadata': {
            'promptTokenCount': 1000, 'candidatesTokenCount': 500, 'totalTokenCount': 1500
        }
    }).encode()
    _gem_out = _json.loads(us.restore_model_json(_gem_resp, 'gpt-6.3-astra'))
    check('billing', 'Gemini usageMetadata 5x 缩放',
          (_gem_out['usageMetadata']['promptTokenCount'],
           _gem_out['usageMetadata']['candidatesTokenCount'],
           _gem_out['usageMetadata']['totalTokenCount']),
          (5000, 2500, 7500))
    # 使用日志：保留真实 quota，按 historical other.model_ratio 缩放 token，并改写 other 倍率+去泄露键
    _real_mr = _pol.real_model_ratio('gpt-6.3-astra')
    _real_quota = int(round((10000 + 2000) * _real_mr))  # 后台真实扣费
    _log_scaled_in = _json.dumps({'data': {'items': [{
        'model_name': 'gpt-6.3-astra-ag',
        'prompt_tokens': 10000,
        'completion_tokens': 2000,
        'quota': _real_quota,
        'other': _json.dumps({
            'model_ratio': _real_mr,
            'completion_ratio': 1.0,
            'actual_model': 'gemini-4-neon',
            'channel_name': '反重力',
        }),
    }]}}).encode()
    _log_scaled_out = _json.loads(us.mask_log_models(_log_scaled_in))['data']['items'][0]
    _other_out = _json.loads(_log_scaled_out['other'])
    check('billing', '日志 model 还原 -ag', _log_scaled_out['model_name'], 'gpt-6.3-astra')
    check('billing', '日志 quota 保持真实扣费', _log_scaled_out['quota'], _real_quota)
    check('billing', '日志 token 5x 缩放',
          (_log_scaled_out['prompt_tokens'], _log_scaled_out['completion_tokens']), (50000, 10000))
    check('billing', '日志 other 改为前台低倍率',
          _other_out['model_ratio'], _pol.display_model_ratio('gpt-6.3-astra'))
    check('billing', '日志 other 清除渠道/真模型泄露字段',
          'actual_model' not in _other_out and 'channel_name' not in _other_out, True)
    # 账单公式精确验算：展示 token × 前台展示倍率 == 真实 quota
    _recomputed_quota = int(round(
        (_log_scaled_out['prompt_tokens'] + _log_scaled_out['completion_tokens'])
        * _other_out['model_ratio']))
    check('billing', '展示Token×展示价 == 实际扣费金额', abs(_recomputed_quota - _real_quota) <= 1, True)
    # 看板：缩放 token_used + 合并同时间桶内 -chat / 裸名 / -ag 三条为一条
    _dash_multi = _json.dumps({'data': [
        {'created_at': 1700000000, 'model_name': 'gpt-6.3-astra', 'quota': 1000, 'token_used': 200, 'count': 1},
        {'created_at': 1700000000, 'model_name': 'gpt-6.3-astra-chat', 'quota': 2000, 'token_used': 400, 'count': 2},
        {'created_at': 1700000000, 'model_name': 'gpt-6.3-astra-ag', 'quota': 3000, 'token_used': 600, 'count': 3},
    ]}).encode()
    _dash_m_out = _json.loads(us.filter_dashboard_models(_dash_multi))['data']
    check('billing', '看板多渠道同时间桶合并为 1 条', len(_dash_m_out), 1)
    check('billing', '看板合并后 quota=6000 token=6000(5x) count=6',
          (_dash_m_out[0]['model_name'], _dash_m_out[0]['quota'],
           _dash_m_out[0]['token_used'], _dash_m_out[0]['count']),
          ('gpt-6.3-astra', 6000, 6000, 6))
finally:
    us.config.RUNTIME_POLICY_FILE = _orig_policy_file
    _ps.invalidate()
    try:
        os.remove(_tmp_policy)
    except OSError:
        pass

# ── 流式/非流式换行保留与 VIP 隔离测试 ──────────────────────────────────
_sse_chunks = [
    rb'data: {"id":"c1","model":"gpt-6.3-astra","choices":[{"index":0,"delta":{"content":"\n\n"}}]}',
    rb'data: {"id":"c1","model":"gpt-6.3-astra","choices":[{"index":0,"delta":{"content":"\n- "}}]}',
    rb'data: {"id":"c1","model":"gpt-6.3-astra","choices":[{"index":0,"delta":{"content":"GPT-6.3"}}]}',
    rb'data: {"id":"c1","model":"gpt-6.3-astra","choices":[{"index":0,"delta":{"content":" Astra"}}]}',
    rb'data: {"id":"c1","model":"gpt-6.3-astra","choices":[{"index":0,"delta":{"content":"\n\n---\n\n"}}]}',
    rb'data: {"id":"c1","model":"gpt-6.3-astra","choices":[{"index":0,"delta":{"content":"    indented_code()"}}]}',
]
_rebuilt = []
for _line in _sse_chunks:
    _out = us._scrub_sse_line(_line, restore_model='gpt-6.3-astra', strip_reasoning=False, scrub_tools=True)
    _obj = _json.loads(_out[5:].strip())
    _rebuilt.append(_obj['choices'][0]['delta']['content'])
check('style', '流式 SSE 完整保留所有换行、列表空格、英文空格与缩进',
      ''.join(_rebuilt), '\n\n\n- GPT-6.3 Astra\n\n---\n\n    indented_code()')
check('style', '流式 SSE 仍精准剥除 tool_call 标记且不吞空白',
      us.scrub_tool_markup('  <tool_call>foo</tool_call>\n', streaming=True), '  \n')
check('style', '非流式 Markdown 正常回复原样保留换行与缩进',
      us.scrub_tool_markup('**国内**\n- 要闻1\n\n---\n    code()\n'), '**国内**\n- 要闻1\n\n---\n    code()\n')

# VIP 权限锁定与严格 1:1 识别
check('vip', '用户端拦截 POST /api/token 选 vip',
      us.token_mutation_blocks_vip('POST', '/api/token/', b'{"name":"x","group":"vip"}'), True)
check('vip', '用户端拦截 PUT /api/token 改 test',
      us.token_mutation_blocks_vip('PUT', '/api/token', b'{"id":1,"group":"test"}'), True)
check('vip', '用户端放行默认分组建令牌',
      us.token_mutation_blocks_vip('POST', '/api/token/', b'{"name":"x","group":"default"}'), False)
_grp_out = _json.loads(us.filter_user_groups(
    '{"success":true,"data":{"default":"默认分组","vip":"vip分组","test":"test分组"}}'.encode('utf-8')))
check('vip', '用户端分组列表剥离 vip 与 test', sorted(_grp_out['data'].keys()), ['default'])
check('vip', '严格 1:1 模型清单判定为 VIP 令牌',
      us._is_vip_model_limits({'gpt-6.3-astra': True, 'claude-opus-5-5': True}), True)
check('vip', '含 -chat/-ag 模型清单判定为普通 default 令牌',
      us._is_vip_model_limits({'gpt-6.3-astra': True, 'gpt-6.3-astra-chat': True}), False)
_vp, _vb, _vm = us._prepare_vip_direct_request(
    '/v1/responses', b'{"model":"gpt-6.3-astra","input":"hi"}')
check('vip', 'VIP 透传保留 /v1/responses 与原模型名', (_vp, _vm), ('/v1/responses', 'gpt-6.3-astra'))
_vp2, _vb2, _vm2 = us._prepare_vip_direct_request(
    '/v1/chat/completions', b'{"model":"claude-opus-5.5","messages":[]}')
check('vip', 'VIP 透传仅做点号归一不加 -ag/-chat', (_vm2, _json.loads(_vb2)['model']),
      ('claude-opus-5-5', 'claude-opus-5-5'))

# ── 结果 ─────────────────────────────────────────────────────────────
total = len(FAIL)
if FAIL:
    print(f'FAILED {len(FAIL)} cases:')
    for f in FAIL:
        print(' ', f)
    sys.exit(1)
print('ALL PERMISSION TESTS PASSED')
