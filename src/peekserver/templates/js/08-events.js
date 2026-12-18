/* ---------- 浮层开关（含焦点管理） ----------*/
/* 打开时把焦点移入浮层、关闭时**归还给触发元素**——键盘用户不会"丢失焦点"到 body。
   不做完整 focus trap（浮层内 Tab 仍可走到页面其余控件）：本页是临时查看工具，
   焦点移动 + Esc 关闭 + 归还已满足  的验收判据，且实现面小、不易出 bug。*/
var _lastFocus=null;
function _rememberFocus(el){_lastFocus=el||document.activeElement;}
function _restoreFocus(){var e=_lastFocus;_lastFocus=null;if(e&&e.focus){try{e.focus();}catch(err){}}}
function _utilShow(id){
  var up=$("utilPane"),mn=document.querySelector(".mn");if(!up||!mn)return;
  up.hidden=false;mn.classList.add("util-mode");
  ["shareOv","hostingOv","shareHistoryOv"].forEach(function(x){
    if(x!==id && $(x) && $(x).classList.contains("open"))$(x).classList.remove("open");
  });
  var tab=id==="hostingOv"?"hosting":(id==="shareHistoryOv"?"history":"share");
  var hb=document.querySelector('.util-tabs .ut[data-util="history"]');
  if(hb)hb.hidden=(tab!=="history");
  Array.prototype.forEach.call(document.querySelectorAll(".util-tabs .ut"),function(b){
    b.classList.toggle("on",b.getAttribute("data-util")===tab);
  });
}
function _utilHideIfClosed(){
  var up=$("utilPane");if(!up)return;
  if($("shareOv").classList.contains("open")||$("hostingOv").classList.contains("open")||$("shareHistoryOv").classList.contains("open"))return;
  up.hidden=true;
  var mn=document.querySelector(".mn");if(mn)mn.classList.remove("util-mode");
}
function openModal(id,trigger){
  if(CONFIRM)cancelConfirm();                 /* 打开其它 modal 时先收确认*/
  if(id==="shareOv"||id==="hostingOv"||id==="shareHistoryOv")_utilShow(id);
  _rememberFocus(trigger);$(id).classList.add("open");
  var f=$(id).querySelector(".danger,.x,button");if(f&&f.focus)f.focus();
}
function closeModal(id){var el=$(id);if(!el.classList.contains("open"))return;el.classList.remove("open");_restoreFocus();
  if(id==="shareOv"||id==="hostingOv"||id==="shareHistoryOv")_utilHideIfClosed();
  /* 详情抽屉与筛选 sheet / 清单抽屉共用一层 scrim——只在没有别的浮层时才收起它*/
  if(id==="xsheet"&&!$("sidebar").classList.contains("sheet"))
    $("scrim").classList.remove("show");}
/* 工具 pane 弹层同一时刻只应打开一个，按 DOM 顺序取最后一个打开的 .modal；
   conflictOv 在 Esc 分支里按既有优先级单独处理。*/
function _topOpenModal(){
  var ms=document.querySelectorAll(".modal.open");
  for(var i=ms.length-1;i>=0;i--){
    if(ms[i].id&&ms[i].id!=="conflictOv")return ms[i].id;
  }
  return "";
}

/* 手机详情抽屉（D2）：点列表行的**空白区**滑出——类型/大小/修改时间 + 路径 + 操作。
   只在 ≤760px 生效（桌面该浮层 display:none，且这里也按同断点守卫）。
   操作按钮**静态写在模板里**（预览/下载/进入各自显隐），关闭与「进入」都走既有的
   `[data-close]` 委托，故**没有任何新增事件绑定**（的 31 不变）。*/
var _xsheetRow=null;
function xsheetOpen(tr){
  var key=tr.getAttribute("data-key"),x=key?byKey(key):null;
  var nm=tr.querySelector?tr.querySelector("td.name a"):null;
  $("xname").textContent=nm?nm.textContent:"";
  if(x)$("xmeta").textContent=typeName(x.t)+" · "+fmt(x.s)+" · "+fmtTime(x.mt);
  else{var d=tr.querySelector("td.dim");$("xmeta").textContent="文件夹 · "+(d?d.textContent.trim():"");}
  var sub=tr.querySelector("td.name .sub");
  $("xpath").textContent=x?disp(x.p):(sub?sub.textContent:"");
  var op=$("xopen"),dl=$("xdl"),en=$("xenter");
  if(x){dl.href=x.d;dl.setAttribute("download",x.n);
    op.style.display="";dl.style.display="";en.style.display="none";}
  else{op.style.display="none";dl.style.display="none";en.style.display="";}
  _xsheetRow=tr;
  _rememberFocus(nm||tr);
  $("xsheet").classList.add("open");$("scrim").classList.add("show");
  var c=$("xclose");if(c&&c.focus)c.focus();
}

/* ---------- 搜索下拉（文件/目录 + `/` Web 命令前缀建议） ----------*/
var SDROP={open:false,rows:[],nodes:[],idx:-1,total:0,blurT:null},SDROP_MAX=50;
var SDROP_CMDS=[
  {code:"peekserver accent",act:"run",label:"显示当前强调色与可选值",cat:"accent"},
  {code:"peekserver accent green",act:"run",label:"切换强调色为 green",cat:"accent"},
  {code:"peekserver accent blue",act:"run",label:"切换强调色为 blue",cat:"accent"},
  {code:"peekserver accent violet",act:"run",label:"切换强调色为 violet",cat:"accent"},
  {code:"peekserver accent teal",act:"run",label:"切换强调色为 teal",cat:"accent"},
  {code:"peekserver accent rose",act:"run",label:"切换强调色为 rose",cat:"accent"},
  {code:"peekserver set",act:"fill",fill:"peekserver set ",label:"新建/覆盖筛选集：<name> [=] <ext>...",cat:"filter set"},
  {code:"peekserver unset",act:"fill",fill:"peekserver unset ",label:"删除筛选集：<name>",cat:"filter set"}
];
function sdropAllowed(){
  var q=$("q");
  if(!q||document.activeElement!==q)return false;
  if(CONFIRM||CMD)return false;
  if(WCMD&&(!webCmdAllowed()||WCMD.busy))return false;
  if(PLUGIN_VIEW||TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW||RECV_VIEW)return false;
  if(document.querySelector(".modal.open,.xsheet.open"))return false;
  return q.offsetParent!==null;
}
function sdropClose(){
  var q=$("q"),box=$("sdrop");
  if(!SDROP.open&&(!box||box.hidden))return;
  SDROP.open=false;SDROP.rows=[];SDROP.nodes=[];SDROP.idx=-1;SDROP.total=0;
  if(box){box.hidden=true;box.innerHTML="";}
  if(q){q.setAttribute("aria-expanded","false");q.removeAttribute("aria-activedescendant");}
}
function sdropSelect(i){
  if(!SDROP.nodes.length){SDROP.idx=-1;return;}
  if(i<0)i=SDROP.nodes.length-1;
  if(i>=SDROP.nodes.length)i=0;
  SDROP.idx=i;
  for(var j=0;j<SDROP.nodes.length;j++){
    var n=SDROP.nodes[j],on=j===i;
    n.classList.toggle("on",on);
    n.setAttribute("aria-selected",on?"true":"false");
  }
  var q=$("q");
  if(q)q.setAttribute("aria-activedescendant",SDROP.nodes[i].id);
  try{SDROP.nodes[i].scrollIntoView({block:"nearest"});}catch(e){}
}
function sdropMove(d){
  if(!SDROP.nodes.length)return;
  sdropSelect((SDROP.idx<0?0:SDROP.idx)+d);
}
function sdropCmdSlash(raw){return String(raw||"").charAt(0)==="/";}
function sdropCmdDisplay(code,slash){
  var s=String(code||"");
  return slash?"/"+s.replace(/^peekserver\s+/,""):s;
}
function sdropCmdRow(cmd,box,slash){
  var i=SDROP.rows.length,row=el("div","srow scmdrow");
  var code=sdropCmdDisplay(cmd.code,slash);
  row.id="sdrop-r"+i;
  row.setAttribute("role","option");
  row.setAttribute("aria-selected","false");
  row.setAttribute("data-sdrop",String(i));
  row.setAttribute("data-sdrop-kind","cmd");
  row.setAttribute("data-sdrop-value",code);
  row.setAttribute("data-sdrop-act",cmd.act);
  row.appendChild(el("span","scmd","$"));
  row.appendChild(el("span","sname",code));
  row.appendChild(el("span","ssub",cmd.label));
  row.appendChild(el("span","smeta",cmd.cat));
  box.appendChild(row);
  SDROP.rows.push({kind:"cmd",cmd:cmd,slash:!!slash});
  SDROP.nodes.push(row);
}
function sdropCmdQuery(raw){
  var s=String(raw||"").replace(/[ \t]+/g," ").toLowerCase();
  if(s.charAt(0)==="/")s="peekserver "+s.slice(1).replace(/^\s+/,"");
  return s;
}
function sdropCmdMatches(raw){
  var qn=sdropCmdQuery(raw),out=[];
  if(!qn)return out;
  for(var i=0;i<SDROP_CMDS.length;i++){
    if(SDROP_CMDS[i].code.indexOf(qn)===0)out.push(SDROP_CMDS[i]);
  }
  return out;
}
function sdropCollectForQuery(q){
  var f=state.filters,old=f.q;
  f.q=String(q||"").toLowerCase();
  var dirs,files;
  try{dirs=visibleDirs();files=sorted();}finally{f.q=old;}
  return {dirs:dirs,files:files};
}
function sdropCmdFill(cmd,slash){
  if(!cmd)return;
  var q=$("q");
  if(typeof slash!=="boolean")slash=q?sdropCmdSlash(q.value):false;
  sdropClose();
  if(!q)return;
  q.value=sdropCmdDisplay(cmd.fill||cmd.code,slash);
  try{q.setSelectionRange(q.value.length,q.value.length);}catch(e){}
  q.focus();
}
function sdropCmdRun(cmd,slash){
  if(!cmd)return;
  var q=$("q");
  if(typeof slash!=="boolean")slash=q?sdropCmdSlash(q.value):false;
  sdropClose();
  if(!WCMD||WCMD.busy)return;
  if(q)q.value=sdropCmdDisplay(cmd.code,slash);
  submitWebCmd();
}
function sdropCmdActivate(cmd,slash){
  if(!cmd)return;
  if(cmd.act==="fill")sdropCmdFill(cmd,slash);
  else sdropCmdRun(cmd,slash);
}
function sdropRow(kind,obj,box){
  var i=SDROP.rows.length,row=el("div","srow");
  row.id="sdrop-r"+i;
  row.setAttribute("role","option");
  row.setAttribute("aria-selected","false");
  row.setAttribute("data-sdrop",String(i));
  row.setAttribute("data-sdrop-kind",kind);
  row.setAttribute("data-sdrop-value",kind==="dir"?obj.id:obj.k);
  row.appendChild(kind==="dir"?folderIcon(false):typeIcon(obj));
  var nm=kind==="dir"?obj.name:obj.n;
  var path=kind==="dir"?disp(obj.path):disp(obj.p||"");
  row.appendChild(el("span","sname",nm));
  if(path)row.appendChild(el("span","ssub",path));
  var meta=kind==="dir"?(obj.n+(obj.n===1?" item":" items")):(typeName(obj.t)+" · "+fmt(obj.s));
  row.appendChild(el("span","smeta",meta));
  box.appendChild(row);
  SDROP.rows.push(kind==="dir"?{kind:"dir",dir:obj}:{kind:"file",file:obj});
  SDROP.nodes.push(row);
}
function sdropBuild(){
  var box=$("sdrop");if(!box)return;
  var dirs=visibleDirs(),files=sorted(),total=dirs.length+files.length;
  box.innerHTML="";
  SDROP.open=true;SDROP.rows=[];SDROP.nodes=[];SDROP.idx=-1;SDROP.total=total;
  var dirsShown=Math.min(dirs.length,SDROP_MAX);
  var filesShown=Math.min(files.length,Math.max(0,SDROP_MAX-dirsShown));
  if(dirsShown){
    var dh=el("div","ssec","dirs");dh.setAttribute("role","presentation");box.appendChild(dh);
    for(var di=0;di<dirsShown;di++)sdropRow("dir",dirs[di],box);
  }
  if(filesShown){
    var fh=el("div","ssec","files");fh.setAttribute("role","presentation");box.appendChild(fh);
    for(var fi=0;fi<filesShown;fi++)sdropRow("file",files[fi],box);
  }
  if(!SDROP.rows.length){
    var em=el("div","sempty","no matching files");em.setAttribute("role","presentation");box.appendChild(em);
  }
  var foot=el("div","sfoot");foot.setAttribute("role","presentation");
  if(total>SDROP.rows.length)foot.appendChild(el("span","scount","showing "+SDROP.rows.length+" of "+total));
  else if(total)foot.appendChild(el("span","scount",total+" result"+(total===1?"":"s")));
  foot.appendChild(el("span","shint",SDROP.rows.length?"↑↓ select · ↵ open · esc close":"esc close"));
  box.appendChild(foot);
  box.hidden=false;box.scrollTop=0;
  var q=$("q");
  if(q)q.setAttribute("aria-expanded","true");
  if(SDROP.nodes.length)sdropSelect(0);
  else if(q)q.removeAttribute("aria-activedescendant");
}
function sdropCommandBuild(raw){
  var box=$("sdrop");if(!box)return;
  var cmds=sdropCmdMatches(raw);
  if(!cmds.length){sdropClose();return;}
  var slash=sdropCmdSlash(raw);
  var qn=sdropCmdQuery(raw);
  var rest=qn.replace(/^peekserver(?:\s+|$)/,"").trim();
  var dirs=[],files=[];
  if(rest){var m=sdropCollectForQuery(rest);dirs=m.dirs;files=m.files;}
  box.innerHTML="";
  SDROP.open=true;SDROP.rows=[];SDROP.nodes=[];SDROP.idx=-1;
  var total=cmds.length+dirs.length+files.length;SDROP.total=total;
  var remaining=SDROP_MAX;
  var cshow=Math.min(cmds.length,remaining);remaining-=cshow;
  var dshow=Math.min(dirs.length,remaining);remaining-=dshow;
  var fshow=Math.min(files.length,remaining);
  if(cshow){
    var ch=el("div","ssec","commands");ch.setAttribute("role","presentation");box.appendChild(ch);
    for(var ci=0;ci<cshow;ci++)sdropCmdRow(cmds[ci],box,slash);
  }
  if(dshow){
    var dh=el("div","ssec","dirs");dh.setAttribute("role","presentation");box.appendChild(dh);
    for(var di=0;di<dshow;di++)sdropRow("dir",dirs[di],box);
  }
  if(fshow){
    var fh=el("div","ssec","files");fh.setAttribute("role","presentation");box.appendChild(fh);
    for(var fi=0;fi<fshow;fi++)sdropRow("file",files[fi],box);
  }
  var foot=el("div","sfoot");foot.setAttribute("role","presentation");
  if(total>SDROP.rows.length)foot.appendChild(el("span","scount","showing "+SDROP.rows.length+" of "+total));
  else foot.appendChild(el("span","scount",total+" result"+(total===1?"":"s")));
  foot.appendChild(el("span","shint","↑↓ select · ↵ run · tab complete · esc close"));
  box.appendChild(foot);
  box.hidden=false;box.scrollTop=0;
  var q=$("q");
  if(q)q.setAttribute("aria-expanded","true");
  if(SDROP.nodes.length)sdropSelect(0);
  else if(q)q.removeAttribute("aria-activedescendant");
}
function sdropSync(){
  if(!SDROP)return;
  if(!sdropAllowed()){sdropClose();return;}
  var q=$("q"),raw=String(q.value||"");
  if(WCMD){sdropCommandBuild(raw);return;}
  var v=raw.trim().toLowerCase();
  if(!v||v!==state.filters.q){sdropClose();return;}
  sdropBuild();
}
function sdropActivate(i){
  if(typeof i!=="number"||isNaN(i))i=SDROP.idx;
  var row=SDROP.rows[i];
  if(!row)return;
  var q=$("q");
  if(row.kind==="cmd"){sdropCmdActivate(row.cmd,row.slash);return;}
  if(WCMD)endWebCmd(true);
  if(row.kind==="dir"){var d=row.dir;sdropClose();enterDir(d.id);}
  else{var x=row.file;sdropClose();openLb(x.k,q);}
}
document.addEventListener("mousedown",function(e){
  var t=e.target;
  if(t&&t.closest&&t.closest("#qClear")){e.preventDefault();return;} /* 点清除不让输入失焦*/
  if(!SDROP.open){
    if(t&&t.id==="q"&&document.activeElement===t){
      setTimeout(function(){if(document.activeElement===$("q"))sdropSync();},0);
    }
    return;
  }
  if(t&&t.id==="q")return;
  if(t&&t.closest&&t.closest("#sdrop"))return;
  sdropClose();
});

/* ---------- 事件（委托，绑定量保持在  的上限内） ----------*/
var qT=null;
function clearSearch(keepFocus){
  clearTimeout(qT);qT=null;
  state.filters.q="";$("q").value="";state.page=1;sdropClose();
  syncSearchClear();
  if(TRASH_VIEW)loadTrash();else render();   /* 只清搜索词*/
  if(keepFocus){try{$("q").focus();}catch(e){}}
}
function applySearch(){
  clearTimeout(qT);qT=null;
  if(CMD||WCMD)return;
  state.filters.q=$("q").value.trim().toLowerCase();state.page=1;
  if(TRASH_VIEW)loadTrash();else render();       /* trash 搜索走服务端*/
  sdropSync();
}
document.addEventListener("input",function(e){
  var t=e.target;
  if(t&&t.id==="shareTitleIn"){shareTitleFit(t);return;}   /* 标题空位按内容变宽*/
  if(!t||t.id!=="q")return;
  clearTimeout(qT);qT=null;
  syncSearchClear();
  if(CMD){
    if(CMD.kind==="page"){
      var d=String(t.value||"").replace(/\D/g,"");
      if(d!==t.value)t.value=d;
    }
    sdropClose();
    return;
  }
  var raw=t.value;
  if(webCmdAllowed()&&webCmdEligible(raw)){
    if(!WCMD)beginWebCmd();
    syncSearchClear();
    sdropSync();                                  /* 命令前缀建议*/
    return;
  }
  if(WCMD){endWebCmd(false);sdropClose();}
  syncSearchClear();
  sdropClose();                                /* 防抖期间旧行不可点击或激活*/
  qT=setTimeout(applySearch,120);
});
$("viewToggle").addEventListener("click",function(){
  state.view=state.view==="grid"?"list":"grid";
  lsSet(LS.view,state.view);syncView();render();});
document.addEventListener("change",function(e){
  var t=e.target;
  if(!t||t.id!=="sort")return;
  state.sort.key=t.value;
  state.sort.dir=SORT_DEFAULT[t.value];lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();});
$("sortDir").addEventListener("click",function(){state.sort.dir=state.sort.dir==="asc"?"desc":"asc";
  lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();});
$("refresh").addEventListener("click",function(){rescan();});
/* 「刷新」= **重新扫描磁盘**（POST /refresh），而不是 location.reload()：
   旧实现只重载页面，而索引来自启动快照——新增文件永远刷不出来（用户实机报的缺陷）。
   服务端把新增文件登记进白名单并回报"此刻仍在磁盘上"的完整索引，这里原地并入并重渲染，
   连筛选/排序/勾选都不用丢。*/
var RESCAN_PENDING=null;
var SERVICE_WATCH_SIG=null;
var SERVICE_WATCH_WARNED=false;
function _rescanDrain(){
  if(!RESCAN_PENDING)return;
  var p=RESCAN_PENDING;RESCAN_PENDING=null;
  rescan(p.silent,p.forceFiles,p.keepPath,p.onlyIfChanged,p.keepPreview);
}
function rescan(silent,forceFiles,keepPath,onlyIfChanged,keepPreview){
  if(PV_VIEW&&!forceFiles&&!_pvCanLeave())return;
  var b=$("refresh");
  if(TRASH_VIEW&&!forceFiles){loadTrash();return;}
  if(HOSTING_VIEW){loadHosting();return;}
  if(SHARES_VIEW){loadShares();return;}
  if(b.disabled){RESCAN_PENDING={silent:silent,forceFiles:forceFiles,keepPath:keepPath,
    onlyIfChanged:onlyIfChanged,keepPreview:keepPreview};return;}
  b.disabled=true;
  var previewGen=_lbGen,uploadRev=UP.rev;
  /* 服务模式的写接口要 CSRF；旧版漏了这个 header，POST /refresh 收到 403 HTML，
     r.json() 抛错 → 页面报"无法连接预览服务"，只能重启服务（真机反馈）。
     5s 轮询只请求签名；手动/写后强制 full，兜住内容-only 修改。*/
  var rurl=BASE+"/refresh"+(onlyIfChanged?"":"?full=1");
  /* full 只强制重扫。其他客户端可能已扫过，仍须带本页的快照版本。*/
  if(SERVICE_REV!==null)rurl+=(onlyIfChanged?"?since=":"&since=")+encodeURIComponent(SERVICE_REV);
  fetch(rurl,{method:"POST",headers:{"X-CSRF-Token":CSRF,"X-State-Epoch":EPOCH}})
  .then(function(r){
    if(r.status===409)return r.json().then(function(j){
      throw new Error((j&&j.error)||"索引已过期，请刷新页面");});
    if(!r.ok)throw new Error("HTTP "+r.status);return r.json();}).then(function(j){
    b.disabled=false;
    SERVICE_WATCH_WARNED=false;
    /* 请求期间可能已打开、切换或开始编辑。编辑中不消费快照和 rev，
       退出后按原 since 补齐；旧快照也不能判定新打开的文件已被删除。*/
    if(LBED.on){_rescanDrain();return;}
    var pvk=PV_VIEW&&_lbX()?_lbX().k:null;
    if(PV_VIEW&&previewGen!==_lbGen){
      if(j&&j.files&&!j.files.some(function(x){return x.k===pvk;})){_rescanDrain();return;}
      keepPath=null;
      keepPreview=true;
    }
    if(!j||!j.success){
      if(!silent)toast((j&&j.error)||"重新扫描失败");
      _rescanDrain();return;
    }
    /* 上传期间晚到的旧快照不能撤销刚插入的条目。后续请求仍接受 USB 重启后的低 rev。*/
    if(uploadRev!==UP.rev&&j.rev<UP.rev){_rescanDrain();return;}
    if(j.changed===false){
      if(SERVICE_REV!==null&&j.rev<SERVICE_REV){_rescanDrain();return;}
      if(j.trash_count!==undefined){TRASH_COUNT=j.trash_count;TRASH_TOTAL=TRASH_COUNT;}
      _rescanDrain();return;
    }
    var nextRev=Array.isArray(j.files)&&typeof j.rev==="number"?j.rev:SERVICE_REV;
    var sig=JSON.stringify({f:j.files||[],d:j.dirs||[]});
    if(onlyIfChanged&&SERVICE_WATCH_SIG===sig){
      SERVICE_REV=nextRev;              /* 同一快照，无需重绘*/
      _rescanDrain();return;
    }
    var filesByKey={},out=[];
    (j.files||[]).forEach(function(x){filesByKey[x.k]=x;});
    F.forEach(function(x){
      if(filesByKey[x.k])out.push(filesByKey[x.k]);        /* 服务端条目为准（w/tx/s/mt 可能变）*/
      else if(x._lazy&&!j.dirs)out.push(x);      /* 懒加载条目不在本次索引里时保留旧值*/
    });
    (j.files||[]).forEach(function(x){if(fileIdx(x.k)<0)out.push(x);});
    F=out;
    SERVICE_REV=nextRev;SERVICE_WATCH_SIG=sig;
    if(j.dirs)DIRS=j.dirs;      /* 服务模式：连同新目录（含 id）一起更新*/
    if(j.trash_count!==undefined){TRASH_COUNT=j.trash_count;TRASH_TOTAL=TRASH_COUNT;}
    LOADED={};                  /* 子目录层同样会变，下次进入时重新拉*/
    state.qv++;                 /* **必须**：sorted() 按 qv 指纹缓存，不改它就复用旧快照
                                    （实测症状——服务端/客户端集合都已是 3 条，页面仍只显示 2 条）*/
    if(PV_VIEW){
      render();
      var targetKey=null;
      if(keepPath){
        for(var k=0;k<F.length;k++){if(F[k].p===keepPath){targetKey=F[k].k;break;}}
      }
      if(!targetKey)targetKey=pvk;
      var target=targetKey&&byKey(targetKey);
      if(!target){closeLb(true);toast("文件已不存在");}
      else{
        if(pvk&&pvk!==targetKey&&state.selected[pvk]){
          delete state.selected[pvk];state.selected[targetKey]=1;   /* 选中态跟随*/
        }
        lbSet=filtered();lbIdx=-1;
        for(var i=0;i<lbSet.length;i++){if(lbSet[i].k===targetKey){lbIdx=i;break;}}
        /* 新名不匹配筛选时只保留当前预览，不改变列表。*/
        if(lbIdx<0){lbSet=[target];lbIdx=0;}
        if(keepPreview)$("lbIdx").textContent=(lbIdx+1)+" / "+lbSet.length;
        else showLb();
      }
    }else{
      render();
      _reloadCurrentDir();
    }
    if(!silent)toast(j.added?("已重新扫描：新增 "+j.added+" 个文件"):"已重新扫描：没有新文件");
    _rescanDrain();
  }).catch(function(err){b.disabled=false;
    var msg=(err&&err.message)||"无法连接预览服务";
    if(!silent){
      SERVICE_WATCH_WARNED=false;
      toast("重新扫描失败："+msg);
    }else if(!SERVICE_WATCH_WARNED&&/(401|索引已过期)/.test(msg)){
      /* 静默轮询遇到会话过期/索引代数变化只提示一次，避免每 5s 刷屏。*/
      SERVICE_WATCH_WARNED=true;
      toast("页面已过期，请刷新："+msg);
    }
    _rescanDrain();});
}
function syncSidebarBtn(){
  var b=$("filterBtn");if(!b)return;
  var mob=window.matchMedia&&window.matchMedia("(max-width:__BP_MOBILE__)").matches;
  var off=document.documentElement.classList.contains("sd-off");
  /* PC 左分隔（侧栏在左）/ 手机底部分隔（`.sd.sheet` 从底部弹出）；不做 A/B 翻转*/
  var icon=mob?"panel-bottom":"panel";
  if(b.getAttribute("data-icon")!==icon){
    b.setAttribute("data-icon",icon);
    b.innerHTML=svgIcon(icon,16);
  }
  if(mob){
    b.title="筛选";b.setAttribute("aria-label","筛选");
    b.setAttribute("aria-pressed",$("sidebar").classList.contains("open")?"true":"false");
    return;
  }
  /* 宽屏按钮 = 侧栏收纳开关；aria-pressed 反映侧栏是否展开*/
  b.title=off?"显示侧栏":"隐藏侧栏";
  b.setAttribute("aria-label",b.title);
  b.setAttribute("aria-pressed",off?"false":"true");
}
$("filterBtn").addEventListener("click",function(){
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  if(window.matchMedia&&window.matchMedia("(max-width:__BP_MOBILE__)").matches){
    var sb=$("sidebar");
    var on=!sb.classList.contains("open");
    sb.classList.toggle("sheet",on);sb.classList.toggle("open",on);
    $("scrim").classList.toggle("show",on);
    syncSidebarBtn();
    return;
  }
  /* PC 收纳/展开侧栏（持久化；手机走 sheet，不写这个键）*/
  var off=!document.documentElement.classList.contains("sd-off");
  document.documentElement.classList.toggle("sd-off",off);
  try{localStorage.setItem("ds-preview-side",off?"0":"1");}catch(e){}
  syncSidebarBtn();
});
$("filterClose").addEventListener("click",function(){var sb=$("sidebar");
  sb.classList.remove("sheet","open");$("scrim").classList.remove("show");syncSidebarBtn();});
$("theme").addEventListener("click",function(){applyTheme(document.documentElement.dataset.theme!=="light",true);});
$("ttl").addEventListener("click",function(e){
  if(e&&e.stopPropagation)e.stopPropagation();   /* 别让 document 的“点外部关菜单”立刻收起*/
  acctAsk("close",$("ttl"));
});
var ACCT_OPEN=false,ACCT_CONFIRM=null;
function acctSet(open){
  var b=$("acctBtn"),m=$("acctMenu");
  if(!b||!m)return;
  ACCT_OPEN=!!open;
  m.hidden=!ACCT_OPEN;
  b.setAttribute("aria-expanded",ACCT_OPEN?"true":"false");
  if(!ACCT_OPEN)acctReset();                 /* 直接收起菜单也结束两步态*/
  if(ACCT_OPEN&&!ACCT_CONFIRM){
    var first=m.querySelector("button:not([hidden]):not(:disabled)");
    if(first)first.focus();
  }
}
/* 顶栏确认改菜单内两步——先隐藏动作项，显示 confirm/cancel*/
function acctReset(){
  if(!ACCT_CONFIRM)return;
  ACCT_CONFIRM=null;
  var a=$("acctAction"),c=$("acctConfirm"),x=$("acctCancel");
  if(a)a.hidden=false;
  if(c){c.hidden=true;c.classList.remove("danger");}
  if(x)x.hidden=true;
  syncAcctAction();                         /* 恢复当前视图的动作名（share/close/logout）*/
}
function acctAsk(action,trigger){
  var a=$("acctAction"),c=$("acctConfirm"),x=$("acctCancel");
  if(!a||!c||!x)return;
  ACCT_CONFIRM={action:action,trigger:trigger||$("acctBtn")};
  $("acctEject").hidden=true;
  c.textContent=action==="eject"?"confirm eject":action==="logout"?"confirm logout":
    (action==="share"?(RECV_VIEW?"confirm end receive":"confirm end share"):"confirm close");
  c.classList.add("danger");c.hidden=false;x.hidden=false;a.hidden=true;
  acctSet(true);
  /* 默认焦点 cancel：回车不误确认；不移焦输入框、移动端不弹键盘*/
  try{x.focus();}catch(e){}
}
function acctRun(){
  var act=ACCT_CONFIRM?ACCT_CONFIRM.action:null;
  acctReset();acctClose(true);
  if(act==="eject"){
    toast("正在弹出，请勿拔出");
    fetch("/usb/eject",{method:"POST",headers:{"X-USB-Eject":window.DS_EJECT}})
      .then(function(r){return r.json();}).then(function(j){
        if(j.denied){window.DS_EJECT="denied";syncAcctAction();}
        if(j.success)location.replace("/");
        else toast(j.error||"弹出失败，暂勿拔出");
      }).catch(function(){toast("未确认弹出，请刷新检查，暂勿拔出");});
    return;
  }
  if(act==="logout"){$("logoutForm").submit();return;}
  if(act==="share"){closeShare();return;}
  if(act==="close")closePreviewService();
}
function acctClose(refocus){
  acctReset();
  if(!ACCT_OPEN)return;
  acctSet(false);
  if(refocus!==false){var b=$("acctBtn");if(b&&b.focus)b.focus();}
}
function syncAcctAction(){
  var b=$("acctBtn"),a=$("acctAction");
  if(!b||!a)return;
  if(ACCT_CONFIRM)return;                    /* 两步确认期间不改动作项*/
  if(USB_VIEW){
    var ulabel=ADMIN_URL?"login":"";
    a.textContent=ulabel;a.hidden=!ADMIN_URL;a.classList.remove("danger");
    var eject=$("acctEject");
    eject.hidden=!window.DS_EJECT;
    var denied=window.DS_EJECT==="denied";
    eject.disabled=denied||window.DS_EJECT==="disabled";
    eject.title=denied?"UDisks 拒绝卸载，请检查服务账户权限":(eject.disabled?"主机缺少 udisksctl":"");
    b.disabled=!ADMIN_URL&&eject.hidden;
    b.setAttribute("aria-disabled",b.disabled?"true":"false");
    b.title=eject.hidden&&ADMIN_URL?"登录管理后台":"网络 U 盘";
    return;
  }
  var label=HOST_VIEW?"":(SHARE_VIEW?(RECV_VIEW?"end receive":"end share")
    :(SERVICE?"logout":"close preview"));
  a.textContent=label;
  a.hidden=!!HOST_VIEW;
  a.classList.toggle("danger",!!SHARE_VIEW);
  b.disabled=!!HOST_VIEW;
  b.setAttribute("aria-disabled",HOST_VIEW?"true":"false");
  b.title=HOST_VIEW?"":("账户 · "+label);
  if(HOST_VIEW)acctClose(false);
}
$("acctBtn").addEventListener("click",function(e){
  e.preventDefault();e.stopPropagation();
  if(!$("acctBtn").disabled)acctSet(!ACCT_OPEN);
});
$("acctAction").addEventListener("click",function(e){
  e.preventDefault();e.stopPropagation();
  if(USB_VIEW){acctClose(true);if(ADMIN_URL)location.href=ADMIN_URL;return;}
  if(SHARE_VIEW){acctAsk("share",$("acctBtn"));return;}
  if(PV_VIEW&&!_pvCanLeave()){acctClose(true);return;}
  acctAsk(SERVICE?"logout":"close",$("acctBtn"));
});
/* 手机端全屏无缩放——绿点仍显示，但语义上不可用：
   aria-hidden + 不可聚焦 + disabled，读屏/Tab/点击都不会把它当可用控件。*/
var MQ_ZOOM=window.matchMedia?window.matchMedia("(max-width:__BP_MOBILE__)"):null;
function syncZoomAvail(){
  /* 窗口缩放已移除；保留函数给旧媒体查询回调调用。*/
}
function _onMqZoom(){syncZoomAvail();syncSidebarBtn();}
if(MQ_ZOOM){
  if(MQ_ZOOM.addEventListener)MQ_ZOOM.addEventListener("change",_onMqZoom);
  else if(MQ_ZOOM.addListener)MQ_ZOOM.addListener(_onMqZoom);
}

$("clearFilters").addEventListener("click",function(e){
  e.stopPropagation();   /* 别让侧栏委托把 trash 视图重置成文件视图*/
  clearSearch(false);    /* 只清搜索词*/
});
$("q").addEventListener("focus",function(){
  if(PV_VIEW){
    if(CMD&&CMD.fromPreview)return;             /* 预览改名不退出预览*/
    if(!_pvKeepOnListChange()){this.blur();return;}
  }
  sdropSync();
});
$("q").addEventListener("blur",function(){
  if(CONFIRM)return;                         /* 确认模式收起输入不结束命令态*/
  if(CMD)endCmd();                          /* 离开输入即放弃未提交的命令*/
  if(WCMD&&!WCMD.busy){                     /* 离开命令输入恢复原搜索*/
    if(SDROP.open){                         /* 点下拉行会先 blur；延后一拍让 click 取消*/
      if(SDROP.blurT)clearTimeout(SDROP.blurT);
      SDROP.blurT=setTimeout(function(){
        SDROP.blurT=null;
        if(WCMD&&!WCMD.busy)endWebCmd(true);
        sdropClose();
      },0);
    }else endWebCmd(true);
  }
});
$("sidebar").addEventListener("click",function(e){
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  var pbtn=e.target.closest?e.target.closest("[data-plugin]"):null;
  if(pbtn){
    var pid=pbtn.getAttribute("data-plugin");
    if(PLUGIN_VIEW===pid)closePlugin();else openPlugin(pid);
    return;
  }
  /* 点击任意非插件侧栏项 = 退出插件；后续分支照常导航/渲染。*/
  if(PLUGIN_VIEW)_leavePluginDom();
  var sysTree=e.target.closest?e.target.closest("[data-sys-tree]"):null;
  if(sysTree){
    var sk=sysTree.getAttribute("data-sys-tree");
    SYS_OPEN[sk]=SYS_OPEN[sk]?0:1;render();return;
  }
  var sharesBtn=e.target.closest?e.target.closest("[data-shares]"):null;
  if(sharesBtn){
    /* 沿用 单击语义——当前 shares 行再点收起；其余一次进入并展开。*/
    if(SHARES_VIEW&&SYS_OPEN.shares){SYS_OPEN.shares=0;render();}
    else{SYS_OPEN.shares=1;enterShares();}
    return;
  }
  var editedBtn=e.target.closest?e.target.closest("[data-edited]"):null;
  if(editedBtn){enterEdited();return;}
  var trashBtn=e.target.closest?e.target.closest("[data-trash]"):null;
  if(trashBtn){enterTrash();return;}
  var hostBtn=e.target.closest?e.target.closest("[data-hosting]"):null;
  if(hostBtn){enterHosting();return;}
  if(TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW){
    TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();}
  var rootTree=e.target.closest?e.target.closest("[data-root-tree]"):null;
  if(rootTree){
    var rp=rootTree.getAttribute("data-root-tree");
    EXPANDED[rp]=isExpanded({path:rp})?0:1;render();return;
  }
  var tree=e.target.closest?e.target.closest("[data-tree]"):null;
  if(tree){toggleDir(dirById(tree.getAttribute("data-tree")),false);return;}
  var b=e.target.closest?e.target.closest("[data-f]"):null;if(!b)return;
  var nav=b.getAttribute("data-nav");          /* 非当前一次进入；当前行再点收起*/
  if(nav){var rec=dirById(nav);
    if(!rec)return;
    if(isExpanded(rec)&&state.filters.dir===rec.path){EXPANDED[rec.path]=0;render();}
    else{EXPANDED[rec.path]=1;enterDir(rec.id);}
    return;}
  var f=b.getAttribute("data-f"),v=b.getAttribute("data-v");
  if(f==="type"||f==="set"){
    state.filters.type=(f==="type"?v:"");
    state.filters.set=(f==="set"?v:"");
  }else state.filters[f]=v;
  state.page=1;render();});
$("crumb").addEventListener("click",function(e){
  var crumbView=e.target.closest?e.target.closest("[data-crumb-view]"):null;
  if(crumbView&&crumbView.getAttribute("data-crumb-view")==="shares"){enterShares();return;}
  if(TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW){
    TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();}
  var up=e.target.closest?e.target.closest("#crumbUp"):null;
  if(up){goUp();return;}
  var b=e.target.closest?e.target.closest("[data-crumb]"):null;
  if(!b)return;
  var target=b.getAttribute("data-crumb");
  if(target!==state.filters.dir)clearSelection();  /* 切目录清空，点当前 crumb 不清*/
  state.filters.dir=target;expandAncestors(state.filters.dir);
  state.page=1;render();});
$("chips").addEventListener("click",function(e){
  var b=e.target.closest?e.target.closest("[data-chip]"):null;if(!b)return;
  var f=b.getAttribute("data-chip");
  sdropClose();
  if(f==="q"){state.filters.q="";$("q").value="";syncSearchClear();}
  else state.filters[f]="";
  state.page=1;
  if(TRASH_VIEW)loadTrash();else render();     /**/
});
$("content").addEventListener("click",function(e){
  var cn=e.target.closest?e.target.closest("[data-key]"):null;
  if(cn)setCursor(cn.getAttribute("data-key"));
},true);
$("content").addEventListener("click",function(e){
  var t=e.target;
  var hcap=t.closest?t.closest("[data-host-cap]"):null;
  if(hcap){cycleHostCap();return;}
  if(t.tagName==="INPUT")return;
  /* links 行点击重开结果态；勾选框/EDIT 按钮与链接不参与。*/
  var shr=t.closest?t.closest("tr[data-share-id]"):null;
  if(shr&&!(t.closest&&t.closest("input,button,a,select,label"))){
    var sid=shr.getAttribute("data-share-id"),sit=null;
    SHARE_ITEMS.forEach(function(x){if(String(x.id)===sid)sit=x;});
    if(sit){openShareResult(sit,shr);return;}
  }
  var chip=t.closest?t.closest("#efClear"):null;
  if(chip){clearAllFilters();return;}
  var th=t.closest?t.closest("th.sortable"):null;
  if(th){var k=th.getAttribute("data-k");
    if(state.sort.key===k)state.sort.dir=state.sort.dir==="asc"?"desc":"asc";
    else{state.sort.key=k;state.sort.dir=SORT_DEFAULT[k];}
    lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();return;}
  var he=t.closest?t.closest("[data-hist-key]"):null;
  if(he){openShareHistory(he.getAttribute("data-hist-share"),he.getAttribute("data-hist-ord"),he.getAttribute("data-hist-name"));return;}
  var en=t.closest?t.closest("[data-enter]"):null;
  if(en){e.preventDefault();enterDir(en.getAttribute("data-enter"));return;}   /* 进入目录*/
  var o=t.closest?t.closest("[data-open]"):null;
  if(o){e.preventDefault();openLb(o.getAttribute("data-open"),o);return;}
  /* 手机：点行的空白区 → 详情抽屉。名称链接/复选框/操作按钮都在上方分流或在此排除，
     保证"看详情"不抢"预览/进入/勾选"的语义。*/
  if(window.matchMedia&&window.matchMedia("(max-width:__BP_MOBILE__)").matches){
    if(!(t.closest&&t.closest("a,input,button,select,label"))){
      var mtr=t.closest?t.closest("tr"):null;if(mtr)xsheetOpen(mtr);
    }
  }
});
$("pickAll").addEventListener("change",function(){
  if(HOSTING_VIEW){
    if(this.checked)HOSTING_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(EDITED_VIEW){
    if(this.checked)EDITED_ITEMS.forEach(function(it){state.selected[editedKey(it)]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(SHARES_VIEW){
    if(this.checked)SHARE_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(TRASH_VIEW){
    if(this.checked)TRASH_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  selectAllFiltered(this.checked);});
$("content").addEventListener("change",function(e){
  var t=e.target;
  if(t&&t.getAttribute&&t.getAttribute("data-pick")){
    var k=t.getAttribute("data-pick");
    if(t.checked)state.selected[k]=1;else delete state.selected[k];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-dir-pick")){
    var id=t.getAttribute("data-dir-pick");
    if(t.checked)state.selectedDirs[id]=1;else delete state.selectedDirs[id];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-hosting-pick")){
    var hid=t.getAttribute("data-hosting-pick");
    if(t.checked)state.selected[hid]=1;else delete state.selected[hid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-trash-pick")){
    var tid=t.getAttribute("data-trash-pick");
    if(t.checked)state.selected[tid]=1;else delete state.selected[tid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-share-pick")){
    var sid=t.getAttribute("data-share-pick");
    if(t.checked)state.selected[sid]=1;else delete state.selected[sid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-edited-pick")){
    var ek=t.getAttribute("data-edited-pick");
    if(t.checked)state.selected[ek]=1;else delete state.selected[ek];
    renderActionBar();syncPickState();syncPickAll();}
});
function cyclePageSize(){
  var i=PAGE_SIZES.indexOf(state.pageSize);
  state.pageSize=PAGE_SIZES[(i+1)%PAGE_SIZES.length];
  state.page=1;lsSet(LS.size,String(state.pageSize));
  if(TRASH_VIEW)loadTrash();else render();     /**/
}
$("pager").addEventListener("click",function(e){
  var capTok=e.target.closest?e.target.closest("#hostCapTok"):null;
  if(capTok){cycleHostCap();return;}
  var szb=e.target.closest?e.target.closest("[data-size]"):null;
  if(szb){cyclePageSize();return;}
  var jb=e.target.closest?e.target.closest("[data-jump]"):null;
  if(jb){startPageCmd(parseInt(jb.getAttribute("data-jump"),10)||1);return;}
  var b=e.target.closest?e.target.closest("[data-go]"):null;if(!b||b.disabled)return;
  state.page=parseInt(b.getAttribute("data-go"),10);
  if(TRASH_VIEW)loadTrash();else render();     /**/
});
$("actionbar").addEventListener("click",function(e){
  var b=e.target.closest?e.target.closest("button"):null;if(!b)return;
  if(b.id==="pathsBtn")copyPaths();
  else if(b.id==="zipDl")zipDownload();
  else if(b.id==="hostingBtn")hostingFromSelection();
  else if(b.id==="hostCopyBtn")copyHostingUrls();
  else if(b.id==="hostRotateBtn")rotateHosting();
  else if(b.id==="hostResetBtn")resetHosting();
  else if(b.id==="hostUnpublishBtn")unpublishHosting();
  else if(b.id==="uploadBtn"){if(!UP.busy)$("upFile").click();}
  else if(b.id==="recvUpload"){if(!UP.busy&&RECV_BYTES<RECV_CAP)$("recvFile").click();}
  else if(b.id==="upCancel")upCancel();
  else if(b.id==="newFolderBtn")startCmd("mkdir");
  else if(b.id==="newFileBtn")startCmd("newfile");
  else if(b.id==="copyBtn")clipSelection("copy");
  else if(b.id==="cutBtn")clipSelection("cut");
  else if(b.id==="pasteBtn")pasteClip();
  else if(b.id==="renameBtn")startCmd("rename");
  else if(b.id==="trashBtn")openDelete();
  else if(b.id==="shareBtn")openShare();
  else if(b.id==="shareCopyBtn")copySelectedShares();
  else if(b.id==="shareCurlBtn")copySharePageCurl();
  else if(b.id==="serveUpBtn")$("serveUpFiles").click();
  else if(b.id==="shareRegenBtn")openShareRegenerate();
  else if(b.id==="shareRevokeBtn")openShareRevoke();
  else if(b.id==="shareCleanBtn")openShareClean();
  else if(b.id==="editDeleteBtn")openEditDelete();
  else if(b.id==="restoreBtn")restoreSelection();
  else if(b.id==="emptyBtn")openEmpty();
  else if(b.id==="clearSel"){clearSelection();render();}});
$("actionbar").addEventListener("change",function(e){
  if(e.target&&e.target.id==="upFile"){upStart(e.target.files);e.target.value="";}});
document.addEventListener("click",function(e){
  var t=e.target;
  var srow=t&&t.closest?t.closest("[data-sdrop]"):null;
  if(srow){
    if(SDROP.blurT){clearTimeout(SDROP.blurT);SDROP.blurT=null;}
    sdropActivate(parseInt(srow.getAttribute("data-sdrop"),10));
    return;
  }
  if(SDROP.open&&!(t&&t.id==="q"))sdropClose();
  if(ACCT_OPEN&&(!t||!t.closest||!t.closest("#acctBtn,#acctMenu")))acctClose(false);
  var qclr=t&&t.closest?t.closest("#qClear"):null;
  if(qclr){clearSearch(true);return;}          /* 复用既有 click 委托*/
  /* 命令栏确认与顶栏菜单两步都走这一条委托（不新增事件绑定）*/
  if(t&&t.id==="confirmOk"){confirmAccept(true);return;}
  if(t&&t.id==="confirmCancel"){cancelConfirm();return;}
  if(t&&t.id==="acctEject"&&USB_VIEW&&!t.disabled){if(PV_VIEW&&!_pvCanLeave())return;acctAsk("eject",t);return;}
  if(t&&t.id==="acctConfirm"){acctRun();return;}
  if(t&&t.id==="acctCancel"){
    acctReset();
    var aa=USB_VIEW&&!$("acctEject").hidden?$("acctEject"):$("acctAction");if(aa&&aa.focus)aa.focus();
    return;
  }
  var htb=t&&t.closest?t.closest("#hostingTrafficTok"):null;
  if(htb){cycleHostingTraffic();return;}
  var sb=t&&t.closest?t.closest("#shareTtlTok,#shareEditTok,#shareSizeTok,#shareSpeedTok"):null;
  if(sb){
    if(sb.id==="shareTtlTok")cycleShareTtl();
    else if(sb.id==="shareEditTok")cycleShareEditLimit();
    else if(sb.id==="shareSizeTok")cycleShareSize();
    else if(sb.id==="shareSpeedTok")cycleShareSpeed();
    return;
  }
  if(t.id==="retTok"){cycleRetention();return;}
  if(t.id==="retReset"){applyReset();return;}
  if(t.id==="pluginImportOk"){pluginImportClick();return;}
  if(t.id==="pluginImportLater"){pluginImportLater();return;}
  if(t.id==="shareCreate"){createShare();return;}
  if(t.id==="hostingCreate"){submitHostingPublish();return;}
  if(t.id==="shareCopy"){copyShare();return;}
  if(t.id==="shareCopyCurl"){copyShareCurl();return;}
  var hb=t.closest?t.closest("[data-hist-act]"):null;
  if(hb){histAction(hb.getAttribute("data-hist-act"),hb.getAttribute("data-hist-id"));return;}
  var sa=t.closest?t.closest("[data-share-add]"):null;
  if(sa){shareEditAdmin(sa.getAttribute("data-share-add"),"add");return;}
  var se=t.closest?t.closest("[data-share-edit]"):null;
  if(se){shareEditAdmin(se.getAttribute("data-share-edit"),se.getAttribute("data-share-act"));return;}
  if(t.id==="shareHistoryClear"){clearShareHistory();return;}
  if(t.id==="lbCap"){                        /* 点预览头文件名 → 顶部命令行改名*/
    var nx=_lbX();
    if(_lbRenameOK(nx)){
      if(e.preventDefault)e.preventDefault();  /* 阻止点击后浏览器把焦点移回 body*/
      startCmd("rename",{file:nx.k});
    }
    return;
  }
  /* 沿用这一条 document click 委托，零新增事件绑定*/
  if(t.id==="lbFull"){_pvFullToggle();return;}
  if(t.id==="lbReflow"){_lbToggleReflow();return;}
  if(t.id==="lbLines"){_lbToggleLines();return;}
  if(t.id==="lbHosting"){hostingFromPreview();return;}
  if(t.id==="lbShare"){openSharePreview();return;}
  if(t.id==="lbNet"){_lbToggleNet();return;}
  if(t.classList&&t.classList.contains("md-task")){
    if(t.disabled||LBED.saving)return;
    _mdTaskToggle(t);return;}
});
$("scrim").addEventListener("click",function(){$("sidebar").classList.remove("sheet","open");closeModal("xsheet");$("scrim").classList.remove("show");syncSidebarBtn();});
document.querySelectorAll("[data-close]").forEach(function(b){
  b.addEventListener("click",function(){closeModal(b.getAttribute("data-close"));
    /* 详情抽屉里的操作——「预览」与点名称同语义（走灯箱，不离开画廊）、
       「进入」按当前行找目录入口。复用这一个委托，故零新增事件绑定。*/
    if(!_xsheetRow)return;
    if(b.id==="xopen"){var k=_xsheetRow.getAttribute("data-key");
      if(k)openLb(k,_xsheetRow.querySelector("td.name a"));}
    else if(b.id==="xenter"){var en=_xsheetRow.querySelector("[data-enter]");if(en)en.click();}});});
$("hiddenToggle").addEventListener("click",function(){
  if(!SERVICE)return;
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  post("/hidden",{show:!SHOW_HIDDEN}).then(function(j){
    if(j&&j.success){location.reload();return;}
    toast((j&&j.error)||"切换失败");}).catch(function(){toast("切换失败：无法连接服务");});
});
/* 从原 #closeOk 提炼——供顶栏菜单两步与 TTL 共用*/
function closePreviewService(){
  post("/close",{}).then(function(j){
    toast(j&&j.success?"预览服务已关闭，链接失效":"关闭失败，请重试");
  }).catch(function(){toast("已关闭或无法连接（服务已停止）");});
}
$("lbClose").addEventListener("click",requestCloseLb);
/* F5/关标签前提示，避免编辑未保存的 textarea 缓冲被静默丢弃。*/
window.addEventListener("beforeunload",function(e){
  if(LBED&&LBED.dirty){e.preventDefault();e.returnValue="";}
});
$("utilClose").addEventListener("click",function(){closeModal("shareOv");closeModal("hostingOv");closeModal("shareHistoryOv");});
Array.prototype.forEach.call(document.querySelectorAll(".util-tabs .ut"),function(b){
  b.addEventListener("click",function(){
    var which=b.getAttribute("data-util");
    if(which==="history"){
      if($("shareHistoryOv").classList.contains("open"))return;
      if(typeof HIST_CTX!=="undefined"&&HIST_CTX)openShareHistory(HIST_CTX.share,HIST_CTX.ord,HIST_CTX.name);
      return;
    }
    if(which==="hosting"){if($("hostingOv").classList.contains("open"))return;closeModal("shareOv");$("hostingBtn").click();}
    else{if($("shareOv").classList.contains("open"))return;closeModal("hostingOv");$("shareBtn").click();}
  });
});
$("pvDiscard").addEventListener("click",_lbDiscard);
$("pvSave").addEventListener("click",function(){_lbSave(true,true);});
$("lbEdit").addEventListener("click",function(e){
  e.stopPropagation();
  if(LBED.on)_lbSave(true);else _lbEnterEdit();
});
$("conflictOv").addEventListener("click",function(e){
  var t=e.target;
  if(!t||!t.closest)return;
  var c=t.closest("[data-conflict]");
  if(c){_chooseConflict(c.getAttribute("data-conflict"));return;}
  if(t.closest("[data-close]"))_cancelConflict();
});
$("lbCopy").addEventListener("click",function(e){e.stopPropagation();copyLbText();});
$("lbPrev").addEventListener("click",function(e){e.stopPropagation();if(LBED.on)return;stepLb(-1);});
$("lbNext").addEventListener("click",function(e){e.stopPropagation();if(LBED.on)return;stepLb(1);});
/* 卡片式外壳：滚动容器是卡片内的 #content。固定框架（顶栏、左侧筛选栏、
   卡片头、分页条）上的滚轮统一转发给它——这些区域与 #content 不是父子链，浏览器不会
   自动滚。浮层（抽屉/灯箱/弹层）与"自身可滚的筛选栏"保持原生；文档仍可滚（≤1100px 的
   窄屏形态）时一律放行。*/
var _contentBox=$("content"),_sidebarBox=$("sidebar");
document.addEventListener("wheel",function(e){
  if(!_contentBox||document.scrollingElement.scrollHeight>window.innerHeight+1)return;
  var t=e.target;if(!t)return;
  if(t.closest&&t.closest("#pv,.modal,.xsheet"))return;   /* 预览在 #pv 内，自身可滚*/
  if(_contentBox.contains(t))return;
  if(_sidebarBox&&_sidebarBox.contains(t)&&_sidebarBox.scrollHeight>_sidebarBox.clientHeight+1)return;
  if(/^(SELECT|TEXTAREA)$/.test(t.tagName||""))return;
  e.preventDefault();_contentBox.scrollTop+=e.deltaY;},{passive:false});
document.addEventListener("keydown",function(e){
  if(e.isComposing)return;                    /* 输入法组合期间不抢 Enter/Esc*/
  /* 命令栏确认模式优先处理——y 确认、n/Esc 取消、空 Enter 取消、
     Enter 仅在焦点 #confirmOk 时确认、Delete 忽略。*/
  if(CONFIRM){
    var ck=String(e.key||"");
    if(ck==="y"||ck==="Y"){e.preventDefault();confirmAccept(false);return;}
    if(ck==="n"||ck==="N"||ck==="Escape"){e.preventDefault();cancelConfirm();return;}
    /* 确认条内左右键按空间位置移焦，Enter 激活当前焦点*/
    if(ck==="ArrowLeft"){e.preventDefault();$("confirmCancel").focus();return;}
    if(ck==="ArrowRight"){e.preventDefault();$("confirmOk").focus();return;}
    if(ck==="Enter"){
      e.preventDefault();
      if(document.activeElement===$("confirmOk"))confirmAccept(false);
      else cancelConfirm();
      return;
    }
    if(ck==="Delete"){e.preventDefault();return;}
  }
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"&&LBED.on){
    e.preventDefault();_lbSave(false);return;      /* 保存并留在编辑*/
  }
  /* 标题空位里回车直接创建（与顶部命令行“回车执行”一致）*/
  if(e.key==="Enter"&&e.target&&e.target.id==="shareTitleIn"){
    e.preventDefault();
    var sc=$("shareCreate");
    if(sc&&!sc.hidden&&!sc.disabled)createShare();
    return;
  }
  /* 先应用待处理的普通搜索，再沿用下拉的选中、激活和关闭逻辑。*/
  if(qT!==null&&e.target&&e.target.id==="q"&&!WCMD&&
     (e.key==="Enter"||e.key==="ArrowDown"||e.key==="ArrowUp"||e.key==="Escape")&&
     sdropAllowed())applySearch();
  /* 搜索/命令下拉键盘操作；仅当输入框聚焦时导航，Esc 可随时关闭下拉。*/
  if(SDROP.open&&!CMD){
    if(e.key==="Escape"){e.preventDefault();sdropClose();return;}
    if(e.target&&e.target.id==="q"){
      if(e.key==="ArrowDown"){e.preventDefault();sdropMove(1);return;}
      if(e.key==="ArrowUp"){e.preventDefault();sdropMove(-1);return;}
      if(e.key==="Tab"){
        var srowT=SDROP.rows[SDROP.idx];
        if(srowT&&srowT.kind==="cmd"){e.preventDefault();sdropCmdFill(srowT.cmd,srowT.slash);}
        else sdropClose();
        return;
      }
      if(e.key==="Enter"){
        if(SDROP.nodes.length){e.preventDefault();sdropActivate(SDROP.idx);}
        return;
      }
    }
  }
  if(e.key==="Escape"){
    if(ACCT_OPEN){e.preventDefault();acctClose(true);return;}
    if(WCMD){e.preventDefault();endWebCmd(true);render();return;}   /* Esc 恢复搜索*/
    if(CMD&&CMD.fromPreview){e.preventDefault();endCmd();return;}  /* 只取消命令*/
    endCmd();
    if($("conflictOv").classList.contains("open")){_cancelConflict();return;}
    if($("xsheet").classList.contains("open")){closeModal("xsheet");return;}
    /* 浮层（.modal.open / .xsheet.open）按最上层只关一层；conflict、xsheet 已按
       既有优先级先处理，工具 pane 弹层（link/hosting/history）之后才继续退灯箱。*/
    var ov=_topOpenModal();
    if(ov){closeModal(ov);return;}
    lbEsc();return;
  }
  if(WCMD&&e.target&&e.target.id==="q"){
    if(e.key==="Enter"){e.preventDefault();submitWebCmd();return;}
    if(e.key==="Escape"){e.preventDefault();endWebCmd(true);render();return;}
  }
  if(CMD&&e.target&&e.target.id==="q"){
    if(e.key==="Enter"){e.preventDefault();cmdSubmit();return;}
    if(e.key==="Escape"){e.preventDefault();endCmd();return;}
  }
  var tag=(e.target&&e.target.tagName||"").toLowerCase();
  var typing=tag==="input"||tag==="textarea"||tag==="select";
  if(!typing&&!document.querySelector(".modal.open")){
    if(e.key==="/"&&!e.ctrlKey&&!e.metaKey&&!e.altKey
       &&!document.querySelector(".xsheet.open")&&!LBED.on){
      var qs=$("q");
      if(qs&&qs.offsetParent!==null){e.preventDefault();qs.focus();return;}
    }
    var mod=e.ctrlKey||e.metaKey;
    if(mod&&e.key.toLowerCase()==="c"){e.preventDefault();clipSelection("copy");return;}
    if(mod&&e.key.toLowerCase()==="x"){e.preventDefault();clipSelection("cut");return;}
    if(mod&&e.key.toLowerCase()==="v"){
      if(e.shiftKey)return;   /* Ctrl+Shift+V 跳过内部 CLIP，强制系统剪贴板*/
      if(CLIP){e.preventDefault();pasteClip();return;}   /* 内部剪贴板仍优先*/
      return;                  /* CLIP 为空时放行原生 paste（系统文件/图片）*/
    }
    if(mod&&e.shiftKey&&e.key.toLowerCase()==="n"){e.preventDefault();startCmd("mkdir");return;}
    if(e.key==="F2"){e.preventDefault();startCmd("rename");return;}
    if(e.key==="Delete"){e.preventDefault();openDelete();return;}
  }
  if(CMD&&CMD.fromPreview)return;            /* 命令输入时左右键不翻预览*/
  if(!PV_VIEW)return;
  if(e.key==="ArrowLeft")stepLb(-1);
  if(e.key==="ArrowRight")stepLb(1);});
