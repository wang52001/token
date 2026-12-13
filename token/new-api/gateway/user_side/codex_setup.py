"""gateway/user_side/codex_setup.py - 用户端「Codex 一键接入 & models.json 下载」

为客户接入 OpenAI Codex（CLI / Desktop App / VS Code 插件）提供开箱即用的配置文件与引导页：
  - GET /codex              : 原生暗黑极简引导页（与 new-api v1.0.0-rc.35 视觉一致）
  - GET /codex/models.json  : 标准 Codex ModelInfo 目录文件（含全部 16 个客户可见模型）
  - GET /codex/config.toml  : 标准 Codex config.toml（wire_api = "responses" + model_catalog_json）

安全纪律：
  - 仅挂载在用户端（user_side），与 admin_side 零耦合
  - 仅输出客户可见的 16 个展示模型与前台展示价，绝不泄露任何上游真实模型/渠道/后台倍率
  - 客户在页面里填入的 API Key 仅在浏览器本地内存拼装命令/配置，不发往服务端
"""

import json
from urllib.parse import parse_qs, urlparse

import config
from . import model_policy as policy

CODEX_PREFIX = '/codex'

_MODEL_META = {
    'gpt-6.3-astra':     (272000, 'OpenAI 旗舰通用与高难编程模型'),
    'gpt-6.2-sol':       (272000, 'OpenAI 均衡主力开发模型'),
    'gpt-6.2-astra':     (272000, 'OpenAI 高阶推理与复杂架构模型'),
    'gpt-6.1-terra':     (272000, 'OpenAI 轻量高性价比工程模型'),
    'gpt-6.1-sol':       (272000, 'OpenAI 稳定主力编程模型'),
    'gpt-6-astra':       (272000, 'OpenAI 深度推理与长任务模型'),
    'gpt-6-sol':         (272000, 'OpenAI 常规工程开发模型'),
    'gpt-6-luna':        (272000, 'OpenAI 极速低价高频交互模型'),
    'gpt-5.6-luna':      (272000, 'OpenAI 超轻极速工具调用模型'),
    'claude-fable-5-2':  (200000, 'Anthropic 旗舰复杂推理与代码重构模型'),
    'claude-opus-5-5':   (200000, 'Anthropic 高阶软件工程主力模型'),
    'claude-sonnet-5-5': (200000, 'Anthropic 速度与质量均衡编码模型'),
    'claude-haiku-5-5':  (200000, 'Anthropic 极速轻量日常辅助模型'),
    'gemini-4-neon':     (1000000, 'Google 超长上下文与多模态旗舰模型'),
    'gemini-4-carbon':   (1000000, 'Google 深度思考与复杂分析旗舰模型'),
    'gemini-4-hydrogen': (1000000, 'Google 极速大上下文高性价比模型'),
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
        ctx, desc = _MODEL_META.get(mid, (200000, f"{m['vendor']} {m['name']}"))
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


def _render_page():
    origin = config.USER_PUBLIC_ORIGIN.rstrip('/')
    models_data = []
    for m in policy.all_models():
        mid = m['id']
        d_in, d_out = policy.display_prices(mid)
        ctx, desc = _MODEL_META.get(mid, (200000, ''))
        models_data.append({
            'id': mid, 'name': m['name'], 'vendor': m['vendor'],
            'in_usd': d_in, 'out_usd': d_out, 'ctx': ctx, 'desc': desc,
        })
    models_json = json.dumps(models_data, ensure_ascii=False)
    catalog_json = json.dumps(build_models_catalog(), ensure_ascii=False, indent=2)

    html = f"""<!doctype html>
<html lang="zh-CN" class="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Codex 一键接入 · New API</title>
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
  .top-links a:hover{{color:var(--fg)}}
  .shell{{display:flex;min-height:calc(100vh - 48px)}}
  .sidebar{{width:212px;flex-shrink:0;background:var(--sidebar);border-right:1px solid var(--border);padding:8px}}
  .sb-hd{{font-size:12px;font-weight:500;color:var(--muted);padding:6px 10px 4px}}
  .sb-item{{display:flex;align-items:center;gap:10px;padding:7px 10px;border-radius:6px;
    font-size:14px;color:var(--fg-soft);transition:background .15s,color .15s;white-space:nowrap}}
  .sb-item:hover{{background:var(--surface-2);color:#fff}}
  .sb-item.active{{background:#252525;color:#fff;font-weight:500}}
  .sb-item svg{{width:16px;height:16px;flex-shrink:0;opacity:.85}}
  .main{{flex:1;min-width:0;padding:24px 28px 48px;max-width:1200px}}
  .page-hd{{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:18px}}
  .page-hd h1{{margin:0;font-size:20px;font-weight:600}}
  .page-sub{{color:var(--muted);font-size:13px;margin-top:4px}}
  .card{{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:16px 18px;margin-bottom:16px}}
  .card h2{{margin:0 0 10px;font-size:15px;font-weight:600;display:flex;align-items:center;gap:8px}}
  .step-num{{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;
    border-radius:50%;background:#252525;border:1px solid var(--border-strong);font-size:11px;color:#fff}}
  .row{{display:flex;gap:10px;flex-wrap:wrap;align-items:center}}
  .grid2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}}
  label.fld{{display:flex;flex-direction:column;gap:6px;font-size:12.5px;color:var(--muted)}}
  input[type=text],input[type=password],select{{height:34px;background:var(--input);color:var(--fg);
    border:1px solid var(--border-strong);border-radius:6px;padding:0 10px;font-size:13px;outline:none;width:100%}}
  input:focus,select:focus{{border-color:#3b82f6}}
  .tabs{{display:inline-flex;background:#121212;border:1px solid var(--border);border-radius:7px;padding:2px;gap:2px}}
  .tab{{border:none;background:transparent;color:var(--muted);padding:5px 12px;border-radius:5px;
    font-size:12.5px;font-weight:500;cursor:pointer}}
  .tab.active{{background:#262626;color:#fff}}
  .btn{{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:32px;padding:0 12px;
    border-radius:6px;border:1px solid var(--border-strong);background:var(--surface-2);color:var(--fg);
    font-size:12.5px;font-weight:500;cursor:pointer;white-space:nowrap}}
  .btn:hover{{background:#2a2a2a;border-color:#444}}
  .btn.pri{{background:var(--pri);border-color:var(--pri);color:#fff}}
  .btn.pri:hover{{background:var(--pri-hover)}}
  pre{{margin:10px 0 0;background:#101010;border:1px solid var(--border);border-radius:8px;
    padding:12px 14px;overflow-x:auto;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;
    font-size:12.5px;line-height:1.6;color:#e5e5e5}}
  .tiny{{font-size:12px;color:var(--muted);margin-top:6px}}
  .toast{{position:fixed;right:20px;bottom:20px;background:#181818;border:1px solid rgba(34,197,94,.45);
    color:#86efac;padding:9px 14px;border-radius:8px;font-size:13px;display:none;z-index:50}}
  .tbl-wrap{{border:1px solid var(--border);border-radius:8px;overflow-x:auto}}
  table{{width:100%;border-collapse:collapse;font-size:13px}}
  th,td{{border-bottom:1px solid var(--border);padding:9px 12px;text-align:left}}
  tbody tr:last-child td{{border-bottom:none}}
  th{{color:var(--muted);font-weight:500;font-size:12px;background:#161616}}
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
  </nav>
</header>
<div class="shell">
  <aside class="sidebar">
    <div class="sb-hd">快捷导航</div>
    <a class="sb-item" href="/dashboard"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg><span>概览</span></a>
    <a class="sb-item" href="/playground"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M10 2v7.527a2 2 0 0 1-.211.896L4.72 20.55a1 1 0 0 0 .9 1.45h12.76a1 1 0 0 0 .9-1.45l-5.069-10.127A2 2 0 0 1 14 9.527V2"/><path d="M8.5 2h7"/></svg><span>游乐场</span></a>
    <a class="sb-item" href="/keys"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/></svg><span>API 密钥</span></a>
    <a class="sb-item active" href="/codex"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg><span>Codex 接入</span></a>
    <a class="sb-item" href="/usage-logs"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg><span>使用日志</span></a>
    <a class="sb-item" href="/wallet"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M21 12V7H5a2 2 0 0 1 0-4h14v4"/><path d="M3 5v14a2 2 0 0 0 2 2h16v-5"/></svg><span>钱包</span></a>
    <a class="sb-item" href="/pricing"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg><span>模型定价</span></a>
    <a class="sb-item" href="/security"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg><span>安全与访问</span></a>
  </aside>
  <main class="main">
    <div class="page-hd">
      <div>
        <h1>Codex 一键接入（完整显示全部 16 个模型）</h1>
        <div class="page-sub">两步完成配置，在 Codex CLI / 桌面端 / VS Code 插件下拉列表中显示并自由切换全部 16 个模型（9 GPT + 4 Claude + 3 Gemini）</div>
      </div>
      <div class="row">
        <a class="btn pri" href="/codex/models.json?download=1">下载 models.json</a>
        <a class="btn" id="btnDlToml" href="/codex/config.toml?os=win&download=1">下载 config.toml</a>
        <a class="btn" href="/keys">去复制 API 密钥 →</a>
      </div>
    </div>

    <div class="card">
      <h2><span class="step-num">1</span> 填写你的配置参数（仅在本地浏览器生成命令，绝不上传密钥）</h2>
      <div class="grid2">
        <label class="fld">
          <span>你的 API 密钥（从左侧「API 密钥」页复制）</span>
          <input type="text" id="inpKey" placeholder="sk-xxxxxxxxxxxxxxxxxxxxxxxx（可留空，稍后自行替换）">
        </label>
        <label class="fld">
          <span>Codex 默认启动模型</span>
          <select id="selModel"></select>
        </label>
        <label class="fld">
          <span>当前操作系统</span>
          <div class="tabs" id="osTabs">
            <button class="tab active" data-os="win">Windows (PowerShell)</button>
            <button class="tab" data-os="unix">macOS / Linux</button>
          </div>
        </label>
      </div>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between">
        <h2 style="margin:0"><span class="step-num">2</span> 复制下方一键配置命令，粘贴到终端回车即可</h2>
        <button class="btn pri" id="btnCopyCmd">一键复制命令</button>
      </div>
      <div class="tiny">该命令会自动下载 <code>models.json</code>（16 个模型清单）并写入 <code>config.toml</code> 与环境变量 <code>OPENAI_API_KEY</code>；完成后新开终端输入 <code>codex</code> 或重启 Codex 插件，输入 <code>/model</code> 即可看到全部 16 个模型。</div>
      <pre id="preCmd"></pre>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between">
        <h2 style="margin:0">手动配置预览（<code>config.toml</code>）</h2>
        <div class="row">
          <button class="btn" id="btnCopyToml">复制 config.toml</button>
          <button class="btn" id="btnCopyModels">复制 models.json</button>
        </div>
      </div>
      <pre id="preToml"></pre>
      <div class="tiny">接口地址（Base URL）：<code class="mono">{origin}/v1</code> · 协议：<code>wire_api = "responses"</code> · 如使用 Cherry Studio / Cursor / Cline，直接填该地址和 Key 点刷新模型即可自动拉出全部 16 个模型。</div>
    </div>

    <div class="card">
      <h2>已包含的全部 16 个模型</h2>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr><th>厂商</th><th>模型 ID（slug）</th><th>显示名称</th><th>上下文</th><th>输入 / 输出（$/1M）</th><th>说明</th></tr>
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
const CATALOG_TEXT = {json.dumps(catalog_json)};
let OS = 'win';
const $ = id => document.getElementById(id);

function toast(t){{
  const el = $('toast'); el.textContent = t; el.style.display = 'block';
  clearTimeout(window.__t); window.__t = setTimeout(() => el.style.display = 'none', 1800);
}}
async function copyText(txt, label){{
  try{{ await navigator.clipboard.writeText(txt); toast(label || '已复制'); }}
  catch(_){{
    const ta = document.createElement('textarea'); ta.value = txt; document.body.appendChild(ta);
    ta.select(); document.execCommand('copy'); ta.remove(); toast(label || '已复制');
  }}
}}
function buildToml(){{
  const model = $('selModel').value || 'gpt-6.3-astra';
  const catPath = OS === 'win'
    ? 'C:/Users/<你的用户名>/.codex/models.json'
    : '~/.codex/models.json';
  return [
    `model_provider = "relay"`,
    `model = "${{model}}"`,
    `model_reasoning_effort = "medium"`,
    `model_catalog_json = "${{catPath}}"`,
    ``,
    `[model_providers.relay]`,
    `name = "AI Relay"`,
    `base_url = "${{ORIGIN}}/v1"`,
    `wire_api = "responses"`,
    `env_key = "OPENAI_API_KEY"`,
  ].join('\\n');
}}
function buildCmd(){{
  const key = ($('inpKey').value || '').trim() || 'sk-替换为你的API密钥';
  const model = $('selModel').value || 'gpt-6.3-astra';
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
      `Write-Host "配置完成！重新打开终端或重启 Codex 即可在 /model 中使用全部 16 个模型。" -ForegroundColor Green`,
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
    `echo "配置完成！重新打开终端或重启 Codex 即可使用全部 16 个模型。"`,
  ].join('\\n');
}}
function refresh(){{
  $('preCmd').textContent = buildCmd();
  $('preToml').textContent = buildToml();
  const model = encodeURIComponent($('selModel').value || 'gpt-6.3-astra');
  $('btnDlToml').href = `/codex/config.toml?os=${{OS}}&model=${{model}}&download=1`;
}}

// 初始化下拉与模型表
for(const m of MODELS){{
  const opt = document.createElement('option');
  opt.value = m.id; opt.textContent = `${{m.name}} (${{m.id}})`;
  $('selModel').appendChild(opt);
}}
$('tbModels').innerHTML = MODELS.map(m => {{
  const vc = m.vendor==='OpenAI'?'b-openai':(m.vendor==='Anthropic'?'b-anthropic':'b-google');
  const ctxStr = m.ctx >= 1000000 ? '1M' : `${{Math.round(m.ctx/1000)}}K`;
  return `<tr><td><span class="badge ${{vc}}">${{m.vendor}}</span></td><td class="mono">${{m.id}}</td><td>${{m.name}}</td><td class="mono">${{ctxStr}}</td><td class="mono">$${{Number(m.in_usd).toFixed(2)}} / $${{Number(m.out_usd).toFixed(2)}}</td><td style="color:var(--muted)">${{m.desc}}</td></tr>`;
}}).join('');

$('osTabs').querySelectorAll('button[data-os]').forEach(btn => {{
  btn.addEventListener('click', () => {{
    OS = btn.dataset.os;
    $('osTabs').querySelectorAll('button').forEach(b => b.classList.toggle('active', b === btn));
    refresh();
  }});
}});
$('inpKey').addEventListener('input', refresh);
$('selModel').addEventListener('change', refresh);
$('btnCopyCmd').addEventListener('click', () => copyText($('preCmd').textContent, '一键配置命令已复制'));
$('btnCopyToml').addEventListener('click', () => copyText($('preToml').textContent, 'config.toml 已复制'));
$('btnCopyModels').addEventListener('click', () => copyText(CATALOG_TEXT, 'models.json 已复制'));
refresh();
</script>
</body>
</html>
"""
    return html.encode('utf-8')


def handle(handler, method, path):
    """处理用户端 /codex、/codex/models.json、/codex/config.toml 请求。"""
    if method not in ('GET', 'HEAD'):
        _send(handler, 405, 'application/json; charset=utf-8',
              b'{"message":"Method Not Allowed"}')
        return
    parsed = urlparse(path)
    bare = parsed.path.rstrip('/')
    q = parse_qs(parsed.query)
    dl = (q.get('download') or [''])[0] in ('1', 'true', 'yes')

    if bare == '/codex':
        body = b'' if method == 'HEAD' else _render_page()
        _send(handler, 200, 'text/html; charset=utf-8', body)
        return

    if bare == '/codex/models.json':
        raw = json.dumps(build_models_catalog(), ensure_ascii=False, indent=2).encode('utf-8')
        _send(handler, 200, 'application/json; charset=utf-8',
              b'' if method == 'HEAD' else raw,
              filename='models.json' if dl else None)
        return

    if bare == '/codex/config.toml':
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
