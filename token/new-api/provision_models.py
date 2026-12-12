#!/usr/bin/env python3
"""provision_models.py - 把网关的模型目录/路由/费率一键下发到 new-api

只改 new-api 的配置（渠道模型清单、模型映射、倍率、客户令牌限模），不动业务代码。
模型清单与费率来自 gateway/user_side/model_policy.py（与网关运行时同一份数据）。

用法：
  # 先看计划（默认 dry，只读不写）
  $env:NEWAPI_ADMIN_PASS="xxx"; python provision_models.py https://new-api-admin.jdhsf.top dry

  # 真正下发
  $env:NEWAPI_ADMIN_PASS="xxx"; python provision_models.py https://new-api-admin.jdhsf.top run

账号默认 wjw，可用 NEWAPI_ADMIN_USER 覆盖；本机代理抖动可设 NEWAPI_NO_PROXY=1。

线上渠道实况（2026-12-12 核实）：
  · 对话模型(id=12)：真实模型带 openai/ 前缀，mapping 短名→带前缀名
  · 全部真实模型codex(id=13)：裸名，仅 9 个真实 GPT 模型
codex 渠道缺失的 GPT 型号按运营决定统一兜底 gpt-5.6-luna（见 CODEX_GPT_FALLBACK）。

下发内容：
  1. 对话渠道：追加 12 个 -chat 别名，mapping 指向 openai/ 真实型号（Claude/Gemini→luna）
  2. codex 渠道：追加 12 个客户可见名，缺失 GPT 与 Claude/Gemini 全部 mapping→gpt-5.6-luna
  3. 倍率（ModelRatio/CompletionRatio）：按目录 $/1M 价格换算，别名同价（幂等可重复执行）
  4. 限模令牌：收敛为 24 个名字（12 展示名 + 12 对话别名），删掉旧模型名
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else '').rstrip('/')
CMD = sys.argv[2] if len(sys.argv) > 2 else 'dry'
USER = os.environ.get('NEWAPI_ADMIN_USER', 'wjw')
PASS = os.environ.get('NEWAPI_ADMIN_PASS', '')

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gateway'))
from user_side.model_policy import (  # noqa: E402
    all_models, public_ids, model_ratio, completion_ratio,
)

# codex 渠道缺失 GPT 型号的兜底（运营 2026-12-12 决定：统一 Luna）
CODEX_GPT_FALLBACK = {
    'gpt-5.6-sol-pro': 'gpt-5.6-luna',
    'gpt-5.6-sol': 'gpt-5.6-luna',
    'gpt-5.6-terra': 'gpt-5.6-luna',
}
# 对话渠道真实模型的厂商前缀（该渠道是 openai/ 前缀的聚合渠道）
CHAT_PREFIX = 'openai/'
LUNA = 'gpt-5.6-luna'

NO_PROXY = BASE.startswith('http://127.') or 'localhost' in BASE or \
    os.environ.get('NEWAPI_NO_PROXY') == '1'
TOKEN = ''
_TRANSIENT_RETRIES = 3


def _opener():
    if NO_PROXY:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {'Content-Type': 'application/json'}
    if TOKEN:
        headers['Authorization'] = 'Bearer ' + TOKEN
    url = BASE + path
    last_err = None
    for attempt in range(_TRANSIENT_RETRIES):
        r = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with _opener().open(r, timeout=30) as resp:
                raw = resp.read().decode()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode())
            except Exception:
                return e.code, None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            # 本地代理/TLS 偶发握手失败（UNEXPECTED_EOF 等），退避后重试
            last_err = e
            if attempt < _TRANSIENT_RETRIES - 1:
                time.sleep(1.5 * (attempt + 1))
    print('请求失败（已重试 %d 次）: %s %s -> %r' %
          (_TRANSIENT_RETRIES, method, path, last_err))
    return 0, None


def login():
    global TOKEN
    if not PASS:
        print('请先设置管理员密码: NEWAPI_ADMIN_PASS=... python provision_models.py ...')
        sys.exit(2)
    st, b = req('POST', '/api/user/login', {'username': USER, 'password': PASS})
    if st != 200 or not b or not b.get('success'):
        print('登录失败:', st, json.dumps(b, ensure_ascii=False)[:300])
        sys.exit(1)
    TOKEN = b['data']['access_token']


def items_of(payload):
    d = (payload or {}).get('data')
    if isinstance(d, dict) and 'items' in d:
        return d['items']
    return d if isinstance(d, list) else []


def find_channel(channels, keyword):
    for c in channels:
        if keyword in (c.get('name') or ''):
            return c
    return None


def as_models(value):
    """渠道 models 字段兼容逗号字符串或数组，统一成 list。"""
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        return [x.strip() for x in value.split(',') if x.strip()]
    return []


def merge_models(old_value, new):
    have = as_models(old_value)
    for m in new:
        if m not in have:
            have.append(m)
    return have


def merge_mapping(old_json, mapping):
    try:
        cur = json.loads(old_json) if old_json else {}
    except Exception:
        cur = {}
    if not isinstance(cur, dict):
        cur = {}
    cur.update(mapping)
    return json.dumps(cur, ensure_ascii=False)


def build_chat_plan():
    """对话渠道：12 个别名 → openai/ 前缀真实模型。"""
    models, mapping = [], {}
    for m in all_models():
        models.append(m['chat_target'])
        mapping[m['chat_target']] = CHAT_PREFIX + m['target']
    return models, mapping


def build_codex_plan(codex_models):
    """codex 渠道：客户可见名 + 渠道侧 mapping。

    真实存在的 GPT（gpt-6.3-astra/gpt-5.6-luna）1:1 不写映射；
    缺失 GPT 走 CODEX_GPT_FALLBACK；Claude/Gemini 全部→gpt-5.6-luna。
    """
    models, mapping = [], {}
    for m in all_models():
        mid = m['id']
        models.append(mid)
        if mid in codex_models:
            continue  # 同名真实模型，直连
        if mid in CODEX_GPT_FALLBACK:
            mapping[mid] = CODEX_GPT_FALLBACK[mid]
        elif m['target'] != mid:
            mapping[mid] = m['target']  # Claude/Gemini → luna
        else:
            print('   警告：%s 在 codex 渠道无真实模型且无兜底规则' % mid)
    return models, mapping


# 渠道 PUT 白名单：列表接口带只读/嵌套字段（channel_info、used_quota…），
# 全量回传会被后端判 Invalid parameters，只下发可编辑字段。
# 注意：该版本 PatchChannel 不接受 status 字段（省略即保留原状态）。
_CHANNEL_FIELDS = (
    'id', 'type', 'key', 'name', 'base_url', 'models', 'model_mapping',
    'group', 'weight', 'priority', 'auto_ban', 'test_model',
    'other', 'setting', 'settings', 'tag', 'remark', 'status_code_mapping',
    'param_override', 'header_override', 'other_info', 'openai_organization',
)


def update_channel(ch, new_models, mapping, title):
    old_models = as_models(ch.get('models'))
    merged = merge_models(old_models, new_models)
    payload = {k: ch[k] for k in _CHANNEL_FIELDS if k in ch}
    payload['models'] = ','.join(merged)
    payload['model_mapping'] = merge_mapping(ch.get('model_mapping'), mapping)
    print('-- %s id=%s' % (title, ch.get('id')))
    print('   渠道模型数: %d -> %d（新增 %d）' %
          (len(old_models), len(merged), len(merged) - len(old_models)))
    print('   本次写入映射 %d 条: %s' %
          (len(mapping), json.dumps(mapping, ensure_ascii=False)))
    if CMD == 'dry':
        return True
    st, b = req('PUT', '/api/channel/', payload)
    ok = bool(b and b.get('success'))
    print('   PUT ->', st, 'success=%s' % ok, ('' if ok else json.dumps(b, ensure_ascii=False)[:200]))
    return ok


def update_ratios():
    print('-- 倍率选项')
    st, b = req('GET', '/api/option/')
    if st != 200 or not b:
        print('   读取倍率失败:', st, '（跳过，不影响渠道与令牌）')
        return False
    opts = {o.get('key'): o for o in items_of(b) if isinstance(o, dict)}
    ratios, comps = {}, {}
    for key, target in (('ModelRatio', ratios), ('CompletionRatio', comps)):
        raw = (opts.get(key) or {}).get('value') or '{}'
        try:
            val = json.loads(raw)
            if isinstance(val, dict):
                target.update(val)
        except Exception:
            pass
    for m in all_models():
        mid = m['id']
        ratios[mid] = model_ratio(mid)
        comps[mid] = completion_ratio(mid)
        alias = m['chat_target']  # 对话别名与主模型同价
        ratios[alias] = model_ratio(mid)
        comps[alias] = completion_ratio(mid)
    ok = True
    for key, val in (('ModelRatio', ratios), ('CompletionRatio', comps)):
        if CMD == 'dry':
            print('   %s 将写入 %d 个模型的倍率' % (key, len(val)))
            continue
        st, b = req('PUT', '/api/option/', {'key': key, 'value': json.dumps(val)})
        good = bool(b and b.get('success'))
        ok = ok and good
        print('   %s -> %s success=%s' % (key, st, good))
    return ok


def update_tokens(allowed):
    """所有启用限模的令牌收敛到新目录（24 名）；不限模令牌不动。"""
    print('-- 令牌限模')
    st, b = req('GET', '/api/token/?p=1&page_size=200')
    if st != 200:
        print('   读取令牌失败:', st)
        return False
    tokens = [t for t in items_of(b) if isinstance(t, dict)]
    changed = 0
    for t in tokens:
        if not t.get('model_limits_enabled'):
            continue
        have = as_models(t.get('model_limits'))
        if have == allowed:
            continue
        changed += 1
        print('   令牌 id=%-3s %-14s 限模 %d 个 -> %d 个（旧名全量替换）' %
              (t.get('id'), t.get('name'), len(have), len(allowed)))
        if CMD == 'dry':
            continue
        payload = dict(t)  # 回传完整对象，只改限模，避免字段形状漂移
        payload['model_limits'] = ','.join(allowed)
        st, b = req('PUT', '/api/token/', payload)
        print('      PUT ->', st, 'success=%s' % bool(b and b.get('success')))
    print('   需更新令牌: %d 个' % changed)
    return True


def main():
    if not BASE:
        print(__doc__)
        sys.exit(2)
    login()
    st, b = req('GET', '/api/channel/?p=1&page_size=100')
    if st != 200:
        print('读取渠道失败:', st)
        sys.exit(1)
    channels = [c for c in items_of(b) if isinstance(c, dict)]
    chat_ch = find_channel(channels, '对话模型')
    codex_ch = find_channel(channels, '全部真实模型codex')
    if not chat_ch or not codex_ch:
        print('未找到渠道：对话模型=%s 全部真实模型codex=%s' %
              (bool(chat_ch), bool(codex_ch)))
        print('现有渠道：', [c.get('name') for c in channels])
        sys.exit(1)

    codex_models = set(as_models(codex_ch.get('models')))
    chat_models, chat_mapping = build_chat_plan()
    codex_new, codex_mapping = build_codex_plan(codex_models)
    allowed = list(public_ids()) + chat_models  # 12 展示名 + 12 对话别名

    print('== 1/4 对话模型渠道')
    update_channel(chat_ch, chat_models, chat_mapping, '对话模型')
    print('== 2/4 全部真实模型codex 渠道')
    update_channel(codex_ch, codex_new, codex_mapping, '全部真实模型codex')
    print('== 3/4 费率')
    update_ratios()
    print('== 4/4 令牌限模（%d 个名字）' % len(allowed))
    update_tokens(allowed)

    print('完成（%s）。' % ('dry 只读，确认无误后用 run 下发' if CMD == 'dry' else '已下发'))


if __name__ == '__main__':
    main()
