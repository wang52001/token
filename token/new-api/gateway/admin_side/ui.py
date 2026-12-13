"""gateway/admin_side/ui.py - 管理端页面快捷入口注入（适配 new-api v1.0.0-rc.35）

在管理端页面（new-api-admin.jdhsf.top）注入醒目的顶栏 + 侧边栏顶部快捷入口：
  - ⚙ 路由与费率（/gw-admin/console）：调整三渠道路由与前后台双价倍率
  - 🔐 登录会话（/gw-admin/sessions）：查看所有在线设备并定向/批量踢出
  - 💬 对话记录（/gw-admin/conversations）：查看网关对话审计日志

同时保留管理端原版核心导航（渠道 / 用户 / 兑换码 / 日志 / 安全与访问等），
仅在未登录页面（/sign-in 等）不重复插入侧边栏卡片。与 user_side/ui.py 互不引用。
"""

_SNIPPET = (
    '<script>(function(){if(window.__gwAdminPanelInit)return;window.__gwAdminPanelInit=1;'
    'function mkLink(href,text,bg,compact){'
    'var a=document.createElement("a");a.href=href;a.textContent=text;'
    'if(compact){'
    'a.style.cssText="display:inline-flex;align-items:center;padding:4px 10px;border-radius:6px;'
    'background:"+bg+";color:#fff;font-weight:600;text-decoration:none;font-size:12px;line-height:1.4;'
    'white-space:nowrap;box-shadow:0 1px 2px rgba(0,0,0,.25)";'
    '}else{'
    'a.style.cssText="display:block;padding:8px 10px;border-radius:7px;background:"+bg+";color:#fff;'
    'text-align:center;font-weight:600;text-decoration:none;font-size:13px;line-height:1.3;'
    'box-shadow:0 1px 2px rgba(0,0,0,.25)";'
    '}return a;}'
    'function inject(){'
    'var p=location.pathname||"";'
    'if(p.indexOf("/sign-in")===0||p.indexOf("/sign-up")===0||p.indexOf("/forgot")===0)return;'
    # 1) 侧边栏最顶部置顶卡片（不用滚屏一眼可见）
    'var aside=document.querySelector("aside,[data-sidebar=sidebar],[data-slot=sidebar]");'
    'if(aside&&!document.getElementById("__gwAdminSideBox")){'
    'var box=document.createElement("div");box.id="__gwAdminSideBox";'
    'box.style.cssText="display:flex;flex-direction:column;gap:6px;padding:10px 10px 8px;'
    'margin:6px 8px;border-radius:10px;background:rgba(30,41,59,.92);'
    'border:1px solid rgba(56,189,248,.35)";'
    'var hd=document.createElement("div");hd.textContent="中转站网关控制";'
    'hd.style.cssText="font-size:11px;font-weight:700;color:#7dd3fc;letter-spacing:.5px;padding:0 2px";'
    'box.appendChild(hd);'
    'box.appendChild(mkLink("/gw-admin/console","⚙ 路由与费率（改倍率）","#1677ff",false));'
    'box.appendChild(mkLink("/gw-admin/sessions","🔐 登录会话（踢设备）","#0284c7",false));'
    'box.appendChild(mkLink("/gw-admin/conversations","💬 对话记录审计","#334155",false));'
    'var target=aside.querySelector("[data-sidebar=content],[data-slot=sidebar-content],nav")||aside;'
    'target.insertBefore(box,target.firstChild);}'
    # 2) 顶部栏常驻快捷胶囊（窄屏或折叠侧边栏时也一眼可见）
    'var hdr=document.querySelector("header");'
    'if(hdr&&!document.getElementById("__gwAdminTopBar")){'
    'var bar=document.createElement("div");bar.id="__gwAdminTopBar";'
    'bar.style.cssText="display:inline-flex;align-items:center;gap:6px;margin-left:10px;flex-shrink:0";'
    'bar.appendChild(mkLink("/gw-admin/console","⚙ 路由与费率","#1677ff",true));'
    'bar.appendChild(mkLink("/gw-admin/sessions","🔐 登录会话","#0284c7",true));'
    'bar.appendChild(mkLink("/gw-admin/conversations","💬 对话记录","#334155",true));'
    'var nav=hdr.querySelector("nav");'
    'if(nav&&nav.parentElement){nav.parentElement.insertBefore(bar,nav.nextSibling);}'
    'else{hdr.appendChild(bar);}}'
    '}'
    'new MutationObserver(inject).observe(document.documentElement,{childList:true,subtree:true});'
    'document.addEventListener("DOMContentLoaded",inject);'
    'setTimeout(inject,400);setTimeout(inject,1200);inject();})();</script>'
).encode('utf-8')


def inject_page(body):
    """在管理端 SPA 页面 HTML 的 </body> 前注入置顶快捷入口脚本。"""
    idx = body.rfind(b'</body>')
    if idx == -1:
        return body
    return body[:idx] + _SNIPPET + body[idx:]
