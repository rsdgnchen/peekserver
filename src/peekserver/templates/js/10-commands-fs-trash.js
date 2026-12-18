/* ---------- M5 文件管理 / 回收站 ----------*/
var CMD=null,WCMD=null;   /* WCMD=Web 命令态（peekserver ...）*/
/* ---------- 命令栏 confirm 模式 ----------
   短确认不再开弹层：`.cmd` 显示 `动作名 问句 … cancel · confirm`。
   状态机保存/恢复原搜索词（沿用 startCmd 语义）；Esc/n 取消，y/Enter 确认；
   默认焦点 cancel（不聚焦输入框，移动端不弹键盘）；指针确认有 220ms 臂延迟。*/
var CONFIRM=null;
function confirmSig(){
  var sel=Object.keys(state.selected||{}).sort().join("\n");
  var dirs=Object.keys(state.selectedDirs||{}).sort().join("\n");
  return [TRASH_VIEW?"trash":"",SHARES_VIEW?"shares":"",EDITED_VIEW?"edited":"",
          HOSTING_VIEW?"hosting":"",state.filters.dir||"",sel,dirs].join("\u0000");
}
function _confirmArm(on){
  var okBtn=$("confirmOk"),noBtn=$("confirmCancel");
  if(okBtn)okBtn.disabled=!!on;
  if(noBtn)noBtn.disabled=!!on;
}
function cancelConfirm(skipCancel){
  if(!CONFIRM)return;
  var st=CONFIRM;CONFIRM=null;
  var q=$("q"),ask=$("cmdAsk"),acts=$("cmdActs"),hint=$("cmdHint"),mode=$("cmdMode");
  if(q){q.hidden=false;q.value=st.savedValue;q.placeholder=st.savedPlaceholder;
        q.inputMode=st.savedInputMode||"";}
  if(ask){ask.hidden=true;ask.classList.remove("danger");ask.textContent="";}
  if(acts)acts.hidden=true;
  if(hint)hint.hidden=false;
  if(mode){mode.hidden=true;mode.textContent="";}
  _confirmArm(false);
  syncSearchClear();
  if(!skipCancel&&st.onCancel){try{st.onCancel();}catch(e){}}
  var tr=st.trigger;
  if(tr&&tr.isConnected&&!tr.hidden&&tr.offsetParent!==null&&tr.focus){
    try{tr.focus();return;}catch(e){}
  }
  /* 触屏不主动聚焦 #q，避免取消确认后弹出软键盘*/
  var touch=window.matchMedia&&window.matchMedia("(hover:none)").matches;
  if(q&&q.focus&&!touch){try{q.focus();}catch(e){}}
}
function startConfirm(opts){
  if(!opts)return;
  sdropClose();
  if(CONFIRM)cancelConfirm();
  endCmd();
  endWebCmd(true);
  var q=$("q"),ask=$("cmdAsk"),acts=$("cmdActs"),hint=$("cmdHint"),mode=$("cmdMode"),
      okBtn=$("confirmOk"),noBtn=$("confirmCancel");
  if(!q||!ask||!acts||!hint||!mode||!okBtn||!noBtn)return;
  var savedValue=q.value,savedPlaceholder=q.placeholder,savedInputMode=q.inputMode||"";
  mode.textContent=opts.mode||"confirm:";mode.hidden=false;
  ask.textContent=opts.text||"";
  ask.title=opts.text||"";                    /* 窄屏截断时悬浮看完整问句*/
  ask.classList.toggle("danger",!!opts.danger);
  okBtn.textContent=opts.ok||"confirm";
  okBtn.className="b"+(opts.danger?" danger":" p");
  noBtn.className="b q";
  ask.hidden=false;acts.hidden=false;q.hidden=true;hint.hidden=true;
  CONFIRM={mode:opts.mode||"",text:opts.text||"",danger:!!opts.danger,ok:opts.ok||"",
    onOk:opts.onOk||null,onCancel:opts.onCancel||null,trigger:opts.trigger||null,
    savedValue:savedValue,savedPlaceholder:savedPlaceholder,savedInputMode:savedInputMode,
    sig:confirmSig(),armed:Date.now()+220,busy:false};
  _confirmArm(false);
  syncSearchClear();
  /* 默认焦点 cancel：Enter（未聚焦 confirm）即取消；移动端不弹键盘*/
  try{noBtn.focus();}catch(e){}
}
function confirmAccept(fromPointer){
  var st=CONFIRM;if(!st||st.busy)return;
  if(fromPointer&&Date.now()<st.armed)return;
  st.busy=true;_confirmArm(true);
  function done(okFlag){
    if(CONFIRM!==st)return;      /* 期间已取消/被新确认替换*/
    st.busy=false;
    if(okFlag===false){_confirmArm(false);return;}
    cancelConfirm(true);         /* 成功不触发 onCancel（如 zip 的收尾动画）*/
  }
  var r=null;
  try{r=st.onOk?st.onOk():true;}catch(e){r=false;}
  if(r&&typeof r.then==="function")r.then(function(v){done(v!==false);},function(){done(false);});
  else done(r!==false);
}
function baseName(p){var a=String(p||"").split("/");return a[a.length-1]||p;}
function fsTarget(){return (TRASH_VIEW||SHARES_VIEW)?null:uploadTarget();}
function selPayload(){return {files:Object.keys(state.selected),dirs:Object.keys(state.selectedDirs)};}
function fsAfter(j,okMsg){
  if(j&&j.trash_count!==undefined){TRASH_COUNT=j.trash_count;TRASH_TOTAL=TRASH_COUNT;}
  if(!j||!j.success){toast((j&&j.error)||"失败");return false;}
  var errs=j.errors||[];
  if(errs.length)toast(okMsg+"；失败 "+errs.length+"："+errs[0].error);
  else toast(okMsg);
  LOADED={};                 /* 目录内容可能变了，下次进入重新拉，避免旧缓存*/
  rescan(true);return true;
}
function clipSelection(mode){
  if(MOV.busy){toast("正在移动…");return;}
  if(TRASH_VIEW||SHARES_VIEW)return;
  var p=selPayload(),n=p.files.length+p.dirs.length;
  if(!n){toast("没有选中项");return;}
  CLIP={mode:mode,files:p.files,dirs:p.dirs};
  toast((mode==="cut"?"cut ":"copied ")+n);
}
/* 移动/复制的轻量操作态。busy 立即置位防重复提交；150ms 后才显示 dock
   不确定条，避免同盘文件 13ms 快路径闪一下。cancel 走 AbortController 断开请求，
   服务端 断连中止会停复制并清理临时文件。*/
function movBegin(label,n){
  if(MOV.busy)return null;
  MOV.busy=true;MOV.visible=false;MOV.label=label;MOV.n=n;
  MOV.job=null;MOV.kind=null;MOV.resumed=false;MOV.total=0;MOV.done=0;
  MOV.ctrl=(typeof AbortController!=="undefined")?new AbortController():null;
  var bar=$("movBox").querySelector(".upbar");
  if(bar)bar.classList.add("indet");
  $("movFill").style.width="";$("movPct").textContent="";
  clearTimeout(MOV.timer);
  MOV.timer=setTimeout(function(){
    if(!MOV.busy)return;
    MOV.visible=true;
    $("movName").textContent=label+" "+n+"…";
    $("movPct").textContent="";
    renderActionBar();
  },150);
  return MOV.ctrl;
}
function movEnd(){
  clearTimeout(MOV.timer);MOV.timer=null;
  if(MOV.poll){clearTimeout(MOV.poll);MOV.poll=null;}
  MOV.busy=false;MOV.visible=false;MOV.ctrl=null;
  $("selBox").hidden=false;
  renderActionBar();
}
/* job 轮询/确定进度/取消。*/
function movStoreClear(){try{localStorage.removeItem("peek-mov-job");}catch(e){}}
function fmtEta(s){
  s=Math.ceil(Number(s)||0);
  if(s<0)return "";
  if(s<60)return "~"+s+"s";
  if(s<3600)return "~"+Math.ceil(s/60)+"m";
  return "~"+Math.floor(s/3600)+"h"+Math.ceil((s%3600)/60)+"m";
}
function movPaint(j){
  var pct=Math.max(0,Math.min(100,parseInt(j&&j.pct,10)||0));
  $("movFill").style.width=pct+"%";
  var txt=pct+"%";
  if(j&&j.eta!==null&&j.eta!==undefined&&j.state!=="done")txt+=" · "+fmtEta(j.eta);
  $("movPct").textContent=txt;
  var name=(MOV.kind==="cut"?"moving ":"copying ")+MOV.n+"…";
  if(j&&j.current)name+=" "+j.current;
  $("movName").textContent=name;
}
function movJobStart(jobId,mode,n,total){
  clearTimeout(MOV.timer);MOV.timer=null;
  if(MOV.poll){clearTimeout(MOV.poll);MOV.poll=null;}
  MOV.job=jobId;MOV.kind=mode;MOV.n=n;MOV.total=total||0;MOV.done=0;
  MOV.busy=true;MOV.visible=true;MOV.ctrl=null;MOV.resumed=false;
  try{localStorage.setItem("peek-mov-job",
      JSON.stringify({id:jobId,mode:mode,n:n}));}catch(e){}
  var bar=$("movBox").querySelector(".upbar");
  if(bar)bar.classList.remove("indet");
  $("movFill").style.width="0%";$("movPct").textContent="0%";
  $("movName").textContent=(mode==="cut"?"moving ":"copying ")+n+"…";
  $("selBox").hidden=true;$("movBox").hidden=false;$("upCancel").hidden=false;
  renderActionBar();
  movPoll();
}
function movJobFinish(j){
  var mode=MOV.kind||"cut";
  movStoreClear();
  MOV.job=null;MOV.kind=null;
  movEnd();
  if(j&&j.state==="canceled"){toast("已取消"+(mode==="cut"?"移动":"复制"));}
  else if(j&&j.state==="error"){toast("失败："+((j.error)||"操作失败"));}
  else {
    var res=(j&&j.result)||{},done=res.done||0,errs=res.errors||[];
    var msg=(mode==="cut"?"moved ":"copied ")+done;
    if(errs.length)toast(msg+"；失败 "+errs.length+"："+errs[0].error);else toast(msg);
    if(res.trash_count!==undefined){TRASH_COUNT=res.trash_count;TRASH_TOTAL=TRASH_COUNT;}
    if(mode==="cut"){CLIP=null;clearSelection();}
  }
  rescan(true);
}
function movPoll(){
  if(!MOV.job)return;
  var jid=MOV.job;
  fetch(BASE+"/fs/job/"+encodeURIComponent(jid),{cache:"no-store"})
    .then(function(r){return r.json();})
    .then(function(j){
      if(jid!==MOV.job)return;
      if(!j||!j.success||!j.job){
        if(MOV.resumed){movStoreClear();MOV.job=null;MOV.kind=null;movEnd();}
        else movJobFinish({state:"error",error:"任务不存在"});
        return;
      }
      movPaint(j.job);
      if(j.job.state==="done"||j.job.state==="error"||j.job.state==="canceled"){
        movJobFinish(j.job);return;
      }
      MOV.poll=setTimeout(movPoll,500);
    }).catch(function(){
      if(jid!==MOV.job)return;
      MOV.poll=setTimeout(movPoll,1000);
    });
}
function movCancelJob(){
  if(!MOV.job)return;
  var jid=MOV.job;
  post("/fs/job/"+encodeURIComponent(jid)+"/cancel",{}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"取消失败");return;}
    if(j.job)movPaint(j.job);
  }).catch(function(){toast("失败：无法连接服务");});
}
function resumeMoveJob(){
  if(!SERVICE)return;
  var raw=null;
  try{raw=localStorage.getItem("peek-mov-job");}catch(e){}
  if(!raw)return;
  var info=null;try{info=JSON.parse(raw);}catch(e){}
  if(!info||!info.id){movStoreClear();return;}
  MOV.job=info.id;MOV.kind=info.mode||"cut";MOV.n=info.n||0;
  MOV.busy=true;MOV.visible=true;MOV.ctrl=null;MOV.resumed=true;
  var bar=$("movBox").querySelector(".upbar");
  if(bar)bar.classList.remove("indet");
  $("movFill").style.width="0%";$("movPct").textContent="0%";
  $("movName").textContent=(MOV.kind==="cut"?"moving ":"copying ")+MOV.n+"…";
  $("selBox").hidden=true;$("movBox").hidden=false;$("upCancel").hidden=false;
  renderActionBar();
  movPoll();
}
/* 系统剪贴板读取（仅 HTTPS + 用户手势；手机 paste 按钮与 Ctrl+Shift+V 走这里）。
   只认图片/PDF；Safari 的 read() 不保证暴露文件管理器里的任意文件，读不到时提示 upload。*/
function _canReadClipboard(){
  return !!(navigator.clipboard&&navigator.clipboard.read&&window.isSecureContext);
}
function _pasteDirWritable(){
  var id=fsTarget();if(!id)return false;
  var d=dirById(id);
  /* 单根顶层没有 DIR 记录（syncRootRec 只在多根时建），回退用当前路径/根名。*/
  var p=d?d.path:(state.filters.dir||(ROOTS.length===1?ROOTS[0]:""));
  return !!p&&writableDir(p);
}
function _clipboardErr(err){
  /* HTTPS 只在非安全上下文提示；其余按浏览器错误分流。*/
  if(!window.isSecureContext)return "读取剪贴板需要 HTTPS；请用 upload";
  var name=(err&&err.name)||"";
  try{if(window.console)console.warn("[paste]",name||err,(err&&err.message)||"");}catch(e){}
  if(name==="NotAllowedError"||name==="SecurityError"){
    return "失败：无法读取剪贴板，请允许 Safari 粘贴或再点一次";
  }
  return "失败：无法读取剪贴板"+(name?("（"+name+"）"):"");
}
function _clipboardEmptyToast(){
  toast("失败：剪贴板为空或已被系统清理，请重新复制后再粘贴");
}
function _clipboardTextFallback(err){
  if(!(navigator.clipboard&&navigator.clipboard.readText)){
    toast(_clipboardErr(err));return;
  }
  navigator.clipboard.readText().then(function(text){
    if(text&&text.trim()){_savePastedText(text);return;}
    _clipboardEmptyToast();
  }).catch(function(err2){toast(_clipboardErr(err2));});
}
function pasteFromClipboard(){
  if(MOV.busy||UP.busy){toast("正在上传/移动，稍后再粘贴");return;}
  if(!fsTarget()){toast("请先进入某个目录");return;}
  if(!_pasteDirWritable()){toast("当前目录不可写");return;}
  var secure=!!window.isSecureContext;
  var canRead=!!(navigator.clipboard&&navigator.clipboard.read&&secure);
  var canText=!!(navigator.clipboard&&navigator.clipboard.readText&&secure);
  if(!canRead&&!canText){
    toast(secure?"当前浏览器不支持读取剪贴板":"读取剪贴板需要 HTTPS；请用 upload");
    return;
  }
  if(canRead){
    navigator.clipboard.read().then(function(items){
      var jobs=[],seq=0,textJob=null;
      (items||[]).forEach(function(it){
        var types=(it&&it.types)||[],pick=null;
        for(var i=0;i<types.length;i++){
          if(/^image\/(png|jpe?g|gif|webp|bmp|svg\+xml)$/i.test(types[i])||
             types[i]==="application/pdf"){pick=types[i];break;}
        }
        if(pick){
          seq++;
          var n=seq;
          jobs.push(it.getType(pick).then(function(blob){
            return new File([blob],_pastedName({type:pick},n),
                            {type:blob.type||pick});
          }));
        }else if(!textJob&&types.indexOf("text/plain")>=0){
          textJob=it.getType("text/plain").then(function(blob){return blob.text();});
        }
      });
      return Promise.all([Promise.all(jobs),textJob]);
    }).then(function(res){
      var files=(res&&res[0])||[],text=(res&&res[1])||"";
      if(files.length){
        if(UP.busy){toast("正在上传，稍后再粘贴");return;}
        upStart(files,{});
        toast("已粘贴 "+files.length+" 个图片/文件");
        return;
      }
      if(text&&text.trim()){_savePastedText(text);return;}
      _clipboardEmptyToast();
    }).catch(function(err){
      /* 富读取被拒（iOS 权限/清空剪贴板）时，文字仍可用 readText 取回。*/
      _clipboardTextFallback(err);
    });
    return;
  }
  navigator.clipboard.readText().then(function(text){
    if(text&&text.trim())_savePastedText(text);
    else _clipboardEmptyToast();
  }).catch(function(err){toast(_clipboardErr(err));});
}
function pasteClip(){
  if(MOV.busy){toast("正在移动…");return;}
  if(!CLIP){pasteFromClipboard();return;}
  var target=fsTarget();
  if(!target){toast("请先进入某个目录");return;}
  var clip=CLIP;
  var ctrl=movBegin(clip.mode==="cut"?"moving":"copying",
                    clip.files.length+clip.dirs.length);
  post(clip.mode==="cut"?"/fs/move":"/fs/copy",
       {files:clip.files,dirs:clip.dirs,to:target},ctrl?ctrl.signal:undefined)
    .then(function(j){
      if(j&&j.async&&j.job){
        movJobStart(j.job,clip.mode,clip.files.length+clip.dirs.length,j.total);
        return;
      }
      movEnd();
      if(fsAfter(j,(clip.mode==="cut"?"moved ":"copied ")+
          (clip.files.length+clip.dirs.length))){
        if(clip.mode==="cut"){CLIP=null;clearSelection();rescan(true);}
      }
    }).catch(function(err){
      movEnd();
      if(err&&err.name==="AbortError"){toast("已取消移动");rescan(true);}
      else toast("失败：无法连接服务");
    });
}
function startPageCmd(pages){
  /* 点 1/2 → 命令栏 `page:` 模式（沿用 startCmd 的 saved/恢复语义），只收 0-9*/
  sdropClose();
  if(CONFIRM)cancelConfirm();                 /**/
  if(WCMD)endWebCmd(true);
  if(CMD)endCmd();
  if(!(pages>1))return;
  CMD={kind:"page",pages:pages,saved:$("q").value,savedPlaceholder:$("q").placeholder,
       savedInputMode:$("q").inputMode||""};
  $("cmdMode").textContent="page:";$("cmdMode").hidden=false;
  $("q").value=String(state.page);$("q").placeholder="1–"+pages;
  $("q").inputMode="numeric";
  var h=$("cmdHint");if(h)h.innerHTML="<b>↵</b> go";
  syncSearchClear();
  $("q").focus();$("q").select();
}
function startCmd(kind,target){
  sdropClose();
  if(CONFIRM)cancelConfirm();                 /* 进入 CMD 即取消确认*/
  if(TRASH_VIEW||SHARES_VIEW||!SERVICE)return;
  if(WCMD)endWebCmd(true);
  if(CMD)endCmd();                           /* 先收掉上一条命令，避免 saved 被覆盖*/
  var label=kind==="mkdir"?"new folder:":(kind==="newfile"?"new file:":"rename:");
  var src=null,initial="";
  if(kind==="rename"){
    if(target&&target.file){                 /* 预览头点名改名，目标就是当前预览文件*/
      var tx=byKey(target.file);if(!tx)return;
      src={file:tx.k};initial=tx.n;
    }else{
      var p=selPayload(),n=p.files.length+p.dirs.length;
      if(n!==1){toast("rename 只能选中一项");return;}
      if(p.files.length){var x=byKey(p.files[0]);if(!x)return;src={file:x.k};initial=x.n;}
      else{var d=dirById(p.dirs[0]);if(!d)return;src={dir:d.id};initial=d.name;}
    }
  }else if(!fsTarget()){toast("请先进入某个目录");return;}
  CMD={kind:kind,src:src,fromPreview:!!(target&&target.file),
       saved:$("q").value,savedPlaceholder:$("q").placeholder,
       savedInputMode:$("q").inputMode||""};
  $("cmdMode").textContent=label;$("cmdMode").hidden=false;
  $("q").value=initial;$("q").placeholder="name";
  syncSearchClear();
  $("q").focus();$("q").select();
}
function endCmd(){
  if(!CMD)return;
  $("cmdMode").hidden=true;$("cmdMode").textContent="";
  $("q").value=CMD.saved;$("q").placeholder=CMD.savedPlaceholder;
  $("q").inputMode=CMD.savedInputMode||"";
  var h=$("cmdHint");if(h)h.innerHTML="<b>↵</b> filter";
  CMD=null;
  syncSearchClear();
}
/* Web 命令态——完整 `peekserver set/unset` 由服务端 /api/command 执行。
   输入以 `/`（主触发）或 peekserver 开头时不再当搜索词；`/` 提交前归一化为
   peekserver ...；Esc 恢复原搜索；提交失败保留文本。*/
function webCmdEligible(v){var s=String(v||"");return s.charAt(0)==="/"||/^peekserver(?:\s|$)/.test(s);}
function webCmdAllowed(){
  return !!(SERVICE&&!USB_VIEW&&!SHARE_VIEW&&!TRASH_VIEW&&!SHARES_VIEW&&!EDITED_VIEW&&!HOSTING_VIEW&&!RECV_VIEW);
}
function _webCmdHint(html){var h=$("cmdHint");if(h)h.innerHTML=html;}
function beginWebCmd(){
  sdropClose();
  if(CONFIRM)cancelConfirm();                 /**/
  if(WCMD||CMD)return;
  WCMD={saved:state.filters.q,busy:false};
  _webCmdHint("<b>↵</b> run");
  syncSearchClear();
}
function endWebCmd(restore){
  if(!WCMD)return;
  sdropClose();
  var saved=WCMD.saved;WCMD=null;
  _webCmdHint("<b>↵</b> filter");
  if(restore)$("q").value=saved||"";
  syncSearchClear();
}
function submitWebCmd(){
  if(!WCMD||WCMD.busy)return;
  if(!webCmdAllowed()){endWebCmd(true);render();return;}
  var raw=String($("q").value||"").trim();
  var cmd=raw.charAt(0)==="/" ? ("peekserver "+raw.slice(1).replace(/^\s+/,"")).trim() : raw;
  if(!/^peekserver\s+/.test(cmd)){
    toast("用法：/set <name> [=] <ext>...、/unset <name> 或 /accent <name>");
    return;
  }
  WCMD.busy=true;_webCmdHint("…");
  post("/api/command",{cmd:cmd}).then(function(j){
    if(!WCMD)return;
    WCMD.busy=false;
    if(!j||!j.success){
      _webCmdHint("<b>↵</b> run");
      toast((j&&j.error)||"命令失败");
      return;
    }
    if(j.accent){
      document.documentElement.dataset.accent=j.accent;
      syncBrandFavicon();
      endWebCmd(true);toast(j.message||("accent: "+j.accent));
      return;
    }
    SETS=j.sets||[];FILTER_SETS_MAX=parseInt(j.max,10)||FILTER_SETS_MAX;
    if(state.filters.set&&!setById(state.filters.set))state.filters.set="";
    var msg=j.message||"已保存";
    endWebCmd(true);toast(msg);render();
  }).catch(function(){
    if(!WCMD)return;
    WCMD.busy=false;_webCmdHint("<b>↵</b> run");
    toast("失败：无法连接服务");
  });
}
function cmdSubmit(){
  if(!CMD)return;
  if(CMD.kind==="page"){
    var n=parseInt($("q").value,10);
    if(!n){toast("输入页码 1–"+CMD.pages);return;}
    n=Math.max(1,Math.min(n,CMD.pages));
    state.page=n;endCmd();
    if(TRASH_VIEW)loadTrash();else render();
    return;
  }
  var name=$("q").value.trim();
  if(!name){toast("名称不能为空");return;}
  var kind=CMD.kind,src=CMD.src,p;
  var fromPreview=!!CMD.fromPreview;           /* 改名成功后保留预览到新 key*/
  if(kind==="rename"){
    p=post("/fs/rename",{file:src.file,dir:src.dir,name:name});
  }else{
    var target=fsTarget();if(!target){toast("请先进入某个目录");return;}
    p=post(kind==="mkdir"?"/fs/mkdir":"/fs/newfile",{dir:target,name:name});
  }
  p.then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    var newPath=j.path||null;
    endCmd();toast(kind==="rename"?"renamed":"created");
    rescan(true,false,fromPreview?newPath:null);
  }).catch(function(){toast("失败：无法连接服务");});
}
function openDelete(){
  if(document.documentElement.classList.contains("pv-full")){toast("先退出全屏再删除");return;}
  if(MOV.busy){toast("正在移动…");return;}
  if(TRASH_VIEW||SHARES_VIEW)return;
  var n=selCount();if(!n){toast("没有选中项");return;}
  if(USB_VIEW){
    startConfirm({mode:"delete:",text:"永久删除 "+n+" 项？不可恢复",danger:true,ok:"delete",
      onOk:deleteSelected,trigger:$("trashBtn")});
    return;
  }
  startConfirm({mode:"trash:",text:"移到回收站 "+n+" 项？",danger:false,ok:"trash",
    onOk:deleteSelected,trigger:$("trashBtn")});
}
function deleteSelected(){
  if(MOV.busy)return Promise.resolve(false);
  return post("/fs/delete",selPayload()).then(function(j){
    if(fsAfter(j,(USB_VIEW?"deleted ":"moved ")+((j&&j.done)||0)+(USB_VIEW?"":" to trash"))){
      clearSelection();rescan(true);return true;
    }
    return false;
  }).catch(function(){toast("失败：无法连接服务");return false;});
}
function openEmpty(){
  startConfirm({mode:"empty:",text:"清空回收站 "+TRASH_COUNT+" 项？不可恢复",danger:true,ok:"empty",
    onOk:emptyTrash,trigger:$("emptyBtn")});
}
function emptyTrash(){
  return post("/trash/empty",{}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return false;}
    var errs=j.errors||[];
    TRASH_COUNT=(j.trash_count!==undefined)?j.trash_count:0;TRASH_TOTAL=TRASH_COUNT;
    loadTrash();
    toast(errs.length?("emptied；失败 "+errs.length):"emptied");
    return true;
  }).catch(function(){toast("失败：无法连接服务");return false;});
}
function restoreSelection(){
  var ids=Object.keys(state.selected);
  if(!ids.length){toast("没有选中项");return;}
  post("/trash/restore",{ids:ids}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    var errs=j.errors||[];
    toast(errs.length?("restored "+j.done+"；失败 "+errs.length+"："+errs[0].error):
                      ("restored "+j.done));
    clearSelection();loadTrash();rescan(true,true);
  }).catch(function(){toast("失败：无法连接服务");});
}
function enterTrash(){
  if(!SERVICE)return;
  endCmd();                                  /* 切视图即取消未提交的命令*/
  TRASH_VIEW=true;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();
  state.filters.q="";state.filters.type="";state.filters.set="";state.page=1;
  $("q").value="";
  syncSearchClear();
  loadTrash();
}
function loadTrash(){
  if(!SERVICE)return;
  var limit=state.pageSize||100;
  var offset=Math.max(0,(state.page-1)*limit);
  var q=state.filters.q||"";
  fetch(BASE+"/trash?offset="+offset+"&limit="+limit+"&q="+encodeURIComponent(q))
    .then(function(r){return r.json();}).then(function(j){
      if(!j||!j.success){toast((j&&j.error)||"读取回收站失败");return;}
      TRASH_ITEMS=j.items||[];
      TRASH_TOTAL=(j.total!==undefined)?j.total:TRASH_ITEMS.length;
      TRASH_COUNT=TRASH_TOTAL;
      TRASH_MATCHED=(j.count!==undefined)?j.count:TRASH_ITEMS.length;
      var pages=Math.max(1,Math.ceil(TRASH_MATCHED/limit));
      if(!TRASH_ITEMS.length&&state.page>1&&TRASH_MATCHED>0){
        state.page=pages;loadTrash();return;      /* 空页回落到最后一页*/
      }
      render();
    }).catch(function(){toast("读取回收站失败");});
}
function renderTrash(){
  /* 服务端分页/搜索；标题显示匹配数/总数。*/
  var total=TRASH_TOTAL||0;
  $("count").innerHTML=state.filters.q
    ? ("<b>"+TRASH_MATCHED+"</b> matches / "+total+" items")
    : ("<b>"+total+"</b> items");
  var p=$("pager");p.innerHTML="";
  var box=el("span","retbox");
  box.appendChild(document.createTextNode("auto-clean "));
  /* 0/30/180/365 四挡点击循环；0 显示 off，去掉手填输入框*/
  var tok=el("button","ret-tok",retentionLabel(TRASH_RETENTION));
  tok.type="button";tok.id="retTok";
  tok.title="点击切换：off → 30 days → 180 days → 365 days";
  tok.setAttribute("aria-label",
    "自动清理保留期 "+retentionLabel(TRASH_RETENTION)+"，点击切换");
  box.appendChild(tok);
  /* 显示来源 ui/config/default；仅 ui（=settings 覆盖）时给 reset*/
  box.appendChild(el("span","sep","·"));
  var src=el("span","ret-src",TRASH_RETENTION_SRC);
  src.title="保留期来源："+TRASH_RETENTION_SRC;
  src.setAttribute("aria-label","保留期来源 "+TRASH_RETENTION_SRC);
  box.appendChild(src);
  if(TRASH_RETENTION_SRC==="ui"){
    var rb=el("button","ret-reset","reset");rb.type="button";rb.id="retReset";
    rb.title="删除 UI 覆盖，回到 config 的保留期";
    box.appendChild(rb);
  }
  p.appendChild(box);
  var pages=Math.max(1,Math.ceil(TRASH_MATCHED/state.pageSize));
  if(pages>1){
    /* trash 只保留 p/P 与 < >，不新增页码列表；文本化与文件视图同口径。*/
    var prev=el("button","pg prev","<");prev.type="button";prev.title="上一页";prev.setAttribute("aria-label","上一页");
    prev.disabled=state.page<=1;prev.setAttribute("data-go",String(state.page-1));
    var cur=el("button","pages",state.page+"/"+pages);cur.type="button";
    cur.setAttribute("data-jump",String(pages));cur.title="跳转到页码";cur.setAttribute("aria-label","跳转到页码");
    var next=el("button","pg next",">");next.type="button";next.title="下一页";next.setAttribute("aria-label","下一页");
    next.disabled=state.page>=pages;next.setAttribute("data-go",String(state.page+1));
    p.appendChild(prev);p.appendChild(cur);p.appendChild(next);
  }
  var box=el("span","pgsize");box.appendChild(sizeBtn());p.appendChild(box);
  var c=$("content");c.innerHTML="";
  if(!TRASH_ITEMS.length){
    c.appendChild(el("div","empty",state.filters.q?"no matching items in trash":"trash is empty"));
    return;}
  var tb=el("table","filelist trashlist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";tr.appendChild(h0);
  tr.appendChild(el("th",null,"name"));
  tr.appendChild(el("th","c-text","original path"));
  tr.appendChild(el("th","c-time","deleted"));
  tr.appendChild(el("th","c-size","size"));
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  TRASH_ITEMS.forEach(function(it){
    var row=document.createElement("tr");row.setAttribute("data-trash-key",it.id);
    if(state.selected[it.id])row.className="sel";
    var td0=document.createElement("td");
    var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
    cb.checked=!!state.selected[it.id];cb.setAttribute("data-trash-pick",it.id);
    cb.setAttribute("aria-label","选中 "+it.name);td0.appendChild(cb);row.appendChild(td0);
    var nm=el("td","name");nm.appendChild(el("bdi",null,it.name));row.appendChild(nm);
    var rel=el("td","c-text");rel.appendChild(el("bdi",null,(it.root_name||"")+"/"+it.rel));row.appendChild(rel);
    row.appendChild(el("td","dim c-time",fmtTime(it.ts)));
    row.appendChild(el("td","dim c-size",it.dir?"dir":fmt(it.size)));
    body.appendChild(row);
  });
  tb.appendChild(body);c.appendChild(tb);
}
