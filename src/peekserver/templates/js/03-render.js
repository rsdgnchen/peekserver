/* ---------- 渲染 ----------*/
/* 只记 plugin id（不记 launch token），刷新后由页面数据重新生成 iframe URL。*/
var PLUGIN_VIEW_LS="peek-plugin-view";
function _pluginViewSaved(){
  try{return sessionStorage.getItem(PLUGIN_VIEW_LS);}catch(e){return null;}
}
function _pluginViewRemember(id){
  try{
    if(id)sessionStorage.setItem(PLUGIN_VIEW_LS,id);
    else sessionStorage.removeItem(PLUGIN_VIEW_LS);
  }catch(e){}
}
/* app 插件视图。插件是独立 origin 的静态服务；这里只切 chrome + iframe。*/
function _pluginChrome(on){
  var mn=document.querySelector(".mn");
  if(mn)mn.classList.toggle("plugin-mode",!!on);
  document.documentElement.classList.toggle("plugin-mode",!!on);
}
function renderPluginView(){
  var p=pluginById(PLUGIN_VIEW);
  if(!p){closePlugin(false);return;}
  _pluginChrome(true);
  var host=$("pluginView"),fr=$("pluginFrame");
  if(host)host.hidden=false;
  if(fr){
    var sb="allow-scripts allow-forms allow-downloads allow-popups";
    if(fr.getAttribute("sandbox")!==sb)fr.setAttribute("sandbox",sb);
    if(fr.getAttribute("data-src")!==p.url){
      PLUGIN_BRIDGE.reset();
      var th=document.documentElement.dataset.theme==="dark"?"dark":"light";
      var nonce="";
      try{
        var buf=new Uint8Array(16);
        if(window.crypto&&crypto.getRandomValues)crypto.getRandomValues(buf);
        else for(var i=0;i<buf.length;i++)buf[i]=Math.floor(Math.random()*256);
        nonce=Array.prototype.map.call(buf,function(b){
          return ("0"+b.toString(16)).slice(-2);}).join("");
      }catch(e){nonce=String(Date.now())+Math.random().toString(16).slice(2);}
      PLUGIN_BRIDGE.setLaunch(nonce);
      var src=p.url+(p.url.indexOf("?")>=0?"&":"?")+"peek-theme="+encodeURIComponent(th)
        +"&peek-launch="+encodeURIComponent(nonce);
      fr.setAttribute("data-src",p.url);fr.src=src;
    }
  }
}
function openPlugin(id){
  var p=pluginById(id);if(!p)return;
  endCmd();
  if(PV_VIEW){if(!_pvCanLeave())return;closeLb(true);}
  TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;
  PLUGIN_VIEW=id;_pluginViewRemember(id);clearSelection();
  _pluginBannerHide();                       /* 切插件先收起上一条导入横幅*/
  /* launch token 1h，长开页面/重开插件前先换新鲜 URL；失败则用旧 URL。*/
  var stale=!p.expires||(Date.now()/1000>(p.expires-120));
  if(stale){
    refreshPluginLaunch(p).then(function(){
      if(PLUGIN_VIEW===id)render();
    },function(){
      if(PLUGIN_VIEW===id)render();
    });
  }else{render();}
  maybeOfferLegacyImport(id);
}
function refreshPluginLaunch(p){
  if(!p||!p.id)return Promise.resolve(p);
  return fetch("/api/plugins/"+encodeURIComponent(p.id)+"/launch",
               {credentials:"same-origin",cache:"no-store"})
    .then(function(r){return r.json();})
    .then(function(j){
      if(j&&j.success&&j.url){p.url=j.url;p.expires=j.expires||0;}
      return p;
    })
    .catch(function(){return p;});
}
function closePlugin(doRender){
  if(!PLUGIN_VIEW)return;
  _leavePluginDom();
  if(doRender!==false)render();
}
function _leavePluginDom(){
  PLUGIN_VIEW="";
  _pluginViewRemember("");
  PLUGIN_BRIDGE.reset();
  _pluginBannerHide();
  var fr=$("pluginFrame");if(fr){fr.removeAttribute("data-src");fr.src="about:blank";}
  var host=$("pluginView");if(host)host.hidden=true;
  _pluginChrome(false);
}
/* A1 数据在 v2 之前由父页存进同源 IndexedDB（peek-plugin-storage/kv），
   行形状 {k:"<pid>\\0<store>\\0<key>", v:value}。这里做一次性、通用导入：
   只读旧库、默认不删除，写入走 A2 存储 API；Blob 先走 blob 端点。*/
var LEGACY_DB="peek-plugin-storage",LEGACY_STORE="kv";
var IMPORT_PID="",IMPORT_ROWS=[],IMPORT_BUSY=false,IMPORT_PHASE="";
function _legacyDbList(){
  return new Promise(function(resolve){
    try{
      if(!window.indexedDB)return resolve(null);
      if(!indexedDB.databases)return resolve(null);
      indexedDB.databases().then(function(list){
        resolve((list||[]).map(function(d){return d&&d.name;}).filter(Boolean));
      },function(){resolve(null);});
    }catch(e){resolve(null);}
  });
}
function _legacyOpen(){
  return new Promise(function(resolve,reject){
    var created=false,req;
    try{req=indexedDB.open(LEGACY_DB);}catch(e){reject(e);return;}
    req.onupgradeneeded=function(){created=true;};
    req.onsuccess=function(){
      var db=req.result;
      if(!db.objectStoreNames.contains(LEGACY_STORE)){
        db.close();
        /* 仅探测时新建出来的空库删掉；原有库不动。*/
        if(created){try{indexedDB.deleteDatabase(LEGACY_DB);}catch(e){}}
        resolve(null);return;
      }
      resolve(db);
    };
    req.onerror=function(){reject(req.error||new Error("indexedDB open failed"));};
    req.onblocked=function(){reject(new Error("indexedDB blocked"));};
  });
}
function _legacyRows(pid){
  return _legacyDbList().then(function(names){
    if(names&&names.indexOf(LEGACY_DB)<0)return [];
    return _legacyOpen();
  }).then(function(db){
    if(!db)return [];
    return new Promise(function(resolve,reject){
      var rows=[],prefix=pid+"\u0000";
      var tx=db.transaction(LEGACY_STORE,"readonly");
      var req=tx.objectStore(LEGACY_STORE).openCursor(
        IDBKeyRange.bound(prefix,prefix+"\uffff"));
      req.onsuccess=function(){
        var cur=req.result;
        if(!cur)return;
        var row=cur.value;
        if(row&&typeof row.k==="string"&&row.k.indexOf(prefix)===0){
          var rest=row.k.slice(prefix.length),i=rest.indexOf("\u0000");
          if(i>0&&i<rest.length-1){
            rows.push({store:rest.slice(0,i),key:rest.slice(i+1),value:row.v});
          }
        }
        cur.continue();
      };
      tx.oncomplete=function(){db.close();resolve(rows);};
      tx.onerror=function(){db.close();reject(tx.error);};
      tx.onabort=function(){db.close();reject(tx.error||new Error("transaction aborted"));};
    });
  });
}
function _legacySeenKey(pid){return "peek-legacy-import:"+pid;}
function _legacyLaterKey(pid){return "peek-legacy-import-later:"+pid;}
/* 旧数据导入提示改为插件 pane 内横幅，不再开弹层*/
function _pluginBannerHide(){
  var b=$("pluginBanner");if(b)b.hidden=true;
}
function maybeOfferLegacyImport(pid){
  try{
    if(localStorage.getItem(_legacySeenKey(pid)))return;
    if(sessionStorage.getItem(_legacyLaterKey(pid)))return;
  }catch(e){}
  _legacyRows(pid).then(function(rows){
    if(!rows.length||PLUGIN_VIEW!==pid)return;
    IMPORT_PID=pid;IMPORT_ROWS=rows;
    var txt=$("pluginBannerText");
    if(txt)txt.textContent="发现 "+rows.length+" 条旧版浏览器数据，导入当前插件的服务端存储。";
    $("pluginImportOk").textContent="import";
    $("pluginImportOk").hidden=false;
    $("pluginImportOk").disabled=false;
    $("pluginImportLater").hidden=false;
    $("pluginImportLater").disabled=false;
    IMPORT_PHASE="";
    var banner=$("pluginBanner");if(banner)banner.hidden=false;
  },function(){});
}
function _importBody(text){
  var txt=$("pluginBannerText");
  if(txt)txt.textContent=text;
}
function pluginImportClick(){
  if(IMPORT_BUSY)return;
  if(IMPORT_PHASE==="done"||IMPORT_PHASE==="fail"){
    _pluginBannerHide();return;
  }
  runLegacyImport();
}
function pluginImportLater(){
  if(IMPORT_PID){
    try{sessionStorage.setItem(_legacyLaterKey(IMPORT_PID),"1");}catch(e){}
  }
  _pluginBannerHide();
}
function runLegacyImport(){
  if(IMPORT_BUSY||!IMPORT_PID)return;
  IMPORT_BUSY=true;IMPORT_PHASE="busy";
  var pid=IMPORT_PID,rows=IMPORT_ROWS,total=rows.length;
  var i=0,ops=[],bytes=0;
  $("pluginImportOk").disabled=true;
  $("pluginImportLater").disabled=true;
  function flush(batch){
    if(!batch||!batch.length)return Promise.resolve();
    return PLUGIN_BRIDGE.apiFor(pid,"batch",{ops:batch});
  }
  function step(){
    if(i>=rows.length)return flush(ops);
    var row=rows[i];
    return PLUGIN_BRIDGE.encodeFor(pid,row.value).then(function(value){
      ops.push({op:"put",store:row.store,key:row.key,value:value});
      try{bytes+=JSON.stringify(value).length+64;}catch(e){bytes+=1024;}
      i++;_importBody("正在导入 "+i+" / "+total);
      if(ops.length>=100||bytes>=4*1024*1024){
        var batch=ops;ops=[];bytes=0;
        return flush(batch).then(step);
      }
      return step();
    });
  }
  step().then(function(){
    try{localStorage.setItem(_legacySeenKey(pid),String(Date.now()));}catch(e){}
    IMPORT_BUSY=false;IMPORT_PHASE="done";
    _importBody("已导入 "+total+" 条；旧数据保留在浏览器中。");
    $("pluginImportLater").hidden=true;
    $("pluginImportOk").textContent="close";
    $("pluginImportOk").disabled=false;
  },function(err){
    IMPORT_BUSY=false;IMPORT_PHASE="fail";
    _importBody("失败："+((err&&err.message)||"导入未完成"));
    $("pluginImportLater").hidden=true;
    $("pluginImportOk").textContent="close";
    $("pluginImportOk").disabled=false;
  });
}
/* 搜索框有内容时显示清除 × 并替换 ↵ filter 提示；命令/确认态复用 #q，不显示 ×。*/
function syncSearchClear(){
  var q=$("q"),b=$("qClear"),h=$("cmdHint");
  if(!q||!b)return;
  var cmdMode=!!(CMD||WCMD||CONFIRM),has=!!q.value.length;
  b.hidden=cmdMode||!has;
  if(h&&!CONFIRM)h.hidden=!cmdMode&&has;
}
function render(){
  /* filters 的 clear 只服务搜索词——类型用 TYPE 的 all 行重置。
     只在 q 非空时出现；放在眼睛左侧，出现/消失时眼睛固定在右端不横跳。*/
  var qEl=$("q");
  if(qEl&&!CMD&&!CONFIRM)qEl.placeholder=TRASH_VIEW?"search trash…":"filter files…";   /**/
  $("clearFilters").hidden=!state.filters.q;
  syncSearchClear();
  _pvChrome();
  if(PLUGIN_VIEW){renderSidebar();renderPluginView();return;}
  if(TRASH_VIEW){renderSidebar();renderTrash();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(SHARES_VIEW){renderSidebar();renderShares();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(EDITED_VIEW){renderSidebar();renderEdited();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(HOSTING_VIEW){renderSidebar();renderHosting();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  /* 目录条目恒在文件之前（文件管理器惯例），两者一起分页*/
  var entries=visibleDirs().map(function(d){return {dir:d};})
    .concat(sorted().map(function(x){return {file:x};}));
  var pages=Math.max(1,Math.ceil(entries.length/state.pageSize));
  if(state.page>pages)state.page=pages;
  var start=(state.page-1)*state.pageSize,pageEntries=entries.slice(start,start+state.pageSize);
  renderSidebar();renderChips();renderCrumb();
  /* 计数分两个口径：已载入文件数（懒展开下 ≠ 全树总数）+ 当前显示条目数
     （含目录）。无子目录时两项相等，与旧口径一致。*/
  $("count").innerHTML="total <b>"+(F.length+visibleDirs().length)+"</b> · dirs <b>"+visibleDirs().length+"</b> · shown <b>"+entries.length+"</b>";
  renderContent(pageEntries);renderPager(pages,entries.length);
  renderActionBar();syncPickAll();
}
/* 内联 SVG 图标（零外部资源）。列表有**独立的前导图标列**：
   目录/图片/文本/网页/其他各有字形，名称列只放名称 → 文件夹名与文件名左对齐。*/
var ICONS={
  refresh:'<path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 5v5h-5"/>',
  theme:'<circle cx="12" cy="12" r="8"/><path d="M12 4v16"/>',
  edit:'<path d="M4 20h4L19.5 8.5a2.8 2.8 0 0 0-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/>',
  eye:'<path d="M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle cx="12" cy="12" r="2.6"/>',
  "eye-off":'<path d="M2.5 12S6 6 12 6c2 0 3.6.7 5 1.6M21.5 12S18 18 12 18c-2 0-3.6-.7-5-1.6"/><path d="M4 4l16 16"/>',
  /* 侧栏开关——PC 左分隔（侧栏）/ 手机底部分隔（底部 sheet）；返回上一层 ↰*/
  panel:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M9 5v14"/>',
  /* 手机底部 sheet → 底部分隔（panel 逆时针 90°）*/
  "panel-bottom":'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 15h18"/>',
  "up-level":'<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H12"/>',
  "arrow-up":'<path d="M12 19V5M6 11l6-6 6 6"/>',
  "arrow-down":'<path d="M12 5v14M6 13l6 6 6-6"/>',
  list:'<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  grid:'<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>',
  expand:'<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>',
  enter:'<path d="M5 12h14M13 6l6 6-6 6"/>',
  "chevron-left":'<path d="M15 5l-7 7 7 7"/>',
  "chevron-right":'<path d="M9 5l7 7-7 7"/>',
  close:'<path d="M6 6l12 12M18 6L6 18"/>',
  external:'<path d="M14 4h6v6M20 4l-8 8"/><path d="M20 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h4"/>',
  copy:'<rect x="8" y="9" width="11" height="11" rx="2"/><path d="M16 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/><path d="M11 13h5M13.5 13v4"/>',
  download:'<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  folder:'<path d="M3 7a2 2 0 0 1 2-2h3.7l1.8 2H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>',
  img:'<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M4.5 17l4.5-4.5 3.5 3.5 3-3 4.5 4.5"/>',
  /* 图标视觉重量对齐：三种"文档"桶（txt/html/other）原来只占 x6..18（宽 12），
     而同为 16px 方框的 folder/img 占 x3..21（宽 18）——真机量算下文档类明显瘦小。
     现统一到宽 17（x3..20）、高 18（y3..21），**折角仍 45°**（(16,3)→(20,7)），
     内部横线/代码符号按同一比例放宽，故观感一致而非"硬撑大"。*/
  txt:'<path d="M3 3h13l4 4v14H3z"/><path d="M8 10h8M8 13.5h8M8 17h5"/>',
  html:'<path d="M3 3h13l4 4v14H3z"/><path d="M11 12.5L9.5 14l1.5 1.5M14 12.5l1.5 1.5-1.5 1.5"/>',
  other:'<path d="M3 3h13l4 4v14H3z"/><path d="M8 14h8"/>',
  video:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9.5l5 2.5-5 2.5z"/>',
  audio:'<path d="M8 18V6l10-2v12"/><circle cx="5.5" cy="18" r="2.5"/><circle cx="15.5" cy="16" r="2.5"/>',
  disk:'<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.2"/>',
  wastebasket:'<path d="M5.5 7.5h13l-1 12.5H6.5zM4.5 7.5h15M9 10.5v7M12 10.5v7M15 10.5v7"/>',
  link:'<path d="M9.5 14.5l5-5"/><path d="M7.5 12.5l-2 2a3 3 0 004.2 4.2l2-2"/><path d="M16.5 11.5l2-2a3 3 0 00-4.2-4.2l-2 2"/>',
  hosting:'<circle cx="12" cy="12" r="8"/><path d="M4 12h16M12 4c3 3 3 13 0 16M12 4c-3 3-3 13 0 16"/>',
  edited:'<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h4"/>',
  plugins:'<rect x="4" y="4" width="6.5" height="6.5" rx="1.2"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.2"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.2"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.2"/><path d="M7.25 5.8v3M5.75 7.3h3"/>'
};
function svgIcon(name,size){
  return '<svg viewBox="0 0 24 24" width="'+size+'" height="'+size+'" fill="none" stroke="currentColor" '
    +'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    +(ICONS[name]||ICONS.other)+'</svg>';
}
function paintIcons(){
  Array.prototype.forEach.call(document.querySelectorAll("[data-icon]"),function(el){
    var n=el.getAttribute("data-icon"),sz=parseInt(el.getAttribute("data-icon-size")||"16",10);
    el.innerHTML=svgIcon(n,sz);
  });
}
function folderIcon(big){var s=el("span","ficon");s.innerHTML=svgIcon("folder",big?44:16);return s;}
function typeIcon(x,big){var s=el("span","ticon t-"+x.t);s.innerHTML=svgIcon(x.t,big?40:16);return s;}
function frow(label,on,count,attrs){
  var b=el("button","frow"+(on?" on":""));
  b.type="button";b.setAttribute("data-f",attrs.f);b.setAttribute("data-v",attrs.v);
  b.appendChild(el("span","dot"));
  var lb=el("span","lb2");lb.appendChild(el("bdi",null,label));
  if(attrs.title)lb.title=attrs.title;
  b.appendChild(lb);b.appendChild(el("span","n",String(count)));
  return b;
}
/* SYSTEM 行沿用 DIR 的 caret 槽与缩进；叶子显示暗点，shares 可展开 edited。
   不再加 16px 系统图标，只保留与 DIR 叶子一致的 3px 暗点。*/
function sysRow(label,on,count,attrs,opts){
  var o=opts||{},kids=!!o.kids,open=!!o.open;
  var row=frow(label,on,count,attrs);
  var car=el("span","car"+(kids?(open?" open":" live"):" leaf"));
  if(kids){
    car.innerHTML=svgIcon("chevron-right",12);
    car.setAttribute("data-sys-tree",o.tree||"shares");
    car.title="展开/收起";
  }
  row.insertBefore(car,row.firstChild);
  row.classList.add("sys");
  row.style.paddingLeft=(9+(o.depth||0)*14)+"px";
  return row;
}
function renderSidebar(){
  var f=state.filters,i,x,atRoot;
  /* 每行计数按"其余维度已生效"算——几遍单循环而不是每选项一遍 filter。
     "位置"（f.dir）也参与：空 f.dir = 各服务根的**直属**（与 inCwd 同口径）。*/
  var setsAllowed=!!(SERVICE&&!USB_VIEW&&!SHARE_VIEW&&!TRASH_VIEW&&!SHARES_VIEW&&!EDITED_VIEW
                     &&!HOSTING_VIEW);
  var tc={},tAll=0,dc={},dcTop=0,sc={},setVisible={};
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.q&&x.n.toLowerCase().indexOf(f.q)<0)continue;
    if(f.dir){if(x.dir!==f.dir)continue;}else if(!atRoot)continue;
    tc[x.t]=(tc[x.t]||0)+1;tAll++;
    if(setsAllowed&&SETS.length){for(var si=0;si<SETS.length;si++){
      if(_matchSetName(x.n,SETS[si]))sc[SETS[si].id]=(sc[SETS[si].id]||0)+1;}}}
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.q&&x.n.toLowerCase().indexOf(f.q)<0)continue;
    if(f.type&&x.t!==f.type)continue;
    dc[x.dir||""]=(dc[x.dir||""]||0)+1;
    if(atRoot)dcTop++;}
  var t=$("fType");t.innerHTML="";
  /* TYPE 可见性看"当前目录是否存在该格式"，忽略搜索与当前 type；
     行内数字仍按当前 q/dir 统计（不受当前 type 影响）。*/
  var baseTypes={};
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.dir){if(x.dir!==f.dir)continue;}else if(!atRoot)continue;
    baseTypes[x.t]=1;
    if(setsAllowed&&SETS.length){for(var sj=0;sj<SETS.length;sj++){
      if(_matchSetName(x.n,SETS[sj]))setVisible[SETS[sj].id]=1;}}}
  TYPES.forEach(function(row){
    if(row[0]&&!baseTypes[row[0]]&&f.type!==row[0])return;
    var on=row[0]?(f.type===row[0]&&!f.set):(!f.type&&!f.set);
    t.appendChild(frow(row[1],on,
      row[0]?(tc[row[0]]||0):(tAll+visibleDirs().length),{f:"type",v:row[0]}));});
  /* 自定义集与内置 TYPE 同一个单选组；行可见性沿用 （当前目录存在才显示，
     当前集即使 0 也保留；数字按当前 q/dir，不受当前 type/set 影响）。*/
  var fs=$("fSets");if(fs){fs.innerHTML="";
    if(setsAllowed){SETS.forEach(function(s){
      if(!setVisible[s.id]&&f.set!==s.id)return;
      fs.appendChild(frow(s.name,f.set===s.id,sc[s.id]||0,
        {f:"set",v:s.id,title:s.exts.join(" ")}));});}}
  var d=$("fDir");d.innerHTML="";
  var multiRoot=!!(SERVICE&&ROOTS.length>1);
  var rootPath=(!multiRoot&&ROOTS.length===1)?ROOTS[0]:null;
  if(multiRoot){
    ROOTS.forEach(function(r){syncRootRec(r);});
  }else{
    var topLabel=ROOTS.length===1?rootLabel(ROOTS[0]):"all roots";
    /* 顶层计数与子目录行同一口径（直接子项数，含目录），此前顶层只数文件。*/
    var rootDirs=0;
    for(i=0;i<DIRS.length;i++){if(ROOTS.indexOf(DIRS[i].dir)>=0)rootDirs++;}
    var rootRow=frow(topLabel,f.dir==="",dcTop+rootDirs,
                     {f:"dir",v:"",title:ROOTS.map(rootLabel).join("、")});
    /* 单根也把顶层做成可折叠节点；默认收起，当前在子目录时由 isExpanded 展开祖先。
       serve 的多根仍是旧的“all roots”平铺，不加根 caret，避免改变预览行为。*/
    if(rootPath){
      rootRow.style.paddingLeft="9px";
      var rootOpen=!!isExpanded({path:rootPath});
      var rootCar=el("span","car"+(rootDirs?(rootOpen?" open":" live"):" leaf"));
      if(rootDirs){rootCar.innerHTML=svgIcon("chevron-right",12);
        rootCar.setAttribute("data-root-tree",rootPath);rootCar.title="展开/收起";}
      rootRow.insertBefore(rootCar,rootRow.firstChild);
      if(rootOpen){
        var rootGuide=el("span","guides");rootGuide.setAttribute("aria-hidden","true");
        var rootGv=el("span","gv");rootGv.style.left="12px";rootGv.style.top="calc(50% + 7px)";rootGv.style.bottom="0";rootGuide.appendChild(rootGv);
        rootRow.insertBefore(rootGuide,rootRow.firstChild);
      }
    }
    d.appendChild(rootRow);
  }
  /* 真正的树——只画当前展开节点的子级；折叠只影响侧栏，不改变当前位置。*/
  var byParent={};
  DIRS.forEach(function(rec){var pp=parentOf(rec.path);(byParent[pp]=byParent[pp]||[]).push(rec);});
  Object.keys(byParent).forEach(function(k){byParent[k].sort(function(a,b){return cmpStr(a.name,b.name);});});
  function dirNode(rec,depth,isRoot){
    var kids=(byParent[rec.path]||[]).length>0||(rec.sub||0)>0;
    var open=kids&&isExpanded(rec);
    var row=frow((isRoot?rootLabel(rec.path):"./"+rec.name),f.dir===rec.path,rec.n,
                 {f:"dir",v:rec.path,title:disp(rec.path)});
    row.setAttribute("data-nav",rec.id);           /* 点击先按需拉这一层*/
    row.style.paddingLeft=(9+depth*14)+"px";
    row.setAttribute("data-depth",String(depth));
    var guide=el("span","guides");guide.setAttribute("aria-hidden","true");
    for(var gd=0;gd<depth;gd++){
      var gv=el("span","gv");gv.style.left=(12+gd*14)+"px";guide.appendChild(gv);
    }
    if(depth>0){
      var gh=el("span","gh");gh.style.left=(12+(depth-1)*14)+"px";gh.style.width="7px";guide.appendChild(gh);
    }
    if(open){
      var go=el("span","gv");go.style.left=(12+depth*14)+"px";go.style.top="calc(50% + 7px)";go.style.bottom="0";guide.appendChild(go);
    }
    row.insertBefore(guide,row.firstChild);
    var car=el("span","car"+(kids?(open?" open":" live"):" leaf"));
    if(kids){car.innerHTML=svgIcon("chevron-right",12);car.setAttribute("data-tree",rec.id);car.title="展开/收起";}
    row.insertBefore(car,row.firstChild);
    d.appendChild(row);
    if(open)walk(rec.path,depth+1);
  }
  function walk(parent,depth){
    (byParent[parent]||[]).forEach(function(rec){dirNode(rec,depth,false);});
  }
  if(multiRoot){
    ROOTS.forEach(function(r){
      var rec=dirById(ROOT_IDS[r]);if(!rec)return;
      dirNode(rec,0,true);
    });
  }else if(rootPath){
    if(isExpanded({path:rootPath}))walk(rootPath,1);
  }else{
    ROOTS.forEach(function(r){walk(r,1);});      /* serve 多根：保持旧的全平铺*/
  }
  /* 回收站/分享仍是独立栏目，但行构造与 DIR 一致（caret 槽 + 单击语义）；
     shares 仅在存在编辑归档时显示 caret，并把 edited 作为 depth=1 子行。*/
  var sys=$("fSys");sys.innerHTML="";
  var sysOn=!!(SERVICE&&!USB_VIEW);
  $("sysSep").hidden=!sysOn;$("sysHead").hidden=!sysOn;sys.hidden=!sysOn;
  if(sysOn){
    var trRow=sysRow("trash",TRASH_VIEW,TRASH_COUNT,{f:"trash",v:""});
    trRow.setAttribute("data-trash","1");
    sys.appendChild(trRow);
    var hasEdited=EDITED_COUNT>0;
    var shRow=sysRow("links",SHARES_VIEW,SHARE_COUNT,{f:"shares",v:""},
                     {kids:hasEdited,open:!!SYS_OPEN.shares,tree:"shares"});
    shRow.setAttribute("data-shares","1");
    sys.appendChild(shRow);
    if(hasEdited&&SYS_OPEN.shares){
      var edRow=sysRow("edited",EDITED_VIEW,EDITED_COUNT,{f:"edited",v:""},{depth:1});
      edRow.setAttribute("data-edited","1");
      sys.appendChild(edRow);
    }
    /* 公开托管管理；常驻行（发布后需要入口）*/
    var hostRow=sysRow("hosting",HOSTING_VIEW,HOSTING_COUNT,{f:"hosting",v:""});
    hostRow.setAttribute("data-hosting","1");
    sys.appendChild(hostRow);
    PLUGINS.filter(function(p){return p&&p.group==="system";}).forEach(function(p){
      var srow=sysRow(p.title,PLUGIN_VIEW===p.id,"",{f:"plugin",v:p.id});
      srow.setAttribute("data-plugin",p.id);srow.title=p.title;
      sys.appendChild(srow);
    });
  }
  var pluginRows=PLUGINS.filter(function(p){return p&&p.group!=="system";});
  var pf=$("fPlugins");
  if(pf){pf.innerHTML="";
    if(SERVICE){pluginRows.forEach(function(p){
      var prow=sysRow(p.title,PLUGIN_VIEW===p.id,"",{f:"plugin",v:p.id});
      prow.setAttribute("data-plugin",p.id);prow.title=p.title;
      pf.appendChild(prow);
    });}}
  var ph=$("pluginsHead"),ps=$("pluginsSep");
  var showPlugins=!!(SERVICE&&pluginRows.length);
  if(ph)ph.hidden=!showPlugins;
  if(ps)ps.hidden=!showPlugins;
}
function renderCrumb(){
  var c=$("crumb"),f=state.filters;
  c.innerHTML="";
  if(TRASH_VIEW){
    var top=el("button","cseg","roots");top.type="button";top.setAttribute("data-crumb","");c.appendChild(top);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","trash"));
    return;
  }
  if(SHARES_VIEW){
    var top2=el("button","cseg","roots");top2.type="button";top2.setAttribute("data-crumb","");c.appendChild(top2);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","links"));
    return;
  }
  if(EDITED_VIEW){
    var top3=el("button","cseg","roots");top3.type="button";top3.setAttribute("data-crumb","");c.appendChild(top3);
    c.appendChild(el("span","csep","›"));
    var shCrumb=el("button","cseg","links");shCrumb.type="button";shCrumb.setAttribute("data-crumb-view","shares");c.appendChild(shCrumb);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","edited"));
    return;
  }
  if(HOSTING_VIEW){
    var topH=el("button","cseg","roots");topH.type="button";topH.setAttribute("data-crumb","");c.appendChild(topH);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","hosting"));
    return;
  }
  var up=el("button","up");up.type="button";up.innerHTML=svgIcon("up-level",16);up.id="crumbUp";up.title="上一级";up.disabled=!f.dir;
  c.appendChild(up);
  var topLabel=ROOTS.length===1?rootLabel(ROOTS[0]):"roots";
  var top=el("button","cseg"+(f.dir?"":" on"),topLabel);
  top.type="button";top.setAttribute("data-crumb","");c.appendChild(top);
  if(f.dir){
    var r=rootOf(f.dir)||"";
    var rel=(r&&f.dir!==r)?f.dir.slice(r.length+1):"";
    if(ROOTS.length>1&&r){
      c.appendChild(el("span","csep","›"));
      var rb=el("button","cseg"+(f.dir===r?" on":""),rootLabel(r));
      rb.type="button";rb.setAttribute("data-crumb",r);c.appendChild(rb);
    }
    if(rel){var acc=r;
      rel.split("/").forEach(function(p){acc+="/"+p;
        c.appendChild(el("span","csep","›"));
        var b=el("button","cseg"+(acc===f.dir?" on":""),p);
        b.type="button";b.setAttribute("data-crumb",acc);c.appendChild(b);});}
  }
  /* 手机面包屑是横滑容器——每次重建后停到最右，保证当前目录可见（桌面不滚动时为 0）*/
  c.scrollLeft=c.scrollWidth;
}
function renderChips(){
  var f=state.filters,c=$("chips");c.innerHTML="";var out=[];
  if(f.q)out.push(["q",'search: "'+f.q+'"']);
  if(f.type)out.push(["type","type: "+typeName(f.type)]);
  if(f.set){var ss=setById(f.set);out.push(["set","set: "+(ss?ss.name:f.set)]);}
  if(f.dir)out.push(["dir","dir: "+(f.dir.split("/").pop()||f.dir)]);
  out.forEach(function(it){
    var s=el("span","chip");s.appendChild(document.createTextNode(it[1]));
    var b=el("button");b.type="button";b.innerHTML=svgIcon("close",12);b.title="移除该筛选";
    b.setAttribute("data-chip",it[0]);s.appendChild(b);c.appendChild(s);});
}
function renderContent(entries){
  var c=$("content");c.innerHTML="";
  if(!entries.length){
    if(RECV_VIEW){c.appendChild(el("div","empty","no files uploaded yet — press upload or drop files here"));return;}
    var f=state.filters;
    var e=el("div","empty");
    e.appendChild(document.createTextNode((f.q||f.type)?"no matching files":"nothing to show here"));
    var b=el("button","b q","clear");b.type="button";b.id="efClear";
    e.appendChild(document.createElement("br"));e.appendChild(b);c.appendChild(e);return;}
  if(RECV_VIEW){c.appendChild(listView(entries));return;}
  if(state.view==="grid")c.appendChild(gridView(entries));else c.appendChild(listView(entries));
}
function dirRow(d){
  var r=document.createElement("tr");r.className="drow";
  r.setAttribute("data-dir-key",d.id);
  if(state.selectedDirs[d.id])r.className+=" sel";
  var td0=el("td");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
  cb.checked=!!state.selectedDirs[d.id];cb.setAttribute("data-dir-pick",d.id);
  cb.setAttribute("aria-label","选中目录 "+d.name);td0.appendChild(cb);r.appendChild(td0);
  var tdi=el("td","c-icon");tdi.appendChild(folderIcon(false));r.appendChild(tdi);
  var tdn=el("td","name");
  var a=el("a",null,d.name);a.href="#";a.setAttribute("data-enter",d.id);tdn.appendChild(a);
  var sub=el("span","sub");sub.appendChild(el("bdi",null,disp(d.path)));tdn.appendChild(sub);r.appendChild(tdn);
  r.appendChild(el("td","c-type","dir"));
  r.appendChild(el("td","dim",d.n+(d.n===1?" item":" items")));
  r.appendChild(el("td","dim c-time","—"));
  var tda=el("td","acts");var go=el("a");go.innerHTML=svgIcon("enter",14);go.href="#";go.title="进入";go.setAttribute("data-enter",d.id);
  tda.appendChild(go);r.appendChild(tda);
  return r;
}
function fileRow(x){
  var r=document.createElement("tr");
  r.setAttribute("data-key",x.k);
  if(state.selected[x.k])r.className+=" sel";
  if(state.cursor===x.k)r.className+=" cur-row";
  var td0=document.createElement("td");
  var c2=document.createElement("input");c2.type="checkbox";c2.className="cbx";c2.checked=!!state.selected[x.k];
  if(RECV_VIEW){c2.disabled=true;c2.setAttribute("aria-disabled","true");}
  c2.setAttribute("data-pick",x.k);c2.setAttribute("aria-label","选中 "+x.n);td0.appendChild(c2);r.appendChild(td0);
  var tdi=el("td","c-icon");tdi.appendChild(typeIcon(x));r.appendChild(tdi);
  var tdn=el("td","name");
  if(RECV_VIEW){tdn.appendChild(document.createTextNode(x.n));}
  else{
    var a=el("a",null,x.n);
    if(SHARE_VIEW&&x.dl){a.href=x.d;a.setAttribute("download",x.n);}
    else{a.href=x.u;a.setAttribute("data-open",x.k);}
    tdn.appendChild(a);
  }
  if(!SHARE_VIEW){var sub=el("span","sub");sub.appendChild(el("bdi",null,disp(x.p||"")));tdn.appendChild(sub);}
  r.appendChild(tdn);
  r.appendChild(el("td","c-type",typeName(x.t)));
  r.appendChild(el("td","dim",fmt(x.s)));
  r.appendChild(el("td","dim c-time",fmtRel(x.mt)));
  var tda=el("td","acts");
  if(!RECV_VIEW){
    var da=el("a");da.innerHTML=svgIcon("download",14);da.href=x.d;da.title="download";da.setAttribute("download",x.n);
    if(SHARE_VIEW){
      if(!x.dl){var pva=el("a");pva.innerHTML=svgIcon("expand",14);pva.href=x.u;
        pva.title="preview";pva.setAttribute("data-open",x.k);
        tda.appendChild(pva);tda.appendChild(document.createTextNode(" "));}
      tda.appendChild(da);
    }
    else if(x.dl&&!x.tx){tda.appendChild(da);}                /* disk 下载专用；html/svg 源码可预览*/
    else{
      var pa=el("a");pa.innerHTML=svgIcon("expand",14);pa.href=x.u;pa.title="preview";pa.setAttribute("data-open",x.k);
      tda.appendChild(pa);tda.appendChild(document.createTextNode(" "));tda.appendChild(da);
    }
  }
  r.appendChild(tda);
  return r;
}
function listView(entries){
  var wrap=el("div"),tb=el("table","filelist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";h0.setAttribute("aria-label","选择");tr.appendChild(h0);
  var hi=el("th","c-icon");hi.style.width="var(--col-icon)";hi.setAttribute("aria-label","类型");tr.appendChild(hi);
  [["name","name","",""],["type","type","c-type","var(--col-type)"],["size","size","c-size","var(--col-size)"],["mtime","modified","c-time","var(--col-time)"]]
    .forEach(function(col){
      var th=el("th","sortable "+(col[2]||""),"");
      th.setAttribute("data-k",col[0]);if(col[3])th.style.width=col[3];
      if(state.sort.key===col[0])th.setAttribute("data-dir",state.sort.dir);
      th.appendChild(document.createTextNode(col[1]));tr.appendChild(th);});
  var ha=el("th","c-acts");ha.style.width="var(--col-acts)";ha.textContent="";tr.appendChild(ha);
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  entries.forEach(function(e){body.appendChild(e.dir?dirRow(e.dir):fileRow(e.file));});
  tb.appendChild(body);wrap.appendChild(tb);return wrap;
}
function dirCard(d){
  var card=el("div","card folder"+(state.selectedDirs[d.id]?" sel":""));
  card.setAttribute("data-enter",d.id);
  card.setAttribute("data-dir-key",d.id);
  var pick=el("label","pick");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
  cb.checked=!!state.selectedDirs[d.id];cb.setAttribute("data-dir-pick",d.id);
  cb.setAttribute("aria-label","选中目录 "+d.name);pick.appendChild(cb);card.appendChild(pick);
  var th=el("div","thumb fthumb");th.appendChild(folderIcon(true));card.appendChild(th);
  var info=el("div","info");var nm=el("div","nm");
  var a=el("a",null,d.name);a.href="#";a.setAttribute("data-enter",d.id);nm.appendChild(a);info.appendChild(nm);
  var pt=el("div","pt");pt.appendChild(el("bdi",null,disp(d.path)));info.appendChild(pt);
  info.appendChild(el("div","mt","dir · "+d.n+" items"));
  card.appendChild(info);return card;
}
function fileCard(x){
  var card=el("div","card"+(state.selected[x.k]?" sel":"")+(state.cursor===x.k?" cur-row":""));
  card.setAttribute("data-key",x.k);
  var pick=el("label","pick");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";cb.checked=!!state.selected[x.k];
  cb.setAttribute("data-pick",x.k);cb.setAttribute("aria-label","选中 "+x.n);pick.appendChild(cb);card.appendChild(pick);
  var th=el("div","thumb");
  if(x.t==="img"&&!x.dl){var im=document.createElement("img");im.src=x.u;im.alt=x.n;im.loading="lazy";im.decoding="async";th.appendChild(im);}
  else if(x.t==="video"||x.t==="audio")th.appendChild(typeIcon(x,true));   /* 只给字形，不预载*/
  else th.textContent=typeName(x.t);
  card.appendChild(th);
  var info=el("div","info");var nm=el("div","nm");var a=el("a",null,x.n);
  if(SHARE_VIEW&&x.dl){a.href=x.d;a.setAttribute("download",x.n);}
  else{a.href=x.u;a.setAttribute("data-open",x.k);}
  nm.appendChild(a);info.appendChild(nm);
  if(!SHARE_VIEW){var pt=el("div","pt");pt.appendChild(el("bdi",null,disp(x.p||"")));info.appendChild(pt);}
  var mt=el("div","mt",typeName(x.t)+" · "+fmt(x.s));info.appendChild(mt);
  card.appendChild(info);return card;
}
function gridView(entries){
  var g=el("div","grid");
  entries.forEach(function(e){g.appendChild(e.dir?dirCard(e.dir):fileCard(e.file));});
  return g;
}
function sizeBtn(){
  /* 每页条数 = 文本按钮，点击循环 100 → 300 → 500 → 1000 → 100（取消 50）*/
  var i=PAGE_SIZES.indexOf(state.pageSize),next=PAGE_SIZES[(i+1)%PAGE_SIZES.length];
  var b=el("button","sz",state.pageSize+"/page");b.type="button";
  b.setAttribute("data-size","1");
  b.title="每页条数："+state.pageSize+"（点击切换 "+next+"）";
  b.setAttribute("aria-label",b.title);
  return b;
}
function renderPager(pages,total){
  /* `N items · < 1/2 >` + 右侧 `100/page`；点 1/2 在命令栏输入页码*/
  var p=$("pager");p.innerHTML="";
  p.appendChild(el("span","info",(total||0)+" items"));
  if(pages>1){
    p.appendChild(el("span","sep","·"));
    var nav=el("span","nav");
    var prev=el("button","pg prev","<");prev.type="button";prev.title="上一页";prev.setAttribute("aria-label","上一页");
    prev.disabled=state.page<=1;prev.setAttribute("data-go",String(state.page-1));nav.appendChild(prev);
    var pg=el("button","pages",state.page+"/"+pages);pg.type="button";
    pg.setAttribute("data-jump",String(pages));pg.title="跳转到页码";
    pg.setAttribute("aria-label","跳转到页码");
    nav.appendChild(pg);
    var next=el("button","pg next",">");next.type="button";next.title="下一页";next.setAttribute("aria-label","下一页");
    next.disabled=state.page>=pages;next.setAttribute("data-go",String(state.page+1));nav.appendChild(next);
    p.appendChild(nav);
  }
  var box=el("span","pgsize");box.appendChild(sizeBtn());p.appendChild(box);
}
function selCount(){return nKeys(state.selected)+nKeys(state.selectedDirs);}
function clearSelection(){state.selected={};state.selectedDirs={};}
/* marks 退役后的交接方式——把选中项的绝对路径复制到剪贴板，外部 AI 直接接收。*/
function selectedPaths(){
  var out=[];
  Object.keys(state.selected).forEach(function(k){var x=byKey(k);if(x&&x.p)out.push(x.p);});
  Object.keys(state.selectedDirs).forEach(function(id){var d=dirById(id);if(d&&d.path)out.push(d.path);});
  return out;
}
function copyPaths(){
  var paths=selectedPaths();
  if(!paths.length){toast("没有选中项");return;}
  var text=paths.join("\n");
  function done(){toast("已复制 "+paths.length+" 条路径");}
  function fallback(){
    var ta=document.createElement("textarea");ta.value=text;
    ta.style.position="fixed";ta.style.left="-9999px";ta.setAttribute("readonly","");
    document.body.appendChild(ta);ta.select();
    var ok=false;try{ok=document.execCommand("copy");}catch(e){}
    document.body.removeChild(ta);
    if(ok)done();else toast("复制失败：请手动选择路径");
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done,fallback);
  }else{fallback();}
}
