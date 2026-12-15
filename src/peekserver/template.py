# template.py — 固定页面模板（壳代码写死，调用方不参与页面结构）
#：本模块从 server.py 拆出（**纯搬移，无行为变更**）——UI 重写要频繁改动模板，
# 独立文件才有干净的 diff；build.sh 按 ORDER 拼接，保证合并产物里
# `_INDEX_TEMPLATE` / `_SINGLE_OVERLAY` 仍在全局空间。
# 模板内长行**有意为之**（HTML/CSS/JS 单行压缩内联，防外部依赖），故 pyproject 对本文件
# 豁免 E501；改模板后务必跑真机路由测试与真实浏览器几何回归（规格）。

import re

# ===== 固定模板=====
# 壳代码写死、调用方不参与结构；零外部依赖（无 CDN / 无字体 / 无外部图片，图标内联）。
# 占位符用 __XXX__ token。
# 规格与验收判据。
#  预览形态（灯箱 iframe 内的用户文档 / 单文件页）的**根滚动条**样式：与 同款
# （细圆角 + 悬停显形 + 触屏常显），但颜色必须**写死成中性灰**——那份文档里没有我们的
# 主题变量 `--muted`。**它会作为 JS 字符串字面量的值插入模板，故不得含引号或换行。**
_SB_INJECT_CSS = (
    ":root{scrollbar-width:thin;scrollbar-color:transparent transparent;}"
    ":root:hover{scrollbar-color:rgba(148,153,173,.45) transparent;}"
    ":root::-webkit-scrollbar{width:12px;height:12px;}"
    ":root::-webkit-scrollbar-track{background:transparent;}"
    ":root::-webkit-scrollbar-thumb{background:transparent;border:3px solid transparent;"
    "background-clip:padding-box;border-radius:999px;}"
    ":root:hover::-webkit-scrollbar-thumb{background:rgba(148,153,173,.42);background-clip:padding-box;}"
    ":root::-webkit-scrollbar-thumb:hover{background:rgba(148,153,173,.72);background-clip:padding-box;}"
    "@media (hover:none){:root{scrollbar-color:rgba(148,153,173,.45) transparent;}"
    ":root::-webkit-scrollbar-thumb{background:rgba(148,153,173,.42);background-clip:padding-box;}}"
)

# 注入器：画廊灯箱的 iframe 与单文件页共用同一份代码（两处各自作用域内定义，互不冲突）。
# **尊重用户产物**：注入前先扫该文档的样式表——已自带滚动条规则就让位；读不到（跨域）保守跳过。
_SB_INJECT_JS = """
function _sbFit(d){
  try{
    var sh=d.styleSheets;
    for(var i=0;i<sh.length;i++){
      var rs=null;try{rs=sh[i].cssRules;}catch(e){return false;}
      if(!rs)return false;
      for(var j=0;j<rs.length;j++){var t=rs[j].cssText||"";
        if(t.indexOf("-webkit-scrollbar")>=0||t.indexOf("scrollbar-width")>=0
           ||t.indexOf("scrollbar-color")>=0)return false;}
    }
  }catch(e){return false;}
  return true;
}
function _sbInject(d){
  try{
    if(!d||d.getElementById("peek-sb"))return;
    if(!_sbFit(d))return;
    var host=d.head||d.documentElement;if(!host)return;   /* SVG 文档没有 head*/
    var s=d.createElement("style");s.id="peek-sb";s.textContent=SB_CSS;
    host.insertBefore(s,host.firstChild);
  }catch(e){}
}
function _sbBackdrop(d){
  /* 白底兜底：iframe 里**页面自己没写背景**时画布是透明的（实测会落成暗底黑字），
     故补一层白色画布——但**必须注入到文档内部**，不能放在 iframe 元素上：元素白底+圆角
     会让 Chrome 在圆角抗锯齿处混出亮边（实测角部最亮 78/255 → 25）。只在灯箱 iframe 调用；
     单文件预览是顶层文档，画布本来就是白的，不需要。*/
  try{
    if(!d||d.getElementById("peek-bd"))return;
    var w=d.defaultView;if(!w)return;
    var has=function(e){if(!e)return false;
      var c=w.getComputedStyle(e).backgroundColor;
      return !!c&&c!=="rgba(0, 0, 0, 0)"&&c!=="transparent";};
    if(has(d.documentElement)||has(d.body))return;      /* 页面自带背景：不插手*/
    var host=d.head||d.documentElement;if(!host)return;
    var s=d.createElement("style");s.id="peek-bd";s.textContent=":root{background:#fff}";
    host.insertBefore(s,host.firstChild);
  }catch(e){}
}
"""

try:
    from ._page import (  # noqa: E402, F401
        _INDEX_TEMPLATE,
        _LOGIN_TEMPLATE,
        _SHARE_UNLOCK_TEMPLATE,
        _TOOL_CSS,
    )
except ImportError:
    pass  # 合并模式：_page.py 先拼接，名字已在全局空间

#  / 模板占位符统一单次扫描替换（替代链式 .replace）。
# 只识别 `__[A-Z0-9_]+__`；mapping 缺失的 token 原样保留；值统一 str() 写入，
# 且插入值不再参与后续替换——避免用户/目录名里的 `__FILES__` 等被二次展开。
_PLACEHOLDER_RE = re.compile(r"__[A-Z0-9_]+__")


def _render_placeholders(template, mapping):
    """按 `__[A-Z0-9_]+__` 单次扫描模板并查表替换。"""

    def _sub(match):
        token = match.group(0)
        if token in mapping:
            return str(mapping[token])
        return token
    return _PLACEHOLDER_RE.sub(_sub, template)


# 预览形态（灯箱 iframe / 单文件页）的滚动条/白底注入代码由这两份共享，
# 模板里的 __SB_CSS__/__SB_JS__ 在这里替换掉（生成物 _page.py 只含占位符）。
_INDEX_TEMPLATE = _render_placeholders(
    _INDEX_TEMPLATE,
    {"__SB_CSS__": _SB_INJECT_CSS, "__SB_JS__": _SB_INJECT_JS})

#：单文件媒体（视频/音频）的**裸播放页**内容。与 HTML 的"裸 serve"同机理
# ——单个媒体的 URL 本身就是播放器，不必先进画廊再点灯箱。
# **复用** `_SINGLE_OVERLAY` 的胶囊/关闭确认/倒计时（经 `__PEEK_SINGLE_BODY__` 注入），
# 所以这里只管播放器本体与失败回退，不复制那份交互逻辑（复制必然两处漂移）。
# 继承 取舍：原生控件、`preload="metadata"`、**不设 autoplay**、只流字节不转码；
# 解码失败给**可操作**提示（下载 / 新窗口），不假装能播。
_SINGLE_MEDIA_BODY = """<style>
html,body{margin:0;min-height:100%;background:#0a0c0a;color:#c6d2c6;font-family:"SF Mono",Menlo,Consolas,"Cascadia Code","Courier New",monospace;}
html,body{scrollbar-width:thin;scrollbar-color:#2a342a transparent;}
#peekPage{min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:26px 18px 74px;box-sizing:border-box;}
#peekPage video,#peekPage audio{width:min(92vw,1100px);max-width:100%;}
#peekPage video{max-height:76vh;background:#000;border-radius:2px;box-shadow:0 18px 44px -20px rgba(0,0,0,.8);}
#peekPage .nm{font-size:12px;color:#c6d2c6;word-break:break-all;text-align:center;max-width:min(92vw,1100px);}
#peekPage .row{display:flex;gap:8px;flex-wrap:wrap;justify-content:center;}
#peekPage a.b{font-size:12px;text-decoration:none;border-radius:2px;padding:5px 11px;border:1px solid #2a342a;background:#0f120f;color:#c6d2c6;}
#peekPage a.b:hover{border-color:#7ee787;color:#7ee787;}
#peekPage a.b.primary{border-color:#7ee787;color:#7ee787;background:#0f120f;}
#peekPage a.b.primary:hover{background:#7ee787;color:#0a0c0a;}
#peekPage .fb{display:none;max-width:min(92vw,760px);text-align:center;font-size:12px;line-height:1.8;color:#ff7b72;border:1px solid #ff7b72;background:rgba(255,123,114,.08);border-radius:2px;padding:10px 14px;}
#peekPage .fb.on{display:block;}
</style>
<div id="peekPage">
  __PEEK_MEDIA_TAG__
  <div class="nm"><bdi>__PEEK_MEDIA_NAME__</bdi></div>
  <div class="row">
    <a class="b primary" id="peekDl" href="__PEEK_MEDIA_DL__" download="__PEEK_MEDIA_NAME__">下载</a>
    <a class="b" id="peekOpen" href="__PEEK_MEDIA_SRC__" target="_blank" rel="noopener">新窗口打开</a>
  </div>
  <div class="fb" id="peekFb">浏览器解不了这个文件（多见于编码不被支持，如 H.265/HEVC、.mov）。<br>请下载后用本地播放器打开。</div>
</div>
<script>
(function(){
  var m=document.getElementById('peekMedia'),fb=document.getElementById('peekFb');
  if(m){m.addEventListener('error',function(){fb.classList.add('on');});}
})();
</script>
"""

# 单文件（HTML/SVG）模式的**悬浮覆盖层**：单文件走"裸 serve"分支，
# 页面里没有模板壳，也就没有工具条/TTL 胶囊/关闭入口——用户只能等 TTL 到点或回
# 终端敲 peekserver close。这里在不改变原文件渲染方式的前提下，只注入一条 fixed 胶囊：
# 倒计时 + 点击关闭（确认后 POST /<token>/close，与模板页同一条路由）。
# 刻意**不塞**列表/提交/主题等工具条按钮：单文件模式没有多选语义，塞进来只是噪音。
# 占位符风格沿用模板（__XXX__ + _render_placeholders），HTML 插在 `</body>` 之后 / SVG 追加末尾。
_SINGLE_OVERLAY = _render_placeholders("""<style>
#peekBar{position:fixed;right:16px;bottom:16px;z-index:2147483647;display:flex;align-items:center;gap:8px;font-family:"SF Mono",Menlo,Consolas,"Cascadia Code","Courier New",monospace;font-size:11px;}
#peekBar .pk{display:inline-flex;align-items:center;background:rgba(15,18,15,.94);color:#c6d2c6;border:1px solid #2a342a;border-radius:2px;padding:4px 9px;box-shadow:0 10px 26px -12px rgba(0,0,0,.7);backdrop-filter:blur(6px);font-variant-numeric:tabular-nums;white-space:nowrap;}
#peekBar #peekTtl{cursor:pointer;}
#peekBar #peekTtl:hover{background:#7ee787;border-color:#7ee787;color:#0a0c0a;}
#peekBar #peekTtl.ending{color:#ff7b72;border-color:#ff7b72;background:rgba(255,123,114,.10);}
#peekOv{position:fixed;inset:0;background:rgba(0,0,0,.62);display:none;align-items:center;justify-content:center;z-index:2147483647;padding:30px;font-family:"SF Mono",Menlo,Consolas,"Cascadia Code","Courier New",monospace;}
#peekOv.open{display:flex;}
#peekOv .box{background:#0f120f;color:#c6d2c6;border:1px solid #2a342a;border-radius:2px;max-width:460px;width:100%;overflow:hidden;box-shadow:0 24px 80px rgba(0,0,0,.7);}
#peekOv .hd{padding:10px 14px;border-bottom:1px solid #2a342a;display:flex;justify-content:space-between;align-items:center;font-size:13px;background:#0b0e0b;}
#peekOv .bd{padding:14px;font-size:12px;line-height:1.7;color:#8a978a;}
#peekOv .ft{padding:10px 14px;border-top:1px solid #2a342a;display:flex;gap:6px;justify-content:flex-end;}
#peekOv .b{font-size:12px;border-radius:2px;padding:4px 10px;cursor:pointer;border:1px solid #2a342a;background:#0f120f;color:#c6d2c6;}
#peekOv .b:hover{border-color:#7ee787;color:#7ee787;}
#peekOv .b.danger{color:#ff7b72;border-color:#ff7b72;}
#peekOv .b.danger:hover{background:#ff7b72;color:#0a0c0a;}
#peekToast{position:fixed;left:50%;bottom:64px;transform:translateX(-50%);background:#0f120f;border:1px solid #2a342a;color:#c6d2c6;font-size:11px;padding:6px 12px;border-radius:2px;z-index:2147483647;opacity:0;transition:opacity .25s;pointer-events:none;font-family:"SF Mono",Menlo,Consolas,"Courier New",monospace;}
#peekToast.show{opacity:1;}
</style>
__PEEK_SINGLE_BODY__<div id="peekBar">
  <span class="pk" id="peekTtl" data-ttl-left="__TTL_LEFT__" title="剩余时间 · 点击关闭服务（确认后链接立即失效）">__TTL__</span>
</div>
<div id="peekOv">
  <div class="box">
    <div class="hd"><span>关闭预览服务？</span><span class="b" id="peekOvX">关闭 ×</span></div>
    <div class="bd">关闭后本链接立即失效，预览服务停止；文件本身不受影响，需要时可重新预览。</div>
    <div class="ft"><span class="b" id="peekOvNo">取消</span><span class="b danger" id="peekOvYes">确认关闭</span></div>
  </div>
</div>
<div id="peekToast"></div>
<script>
(function(){
  var TOKEN='__TOKEN__';
  var ttl=document.getElementById('peekTtl'),ov=document.getElementById('peekOv'),toast=document.getElementById('peekToast');
  /* 单文件预览（HTML/SVG/媒体）也是"预览形态"：页面根滚动条套用同一套样式，
     同样是同源注入、同样尊重页面自带的滚动条规则（见 _sbFit）。*/
  var SB_CSS="__SB_CSS__";
__SB_JS__
  _sbInject(document);
  var toastT=null;
  function flash(m){toast.textContent=m;toast.classList.add('show');clearTimeout(toastT);toastT=setTimeout(function(){toast.classList.remove('show');},2600);}
  function openOv(){ov.classList.add('open');}
  function closeOv(){ov.classList.remove('open');}
  ttl.onclick=openOv;
  document.getElementById('peekOvX').onclick=closeOv;
  document.getElementById('peekOvNo').onclick=closeOv;
  ov.addEventListener('click',function(e){if(e.target===ov)closeOv();});
  document.getElementById('peekOvYes').onclick=function(){
    fetch('/'+TOKEN+'/close',{method:'POST'})
      .then(function(r){return r.json();})
      .then(function(j){closeOv();flash(j&&j.success?'预览服务已关闭，链接失效':'关闭失败，请重试');})
      .catch(function(){closeOv();flash('已关闭或无法连接（服务已停止）');});
  };
  /* TTL 实时倒计时：初值由服务端按 expires 注入（免客户端时钟偏差，同模板页）；
     ttl=0 → -1，展示静态"不自动关闭"（胶囊仍可点击关闭）。*/
  var left=parseInt(ttl.getAttribute('data-ttl-left')||'-1',10);
  if(left<0)return;
  function fmt(s){var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),c=s%60;
    return (h?h+':'+(m<10?'0':'')+m:String(m))+':'+(c<10?'0':'')+c;}
  var timer=setInterval(function(){
    if(left<=0){ttl.textContent='已过期';ttl.classList.add('ending');clearInterval(timer);return;}
    ttl.textContent=fmt(left);
    ttl.classList.toggle('ending',left<=60);
    left--;
  },1000);
})();
</script>
""", {"__SB_CSS__": _SB_INJECT_CSS, "__SB_JS__": _SB_INJECT_JS})
