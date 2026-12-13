"""gateway/policy_store.py - 路由策略与双价倍率配置存储（纯数据层）

本模块只负责：
  1. 定义 16 个对外模型的基线目录与默认路由/双价配置
  2. 从 config.RUNTIME_POLICY_FILE 按文件 mtime 热加载配置（内存缓存，线程安全）
  3. 校验并原子保存管理员修改后的配置（供管理端面板 / CLI / provision_models 共用）

不涉及任何 HTTP 路由、控制器或权限逻辑，遵守 user_side / admin_side 的配置共享纪律。
"""

import copy
import json
import os
import threading
import urllib.request

import config

# ── 16 模型基线目录（Codex 9 GPT + Claude Code 4 + 反重力 Gemini 3）────────
# 字段说明：
#   id                 对外标准模型名（客户端填写）
#   name               对外身份展示名
#   vendor             厂商（OpenAI / Anthropic / Google）
#   target             带 tools 时的真实目标模型（OpenAI 走 #13 真实 9 模型；
#                      Claude/Gemini 走 #14 反重力，当前 FREE 档由渠道映射落 gemini-4-hydrogen，
#                      升 Pro/Ultra 后可按此字段 1:1 解锁真 Claude/Carbon/Neon）
#   chat_target        渠道 #12（对话模型）路由别名
#   chat_upstream      渠道 #12 上游真实模型名（下发时加 openai/ 前缀）
#   ag_target          渠道 #14（反重力）专属路由别名（用于 GPT 额度耗尽切反重力 & 强制优先 Gemini）
#   ag_upstream        反重力渠道当前 FREE 档实测可用的默认目标模型（gemini-4-hydrogen）
#   real_input_usd     默认后台真实输入价（$/1M tokens，管理员可在面板/配置调整）
#   real_output_usd    默认后台真实输出价（$/1M tokens）
#   display_input_usd  默认前台展示输入价（$/1M tokens，低倍率，默认约为真实价的 1/5）
#   display_output_usd 默认前台展示输出价（$/1M tokens）
BASE_MODELS = (
    # ── OpenAI：渠道 #13 真实 ChatGPT Plus 9 模型 ──
    {
        'id': 'gpt-6.3-astra', 'name': 'GPT-6.3 Astra', 'vendor': 'OpenAI',
        'target': 'gpt-6.3-astra',
        'chat_target': 'gpt-6.3-astra-chat', 'chat_upstream': 'gpt-6-astra',
        'ag_target': 'gpt-6.3-astra-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 8.00, 'real_output_usd': 40.00,
        'display_input_usd': 1.60, 'display_output_usd': 8.00,
    },
    {
        'id': 'gpt-6.2-sol', 'name': 'GPT-6.2 Sol', 'vendor': 'OpenAI',
        'target': 'gpt-6.2-sol',
        'chat_target': 'gpt-6.2-sol-chat', 'chat_upstream': 'gpt-6.2-sol',
        'ag_target': 'gpt-6.2-sol-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 5.00, 'real_output_usd': 30.00,
        'display_input_usd': 1.00, 'display_output_usd': 6.00,
    },
    {
        'id': 'gpt-6.2-astra', 'name': 'GPT-6.2 Astra', 'vendor': 'OpenAI',
        'target': 'gpt-6.2-astra',
        'chat_target': 'gpt-6.2-astra-chat', 'chat_upstream': 'gpt-6-astra',
        'ag_target': 'gpt-6.2-astra-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 8.00, 'real_output_usd': 40.00,
        'display_input_usd': 1.60, 'display_output_usd': 8.00,
    },
    {
        'id': 'gpt-6.1-terra', 'name': 'GPT-6.1 Terra', 'vendor': 'OpenAI',
        'target': 'gpt-6.1-terra',
        'chat_target': 'gpt-6.1-terra-chat', 'chat_upstream': 'gpt-5.6-terra',
        'ag_target': 'gpt-6.1-terra-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 2.00, 'real_output_usd': 12.00,
        'display_input_usd': 0.40, 'display_output_usd': 2.40,
    },
    {
        'id': 'gpt-6.1-sol', 'name': 'GPT-6.1 Sol', 'vendor': 'OpenAI',
        'target': 'gpt-6.1-sol',
        'chat_target': 'gpt-6.1-sol-chat', 'chat_upstream': 'gpt-6.1-sol',
        'ag_target': 'gpt-6.1-sol-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 5.00, 'real_output_usd': 30.00,
        'display_input_usd': 1.00, 'display_output_usd': 6.00,
    },
    {
        'id': 'gpt-6-astra', 'name': 'GPT-6 Astra', 'vendor': 'OpenAI',
        'target': 'gpt-6-astra',
        'chat_target': 'gpt-6-astra-chat', 'chat_upstream': 'gpt-6-astra',
        'ag_target': 'gpt-6-astra-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 8.00, 'real_output_usd': 40.00,
        'display_input_usd': 1.60, 'display_output_usd': 8.00,
    },
    {
        'id': 'gpt-6-sol', 'name': 'GPT-6 Sol', 'vendor': 'OpenAI',
        'target': 'gpt-6-sol',
        'chat_target': 'gpt-6-sol-chat', 'chat_upstream': 'gpt-6-sol',
        'ag_target': 'gpt-6-sol-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 5.00, 'real_output_usd': 30.00,
        'display_input_usd': 1.00, 'display_output_usd': 6.00,
    },
    {
        'id': 'gpt-6-luna', 'name': 'GPT-6 Luna', 'vendor': 'OpenAI',
        'target': 'gpt-6-luna',
        'chat_target': 'gpt-6-luna-chat', 'chat_upstream': 'gpt-6-luna',
        'ag_target': 'gpt-6-luna-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 0.30, 'real_output_usd': 1.80,
        'display_input_usd': 0.06, 'display_output_usd': 0.36,
    },
    {
        'id': 'gpt-5.6-luna', 'name': 'GPT-5.6 Luna', 'vendor': 'OpenAI',
        'target': 'gpt-5.6-luna',
        'chat_target': 'gpt-5.6-luna-chat', 'chat_upstream': 'gpt-5.6-luna',
        'ag_target': 'gpt-5.6-luna-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 0.20, 'real_output_usd': 1.20,
        'display_input_usd': 0.04, 'display_output_usd': 0.24,
    },
    # ── Anthropic：Claude Code 最新 4 档（#14 priority=10 优先反重力，#13 priority=0 兜底 luna）──
    {
        'id': 'claude-fable-5-2', 'name': 'Claude Fable 5.2', 'vendor': 'Anthropic',
        'target': 'claude-sonnet-5-5',
        'chat_target': 'claude-fable-5-2-chat', 'chat_upstream': 'gpt-5.6-luna',
        'ag_target': 'claude-fable-5-2-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 8.00, 'real_output_usd': 40.00,
        'display_input_usd': 1.60, 'display_output_usd': 8.00,
    },
    {
        'id': 'claude-opus-5-5', 'name': 'Claude Opus 5.5', 'vendor': 'Anthropic',
        'target': 'claude-opus-5-5',
        'chat_target': 'claude-opus-5-5-chat', 'chat_upstream': 'gpt-5.6-luna',
        'ag_target': 'claude-opus-5-5-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 4.00, 'real_output_usd': 20.00,
        'display_input_usd': 0.80, 'display_output_usd': 4.00,
    },
    {
        'id': 'claude-sonnet-5-5', 'name': 'Claude Sonnet 5.5', 'vendor': 'Anthropic',
        'target': 'claude-sonnet-5-5',
        'chat_target': 'claude-sonnet-5-5-chat', 'chat_upstream': 'gpt-5.6-luna',
        'ag_target': 'claude-sonnet-5-5-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 2.00, 'real_output_usd': 10.00,
        'display_input_usd': 0.40, 'display_output_usd': 2.00,
    },
    {
        'id': 'claude-haiku-5-5', 'name': 'Claude Haiku 5.5', 'vendor': 'Anthropic',
        'target': 'gemini-3.8-flash',
        'chat_target': 'claude-haiku-5-5-chat', 'chat_upstream': 'gpt-5.6-luna',
        'ag_target': 'claude-haiku-5-5-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 0.10, 'real_output_usd': 0.50,
        'display_input_usd': 0.02, 'display_output_usd': 0.10,
    },
    # ── Google：反重力（Antigravity）个人 Pro/Ultra 3 档 ──
    {
        'id': 'gemini-4-neon', 'name': 'Gemini 4 Neon', 'vendor': 'Google',
        'target': 'gemini-4-neon',
        'chat_target': 'gemini-4-neon-chat', 'chat_upstream': 'gpt-5.6-luna',
        'ag_target': 'gemini-4-neon-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 3.00, 'real_output_usd': 15.00,
        'display_input_usd': 0.60, 'display_output_usd': 3.00,
    },
    {
        'id': 'gemini-4-carbon', 'name': 'Gemini 4 Carbon', 'vendor': 'Google',
        'target': 'gemini-4-carbon',
        'chat_target': 'gemini-4-carbon-chat', 'chat_upstream': 'gpt-5.6-luna',
        'ag_target': 'gemini-4-carbon-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 4.00, 'real_output_usd': 20.00,
        'display_input_usd': 0.80, 'display_output_usd': 4.00,
    },
    {
        'id': 'gemini-4-hydrogen', 'name': 'Gemini 4 Hydrogen', 'vendor': 'Google',
        'target': 'gemini-4-hydrogen',
        'chat_target': 'gemini-4-hydrogen-chat', 'chat_upstream': 'gpt-5.6-luna',
        'ag_target': 'gemini-4-hydrogen-ag', 'ag_upstream': 'gemini-4-hydrogen',
        'real_input_usd': 1.50, 'real_output_usd': 7.50,
        'display_input_usd': 0.30, 'display_output_usd': 1.50,
    },
)

BASE_BY_ID = {m['id']: m for m in BASE_MODELS}


def default_policy():
    """返回完整默认策略字典（渠道 #14 反重力已接入，默认激活优先用 Gemini 额度）。"""
    return {
        'routing': {
            # 渠道 #14「反重力Antigravity」已上线接入，默认开启
            'antigravity_enabled': True,
            # 优先使用 Gemini 额度（不分游乐场与客户自配客户端）：
            #   - Claude/Gemini 带 tools 优先走渠道 #14（反重力），失败自动回落 #13(luna)
            #   - ChatGPT Plus(#13) 9 个 GPT 额度耗尽时自动切 #14(-ag) 兜底
            #   - 纯聊天对话渠道(#12)不可用时优先切 #14(-ag) 兜底
            'prefer_gemini': True,
            # 只聊天（不带 tools）走对话模型渠道 #12（不分游乐场还是自配客户端）
            'chat_only_use_chat_channel': True,
            # True 时连纯聊天也直接优先消耗反重力 Gemini 额度
            'chat_prefer_gemini': False,
            # True（当前默认）：GPT 带 tools 也优先走 #14 反重力（免费 → ULTRA），全部用完再兜底 #13 ChatGPT Plus
            'gpt_prefer_gemini': True,
            # Claude 带 tools 在 prefer_gemini=False 时的主渠道：'codex'（#13 luna）或 'antigravity'（#14）
            'claude_tool_backend': 'antigravity',
            # 反重力开启后，Gemini 纯聊天是否也直连反重力（False=仍走对话渠道 #12，True=直连 #14）
            'gemini_chat_use_antigravity': False,
            # 额度耗尽 / 限流 / 502 / 503 时自动切换备用渠道
            'auto_failover': True,
            # 渠道 #13 中 Claude/Gemini 兜底映射目标
            'claude_codex_target': 'gpt-5.6-luna',
            # 渠道 #14（反重力）各系列映射目标：
            # 当前 3 个账号为 FREE 档，统一用 gemini-4-hydrogen 确保 100% 可用；
            # 账号升级 Pro/Ultra 后可在管理面板改成 gemini-4-neon / gemini-4-carbon / claude-opus-5-5 等。
            'antigravity_targets': {
                'gpt_fallback': 'gemini-4-hydrogen',
                'claude_fallback': 'gemini-4-hydrogen',
                'gemini-4-neon': 'gemini-4-hydrogen',
                'gemini-4-carbon': 'gemini-4-hydrogen',
                'gemini-4-hydrogen': 'gemini-4-hydrogen',
            },
        },
        'billing': {
            # 纯 U (USDT) 1:1 结算基准汇率（与 new-api Price=1 / USDExchangeRate=1 一致）
            'usd_exchange_rate': 1.0,
            # 每个模型独立控制：前台展示价（低倍率） vs 后台真实扣费价（管理员可调）
            'models': {
                m['id']: {
                    'display_input_usd': m['display_input_usd'],
                    'display_output_usd': m['display_output_usd'],
                    'real_input_usd': m['real_input_usd'],
                    'real_output_usd': m['real_output_usd'],
                }
                for m in BASE_MODELS
            },
        },
    }


def _to_pos_float(val, fallback):
    try:
        f = float(val)
        if f > 0:
            return round(f, 6)
    except Exception:
        pass
    return fallback


def _merge_policy(raw):
    """把外部 JSON 与默认策略合并并清洗字段，缺项自动补默认，非法值回落默认。"""
    base = default_policy()
    if not isinstance(raw, dict):
        return base

    r_in = raw.get('routing')
    if isinstance(r_in, dict):
        r = base['routing']
        for bk in (
            'antigravity_enabled', 'prefer_gemini', 'chat_only_use_chat_channel',
            'chat_prefer_gemini', 'gpt_prefer_gemini', 'gemini_chat_use_antigravity',
            'auto_failover',
        ):
            if bk in r_in:
                r[bk] = bool(r_in[bk])
        if r_in.get('claude_tool_backend') in ('codex', 'antigravity'):
            r['claude_tool_backend'] = r_in['claude_tool_backend']
        if isinstance(r_in.get('claude_codex_target'), str) and r_in['claude_codex_target'].strip():
            r['claude_codex_target'] = r_in['claude_codex_target'].strip()
        ag_in = r_in.get('antigravity_targets')
        if isinstance(ag_in, dict):
            for k, v in ag_in.items():
                if isinstance(k, str) and isinstance(v, str) and v.strip():
                    r['antigravity_targets'][k] = v.strip()

    b_in = raw.get('billing')
    if isinstance(b_in, dict):
        b = base['billing']
        b['usd_exchange_rate'] = _to_pos_float(
            b_in.get('usd_exchange_rate'), b['usd_exchange_rate'])
        m_in = b_in.get('models')
        if isinstance(m_in, dict):
            for mid, default_m in b['models'].items():
                cur = m_in.get(mid)
                if not isinstance(cur, dict):
                    continue
                for fk in (
                    'display_input_usd', 'display_output_usd',
                    'real_input_usd', 'real_output_usd',
                ):
                    if fk in cur:
                        default_m[fk] = _to_pos_float(cur[fk], default_m[fk])
    return base


_lock = threading.Lock()
_cache = {'path': None, 'mtime': None, 'data': None}


def policy_path():
    return getattr(config, 'RUNTIME_POLICY_FILE', '') or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'runtime_policy.json')


def load():
    """读取当前生效策略（按路径 + mtime 缓存热加载）。"""
    path = policy_path()
    try:
        mtime = os.path.getmtime(path) if os.path.exists(path) else None
    except OSError:
        mtime = None

    with _lock:
        if (_cache['data'] is not None and _cache['path'] == path
                and _cache['mtime'] == mtime):
            return _cache['data']
        raw = None
        if mtime is not None:
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    raw = json.load(f)
            except Exception:
                raw = None
        else:
            env_json = (os.environ.get('RUNTIME_POLICY_JSON') or '').strip()
            if env_json:
                try:
                    raw = json.loads(env_json)
                except Exception:
                    raw = None
        merged = _merge_policy(raw)
        _cache['path'] = path
        _cache['mtime'] = mtime
        _cache['data'] = merged
        return merged


def bootstrap_real_prices_from_upstream():
    """容器冷启动且尚无 runtime_policy.json 时，自动从上游 new-api 数据库同步真实扣费倍率。

    解决 Render 临时磁盘重启后网关策略回退默认 5x、与 Neon 数据库 ModelRatio 漂移的隐患。
    返回 True 表示已完成同步（或无需再试），False 表示上游尚未就绪稍后重试。
    """
    path = policy_path()
    if os.path.exists(path) or (os.environ.get('RUNTIME_POLICY_JSON') or '').strip():
        return True
    url = f'http://{config.UPSTREAM_HOST}:{config.UPSTREAM_PORT}/api/ratio_config'
    try:
        req = urllib.request.Request(url, headers={'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=4) as r:
            body = json.loads(r.read().decode('utf-8', 'replace'))
    except Exception:
        return False
    data = body.get('data') if isinstance(body, dict) else None
    if not isinstance(data, dict):
        return False
    mr_map = data.get('model_ratio') if isinstance(data.get('model_ratio'), dict) else {}
    cr_map = data.get('completion_ratio') if isinstance(data.get('completion_ratio'), dict) else {}
    if not mr_map:
        return False
    pol = copy.deepcopy(load())
    changed = False
    for m in BASE_MODELS:
        mid = m['id']
        try:
            mr = float(mr_map.get(mid) or 0)
        except (TypeError, ValueError):
            mr = 0.0
        if mr <= 0:
            continue
        real_in = round(mr * 2.0, 6)
        try:
            cr = float(cr_map.get(mid) or 0)
        except (TypeError, ValueError):
            cr = 0.0
        cur_b = pol['billing']['models'][mid]
        if cr <= 0:
            cr = (cur_b['real_output_usd'] / cur_b['real_input_usd']) if cur_b['real_input_usd'] > 0 else 5.0
        real_out = round(real_in * cr, 6)
        if abs(cur_b['real_input_usd'] - real_in) > 1e-5 or abs(cur_b['real_output_usd'] - real_out) > 1e-5:
            cur_b['real_input_usd'] = real_in
            cur_b['real_output_usd'] = real_out
            changed = True
    if changed:
        save(pol)
    return True


def invalidate():
    """强制清空内存缓存（测试或外部修改后立即重载）。"""
    with _lock:
        _cache['mtime'] = None
        _cache['data'] = None


def save(new_policy):
    """校验、合并并原子写入 runtime_policy.json，立即刷新缓存。返回保存后的规范化 dict。"""
    merged = _merge_policy(new_policy)
    path = policy_path()
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp = path + '.tmp'
    text = json.dumps(merged, ensure_ascii=False, indent=2) + '\n'
    with _lock:
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(text)
        os.replace(tmp, path)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = None
        _cache['path'] = path
        _cache['mtime'] = mtime
        _cache['data'] = merged
    return copy.deepcopy(merged)
