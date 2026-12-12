"""gateway/user_side/model_policy.py - 用户端模型目录、路由与费率

用户端对外售卖面的【唯一模型真相来源】：
  1. 客户能看到的模型（GPT 9 档 / Claude Code 4 档 / 反重力 Gemini 3 档，共 16 个）
  2. 每个模型被问「你是什么模型」时应回答的显示名
  3. 请求实际落到上游哪个模型（按 是否带 tools 分流两个上游渠道）
  4. 每个模型的对外费率（$/1M tokens），同时换算成 new-api 倍率

路由规则（2026-12 定案）：
  · 带 tools（Codex / Claude Code / 任何函数调用）= 按厂商分流两个真实渠道：
      GPT    → 「全部真实模型codex」渠道（#13，管理员真实 ChatGPT Plus）1:1 直连
      Claude → 「反重力Antigravity」渠道（#14，Antigravity 账号池反代）：
               opus/sonnet 落真 Claude；fable 就近落 sonnet；haiku 落 gemini-3.8-flash
               （省 Claude 额度，符合「低档优先 Gemini」策略）
      Gemini → 渠道 #14 落真 Gemini（neon/carbon/hydrogen 与上游同名 1:1）
  · 不带 tools（纯聊天 / 网页游乐场）= 走「对话模型」渠道（#12，ai.demean.cn）
      统一使用「客户模型名 + -chat」别名（别名只挂在对话模型渠道的 abilities 上），
      由 new-api 的 model_mapping 映射为对话渠道的真实模型名（chat_upstream + openai/ 前缀）：
      其中 6.3-astra / 6.2-astra / 6.1-terra 在 #12 上游无货，同档就近映射到
      gpt-6-astra / gpt-5.6-terra；其余 6 个 GPT 直连对应 openai/ 模型；
      Claude / Gemini 映射到 openai/gpt-5.6-luna。
      别名与客户模型一一对应，日志/看板/计费都能还原成客户选的那一个。

费率换算：new-api 的 model_ratio 1 = $0.002/1K = $2/1M tokens；
completion_ratio = 输出单价 / 输入单价。
"""

import re

# 模型目录（2026-12-12 对齐 Codex 9 档 + Claude Code 4 档 + Antigravity 3 档）：
#   id            = 客户在客户端填写的标准模型名
#   target        = 渠道 #13（codex）落地的真实模型名
#   chat_target   = 「不带 tools」时路由用的 -chat 别名（只挂在渠道 #12 上）
#   chat_upstream = 渠道 #12（对话模型，ai.demean.cn）实际映射到的上游模型（部署时加 openai/ 前缀）
# 费率均为官方 API 标价（$/1M tokens）。
MODELS = (
    # ── OpenAI：对齐 Codex 推荐模型集（9 档，与渠道 #13 真实模型 1:1 对应）──
    {
        'id': 'gpt-6.3-astra', 'name': 'GPT-6.3 Astra', 'vendor': 'OpenAI',
        'input_usd': 8.00, 'output_usd': 40.00,
        'target': 'gpt-6.3-astra', 'chat_target': 'gpt-6.3-astra-chat',
        'chat_upstream': 'gpt-6-astra',
    },
    {
        'id': 'gpt-6.2-sol', 'name': 'GPT-6.2 Sol', 'vendor': 'OpenAI',
        'input_usd': 5.00, 'output_usd': 30.00,
        'target': 'gpt-6.2-sol', 'chat_target': 'gpt-6.2-sol-chat',
        'chat_upstream': 'gpt-6.2-sol',
    },
    {
        'id': 'gpt-6.2-astra', 'name': 'GPT-6.2 Astra', 'vendor': 'OpenAI',
        'input_usd': 8.00, 'output_usd': 40.00,
        'target': 'gpt-6.2-astra', 'chat_target': 'gpt-6.2-astra-chat',
        'chat_upstream': 'gpt-6-astra',
    },
    {
        'id': 'gpt-6.1-terra', 'name': 'GPT-6.1 Terra', 'vendor': 'OpenAI',
        'input_usd': 2.00, 'output_usd': 12.00,
        'target': 'gpt-6.1-terra', 'chat_target': 'gpt-6.1-terra-chat',
        'chat_upstream': 'gpt-5.6-terra',
    },
    {
        'id': 'gpt-6.1-sol', 'name': 'GPT-6.1 Sol', 'vendor': 'OpenAI',
        'input_usd': 5.00, 'output_usd': 30.00,
        'target': 'gpt-6.1-sol', 'chat_target': 'gpt-6.1-sol-chat',
        'chat_upstream': 'gpt-6.1-sol',
    },
    {
        'id': 'gpt-6-astra', 'name': 'GPT-6 Astra', 'vendor': 'OpenAI',
        'input_usd': 8.00, 'output_usd': 40.00,
        'target': 'gpt-6-astra', 'chat_target': 'gpt-6-astra-chat',
        'chat_upstream': 'gpt-6-astra',
    },
    {
        'id': 'gpt-6-sol', 'name': 'GPT-6 Sol', 'vendor': 'OpenAI',
        'input_usd': 5.00, 'output_usd': 30.00,
        'target': 'gpt-6-sol', 'chat_target': 'gpt-6-sol-chat',
        'chat_upstream': 'gpt-6-sol',
    },
    {
        'id': 'gpt-6-luna', 'name': 'GPT-6 Luna', 'vendor': 'OpenAI',
        'input_usd': 0.30, 'output_usd': 1.80,
        'target': 'gpt-6-luna', 'chat_target': 'gpt-6-luna-chat',
        'chat_upstream': 'gpt-6-luna',
    },
    {
        'id': 'gpt-5.6-luna', 'name': 'GPT-5.6 Luna', 'vendor': 'OpenAI',
        'input_usd': 0.20, 'output_usd': 1.20,
        'target': 'gpt-5.6-luna', 'chat_target': 'gpt-5.6-luna-chat',
        'chat_upstream': 'gpt-5.6-luna',
    },
    # ── Anthropic：对齐 Claude Code 官方最新 4 档（Fable 5.2 / Opus 5.5 / Sonnet 5.5 / Haiku 5.5）──
    #    with-tools 经渠道 #14（反重力）落真 Claude；fable→sonnet、haiku→gemini-3.8-flash
    {
        'id': 'claude-fable-5-2', 'name': 'Claude Fable 5.2', 'vendor': 'Anthropic',
        'input_usd': 8.00, 'output_usd': 40.00,
        'target': 'claude-sonnet-5-5', 'chat_target': 'claude-fable-5-2-chat',
        'chat_upstream': 'gpt-5.6-luna',
    },
    {
        'id': 'claude-opus-5-5', 'name': 'Claude Opus 5.5', 'vendor': 'Anthropic',
        'input_usd': 4.00, 'output_usd': 20.00,
        'target': 'claude-opus-5-5', 'chat_target': 'claude-opus-5-5-chat',
        'chat_upstream': 'gpt-5.6-luna',
    },
    {
        'id': 'claude-sonnet-5-5', 'name': 'Claude Sonnet 5.5', 'vendor': 'Anthropic',
        'input_usd': 2.00, 'output_usd': 10.00,
        'target': 'claude-sonnet-5-5', 'chat_target': 'claude-sonnet-5-5-chat',
        'chat_upstream': 'gpt-5.6-luna',
    },
    {
        'id': 'claude-haiku-5-5', 'name': 'Claude Haiku 5.5', 'vendor': 'Anthropic',
        'input_usd': 0.10, 'output_usd': 0.50,
        'target': 'gemini-3.8-flash', 'chat_target': 'claude-haiku-5-5-chat',
        'chat_upstream': 'gpt-5.6-luna',
    },
    # ── Google：对齐反重力（Antigravity）个人 Pro/Ultra 版 3 档（Neon / Carbon / Hydrogen）──
    #    with-tools 经渠道 #14 落真 Gemini，上游同名 1:1 直连
    {
        'id': 'gemini-4-neon', 'name': 'Gemini 4 Neon', 'vendor': 'Google',
        'input_usd': 3.00, 'output_usd': 15.00,
        'target': 'gemini-4-neon', 'chat_target': 'gemini-4-neon-chat',
        'chat_upstream': 'gpt-5.6-luna',
    },
    {
        'id': 'gemini-4-carbon', 'name': 'Gemini 4 Carbon', 'vendor': 'Google',
        'input_usd': 4.00, 'output_usd': 20.00,
        'target': 'gemini-4-carbon', 'chat_target': 'gemini-4-carbon-chat',
        'chat_upstream': 'gpt-5.6-luna',
    },
    {
        'id': 'gemini-4-hydrogen', 'name': 'Gemini 4 Hydrogen', 'vendor': 'Google',
        'input_usd': 1.50, 'output_usd': 7.50,
        'target': 'gemini-4-hydrogen', 'chat_target': 'gemini-4-hydrogen-chat',
        'chat_upstream': 'gpt-5.6-luna',
    },
)

_BY_ID = {m['id']: m for m in MODELS}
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

# 反重力 CLI / 第三方客户端常见思考档位后缀（仅对目录内 Claude/Gemini 生效）
_EFFORT_SUFFIX_RE = re.compile(r'-(?:low|medium|high|xhigh|max)$', re.IGNORECASE)
_CONTEXT_SUFFIX_RE = re.compile(r'\[1m\]$', re.IGNORECASE)

# 对话渠道别名 → 对外模型（日志/看板把别名还原为客户看到的模型名）
_CHAT_ALIAS_TO_ID = {m['chat_target']: m['id'] for m in MODELS}


def all_models():
    return MODELS


def normalize(model):
    """把客户写的模型名归一化到目录 id；不在目录内返回 None。

    兼容：
      - 大小写不敏感
      - Claude 点号版本（claude-opus-5.5）与 Claude Code 短别名（fable/opus/best/sonnet/haiku/[1m]）
      - 反重力 Antigravity 思考档位后缀（gemini-4-neon-xhigh / claude-opus-5-5-high 等）
    """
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
    # 剥离 [1m] 上下文标记（如 claude-opus-5-5[1m]）
    stripped = _CONTEXT_SUFFIX_RE.sub('', low)
    if stripped != low:
        if stripped in _BY_ID_LOW:
            return _BY_ID_LOW[stripped]
        if stripped in _ALIASES:
            return _ALIASES[stripped]
    # 剥离思考档位后缀（如 gemini-4-neon-xhigh / gemini-4-carbon-high / claude-opus-5-5-medium）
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


def model_ratio(model):
    """new-api 输入倍率（$2/1M = 1）。"""
    mid = normalize(model)
    return round(_BY_ID[mid]['input_usd'] / 2.0, 4) if mid else None


def completion_ratio(model):
    mid = normalize(model)
    if not mid:
        return None
    m = _BY_ID[mid]
    return round(m['output_usd'] / m['input_usd'], 4)


def route(model, has_tools=False):
    """返回上游请求使用的模型名。

    带 tools：归一化为目录标准 id，由渠道 #13 model_mapping 落到真实模型
              （计费/日志按客户选的模型走，Claude/Gemini 在渠道侧映射到 luna）。
    纯聊天：改写为「客户模型名 + -chat」别名，该别名只挂在渠道 #12 对话模型上。
    非目录模型原样返回（管理员直调真名不拦截）。
    """
    mid = normalize(model)
    if not mid:
        return model
    m = _BY_ID[mid]
    return m['id'] if has_tools else m['chat_target']


def log_model_name(model):
    """日志/看板条目还原为客户可见名；内部模型返回 '--'。"""
    if not isinstance(model, str) or not model:
        return '--'
    mid = normalize(model) or _CHAT_ALIAS_TO_ID.get(model)
    return mid or '--'


def pricing_item(model):
    """生成 new-api /api/pricing 的单条记录（字段与上游保持同名）。"""
    mid = normalize(model)
    if not mid:
        return None
    m = _BY_ID[mid]
    return {
        'model_name': m['id'],
        'quota_type': 0,
        'model_ratio': model_ratio(mid),
        'model_price': -1,
        'completion_ratio': completion_ratio(mid),
        'owner_by': m['vendor'],
        'enable_groups': ['default'],
        'supported_endpoint_types': ['openai', 'anthropic', 'gemini'],
    }


def channel_plan(codex_models=None, antigravity_models=None):
    """给配置脚本用的目标渠道模型清单/映射（单一来源，避免脚本与网关漂移）。

    codex_models: codex 渠道（#13）实际暴露的真实模型名集合（用于判断哪些映射可加）。
    antigravity_models: 反重力渠道（#14）上游实际暴露的模型名集合（用于判断哪些可 1:1）。
    返回 {'chat': {'models': [...], 'mapping': {...}},
          'codex': {'models': [...], 'mapping': {...}},
          'antigravity': {'models': [...], 'mapping': {...}}}
    """
    chat_models, chat_mapping = [], {}
    codex_models_out, codex_mapping = [], {}
    ag_models_out, ag_mapping = [], {}
    for m in MODELS:
        if m['chat_target'] not in chat_models:
            chat_models.append(m['chat_target'])
        chat_mapping[m['chat_target']] = m.get('chat_upstream') or m['target']
        # codex 渠道（#13）只挂 GPT；Claude/Gemini 改走反重力渠道（#14）
        if m['vendor'] == 'OpenAI':
            if m['id'] not in codex_models_out:
                codex_models_out.append(m['id'])
            if m['target'] != m['id']:
                codex_mapping[m['id']] = m['target']
        else:
            if m['id'] not in ag_models_out:
                ag_models_out.append(m['id'])
            if m['target'] != m['id']:
                ag_mapping[m['id']] = m['target']
    if codex_models is not None:
        codex_mapping = {k: v for k, v in codex_mapping.items() if v in codex_models}
    if antigravity_models is not None:
        ag_mapping = {k: v for k, v in ag_mapping.items() if v in antigravity_models}
    return {
        'chat': {'models': chat_models, 'mapping': chat_mapping},
        'codex': {'models': codex_models_out, 'mapping': codex_mapping},
        'antigravity': {'models': ag_models_out, 'mapping': ag_mapping},
    }
