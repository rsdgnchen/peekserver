/* ---------- 公开文件托管（发布 + 复制 URL；管理视图 v1 延后） ----------*/
function _copyText(text,done,fail){
  function fallback(){
    var ta=document.createElement("textarea");ta.value=text;
    ta.style.position="fixed";ta.style.left="-9999px";ta.setAttribute("readonly","");
    document.body.appendChild(ta);ta.select();
    var ok=false;try{ok=document.execCommand("copy");}catch(e){}
    document.body.removeChild(ta);
    if(ok)done();else fail();
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done,fallback);
  }else{fallback();}
}
var HOSTING_PICK=[],HOSTING_TRAFFIC=0,HOSTING_BUSY=false;
/* 命令行里的 --traffic 参数用 off/8/16，避免出现 `--traffic 8 G` 这种不可执行串*/
function hostingTrafficArg(v){return v===0?"off":String(v);}
function openHostingPublish(picks,trigger){
  if(!picks||!picks.length){toast("没有选中项");return;}
  HOSTING_PICK=picks.slice();HOSTING_TRAFFIC=HOSTING_CAP;HOSTING_BUSY=false;
  renderHostingPublish();
  $("hostingCreate").disabled=false;
  openModal("hostingOv",trigger||$("hostingBtn"));
}
function renderHostingPublish(){
  var n=HOSTING_PICK.length;
  $("hostingSelN").textContent=String(n);
  $("hostingFoot").textContent="selected "+n+(n===1?" item":" items");
  $("hostingTrafficText").textContent=hostingTrafficArg(HOSTING_TRAFFIC);
  var cp=$("hostingCmdPaths");
  if(cp)cp.textContent=HOSTING_PICK.map(function(it){return shellArg(disp(it.path||""));}).join(" ");
  $("hostingSel").innerHTML="";
  HOSTING_PICK.forEach(function(it){
    var row=el("div","smrow");
    row.appendChild(el("span","ic",it.kind==="dir"?"D":"F"));
    row.appendChild(el("span","nm",it.name));
    row.appendChild(el("span","mt",it.kind==="dir"?"folder":hostFormat(it)));
    row.appendChild(el("span","mt",it.kind==="dir"?"—":fmt(it.size||0)));
    $("hostingSel").appendChild(row);
  });
}
function cycleHostingTraffic(){
  HOSTING_TRAFFIC=HOSTING_TRAFFIC===0?8:(HOSTING_TRAFFIC===8?16:0);
  $("hostingTrafficText").textContent=hostingTrafficArg(HOSTING_TRAFFIC);
}
function submitHostingPublish(){
  if(HOSTING_BUSY||!HOSTING_PICK.length)return;
  var files=[],dirs=[];
  HOSTING_PICK.forEach(function(it){
    if(it.kind==="dir")dirs.push(it.id);else files.push(it.key);
  });
  HOSTING_BUSY=true;$("hostingCreate").disabled=true;
  hostingPublish({files:files,dirs:dirs},HOSTING_TRAFFIC);
}
function hostingPublish(payload,traffic){
  if(traffic!==undefined)payload.traffic=traffic;
  post("/hosting/publish",payload).then(function(j){
    HOSTING_BUSY=false;
    if($("hostingCreate"))$("hostingCreate").disabled=false;
    if(!j||!j.success){toast("失败："+(j&&j.error||"发布失败"));return;}
    var items=j.items||[];
    var urls=items.map(function(it){return it.url;});
    if(!urls.length){toast("失败：没有可发布的项");return;}
    if(typeof traffic==="number")HOSTING_CAP=traffic;
    if(typeof j.count==="number"){HOSTING_COUNT=j.count;renderSidebar();}
    if($("hostingOv").classList.contains("open"))closeModal("hostingOv");
    var reused=items.filter(function(it){return it.reused;}).length;
    var msg=(reused===items.length?"已复制 ":"已发布 ")+items.length+" 条公开链接";
    if(j.local)msg+=" · 仅本机可用";
    _copyText(urls.join("\n"),function(){toast(msg+"，链接已复制");},
              function(){toast(msg+"；复制失败，请手动复制");});
  }).catch(function(){
    HOSTING_BUSY=false;
    if($("hostingCreate"))$("hostingCreate").disabled=false;
    toast("失败：无法连接服务");
  });
}
function hostingFromSelection(){
  var picks=[];
  Object.keys(state.selected).forEach(function(k){
    var x=byKey(k);if(x)picks.push({kind:"file",key:k,name:x.n,size:x.s||0,path:x.p||""});
  });
  Object.keys(state.selectedDirs).forEach(function(id){
    var d=dirById(id);if(d)picks.push({kind:"dir",id:id,name:d.name,size:0,path:d.path||""});
  });
  openHostingPublish(picks,$("hostingBtn"));
}
function hostingFromPreview(){
  var x=_lbX();
  if(!x||!x.k){toast("当前没有可发布的文件");return;}
  openHostingPublish([{kind:"file",key:x.k,name:x.n,size:x.s||0,path:x.p||""}],$("lbHosting"));
}
function _topWriteGuard(top){
  var titles={newFolderBtn:"新建文件夹",newFileBtn:"新建空文件",uploadBtn:"上传文件到当前目录"};
  Object.keys(titles).forEach(function(id){var b=$(id);if(!b)return;
    b.disabled=!!top;b.title=top?"select a root in DIR":titles[id];});
}
function renderActionBar(){
  /* 选择/视图/目录变化即让确认失效；5s 轮询的同签名 render 不取消。*/
  if(CONFIRM&&CONFIRM.sig!==confirmSig())cancelConfirm();
  var nf=nKeys(state.selected),nd=nKeys(state.selectedDirs),n=nf+nd;
  var topMulti=!!(SERVICE&&!state.filters.dir&&ROOTS.length>1);
  $("selN").textContent="["+n+"]";
  ["newFolderBtn","newFileBtn","uploadBtn","copyBtn","cutBtn","pasteBtn",
   "renameBtn","zipDl","trashBtn","clearSel","restoreBtn","emptyBtn",
   "pathsBtn","upCancel","shareBtn","shareCopyBtn","shareCurlBtn","shareCopyCurl","shareRegenBtn","shareRevokeBtn",
   "shareCleanBtn","editDeleteBtn","recvUpload","hostingBtn",
   "hostCopyBtn","hostRotateBtn","hostResetBtn","hostUnpublishBtn"].forEach(function(id){var b=$(id);if(b)b.hidden=true;});
  $("pvActs").hidden=true;$("pvInfo").hidden=true;
  if(PV_VIEW){
    $("pvActs").hidden=false;$("pvInfo").hidden=false;
    var pvx=_lbX();
    _pvInfo(LBED.on?(LBED.dirty?"modified":"editing"):("preview · "+(pvx?fmt(pvx.s):"")),
            !!(LBED.on&&LBED.dirty));
    $("lbClose").disabled=!!LBED.saving;
  }
  if(RECV_VIEW){
    $("shareExp").hidden=false;
    $("clearSel").hidden=false;$("clearSel").disabled=true;
    $("pickAll").disabled=true;
    var vt=$("viewToggle");if(vt)vt.disabled=true;
    if(UP.busy){
      $("selBox").hidden=true;
      $("upBox").hidden=false;$("upCancel").hidden=false;
      $("recvUpload").hidden=true;
      return;
    }
    $("upBox").hidden=true;$("upCancel").hidden=true;
    $("selBox").hidden=false;$("selN").textContent="[0]";
    $("recvUpload").hidden=false;$("recvUpload").disabled=RECV_BYTES>=RECV_CAP;
    return;
  }
  $("q").disabled=SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW;   /**/
  if(SHARE_VIEW){
    if(HOST_VIEW){
      document.documentElement.classList.add("host-view");
      $("ttl").hidden=true;syncAcctAction();
      $("shareExp").hidden=true;$("shareCurlBtn").hidden=true;
      $("zipDl").hidden=true;
      $("selBox").hidden=true;$("clearSel").hidden=true;
      return;
    }
    $("zipDl").hidden=!nf;$("zipDl").disabled=!nf;
    $("zipDl").title="download selected files";
    $("shareCurlBtn").hidden=false;
    $("clearSel").hidden=false;$("clearSel").disabled=!n;
    return;
  }
  if(EDITED_VIEW){
    var editedSel=selectedEdited().length;
    $("clearSel").hidden=false;$("clearSel").disabled=!editedSel;
    $("editDeleteBtn").hidden=!editedSel;$("editDeleteBtn").disabled=!editedSel;
    return;
  }
  if(MOV.busy){
    if(MOV.visible){
      $("selBox").hidden=true;
      $("movBox").hidden=false;
      $("upCancel").hidden=false;
    }
    return;
  }
  $("movBox").hidden=true;
  if(ZIP.busy){$("zipBox").hidden=false;return;}
  $("zipBox").hidden=true;
  if(SHARES_VIEW){
    var sel=selectedShares();
    var anyActive=sel.some(function(it){return it.active;});
    var allActive=sel.length>0&&sel.every(function(it){return it.active;});
    var allClosed=sel.length>0&&sel.every(function(it){return !it.active;});
    $("shareCopyBtn").hidden=false;$("shareRevokeBtn").hidden=false;
    $("shareCleanBtn").hidden=false;$("clearSel").hidden=false;
    $("shareCopyBtn").disabled=!anyActive;
    $("shareRegenBtn").hidden=!(sel.length===1&&sel[0].active);
    $("shareRevokeBtn").disabled=!allActive;
    $("shareCleanBtn").disabled=!allClosed;
    $("clearSel").disabled=!sel.length;
    return;
  }
  if(TRASH_VIEW){
    $("restoreBtn").hidden=false;$("emptyBtn").hidden=false;
    $("restoreBtn").disabled=!n;$("emptyBtn").disabled=!TRASH_COUNT;
    return;
  }
  if(HOSTING_VIEW){
    var hsel=selectedHosting();
    $("hostCopyBtn").hidden=false;$("hostCopyBtn").disabled=!hsel.length;
    $("hostRotateBtn").hidden=false;$("hostRotateBtn").disabled=hsel.length!==1;
    $("hostResetBtn").hidden=false;$("hostResetBtn").disabled=!hsel.length;
    $("hostUnpublishBtn").hidden=false;$("hostUnpublishBtn").disabled=!hsel.length;
    $("clearSel").hidden=false;$("clearSel").disabled=!hsel.length;
    return;
  }
  $("pathsBtn").hidden=USB_VIEW||!n;$("pathsBtn").disabled=USB_VIEW||!n;
  if(!SERVICE){
    if(!UP.busy&&!ZIP.busy)$("selBox").hidden=false;      /* 预览不替换列表，底栏继续显示选中操作*/
    $("zipDl").hidden=!nf;$("zipDl").disabled=!nf;
    $("serveUpBtn").hidden=!SERVE_UPLOAD;
    $("clearSel").hidden=false;$("clearSel").disabled=!n;
    $("upCancel").hidden=!UP.busy;
    return;
  }
  if(UP.busy){$("upCancel").hidden=false;return;}
  $("selBox").hidden=false;      /* 预览不替换列表，底栏继续显示选中操作*/
  $("clearSel").hidden=false;$("clearSel").disabled=!n;
  var sysPaste=!!(SERVICE&&!SHARE_VIEW&&!RECV_VIEW&&!HOST_VIEW&&!TRASH_VIEW&&
                  !SHARES_VIEW&&!EDITED_VIEW&&!HOSTING_VIEW&&!PLUGIN_VIEW&&
                  _pasteDirWritable()&&(TOUCH_UI||_canReadClipboard()));
  if(CLIP||sysPaste){
    $("pasteBtn").hidden=false;
    $("pasteBtn").disabled=topMulti||!fsTarget()||UP.busy;
    $("pasteBtn").title=topMulti?"select a root in DIR":
      (CLIP?"粘贴内部剪贴板到当前目录":"粘贴系统剪贴板中的图片/文件");
  }
  if(n===0){
    $("newFolderBtn").hidden=false;$("newFileBtn").hidden=false;$("uploadBtn").hidden=false;
    _topWriteGuard(topMulti);
    if(!USB_VIEW&&linkContext()){$("shareBtn").hidden=false;$("shareBtn").title="接收文件到此目录";}
    return;
  }
  $("copyBtn").hidden=false;$("cutBtn").hidden=false;$("trashBtn").hidden=false;
  $("hostingBtn").hidden=USB_VIEW;$("hostingBtn").title=n===1?"发布为公开链接":"发布选中的 "+n+" 项为公开链接";
  var lc=linkContext();
  if(!USB_VIEW&&lc){
    $("shareBtn").hidden=false;
    $("shareBtn").title=lc.mode==="receive"?"接收文件到此目录":"创建发送链接";
  }
  if(n===1)$("renameBtn").hidden=false;
  if(nf>=2||nd>0)$("zipDl").hidden=false;
}
/* 在可见文本按钮之间插入独立中点（仿预览头 `type · size · time`）。
   点不写进按钮标签：不污染读屏、不继承 pvtog 虚线；显隐变化由 MutationObserver 同步。
   判据覆盖链接（手机详情抽屉的 download 是 <a class="xb">），可见性同时看 `hidden`
   与 `style.display`；纯图标控件（如预览头的 #lbRaw）不参与，避免点落在图标两侧。*/
function syncButtonSeps(root){
  if(!root)return;
  Array.prototype.slice.call(root.querySelectorAll(".sep")).forEach(function(s){s.remove();});
  var btns=Array.prototype.filter.call(root.children,function(n){
    return (n.tagName==="BUTTON"||n.tagName==="A")&&!n.hidden&&n.style.display!=="none"
      &&(n.textContent||"").trim()!=="";
  });
  for(var i=1;i<btns.length;i++){
    var sep=document.createElement("span");sep.className="sep";
    sep.textContent="·";sep.setAttribute("aria-hidden","true");
    root.insertBefore(sep,btns[i]);
  }
}
function watchButtonSeps(root){
  if(!root)return;
  syncButtonSeps(root);
  if(typeof MutationObserver==="undefined")return;
  new MutationObserver(function(){syncButtonSeps(root);}).observe(root,{
    subtree:true,attributes:true,attributeFilter:["hidden","style"]
  });
}
