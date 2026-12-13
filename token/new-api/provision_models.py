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

线上三渠道结构（2026-12-12 定案）：
  · 对话模型(id=12)：真实模型带 openai/ 前缀，16 个 -chat 别名映射 openai/<chat_upstream>
    （6.3-astra/6.2-astra → openai/gpt-6-astra，6.1-terra → openai/gpt-5.6-terra，
     其余 6 GPT 直连对应 openai/ 模型，Claude/Gemini → openai/gpt-5.6-luna）
  · 全部真实模型codex(id=13)：真实 ChatGPT Plus，9 个真实 GPT 模型 1:1 直连；Claude/Gemini → gpt-5.6-luna
  · 反重力渠道（可选，名称含「反重力」或「antigravity」）：16 个 -ag 别名，Gemini 3 档直连真实 Gemini，
    Claude/GPT 兜底映射到 runtime_policy.json 指定的反重力 Gemini 模型

下发内容：
  1. 对话渠道：收敛为 16 个 -chat 别名（保留上游 vendor/ 真实模型，清理失效 -chat 与裸名残留）
  2. codex 渠道：收敛为 16 个客户可见名（9 GPT 1:1 直连不写映射；7 Claude/Gemini → gpt-5.6-luna；清理已下架旧名）
  3. 反重力渠道（若已在后台创建）：收敛为 16 个 -ag 别名及对应 Gemini 映射（未建则跳过提示）
  4. 后台真实倍率（ModelRatio/CompletionRatio）：按 runtime_policy.json 中的「后台真实价」换算，
     同时写入 48 名（16 裸名 + 16 -chat + 16 -ag）；前台低倍率与 Token 换算由网关层负责
  5. 限模令牌：收敛为 48 个名字（16 展示名 + 16 对话别名 + 16 反重力别名），删掉旧模型名
"""

import atexit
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
    all_models, public_ids, real_model_ratio, real_completion_ratio, channel_plan,
)

# 已下架的历史目录名（用于幂等清理渠道里的旧名与旧映射）
RETIRED_MODELS = {
    'gpt-5.6-sol-pro',
    'gpt-5.6-sol',
    'gpt-5.6-terra',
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


def logout():
    global TOKEN
    if TOKEN:
        try:
            req('POST', '/api/user/auth/logout')
        except Exception:
            pass
        TOKEN = ''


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
    atexit.register(logout)


def items_of(payload):
    d = (payload or {}).get('data')
    if isinstance(d, dict) and 'items' in d:
        return d['items']
    return d if isinstance(d, list) else []


def find_channel(channels, *keywords):
    for c in channels:
        name = (c.get('name') or '').lower()
        if any(kw.lower() in name for kw in keywords):
            return c
    return None


def as_models(value):
    """渠道 models 字段兼容逗号字符串或数组，统一成 list。"""
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        return [x.strip() for x in value.split(',') if x.strip()]
    return []


def merge_models(old_value, new, drop=None):
    drop = set(drop or ())
    have = [m for m in as_models(old_value) if m not in drop]
    for m in new:
        if m not in have:
            have.append(m)
    return have


def merge_mapping(old_json, mapping, drop_keys=None):
    try:
        cur = json.loads(old_json) if old_json else {}
    except Exception:
        cur = {}
    if not isinstance(cur, dict):
        cur = {}
    for k in (drop_keys or ()):
        cur.pop(k, None)
    cur.update(mapping)
    return json.dumps(cur, ensure_ascii=False)


def build_chat_plan(old_models, old_mapping_json):
    """对话渠道：16 个 -chat 别名 → openai/<chat_upstream>，清理失效别名与裸名。"""
    plan = channel_plan()['chat']
    models = list(plan['models'])
    mapping = {k: CHAT_PREFIX + v for k, v in plan['mapping'].items()}
    keep_chat = set(models)
    public_set = set(public_ids())
    drop = set(RETIRED_MODELS) | public_set
    for m in as_models(old_models):
        if '/' not in m and ((m.endswith('-chat') and m not in keep_chat) or m.endswith('-ag')):
            drop.add(m)
    try:
        old_map = json.loads(old_mapping_json) if old_mapping_json else {}
    except Exception:
        old_map = {}
    if isinstance(old_map, dict):
        for k in old_map:
            if ('/' not in k and ((k.endswith('-chat') and k not in keep_chat) or k.endswith('-ag'))) or k in drop:
                drop.add(k)
    return models, mapping, drop


def build_codex_plan(old_models, old_mapping_json):
    """codex 渠道：16 个客户可见名（9 GPT 1:1 直连；Claude/Gemini → gpt-5.6-luna）。"""
    plan = channel_plan()['codex']
    models = list(plan['models'])
    mapping = dict(plan['mapping'])
    direct_ids = {m['id'] for m in all_models() if m['vendor'] == 'OpenAI'}
    drop_models = set(RETIRED_MODELS)
    for m in as_models(old_models):
        if m.endswith('-chat') or m.endswith('-ag'):
            drop_models.add(m)
    # 清理已下架旧名 + 直连 GPT 的残留映射
    drop_map_keys = set(drop_models) | direct_ids
    try:
        old_map = json.loads(old_mapping_json) if old_mapping_json else {}
    except Exception:
        old_map = {}
    if isinstance(old_map, dict):
        for k in old_map:
            if k.endswith('-chat') or k.endswith('-ag') or k in RETIRED_MODELS:
                drop_map_keys.add(k)
    return models, mapping, drop_models, drop_map_keys


def build_antigravity_plan(old_models, old_mapping_json):
    """反重力渠道（#14, priority=10）：
    - 保留 7 个 Claude/Gemini 裸名（天然优先于 #13 priority=0）
    - 写入 16 个 -ag 别名（用于 GPT 额度耗尽切反重力 & 强制优先 Gemini）
    - 禁止挂载 GPT 裸名，防止高优先级抢走 #13 ChatGPT Plus 9 真模型流量
    """
    plan = channel_plan()['antigravity']
    models = list(plan['models'])
    mapping = dict(plan['mapping'])
    keep_ag = set(models)
    gpt_bare = {m['id'] for m in all_models() if m['vendor'] == 'OpenAI'}
    drop = set(RETIRED_MODELS) | gpt_bare
    for m in as_models(old_models):
        if (m.endswith('-ag') and m not in keep_ag) or m.endswith('-chat'):
            drop.add(m)
    try:
        old_map = json.loads(old_mapping_json) if old_mapping_json else {}
    except Exception:
        old_map = {}
    if isinstance(old_map, dict):
        for k in old_map:
            if (k.endswith('-ag') and k not in keep_ag) or k.endswith('-chat') or k in drop:
                drop.add(k)
    return models, mapping, drop


# 渠道 PUT 白名单：列表接口带只读/嵌套字段（channel_info、used_quota…），
# 全量回传会被后端判 Invalid parameters，只下发可编辑字段。
# 注意：该版本 PatchChannel 不接受 status 字段（省略即保留原状态）。
_CHANNEL_FIELDS = (
    'id', 'type', 'key', 'name', 'base_url', 'models', 'model_mapping',
    'group', 'weight', 'priority', 'auto_ban', 'test_model',
    'other', 'setting', 'settings', 'tag', 'remark', 'status_code_mapping',
    'param_override', 'header_override', 'other_info', 'openai_organization',
)


def update_channel(ch, new_models, mapping, title, drop_models=None, drop_map_keys=None):
    old_models = as_models(ch.get('models'))
    merged = merge_models(old_models, new_models, drop=drop_models)
    removed = [m for m in old_models if m not in merged]
    added = [m for m in merged if m not in old_models]
    payload = {k: ch[k] for k in _CHANNEL_FIELDS if k in ch}
    payload['models'] = ','.join(merged)
    payload['model_mapping'] = merge_mapping(
        ch.get('model_mapping'), mapping, drop_keys=drop_map_keys)
    print('-- %s id=%s' % (title, ch.get('id')))
    print('   渠道模型数: %d -> %d（新增 %d，清理 %d）' %
          (len(old_models), len(merged), len(added), len(removed)))
    if added:
        print('   新增模型: %s' % ', '.join(added))
    if removed:
        print('   清理模型: %s' % ', '.join(removed))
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
        r_mr = real_model_ratio(mid)
        r_cr = real_completion_ratio(mid)
        # 后台 new-api 按真实倍率计费，三条渠道别名（裸名 / -chat / -ag）统一同价
        for name in (mid, m['chat_target'], m['ag_target']):
            ratios[name] = r_mr
            comps[name] = r_cr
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
    """所有启用限模的令牌收敛到新目录（48 名：16 展示名 + 16 -chat + 16 -ag）；不限模令牌不动。"""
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
    ag_ch = find_channel(channels, '反重力', 'antigravity')
    if not chat_ch or not codex_ch:
        print('未找到渠道：对话模型=%s 全部真实模型codex=%s' %
              (bool(chat_ch), bool(codex_ch)))
        print('现有渠道：', [c.get('name') for c in channels])
        sys.exit(1)

    chat_models, chat_mapping, chat_drop = build_chat_plan(
        chat_ch.get('models'), chat_ch.get('model_mapping'))
    codex_new, codex_mapping, codex_drop, codex_drop_map = build_codex_plan(
        codex_ch.get('models'), codex_ch.get('model_mapping'))
    ag_plan = channel_plan()['antigravity']
    allowed = list(dict.fromkeys(
        list(public_ids()) + chat_models + list(ag_plan['models'])
    ))  # 48 名（16 展示名 + 16 -chat + 16 -ag，去重）

    print('== 1/5 对话模型渠道')
    update_channel(chat_ch, chat_models, chat_mapping, '对话模型',
                   drop_models=chat_drop, drop_map_keys=chat_drop)
    print('== 2/5 全部真实模型codex 渠道')
    update_channel(codex_ch, codex_new, codex_mapping, '全部真实模型codex',
                   drop_models=codex_drop, drop_map_keys=codex_drop_map)
    print('== 3/5 反重力 Gemini 渠道（可选）')
    if ag_ch:
        ag_models, ag_mapping, ag_drop = build_antigravity_plan(
            ag_ch.get('models'), ag_ch.get('model_mapping'))
        update_channel(ag_ch, ag_models, ag_mapping, '反重力',
                       drop_models=ag_drop, drop_map_keys=ag_drop)
    else:
        print('   未检测到名称含「反重力 / antigravity」的渠道，已跳过（接好渠道后再跑本脚本即可）')
    print('== 4/5 后台真实费率（来自 runtime_policy.json）')
    update_ratios()
    print('== 5/5 令牌限模（%d 个名字）' % len(allowed))
    update_tokens(allowed)

    print('完成（%s）。' % ('dry 只读，确认无误后用 run 下发' if CMD == 'dry' else '已下发'))


if __name__ == '__main__':
    main()
