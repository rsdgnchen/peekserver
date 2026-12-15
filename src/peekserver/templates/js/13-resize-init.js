function initSidebarWidth(){
  var rz=$("sdResizer"),side=$("sidebar");
  if(!rz||!side)return;
  var MIN=210,MAX=460,KEY="peek-side-w";
  function pc(){return !!(window.matchMedia&&window.matchMedia("(min-width:821px)").matches);}
  function maxW(){return Math.max(MIN,Math.min(MAX,window.innerWidth-360));}
  function apply(w){
    w=Math.max(MIN,Math.min(maxW(),Math.round(w||MIN)));
    document.documentElement.style.setProperty("--sidebar-w",w+"px");
    return w;
  }
  var stored=parseInt(lsGet(KEY)||"",10),lastW=MIN;
  if(pc()&&stored>=MIN)lastW=apply(stored);
  var dragging=false,startX=0,startW=0;
  function move(e){
    if(!dragging)return;
    lastW=apply(startW+(e.clientX-startX));
  }
  function end(){
    if(!dragging)return;
    dragging=false;
    document.documentElement.classList.remove("sd-resizing");
    document.removeEventListener("pointermove",move);
    document.removeEventListener("pointerup",end);
    document.removeEventListener("pointercancel",end);
    lsSet(KEY,String(lastW));
  }
  rz.addEventListener("pointerdown",function(e){
    if(!pc()||(e.pointerType==="mouse"&&e.button!==0))return;
    e.preventDefault();
    dragging=true;startX=e.clientX;startW=side.getBoundingClientRect().width;
    document.documentElement.classList.add("sd-resizing");
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",end);
    document.addEventListener("pointercancel",end);
  });
  rz.addEventListener("dblclick",function(){
    if(!pc())return;
    lastW=apply(MIN);lsSet(KEY,String(lastW));
  });
  window.addEventListener("resize",function(){
    if(!pc()||dragging)return;
    var w=parseInt(lsGet(KEY)||"",10);
    lastW=apply(w>=MIN?w:MIN);
  });
}


function initPreviewWidth(){
  var rz=$("pvResizer");if(!rz)return;
  var MIN=360,MAX=960,KEY="peek-pv-w2";
  function pc(){return !!(window.matchMedia&&window.matchMedia("(min-width:1001px)").matches);}
  function pane(){var u=$("utilPane");return (u&&!u.hidden)?u:$("pvPane");}
  function defaultW(){return Math.max(420,Math.min(920,Math.round(window.innerWidth*0.48)));}
  function maxW(){
    var side=$("sidebar");
    var sw=document.documentElement.classList.contains("sd-off")?0:(side?side.getBoundingClientRect().width:210);
    return Math.max(MIN,Math.min(MAX,window.innerWidth-sw-420));
  }
  function apply(w){
    w=Math.max(MIN,Math.min(maxW(),Math.round(w)));
    document.documentElement.style.setProperty("--pv-w",w+"px");
    rz.setAttribute("aria-valuenow",String(w));
    return w;
  }
  var stored=parseInt(lsGet(KEY)||"",10),lastW=0;
  var dragging=false,startX=0,startW=0;
  if(pc())lastW=apply(stored>=MIN?stored:defaultW());
  function move(e){if(!dragging)return;lastW=apply(startW-(e.clientX-startX));}
  function end(){
    if(!dragging)return;
    dragging=false;
    document.documentElement.classList.remove("pv-resizing");
    document.removeEventListener("pointermove",move);
    document.removeEventListener("pointerup",end);
    document.removeEventListener("pointercancel",end);
    lsSet(KEY,String(lastW));
  }
  rz.addEventListener("pointerdown",function(e){
    if(!pc()||(e.pointerType==="mouse"&&e.button!==0))return;
    e.preventDefault();
    var p=pane();if(!p)return;
    dragging=true;startX=e.clientX;startW=p.getBoundingClientRect().width;
    document.documentElement.classList.add("pv-resizing");
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",end);
    document.addEventListener("pointercancel",end);
  });
  rz.addEventListener("dblclick",function(){
    if(!pc())return;
    try{localStorage.removeItem(KEY);}catch(e){}
    lastW=apply(defaultW());
  });
  rz.addEventListener("keydown",function(e){
    if(!pc())return;
    if(e.key==="ArrowLeft"||e.key==="ArrowRight"){
      e.preventDefault();
      lastW=apply(lastW+(e.key==="ArrowLeft"?16:-16));
      lsSet(KEY,String(lastW));
    }else if(e.key==="Home"){
      e.preventDefault();
      try{localStorage.removeItem(KEY);}catch(err){}
      lastW=apply(defaultW());
    }
  });
  window.addEventListener("resize",function(){
    if(!pc()||dragging)return;
    var w=parseInt(lsGet(KEY)||"",10);
    lastW=apply(w>=MIN?w:defaultW());
  });
}

function initRecv(){
  if(!RECV_VIEW)return;
  var fi=$("recvFile");
  fi.onchange=function(){upStart(fi.files,{recv:true});fi.value="";};
  recvSync();
}
function initUsb(){
  if(!USB_VIEW)return;
  ["ttl","sysSep","sysHead","fSys","pluginsSep","pluginsHead","fPlugins","fSets",
   "pathsBtn","hostingBtn","shareBtn","lbHosting","lbShare"].forEach(function(id){
    var e=$(id);if(e)e.hidden=true;});
  var del=$("trashBtn");
  if(del){del.textContent="delete";del.title="永久删除";}
  var fs=$("fSets");if(fs)fs.hidden=true;
}
function init(){
  var sv=lsGet(LS.view);state.view=(sv==="grid")?"grid":"list";
  var ss=lsGet(LS.sort);
  if(ss&&ss.indexOf(":")>0){var p=ss.split(":");state.sort.key=p[0];state.sort.dir=p[1]==="asc"?"asc":"desc";}
  else{state.sort.key="name";state.sort.dir="asc";}
  var sz=parseInt(lsGet(LS.size)||"",10);
  state.pageSize=PAGE_SIZES.indexOf(sz)>=0?sz:100;   /* 旧 50/200 迁移到 100*/
  var st=lsGet(LS.theme)||lsGet("ds-preview-theme");
  if(st!=="light"&&st!=="dark")st=document.documentElement.dataset.theme||"light";
  applyTheme(st==="light",false);
  applyShareMode();
  initUsb();
  syncAcctAction();
  paintIcons();
  initRecv();
  var _hb=$("hiddenToggle");
  if(_hb){
    if(!SERVICE){_hb.hidden=true;}
    else{
      _hb.innerHTML=svgIcon(SHOW_HIDDEN?"eye":"eye-off",16);
      _hb.setAttribute("aria-pressed",SHOW_HIDDEN?"true":"false");
      _hb.title=SHOW_HIDDEN?"隐藏隐藏文件":"显示隐藏文件";
    }
  }
  $("sort").value=state.sort.key;
  $("sortDir").innerHTML=svgIcon(state.sort.dir==="asc"?"arrow-up":"arrow-down",14);
  syncView();syncZoomAvail();initSidebarWidth();initPreviewWidth();render();syncSidebarBtn();
  /* 浏览器刷新后回到离开前的插件；插件已不可用时清掉记录。*/
  var _pvSaved=_pluginViewSaved();
  if(_pvSaved){
    if(pluginById(_pvSaved))openPlugin(_pvSaved);
    else _pluginViewRemember("");
  }
  if(!RECV_VIEW){
    loadFilterSets();                          /* 自定义筛选集（服务端持久化）*/
  }
  watchButtonSeps(document.querySelector("#actionbar > .sp:not(.pvacts)"));
  /* 所有 .smft footer（分享/历史/hosting）+ 预览头文本开关；未来同款 footer 自动覆盖*/
  Array.prototype.forEach.call(document.querySelectorAll(".smft .sp"),function(sp){
    watchButtonSeps(sp);
  });
  watchButtonSeps(document.querySelector(".pvh-facts"));
  /* 命令栏确认按钮之间补 `·`（与列表底栏同款）*/
  watchButtonSeps($("cmdActs"));
  watchButtonSeps(document.querySelector("#pluginBanner .sp"));
  /* 其余文本按钮组——手机详情抽屉*/
  watchButtonSeps($("xacts"));
  Array.prototype.forEach.call(document.querySelectorAll(".modal .mft"),function(m){
    watchButtonSeps(m);
  });
  (function(){
    var mClose=$("ttl"),ttlVal=$("ttlVal"),left=parseInt(mClose.getAttribute("data-ttl-left")||"-1",10);
    if(left<0)return;
    function f(s){var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),c=s%60;
      return (h?h+":"+(m<10?"0":"")+m:String(m))+":"+(c<10?"0":"")+c;}
    var timer=setInterval(function(){
      if(left<=0){ttlVal.textContent="--";mClose.classList.add("ending");clearInterval(timer);return;}
      ttlVal.textContent=f(left);
      mClose.classList.toggle("ending",left<=60);left--;
    },1000);
  })();
  document.documentElement.setAttribute("data-ready",String(Math.round(performance.now())));
}
function serveUpload(files, folder) {
  if (!files || !files.length) return;
  var list = [], skipped = 0;
  for (var i = 0; i < files.length; i++) {
    var item = files[i];
    var f = item.file || item;
    var rel = item.rel || f.__peekRel ||
      (folder ? (f.webkitRelativePath || f.name) : "");
    var segs = (rel || f.name).split("/");
    var hidden = false;
    for (var j = 0; j < segs.length; j++) {
      if (segs[j].charAt(0) === ".") { hidden = true; break; }
    }
    if (hidden) { skipped++; continue; }
    list.push({f: f, rel: rel});
  }
  var stat = $("serveUpStat");
  if (!list.length) {
    if (stat) { stat.hidden = false; stat.textContent = "没有可上传的文件" +
      (skipped ? "（跳过 " + skipped + " 个隐藏）" : ""); }
    return;
  }
  var done = 0, ok = 0, failed = 0;
  if (stat) { stat.hidden = false; stat.textContent = "0/" + list.length; }
  function next() {
    if (failed) return;
    if (done >= list.length) {
      if (stat) stat.textContent = "完成 " + ok + "/" + list.length +
        (skipped ? "（跳过 " + skipped + " 个隐藏）" : "");
      setTimeout(function () {
        fetch(BASE + "/refresh", {method: "POST"}).catch(function () {}).then(function () {
          location.reload();
        });
      }, 300);
      return;
    }
    var item = list[done];
    done++;
    var xhr = new XMLHttpRequest();
    var url = BASE + "/upload";
    if (item.rel) url += "?path=" + encodeURIComponent(item.rel);
    xhr.open("POST", url);
    xhr.upload.onprogress = function (e) {
      if (stat && e.lengthComputable && e.total > 0) {
        stat.textContent = done + "/" + list.length + "  " +
          Math.round(e.loaded * 100 / e.total) + "%";
      }
    };
    xhr.onload = function () {
      var j = null;
      try { j = JSON.parse(xhr.responseText || "{}"); } catch (e) { j = null; }
      if (xhr.status === 200 && j && j.success) { ok++; next(); return; }
      failed++;
      if (stat) stat.textContent = "失败：" +
        ((j && j.error) || ("HTTP " + xhr.status));
    };
    xhr.onerror = function () {
      failed++;
      if (stat) stat.textContent = "失败：无法连接";
    };
    var fd = new FormData();
    fd.append("file", item.f, item.f.name);
    xhr.send(fd);
  }
  next();
}
var SERVE_WATCH_SIG = window.DS_WATCH_SIG || null;
function serveWatchPoll() {
  if (!SERVE_UPLOAD || document.hidden) return;
  fetch(BASE + "/watch", {cache: "no-store"}).then(function (r) {
    return r.json();
  }).then(function (j) {
    if (!j || !j.success) return;
    if (SERVE_WATCH_SIG === null) { SERVE_WATCH_SIG = j.sig; return; }
    if (j.sig !== SERVE_WATCH_SIG) { SERVE_WATCH_SIG = j.sig; rescan(true); }
  }).catch(function () {});
}
function _servicePollNow() {
  if (!SERVICE || SHARE_VIEW || RECV_VIEW || document.hidden) return;
  if (TRASH_VIEW || SHARES_VIEW || EDITED_VIEW || HOSTING_VIEW) return;
  if (UP.busy || MOV.busy || ZIP.busy || LBED.on) return;
  /* 抽屉实际用 .open（.show 只用于 scrim/toast）；旧选择器恒为 null 等于不拦刷新。*/
  if (document.querySelector(".modal.open") || document.querySelector(".xsheet.open")) return;
  /* 搜索框/命令输入有焦点不再暂停；render() 不重建 #q，焦点与输入值不受影响。*/
  rescan(true, false, null, true, true);
}
function serviceWatchPoll() { _servicePollNow(); }
if (SERVICE && !SHARE_VIEW && !RECV_VIEW) {
  setInterval(serviceWatchPoll, 5000);
  /* 手机后台切回/bfcache 恢复时立刻补一次，不等下一个 5s tick。*/
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) _servicePollNow();
  });
  window.addEventListener("pageshow", function () {
    if (!document.hidden) _servicePollNow();
  });
}
if (SERVE_UPLOAD) {
  setInterval(serveWatchPoll, 3000);
  var _dz = $("dropZone");
  if (_dz) {
    var _dzb = _dz.querySelector(".dz-box");
    if (_dzb) _dzb.textContent = "松开以上传文件或文件夹";
  }
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (!t) return;
    if (t.id === "serveUpFiles") { serveUpload(t.files, false); t.value = ""; }
  });
}
init();
resumeMoveJob();
})();
