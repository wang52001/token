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
USER_LOG_FILE = os.environ.get('USER_LOG_FILE', '/tmp/gateway-user.log')

# ── 管理端（内部运营入口）───────────────────────────────────────────
# 本地开发只绑 127.0.0.1；云上单端口模式由 edge.py 按管理域名分流。
ADMIN_LISTEN_HOST = os.environ.get('ADMIN_LISTEN_HOST', '127.0.0.1')
ADMIN_LISTEN_PORT = int(os.environ.get('ADMIN_LISTEN_PORT', '3002'))
ADMIN_LOG_FILE = os.environ.get('ADMIN_LOG_FILE', '/tmp/gateway-admin.log')

# ── 对话内容记录（gateway/conversation_store.py，仅管理端 /gw-admin/conversations 可查）──
# new-api rc.35 使用日志 content 恒空 → 在网关层落盘真实对话供管理员排查。
# 可通过环境变量覆盖：CONVO_LOG_FILE / CONVO_MAX_CHARS / CONVO_MAX_RECORDS。
# 管理端鉴权由上游 new-api 自身的管理员登录（JWT role>=10）把关，不再使用硬编码 token。

# ── 运行时路由与双价策略文件（支持管理员热修改，user_side / admin_side 共享纯数据）──
# 不存在时自动按内置默认生成；修改后网关自动按 mtime 热加载，无需重启。
RUNTIME_POLICY_FILE = os.environ.get(
    'RUNTIME_POLICY_FILE',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runtime_policy.json'))

# ── 支付配置与订单存储（支付宝当面付 + USDT 多链直收，user_side / admin_side 共享纯数据）──
PAYMENT_CONFIG_FILE = os.environ.get(
    'PAYMENT_CONFIG_FILE',
    os.path.join(os.path.dirname(USER_LOG_FILE), 'payment_config.json'))
PAYMENT_ORDERS_FILE = os.environ.get(
    'PAYMENT_ORDERS_FILE',
    os.path.join(os.path.dirname(USER_LOG_FILE), 'payment_orders.json'))

# ── 各端对外"官网地址"（钉进 /api/status 的 server_address）────────────
# 前端 CC Switch / Cherry Studio 等导入入口读取该值生成：
#   官网地址 = server_address，API 端点 = server_address + "/v1"（Codex）。
# 用户端：客户唯一公开业务入口。
USER_PUBLIC_ORIGIN = os.environ.get('USER_PUBLIC_ORIGIN', 'https://new-api.jdhsf.top')
# 管理端：默认也钉为用户端域名 —— 管理端对 /v1 业务一律 404，
# 若钉成管理域名，导入的 API 端点根本调不通；官网地址同样应指向公开站点。
ADMIN_PUBLIC_ORIGIN = os.environ.get('ADMIN_PUBLIC_ORIGIN', USER_PUBLIC_ORIGIN)
