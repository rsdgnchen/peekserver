/* ---------- 与服务端交互 ----------*/
function post(path,payload,signal){
  var h={"Content-Type":"application/json","X-State-Epoch":EPOCH};
  if(CSRF)h["X-CSRF-Token"]=CSRF;
  return fetch(BASE+path,{method:"POST",headers:h,
    body:JSON.stringify(payload||{}),signal:signal})
    .then(function(r){return r.json();});
}
/* ---------- M4 上传：多文件顺序、progress/speed、失败即停 ----------*/
function dirIdByPath(p){for(var i=0;i<DIRS.length;i++){if(DIRS[i].path===p)return DIRS[i].id;}return ROOT_IDS[p]||null;}
function uploadTarget(){
  if(state.filters.dir)return dirIdByPath(state.filters.dir);
  if(ROOTS.length===1)return ROOT_IDS[ROOTS[0]]||null;
  return null;
}
function upPaint(){
  if(!UP.busy)return;
  var now=Date.now(),done=UP.loaded,total=UP.total||0;
  if(now>UP.lastT&&done>=UP.lastB){
    var inst=(done-UP.lastB)*1000/Math.max(1,now-UP.lastT);
    UP.speed=UP.speed?UP.speed*0.7+inst*0.3:inst;
    UP.lastT=now;UP.lastB=done;
  }
  var pct=total?Math.min(100,Math.floor(done*100/total)):0;
  $("upFill").style.width=pct+"%";
  $("upPct").textContent=pct+"%";
  $("upSpd").textContent=UP.speed>0?fmt(UP.speed)+"B/s":"";
  var it=UP.queue[UP.idx];$("upName").textContent=it?(it.rel||it.file.name):"";
  $("upCnt").textContent=(UP.idx+1)+"/"+UP.queue.length;
}
function upShow(){
  $("selBox").hidden=true;$("upBox").hidden=false;$("upBox").classList.remove("err");
  $("upCancel").hidden=false;upPaint();
  clearInterval(UP.timer);UP.timer=setInterval(upPaint,200);renderActionBar();
}
function upReset(){
  clearInterval(UP.timer);UP.timer=null;UP.recv=false;UP.folder=false;UP.batch=false;UP.note="";
  $("selBox").hidden=false;$("upBox").hidden=true;$("upCancel").hidden=true;
  $("upFill").style.width="0%";$("upPct").textContent="0%";$("upSpd").textContent="";
  $("upName").textContent="";$("upCnt").textContent="";
}
function upFail(msg){
  UP.busy=false;UP.xhr=null;UP.folder=false;UP.batch=false;UP.note="";clearInterval(UP.timer);UP.timer=null;
  $("upBox").classList.add("err");$("upName").textContent=msg;
  $("upPct").textContent="";$("upSpd").textContent="";$("upCnt").textContent="";
  $("upCancel").hidden=true;toast(msg);renderActionBar();
  setTimeout(function(){if(!UP.busy)upReset();},5000);
}
function addFile(e){
  if(!e||!e.k)return;
  if(fileIdx(e.k)<0)F.push(e);
  state.qv++;render();
}
function currentDirPath(){
  if(state.filters.dir)return state.filters.dir;
  return ROOTS.length===1?ROOTS[0]:null;
}
function _nameExists(name){
  var dir=currentDirPath();if(!dir)return false;
  for(var i=0;i<F.length;i++){if(F[i].dir===dir&&F[i].n===name)return true;}
  return false;
}
function _renameHint(name){
  var i=name.lastIndexOf(".");
  var stem=(i>0)?name.slice(0,i):name, ext=(i>0)?name.slice(i):"";
  return "自动改名（如 "+stem+" (1)"+ext+"）后上传";
}
function _askConflict(name){
  if(!UP.busy)return;
  UP.waiting=true;
  $("conflictName").textContent=name;
  $("conflictAll").checked=false;
  $("conflictAll").parentNode.hidden=false;
  var box=$("conflictOv");
  var hints={
    "skip":"跳过这个文件，不上传",
    "rename":_renameHint(name),
    "overwrite":"覆盖旧文件；旧文件移到回收站，可在 trash 恢复"
  };
  Object.keys(hints).forEach(function(k){
    var b=box.querySelector('[data-conflict="'+k+'"]');
    if(b){b.title=hints[k];b.setAttribute("aria-label",hints[k]);}
  });
  openModal("conflictOv",$("upCancel"));
  var rb=box.querySelector('[data-conflict="rename"]');
  if(rb)rb.focus();
}
function _askBatchConflict(conflicts){
  if(!UP.busy)return;
  UP.waiting=true;
  $("conflictName").textContent=conflicts.length+" 项";
  $("conflictAll").checked=true;
  $("conflictAll").parentNode.hidden=true;
  var box=$("conflictOv");
  var hints={
    "skip":"跳过这些已存在的文件",
    "rename":"冲突文件自动改名后上传",
    "overwrite":"覆盖冲突文件；旧文件移到回收站"
  };
  Object.keys(hints).forEach(function(k){
    var b=box.querySelector('[data-conflict="'+k+'"]');
    if(b){b.title=hints[k];b.setAttribute("aria-label",hints[k]);}
  });
  openModal("conflictOv",$("upCancel"));
  var rb=box.querySelector('[data-conflict="rename"]');
  if(rb)rb.focus();
}
function _chooseConflict(strategy){
  var all=$("conflictAll").checked;
  closeModal("conflictOv");
  UP.waiting=false;
  if(BATCH){
    var b=BATCH;BATCH=null;
    _startFolderUpload(b.files,b.dirs,strategy,b.skipped||0);
    return;
  }
  if(all)UP.strategy=strategy;else UP.oneStrategy=strategy;
  upNext();
}
function _cancelConflict(){
  closeModal("conflictOv");
  BATCH=null;
  if(!UP.busy)return;
  if(UP.xhr)UP.xhr.abort();
  UP.busy=false;UP.waiting=false;UP.xhr=null;UP.folder=false;UP.batch=false;
  upReset();renderActionBar();toast("已取消上传");
}
function upStart(files,opts){
  opts=opts||{};
  if(UP.busy)return;
  var recv=!!opts.recv;
  if(!SERVICE&&!recv)return;
  var target=recv?null:uploadTarget();
  if(!recv&&!target){toast(ROOTS.length>1?"请先进入某个根目录再上传":"无法确定上传目录");return;}
  var list=Array.prototype.slice.call(files||[]).map(function(x){
    return (x&&x.file)?x:{file:x,rel:""};
  });
  if(!list.length)return;
  UP.busy=true;UP.recv=recv;UP.queue=list;UP.idx=0;UP.dir=target||"";UP.loaded=0;UP.total=0;UP.speed=0;
  UP.lastT=Date.now();UP.lastB=0;UP.strategy=null;UP.oneStrategy=null;
  UP.waiting=false;UP.ok=0;UP.skip=0;UP.folder=false;UP.batch=false;
  UP.note=(opts&&opts.note)||"";upShow();upNext();
}
/* 系统剪贴板文件/图片统一上传（run + USB；原  仅 USB）。
   内部 copy/cut 的 CLIP 不在这里处理，见 pasteClip()。*/
function _pastedName(file, n){
  var mime=String((file&&file.type)||"").toLowerCase();
  var m=/^image\/(png|jpe?g|gif|webp|bmp|svg\+xml)$/.exec(mime);
  var ext=m?m[1].replace("jpeg","jpg").replace("svg+xml","svg"):"bin";
  if(mime==="application/pdf")ext="pdf";
  var d=new Date(),p=function(v){return String(v).padStart(2,"0");};
  return "pasted-"+d.getFullYear()+p(d.getMonth()+1)+p(d.getDate())+"-"+
    p(d.getHours())+p(d.getMinutes())+p(d.getSeconds())+"-"+n+"."+ext;
}
function _clipboardFiles(dt){
  var out=[],items=(dt&&dt.items)||[];
  for(var i=0;i<items.length;i++){
    if(items[i].kind!=="file")continue;
    var f=items[i].getAsFile();if(f)out.push(f);
  }
  if(!out.length&&dt&&dt.files)out=Array.prototype.slice.call(dt.files);
  return out;
}
/* 纯文本剪贴板自动落成 Markdown 文件；复用 /upload 的冲突/只读/容量校验。*/
function _pastedMdName(){
  var d=new Date(),p=function(v){return String(v).padStart(2,"0");};
  return "pasted-"+d.getFullYear()+p(d.getMonth()+1)+p(d.getDate())+"-"+
    p(d.getHours())+p(d.getMinutes())+p(d.getSeconds())+".md";
}
function _savePastedText(text){
  if(MOV.busy||UP.busy){toast("正在上传/移动，稍后再粘贴");return;}
  if(!fsTarget()){toast("请先进入某个目录");return;}
  if(!_pasteDirWritable()){toast("当前目录不可写");return;}
  text=String(text||"");
  if(!text.trim()){toast("剪贴板没有文本");return;}
  var name=_pastedMdName();
  var blob=new Blob([text],{type:"text/markdown;charset=utf-8"});
  if(blob.size>2*1024*1024){toast("文本超过 2 MiB，未保存");return;}
  upStart([new File([blob],name,{type:"text/markdown;charset=utf-8"})],
          {note:"saved "+name});
}
document.addEventListener("paste",function(e){
  if(!(SERVICE&&!SHARE_VIEW&&!RECV_VIEW&&!HOST_VIEW&&!TRASH_VIEW&&!SHARES_VIEW&&
       !EDITED_VIEW&&!HOSTING_VIEW&&!PLUGIN_VIEW))return;
  var t=e.target;
  if(t&&(/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)||t.isContentEditable))return;
  /* 弹层/详情抽屉/确认态/命令栏/灯箱（含编辑态）中不拦截系统粘贴，避免误落盘
     pasted-*.md；的输入框放行与文件/图片优先语义不变。*/
  if(CONFIRM||ACCT_CONFIRM||ACCT_OPEN||WCMD||CMD||PV_VIEW||LBED.on||
     document.querySelector(".modal.open")||document.querySelector(".xsheet.open"))return;
  var files=_clipboardFiles(e.clipboardData);
  if(!files.length){
    var text=(e.clipboardData&&e.clipboardData.getData)?
      e.clipboardData.getData("text/plain"):"";
    if(text&&text.trim()){
      e.preventDefault();
      _savePastedText(text);
    }
    return;
  }
  if(!fsTarget())return;
  e.preventDefault();
  if(UP.busy){toast("正在上传，稍后再粘贴");return;}
  files=files.map(function(f,i){
    return f.name?f:new File([f],_pastedName(f,i+1),{type:f.type||"application/octet-stream"});
  });
  upStart(files,{});
  toast("已粘贴 "+files.length+" 个文件");
});
function noteRev(j){
  /* 上传响应带服务端当前 rev；只前进不后退。*/
  if(!j||j.rev===undefined||j.rev===null)return;
  var rv=Number(j.rev);
  if(isNaN(rv))return;
  if(SERVICE_REV===null||rv>SERVICE_REV)SERVICE_REV=rv;
}
function upNext(){
  if(UP.idx>=UP.queue.length){
    var folder=UP.folder,okN=UP.ok,skipN=UP.skip,note=UP.note;
    UP.busy=false;UP.xhr=null;upReset();renderActionBar();
    var msg=(note&&okN)?note:("已上传 "+okN+" 个文件"+(skipN?"，跳过 "+skipN+" 个":""));
    toast(msg);
    if(folder)rescan(true,true);       /* 嵌套文件不在当前层，整目录重拉*/
    return;
  }
  var item=UP.queue[UP.idx],f=item.file,rel=item.rel||"";
  var label=rel||f.name;
  var strat=UP.recv?null:(UP.oneStrategy||UP.strategy);
  /* 普通上传按当前目录预检；文件夹批量已由 /upload/plan 预检，不再逐文件弹层。*/
  if(!UP.recv&&!UP.batch){
    if(!strat&&_nameExists(f.name)){_askConflict(f.name);return;}
    if(strat==="skip"){
      UP.oneStrategy=null;UP.idx++;UP.skip++;toast("已跳过 "+label);upNext();return;
    }
  }
  UP.loaded=0;UP.total=f.size||0;UP.speed=0;UP.lastT=Date.now();UP.lastB=0;upPaint();
  var xhr=new XMLHttpRequest();UP.xhr=xhr;
  var url=UP.recv?BASE+"/u":(BASE+"/upload?dir="+encodeURIComponent(UP.dir)
    +(rel?"&path="+encodeURIComponent(rel):"")
    +(strat?"&on_conflict="+encodeURIComponent(strat):""));
  xhr.open("POST",url);
  if(CSRF)xhr.setRequestHeader("X-CSRF-Token",CSRF);
  xhr.setRequestHeader("X-State-Epoch",EPOCH);
  xhr.upload.onprogress=function(e){if(e.lengthComputable){UP.loaded=e.loaded;UP.total=e.total;}};
  xhr.onload=function(){
    if(UP.xhr!==xhr)return;
    var j=null;try{j=JSON.parse(xhr.responseText||"{}");}catch(e){j=null;}
    if(xhr.status>=200&&xhr.status<300&&j&&j.success){
      noteRev(j);
      if(UP.recv){
        var t=recvType(j.name);
        F.push({k:"r"+(++RECV_SEQ),n:j.name,s:j.size,t:t,mt:Date.now()/1000,dl:1});
        state.qv++;
        RECV_BYTES=parseInt(j.recv_bytes||RECV_BYTES,10)||0;
        RECV_CAP=parseInt(j.recv_cap||RECV_CAP,10)||RECV_CAP;
        RECV_FILES=parseInt(j.recv_files||RECV_FILES,10)||0;
        recvSync();render();UP.ok++;UP.idx++;upNext();return;
      }
      UP.oneStrategy=null;
      if(j.skipped){UP.skip++;UP.idx++;toast("已跳过 "+label);upNext();return;}
      if(!rel||rel.indexOf("/")<0)addFile(j.entry);
      UP.ok++;
      if(j.renamed)toast("已重命名为 "+j.name);
      UP.idx++;upNext();
    }else if(!UP.recv&&xhr.status===409&&j&&j.code==="exists"){
      UP.xhr=null;
      if(UP.batch)upFail("同名冲突："+label+"（预检后被占用）");
      else _askConflict(f.name);
    }else{
      upFail((j&&j.error)||("上传失败（HTTP "+xhr.status+"）"));
    }
  };
  xhr.onerror=function(){if(UP.xhr===xhr)upFail("网络错误：无法连接服务");};
  xhr.onabort=function(){if(UP.xhr===xhr)upFail("已取消上传");};
  var fd=new FormData();fd.append("file",f,f.name);
  xhr.send(fd);
}
function upCancel(){
  if(MOV.job){movCancelJob();return;}
  if(MOV.busy){if(MOV.ctrl)MOV.ctrl.abort();return;}
  if(UP.waiting){_cancelConflict();return;}
  if(UP.xhr)UP.xhr.abort();else if(UP.busy)upFail("已取消上传");
}

/* 拖拽上传——整页接管拖放，复用 upStart 的多文件队列/进度/取消语义。
   文件夹上传仍不做；回收站/预览模式/灯箱打开时不接收。*/
var _dragDepth=0;
function _hasFiles(e){
  try{var t=e.dataTransfer&&e.dataTransfer.types;
    return !!(t&&Array.prototype.indexOf.call(t,"Files")>=0);}catch(err){return false;}
}
function _dropOK(){if(RECV_VIEW||SERVE_UPLOAD)return true;
  return !!(SERVICE&&!TRASH_VIEW&&!SHARES_VIEW&&!PV_VIEW
  &&!HOSTING_VIEW&&!EDITED_VIEW&&!PLUGIN_VIEW
  &&!(ROOTS.length>1&&!state.filters.dir));}
function _serveDrop(dt,cb){
  var items=dt&&dt.items;
  if(!items||!items.length){
    var fs=dt&&dt.files?Array.prototype.slice.call(dt.files):[];
    cb(fs.map(function(f){return {file:f,rel:""};}));return;
  }
  var out=[],dirs=[],pending=0,started=false;
  function finish(){if(started&&pending===0)cb(out,dirs);}
  function walk(entry,base){
    pending++;
    if(!entry){pending--;finish();return;}
    if(entry.isFile){
      entry.file(function(f){out.push({file:f,rel:base+f.name});pending--;finish();},
                 function(){pending--;finish();});
    }else if(entry.isDirectory){
      var rel=base+entry.name;
      dirs.push(rel);                       /* 空目录也保留*/
      var reader=entry.createReader();
      var read=function(){
        reader.readEntries(function(entries){
          if(!entries.length){pending--;finish();return;}
          for(var i=0;i<entries.length;i++)walk(entries[i],rel+"/");
          read();
        },function(){pending--;finish();});
      };
      read();
    }else{pending--;finish();}
  }
  for(var i=0;i<items.length;i++){
    var it=items[i];if(!it||it.kind!=="file")continue;
    var en=it.webkitGetAsEntry?it.webkitGetAsEntry():null;
    if(en)walk(en,"");
    else{var f=it.getAsFile?it.getAsFile():null;if(f)out.push({file:f,rel:""});}
  }
  started=true;finish();
}
function _relHidden(rel){
  var a=String(rel||"").split("/");
  for(var i=0;i<a.length;i++)if(a[i].charAt(0)===".")return true;
  return false;
}
/* 文件夹拖放——先 /upload/plan 整批预检，再建目录、逐文件上传。*/
function folderStart(items,dirs){
  var target=uploadTarget();
  if(!target){toast(ROOTS.length>1?"请先进入某个根目录再上传":"无法确定上传目录");return;}
  var files=[],cleanDirs=[],skipped=0;
  (items||[]).forEach(function(x){
    if(!x||!x.file)return;
    if(!x.rel)x.rel=x.file.name;              /* 无 webkitGetAsEntry 的平铺文件*/
    if(_relHidden(x.rel)){skipped++;return;}
    files.push(x);
  });
  (dirs||[]).forEach(function(rel){
    if(_relHidden(rel)){skipped++;return;}
    cleanDirs.push(rel);
  });
  if(!files.length&&!cleanDirs.length){
    toast("没有可上传的文件"+(skipped?"（跳过 "+skipped+" 个隐藏项）":""));return;
  }
  UP.busy=true;UP.folder=true;UP.batch=false;UP.dir=target;UP.waiting=false;
  UP.loaded=0;UP.total=0;UP.idx=0;UP.ok=0;UP.skip=skipped;
  post("/upload/plan",{dir:target,files:files.map(function(x){
    return {rel:x.rel,size:x.file.size};
  }),dirs:cleanDirs}).then(function(j){
    if(!j||!j.success){
      UP.busy=false;UP.folder=false;
      toast((j&&j.error)||"预检失败");return;
    }
    if(j.blocked&&j.blocked.length){
      UP.busy=false;UP.folder=false;
      toast("失败："+j.blocked[0].reason);return;
    }
    if(j.conflicts&&j.conflicts.length){
      BATCH={files:files,dirs:cleanDirs,skipped:skipped};
      _askBatchConflict(j.conflicts);return;
    }
    _startFolderUpload(files,cleanDirs,null,skipped);
  }).catch(function(){
    UP.busy=false;UP.folder=false;toast("失败：无法连接服务");
  });
}
function _startFolderUpload(files,dirs,strategy,skipped){
  function startFiles(){
    if(!files.length){
      UP.busy=false;UP.folder=false;upReset();rescan(true,true);
      toast("已创建 "+dirs.length+" 个文件夹"+
        (skipped?"，跳过 "+skipped+" 个隐藏项":""));return;
    }
    UP.queue=files.map(function(x){return {file:x.file,rel:x.rel};});
    UP.idx=0;UP.ok=0;UP.skip=skipped||0;UP.batch=true;UP.folder=true;
    UP.strategy=strategy||null;UP.oneStrategy=null;UP.waiting=false;
    UP.loaded=0;UP.total=0;upShow();upNext();
  }
  if(!dirs.length){startFiles();return;}
  post("/upload/dirs",{dir:UP.dir,dirs:dirs}).then(function(j){
    if(!j||!j.success){upFail((j&&j.error)||"创建目录失败");return;}
    startFiles();
  }).catch(function(){upFail("失败：无法连接服务");});
}

document.addEventListener("dragenter",function(e){
  if(!_hasFiles(e)||!_dropOK())return;
  e.preventDefault();_dragDepth++;$("dropZone").hidden=false;});
document.addEventListener("dragover",function(e){
  if(!_hasFiles(e)||!_dropOK())return;
  e.preventDefault();if(e.dataTransfer)e.dataTransfer.dropEffect="copy";
  $("dropZone").hidden=false;});
document.addEventListener("dragleave",function(e){
  if(!_hasFiles(e)||!_dropOK())return;
  _dragDepth=Math.max(0,_dragDepth-1);
  if(!_dragDepth)$("dropZone").hidden=true;});
document.addEventListener("drop",function(e){
  if(!_hasFiles(e))return;
  e.preventDefault();_dragDepth=0;$("dropZone").hidden=true;
  if(SERVE_UPLOAD){
    _serveDrop(e.dataTransfer,function(items){
      if(!items.length){toast("没有可上传的文件");return;}
      serveUpload(items,true);
    });
    return;
  }
  if(RECV_VIEW){recvDropFiles(e.dataTransfer);return;}
  if(!SERVICE)return;
  if(TRASH_VIEW){toast("回收站视图不能上传");return;}
  if(SHARES_VIEW){toast("分享视图不能上传");return;}
  if(HOSTING_VIEW||EDITED_VIEW||PLUGIN_VIEW){toast("该视图不能上传");return;}
  if(PV_VIEW){toast("请先关闭预览再拖入");return;}
  if(ROOTS.length>1&&!state.filters.dir){toast("请先在 DIR 选择根目录");return;}
  if(UP.busy){toast("正在上传，请稍候");return;}
  _serveDrop(e.dataTransfer,function(items,dirs){
    if(!items.length&&!dirs.length){toast("没有可上传的文件");return;}
    folderStart(items,dirs);
  });
});

/* 批量/文件夹下载：服务端流式打包，隐藏表单 + iframe 让浏览器直接落盘
   （不用 fetch→blob，GB 级会吃浏览器内存）。服务端不给 Content-Length，故没有百分比；
   文件夹先 `?plan=1` 统计，超软阈值确认，打包期间显示不确定动画。*/
function zipShow(msg){
  ZIP.busy=true;
  $("selBox").hidden=true;
  $("zipBox").hidden=false;
  $("zipName").textContent=msg||"正在打包…";
  $("actionbar").setAttribute("aria-busy","true");
  renderActionBar();
}
function zipHide(){
  ZIP.busy=false;
  $("zipBox").hidden=true;
  $("selBox").hidden=false;
  $("actionbar").removeAttribute("aria-busy");
  renderActionBar();
}
function zipSubmit(ks,ds,pid){
  var f=$("zipForm");
  if(!f){toast("批量下载不可用（页面被改动）");return false;}
  f.innerHTML="";                       /* 清掉上一次的项，避免重复提交累积*/
  var c=document.createElement("input");c.type="hidden";c.name="csrf";c.value=CSRF;f.appendChild(c);
  var e=document.createElement("input");e.type="hidden";e.name="e";e.value=EPOCH;f.appendChild(e);
  if(pid){
    var p=document.createElement("input");
    p.type="hidden";p.name="pid";p.value=pid;f.appendChild(p);
  }else{
    ks.forEach(function(k){var i=document.createElement("input");
      i.type="hidden";i.name="k";i.value=k;f.appendChild(i);});
    (ds||[]).forEach(function(d){var i=document.createElement("input");
      i.type="hidden";i.name="d";i.value=d;f.appendChild(i);});
  }
  f.submit();
  return true;
}
function zipDownload(){
  var ks=Object.keys(state.selected);
  var ds=SERVICE?Object.keys(state.selectedDirs):[];   /* serve 不递归目录*/
  if(SHARE_VIEW){
    if(!ks.length){toast("没有勾选任何文件");return;}
    location.href=BASE+"/zip?ords="+encodeURIComponent(ks.join(","));
    return;
  }
  if(!ks.length&&!ds.length){toast("没有勾选任何文件");return;}
  if(ZIP.busy){toast("正在打包，请稍候");return;}
  if(!ds.length){
    if(zipSubmit(ks,[]))toast("正在打包 "+ks.length+" 个文件…");
    return;
  }
  zipShow("正在统计目录…");
  post("/zip?plan=1",{files:ks,dirs:ds}).then(function(j){
    if(!j||!j.success){
      zipHide();toast("失败："+(j&&j.error||"无法统计目录"));return;
    }
    if(!j.files&&!j.dirs){zipHide();toast("没有可下载的文件");return;}
    var msg=j.files+" 个文件"+(j.bytes?"，约 "+fmt(j.bytes):"");
    if(j.warn){
      /* 计划过大改命令栏确认；取消回 zipHide，确认才真正打包*/
      startConfirm({mode:"zip:",text:"将打包 "+msg+"，可能需要较长时间。继续？",
        danger:false,ok:"zip",trigger:$("zipDl"),
        onOk:function(){
          zipShow("正在打包 "+j.files+" 个文件…");
          if(!zipSubmit(ks,ds,j.plan)){zipHide();return true;}
          setTimeout(zipHide,600);   /* 服务端已缓存路径，响应头立即到；浏览器下载界面接管*/
          return true;
        },
        onCancel:zipHide});
      return;
    }
    zipShow("正在打包 "+j.files+" 个文件…");
    if(!zipSubmit(ks,ds,j.plan)){zipHide();return;}
    setTimeout(zipHide,600);   /* 服务端已缓存路径，响应头立即到；浏览器下载界面接管*/
  }).catch(function(){zipHide();toast("失败：无法统计目录");});
}
