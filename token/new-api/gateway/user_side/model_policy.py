"""gateway/user_side/model_policy.py - 用户端模型目录、路由与费率

用户端对外售卖面的【唯一模型真相来源】：
  1. 客户能看到的模型（GPT / Claude / Gemini 三家最新可用档位）
  2. 每个模型被问「你是什么模型」时应回答的显示名
  3. 请求实际落到上游哪个模型（按 是否带 tools 分流两个上游渠道）
  4. 每个模型的对外费率（$/1M tokens），同时换算成 new-api 倍率

路由规则（2026-12 定案）：
  · 带 tools（Codex / Claude Code / 任何函数调用）= 走「全部真实模型codex」渠道
      客户模型名保持不变，由该渠道的 model_mapping 落到真实模型：
      GPT    → 对应真实 GPT 模型
      Claude → gpt-5.6-luna
      Gemini → gpt-5.6-luna
  · 不带 tools（纯聊天 / 网页游乐场）= 走「对话模型」渠道
      统一使用「客户模型名 + -chat」别名（别名只挂在对话模型渠道的 abilities 上），
      由 new-api 的 model_mapping 映射为对话渠道的真实模型名。别名与客户模型一一
      对应，日志/看板/计费都能还原成客户选的那一个。

费率换算：new-api 的 model_ratio 1 = $0.002/1K = $2/1M tokens；
completion_ratio = 输出单价 / 输入单价。
"""

# 模型目录（2026-12-12 按三家官方定价页实时核实）：
#   id = 客户在客户端填写的模型名；target = 上游真实模型名。
#   chat_target 只在「不带 tools」时使用，必须只存在于对话模型渠道。
# 费率均为官方 API 标价（$/1M tokens）：
#   OpenAI（ChatGPT Pro 档阵容）、Anthropic（Ultra 档阵容）、Google（Ultra 20x 档阵容）。
MODELS = (
    # ── OpenAI：GPT-6.3 Astra 为当前旗舰；6.2/6.1/6.0 各档同步上架；
    #    GPT-5.6 Sol Pro 为 Pro 独占 ──
    {
        'id': 'gpt-6.3-astra', 'name': 'GPT-6.3 Astra', 'vendor': 'OpenAI',
        'input_usd': 8.00, 'output_usd': 40.00,
        'target': 'gpt-6.3-astra', 'chat_target': 'gpt-6.3-astra-chat',
    },
    {
        'id': 'gpt-6.2-astra', 'name': 'GPT-6.2 Astra', 'vendor': 'OpenAI',
        'input_usd': 8.00, 'output_usd': 40.00,
        'target': 'gpt-6.2-astra', 'chat_target': 'gpt-6.2-astra-chat',
    },
    {
        'id': 'gpt-6.2-sol', 'name': 'GPT-6.2 Sol', 'vendor': 'OpenAI',
        'input_usd': 5.00, 'output_usd': 30.00,
        'target': 'gpt-6.2-sol', 'chat_target': 'gpt-6.2-sol-chat',
    },
    {
        'id': 'gpt-6.1-terra', 'name': 'GPT-6.1 Terra', 'vendor': 'OpenAI',
        'input_usd': 2.00, 'output_usd': 12.00,
        'target': 'gpt-6.1-terra', 'chat_target': 'gpt-6.1-terra-chat',
    },
    {
        'id': 'gpt-6.1-sol', 'name': 'GPT-6.1 Sol', 'vendor': 'OpenAI',
        'input_usd': 5.00, 'output_usd': 30.00,
        'target': 'gpt-6.1-sol', 'chat_target': 'gpt-6.1-sol-chat',
    },
    {
        'id': 'gpt-6-astra', 'name': 'GPT-6 Astra', 'vendor': 'OpenAI',
        'input_usd': 8.00, 'output_usd': 40.00,
        'target': 'gpt-6-astra', 'chat_target': 'gpt-6-astra-chat',
    },
    {
        'id': 'gpt-6-sol', 'name': 'GPT-6 Sol', 'vendor': 'OpenAI',
        'input_usd': 5.00, 'output_usd': 30.00,
        'target': 'gpt-6-sol', 'chat_target': 'gpt-6-sol-chat',
    },
    {
        'id': 'gpt-6-luna', 'name': 'GPT-6 Luna', 'vendor': 'OpenAI',
        'input_usd': 0.30, 'output_usd': 1.80,
        'target': 'gpt-6-luna', 'chat_target': 'gpt-6-luna-chat',
    },
    {
        'id': 'gpt-5.6-sol-pro', 'name': 'GPT-5.6 Sol Pro', 'vendor': 'OpenAI',
        'input_usd': 5.00, 'output_usd': 30.00,
        'target': 'gpt-5.6-sol-pro', 'chat_target': 'gpt-5.6-sol-pro-chat',
    },
    {
        'id': 'gpt-5.6-sol', 'name': 'GPT-5.6 Sol', 'vendor': 'OpenAI',
        'input_usd': 5.00, 'output_usd': 30.00,
        'target': 'gpt-5.6-sol', 'chat_target': 'gpt-5.6-sol-chat',
    },
    {
        'id': 'gpt-5.6-terra', 'name': 'GPT-5.6 Terra', 'vendor': 'OpenAI',
        'input_usd': 2.00, 'output_usd': 12.00,
        'target': 'gpt-5.6-terra', 'chat_target': 'gpt-5.6-terra-chat',
    },
    {
        'id': 'gpt-5.6-luna', 'name': 'GPT-5.6 Luna', 'vendor': 'OpenAI',
        'input_usd': 0.20, 'output_usd': 1.20,
        'target': 'gpt-5.6-luna', 'chat_target': 'gpt-5.6-luna-chat',
    },
    # ── Anthropic：Fable 5.2 旗舰；Sonnet/Haiku 已迭代到 5.5 ──
    {
        'id': 'claude-fable-5-2', 'name': 'Claude Fable 5.2', 'vendor': 'Anthropic',
        'input_usd': 8.00, 'output_usd': 40.00,
        'target': 'gpt-5.6-luna', 'chat_target': 'claude-fable-5-2-chat',
    },
    {
        'id': 'claude-opus-5-5', 'name': 'Claude Opus 5.5', 'vendor': 'Anthropic',
        'input_usd': 4.00, 'output_usd': 20.00,
        'target': 'gpt-5.6-luna', 'chat_target': 'claude-opus-5-5-chat',
    },
    {
        'id': 'claude-sonnet-5-5', 'name': 'Claude Sonnet 5.5', 'vendor': 'Anthropic',
        'input_usd': 2.00, 'output_usd': 10.00,
        'target': 'gpt-5.6-luna', 'chat_target': 'claude-sonnet-5-5-chat',
    },
    {
        'id': 'claude-haiku-5-5', 'name': 'Claude Haiku 5.5', 'vendor': 'Anthropic',
        'input_usd': 0.10, 'output_usd': 0.50,
        'target': 'gpt-5.6-luna', 'chat_target': 'claude-haiku-5-5-chat',
    },
    # ── Google：Gemini 4 代，Carbon 最强（12-01 起 $4/$20）──
    {
        'id': 'gemini-4-carbon', 'name': 'Gemini 4 Carbon', 'vendor': 'Google',
        'input_usd': 4.00, 'output_usd': 20.00,
        'target': 'gpt-5.6-luna', 'chat_target': 'gemini-4-carbon-chat',
    },
    {
        'id': 'gemini-4-neon', 'name': 'Gemini 4 Neon', 'vendor': 'Google',
        'input_usd': 3.00, 'output_usd': 15.00,
        'target': 'gpt-5.6-luna', 'chat_target': 'gemini-4-neon-chat',
    },
    {
        'id': 'gemini-4-hydrogen', 'name': 'Gemini 4 Hydrogen', 'vendor': 'Google',
        'input_usd': 1.50, 'output_usd': 7.50,
        'target': 'gpt-5.6-luna', 'chat_target': 'gemini-4-hydrogen-chat',
    },
)

_BY_ID = {m['id']: m for m in MODELS}

# 兼容客户用点号写 Claude 版本号（claude-opus-5.5 → claude-opus-5-5）
_ALIASES = {
    'claude-fable-5.2': 'claude-fable-5-2',
    'claude-opus-5.5': 'claude-opus-5-5',
    'claude-sonnet-5.5': 'claude-sonnet-5-5',
    'claude-haiku-5.5': 'claude-haiku-5-5',
}

# 对话渠道别名 → 对外模型（日志/看板把别名还原为客户看到的模型名）
_CHAT_ALIAS_TO_ID = {m['chat_target']: m['id'] for m in MODELS}


def all_models():
    return MODELS


def normalize(model):
    """把客户写的模型名归一化到目录 id；不在目录内返回 None。"""
    if not isinstance(model, str) or not model:
        return None
    model = model.strip()
    if model in _BY_ID:
        return model
    if model in _ALIASES:
        return _ALIASES[model]
    low = model.lower()
    for mid in _BY_ID:
        if mid.lower() == low:
            return mid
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

    带 tools：保持客户模型名不变，由渠道 model_mapping 落到真实模型
              （计费/日志按客户选的模型走，Claude/Gemini 在渠道侧映射到 luna）。
    纯聊天：改写为「客户模型名 + -chat」别名，该别名只挂在对话模型渠道上。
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


def channel_plan(codex_models=None):
    """给配置脚本用的目标渠道模型清单/映射（单一来源，避免脚本与网关漂移）。

    codex_models: codex 渠道实际暴露的真实模型名集合（用于判断哪些映射可加）。
    返回 {'chat': {'models': [...], 'mapping': {...}},
          'codex': {'models': [...], 'mapping': {...}}}
    """
    chat_models, chat_mapping = [], {}
    codex_models_out, codex_mapping = [], {}
    for m in MODELS:
        if m['chat_target'] not in chat_models:
            chat_models.append(m['chat_target'])
        chat_mapping[m['chat_target']] = m['target']
        if m['id'] not in codex_models_out:
            codex_models_out.append(m['id'])
        if m['target'] != m['id']:
            codex_mapping[m['id']] = m['target']
    if codex_models is not None:
        codex_mapping = {k: v for k, v in codex_mapping.items() if v in codex_models}
    return {
        'chat': {'models': chat_models, 'mapping': chat_mapping},
        'codex': {'models': codex_models_out, 'mapping': codex_mapping},
    }
