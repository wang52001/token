"""gateway/user_side/codex_setup.py - 用户端「客户端快速接入中心」（国产 + 主流工具一键配置）

为客户接入国产与主流 AI 客户端提供开箱即用的一键命令、配置文件下载与模型目录：
  - GET /connect                       : 客户端快速接入中心页面（WorkBuddy / Cherry Studio / Trae / Cline / Codex / Claude Code / 通用 API）
  - GET /codex                         : 同页兼容入口（默认切到 Codex 标签）
  - GET /connect/workbuddy-models.json : WorkBuddy 标准 models.json 模板（16 模型，name==id 无重复冒号）
  - GET /codex/models.json             : OpenAI Codex 标准 ModelInfo models.json（16 模型）
  - GET /connect/codex-models.json     : 同上别名
  - GET /codex/config.toml             : OpenAI Codex 标准 config.toml（wire_api = "responses" + model_catalog_json）
  - GET /connect/codex-config.toml     : 同上别名

安全纪律：
  - 仅挂载在用户端（user_side），与 admin_side 零耦合
  - 仅输出客户可见的 16 个展示模型与前台展示价，绝不泄露任何上游真实模型/渠道/后台倍率
  - 客户在页面里填入的 API Key 仅在浏览器本地内存拼装命令/文件，不发往服务端
"""

import json
from urllib.parse import parse_qs, urlparse

import config
from . import model_policy as policy

CONNECT_PREFIXES = ('/connect', '/codex')
CODEX_PREFIX = '/codex'  # 保留既有常量名兼容

_MODEL_META = {
    'gpt-6.3-astra':     (272000, 32768, 'OpenAI 旗舰通用与高难编程模型'),
    'gpt-6.2-sol':       (272000, 32768, 'OpenAI 均衡主力开发模型'),
    'gpt-6.2-astra':     (272000, 32768, 'OpenAI 高阶推理与复杂架构模型'),
    'gpt-6.1-terra':     (272000, 32768, 'OpenAI 轻量高性价比工程模型'),
    'gpt-6.1-sol':       (272000, 32768, 'OpenAI 稳定主力编程模型'),
    'gpt-6-astra':       (272000, 32768, 'OpenAI 深度推理与长任务模型'),
    'gpt-6-sol':         (272000, 32768, 'OpenAI 常规工程开发模型'),
    'gpt-6-luna':        (272000, 32768, 'OpenAI 极速低价高频交互模型'),
    'gpt-5.6-luna':      (272000, 32768, 'OpenAI 超轻极速工具调用模型'),
    'claude-fable-5-2':  (200000, 16384, 'Anthropic 旗舰复杂推理与代码重构模型'),
    'claude-opus-5-5':   (200000, 16384, 'Anthropic 高阶软件工程主力模型'),
    'claude-sonnet-5-5': (200000, 16384, 'Anthropic 速度与质量均衡编码模型'),
    'claude-haiku-5-5':  (200000, 16384, 'Anthropic 极速轻量日常辅助模型'),
    'gemini-4-neon':     (1000000, 32768, 'Google 超长上下文与多模态旗舰模型'),
    'gemini-4-carbon':   (1000000, 32768, 'Google 深度思考与复杂分析旗舰模型'),
    'gemini-4-hydrogen': (1000000, 32768, 'Google 极速大上下文高性价比模型'),
}

_REASONING_LEVELS = [
    {'effort': 'low', 'description': 'Fast responses with lighter reasoning'},
    {'effort': 'medium', 'description': 'Balances speed and reasoning depth'},
    {'effort': 'high', 'description': 'Deep reasoning for complex engineering tasks'},
]


def build_models_catalog():
    """生成符合 openai/codex ModelInfo 规范的 models.json 结构（16 个对外模型）。"""
    items = []
    for idx, m in enumerate(policy.all_models()):
        mid = m['id']
        ctx, _, desc = _MODEL_META.get(mid, (200000, 16384, f"{m['vendor']} {m['name']}"))
        items.append({
            'slug': mid,
            'display_name': m['name'],
            'description': desc,
            'visibility': 'list',
            'supported_in_api': True,
            'priority': idx,
            'context_window': ctx,
            'truncation_policy': {'mode': 'tokens', 'limit': min(ctx, 128000)},
            'shell_type': 'shell_command',
            'base_instructions': 'You are a helpful coding assistant.',
            'supports_tools': True,
            'supports_parallel_tool_calls': True,
            'supports_reasoning_summaries': False,
            'default_reasoning_level': 'medium',
            'supported_reasoning_levels': _REASONING_LEVELS,
            'input_modalities': ['text', 'image'],
        })
    return {'models': items}


def build_workbuddy_models(api_key='sk-替换为你的API密钥'):
    """生成符合腾讯 WorkBuddy 规范的 ~/.workbuddy/models.json（16 个对外模型，name==id 无冒号）。"""
    chat_url = config.USER_PUBLIC_ORIGIN.rstrip('/') + '/v1/chat/completions'
    items = []
    for m in policy.all_models():
        mid = m['id']
        max_in, max_out, _ = _MODEL_META.get(mid, (200000, 16384, ''))
        items.append({
            'id': mid,
            'name': mid,
            'vendor': m['vendor'],
            'url': chat_url,
            'apiKey': api_key,
            'maxInputTokens': max_in,
            'maxOutputTokens': max_out,
            'supportsToolCall': True,
            'supportsImages': True,
            'supportsReasoning': True,
            'disabled': False,
        })
    return items


def build_config_toml(os_kind='win', default_model='gpt-6.3-astra', catalog_path=None):
    """生成 Codex ~/.codex/config.toml 内容（不包含用户密钥，通过环境变量读取）。"""
    mid = policy.normalize(default_model) or 'gpt-6.3-astra'
    base_url = config.USER_PUBLIC_ORIGIN.rstrip('/') + '/v1'
    if not catalog_path:
        catalog_path = 'C:/Users/<你的用户名>/.codex/models.json' if os_kind == 'win' else '~/.codex/models.json'
    target_hint = '%USERPROFILE%\\.codex\\config.toml' if os_kind == 'win' else '~/.codex/config.toml'
    return (
        f'# Codex 配置文件（放到 {target_hint}）\n'
        f'model_provider = "relay"\n'
        f'model = "{mid}"\n'
        f'model_reasoning_effort = "medium"\n'
        f'model_catalog_json = "{catalog_path}"\n'
        '\n'
        '[model_providers.relay]\n'
        'name = "AI Relay"\n'
        f'base_url = "{base_url}"\n'
        'wire_api = "responses"\n'
        'env_key = "OPENAI_API_KEY"\n'
    )


def _send(handler, status, ctype, body_bytes, filename=None):
    handler.send_response(status)
    handler.send_header('Content-Type', ctype)
    handler.send_header('Content-Length', str(len(body_bytes)))
    handler.send_header('Cache-Control', 'no-store')
    if filename:
        handler.send_header('Content-Disposition', f'attachment; filename="{filename}"')
    handler.end_headers()
    handler.wfile.write(body_bytes)


def _render_page(default_tool='workbuddy'):
    origin = config.USER_PUBLIC_ORIGIN.rstrip('/')
    models_data = []
    for m in policy.all_models():
        mid = m['id']
        d_in, d_out = policy.display_prices(mid)
        max_in, max_out, desc = _MODEL_META.get(mid, (200000, 16384, ''))
        models_data.append({
            'id': mid, 'name': m['name'], 'vendor': m['vendor'],
            'in_usd': d_in, 'out_usd': d_out, 'ctx': max_in, 'max_out': max_out, 'desc': desc,
        })
    models_json = json.dumps(models_data, ensure_ascii=False)
    codex_catalog_text = json.dumps(build_models_catalog(), ensure_ascii=False, indent=2)

    html = f"""<!doctype html>
<html lang="zh-CN" class="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>客户端快速接入 · New API</title>
<style>
  :root{{
    --bg:#121212;--sidebar:#141414;--surface:#181818;--surface-2:#1f1f1f;
    --input:#121212;--border:#262626;--border-strong:#343434;
    --fg:#f3f3f3;--fg-soft:#d4d4d4;--muted:#8c8c8c;--pri:#1d74d8;--pri-hover:#1762ba;
  }}
  *{{box-sizing:border-box}}
  html,body{{margin:0;padding:0;min-height:100%;background:var(--bg);color:var(--fg);
    font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
    -webkit-font-smoothing:antialiased}}
  a{{color:inherit;text-decoration:none}}
  .topbar{{position:sticky;top:0;z-index:20;height:48px;background:var(--sidebar);
    border-bottom:1px solid var(--border);display:flex;align-items:center;
    justify-content:space-between;padding:0 18px;gap:16px}}
  .brand{{display:flex;align-items:center;gap:10px;font-weight:600;font-size:15px}}
  .brand-dot{{width:18px;height:18px;border-radius:50%;
    background:conic-gradient(from 180deg,#38bdf8,#a855f7,#ec4899,#38bdf8);
    display:inline-flex;align-items:center;justify-content:center}}
  .brand-dot::after{{content:"";width:9px;height:9px;border-radius:50%;background:var(--sidebar)}}
  .top-links{{display:flex;align-items:center;gap:18px;font-size:13px;color:var(--muted)}}
  .top-links a:hover,.top-links a.active{{color:var(--fg)}}
  .shell{{display:flex;min-height:calc(100vh - 48px)}}
  .sidebar{{width:212px;flex-shrink:0;background:var(--sidebar);border-right:1px solid var(--border);padding:8px}}
  .sb-hd{{font-size:12px;font-weight:500;color:var(--muted);padding:6px 10px 4px}}
  .sb-item{{display:flex;align-items:center;gap:10px;padding:7px 10px;border-radius:6px;
    font-size:14px;color:var(--fg-soft);transition:background .15s,color .15s;white-space:nowrap}}
  .sb-item:hover{{background:var(--surface-2);color:#fff}}
  .sb-item.active{{background:#252525;color:#fff;font-weight:500}}
  .sb-item svg{{width:16px;height:16px;flex-shrink:0;opacity:.85}}
  .main{{flex:1;min-width:0;padding:24px 28px 48px;max-width:1240px}}
  .page-hd{{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:18px}}
  .page-hd h1{{margin:0;font-size:20px;font-weight:600}}
  .page-sub{{color:var(--muted);font-size:13px;margin-top:4px}}
  .card{{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:16px 18px;margin-bottom:16px}}
  .card h2{{margin:0 0 10px;font-size:15px;font-weight:600;display:flex;align-items:center;gap:8px}}
  .card h3{{margin:14px 0 6px;font-size:13.5px;font-weight:600;color:var(--fg)}}
  .row{{display:flex;gap:8px;flex-wrap:wrap;align-items:center}}
  .grid3{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}}
  label.fld{{display:flex;flex-direction:column;gap:6px;font-size:12.5px;color:var(--muted)}}
  input[type=text],select{{height:34px;background:var(--input);color:var(--fg);
    border:1px solid var(--border-strong);border-radius:6px;padding:0 10px;font-size:13px;outline:none;width:100%}}
  input:focus,select:focus{{border-color:#3b82f6}}

  /* 工具切换标签栏 */
  .tool-tabs{{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:16px;padding-bottom:12px;border-bottom:1px solid var(--border)}}
  .tool-tab{{display:inline-flex;align-items:center;gap:6px;height:34px;padding:0 13px;border-radius:7px;
    border:1px solid var(--border);background:#141414;color:var(--fg-soft);font-size:13px;font-weight:500;cursor:pointer;
    transition:all .15s}}
  .tool-tab:hover{{background:#1f1f1f;color:#fff;border-color:var(--border-strong)}}
  .tool-tab.active{{background:#252525;color:#fff;border-color:#444}}
  .tool-tag{{font-size:10.5px;padding:1px 6px;border-radius:999px;background:rgba(34,197,94,.14);color:#86efac}}

  .os-tabs{{display:inline-flex;background:#121212;border:1px solid var(--border);border-radius:7px;padding:2px;gap:2px}}
  .os-tab{{border:none;background:transparent;color:var(--muted);padding:5px 12px;border-radius:5px;
    font-size:12.5px;font-weight:500;cursor:pointer}}
  .os-tab.active{{background:#262626;color:#fff}}

  .btn{{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:32px;padding:0 12px;
    border-radius:6px;border:1px solid var(--border-strong);background:var(--surface-2);color:var(--fg);
    font-size:12.5px;font-weight:500;cursor:pointer;white-space:nowrap}}
  .btn:hover{{background:#2a2a2a;border-color:#444}}
  .btn.pri{{background:var(--pri);border-color:var(--pri);color:#fff}}
  .btn.pri:hover{{background:var(--pri-hover)}}
  .btn.sm{{height:26px;padding:0 9px;font-size:12px}}

  .kv-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px;margin:10px 0}}
  .kv{{background:#121212;border:1px solid var(--border);border-radius:8px;padding:10px 12px;
    display:flex;justify-content:space-between;align-items:center;gap:8px}}
  .kv .k{{font-size:11.5px;color:var(--muted)}}
  .kv .v{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px;color:var(--fg);word-break:break-all;margin-top:2px}}

  pre{{margin:10px 0 0;background:#101010;border:1px solid var(--border);border-radius:8px;
    padding:12px 14px;overflow-x:auto;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;
    font-size:12.5px;line-height:1.6;color:#e5e5e5}}
  .tiny{{font-size:12px;color:var(--muted);margin-top:6px;line-height:1.6}}
  .pane{{display:none}}
  .pane.active{{display:block}}
  .steps{{margin:8px 0 0;padding-left:18px;color:var(--fg-soft);font-size:13px;line-height:1.8}}
  .steps code{{background:#121212;border:1px solid var(--border);padding:1px 5px;border-radius:4px;
    font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;color:#93c5fd}}

  .toast{{position:fixed;right:20px;bottom:20px;background:#181818;border:1px solid rgba(34,197,94,.45);
    color:#86efac;padding:9px 14px;border-radius:8px;font-size:13px;display:none;z-index:50}}
  .tbl-wrap{{border:1px solid var(--border);border-radius:8px;overflow-x:auto}}
  table{{width:100%;border-collapse:collapse;font-size:13px}}
  th,td{{border-bottom:1px solid var(--border);padding:9px 12px;text-align:left;vertical-align:middle}}
  tbody tr:last-child td{{border-bottom:none}}
  th{{color:var(--muted);font-weight:500;font-size:12px;background:#161616}}
  tbody tr:hover td{{background:var(--surface-2)}}
  .badge{{display:inline-flex;padding:2px 7px;border-radius:999px;font-size:11px;font-weight:500;border:1px solid transparent}}
  .b-openai{{background:rgba(56,189,248,.1);color:#7dd3fc;border-color:rgba(56,189,248,.22)}}
  .b-anthropic{{background:rgba(245,158,11,.1);color:#fcd34d;border-color:rgba(245,158,11,.22)}}
  .b-google{{background:rgba(34,197,94,.1);color:#86efac;border-color:rgba(34,197,94,.22)}}
  .mono{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px}}
  @media (max-width:860px){{.shell{{flex-direction:column}}.sidebar{{width:100%;border-right:none;border-bottom:1px solid var(--border);display:flex;gap:6px;overflow-x:auto}}.sb-hd{{display:none}}.main{{padding:16px}}}}
</style>
</head>
<body>
<header class="topbar">
  <a class="brand" href="/"><span class="brand-dot"></span><span>New API</span></a>
  <nav class="top-links">
    <a href="/">主页</a>
    <a href="/dashboard">控制台</a>
    <a href="/pricing">定价</a>
    <a href="/connect" class="active">快速接入</a>
  </nav>
</header>
<div class="shell">
  <aside class="sidebar">
    <div class="sb-hd">快速导航</div>
    <a class="sb-item" href="/dashboard"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg><span>概览</span></a>
    <a class="sb-item" href="/playground"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M10 2v7.527a2 2 0 0 1-.211.896L4.72 20.55a1 1 0 0 0 .9 1.45h12.76a1 1 0 0 0 .9-1.45l-5.069-10.127A2 2 0 0 1 14 9.527V2"/><path d="M8.5 2h7"/></svg><span>游乐场</span></a>
    <a class="sb-item" href="/keys"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/></svg><span>API 密钥</span></a>
    <a class="sb-item active" href="/connect"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg><span>快速接入</span></a>
    <a class="sb-item" href="/usage-logs"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg><span>使用日志</span></a>
    <a class="sb-item" href="/wallet"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M21 12V7H5a2 2 0 0 1 0-4h14v4"/><path d="M3 5v14a2 2 0 0 0 2 2h16v-5"/></svg><span>钱包</span></a>
    <a class="sb-item" href="/pricing"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg><span>模型定价</span></a>
    <a class="sb-item" href="/security"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg><span>安全与访问</span></a>
  </aside>

  <main class="main">
    <div class="page-hd">
      <div>
        <h1>客户端快速接入助手</h1>
        <div class="page-sub">贴一次 API 密钥，一键生成 WorkBuddy、Cherry Studio、Trae / Cline、Codex、Claude Code 等国产与主流工具配置（全部 16 个模型即刻可用）</div>
      </div>
      <div class="row">
        <a class="btn pri" href="/keys">去复制 / 创建 API 密钥 →</a>
      </div>
    </div>

    <!-- 全局参数 -->
    <div class="card">
      <h2>填写配置参数（仅在本地浏览器生成命令，绝不上传你的密钥）</h2>
      <div class="grid3">
        <label class="fld">
          <span>你的 API 密钥（从左侧「API 密钥」页复制）</span>
          <input type="text" id="inpKey" placeholder="sk-xxxxxxxxxxxxxxxxxxxxxxxx（可先留空预览）">
        </label>
        <label class="fld">
          <span>默认首选模型</span>
          <select id="selModel"></select>
        </label>
        <label class="fld">
          <span>当前操作系统</span>
          <div class="os-tabs" id="osTabs">
            <button class="os-tab active" data-os="win">Windows (PowerShell)</button>
            <button class="os-tab" data-os="unix">macOS / Linux</button>
          </div>
        </label>
      </div>
    </div>

    <!-- 工具标签页 -->
    <div class="card">
      <div class="tool-tabs" id="toolTabs">
        <button class="tool-tab" data-tool="workbuddy">WorkBuddy <span class="tool-tag">国产推荐</span></button>
        <button class="tool-tab" data-tool="cherry">Cherry Studio <span class="tool-tag">国产</span></button>
        <button class="tool-tab" data-tool="ide">Trae / 灵码 / Cline / Cursor</button>
        <button class="tool-tab" data-tool="codex">Codex (CLI / 插件)</button>
        <button class="tool-tab" data-tool="claude">Claude Code</button>
        <button class="tool-tab" data-tool="api">ChatBox / 通用 API</button>
      </div>

      <!-- 1. WorkBuddy -->
      <div class="pane" data-pane="workbuddy">
        <div class="row" style="justify-content:space-between">
          <h2 style="margin:0">腾讯 WorkBuddy 一键导入全部 16 个模型</h2>
          <div class="row">
            <button class="btn pri" id="btnCopyWbCmd">一键复制终端命令</button>
            <button class="btn" id="btnDlWbJson">下载 models.json（已含密钥）</button>
            <button class="btn" id="btnCopyWbJson">复制 JSON</button>
          </div>
        </div>
        <div class="tiny">复制下方命令粘贴到终端回车，自动写入 <code>~/.workbuddy/models.json</code>，包含全部 16 个模型（自动开启工具调用 / 识图 / 推理能力）。<b>WorkBuddy 会在 1 秒内自动热加载生效，无需重启</b>，直接在输入框下方模型下拉框切换即可使用！</div>
        <pre id="preWbCmd"></pre>
        <h3>或者手动放文件：</h3>
        <ol class="steps">
          <li>点右上角「下载 models.json（已含密钥）」；</li>
          <li>把下载的文件覆盖放到 <code>%USERPROFILE%\\.workbuddy\\models.json</code>（Windows）或 <code>~/.workbuddy/models.json</code>（macOS/Linux）；</li>
          <li>切回 WorkBuddy 点开模型下拉框，16 个模型立即全部出现（支持做 Word/Excel、改代码、调工具）。</li>
        </ol>
      </div>

      <!-- 2. Cherry Studio -->
      <div class="pane" data-pane="cherry">
        <h2 style="margin:0 0 8px">Cherry Studio（国产全能桌面客户端 · 支持 MCP 工具）</h2>
        <div class="kv-grid">
          <div class="kv"><div><div class="k">提供商类型</div><div class="v">OpenAI（或自定义 OpenAI 兼容）</div></div></div>
          <div class="kv"><div><div class="k">API 地址（Base URL）</div><div class="v" id="kvOpenaiUrl">{origin}/v1</div></div><button class="btn sm" data-copy-val="{origin}/v1">复制</button></div>
          <div class="kv"><div><div class="k">API 密钥</div><div class="v" id="kvKeyCherry">sk-替换为你的API密钥</div></div><button class="btn sm" id="btnCopyKeyCherry">复制</button></div>
        </div>
        <ol class="steps">
          <li>打开 Cherry Studio 左下角 <b>设置 → 模型服务 → 添加自定义服务商</b>，类型选 <code>OpenAI</code>；</li>
          <li>粘贴上方 <b>API 地址</b>（<code>{origin}/v1</code>）与 <b>API 密钥</b>；</li>
          <li>点击 <b>「管理」→「获取 / 刷新模型」</b>，会自动拉取并显示我们支持的全部 16 个模型，勾选需要用的即可；</li>
          <li>如需做 Word / 查本地文件，在 Cherry Studio 开启任意 MCP 工具即可自动走工具调用链路。</li>
        </ol>
      </div>

      <!-- 3. 国产/主流 AI IDE -->
      <div class="pane" data-pane="ide">
        <h2 style="margin:0 0 8px">Trae / 通义灵码 / 豆包 MarsCode / Cline / Roo Code / Cursor</h2>
        <div class="kv-grid">
          <div class="kv"><div><div class="k">OpenAI 兼容接口（Base URL）</div><div class="v">{origin}/v1</div></div><button class="btn sm" data-copy-val="{origin}/v1">复制</button></div>
          <div class="kv"><div><div class="k">Anthropic 兼容接口（Base URL）</div><div class="v">{origin}</div></div><button class="btn sm" data-copy-val="{origin}">复制</button></div>
          <div class="kv"><div><div class="k">推荐模型 ID</div><div class="v" id="kvIdeModel">gpt-6.3-astra</div></div><button class="btn sm" id="btnCopyIdeModel">复制</button></div>
        </div>
        <ol class="steps">
          <li><b>Trae（字节国产 IDE）</b>：设置 → 模型 → 添加自定义模型 → 服务商选 <code>OpenAI 兼容</code>，填入 Base URL <code>{origin}/v1</code>、API Key 和下方任意模型 ID；</li>
          <li><b>Cline / Roo Code（VS Code 插件）</b>：API Provider 选 <code>OpenAI Compatible</code>，填入 Base URL <code>{origin}/v1</code>、API Key，点击刷新或在下方模型表一键复制模型 ID；</li>
          <li><b>Cursor</b>：Settings → Models → 打开 <code>Override OpenAI Base URL</code> 填 <code>{origin}/v1</code>，填入 API Key 并添加下方任意模型 ID。</li>
        </ol>
      </div>

      <!-- 4. Codex -->
      <div class="pane" data-pane="codex">
        <div class="row" style="justify-content:space-between">
          <h2 style="margin:0">OpenAI Codex（CLI / 桌面端 / VS Code 插件 · 显示全部 16 模型）</h2>
          <div class="row">
            <button class="btn pri" id="btnCopyCodexCmd">一键复制终端命令</button>
            <a class="btn" href="/codex/models.json?download=1">下载 models.json</a>
            <a class="btn" id="btnDlToml" href="/codex/config.toml?os=win&download=1">下载 config.toml</a>
          </div>
        </div>
        <div class="tiny">Codex 默认只显示内置 GPT，运行下方命令自动写入 <code>models.json</code> 与 <code>config.toml</code>（<code>wire_api = "responses"</code> + <code>model_catalog_json</code>）后，重启 Codex 输入 <code>/model</code> 即可看到并自由切换全部 16 个模型！</div>
        <pre id="preCodexCmd"></pre>
      </div>

      <!-- 5. Claude Code -->
      <div class="pane" data-pane="claude">
        <div class="row" style="justify-content:space-between">
          <h2 style="margin:0">Claude Code 一键配置命令</h2>
          <button class="btn pri" id="btnCopyCcCmd">一键复制命令</button>
        </div>
        <div class="tiny">原生支持 Anthropic <code>/v1/messages</code> 协议与 <code>opus</code> / <code>sonnet</code> / <code>haiku</code> / <code>fable</code> 短别名，直接粘贴到终端回车即可启动使用。</div>
        <pre id="preCcCmd"></pre>
      </div>

      <!-- 6. ChatBox / 通用 API -->
      <div class="pane" data-pane="api">
        <h2 style="margin:0 0 8px">ChatBox / LobeChat / Open WebUI / 通用 API 端点</h2>
        <div class="kv-grid">
          <div class="kv"><div><div class="k">OpenAI Chat / Responses</div><div class="v">{origin}/v1</div></div><button class="btn sm" data-copy-val="{origin}/v1">复制</button></div>
          <div class="kv"><div><div class="k">Anthropic Messages</div><div class="v">{origin}/v1/messages</div></div><button class="btn sm" data-copy-val="{origin}/v1/messages">复制</button></div>
          <div class="kv"><div><div class="k">Google Gemini 原生</div><div class="v">{origin}/v1beta</div></div><button class="btn sm" data-copy-val="{origin}/v1beta">复制</button></div>
        </div>
        <div class="row" style="justify-content:space-between;margin-top:8px">
          <h3 style="margin:0">一行命令快速测试连通性（curl）</h3>
          <button class="btn sm" id="btnCopyCurl">复制 curl 命令</button>
        </div>
        <pre id="preCurl"></pre>
      </div>
    </div>

    <!-- 16 模型一览 -->
    <div class="card">
      <h2>已支持的全部 16 个模型（点击右侧可一键复制模型 ID）</h2>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr><th>厂商</th><th>模型 ID</th><th>显示名称</th><th>上下文</th><th>输入 / 输出（U / 1M）</th><th>说明</th><th>操作</th></tr>
          </thead>
          <tbody id="tbModels"></tbody>
        </table>
      </div>
    </div>
  </main>
</div>
<div class="toast" id="toast">已复制到剪贴板</div>
<script>
const ORIGIN = {json.dumps(origin)};
const MODELS = {models_json};
const CODEX_CATALOG = {json.dumps(codex_catalog_text)};
let OS = 'win';
let TOOL = {json.dumps(default_tool)};
const $ = id => document.getElementById(id);

function toast(t){{
  const el = $('toast'); el.textContent = t; el.style.display = 'block';
  clearTimeout(window.__t); window.__t = setTimeout(() => el.style.display = 'none', 1800);
}}
async function copyText(txt, label){{
  try{{ await navigator.clipboard.writeText(txt); toast(label || '已复制到剪贴板'); }}
  catch(_){{
    const ta = document.createElement('textarea'); ta.value = txt; document.body.appendChild(ta);
    ta.select(); document.execCommand('copy'); ta.remove(); toast(label || '已复制到剪贴板');
  }}
}}
function curKey(){{ return ($('inpKey').value || '').trim() || 'sk-替换为你的API密钥'; }}
function curModel(){{ return $('selModel').value || 'gpt-6.3-astra'; }}

function buildWorkBuddyJson(){{
  const key = curKey();
  return JSON.stringify(MODELS.map(m => ({{
    id: m.id,
    name: m.id,
    vendor: m.vendor,
    url: ORIGIN + '/v1/chat/completions',
    apiKey: key,
    maxInputTokens: m.ctx,
    maxOutputTokens: m.max_out,
    supportsToolCall: true,
    supportsImages: true,
    supportsReasoning: true,
    disabled: false,
  }})), null, 2);
}}

function buildWorkBuddyCmd(){{
  const key = curKey();
  if(OS === 'win'){{
    const safeKey = key.replace(/'/g, "''");
    return [
      `$d = Join-Path $env:USERPROFILE ".workbuddy"; New-Item -ItemType Directory -Force -Path $d | Out-Null`,
      `$arr = Invoke-RestMethod "${{ORIGIN}}/connect/workbuddy-models.json"`,
      `foreach ($m in $arr) {{ $m.apiKey = '${{safeKey}}' }}`,
      `$arr | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 (Join-Path $d "models.json")`,
      `Write-Host "WorkBuddy 全部 16 个模型已写入完成！1 秒内自动生效，直接去下拉框切换即可。" -ForegroundColor Green`,
    ].join('\\n');
  }}
  const safeKey = key.replace(/'/g, "'\\\\''");
  return [
    `mkdir -p "$HOME/.workbuddy"`,
    `curl -fsSL "${{ORIGIN}}/connect/workbuddy-models.json" | python3 -c "import sys,json; a=json.load(sys.stdin); [m.update(apiKey=sys.argv[1]) for m in a]; print(json.dumps(a,ensure_ascii=False,indent=2))" '${{safeKey}}' > "$HOME/.workbuddy/models.json"`,
    `echo "WorkBuddy 全部 16 个模型已写入完成！1 秒内自动热生效。"`,
  ].join('\\n');
}}

function buildCodexCmd(){{
  const key = curKey();
  const model = curModel();
  if(OS === 'win'){{
    const safeKey = key.replace(/'/g, "''");
    return [
      `$d = Join-Path $env:USERPROFILE ".codex"; New-Item -ItemType Directory -Force -Path $d | Out-Null`,
      `$m = Join-Path $d "models.json"; Invoke-WebRequest -UseBasicParsing "${{ORIGIN}}/codex/models.json" -OutFile $m`,
      `$mFwd = $m -replace '\\\\','/'`,
      `@"`,
      `model_provider = "relay"`,
      `model = "${{model}}"`,
      `model_reasoning_effort = "medium"`,
      `model_catalog_json = "$mFwd"`,
      ``,
      `[model_providers.relay]`,
      `name = "AI Relay"`,
      `base_url = "${{ORIGIN}}/v1"`,
      `wire_api = "responses"`,
      `env_key = "OPENAI_API_KEY"`,
      `"@ | Set-Content -Encoding UTF8 (Join-Path $d "config.toml")`,
      `[Environment]::SetEnvironmentVariable("OPENAI_API_KEY", '${{safeKey}}', "User")`,
      `$env:OPENAI_API_KEY = '${{safeKey}}'`,
      `Write-Host "Codex 配置完成！重开终端或重启 Codex 插件输入 /model 即可看到全部 16 个模型。" -ForegroundColor Green`,
    ].join('\\n');
  }}
  const safeKey = key.replace(/'/g, "'\\\\''");
  return [
    `mkdir -p "$HOME/.codex"`,
    `curl -fsSL "${{ORIGIN}}/codex/models.json" -o "$HOME/.codex/models.json"`,
    `cat > "$HOME/.codex/config.toml" <<EOF`,
    `model_provider = "relay"`,
    `model = "${{model}}"`,
    `model_reasoning_effort = "medium"`,
    `model_catalog_json = "$HOME/.codex/models.json"`,
    ``,
    `[model_providers.relay]`,
    `name = "AI Relay"`,
    `base_url = "${{ORIGIN}}/v1"`,
    `wire_api = "responses"`,
    `env_key = "OPENAI_API_KEY"`,
    `EOF`,
    `export OPENAI_API_KEY='${{safeKey}}'`,
    `echo "export OPENAI_API_KEY='${{safeKey}}'" >> ~/.zshrc 2>/dev/null || true`,
    `echo "export OPENAI_API_KEY='${{safeKey}}'" >> ~/.bashrc 2>/dev/null || true`,
    `echo "Codex 配置完成！重开终端或重启 Codex 即可使用全部 16 个模型。"`,
  ].join('\\n');
}}

function buildClaudeCodeCmd(){{
  const key = curKey();
  const model = curModel().startsWith('claude-') ? curModel() : 'claude-opus-5-5';
  if(OS === 'win'){{
    const safeKey = key.replace(/'/g, "''");
    return [
      `[Environment]::SetEnvironmentVariable("ANTHROPIC_BASE_URL", "${{ORIGIN}}", "User")`,
      `[Environment]::SetEnvironmentVariable("ANTHROPIC_AUTH_TOKEN", '${{safeKey}}', "User")`,
      `[Environment]::SetEnvironmentVariable("ANTHROPIC_MODEL", "${{model}}", "User")`,
      `$env:ANTHROPIC_BASE_URL = "${{ORIGIN}}"; $env:ANTHROPIC_AUTH_TOKEN = '${{safeKey}}'; $env:ANTHROPIC_MODEL = "${{model}}"`,
      `claude`,
    ].join('\\n');
  }}
  const safeKey = key.replace(/'/g, "'\\\\''");
  return [
    `export ANTHROPIC_BASE_URL="${{ORIGIN}}"`,
    `export ANTHROPIC_AUTH_TOKEN='${{safeKey}}'`,
    `export ANTHROPIC_MODEL="${{model}}"`,
    `claude`,
  ].join('\\n');
}}

function buildCurlCmd(){{
  const key = curKey();
  const model = curModel();
  return `curl -sS "${{ORIGIN}}/v1/chat/completions" \\\n  -H "Authorization: Bearer ${{key}}" \\\n  -H "Content-Type: application/json" \\\n  -d '{{"model":"${{model}}","messages":[{{"role":"user","content":"你好，你是哪个模型？"}}]}}'`;
}}

function switchTool(name){{
  TOOL = name;
  $('toolTabs').querySelectorAll('.tool-tab').forEach(b => b.classList.toggle('active', b.dataset.tool === name));
  document.querySelectorAll('.pane').forEach(p => p.classList.toggle('active', p.dataset.pane === name));
}}

function refresh(){{
  $('preWbCmd').textContent = buildWorkBuddyCmd();
  $('preCodexCmd').textContent = buildCodexCmd();
  $('preCcCmd').textContent = buildClaudeCodeCmd();
  $('preCurl').textContent = buildCurlCmd();
  $('kvKeyCherry').textContent = curKey();
  $('kvIdeModel').textContent = curModel();
  $('btnDlToml').href = `/codex/config.toml?os=${{OS}}&model=${{encodeURIComponent(curModel())}}&download=1`;
}}

for(const m of MODELS){{
  const opt = document.createElement('option');
  opt.value = m.id; opt.textContent = `${{m.name}} (${{m.id}})`;
  $('selModel').appendChild(opt);
}}
$('tbModels').innerHTML = MODELS.map(m => {{
  const vc = m.vendor==='OpenAI'?'b-openai':(m.vendor==='Anthropic'?'b-anthropic':'b-google');
  const ctxStr = m.ctx >= 1000000 ? '1M' : `${{Math.round(m.ctx/1000)}}K`;
  return `<tr><td><span class="badge ${{vc}}">${{m.vendor}}</span></td><td class="mono">${{m.id}}</td><td>${{m.name}}</td><td class="mono">${{ctxStr}}</td><td class="mono">${{Number(m.in_usd).toFixed(2)}} U / ${{Number(m.out_usd).toFixed(2)}} U</td><td style="color:var(--muted)">${{m.desc}}</td><td><button class="btn sm" data-copy-val="${{m.id}}">复制 ID</button></td></tr>`;
}}).join('');

$('toolTabs').querySelectorAll('.tool-tab').forEach(b => b.addEventListener('click', () => switchTool(b.dataset.tool)));
$('osTabs').querySelectorAll('.os-tab').forEach(b => b.addEventListener('click', () => {{
  OS = b.dataset.os;
  $('osTabs').querySelectorAll('.os-tab').forEach(x => x.classList.toggle('active', x === b));
  refresh();
}}));
$('inpKey').addEventListener('input', refresh);
$('selModel').addEventListener('change', refresh);

$('btnCopyWbCmd').addEventListener('click', () => copyText($('preWbCmd').textContent, 'WorkBuddy 一键命令已复制'));
$('btnCopyWbJson').addEventListener('click', () => copyText(buildWorkBuddyJson(), 'WorkBuddy models.json 已复制'));
$('btnDlWbJson').addEventListener('click', () => {{
  const blob = new Blob([buildWorkBuddyJson()], {{type:'application/json;charset=utf-8'}});
  const u = URL.createObjectURL(blob);
  const a = document.createElement('a'); a.href = u; a.download = 'models.json'; a.click();
  setTimeout(() => URL.revokeObjectURL(u), 1000);
  toast('已下载 WorkBuddy models.json');
}});
$('btnCopyKeyCherry').addEventListener('click', () => copyText(curKey(), 'API 密钥已复制'));
$('btnCopyIdeModel').addEventListener('click', () => copyText(curModel(), '模型 ID 已复制'));
$('btnCopyCodexCmd').addEventListener('click', () => copyText($('preCodexCmd').textContent, 'Codex 一键命令已复制'));
$('btnCopyCcCmd').addEventListener('click', () => copyText($('preCcCmd').textContent, 'Claude Code 命令已复制'));
$('btnCopyCurl').addEventListener('click', () => copyText($('preCurl').textContent, 'curl 命令已复制'));
document.querySelectorAll('[data-copy-val]').forEach(btn => {{
  btn.addEventListener('click', () => copyText(btn.dataset.copyVal, '已复制：' + btn.dataset.copyVal));
}});

switchTool(TOOL);
refresh();
</script>
</body>
</html>
"""
    return html.encode('utf-8')


def is_connect_path(bare_path):
    return (bare_path in CONNECT_PREFIXES
            or bare_path.startswith('/connect/')
            or bare_path.startswith('/codex/'))


def handle(handler, method, path):
    """处理用户端 /connect/* 与 /codex/* 请求。"""
    if method not in ('GET', 'HEAD'):
        _send(handler, 405, 'application/json; charset=utf-8',
              b'{"message":"Method Not Allowed"}')
        return
    parsed = urlparse(path)
    bare = parsed.path.rstrip('/')
    q = parse_qs(parsed.query)
    dl = (q.get('download') or [''])[0] in ('1', 'true', 'yes')

    if bare in ('/connect', '/codex'):
        default_tool = 'codex' if bare == '/codex' else 'workbuddy'
        body = b'' if method == 'HEAD' else _render_page(default_tool=default_tool)
        _send(handler, 200, 'text/html; charset=utf-8', body)
        return

    if bare == '/connect/workbuddy-models.json':
        raw = json.dumps(build_workbuddy_models(), ensure_ascii=False, indent=2).encode('utf-8')
        _send(handler, 200, 'application/json; charset=utf-8',
              b'' if method == 'HEAD' else raw,
              filename='models.json' if dl else None)
        return

    if bare in ('/codex/models.json', '/connect/codex-models.json'):
        raw = json.dumps(build_models_catalog(), ensure_ascii=False, indent=2).encode('utf-8')
        _send(handler, 200, 'application/json; charset=utf-8',
              b'' if method == 'HEAD' else raw,
              filename='models.json' if dl else None)
        return

    if bare in ('/codex/config.toml', '/connect/codex-config.toml'):
        os_kind = (q.get('os') or ['win'])[0]
        if os_kind not in ('win', 'unix'):
            os_kind = 'win'
        model = (q.get('model') or ['gpt-6.3-astra'])[0]
        raw = build_config_toml(os_kind=os_kind, default_model=model).encode('utf-8')
        _send(handler, 200, 'text/plain; charset=utf-8',
              b'' if method == 'HEAD' else raw,
              filename='config.toml' if dl else None)
        return

    _send(handler, 404, 'application/json; charset=utf-8', b'{"message":"Not Found"}')
