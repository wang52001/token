"""gateway/user_side/model_policy.py - 用户端模型目录、三渠道分流与双价费率

用户端对外售卖面的【唯一模型真相来源】：
  1. 客户能看到的 16 个模型（OpenAI 9 档 / Claude Code 4 档 / 反重力 Gemini 3 档）
  2. 每个模型被问「你是什么模型」时应回答的展示名（绝不泄露底层渠道/模型）
  3. 三渠道分流与自动兜底链（不分网页游乐场与客户自配客户端）：
     - chat        （渠道 #12，对话模型，`<id>-chat` 别名）：承接纯聊天（无 tools）
     - codex       （渠道 #13，真实 ChatGPT Plus 9 模型，`<id>` 裸名，priority=0）：
                   承接 GPT 9 档 1:1 工具调用，及 Claude/Gemini 的 luna 兜底
     - antigravity （渠道 #14「反重力Antigravity」，priority=10 承接 7 个 Claude/Gemini 裸名 +
                   16 个 `<id>-ag` 专属别名）：承接 Gemini/Claude 优先路由，以及 ChatGPT Plus
                   额度耗尽后的自动兜底
  4. 双价倍率与 Token 换算：
     - 前台展示价（低倍率）：用于用户端 /api/pricing、/api/ratio_config 及日志详情展示
     - 后台真实价（管理员可热调整）：下发给 new-api 实际扣费
     - Token 展示换算系数（`scale_in = real_in / display_in`，`scale_out = real_out / display_out`）：
       保证用户端展示的 Token × 前台展示单价 == 后台按真实倍率实际扣除的金额
"""

import re

import policy_store

MODELS = policy_store.BASE_MODELS
_BY_ID = policy_store.BASE_BY_ID
_BY_ID_LOW = {m['id'].lower(): m['id'] for m in MODELS}

# 兼容别名（均归一化到目录标准 id）：
#   1. Claude 点号写法（claude-opus-5.5 → claude-opus-5-5）
#   2. Claude Code 官方短别名（fable / opus / best / sonnet / haiku 及 [1m] 扩展上下文后缀）
#   3. 反重力 Antigravity 思考档位后缀（-low / -medium / -high / -xhigh / -max）
_ALIASES = {
    'claude-fable-5.2': 'claude-fable-5-2',
    'claude-opus-5.5': 'claude-opus-5-5',
    'claude-sonnet-5.5': 'claude-sonnet-5-5',
    'claude-haiku-5.5': 'claude-haiku-5-5',
    'fable': 'claude-fable-5-2',
    'opus': 'claude-opus-5-5',
    'best': 'claude-opus-5-5',
    'sonnet': 'claude-sonnet-5-5',
    'haiku': 'claude-haiku-5-5',
    'opus[1m]': 'claude-opus-5-5',
    'sonnet[1m]': 'claude-sonnet-5-5',
}

_EFFORT_SUFFIX_RE = re.compile(r'-(?:low|medium|high|xhigh|max)$', re.IGNORECASE)
_CONTEXT_SUFFIX_RE = re.compile(r'\[1m\]$', re.IGNORECASE)

# 内部渠道别名 → 对外模型（日志/看板把所有内部别名还原为客户看到的模型名）
_INTERNAL_ALIAS_TO_ID = {}
for _m in MODELS:
    _INTERNAL_ALIAS_TO_ID[_m['chat_target']] = _m['id']
    _INTERNAL_ALIAS_TO_ID[_m['ag_target']] = _m['id']
_CHAT_ALIAS_TO_ID = _INTERNAL_ALIAS_TO_ID


def all_models():
    return MODELS


def routing_config():
    return policy_store.load()['routing']


def billing_config():
    return policy_store.load()['billing']


def normalize(model):
    """把客户写的模型名归一化到目录 id；不在目录内返回 None。"""
    if not isinstance(model, str) or not model:
        return None
    raw = model.strip()
    if raw in _BY_ID:
        return raw
    low = raw.lower()
    if low in _BY_ID_LOW:
        return _BY_ID_LOW[low]
    if low in _ALIASES:
        return _ALIASES[low]
    stripped = _CONTEXT_SUFFIX_RE.sub('', low)
    if stripped != low:
        if stripped in _BY_ID_LOW:
            return _BY_ID_LOW[stripped]
        if stripped in _ALIASES:
            return _ALIASES[stripped]
    base = _EFFORT_SUFFIX_RE.sub('', stripped)
    if base != stripped:
        cand = _BY_ID_LOW.get(base) or _ALIASES.get(base)
        if cand and _BY_ID[cand]['vendor'] in ('Google', 'Anthropic'):
            return cand
    return None


def is_public(model):
    return normalize(model) in _BY_ID


def public_ids():
    return tuple(m['id'] for m in MODELS)


def display_name(model):
    """客户看到的模型展示名（身份回答用）；非目录模型原样返回。"""
    mid = normalize(model)
    return _BY_ID[mid]['name'] if mid else model


def _model_billing(mid):
    cfg = billing_config()['models'].get(mid)
    if cfg:
        return cfg
    m = _BY_ID[mid]
    return {
        'display_input_usd': m['display_input_usd'],
        'display_output_usd': m['display_output_usd'],
        'real_input_usd': m['real_input_usd'],
        'real_output_usd': m['real_output_usd'],
    }


def display_prices(model):
    """返回前台展示单价 (display_input_usd, display_output_usd)（$/1M tokens）。"""
    mid = normalize(model)
    if not mid:
        return None
    b = _model_billing(mid)
    return float(b['display_input_usd']), float(b['display_output_usd'])


def real_prices(model):
    """返回后台真实单价 (real_input_usd, real_output_usd)（$/1M tokens）。"""
    mid = normalize(model)
    if not mid:
        return None
    b = _model_billing(mid)
    return float(b['real_input_usd']), float(b['real_output_usd'])


def display_model_ratio(model):
    """前台展示输入倍率（new-api 定义：$2/1M = 1）。"""
    p = display_prices(model)
    return round(p[0] / 2.0, 6) if p else None


def display_completion_ratio(model):
    """前台展示输出/输入倍率。"""
    p = display_prices(model)
    return round(p[1] / p[0], 6) if p and p[0] > 0 else None


def real_model_ratio(model):
    """后台真实扣费输入倍率（下发给 new-api 实际计费）。"""
    p = real_prices(model)
    return round(p[0] / 2.0, 6) if p else None


def real_completion_ratio(model):
    """后台真实扣费输出/输入倍率（下发给 new-api 实际计费）。"""
    p = real_prices(model)
    return round(p[1] / p[0], 6) if p and p[0] > 0 else None


# 用户端默认 model_ratio / completion_ratio 恒为前台展示倍率（绝不暴露后台真实倍率）
model_ratio = display_model_ratio
completion_ratio = display_completion_ratio


def token_scale(model):
    """返回用户端展示 Token 换算系数 (scale_in, scale_out)。"""
    mid = normalize(model) or _INTERNAL_ALIAS_TO_ID.get(model or '')
    if not mid:
        return 1.0, 1.0
    d_in, d_out = display_prices(mid)
    r_in, r_out = real_prices(mid)
    s_in = (r_in / d_in) if d_in > 0 else 1.0
    s_out = (r_out / d_out) if d_out > 0 else 1.0
    return s_in, s_out


def token_scale_from_logged_ratios(model, logged_model_ratio, logged_completion_ratio=None):
    """根据日志 other 中记录的「当时实际扣费倍率」反推精确缩放系数。"""
    mid = normalize(model) or _INTERNAL_ALIAS_TO_ID.get(model or '')
    if not mid:
        return 1.0, 1.0
    try:
        lmr = float(logged_model_ratio)
    except (TypeError, ValueError):
        return token_scale(mid)
    if lmr <= 0:
        return token_scale(mid)
    d_mr = display_model_ratio(mid)
    d_cr = display_completion_ratio(mid)
    if not d_mr or not d_cr:
        return 1.0, 1.0
    try:
        lcr = float(logged_completion_ratio) if logged_completion_ratio is not None else d_cr
        if lcr <= 0:
            lcr = d_cr
    except (TypeError, ValueError):
        lcr = d_cr
    s_in = lmr / d_mr
    s_out = (lmr * lcr) / (d_mr * d_cr)
    return s_in, s_out


def _backend_model(m, backend):
    if backend == 'chat':
        return m['chat_target']
    if backend == 'antigravity':
        return m['ag_target']
    return m['id']  # 裸名：GPT 走 #13；Claude/Gemini 走 #14(priority=10) 自动回落 #13(priority=0)


def route_candidates(model, has_tools=False):
    """返回有序的候选上游路由链 [(backend, upstream_model), ...]。

    与线上三渠道精确配合（不分游乐场与自配客户端）：
      - 渠道 #12（对话模型）：`<id>-chat` 别名，承接纯聊天（无 tools）
      - 渠道 #13（ChatGPT Plus, priority=0）：9 GPT 1:1 裸名 + 7 Claude/Gemini 兜底 luna
      - 渠道 #14（反重力Antigravity, priority=10）：7 Claude/Gemini 裸名（天然优先于 #13）
        + 16 个 `<id>-ag` 别名（用于 GPT 额度耗尽切反重力 / 强制优先 Gemini）
    """
    mid = normalize(model)
    if not mid:
        return [('passthrough', model)]

    m = _BY_ID[mid]
    vendor = m['vendor']
    rc = routing_config()
    ag_on = bool(rc.get('antigravity_enabled', True))
    prefer_gemini = bool(rc.get('prefer_gemini', True))
    auto_failover = bool(rc.get('auto_failover', True))

    result = []
    if not has_tools:
        chat_only = bool(rc.get('chat_only_use_chat_channel', True))
        chat_pref_ag = bool(rc.get('chat_prefer_gemini', False))
        gem_chat_ag = bool(rc.get('gemini_chat_use_antigravity', False))
        if ag_on and (chat_pref_ag or (vendor == 'Google' and gem_chat_ag)):
            # 优先反重力：先 -ag，失败走对话 #12，再兜底裸名（#14/#13）
            order = ['antigravity', 'chat', 'codex']
        elif chat_only:
            # 默认纯聊天先走对话渠道 #12(-chat)；故障时优先反重力(-ag)，再兜底裸名
            order = ['chat', 'antigravity', 'codex'] if ag_on else ['chat', 'codex']
        else:
            order = ['antigravity', 'codex', 'chat'] if (ag_on and prefer_gemini) else ['codex', 'chat']
        for b in order:
            result.append((b, _backend_model(m, b)))
    else:
        if vendor == 'OpenAI':
            if ag_on and bool(rc.get('gpt_prefer_gemini', False)):
                # 管理员选择 GPT 也直接优先 Gemini 额度：先 #14(-ag)，失败回落 #13 真实 GPT
                result = [('antigravity', m['ag_target']), ('codex', m['id'])]
            elif ag_on:
                # 默认：先 #13 真实 ChatGPT Plus 9 模型，额度耗尽自动切 #14(-ag) 反重力兜底
                result = [('codex', m['id']), ('antigravity', m['ag_target'])]
            else:
                result = [('codex', m['id'])]
        elif vendor == 'Anthropic':
            claude_pref = rc.get('claude_tool_backend', 'antigravity')
            if ag_on and (prefer_gemini or claude_pref == 'antigravity'):
                # 裸名直接命中渠道 #14(priority=10) 且 new-api 内置兜底 #13(priority=0)；
                # 若 #14 侧已挂 -ag 也可再试 -ag 兜底
                result = [('antigravity', m['id']), ('antigravity_alias', m['ag_target'])]
            elif ag_on:
                result = [('codex', m['id']), ('antigravity', m['ag_target'])]
            else:
                result = [('codex', m['id'])]
        else:  # Google / Gemini
            if ag_on:
                # 裸名直接命中渠道 #14(priority=10)，new-api 内置兜底 #13(priority=0)
                result = [('antigravity', m['id']), ('antigravity_alias', m['ag_target'])]
            else:
                result = [('codex', m['id'])]

    # 按 upstream_model 去重
    dedup = []
    seen_models = set()
    for b, um in result:
        if um in seen_models:
            continue
        seen_models.add(um)
        dedup.append((b, um))
    if not auto_failover and dedup:
        return [dedup[0]]
    return dedup


def route(model, has_tools=False):
    """返回首选上游模型名（兼容既有调用）。"""
    cands = route_candidates(model, has_tools=has_tools)
    return cands[0][1] if cands else model


def log_model_name(model):
    """日志/看板条目还原为客户可见名；内部模型返回 '--'。"""
    if not isinstance(model, str) or not model:
        return '--'
    mid = normalize(model) or _INTERNAL_ALIAS_TO_ID.get(model)
    return mid or '--'


def pricing_item(model):
    """生成用户端 /api/pricing 单条记录（始终使用前台展示低倍率）。"""
    mid = normalize(model)
    if not mid:
        return None
    m = _BY_ID[mid]
    return {
        'model_name': m['id'],
        'quota_type': 0,
        'model_ratio': display_model_ratio(mid),
        'model_price': -1,
        'completion_ratio': display_completion_ratio(mid),
        'owner_by': m['vendor'],
        'enable_groups': ['default'],
        'supported_endpoint_types': ['openai', 'anthropic', 'gemini'],
    }


def display_ratio_tables():
    """返回供 /api/ratio_config 覆盖的前台展示倍率表。"""
    mr, cr = {}, {}
    for m in MODELS:
        mid = m['id']
        mr[mid] = display_model_ratio(mid)
        cr[mid] = display_completion_ratio(mid)
    return mr, cr


def channel_plan(codex_models=None, antigravity_models=None):
    """给配置脚本用的三渠道目标模型清单/映射（单一来源，避免脚本与网关漂移）。

    返回：
      {
        'chat':        {'models': [...16个-chat], 'mapping': {...}},
        'codex':       {'models': [...16个裸名],   'mapping': {...7个Claude/Gemini→luna}},
        'antigravity': {'models': [...7个Claude/Gemini裸名 + 16个-ag], 'mapping': {...}},
      }
    """
    rc = routing_config()
    claude_codex_target = rc.get('claude_codex_target') or 'gpt-5.6-luna'
    ag_targets = rc.get('antigravity_targets') or {}

    chat_models, chat_mapping = [], {}
    codex_models_out, codex_mapping = [], {}
    ag_models, ag_mapping = [], {}

    for m in MODELS:
        mid = m['id']
        # 1. 对话渠道（#12）：16 个 -chat 别名
        if m['chat_target'] not in chat_models:
            chat_models.append(m['chat_target'])
        chat_mapping[m['chat_target']] = m.get('chat_upstream') or m['target']

        # 2. ChatGPT Plus / Codex 渠道（#13, priority=0）：9 GPT 1:1 + 7 Claude/Gemini 兜底 luna
        if mid not in codex_models_out:
            codex_models_out.append(mid)
        if m['vendor'] != 'OpenAI':
            codex_mapping[mid] = claude_codex_target

        # 3. 反重力渠道（#14, priority=10）：
        #    - 7 个 Claude/Gemini 裸名（优先承接 with-tools）
        #    - 16 个 -ag 别名（承接 GPT 额度耗尽自动兜底 & 强制优先 Gemini）
        if m['vendor'] == 'Google':
            ag_up = ag_targets.get(mid) or m['ag_upstream']
        elif m['vendor'] == 'Anthropic':
            ag_up = ag_targets.get('claude_fallback') or m['ag_upstream']
        else:
            ag_up = ag_targets.get('gpt_fallback') or m['ag_upstream']

        if m['vendor'] != 'OpenAI':
            if mid not in ag_models:
                ag_models.append(mid)
            if ag_up != mid:
                ag_mapping[mid] = ag_up
        if m['ag_target'] not in ag_models:
            ag_models.append(m['ag_target'])
        ag_mapping[m['ag_target']] = ag_up

    if codex_models is not None:
        codex_mapping = {k: v for k, v in codex_mapping.items() if v in codex_models}
    if antigravity_models is not None:
        ag_mapping = {k: v for k, v in ag_mapping.items() if v in antigravity_models}
    return {
        'chat': {'models': chat_models, 'mapping': chat_mapping},
        'codex': {'models': codex_models_out, 'mapping': codex_mapping},
        'antigravity': {'models': ag_models, 'mapping': ag_mapping},
    }
