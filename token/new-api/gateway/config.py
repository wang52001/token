"""gateway/config.py - 双端网关纯配置

本文件是 user_side 与 admin_side 唯一共享的模块，且只共享"配置数据"，
不共享任何路由 / 控制器 / 服务 / 权限逻辑（接口定义层面的彻底隔离）。

所有取值支持环境变量覆盖，便于在测试端口先行验证后再切生产。
"""

import os

# 支持从 gateway/.env 读取敏感配置（.env 不进 git；云上由平台环境变量注入）
_env_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
if os.path.exists(_env_file):
    with open(_env_file) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith('#') and '=' in _line:
                _k, _, _v = _line.partition('=')
                os.environ.setdefault(_k.strip(), _v.strip())

# ── 上游（new-api 本体，编译二进制，不可改内部路由）──────────────────
UPSTREAM_HOST = os.environ.get('UPSTREAM_HOST', '127.0.0.1')
UPSTREAM_PORT = int(os.environ.get('UPSTREAM_PORT', '3000'))
UPSTREAM_TIMEOUT = 600  # 秒，与原 codex_shim 保持一致

# ── 用户端（对外售卖入口）───────────────────────────────────────────
USER_LISTEN_HOST = os.environ.get('USER_LISTEN_HOST', '0.0.0.0')
USER_LISTEN_PORT = int(os.environ.get('USER_LISTEN_PORT', '3001'))
USER_LOG_FILE = os.environ.get(
    'USER_LOG_FILE',
    '/Users/wjw/Desktop/token/new-api/logs/gateway-user.log')

# ── 管理端（内部运营入口）───────────────────────────────────────────
# 只绑 127.0.0.1：仅本机与 Cloudflare Tunnel（localhost 回源）可达，
# 不暴露到局域网/公网。
ADMIN_LISTEN_HOST = os.environ.get('ADMIN_LISTEN_HOST', '127.0.0.1')
ADMIN_LISTEN_PORT = int(os.environ.get('ADMIN_LISTEN_PORT', '3002'))
ADMIN_LOG_FILE = os.environ.get(
    'ADMIN_LOG_FILE',
    '/Users/wjw/Desktop/token/new-api/logs/gateway-admin.log')

# 管理端鉴权由上游 new-api 自身的管理员登录（JWT role>=10）把关。

# ── 上游渠道分工（用户端路由规则见 user_side/model_policy.py）────────
# 对话模型：纯聊天（请求不带 tools）
# 全部真实模型codex：带 tools 的客户端（Codex / Claude Code / 函数调用）
# 具体模型清单、映射与费率不在网关硬编码，由 provision_models.py 下发到 new-api。

# ── 各端对外"官网地址"（钉进 /api/status 的 server_address）────────────
# 前端 CC Switch / Cherry Studio 等导入入口读取该值生成：
#   官网地址 = server_address，API 端点 = server_address + "/v1"（Codex）。
# 用户端：客户唯一公开业务入口。
USER_PUBLIC_ORIGIN = os.environ.get('USER_PUBLIC_ORIGIN', 'https://new-api.jdhsf.top')
# 管理端：默认也钉为用户端域名 —— 管理端对 /v1 业务一律 404，
# 若钉成管理域名，导入的 API 端点根本调不通；官网地址同样应指向公开站点。
ADMIN_PUBLIC_ORIGIN = os.environ.get('ADMIN_PUBLIC_ORIGIN', USER_PUBLIC_ORIGIN)
