/* ---------- M9 分享：创建 / 管理 / 复制 / 撤销 ----------*/
var SHARE_PENDING=[],SHARE_CLEAN_PENDING=[];
function enterShares(){
  if(!SERVICE)return;
  endCmd();                                  /* 切视图即取消未提交的命令*/
  SYS_OPEN.shares=1;
  SHARES_VIEW=true;TRASH_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();
  state.filters.q="";state.filters.type="";state.filters.set="";
  $("q").value="";
  syncSearchClear();
  loadShares();
}
function loadShares(){
  fetch(BASE+"/shares").then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"读取链接失败");return;}
    SHARE_ITEMS=j.items||[];
    SHARE_COUNT=(j.count!==undefined)?j.count:SHARE_ITEMS.length;
    /* 接收方编辑后 edited 计数会变；随 /shares 刷新，避免必须 F5 才出现子行*/
    if(j.edited_count!==undefined)EDITED_COUNT=parseInt(j.edited_count,10)||0;
    render();
  }).catch(function(){toast("读取链接失败");});
}
function fmtLeft(ts){
  var d=Math.max(0,Math.floor(ts-Date.now()/1000));
  var h=Math.floor(d/3600),m=Math.floor((d%3600)/60),s=d%60;
  return (h?pad(h)+":":"")+pad(m)+":"+pad(s);
}
function selectedShares(){
  return SHARE_ITEMS.filter(function(it){return !!state.selected[it.id];});
}
function paintShareExpiry(){
  Array.prototype.forEach.call(document.querySelectorAll("[data-share-exp]"),function(n){
    var ts=parseFloat(n.getAttribute("data-share-exp"));
    if(ts<=Date.now()/1000){n.textContent="expired";n.className="share-status";return;}
    var left=ts-Date.now()/1000;
    n.textContent=fmtLeft(ts);
    n.className="share-status"+(left<300?" danger":(left<1800?"":" ok"));
  });
}
function shareRow(it){
  var recv=it.mode==="receive";
  var row=el("tr");row.setAttribute("data-share-id",String(it.id));
  if(state.selected[it.id])row.className="sel";
  var td0=el("td");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
  cb.checked=!!state.selected[it.id];cb.setAttribute("data-share-pick",String(it.id));
  cb.setAttribute("aria-label","选中链接 "+it.id);td0.appendChild(cb);row.appendChild(td0);
  var td=el("td","name");
  /* 主行 = 分享标题；空标题回退 `1 file`/`N files`。次行是文件名。*/
  var title=(it.title||"").trim();
  var label=title||(recv?"receive":(it.count===1?(it.names[0]||"1 file"):(it.count+" files")));
  td.appendChild(el("bdi",null,label));
  if(recv){
    var rsub=el("span","sub","receive · "+(it.target||""));
    td.appendChild(rsub);
  }else if(it.names&&it.names.length&&(it.count>1||title)){
    var sub=el("span","sub");
    sub.appendChild(document.createTextNode(it.names.join("、")+(it.count>3?" …":"")));
    td.appendChild(sub);
  }
  row.appendChild(td);
  /* EDIT 紧跟 CONTENT；N · close 或仅 0（点击加一轮并开放）*/
  var te=el("td","c-edit");
  if(it.allow_edit){
    var cnt=parseInt(it.remaining,10)||0;
    var add=el("button","edit-add"+(cnt>0?" on":""),String(cnt));add.type="button";
    add.setAttribute("data-share-add",String(it.id));
    add.disabled=!it.can_add;
    add.setAttribute("aria-label","剩余编辑轮数 "+cnt+"，点击加一轮");
    add.title=cnt>=9?"最多 9 轮":
      (it.can_add?"点击加一轮（上限 9）":"没有可增加的轮数");
    if(cnt>0){
      var eb=el("button","b q","close");eb.type="button";
      eb.setAttribute("data-share-edit",String(it.id));
      eb.setAttribute("data-share-act","close");
      eb.title="结束编辑，剩余轮数归零";
      var wrap=el("span","edit-cell");
      wrap.appendChild(add);wrap.appendChild(el("span","edit-sep","·"));wrap.appendChild(eb);
      te.appendChild(wrap);
    }else{
      te.appendChild(add);
    }
  } else {
    te.appendChild(document.createTextNode("—"));
  }
  row.appendChild(te);
  var tdS=el("td","dim c-size",recv?(fmt(it.recv_bytes)+" / "+fmt(it.recv_cap)):fmt(it.bytes));
  if(recv)tdS.title="received / capacity";
  row.appendChild(tdS);
  /* 创建时间用相对时间（与文件 MODIFIED / edited LAST EDIT 同口径），title 给完整时间*/
  var tdT=el("td","dim c-time",fmtRel(it.created_at));
  tdT.title=fmtTime(it.created_at);
  row.appendChild(tdT);
  var ex=el("td","dim c-exp");
  if(it.revoked){
    ex.appendChild(el("span","share-status rev","revoked"));
  }else{
    var st=el("span","share-status"+(it.expired?"":" ok"),it.expired?"expired":fmtLeft(it.expires_at));
    st.setAttribute("data-share-exp",String(it.expires_at));
    ex.appendChild(st);
  }
  row.appendChild(ex);
  return row;
}
function renderShares(){
  $("count").innerHTML="<b>"+SHARE_ITEMS.length+"</b> links";
  $("pager").innerHTML="";
  var c=$("content");c.innerHTML="";
  if(!SHARE_ITEMS.length){
    c.appendChild(el("div","empty","no links yet — select files or one folder and press link"));
    return;
  }
  var tb=el("table","filelist sharelist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";h0.setAttribute("aria-label","选择");
  tr.appendChild(h0);
  tr.appendChild(el("th",null,"content"));
  var hc=el("th","c-edit","edit");hc.style.width="calc(var(--col-time) + var(--space-4))";tr.appendChild(hc);
  var hs=el("th","c-size","size");hs.style.width="var(--col-size)";tr.appendChild(hs);
  var ht=el("th","c-time","created");ht.style.width="var(--col-time)";tr.appendChild(ht);
  var he=el("th","c-exp","expires");he.style.width="var(--col-time)";tr.appendChild(he);
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  SHARE_ITEMS.forEach(function(it){body.appendChild(shareRow(it));});
  tb.appendChild(body);c.appendChild(tb);
  paintShareExpiry();
}
var HIST_CTX=null;
function enterEdited(){
  if(!SERVICE)return;
  endCmd();                                  /* 切视图即取消未提交的命令*/
  SYS_OPEN.shares=1;
  EDITED_VIEW=true;SHARES_VIEW=false;TRASH_VIEW=false;HOSTING_VIEW=false;clearSelection();
  state.filters.q="";state.filters.type="";state.filters.set="";
  $("q").value="";
  syncSearchClear();
  loadEdited();
}
function loadEdited(){
  fetch(BASE+"/share/edited").then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"读取编辑归档失败");return;}
    EDITED_ITEMS=j.items||[];EDITED_COUNT=EDITED_ITEMS.length;
    render();
  }).catch(function(){toast("读取编辑归档失败");});
}
function editedKey(it){return "e:"+it.share_id+":"+it.ord;}
function selectedEdited(){
  return EDITED_ITEMS.filter(function(it){return !!state.selected[editedKey(it)];});
}
var EDIT_DEL_PENDING=[];
function openEditDelete(){
  var sel=selectedEdited();
  if(!sel.length){toast("没有选中编辑归档");return;}
  EDIT_DEL_PENDING=sel.slice();
  startConfirm({mode:"delete revisions:",text:"删除 "+sel.length+" 个文件的全部编辑归档？",
    danger:true,ok:"delete",onOk:deleteEditedRevisions,trigger:$("editDeleteBtn")});
}
function deleteEditedRevisions(){
  if(!EDIT_DEL_PENDING.length)return Promise.resolve(false);
  var list=EDIT_DEL_PENDING.slice();EDIT_DEL_PENDING=[];
  var done=0,failed=0,i=0;
  return new Promise(function(resolve){
    function finish(){
      clearSelection();loadEdited();
      toast(failed?("已删除 "+done+"；失败 "+failed):("已删除 "+done+" 个归档"));
      resolve(true);
    }
    function next(){
      if(i>=list.length){finish();return;}
      var it=list[i++];
      post("/share/history/clear",{share_id:parseInt(it.share_id,10),
        ord:parseInt(it.ord,10)}).then(function(j){
        if(j&&j.success)done++;else failed++;
        next();
      }).catch(function(){failed++;next();});
    }
    next();
  });
}
function renderEdited(){
  $("count").innerHTML="<b>"+EDITED_ITEMS.length+"</b> edited files";
  $("pager").innerHTML="";
  var c=$("content");c.innerHTML="";
  if(!EDITED_ITEMS.length){
    c.appendChild(el("div","empty","no edited files yet"));
    return;
  }
  var tb=el("table","filelist editlist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";h0.setAttribute("aria-label","选择");
  tr.appendChild(h0);
  tr.appendChild(el("th",null,"file"));
  var hs=el("th","c-text c-share","share");
  hs.style.width="calc(var(--col-time) + var(--space-4))";tr.appendChild(hs);
  var hv=el("th","c-vers","versions");
  hv.style.width="var(--col-size)";tr.appendChild(hv);
  var hz=el("th","c-size","size");
  hz.style.width="var(--col-size)";tr.appendChild(hz);
  var ht=el("th","c-time","last edit");
  ht.style.width="var(--col-time)";tr.appendChild(ht);
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  EDITED_ITEMS.forEach(function(it){
    var row=el("tr"),k=editedKey(it);
    if(state.selected[k])row.className="sel";
    row.setAttribute("data-hist-key",k);
    row.setAttribute("data-hist-share",String(it.share_id));
    row.setAttribute("data-hist-ord",String(it.ord));
    row.setAttribute("data-hist-name",it.name);
    var td0=el("td");
    var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
    cb.checked=!!state.selected[k];cb.setAttribute("data-edited-pick",k);
    cb.setAttribute("aria-label","选中归档 "+it.name);td0.appendChild(cb);
    row.appendChild(td0);
    row.appendChild(el("td","name",it.name));
    row.appendChild(el("td","c-text c-share",it.share_label||""));
    row.appendChild(el("td","dim c-vers",String(it.versions)));
    row.appendChild(el("td","dim c-size",fmt(it.bytes)));
    var tdTime=el("td","dim c-time",fmtRel(it.last_at));
    tdTime.title=fmtTime(it.last_at);
    row.appendChild(tdTime);
    body.appendChild(row);
  });
  tb.appendChild(body);c.appendChild(tb);
}
function openShareHistory(shareId,ord,name){
  HIST_CTX={share:shareId,ord:ord,name:name||""};
  $("shareHistoryTitle").textContent="history · "+(name||("share #"+shareId));
  $("shareHistoryList").innerHTML="";
  $("shareHistoryFoot").textContent="";
  openModal("shareHistoryOv",$("content"));
  fetch(BASE+"/share/history?id="+encodeURIComponent(shareId)+
        "&ord="+encodeURIComponent(ord)).then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"读取历史失败");return;}
    renderShareHistory(j.items||[]);
  }).catch(function(){toast("读取历史失败");});
}
function renderShareHistory(items){
  var list=$("shareHistoryList");list.innerHTML="";
  $("shareHistoryFoot").textContent=items.length+(items.length===1?" revision":" revisions");
  if(!items.length){list.appendChild(el("div","empty","no revisions"));return;}
  items.forEach(function(it){
    var row=el("div","histrow");
    row.appendChild(el("span","dim",fmtTime(it.created_at)));
    row.appendChild(el("span","dim c-size",fmt(it.size)));
    var acts=el("span","acts");
    var dl=el("button","b q","download");dl.type="button";
    dl.setAttribute("data-hist-act","download");dl.setAttribute("data-hist-id",String(it.id));acts.appendChild(dl);
    var rs=el("button","b q","restore");rs.type="button";
    rs.setAttribute("data-hist-act","restore");rs.setAttribute("data-hist-id",String(it.id));acts.appendChild(rs);
    var del=el("button","b q danger","delete");del.type="button";
    del.setAttribute("data-hist-act","delete");del.setAttribute("data-hist-id",String(it.id));acts.appendChild(del);
    row.appendChild(acts);list.appendChild(row);
    syncButtonSeps(acts);   /* 历史行是重建式渲染，逐行同步中点*/
  });
}
function histAction(act,id){
  if(!id)return;
  if(act==="download"){location.href=BASE+"/share/revision/"+encodeURIComponent(id);return;}
  if(act==="restore"){
    post("/share/restore",{id:parseInt(id,10)}).then(function(j){
      if(!j||!j.success){toast((j&&j.error)||"恢复失败");return;}
      toast("已恢复");if(HIST_CTX)openShareHistory(HIST_CTX.share,HIST_CTX.ord,HIST_CTX.name);
      loadEdited();
    }).catch(function(){toast("失败：无法连接服务");});return;
  }
  if(act==="delete"){
    post("/share/revision/delete",{ids:[parseInt(id,10)]}).then(function(j){
      if(!j||!j.success){toast((j&&j.error)||"删除失败");return;}
      if(HIST_CTX)openShareHistory(HIST_CTX.share,HIST_CTX.ord,HIST_CTX.name);
      loadEdited();
    }).catch(function(){toast("失败：无法连接服务");});return;
  }
}
function clearShareHistory(){
  if(!HIST_CTX)return;
  post("/share/history/clear",{share_id:parseInt(HIST_CTX.share,10),
    ord:parseInt(HIST_CTX.ord,10)}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"清理失败");return;}
    closeModal("shareHistoryOv");loadEdited();
  }).catch(function(){toast("失败：无法连接服务");});
}
function shareEditAdmin(id,action){
  post("/share/edit",{id:parseInt(id,10),action:action}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"操作失败");return;}
    loadShares();if(EDITED_COUNT)loadEdited();
  }).catch(function(){toast("失败：无法连接服务");});
}
function shareText(it){
  return location.origin+it.path;
}
function copyShareText(text,okMsg){
  function done(){toast(okMsg||"已复制链接");}
  function fallback(){
    var ta=document.createElement("textarea");ta.value=text;
    ta.style.position="fixed";ta.style.left="-9999px";ta.setAttribute("readonly","");
    document.body.appendChild(ta);ta.select();
    var ok=false;try{ok=document.execCommand("copy");}catch(e){}
    document.body.removeChild(ta);
    if(ok)done();else toast("复制失败：请手动复制");
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done,fallback);
  }else fallback();
}
function copySelectedShares(){
  var sel=selectedShares(),active=sel.filter(function(it){return it.active;});
  if(!active.length){toast("没有可复制的有效链接");return;}
  var skipped=sel.length-active.length;
  var text=active.map(shareText).join("\n\n");
  copyShareText(text,"已复制 "+active.length+" 条链接"+
    (skipped?"（跳过 "+skipped+" 条已关闭）":""));
}
function copyShare(){
  if(!SHARE_MADE)return;
  copyShareText(location.origin+SHARE_MADE.path,"已复制链接");
}
function shareCurlCmd(path,mode){
  var url=location.origin+path;
  var q='"'+String(url).replace(/"/g,'\\"')+'"';
  if((mode||"send")==="receive")return "curl -fL -F \"file=@x.bin\" "+q+"/u";
  return "curl -fL -o share.zip "+q+"/zip";
}
function shareCurlMsg(forResult){
  var who=forResult?"（发给对方执行）":"";
  if(isLocalHost())return "已复制 curl 命令"+who+"（本机地址，仅本机可用）";
  return "已复制 curl 命令"+who;
}
function copyShareCurl(){
  if(!SHARE_MADE)return;
  copyShareText(shareCurlCmd(SHARE_MADE.path,SHARE_MADE.mode),shareCurlMsg(true));
}
function copySharePageCurl(){
  if(!SHARE_VIEW)return;
  copyShareText(shareCurlCmd(BASE,RECV_VIEW?"receive":"send"),shareCurlMsg());
}
function writableDir(p){
  if(!p)return false;
  var r=rootOf(p);
  return !!r&&ROOT_RO[r]!==true;
}
/* 方向由选择/位置决定；混合/多目录直接不给 link，避免语义冲突。*/
function linkContext(){
  if(!SERVICE||SHARE_VIEW||RECV_VIEW)return null;
  var nf=Object.keys(state.selected).length,nd=Object.keys(state.selectedDirs).length;
  if(nf>0&&nd>0)return null;
  if(nf>0){
    var items=Object.keys(state.selected).map(byKey).filter(Boolean);
    return items.length?{mode:"send",items:items}:null;
  }
  if(nd===1){
    var d=dirById(Object.keys(state.selectedDirs)[0]);
    if(d&&writableDir(d.path))return {mode:"receive",dir:d,label:disp(d.path)};
    return null;
  }
  if(nd===0){
    var p=state.filters.dir;
    if(!p&&ROOTS.length>1)return null;
    if(!p&&ROOTS.length===1){
      var rid=ROOT_IDS[ROOTS[0]];
      if(rid&&writableDir(ROOTS[0]))return {mode:"receive",
        dir:{id:rid,path:ROOTS[0],name:rootLabel(ROOTS[0])},label:disp(ROOTS[0])};
      return null;
    }
    if(p&&writableDir(p)){
      var id=dirIdByPath(p);
      if(id)return {mode:"receive",dir:dirById(id)||{id:id,path:p,name:baseName(p)},label:disp(p)};
    }
  }
  return null;
}
function shareCmdHtml(){
  var recv=MAKE_MODE==="receive";
  var flags = '<span class="grp"><span class="flg">--ttl</span>'
    + '<button type="button" class="tok val" id="shareTtlTok" title="切换有效期" aria-label="切换链接有效期">'
    + '<b id="shareTtlText">' + shareTtlLabel(MAKE_TTL) + '</b></button></span>'
    + (recv
      ? '<span class="grp"><span class="flg">--size</span>'
        + '<button type="button" class="tok val" id="shareSizeTok" title="整条链接的接收容量，点击切换 8/16 G" aria-label="接收容量">'
        + '<b id="shareSizeText">' + MAKE_SIZE_GB + '</b></button></span>'
        + '<span class="grp"><span class="flg">--speed</span>'
        + '<button type="button" class="tok val" id="shareSpeedTok" title="整条链接的上传限速，点击切换不限/30/50/100 MB/s" aria-label="上传限速">'
        + '<b id="shareSpeedText">' + (MAKE_SPEED_MB ? String(MAKE_SPEED_MB) : 'off') + '</b></button></span>'
      : '<span class="grp" id="shareEditGroup"><span class="flg">--edit</span>'
        + '<button type="button" class="tok edit' + (MAKE_EDIT_LIMIT > 0 ? " on" : "") + '" id="shareEditTok"'
        + ' title="可编辑轮数 0-9，点击 +1" aria-label="可编辑轮数">'
        + '<b id="shareEditText">' + MAKE_EDIT_LIMIT + '</b></button></span>');
  /* 标题改为 --title；命令与终端 `peekserver link send/receive` 同形。
     flags 包进 .smflags——桌面 display:contents 保持原布局，手机上独占一行。*/
  return '<span class="p">$</span> peekserver link '+(recv?"receive":"send")
    + ' <span class="grp"><span class="flg">--title</span>'
    + ' <input id="shareTitleIn" class="share-title" type="text" maxlength="40"'
    + ' placeholder="title" aria-label="链接标题" autocomplete="off" spellcheck="false"></span>'
    + '<span class="smflags">' + flags + '</span>'
    + '<span class="share-cmd-paths" id="shareCmdPaths"></span>';
}
/* 标题空位随内容变宽（6ch–24ch），空值按 placeholder 量宽，保持下划线可见*/
function shareTitleFit(el){
  if(!el)return;
  var ctx=shareTitleFit._ctx;
  if(!ctx){ctx=document.createElement("canvas").getContext("2d");shareTitleFit._ctx=ctx;}
  try{ctx.font=getComputedStyle(el).font;}catch(e){return;}
  var w=ctx.measureText(el.value||el.placeholder||"").width;
  el.style.width=Math.max(58,Math.min(300,Math.ceil(w)+12))+"px";
}
function shareCmdPathsText(){
  if(MAKE_MODE==="receive"){
    var p=MAKE_TARGET&&MAKE_TARGET.path;
    return p?shellArg(disp(p)):"";
  }
  return SHARE_PICK.map(function(x){return shellArg(disp(x.p||""));}).join(" ");
}
function syncShareCommand(){
  var t = $("shareTtlText"); if (t) t.textContent = shareTtlLabel(MAKE_TTL);
  var e = $("shareEditTok"), et = $("shareEditText");
  if (et) et.textContent = String(MAKE_EDIT_LIMIT);
  if (e) {
    e.classList.toggle("on", MAKE_EDIT_LIMIT > 0);
    e.setAttribute("aria-label", "可编辑轮数 " + MAKE_EDIT_LIMIT);
    e.title = MAKE_EDIT_LIMIT >= 9 ? "最多 9 轮" : "可编辑轮数 0-9，点击 +1";
  }
  var sz = $("shareSizeText"); if (sz) sz.textContent = String(MAKE_SIZE_GB);
  var sp = $("shareSpeedText"); if (sp) sp.textContent = MAKE_SPEED_MB ? String(MAKE_SPEED_MB) : "off";
  var cp = $("shareCmdPaths"); if (cp) cp.textContent = shareCmdPathsText();
  var sf = $("shareFoot");
  if (sf && MAKE_MODE === "receive" && $("shareResult").hidden)
    sf.textContent = "receive · " + MAKE_SIZE_GB + " G" + (MAKE_SPEED_MB ? " · " + MAKE_SPEED_MB + " M/s" : "");
  var cs = $("shareCreateStatus");
  if (cs && !SHARE_VIEW) cs.textContent = MAKE_MODE === "receive" ? "upload only"
    : (MAKE_EDIT_LIMIT > 0 ? "editable" : "read-only");
}
function resetShareCmd(){
  $("shareCmd").innerHTML = shareCmdHtml();
  syncShareCommand();
}
function cycleShareTtl(){
  var i = SHARE_TTLS.indexOf(MAKE_TTL);
  MAKE_TTL = SHARE_TTLS[(i + 1) % SHARE_TTLS.length];
  syncShareCommand();
}
function cycleShareEditLimit(){
  if(MAKE_EDIT_LIMIT < 9)MAKE_EDIT_LIMIT += 1;
  syncShareCommand();
}
function cycleShareSize(){
  MAKE_SIZE_GB = MAKE_SIZE_GB === 8 ? 16 : 8;
  syncShareCommand();
}
function cycleShareSpeed(){
  var speeds = [0, 30, 50, 100];
  MAKE_SPEED_MB = speeds[(speeds.indexOf(MAKE_SPEED_MB) + 1) % speeds.length];
  syncShareCommand();
}
function openShare(items,opts){
  opts=opts||{};
  if(!SERVICE)return;
  var ctx=null;
  if(!items){
    ctx=linkContext();
    if(!ctx){toast("请选择文件，或进入可写目录/选中一个目录");return;}
    items=ctx.mode==="send"?ctx.items:[];
  }else{
    items=items.filter(Boolean);
    if(!items.length){toast("没有可链接文件");return;}
  }
  SHARE_PICK=items;SHARE_MADE=null;SHARE_BUSY=false;
  MAKE_TTL=86400; MAKE_EDIT_LIMIT=0;
  MAKE_SIZE_GB=8; MAKE_SPEED_MB=0;
  MAKE_MODE=(ctx&&ctx.mode==="receive")?"receive":"send";
  MAKE_TARGET=(MAKE_MODE==="receive")?ctx.dir:null;
  $("shareSel").innerHTML="";
  if(MAKE_MODE==="receive"){
    $("shareSel").hidden=true;
    $("shareTargetRow").hidden=false;
    $("shareTargetName").textContent=ctx.label||disp(ctx.dir.path);
    $("shareSelStat").hidden=true;
    $("shareFoot").textContent="receive · "+MAKE_SIZE_GB+" G";
  }else{
    items.forEach(function(x){
      var row=el("div","smrow");
      row.appendChild(el("span","ic",typeName(x.t).charAt(0)));
      row.appendChild(el("span","nm",x.n));
      row.appendChild(el("span","mt",typeName(x.t)));
      row.appendChild(el("span","mt",fmt(x.s||0)));
      $("shareSel").appendChild(row);
    });
    $("shareSel").hidden=false;
    $("shareTargetRow").hidden=true;
    $("shareSelStat").hidden=false;$("shareSelN").hidden=false;
    $("shareSelN").textContent=String(items.length);
    $("shareFoot").textContent="selected "+items.length+" files";
  }
  var canEdit=items.some(function(x){
    return /\.(txt|md|markdown)$/i.test(x.n||"") && (x.s||0)<=2097152;
  });
  if(opts.defaultEdit&&canEdit)MAKE_EDIT_LIMIT=1;
  $("shareResult").hidden=true;
  $("shareCapRow").hidden=true;
  $("shareQrRow").hidden=true;
  $("shareQr").removeAttribute("src");
  $("shareQrNote").hidden=true;
  $("shareCopy").hidden=true;
  $("shareCopyCurl").hidden=true;
  $("shareCreate").hidden=false;
  $("shareCreate").disabled=false;
  resetShareCmd();
  var eg=$("shareEditGroup");
  if(eg)eg.hidden=!canEdit;
  var ms=$("linkModeSend"),mr=$("linkModeRecv");
  if(ms)ms.className=MAKE_MODE==="send"?"on":"";
  if(mr)mr.className=MAKE_MODE==="receive"?"on":"";
  openModal("shareOv",opts.trigger||$("shareBtn"));
  var ti=$("shareTitleIn");
  if(ti){ti.value="";shareTitleFit(ti);ti.focus();}
}
/* 预览头 share——当前文件直接进创建弹层；可编辑文本默认开 1 轮。*/
function openSharePreview(){
  var x=_lbX();
  if(!SERVICE||SHARE_VIEW||!x)return;
  openShare([x],{trigger:$("lbShare"),defaultEdit:true});
}
/* 结果态二维码。localhost/0.0.0.0 对手机不可达，只显示一行提示。*/
function isLocalHost(){
  var h=(location.hostname||"").toLowerCase();
  return h==="127.0.0.1"||h==="localhost"||h==="::1"||h==="[::1]"||h==="0.0.0.0";
}
function renderShareQr(it,active){
  var grid=$("shareRGrid"),row=$("shareQrRow"),img=$("shareQr"),note=$("shareQrNote");
  if(!row||!img||!note)return;
  if(grid)grid.classList.remove("loop");
  img.removeAttribute("src");img.hidden=false;note.hidden=true;row.hidden=true;
  if(!active)return;
  row.hidden=false;
  if(isLocalHost()){
    img.hidden=true;note.hidden=false;
    if(grid)grid.classList.add("loop");
    return;
  }
  img.src=BASE+"/share/qr/"+it.id;
}
function showShareResult(it,created){
  var mode=it.mode||MAKE_MODE,recv=(mode==="receive");
  var active=(it.active!==undefined)?!!it.active:true;
  SHARE_MADE={path:it.path,mode:mode};
  $("shareLink").textContent=location.origin+it.path;
  $("shareExpOut").textContent=fmtTime(it.expires_at);
  $("shareSel").hidden=true;
  $("shareSelStat").hidden=true;
  $("shareTargetRow").hidden=true;
  $("shareResult").hidden=false;
  $("shareCapRow").hidden=!recv;
  if(recv){
    var cap=it.recv_cap||(MAKE_SIZE_GB*1073741824);
    $("shareCapOut").textContent=Math.round(cap/1073741824)+" G";
  }
  $("shareCmd").innerHTML='<span class="p">$</span> '+mode+(created?" created":"");
  var foot;
  if(!active)foot=it.revoked?"revoked":"expired";
  else if(recv)foot="receive · "+Math.round((it.recv_cap||MAKE_SIZE_GB*1073741824)/1073741824)+" G"+
    ((created&&MAKE_SPEED_MB)?(" · "+MAKE_SPEED_MB+" M/s"):"");
  else foot=((created?SHARE_PICK.length:(it.count||0)))+" files · read-only";
  $("shareFoot").textContent=foot;
  $("shareCopy").hidden=!active;
  $("shareCopyCurl").hidden=!active;
  $("shareCreate").hidden=true;
  $("shareCreate").disabled=false;
  renderShareQr(it,active);
}
/* links 行点击 → 重开同一个 auth 壳结果态（含二维码），不新增弹层。*/
function openShareResult(it,trigger){
  if(!SERVICE||!it)return;
  var recv=(it.mode==="receive");
  SHARE_PICK=[];SHARE_MADE=null;SHARE_BUSY=false;
  MAKE_MODE=recv?"receive":"send";MAKE_TARGET=null;
  var ms=$("linkModeSend"),mr=$("linkModeRecv");
  if(ms)ms.className=recv?"":"on";
  if(mr)mr.className=recv?"on":"";
  $("shareSel").innerHTML="";
  var eg=$("shareEditGroup");if(eg)eg.hidden=true;
  showShareResult(it,false);
  openModal("shareOv",trigger||$("shareBtn"));
}
function createShare(){
  if(SHARE_BUSY)return;
  if(MAKE_MODE==="receive"){
    if(!MAKE_TARGET)return;
  }else if(!SHARE_PICK.length)return;
  var ttl=MAKE_TTL;
  SHARE_BUSY=true;$("shareCreate").disabled=true;
  var titleIn=$("shareTitleIn");
  var title=titleIn?titleIn.value:"";
  var payload={ttl:ttl,title:title};
  if(MAKE_MODE==="receive"){
    payload.mode="receive";payload.dir=MAKE_TARGET.id;payload.size=MAKE_SIZE_GB;payload.speed=MAKE_SPEED_MB;
  }else{
    payload.files=SHARE_PICK.map(function(x){return x.k;});
    payload.edit_limit=MAKE_EDIT_LIMIT;
  }
  post("/share",payload)
    .then(function(j){
      SHARE_BUSY=false;$("shareCreate").disabled=false;
      if(!j||!j.success){toast((j&&j.error)||"链接创建失败");return;}
      SHARE_MADE=j;
      SHARE_COUNT=(j.share_count!==undefined)?j.share_count:SHARE_COUNT+1;
      showShareResult(j,true);
      renderSidebar();
      toast("link created");
    }).catch(function(){
      SHARE_BUSY=false;$("shareCreate").disabled=false;
      toast("失败：无法连接服务");
    });
}
function openShareRevoke(){
  var sel=selectedShares();
  if(!sel.length){toast("没有选中链接");return;}
  if(!sel.every(function(it){return it.active;})){toast("只能停用全部选中的有效链接");return;}
  SHARE_PENDING=sel.map(function(it){return it.id;});
  startConfirm({mode:"revoke:",text:"停用 "+sel.length+" 条链接？",danger:true,ok:"revoke",
    onOk:revokeShare,trigger:$("shareRevokeBtn")});
}
function revokeShare(){
  if(!SHARE_PENDING.length)return Promise.resolve(false);
  return post("/share/revoke",{ids:SHARE_PENDING}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"停用失败");return false;}
    var errs=j.errors||[];
    SHARE_COUNT=(j.share_count!==undefined)?j.share_count:SHARE_COUNT;
    SHARE_PENDING=[];clearSelection();
    toast(errs.length?("已停用 "+((j.done)||0)+"；失败 "+errs.length):
                      ("已停用 "+((j.done)||0)));
    loadShares();return true;
  }).catch(function(){toast("失败：无法连接服务");return false;});
}
var SHARE_REGEN_PENDING=null;
function openShareRegenerate(){
  var sel=selectedShares();
  if(sel.length!==1||!sel[0].active){toast("请选择一条有效链接");return;}
  SHARE_REGEN_PENDING=sel[0].id;
  startConfirm({mode:"regenerate:",text:"换新 token？旧链接立即失效。",danger:true,ok:"regenerate",
    onOk:regenerateShare,trigger:$("shareRegenBtn")});
}
function regenerateShare(){
  if(!SHARE_REGEN_PENDING)return Promise.resolve(false);
  var id=SHARE_REGEN_PENDING;SHARE_REGEN_PENDING=null;
  return post("/share/regenerate",{id:id}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"重新生成失败");return false;}
    clearSelection();loadShares();
    toast("已重新生成链接");return true;
  }).catch(function(){toast("失败：无法连接服务");return false;});
}
function openShareClean(){
  var sel=selectedShares();
  if(!sel.length){toast("没有选中链接");return;}
  if(!sel.every(function(it){return !it.active;})){toast("只能清理已停用或过期的链接");return;}
  SHARE_CLEAN_PENDING=sel.map(function(it){return it.id;});
  startConfirm({mode:"clean:",text:"清理 "+sel.length+" 条已停用/过期记录？",danger:true,ok:"clean",
    onOk:cleanShares,trigger:$("shareCleanBtn")});
}
function cleanShares(){
  if(!SHARE_CLEAN_PENDING.length)return Promise.resolve(false);
  return post("/share/clean",{ids:SHARE_CLEAN_PENDING}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"清理失败");return false;}
    var errs=j.errors||[];
    SHARE_COUNT=(j.share_count!==undefined)?j.share_count:SHARE_COUNT;
    SHARE_CLEAN_PENDING=[];clearSelection();
    toast(errs.length?("已清理 "+((j.done)||0)+"；失败 "+errs.length):
                      ("已清理 "+((j.done)||0)));
    loadShares();return true;
  }).catch(function(){toast("失败：无法连接服务");return false;});
}
setInterval(function(){if(SHARES_VIEW)paintShareExpiry();},1000);
function fmtShareTtl(s){
  s=Math.max(0,s);
  var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),c=s%60;
  return (h?String(h).padStart(2,"0")+":":"")+
    String(m).padStart(2,"0")+":"+String(c).padStart(2,"0");
}
function shareExpTick(){
  if(!SHARE_VIEW)return;
  var b=$("shareExpVal");
  if(!b)return;
  if(SHARE_TTL<=0){
    b.textContent="expired";
    $("shareExp").classList.add("expired");
    var z=$("zipDl");if(z){z.disabled=true;z.hidden=true;}
    var ru=$("recvUpload");if(ru){ru.disabled=true;ru.hidden=false;}
    Array.prototype.forEach.call(document.querySelectorAll("#content a[download]"),function(a){
      a.removeAttribute("href");a.classList.add("dead");
    });
    return;
  }
  b.textContent=fmtShareTtl(SHARE_TTL);
  SHARE_TTL--;
}
function recvType(name){
  var m=/\.([a-z0-9]+)$/i.exec(name||""),e=m?("."+m[1].toLowerCase()):"";
  if(/\.(png|jpe?g|gif|webp|bmp|avif)$/.test(e))return "img";
  if(/\.(mp4|m4v|webm|ogv|mov|mkv|avi|3gp|ts)$/.test(e))return "video";
  if(/\.(mp3|m4a|aac|wav|ogg|oga|opus|flac|wma|aiff)$/.test(e))return "audio";
  if(/\.(iso|img|dmg|vhd|vhdx|qcow2|vmdk)$/.test(e))return "disk";
  if(/\.(html?|svg)$/.test(e))return "html";
  if(/\.(txt|md|markdown|log|csv|json|xml|ya?ml|toml|ini|conf|sh|py|js|ts|css|go|rs|c|h|cpp|java|rb|php)$/.test(e))return "txt";
  return "other";
}
function recvAvailable(){return Math.max(0,RECV_CAP-RECV_BYTES);}
function recvSync(){
  var cap=$("recvCap");
  if(cap){cap.hidden=false;cap.textContent="available "+fmt(recvAvailable())+" / "+fmt(RECV_CAP);}
  var full=RECV_BYTES>=RECV_CAP;
  var ru=$("recvUpload");if(ru){ru.disabled=full||UP.busy;ru.hidden=false;}
}
function recvDropFiles(dt){
  var items=dt&&dt.items;
  if(items&&items.length){
    for(var i=0;i<items.length;i++){
      var en=items[i].webkitGetAsEntry&&items[i].webkitGetAsEntry();
      if(en&&en.isDirectory){toast("暂不支持文件夹；请选择文件");return;}
    }
  }
  upStart(dt&&dt.files,{recv:true});
}
/* 结束分享的确认已在顶栏菜单内两步（acctAsk("share") → acctRun），这里只执行*/
function closeShare(){
  if(!SHARE_VIEW)return;
  fetch(BASE+"/revoke",{method:"POST",
    headers:{"Content-Type":"application/json"},body:"{}"})
    .then(function(r){return r.json();})
    .then(function(j){
      if(!j||!j.success){toast((j&&j.error)||"失败");return;}
      location.href=BASE;
    }).catch(function(){toast("失败：无法连接服务");});
}
function applyShareMode(){
  if(!SHARE_VIEW)return;
  document.documentElement.classList.add("share-mode");
  if(RECV_VIEW){
    document.documentElement.classList.add("recv-mode");
    var dz=$("dropZone");
    if(dz){var db=dz.querySelector(".dz-box");if(db)db.textContent="松开以上传到接收目录";}
    recvSync();
  }
  syncAcctAction();
  var q=$("q");if(q)q.placeholder=RECV_VIEW?"upload only":"filter shared files…";
  var se=$("shareExp");if(se)se.hidden=false;
  shareExpTick();
  setInterval(shareExpTick,1000);
}
