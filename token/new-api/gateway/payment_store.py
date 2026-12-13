"""gateway/payment_store.py - 双支付核心与订单/链上监听引擎（纯数据与协议层）

支持两种免第三方资金池、适合纯个人运营的直收支付方式，并通过标准易支付（EPay）协议
无缝回调本地 new-api（GET /api/user/epay/notify）实现全自动入账：
  1. 支付宝当面付（alipay.trade.precreate + RSA2 回调验签 + 主动查单兜底）
  2. 虚拟货币 USDT 多链直收（TRC20 / BSC / Polygon / Arbitrum，仅填公开地址、零私钥、零抽成，
     按唯一小数尾数区分每笔订单，后台按需监听链上转账并秒级回调入账）

隔离纪律：本模块不导入 user_side 或 admin_side，仅依赖标准库 + 可选 cryptography / qrcode + config。
"""

import base64
import copy
import datetime
import hashlib
import hmac
import http.client
import io
import json
import logging
import os
import secrets
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import config

log = logging.getLogger('gateway.payment')

# ── USDT 官方合约与免费公开 RPC / 浏览器 API ─────────────────────────────
USDT_NETWORKS = {
    'trc20': {
        'label': 'TRC20 (波场 TRON)',
        'short': 'TRC20',
        'contract': 'TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t',
        'decimals': 6,
        'kind': 'tron',
        'api': 'https://api.trongrid.io',
    },
    'gate_internal': {
        'label': 'Gate 站内划转 (扫码 / UID · 0 手续费)',
        'short': 'Gate 站内 · 0费',
        'contract': '',
        'decimals': 6,
        'kind': 'gate',
    },
    'bsc': {
        'label': 'BEP20 (BNB Smart Chain)',
        'short': 'BSC / BEP20',
        'contract': '0x55d398326f99059fF775485246999027B3197955',
        'decimals': 18,
        'kind': 'evm',
        'rpcs': [
            'https://bsc-rpc.publicnode.com',
            'https://bsc.publicnode.com',
            'https://bsc-dataseed.bnbchain.org',
        ],
        'lookback_blocks': 3000,
    },
    'polygon': {
        'label': 'Polygon (PoS)',
        'short': 'Polygon',
        'contract': '0xc2132D05D31c914a87C6611C10748AEb04B58e8F',
        'decimals': 6,
        'kind': 'evm',
        'rpcs': [
            'https://polygon-bor-rpc.publicnode.com',
            'https://rpc-mainnet.matic.quiknode.pro',
        ],
        'lookback_blocks': 1000,
    },
    'arbitrum': {
        'label': 'Arbitrum One',
        'short': 'Arbitrum',
        'contract': '0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9',
        'decimals': 6,
        'kind': 'evm',
        'rpcs': [
            'https://arb1.arbitrum.io/rpc',
            'https://arbitrum-one-rpc.publicnode.com',
        ],
        'lookback_blocks': 4800,
    },
}

_ERC20_TRANSFER_TOPIC = '0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
_ORDER_MAX_KEEP = 500

_cfg_lock = threading.Lock()
_ord_lock = threading.Lock()
_orders = {}            # out_trade_no -> order dict
_used_tx_hashes = set() # 已被已支付订单核销的链上 tx_hash / 支付宝 trade_no
_orders_loaded = False
_watcher_started = False
_last_poll_ts = {}      # out_trade_no -> last on-demand check ts


def _env_bool(name, default=False):
    v = os.environ.get(name)
    if v is None or v == '':
        return default
    return v.strip().lower() in ('1', 'true', 'yes', 'on')


def _default_config():
    """默认支付配置（自动读取 Render 环境变量，容器重启永不丢失）。"""
    env_key = (os.environ.get('EPAY_KEY') or '').strip()
    return {
        'epay_pid': (os.environ.get('EPAY_PID') or '1001').strip(),
        'epay_key': env_key or secrets.token_hex(16),
        'order_expire_minutes': int(os.environ.get('PAY_EXPIRE_MINUTES') or '20'),
        'alipay': {
            'enabled': _env_bool('ALIPAY_ENABLED', bool(os.environ.get('ALIPAY_APP_ID'))),
            'app_id': (os.environ.get('ALIPAY_APP_ID') or '').strip(),
            'private_key': (os.environ.get('ALIPAY_PRIVATE_KEY') or '').strip(),
            'public_key': (os.environ.get('ALIPAY_PUBLIC_KEY') or '').strip(),
            'gateway_url': (os.environ.get('ALIPAY_GATEWAY_URL') or 'https://openapi.alipay.com/gateway.do').strip(),
        },
        'usdt': {
            'enabled': _env_bool('USDT_ENABLED', any(
                os.environ.get(k) for k in (
                    'USDT_TRC20_ADDRESS', 'USDT_BSC_ADDRESS',
                    'USDT_POLYGON_ADDRESS', 'USDT_ARBITRUM_ADDRESS',
                    'GATE_UID', 'GATE_QR_TEXT')
            )),
            # new-api 易支付下单时传给网关的 money = 充值额度(U) × new-api Price(纯 U 结算为 1)
            # usdt_cny_rate 表示 1 USDT 折合多少订单金额，纯 U 结算默认 1 → 充 10 U 付 10.00 USDT
            'usdt_cny_rate': float(os.environ.get('USDT_CNY_RATE') or '1'),
            'trongrid_api_key': (os.environ.get('TRONGRID_API_KEY') or '').strip(),
            'gate_qr_text': (os.environ.get('GATE_QR_TEXT') or '').strip(),
            'gate_qr_image': (os.environ.get('GATE_QR_IMAGE') or '').strip(),
            'gate_api_key': (os.environ.get('GATE_API_KEY') or '').strip(),
            'gate_api_secret': (os.environ.get('GATE_API_SECRET') or '').strip(),
            'addresses': {
                'trc20': (os.environ.get('USDT_TRC20_ADDRESS') or '').strip(),
                'gate_internal': (os.environ.get('GATE_UID') or '').strip(),
                'bsc': (os.environ.get('USDT_BSC_ADDRESS') or '').strip(),
                'polygon': (os.environ.get('USDT_POLYGON_ADDRESS') or '').strip(),
                'arbitrum': (os.environ.get('USDT_ARBITRUM_ADDRESS') or '').strip(),
            },
        },
    }


def _merge_config(base, patch):
    out = copy.deepcopy(base)
    if not isinstance(patch, dict):
        return out
    if isinstance(patch.get('epay_pid'), str) and patch['epay_pid'].strip():
        out['epay_pid'] = patch['epay_pid'].strip()
    if isinstance(patch.get('epay_key'), str) and patch['epay_key'].strip():
        out['epay_key'] = patch['epay_key'].strip()
    if patch.get('order_expire_minutes') is not None:
        try:
            m = int(patch['order_expire_minutes'])
            if 5 <= m <= 120:
                out['order_expire_minutes'] = m
        except (TypeError, ValueError):
            pass

    ap = patch.get('alipay')
    if isinstance(ap, dict):
        if 'enabled' in ap:
            out['alipay']['enabled'] = bool(ap['enabled'])
        for k in ('app_id', 'public_key', 'gateway_url'):
            if isinstance(ap.get(k), str):
                v = ap[k].strip()
                if k == 'gateway_url' and not v:
                    continue
                out['alipay'][k] = v
        # 私钥留空表示保持原有私钥不变；显式传 '__CLEAR__' 才清空
        if isinstance(ap.get('private_key'), str):
            pk = ap['private_key'].strip()
            if pk == '__CLEAR__':
                out['alipay']['private_key'] = ''
            elif pk:
                out['alipay']['private_key'] = pk

    us = patch.get('usdt')
    if isinstance(us, dict):
        if 'enabled' in us:
            out['usdt']['enabled'] = bool(us['enabled'])
        if us.get('usdt_cny_rate') is not None:
            try:
                r = float(us['usdt_cny_rate'])
                if 0.01 <= r <= 100.0:
                    out['usdt']['usdt_cny_rate'] = round(r, 4)
            except (TypeError, ValueError):
                pass
        if isinstance(us.get('trongrid_api_key'), str):
            out['usdt']['trongrid_api_key'] = us['trongrid_api_key'].strip()
        if isinstance(us.get('gate_qr_text'), str):
            out['usdt']['gate_qr_text'] = us['gate_qr_text'].strip()[:2048]
        if isinstance(us.get('gate_qr_image'), str):
            img = us['gate_qr_image'].strip()
            if not img:
                out['usdt']['gate_qr_image'] = ''
            elif len(img) <= 500000 and (
                img.startswith('data:image/png;base64,')
                or img.startswith('data:image/jpeg;base64,')
                or img.startswith('data:image/webp;base64,')
                or img.startswith('https://')
            ):
                out['usdt']['gate_qr_image'] = img
        if isinstance(us.get('gate_api_key'), str):
            out['usdt']['gate_api_key'] = us['gate_api_key'].strip()
        if isinstance(us.get('gate_api_secret'), str):
            gs = us['gate_api_secret'].strip()
            if gs == '__CLEAR__':
                out['usdt']['gate_api_secret'] = ''
            elif gs:
                out['usdt']['gate_api_secret'] = gs
        addrs = us.get('addresses')
        if isinstance(addrs, dict):
            for net in USDT_NETWORKS:
                if isinstance(addrs.get(net), str):
                    out['usdt']['addresses'][net] = addrs[net].strip()
    return out


def load_config():
    """加载支付配置（磁盘文件优先，缺失字段回退环境变量/默认值；首次自动落盘固定 epay_key）。"""
    with _cfg_lock:
        base = _default_config()
        path = config.PAYMENT_CONFIG_FILE
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    saved = json.load(f)
                return _merge_config(base, saved)
            except Exception as e:
                log.warning('payment_config load failed: %s', e)
                return base
        # 首次落盘以固定随机生成的 epay_key
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(base, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        return base


def save_config(patch):
    """校验并原子保存支付配置（立即热生效）。"""
    with _cfg_lock:
        cur = _default_config()
        path = config.PAYMENT_CONFIG_FILE
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    cur = _merge_config(cur, json.load(f))
            except Exception:
                pass
        merged = _merge_config(cur, patch)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return merged


def active_usdt_networks(cfg=None):
    """返回已填写收款地址/UID 的 USDT 网络列表 [(net_key, address, meta), ...]。"""
    cfg = cfg or load_config()
    if not cfg['usdt']['enabled']:
        return []
    out = []
    addrs = cfg['usdt'].get('addresses') or {}
    for net, meta in USDT_NETWORKS.items():
        addr = (addrs.get(net) or '').strip()
        if net == 'gate_internal':
            if addr or (cfg['usdt'].get('gate_qr_text') or '').strip() or (cfg['usdt'].get('gate_qr_image') or '').strip():
                out.append((net, addr, meta))
        elif addr:
            out.append((net, addr, meta))
    return out


def _qr_code_for_network(net_key, addr, cfg):
    if net_key == 'gate_internal':
        qr_text = (cfg['usdt'].get('gate_qr_text') or '').strip()
        if qr_text:
            return qr_text
    return addr


def admin_config_view():
    """返回给管理端的安全配置视图（不回传明文支付宝应用私钥与 Gate API Secret）。"""
    cfg = load_config()
    pk = cfg['alipay'].get('private_key') or ''
    gs = cfg['usdt'].get('gate_api_secret') or ''
    safe = copy.deepcopy(cfg)
    safe['alipay']['has_private_key'] = bool(pk)
    safe['alipay']['private_key_hint'] = ('已配置（…' + pk[-6:] + '）') if len(pk) >= 6 else ('已配置' if pk else '')
    safe['alipay']['private_key'] = ''
    safe['usdt']['has_gate_api_secret'] = bool(gs)
    safe['usdt']['gate_api_secret_hint'] = ('已配置（…' + gs[-4:] + '）') if len(gs) >= 4 else ('已配置' if gs else '')
    safe['usdt']['gate_api_secret'] = ''
    safe['usdt']['gate_auto_watch'] = bool((cfg['usdt'].get('gate_api_key') or '') and gs)
    safe['pay_address'] = config.USER_PUBLIC_ORIGIN.rstrip('/') + '/pay'
    safe['alipay_notify_url'] = config.USER_PUBLIC_ORIGIN.rstrip('/') + '/pay/alipay/notify'
    safe['active_usdt_networks'] = [n for n, _, _ in active_usdt_networks(cfg)]
    return safe


# ── EPay（易支付）标准 MD5 签名与验签 ─────────────────────────────────────

def epay_sign(params, key):
    """标准彩虹易支付 / Calcium-Ion/go-epay MD5 签名。"""
    items = sorted(
        (str(k), str(v)) for k, v in (params or {}).items()
        if k not in ('sign', 'sign_type') and v is not None and str(v) != ''
    )
    raw = '&'.join(f'{k}={v}' for k, v in items) + str(key or '')
    return hashlib.md5(raw.encode('utf-8')).hexdigest()


def epay_verify(params, key):
    got = str((params or {}).get('sign') or '').strip().lower()
    if not got or not key:
        return False
    want = epay_sign(params, key).lower()
    return hmac.compare_digest(got, want)


# ── 支付宝当面付（RSA2 / SHA256withRSA）───────────────────────────────────

def _format_pem(raw, label):
    """兼容裸 Base64 与完整 PEM（含转义 \\n），自动折行 64 字符。"""
    s = (raw or '').strip().replace('\\n', '\n')
    if not s:
        return ''
    if '-----BEGIN ' in s:
        return s
    clean = ''.join(s.split())
    lines = [clean[i:i + 64] for i in range(0, len(clean), 64)]
    return f'-----BEGIN {label}-----\n' + '\n'.join(lines) + f'\n-----END {label}-----\n'


def _rsa2_sign(content_bytes, private_key_raw):
    """使用 SHA256withRSA (RSA2) 对字节串签名，返回 Base64 字符串。"""
    pem = _format_pem(private_key_raw, 'PRIVATE KEY')
    if not pem:
        raise ValueError('未配置支付宝应用私钥')
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        key = serialization.load_pem_private_key(pem.encode('utf-8'), password=None)
        sig = key.sign(content_bytes, padding.PKCS1v15(), hashes.SHA256())
        return base64.b64encode(sig).decode('ascii')
    except ImportError:
        # 本地开发无 cryptography 时的 openssl CLI 兜底
        with tempfile.NamedTemporaryFile('w', suffix='.pem', delete=False, encoding='utf-8') as tf:
            tf.write(pem)
            key_path = tf.name
        try:
            p = subprocess.run(
                ['openssl', 'dgst', '-sha256', '-sign', key_path],
                input=content_bytes, capture_output=True, check=True,
            )
            return base64.b64encode(p.stdout).decode('ascii')
        finally:
            try:
                os.unlink(key_path)
            except OSError:
                pass


def _rsa2_verify(content_bytes, sign_b64, public_key_raw):
    """使用支付宝公钥校验 RSA2 签名。"""
    pem = _format_pem(public_key_raw, 'PUBLIC KEY')
    if not pem or not sign_b64:
        return False
    try:
        sig = base64.b64decode(sign_b64)
    except Exception:
        return False
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        pub = serialization.load_pem_public_key(pem.encode('utf-8'))
        pub.verify(sig, content_bytes, padding.PKCS1v15(), hashes.SHA256())
        return True
    except ImportError:
        with tempfile.NamedTemporaryFile('w', suffix='.pem', delete=False, encoding='utf-8') as kf:
            kf.write(pem)
            pub_path = kf.name
        with tempfile.NamedTemporaryFile('wb', suffix='.sig', delete=False) as sf:
            sf.write(sig)
            sig_path = sf.name
        try:
            p = subprocess.run(
                ['openssl', 'dgst', '-sha256', '-verify', pub_path, '-signature', sig_path],
                input=content_bytes, capture_output=True,
            )
            return p.returncode == 0
        finally:
            for fp in (pub_path, sig_path):
                try:
                    os.unlink(fp)
                except OSError:
                    pass
    except Exception:
        return False


def _alipay_call(method_name, biz_content, cfg=None, notify_url=None):
    """调用支付宝开放平台网关（RSA2 签名）。"""
    cfg = cfg or load_config()
    ap = cfg['alipay']
    if not ap.get('app_id') or not ap.get('private_key'):
        return None, '支付宝参数未配置完整（缺少 APPID 或应用私钥）'
    tz_cn = datetime.timezone(datetime.timedelta(hours=8))
    ts = datetime.datetime.now(tz_cn).strftime('%Y-%m-%d %H:%M:%S')
    params = {
        'app_id': ap['app_id'],
        'method': method_name,
        'format': 'JSON',
        'charset': 'utf-8',
        'sign_type': 'RSA2',
        'timestamp': ts,
        'version': '1.0',
        'biz_content': json.dumps(biz_content, ensure_ascii=False, separators=(',', ':')),
    }
    if notify_url:
        params['notify_url'] = notify_url
    unsigned = '&'.join(f'{k}={params[k]}' for k in sorted(params) if params[k] != '')
    try:
        params['sign'] = _rsa2_sign(unsigned.encode('utf-8'), ap['private_key'])
    except Exception as e:
        return None, f'支付宝 RSA2 签名失败: {e}'
    body = urllib.parse.urlencode(params).encode('utf-8')
    req = urllib.request.Request(
        ap.get('gateway_url') or 'https://openapi.alipay.com/gateway.do',
        data=body,
        headers={'Content-Type': 'application/x-www-form-urlencoded; charset=utf-8'},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode('utf-8', 'replace')
        data = json.loads(raw)
    except Exception as e:
        return None, f'请求支付宝网关失败: {e}'
    resp_key = method_name.replace('.', '_') + '_response'
    res = data.get(resp_key) or {}
    if res.get('code') != '10000':
        msg = res.get('sub_msg') or res.get('msg') or raw[:200]
        return res, f'支付宝返回错误: {msg}'
    return res, None


def alipay_precreate(order, cfg=None):
    """调用支付宝当面付预下单（alipay.trade.precreate），返回 (qr_code, err)。"""
    cfg = cfg or load_config()
    notify_url = config.USER_PUBLIC_ORIGIN.rstrip('/') + '/pay/alipay/notify'
    expire_m = max(5, int(cfg.get('order_expire_minutes') or 20))
    biz = {
        'out_trade_no': order['out_trade_no'],
        'total_amount': f"{float(order['money']):.2f}",
        'subject': order.get('name') or '账户充值',
        'timeout_express': f'{expire_m}m',
    }
    res, err = _alipay_call('alipay.trade.precreate', biz, cfg=cfg, notify_url=notify_url)
    if err:
        return None, err
    qr = res.get('qr_code') or ''
    if not qr:
        return None, '支付宝未返回收款二维码'
    return qr, None


def alipay_query(out_trade_no, cfg=None):
    """主动查询支付宝订单状态（异步回调兜底）。返回 (paid_bool, trade_no, total_amount, err)。"""
    cfg = cfg or load_config()
    res, err = _alipay_call('alipay.trade.query', {'out_trade_no': out_trade_no}, cfg=cfg)
    if err:
        return False, '', '', err
    status = res.get('trade_status') or ''
    paid = status in ('TRADE_SUCCESS', 'TRADE_FINISHED')
    return paid, str(res.get('trade_no') or ''), str(res.get('total_amount') or ''), None


def alipay_verify_notify(params, cfg=None):
    """验签支付宝异步回调 POST 表单参数。"""
    cfg = cfg or load_config()
    pub = cfg['alipay'].get('public_key') or ''
    sign = params.get('sign') or ''
    if not pub or not sign:
        return False
    items = sorted(
        (k, v) for k, v in params.items()
        if k not in ('sign', 'sign_type') and v is not None and v != ''
    )
    unsigned = '&'.join(f'{k}={v}' for k, v in items)
    return _rsa2_verify(unsigned.encode('utf-8'), sign, pub)


# ── 二维码内联 SVG（零外部依赖）──────────────────────────────────────────

def render_qr_svg(text):
    """把付款链接 / 钱包地址渲染成内联 SVG 二维码。"""
    if not text:
        return ''
    try:
        import qrcode
        import qrcode.image.svg
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=2,
        )
        qr.add_data(text)
        qr.make(fit=True)
        img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
        buf = io.BytesIO()
        img.save(buf)
        return buf.getvalue().decode('utf-8', 'replace')
    except Exception:
        return ''


# ── 订单持久化与状态机 ────────────────────────────────────────────────────

def _ensure_orders_loaded():
    global _orders_loaded
    if _orders_loaded:
        return
    path = config.PAYMENT_ORDERS_FILE
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            if isinstance(raw, list):
                for o in raw[-_ORDER_MAX_KEEP:]:
                    if isinstance(o, dict) and o.get('out_trade_no'):
                        _orders[o['out_trade_no']] = o
                        if o.get('tx_hash'):
                            _used_tx_hashes.add(str(o['tx_hash']).lower())
        except Exception as e:
            log.warning('load payment orders failed: %s', e)
    _orders_loaded = True


def _persist_orders_locked():
    path = config.PAYMENT_ORDERS_FILE
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        items = sorted(_orders.values(), key=lambda x: x.get('created_at', 0))[-_ORDER_MAX_KEEP:]
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception as e:
        log.warning('persist payment orders failed: %s', e)


def _expire_stale_locked(now=None):
    now = now or time.time()
    changed = False
    for o in _orders.values():
        if o.get('status') == 'pending' and now >= float(o.get('expires_at') or 0):
            o['status'] = 'expired'
            changed = True
    if changed:
        _persist_orders_locked()


def _allocate_usdt_amount_locked(network, base_usdt, exclude_order_no=None):
    """在当前有效 pending 订单中为指定链分配唯一 2 位小数金额（如 10.00 → 10.01）。"""
    _expire_stale_locked()
    base_cents = max(1, int(round(float(base_usdt) * 100)))
    busy = set()
    for oid, o in _orders.items():
        if oid == exclude_order_no:
            continue
        if o.get('type') in ('usdt', 'gate') and o.get('status') == 'pending' and o.get('usdt_network') == network:
            if o.get('usdt_cents') is not None:
                busy.add(int(o['usdt_cents']))
    for delta in range(0, 200):
        cand = base_cents + delta
        if cand not in busy:
            return cand, f'{cand / 100:.2f}'
    return base_cents, f'{base_cents / 100:.2f}'


def create_or_get_order(epay_params, cfg=None):
    """根据 new-api 传入的 EPay 参数创建或复用收银台订单。返回 (order, err)。"""
    cfg = cfg or load_config()
    out_trade_no = str(epay_params.get('out_trade_no') or '').strip()
    pay_type = str(epay_params.get('type') or '').strip().lower()
    money_str = str(epay_params.get('money') or '0').strip()
    try:
        money = round(float(money_str), 2)
    except ValueError:
        return None, '无效的订单金额'
    if not out_trade_no or money <= 0:
        return None, '订单号或金额无效'

    now = time.time()
    expire_sec = max(300, int(cfg.get('order_expire_minutes') or 20) * 60)

    with _ord_lock:
        _ensure_orders_loaded()
        _expire_stale_locked(now)
        existing = _orders.get(out_trade_no)
        if existing and existing.get('status') in ('pending', 'paid'):
            return copy.deepcopy(existing), None

        order = {
            'out_trade_no': out_trade_no,
            'trade_no': 'GW' + out_trade_no[-18:],
            'pid': str(epay_params.get('pid') or cfg['epay_pid']),
            'type': pay_type,
            'name': str(epay_params.get('name') or '账户充值'),
            'money': f'{money:.2f}',
            'notify_url': str(epay_params.get('notify_url') or ''),
            'return_url': str(epay_params.get('return_url') or (config.USER_PUBLIC_ORIGIN.rstrip('/') + '/wallet')),
            'status': 'pending',
            'notified': False,
            'created_at': int(now),
            'expires_at': int(now + expire_sec),
            'paid_at': 0,
            'tx_hash': '',
            'qr_code': '',
            'usdt_network': '',
            'usdt_address': '',
            'usdt_amount': '',
            'usdt_cents': None,
            'usdt_base': 0.0,
            'payer_note': '',
            'claimed_at': 0,
        }

        if pay_type in ('usdt', 'gate'):
            nets = active_usdt_networks(cfg)
            if not nets:
                return None, '管理员尚未配置任何 USDT / Gate 收款信息，请稍后再试'
            rate = float(cfg['usdt'].get('usdt_cny_rate') or 1.0)
            base_usdt = round(money / rate, 2) if rate > 0 else money
            chosen = None
            if pay_type == 'gate':
                chosen = next((item for item in nets if item[0] == 'gate_internal'), None)
            else:
                chosen = next((item for item in nets if item[0] != 'gate_internal'), None)
            net_key, addr, _ = chosen or nets[0]
            cents, amt_str = _allocate_usdt_amount_locked(net_key, base_usdt, exclude_order_no=out_trade_no)
            order['usdt_network'] = net_key
            order['usdt_address'] = addr
            order['usdt_base'] = base_usdt
            order['usdt_cents'] = cents
            order['usdt_amount'] = amt_str
            order['qr_code'] = _qr_code_for_network(net_key, addr, cfg)
            _orders[out_trade_no] = order
            _persist_orders_locked()
            start_watcher()
            return copy.deepcopy(order), None

        if pay_type == 'alipay':
            if not cfg['alipay'].get('enabled'):
                return None, '支付宝在线充值暂未启用'
            # 释放锁前占位，外部调用放锁外避免阻塞
            _orders[out_trade_no] = order
            _persist_orders_locked()
        else:
            return None, f'不支持的支付方式: {pay_type}'

    # 支付宝当面付预下单（在锁外请求支付宝 API）
    qr, err = alipay_precreate(order, cfg=cfg)
    if err:
        with _ord_lock:
            _orders.pop(out_trade_no, None)
            _persist_orders_locked()
        return None, err
    with _ord_lock:
        if out_trade_no in _orders:
            _orders[out_trade_no]['qr_code'] = qr
            _persist_orders_locked()
            return copy.deepcopy(_orders[out_trade_no]), None
    return None, '订单状态异常'


def switch_usdt_network(out_trade_no, new_network, cfg=None):
    """允许客户在 USDT / Gate 收银台自由切换已启用的网络。"""
    cfg = cfg or load_config()
    net = (new_network or '').strip().lower()
    nets = {k: addr for k, addr, _ in active_usdt_networks(cfg)}
    if net not in nets:
        return None, '该网络未启用'
    with _ord_lock:
        _ensure_orders_loaded()
        _expire_stale_locked()
        o = _orders.get(out_trade_no)
        if not o or o.get('type') not in ('usdt', 'gate'):
            return None, '订单不存在'
        if o.get('status') != 'pending':
            return copy.deepcopy(o), None
        if o.get('usdt_network') == net:
            return copy.deepcopy(o), None
        cents, amt_str = _allocate_usdt_amount_locked(net, o['usdt_base'], exclude_order_no=out_trade_no)
        o['usdt_network'] = net
        o['usdt_address'] = nets[net]
        o['usdt_cents'] = cents
        o['usdt_amount'] = amt_str
        o['qr_code'] = _qr_code_for_network(net, nets[net], cfg)
        _persist_orders_locked()
        return copy.deepcopy(o), None


def claim_order_paid(out_trade_no, note=''):
    """客户在 Gate 站内转账后点击「我已完成转账」登记凭证，便于后台一眼核销。"""
    clean_note = str(note or '').strip()[:80]
    with _ord_lock:
        _ensure_orders_loaded()
        _expire_stale_locked()
        o = _orders.get(out_trade_no)
        if not o:
            return None, '订单不存在'
        if o.get('status') == 'pending':
            o['payer_note'] = clean_note or '客户已标记完成转账'
            o['claimed_at'] = int(time.time())
            _persist_orders_locked()
        return copy.deepcopy(o), None


def get_order(out_trade_no):
    with _ord_lock:
        _ensure_orders_loaded()
        _expire_stale_locked()
        o = _orders.get(out_trade_no)
        return copy.deepcopy(o) if o else None


def list_orders(limit=100):
    with _ord_lock:
        _ensure_orders_loaded()
        _expire_stale_locked()
        items = sorted(_orders.values(), key=lambda x: x.get('created_at', 0), reverse=True)
        return copy.deepcopy(items[:limit])


def notify_new_api(order, cfg=None):
    """通过容器内回环调用 new-api 的 /api/user/epay/notify 完成原子加余额。"""
    cfg = cfg or load_config()
    params = {
        'pid': str(order.get('pid') or cfg['epay_pid']),
        'trade_no': str(order.get('trade_no') or order['out_trade_no']),
        'out_trade_no': str(order['out_trade_no']),
        'type': str(order['type']),
        'name': str(order.get('name') or '账户充值'),
        'money': str(order['money']),
        'trade_status': 'TRADE_SUCCESS',
    }
    params['sign'] = epay_sign(params, cfg['epay_key'])
    params['sign_type'] = 'MD5'
    qs = urllib.parse.urlencode(params)
    path = '/api/user/epay/notify?' + qs

    last_msg = 'unknown'
    for attempt in range(2):
        conn = http.client.HTTPConnection(config.UPSTREAM_HOST, config.UPSTREAM_PORT, timeout=15)
        try:
            conn.request('GET', path, headers={'Host': '127.0.0.1'})
            resp = conn.getresponse()
            body = resp.read().decode('utf-8', 'replace')
            ok = (resp.status == 200 and 'success' in body.lower())
            if ok:
                return True, f'HTTP {resp.status}: {body[:120]}'
            last_msg = f'HTTP {resp.status}: {body[:120]}'
            log.warning('epay notify attempt #%d returned %s', attempt + 1, last_msg)
        except Exception as e:
            last_msg = str(e)
            log.error('epay notify attempt #%d failed: %s', attempt + 1, e)
        finally:
            try:
                conn.close()
            except Exception:
                pass
        if attempt == 0:
            time.sleep(1.2)
    return False, last_msg


def mark_order_paid(out_trade_no, tx_hash='', trade_no='', manual=False):
    """标记订单已支付并回调 new-api 加余额（严格幂等）。返回 (ok, msg, order)。"""
    with _ord_lock:
        _ensure_orders_loaded()
        o = _orders.get(out_trade_no)
        if not o:
            return False, '订单不存在', None
        if o.get('status') == 'paid' and o.get('notified'):
            return True, '订单已完成入账', copy.deepcopy(o)
        if tx_hash:
            o['tx_hash'] = tx_hash
            _used_tx_hashes.add(tx_hash.lower())
        if trade_no:
            o['trade_no'] = trade_no
        elif tx_hash:
            o['trade_no'] = tx_hash[:32]
        if manual and not o.get('tx_hash'):
            o['tx_hash'] = 'MANUAL-' + str(int(time.time()))
        order_copy = copy.deepcopy(o)

    ok, detail = notify_new_api(order_copy)
    with _ord_lock:
        o = _orders.get(out_trade_no)
        if not o:
            return False, '订单丢失', None
        if ok:
            o['status'] = 'paid'
            o['notified'] = True
            o['paid_at'] = int(time.time())
            _persist_orders_locked()
            log.info('order paid & credited: %s (%s %s) tx=%s',
                     out_trade_no, o['type'], o['money'], o.get('tx_hash'))
            return True, '支付确认成功，已自动入账到用户余额', copy.deepcopy(o)
        _persist_orders_locked()
        return False, f'上游入账回调失败: {detail}', copy.deepcopy(o)


# ── USDT 多链只读监听（TRC20 + EVM BSC/Polygon/Arbitrum）──────────────────

def _fetch_trc20_transfers(address, api_key=''):
    """查询 TronGrid 最近确认的 TRC20 USDT 入账列表 [(tx_hash, amount_float, ts_sec), ...]。"""
    contract = USDT_NETWORKS['trc20']['contract']
    url = (f"https://api.trongrid.io/v1/accounts/{urllib.parse.quote(address)}"
           f"/transactions/trc20?only_confirmed=true&only_to=true&limit=30&contract_address={contract}")
    hdr = {'User-Agent': 'gw-usdt-watcher/1.0', 'Accept': 'application/json'}
    if api_key:
        hdr['TRON-PRO-API-KEY'] = api_key
    req = urllib.request.Request(url, headers=hdr)
    with urllib.request.urlopen(req, timeout=12) as r:
        data = json.loads(r.read().decode('utf-8', 'replace'))
    out = []
    for tx in (data.get('data') or []):
        if not isinstance(tx, dict):
            continue
        if (tx.get('to') or '').strip() != address:
            continue
        try:
            raw_val = int(tx.get('value') or 0)
            dec = int((tx.get('token_info') or {}).get('decimals') or 6)
            amt = raw_val / (10 ** dec)
            ts = int(tx.get('block_timestamp') or 0) // 1000
            txid = str(tx.get('transaction_id') or '')
            if txid and amt > 0:
                out.append((txid, amt, ts))
        except Exception:
            continue
    return out


def _evm_rpc_call(rpcs, method, params):
    payload = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode('utf-8')
    last_err = None
    for rpc in rpcs:
        req = urllib.request.Request(
            rpc, data=payload,
            headers={'Content-Type': 'application/json', 'User-Agent': 'gw-usdt-watcher/1.0'},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                res = json.loads(r.read().decode('utf-8', 'replace'))
            if 'result' in res and res['result'] is not None:
                return res['result']
            last_err = res.get('error')
        except Exception as e:
            last_err = e
    raise RuntimeError(f'EVM RPC failed ({method}): {last_err}')


def _fetch_evm_transfers(net_key, address):
    """查询 EVM 链（BSC/Polygon/Arbitrum）最近约 20 分钟内 USDT 入账 [(tx_hash, amount_float, ts_sec), ...]。"""
    meta = USDT_NETWORKS[net_key]
    rpcs = meta['rpcs']
    clean_addr = address.lower().removeprefix('0x')
    if len(clean_addr) != 40:
        return []
    to_topic = '0x' + ('0' * 24) + clean_addr
    latest_hex = _evm_rpc_call(rpcs, 'eth_blockNumber', [])
    latest = int(latest_hex, 16)
    from_blk = max(0, latest - int(meta['lookback_blocks']))
    logs = _evm_rpc_call(rpcs, 'eth_getLogs', [{
        'fromBlock': hex(from_blk),
        'toBlock': 'latest',
        'address': meta['contract'],
        'topics': [_ERC20_TRANSFER_TOPIC, None, to_topic],
    }])
    if not isinstance(logs, list) or not logs:
        return []
    dec = int(meta['decimals'])
    blk_ts_cache = {}
    out = []
    for lg in logs[-30:]:
        try:
            txid = str(lg.get('transactionHash') or '')
            raw_val = int(lg.get('data') or '0x0', 16)
            amt = raw_val / (10 ** dec)
            blk_hex = lg.get('blockNumber') or ''
            if blk_hex not in blk_ts_cache:
                blk = _evm_rpc_call(rpcs, 'eth_getBlockByNumber', [blk_hex, False])
                blk_ts_cache[blk_hex] = int((blk or {}).get('timestamp') or '0x0', 16)
            ts = blk_ts_cache.get(blk_hex, 0)
            if txid and amt > 0:
                out.append((txid, amt, ts))
        except Exception:
            continue
    return out


def _gate_v4_get(path, query_dict, api_key, api_secret):
    """Gate API v4 只读 GET 请求（标准 HMAC-SHA512 鉴权，仅用于查收款记录）。"""
    qs = urllib.parse.urlencode(sorted((str(k), str(v)) for k, v in (query_dict or {}).items()))
    ts = str(int(time.time()))
    body_hash = hashlib.sha512(b'').hexdigest()
    sign_str = f'GET\n{path}\n{qs}\n{body_hash}\n{ts}'
    sig = hmac.new(api_secret.encode('utf-8'), sign_str.encode('utf-8'), hashlib.sha512).hexdigest()
    url = 'https://api.gateio.ws' + path + (('?' + qs) if qs else '')
    req = urllib.request.Request(url, headers={
        'KEY': api_key,
        'Timestamp': ts,
        'SIGN': sig,
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'User-Agent': 'gw-usdt-watcher/1.0',
    })
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def _fetch_gate_transfers(api_key, api_secret, my_uid=''):
    """通过 Gate 只读 API 查询最近 1 小时内 USDT 到账（含 Gate Pay / UID 站内免费转账 / 同站划转）。"""
    if not api_key or not api_secret:
        return []
    now = int(time.time())
    q = {'from': now - 3600, 'to': now + 60}
    out = []
    seen = set()

    # 1. /api/v4/wallet/deposits（包含链上入账 + Gate 站内/GatePay 0 手续费入账）
    try:
        dep_q = dict(q)
        dep_q['currency'] = 'USDT'
        deps = _gate_v4_get('/api/v4/wallet/deposits', dep_q, api_key, api_secret)
        if isinstance(deps, list):
            for rec in deps:
                if not isinstance(rec, dict):
                    continue
                if str(rec.get('currency') or '').upper() != 'USDT':
                    continue
                if str(rec.get('status') or '').upper() not in ('DONE', 'SUCCESS', 'FINISH'):
                    continue
                try:
                    amt = float(rec.get('amount') or 0)
                    ts = int(float(rec.get('timestamp') or 0))
                except (TypeError, ValueError):
                    continue
                rid = str(rec.get('id') or rec.get('txid') or '').strip()
                if not rid or amt <= 0:
                    continue
                txid = 'gate-dep:' + rid
                if txid not in seen:
                    seen.add(txid)
                    out.append((txid, amt, ts))
    except Exception as e:
        log.warning('gate wallet/deposits poll error: %s', e)

    # 2. /api/v4/wallet/push（UID 站内划转记录，尽最大努力兼容）
    try:
        pushes = _gate_v4_get('/api/v4/wallet/push', q, api_key, api_secret)
        if isinstance(pushes, list):
            for rec in pushes:
                if not isinstance(rec, dict):
                    continue
                if str(rec.get('currency') or '').upper() != 'USDT':
                    continue
                st = str(rec.get('status') or '').upper()
                if st and st not in ('DONE', 'SUCCESS', 'FINISH', 'COMPLETED'):
                    continue
                recv_uid = str(rec.get('receive_uid') or '').strip()
                if my_uid and recv_uid and recv_uid != str(my_uid).strip():
                    continue
                try:
                    amt = float(rec.get('amount') or 0)
                    ts = int(float(rec.get('create_time') or rec.get('timestamp') or 0))
                except (TypeError, ValueError):
                    continue
                rid = str(rec.get('id') or '').strip()
                if not rid or amt <= 0:
                    continue
                txid = 'gate-push:' + rid
                if txid not in seen:
                    seen.add(txid)
                    out.append((txid, amt, ts))
    except Exception as e:
        log.debug('gate wallet/push poll skipped: %s', e)

    return out


def poll_pending_usdt_once():
    """扫描所有待支付 USDT / Gate 订单并核对链上与 Gate 站内到账。返回本次新确认的订单数。"""
    cfg = load_config()
    with _ord_lock:
        _ensure_orders_loaded()
        _expire_stale_locked()
        pending = [
            copy.deepcopy(o) for o in _orders.values()
            if o.get('type') in ('usdt', 'gate') and o.get('status') == 'pending'
        ]
        used_snapshot = set(_used_tx_hashes)
    if not pending:
        return 0

    gate_key = (cfg['usdt'].get('gate_api_key') or '').strip()
    gate_sec = (cfg['usdt'].get('gate_api_secret') or '').strip()
    gate_uid = ((cfg['usdt'].get('addresses') or {}).get('gate_internal') or '').strip()
    gate_txs_cache = None

    def get_gate_txs():
        nonlocal gate_txs_cache
        if gate_txs_cache is None:
            gate_txs_cache = _fetch_gate_transfers(gate_key, gate_sec, gate_uid) if (gate_key and gate_sec) else []
        return gate_txs_cache

    # 按 (network, address) 分组，减少重复查链
    groups = {}
    for o in pending:
        net_k = o.get('usdt_network') or ''
        addr_k = o.get('usdt_address') or ''
        if net_k and (addr_k or net_k == 'gate_internal'):
            groups.setdefault((net_k, addr_k), []).append(o)

    confirmed = 0
    for (net_key, addr), ord_list in groups.items():
        meta = USDT_NETWORKS.get(net_key)
        if not meta:
            continue
        txs = []
        try:
            if meta['kind'] == 'gate':
                txs = list(get_gate_txs())
            elif meta['kind'] == 'tron':
                txs = _fetch_trc20_transfers(addr, cfg['usdt'].get('trongrid_api_key') or '')
                if gate_key and gate_sec:
                    txs.extend(get_gate_txs())
            else:
                txs = _fetch_evm_transfers(net_key, addr)
                if gate_key and gate_sec:
                    txs.extend(get_gate_txs())
        except Exception as e:
            log.warning('usdt watch %s error: %s', net_key, e)
            if gate_key and gate_sec:
                txs = list(get_gate_txs())
            else:
                continue

        for o in ord_list:
            target_amt = float(o.get('usdt_amount') or 0)
            min_ts = int(o.get('created_at') or 0) - 30
            for txid, amt, ts in txs:
                if txid.lower() in used_snapshot:
                    continue
                if ts and ts < min_ts:
                    continue
                if abs(amt - target_amt) <= 0.0005:
                    used_snapshot.add(txid.lower())
                    ok, _, _ = mark_order_paid(o['out_trade_no'], tx_hash=txid, trade_no=txid[:32])
                    if ok:
                        confirmed += 1
                    break
    return confirmed


def poll_order_on_demand(out_trade_no):
    """收银台轮询时按需触发一次即时核验（每订单 5 秒节流）。"""
    now = time.time()
    o = get_order(out_trade_no)
    if not o or o.get('status') != 'pending':
        return o
    if now - _last_poll_ts.get(out_trade_no, 0) < 5:
        return o
    _last_poll_ts[out_trade_no] = now
    if o.get('type') in ('usdt', 'gate'):
        try:
            poll_pending_usdt_once()
        except Exception:
            pass
    elif o.get('type') == 'alipay':
        try:
            paid, trade_no, total_amt, err = alipay_query(out_trade_no)
            if paid and not err:
                try:
                    amt_ok = abs(float(total_amt) - float(o['money'])) <= 0.01
                except ValueError:
                    amt_ok = True
                if amt_ok:
                    mark_order_paid(out_trade_no, tx_hash=trade_no, trade_no=trade_no)
        except Exception:
            pass
    return get_order(out_trade_no)


def _watcher_loop():
    while True:
        try:
            with _ord_lock:
                _ensure_orders_loaded()
                _expire_stale_locked()
                has_pending = any(
                    o.get('type') in ('usdt', 'gate') and o.get('status') == 'pending'
                    for o in _orders.values()
                )
            if has_pending:
                poll_pending_usdt_once()
                time.sleep(6)
            else:
                time.sleep(15)
        except Exception as e:
            log.warning('usdt watcher loop error: %s', e)
            time.sleep(10)


def test_watchers(cfg=None):
    """管理端一键测试 Gate 只读 API 与已启用 USDT 链上 RPC 连通性与耗时。"""
    cfg = cfg or load_config()
    results = []
    nets = active_usdt_networks(cfg)
    gate_key = (cfg['usdt'].get('gate_api_key') or '').strip()
    gate_sec = (cfg['usdt'].get('gate_api_secret') or '').strip()
    gate_uid = ((cfg['usdt'].get('addresses') or {}).get('gate_internal') or '').strip()

    for net_key, addr, meta in nets:
        t0 = time.time()
        try:
            if meta['kind'] == 'gate':
                if not (gate_key and gate_sec):
                    results.append({
                        'channel': 'gate_internal', 'label': meta['short'],
                        'ok': True, 'mode': 'manual', 'ms': 0,
                        'detail': 'UID 已配置（未填 Gate 只读 API，当前为手动核验模式）',
                    })
                    continue
                now = int(time.time())
                deps = _gate_v4_get('/api/v4/wallet/deposits', {'currency': 'USDT', 'from': now - 3600, 'to': now + 60}, gate_key, gate_sec)
                pushes = _gate_v4_get('/api/v4/wallet/push', {'from': now - 3600, 'to': now + 60}, gate_key, gate_sec)
                ms = int((time.time() - t0) * 1000)
                d_cnt = len(deps) if isinstance(deps, list) else 0
                p_cnt = len(pushes) if isinstance(pushes, list) else 0
                results.append({
                    'channel': 'gate_internal', 'label': meta['short'],
                    'ok': True, 'mode': 'auto', 'ms': ms,
                    'detail': f'只读 API 连通正常（近1小时 deposits={d_cnt}, push={p_cnt}，UID={gate_uid}）',
                })
            elif meta['kind'] == 'tron':
                txs = _fetch_trc20_transfers(addr, cfg['usdt'].get('trongrid_api_key') or '')
                ms = int((time.time() - t0) * 1000)
                results.append({
                    'channel': net_key, 'label': meta['short'],
                    'ok': True, 'mode': 'auto', 'ms': ms,
                    'detail': f'TronGrid 连通正常（近期入账={len(txs)}）',
                })
            else:
                txs = _fetch_evm_transfers(net_key, addr)
                ms = int((time.time() - t0) * 1000)
                results.append({
                    'channel': net_key, 'label': meta['short'],
                    'ok': True, 'mode': 'auto', 'ms': ms,
                    'detail': f'公开 RPC 连通正常（近期入账={len(txs)}）',
                })
        except Exception as e:
            ms = int((time.time() - t0) * 1000)
            results.append({
                'channel': net_key, 'label': meta['short'],
                'ok': False, 'mode': 'error', 'ms': ms,
                'detail': str(e)[:180],
            })
    return results


def start_watcher():
    global _watcher_started
    if _watcher_started:
        return
    _watcher_started = True
    threading.Thread(target=_watcher_loop, daemon=True, name='usdt-watcher').start()
