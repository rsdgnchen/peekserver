/* ---------- 灯箱（..； 文本源码/编辑） ----------*/
var lbIdx=-1,lbSet=[],_lbGen=0;
var LBED={on:false,dirty:false,orig:"",buf:"",saving:false,key:null};
var PV_NET=false;   /* 本次预览是否允许联网；每次打开/切换文件复位*/
/* 预览从 #lb 浮层改为 .mn 内嵌视图。PV_VIEW 只切换壳的显隐，
   渲染/编辑仍复用原灯箱函数；dock 用无边框图标。*/
var PV_VIEW=false;
/* .txt reading reflow。REFLOW 是全局偏好；>1 MiB 默认 raw，按文件手动开启。*/
var REFLOW=lsGet("peek-reflow")!=="0";
var REFLOW_LIMIT=1048576;
var REFLOW_LARGE={};
/* 源码行号（仅只读文本预览；与 reflow 互斥；默认关）*/
var LINES=lsGet("peek-lines")==="1";
var LINES_MAX=10000;
var MD_TASKS=[];
function _pvChrome(){
  var mn=document.querySelector(".mn");if(mn)mn.classList.toggle("pv-mode",PV_VIEW);
  var pane=$("pvPane");if(pane)pane.hidden=!PV_VIEW;
  var pv=$("pv");if(pv)pv.hidden=!PV_VIEW;
  var ph=$("pvHead");if(ph)ph.hidden=!PV_VIEW;
  var pa=$("pvActs");if(pa)pa.hidden=!PV_VIEW;
  var pi=$("pvInfo");if(pi)pi.hidden=!PV_VIEW;
}
/* 预览全屏（只在本会话内；退出预览即还原，不写 localStorage）。*/
function _pvFullOn(){return document.documentElement.classList.contains("pv-full");}
function _pvFullSet(on){
  on=!!on&&PV_VIEW;
  document.documentElement.classList.toggle("pv-full",on);
  _syncLbRename();                          /* 全屏不显示点名改名入口*/
  var b=$("lbFull");if(!b)return;
  b.setAttribute("aria-pressed",on?"true":"false");
  var t=on?"exit fullscreen":"fullscreen";
  b.title=t;b.setAttribute("aria-label",t);
}
function _pvFullToggle(){
  if(!PV_VIEW)return;
  _pvFullSet(!_pvFullOn());
  var b=$("pvBody");if(b)b.focus();
}
/* 预览的实际滚动容器是 .md / pre.txt / .lb-ta（#pvBody 只是 flex 容器）。*/
function _pvScroller(){
  var b=$("pvBody");if(!b)return null;
  return b.querySelector(".md")||b.querySelector("pre.txt")||b.querySelector(".lb-ta")||b;
}
function _pvScrollTop(){var s=_pvScroller();return s?s.scrollTop:0;}
function _pvScrollRestore(top){var s=_pvScroller();if(s)s.scrollTop=top;}

function _pvInfo(text,dirty){
  var pi=$("pvInfo");if(!pi)return;
  pi.textContent=text;pi.classList.toggle("dirty",!!dirty);
}
function _pvFreeze(on){
  /* 编辑态冻结 download/新窗口/翻页；锚点没有 disabled，用 aria-disabled + 移出 Tab 序。*/
  ["lbDl","lbRaw"].forEach(function(id){
    var a=$(id);if(!a)return;
    a.setAttribute("aria-disabled",on?"true":"false");
    if(on)a.setAttribute("tabindex","-1");else a.removeAttribute("tabindex");
  });
  ["lbPrev","lbNext"].forEach(function(id){var b=$(id);if(b)b.disabled=!!on;});
}
function _pvCanLeave(){
  /* 编辑中不允许从侧栏/搜索/刷新等列表级入口悄悄退出，避免丢掉 textarea 缓冲。*/
  if(PV_VIEW&&LBED.on){toast("先保存或退出编辑");return false;}
  return true;
}
/* 桌面平铺保留预览；列表级操作只更新 lbSet，当前文件被筛掉才关闭。
   手机仍是“预览替换列表”，列表级操作继续关闭预览。*/
function _pvKeepOnListChange(){
  if(!PV_VIEW)return true;
  if(!_pvCanLeave())return false;
  if(window.innerWidth<=820){closeLb(true);return true;}
  var cur=_lbX();if(!cur)return true;
  var list=filtered(),idx=-1;
  for(var i=0;i<list.length;i++){if(list[i].k===cur.k){idx=i;break;}}
  if(idx<0){closeLb(true);return true;}
  lbSet=list;lbIdx=idx;
  return true;
}
function _pvFocusRow(k){
  if(!k)return false;
  var rows=document.querySelectorAll("#content [data-key]");
  for(var i=0;i<rows.length;i++){
    if(rows[i].getAttribute("data-key")===k){
      var a=rows[i].querySelector("td.name a");if(a){a.focus();return true;}
    }
  }
  return false;
}
function _lbX(){return (lbIdx>=0&&lbSet[lbIdx])||null;}
function _lbTextual(x){return !!(x&&(x.t==="txt"||x.tx));}
function _lbEditable(x){
  if(!x||!x.w||(x.s||0)>2097152)return false;
  if(SERVICE)return true;
  if(!SHARE_VIEW||!SHARE_ALLOW_EDIT)return false;
  return !(SHARE_EDIT_CAP>0&&SHARE_EDIT_BYTES+(x.s||0)>SHARE_EDIT_CAP);
}
function _lbRenameOK(x){
  /* 只有 run + 可写根 + 普通预览且非全屏/分享/编辑态才允许点名改名。*/
  if(!x||!x.rn||!SERVICE||SHARE_VIEW)return false;
  if(TRASH_VIEW||SHARES_VIEW||EDITED_VIEW)return false;
  if(LBED.on||_pvFullOn())return false;
  return true;
}
function _syncLbRename(){
  if(!PV_VIEW)return;
  var b=$("lbCap");if(!b)return;
  var can=_lbRenameOK(_lbX());
  b.classList.toggle("rn",can);
  b.title=can?"点击重命名（在顶部命令行输入）":"";
}
function _lbPvUrl(x){
  var u=x&&(PV_NET&&x.pvn?x.pvn:x.pv);   /* 联网版是另一个签名 token*/
  if(!u)return "";
  return u+(u.indexOf("?")>=0?"&":"?")+"v="+encodeURIComponent(x.mt||0);
}
function _lbEditBtn(on,label){
  var b=$("lbEdit");if(!b)return;
  b.innerHTML=svgIcon(on?"eye":"edit",16);   /* 编辑态：eye=save；预览态：铅笔=edit*/
  b.setAttribute("data-icon",on?"eye":"edit");b.setAttribute("data-icon-size","16");
  b.setAttribute("aria-label",label);b.title=label;
  b.setAttribute("aria-pressed",on?"true":"false");
}
/* 文本预览复制整份源文本（不复制文件、不复制渲染后的 md/reflow）。*/
function _syncLbCopy(x){
  var b=$("lbCopy");if(!b)return;
  var isText=!!(x&&x.t==="txt"&&!LBED.on);
  b.hidden=!isText;
  if(!isText)return;
  var ready=LBED.key===x.k&&typeof LBED.orig==="string";
  b.disabled=!ready;
  b.title=ready?"copy text":"copy text (loading)";
  b.setAttribute("aria-label",b.title);
}
function copyLbText(){
  var x=_lbX();
  if(!PV_VIEW||!x||x.t!=="txt"||LBED.on||LBED.key!==x.k)return;
  var text=LBED.orig||"";
  _copyText(text,function(){toast("copied "+text.length+" chars");},
            function(){toast("失败：无法复制文本");});
}
function _lbResetEdit(){LBED={on:false,dirty:false,orig:"",buf:"",saving:false,key:null};}
function openLb(k,trigger){
  endCmd();                                  /* 进入预览即取消未提交的命令*/
  /* 编辑缓冲保护——编辑未保存时点另一个文件不静默丢弃 textarea 缓冲；
     同文件重开（LBED.key===k）与非编辑态不拦。*/
  if(PV_VIEW&&LBED.on&&LBED.dirty&&LBED.key&&LBED.key!==k){toast("先保存或退出编辑");return;}
  var _dlx=byKey(k);
  /* 服务模式 html/svg 点击进灯箱默认沙箱渲染；disk/其它下载专用仍直接下载。*/
  if(_dlx&&_dlx.dl&&!_dlx.tx){location.href=_dlx.d||_dlx.u;return;}
  lbSet=filtered();
  if(SHARE_VIEW)lbSet=lbSet.filter(function(x){return !x.dl;});  /* 只翻可预览项*/
  lbIdx=-1;
  for(var i=0;i<lbSet.length;i++){if(lbSet[i].k===k){lbIdx=i;break;}}
  if(lbIdx<0){
    if(SHARE_VIEW)return;                 /* 分享兜底也不得把非预览项塞进灯箱*/
    var j=fileIdx(k);if(j<0)return;lbSet=F;lbIdx=j;
  }
  PV_NET=false;                            /* 每次打开预览复位为离线*/
  _lbResetEdit();
  _rememberFocus(trigger);showLb();setTimeout(function(){var b=$("pvBody");if(b&&PV_VIEW)b.focus();},0);
}
function _lbIsMd(x){return !!(x&&/\.(md|markdown)$/i.test(x.n||""));}
/* 把硬折行合并为自然段（只用于 .txt 的显示；不写盘）。
   块级启发式刻意保守：代码/日志/CSV/诗行通常因短行、缩进、多空格或代码字符被保留原样。*/
var _REF_CJK=/[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\u3040-\u30ff\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6]/g;
var _REF_CJK_CHAR=/[\u3040-\u30ff\u3400-\u9fff\u3000-\u303f\uff00-\uffef\u2018\u2019\u201c\u201d\u2026\u2014]/;
var _REF_SENT=".!?:;”’\"'";
var _REF_CODE_CHARS="{}<>;=()[]";
var _REF_CODE_START=/^\s*(?:def |class |import |from |#|\/\/|\/\*|\* |\{|\}|<[a-zA-Z\/!]|@[A-Za-z]|[\w.]+\([^)]*\)\s*;?\s*$)/;
function _dispWidth(s){
  var n=String(s).length,m=String(s).match(_REF_CJK);
  return n+(m?m.length:0);
}
function _reflowTableish(line){
  var body=line.replace(/^[ \u3000]+/,"");
  if(line.indexOf("\t")>=0)return true;
  if(/ {3,}/.test(body))return true;
  var re=/ {2,}/g,m;
  while((m=re.exec(body))){
    if(m.index===0||_REF_SENT.indexOf(body.charAt(m.index-1))<0)return true;
  }
  return false;
}
function _reflowProse(block){
  if(block.length<2)return false;
  var n=block.length,long=0,max=0,i;
  for(i=0;i<n;i++){
    var w=_dispWidth(block[i]);
    if(w>max)max=w;
    if(w>=45)long++;
  }
  if(max>110||long<n*0.8)return false;
  for(i=0;i<n;i++){
    var line=block[i],body=line.replace(/^[ \u3000]+/,"");
    var indent=line.slice(0,line.length-body.length);
    if(_dispWidth(indent)>4)return false;
    if(_reflowTableish(line))return false;
    if(/^\s*([-*+>#|]|\d+[.)])\s/.test(line))return false;
    if(line.replace(/[ \t]+$/,"").slice(-1)==="-")return false;
    if(_REF_CODE_START.test(line))return false;
    var cc=0;
    for(var k=0;k<line.length;k++){
      if(_REF_CODE_CHARS.indexOf(line.charAt(k))>=0)cc++;
    }
    if(cc>=3)return false;
    if("{}[]<>".indexOf(body.charAt(0))>=0)return false;
  }
  return true;
}
function _reflowText(src){
  var text=String(src==null?"":src).replace(/\r\n?/g,"\n");
  var lines=text.split("\n"),out=[],i=0;
  while(i<lines.length){
    if(!lines[i].trim()){out.push(lines[i]);i++;continue;}
    var j=i;
    while(j<lines.length&&lines[j].trim())j++;
    var block=lines.slice(i,j);
    if(_reflowProse(block)){
      var indent=(block[0].match(/^[ \u3000]{0,4}/)||[""])[0];
      var para=block[0].replace(/^[ \u3000]+/,"").replace(/[ \t]+$/,"");
      for(var k=1;k<block.length;k++){
        var piece=block[k].replace(/^[ \u3000]+/,"").replace(/[ \t]+$/,"");
        if(!piece)continue;
        var a=para.charAt(para.length-1),b=piece.charAt(0);
        var sep=(_REF_CJK_CHAR.test(a)&&_REF_CJK_CHAR.test(b))?"":" ";
        if(para.slice(-1)===" ")sep="";
        para+=sep+piece;
      }
      out.push(indent+para);
    }else{
      for(var z=0;z<block.length;z++)out.push(block[z]);
    }
    i=j;
  }
  return out.join("\n");
}
function _lbReflowable(x){return !!(x&&x.t==="txt"&&/\.txt$/i.test(x.n||""));}
function _lbReflowOn(x){
  if(!x)return false;
  if((x.s||0)>REFLOW_LIMIT)return !!REFLOW_LARGE[x.k];
  return REFLOW;
}
function _lbLineable(x){return !!(x&&x.t==="txt"&&!_lbIsMd(x));}
function _syncLinesBtn(x){
  var b=$("lbLines");if(!b)return;
  var show=!!(PV_VIEW&&x&&_lbLineable(x)&&(!LBED.on||!_lbEditNarrow()));
  b.hidden=!show;
  if(!show)return;
  b.setAttribute("aria-pressed",LINES?"true":"false");
  b.title=LINES?"line numbers on; click to hide"
               :"show source line numbers (turns reflow off)";
  b.setAttribute("aria-label",b.title);
}
function _linesPre(text){
  var pre=document.createElement("pre");pre.className="txt ln";
  var lines=text.split("\n");
  pre.style.setProperty("--ln-w", Math.max(2, String(lines.length).length) + "ch");
  for(var i=0;i<lines.length;i++){
    var row=document.createElement("span");row.className="lnr";
    row.setAttribute("data-n",String(i+1));
    row.textContent=lines[i]===""?" ":lines[i];
    pre.appendChild(row);
  }
  return pre;
}
function _lbToggleLines(){
  var x=_lbX();
  if(!PV_VIEW||!x||!LBED.key||LBED.key!==x.k||!_lbLineable(x))return;
  LINES=!LINES;lsSet("peek-lines",LINES?"1":"0");
  if(LINES){REFLOW=false;lsSet("peek-reflow","0");REFLOW_LARGE[x.k]=false;}
  if(LBED.on){
    _lbEditApplyLines(x);
    var ta=document.querySelector("#pvBody .lb-ta");
    if(LINES&&ta&&ta.value.split("\n").length>LINES_MAX)
      toast("行号仅支持 ≤"+LINES_MAX+" 行，编辑态未显示行号");
    _syncLinesBtn(x);
    return;
  }
  var top=_pvScrollTop();
  _lbRender(x,LBED.buf||"");
  _pvScrollRestore(top);
}
/* 编辑态行号 gutter——只在 PC + lines 开 + 行数上限内插入；wrap=off 保证源行对齐*/
function _lbEditNarrow(){
  return !!(window.matchMedia&&window.matchMedia("(max-width:__BP_MOBILE__)").matches);
}
function _lbLnRefresh(ta,pre){
  var n=ta.value.split("\n").length;
  pre.style.setProperty("--ln-w", Math.max(2, String(n).length) + "ch");
  if(pre.getAttribute("data-n")!==String(n)){
    var out=[];for(var i=1;i<=n;i++)out.push(String(i));
    pre.textContent=out.join("\n");
    pre.setAttribute("data-n",String(n));
  }
  /* gutter 自身保持不动、滚内容——对元素做 translateY 会把整个 gutter 移出视口，
     滚动后只剩顶部一段数字（用户实测）。textarea 与 gutter 的 scrollHeight 一致，
     直接同步 scrollTop 即可逐行对齐。*/
  pre.scrollTop=ta.scrollTop;
}
function _lbEditApplyLines(x){
  var ed=document.querySelector("#pvBody .lb-ed"),ta=ed&&ed.querySelector(".lb-ta");
  if(!ed||!ta)return;
  var pre=ed.querySelector(".lb-ln");
  var n=ta.value.split("\n").length;
  var want=!!(LBED.on&&LINES&&_lbLineable(x)&&!_lbEditNarrow()&&n<=LINES_MAX);
  if(want&&!pre){
    pre=document.createElement("pre");
    pre.className="lb-ln";pre.setAttribute("aria-hidden","true");
    var top=ta.scrollTop,left=ta.scrollLeft,s=ta.selectionStart,e=ta.selectionEnd;
    ed.insertBefore(pre,ta);
    ed.classList.add("has-ln");ta.classList.add("has-ln");ta.setAttribute("wrap","off");
    _lbLnRefresh(ta,pre);
    ta.scrollTop=top;ta.scrollLeft=left;
    try{ta.setSelectionRange(s,e);}catch(err){}
    pre.scrollTop=ta.scrollTop;
  }else if(want&&pre){
    _lbLnRefresh(ta,pre);
  }else if(!want&&pre){
    var top2=ta.scrollTop,left2=ta.scrollLeft,s2=ta.selectionStart,e2=ta.selectionEnd;
    pre.parentNode.removeChild(pre);
    ed.classList.remove("has-ln");ta.classList.remove("has-ln");ta.removeAttribute("wrap");
    ta.scrollTop=top2;ta.scrollLeft=left2;
    try{ta.setSelectionRange(s2,e2);}catch(err){}
  }
}
/* 进入编辑先显示 editing；只有真正改过内容才亮 * / modified*/
function _lbEditDirty(){
  var b=$("pvhDirty");if(b)b.hidden=!LBED.dirty;
  var db=$("pvDirty");if(db)db.hidden=!(LBED.on&&LBED.dirty);
  _pvInfo(LBED.dirty?"modified":"editing",LBED.dirty);
}
function _syncReflowBtn(x,used){
  var b=$("lbReflow");if(!b)return;
  var show=!!(PV_VIEW&&x&&_lbReflowable(x)&&!LBED.on);
  b.hidden=!show;
  if(!show)return;
  var on=_lbReflowOn(x);
  b.textContent=on?"reflow":"original";
  b.setAttribute("aria-pressed",on?"true":"false");
  b.title=on?((used===false)?"reflow is on, but no paragraph looked hard-wrapped; showing original"
                              :"reflowed for reading; click to show original line breaks")
             :"original line breaks; click to reflow for reading";
  b.setAttribute("aria-label",b.title);
}
/* 预览头尾部的 share；编辑态/分享接收页/预览模式关闭时不显示。*/
function _syncShareBtn(x){
  var b=$("lbShare");if(!b)return;
  b.hidden=!(SERVICE&&!USB_VIEW&&!SHARE_VIEW&&PV_VIEW&&x&&!LBED.on);
}
/* 预览头 hosting；与 link 同条件，但覆盖所有预览类型。*/
function _syncHostingBtn(x){
  var b=$("lbHosting");if(!b)return;
  b.hidden=!(SERVICE&&!USB_VIEW&&!SHARE_VIEW&&PV_VIEW&&x&&!LBED.on);
}
/* online 开关——只在服务模式、非接收页、HTML、非编辑态显示；默认关。*/
function _syncNetBtn(x){
  var b=$("lbNet");if(!b)return;
  b.hidden=!(SERVICE&&!SHARE_VIEW&&PV_VIEW&&x&&x.pvn&&x.t==="html"&&!LBED.on);
  b.setAttribute("aria-pressed",PV_NET?"true":"false");
  b.title=PV_NET?"页面可联网（点击关闭）":"允许页面联网（默认关闭）";
  b.setAttribute("aria-label",PV_NET?"页面可联网":"允许页面联网");
}
function _lbToggleNet(){
  var x=_lbX();
  if(!PV_VIEW||!x||!x.pvn||LBED.on)return;
  PV_NET=!PV_NET;
  showLb();                                /* 重建 iframe：换用 pv / pvn*/
}
function _lbToggleReflow(){
  var x=_lbX();
  if(!PV_VIEW||!x||LBED.on||!LBED.key||LBED.key!==x.k||!_lbReflowable(x))return;
  if((x.s||0)>REFLOW_LIMIT)REFLOW_LARGE[x.k]=!_lbReflowOn(x);
  else{REFLOW=!REFLOW;lsSet("peek-reflow",REFLOW?"1":"0");}
  if(_lbReflowOn(x)&&LINES){LINES=false;lsSet("peek-lines","0");}
  var top=_pvScrollTop();
  _lbRender(x,LBED.buf||"");
  _pvScrollRestore(top);
}
/* 任务框按渲染顺序映射到源码任务标记；数量不一致就保持只读（fail-safe）。*/
function _mdTaskOffsets(src){
  var out=[],lines=String(src==null?"":src).split("\n"),pos=0,fence=false,mark="",flen=0;
  for(var i=0;i<lines.length;i++){
    var line=lines[i],mf=line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if(!fence&&mf){fence=true;mark=mf[1].charAt(0);flen=mf[1].length;pos+=line.length+1;continue;}
    if(fence){
      var cf=line.match(/^ {0,3}(`{3,}|~{3,})\s*$/);
      if(cf&&cf[1].charAt(0)===mark&&cf[1].length>=flen)fence=false;
      pos+=line.length+1;continue;
    }
    var logical=line.replace(/^(?: {0,3}> ?)+/,"");
    var m=logical.match(/^(\s*)([-*+]|\d+[.)])\s+\[([ xX])\]\s+/);
    if(m){
      var at=line.indexOf(m[2]);
      var br=line.indexOf("[",at+m[2].length);
      if(br>=0)out.push({offset:pos+br+1,checked:m[3].toLowerCase()==="x"});
    }
    pos+=line.length+1;
  }
  return out;
}
function _mdWireTasks(x,root,text){
  var boxes=root.querySelectorAll("input.md-task");
  if(!boxes.length)return;
  /* 分享页用 tk（编辑开放即可，不看剩余轮数）；主人页仍用 w*/
  var can=!!(x&&((SERVICE&&x.w)||(SHARE_VIEW&&x.tk))&&(x.s||0)<=MD_MAX);
  var tasks=can?_mdTaskOffsets(text):[];
  if(!can||tasks.length!==boxes.length){
    for(var i=0;i<boxes.length;i++)boxes[i].disabled=true;
    return;
  }
  MD_TASKS=tasks;
  for(var i=0;i<boxes.length;i++){
    (function(i){
      var cb=boxes[i];
      cb.disabled=false;
      cb.setAttribute("data-task",String(i));
      cb.title="click to toggle and save";
      cb.setAttribute("aria-label",(cb.checked?"已完成":"未完成")+"（点击切换并保存）");
    })(i);
  }
}
function _mdTaskToggle(cb){
  var i=parseInt(cb.getAttribute("data-task"),10);
  var t=MD_TASKS[i],x=_lbX();
  if(!x||!t)return;
  var src=LBED.buf||"",ch=src.charAt(t.offset);
  if(t.offset>=src.length||(ch!==" "&&ch.toLowerCase()!=="x"))return;
  var next=src.substring(0,t.offset)+(cb.checked?"x":" ")+src.substring(t.offset+1);
  _lbTaskSave(x,next);
}
function _lbTaskSave(x,content){
  LBED.saving=true;
  var top=_pvScrollTop();
  var boxes=document.querySelectorAll("#pvBody input.md-task");
  for(var i=0;i<boxes.length;i++)boxes[i].disabled=true;
  /* 分享页走受限任务路由（不耗轮、不留 revision）；主人页仍走 /fs/write。*/
  var path=SHARE_VIEW?("/t/"+encodeURIComponent(x.k)):"/fs/write";
  var payload=SHARE_VIEW?{content:content,mt:x.mt}:{key:x.k,content:content,mt:x.mt};
  post(path,payload).then(function(r){
    LBED.saving=false;
    if(!r||!r.success){
      var msg=(r&&r.error)||"保存失败";
      toast("失败："+msg);
      if(msg.indexOf("已被修改")>=0){_lbText(x);return;}
      _lbRender(x,LBED.buf||content);
      _pvScrollRestore(top);
      return;
    }
    x.s=r.s;x.mt=r.mt;LBED.buf=content;LBED.orig=content;LBED.dirty=false;
    _lbRender(x,content);                     /* 成功静默；重渲染后勾选状态来自源码*/
    _pvScrollRestore(top);
  }).catch(function(){
    LBED.saving=false;
    toast("失败：无法连接");
    _lbRender(x,LBED.buf||content);
    _pvScrollRestore(top);
  });
}
function _lbRender(x,text){
  var body=$("pvBody");body.innerHTML="";MD_TASKS=[];
  if(_lbIsMd(x)){
    if(text.length>MD_MAX){
      toast("文件较大，未渲染 Markdown");body.appendChild(el("pre","txt",text));_syncReflowBtn(x);return;
    }
    try{
      var root=mdRender(text,x.rb||"");
      body.appendChild(root);
      _mdWireTasks(x,root,text);
      _syncReflowBtn(x);_syncLinesBtn(x);
      return;
    }catch(e){
      /* 畸形 md 触发工作量预算时，降级为纯文本（textContent）并提示。*/
      if(e&&e.mdOver)toast("文档过大，已按纯文本显示");
    }
  }
  var shown=(!LINES&&_lbReflowable(x)&&_lbReflowOn(x))?_reflowText(text):text;
  if(LINES&&_lbLineable(x)&&shown.split("\n").length>LINES_MAX){
    toast("行号仅支持 ≤"+LINES_MAX+" 行，已显示纯文本");
    body.appendChild(el("pre","txt",shown));
  }else if(LINES&&_lbLineable(x)){
    body.appendChild(_linesPre(shown));
  }else{
    body.appendChild(el("pre","txt",shown));
  }
  _syncReflowBtn(x,shown!==text);_syncLinesBtn(x);
}
function _lbText(x){
  var body=$("pvBody"),ed=$("lbEdit"),gen=++_lbGen;
  if((x.s||0)>2097152){
    body.appendChild(el("pre","txt","文件较大（"+fmt(x.s)+"），行内不加载，请下载查看。"));
    ed.hidden=true;$("lbCopy").hidden=true;return;
  }
  var pre=el("pre","txt","加载中…");body.appendChild(pre);
  fetch(x.u).then(function(r){return r.arrayBuffer();}).then(function(buf){
    if(gen!==_lbGen)return;                 /* 已切到别的文件：丢弃过期响应*/
    var t;
    try{t=new TextDecoder("utf-8",{fatal:true}).decode(buf);}
    catch(e){pre.textContent="该文件不是 UTF-8，无法行内预览/编辑，请下载查看。";ed.hidden=true;
      $("lbCopy").hidden=true;return;}
    LBED.key=x.k;LBED.orig=t;LBED.buf=t;LBED.dirty=false;
    _lbRender(x,t);
    _syncLbCopy(x);
    if(_lbEditable(x)){ed.hidden=false;ed.disabled=false;}
  }).catch(function(){
    if(gen!==_lbGen)return;
    pre.textContent="读取失败，请下载查看。";ed.hidden=true;
    $("lbCopy").hidden=true;
  });
}
function _lbEditor(x){
  var body=$("pvBody");body.innerHTML="";
  var wrap=el("div","lb-ed");
  var ta=el("textarea","lb-ta");ta.value=LBED.buf;ta.spellcheck=false;
  ta.setAttribute("aria-label","编辑 "+x.n);
  ta.addEventListener("input",function(){
    LBED.buf=ta.value;
    var dirty=LBED.buf!==LBED.orig;
    if(dirty!==LBED.dirty){LBED.dirty=dirty;_lbEditDirty();}
    var pre=wrap.querySelector(".lb-ln");
    if(pre){
      if(LBED.buf.split("\n").length>LINES_MAX){
        _lbEditApplyLines(x);
        toast("行号仅支持 ≤"+LINES_MAX+" 行，编辑态未显示行号");
      }else{
        _lbLnRefresh(ta,pre);
      }
    }
  });
  ta.addEventListener("scroll",function(){
    var pre=wrap.querySelector(".lb-ln");
    if(pre)pre.scrollTop=ta.scrollTop;
  });
  wrap.appendChild(ta);body.appendChild(wrap);
  LBED.on=true;
  $("lbCopy").hidden=true;
  $("pv").classList.add("editing");         /* 状态类保留，整框 outline 已移除*/
  $("pvhMode").hidden=false;                /* 模式由 editing 标签表达*/
  $("pvhDirty").hidden=true;                /* 干净编辑不显示 **/
  _syncLbRename();                          /* 编辑态不显示点名改名入口*/
  $("lbReflow").hidden=true;                /* 编辑态始终显示原文，不提供 reflow*/
  $("lbShare").hidden=true;                 /* 编辑态不分享未保存内容*/
  $("lbHosting").hidden=true;               /* 编辑态不发布未保存内容*/
  $("lbNet").hidden=true;                   /* 编辑态不联网预览*/
  _lbEditApplyLines(x);                     /* lines 开时加源码行号 gutter*/
  _syncLinesBtn(x);                         /* 编辑态保留 lines 开关（PC）*/
  _pvFreeze(true);                          /* 冻结 download/新窗口/翻页；不隐藏不跳位*/
  _lbEditBtn(true,"save");
  renderActionBar();
  _lbEditDirty();                           /* 干净态 editing 而非 modified*/
  ta.focus();
}
function _lbPreview(){
  LBED.on=false;LBED.saving=false;
  $("pv").classList.remove("editing");
  $("pvhMode").hidden=true;                 /* 退出编辑隐藏模式标签*/
  _syncLbRename();                          /* 退出编辑后恢复点名改名入口*/
  _pvFreeze(false);
  _lbEditBtn(false,"edit");
  $("pvhDirty").hidden=true;
  var db=$("pvDirty");if(db)db.hidden=true;
  var x=_lbX();
  _syncLinesBtn(x);
  _pvInfo("preview · "+(x?fmt(x.s):""),false);
  _syncShareBtn(x);
  _syncHostingBtn(x);
  renderActionBar();
  if(x&&x.pv){showLb();return;}             /* 保存后回沙箱渲染*/
  _lbRender(x,LBED.buf||"");
  _syncLbCopy(x);
}
function _lbFetchSourceForEdit(x){
  var eb=$("lbEdit"),gen=_lbGen;
  if(eb)eb.disabled=true;
  fetch(x.d||x.u).then(function(r){return r.arrayBuffer();}).then(function(buf){
    if(gen!==_lbGen)return;
    var t;
    try{t=new TextDecoder("utf-8",{fatal:true}).decode(buf);}
    catch(e){
      if(eb){eb.disabled=true;eb.title="非 UTF-8，无法查看源码";
        eb.setAttribute("aria-label",eb.title);}
      toast("该文件不是 UTF-8，无法查看源码");return;
    }
    LBED.key=x.k;LBED.orig=t;LBED.buf=t;LBED.dirty=false;
    if(eb)eb.disabled=false;
    _lbEditor(x);
  }).catch(function(){if(eb)eb.disabled=false;toast("失败：无法读取源码");});
}
function _lbEnterEdit(){
  var x=_lbX();if(!x||LBED.on||!(_lbEditable(x)))return;
  if(!SERVICE&&!SHARE_VIEW)return;
  if(LBED.key===x.k){_lbEditor(x);return;}
  _lbFetchSourceForEdit(x);                 /* 渲染态：按需拉源码*/
}
function _lbSave(exitAfter,closeAfter){
  var x=_lbX();if(!x||!LBED.on||LBED.saving)return;
  if(!LBED.dirty){if(exitAfter)_lbPreview();return;}
  LBED.saving=true;
  var eb=$("lbEdit"),cb=$("lbClose");
  if(eb)eb.disabled=true;if(cb)cb.disabled=true;
  var req;
  if(SHARE_VIEW){
    req=fetch(BASE+"/w/"+x.k,{method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({content:LBED.buf,mt:x.mt})})
      .then(function(r){return r.json();});
  }else{
    req=post("/fs/write",{key:x.k,content:LBED.buf,mt:x.mt});
  }
  req.then(function(r){
    LBED.saving=false;if(eb)eb.disabled=false;if(cb)cb.disabled=false;
    if(!r||!r.success){
      if(r&&r.code==="backup_full")SHARE_EDIT_BYTES=SHARE_EDIT_CAP;
      toast("失败："+((r&&r.error)||"保存失败"));return;
    }
    x.s=r.s;x.mt=r.mt;LBED.orig=LBED.buf;LBED.dirty=false;
    if(SHARE_VIEW){x.w=0;if(r.history_bytes!==undefined)SHARE_EDIT_BYTES=r.history_bytes;}
    toast("已保存");render();_lbEditDirty();
    if(exitAfter)_lbPreview();
    if(closeAfter)closeLb();
  }).catch(function(){
    LBED.saving=false;if(eb)eb.disabled=false;if(cb)cb.disabled=false;
    toast("失败：无法连接");
  });
}
function _lbDiscard(){LBED.dirty=false;LBED.on=false;LBED.saving=false;closeLb();}
function _pvShowDirty(){
  var db=$("pvDirty");if(db)db.hidden=false;
  var b=$("pvDiscard");if(b)b.focus();
}
function requestCloseLb(){
  if(LBED.saving)return;                    /* 保存中不关，避免“点了关闭但实际已写盘”的歧义*/
  if(LBED.on&&LBED.dirty){_pvShowDirty();return;}
  closeLb();
}
function lbEsc(){
  if(LBED.saving)return;
  if(_pvFullOn()){_pvFullSet(false);return;}  /* 先退全屏，再按才退编辑/关预览*/
  if(LBED.on){
    var db=$("pvDirty");
    if(db&&!db.hidden){db.hidden=true;return;}
    if(LBED.dirty){_pvShowDirty();return;}
    _lbPreview();return;                    /* 先退出编辑；再按一次才关灯箱*/
  }
  closeLb();
}
function showLb(){
  if(lbIdx<0||!lbSet.length)return;
  var x0=lbSet[lbIdx];
  if(SHARE_VIEW&&x0&&x0.dl){location.href=x0.d;return;}  /* HTML/SVG 翻页兜底下载*/
  PV_VIEW=true;_pvChrome();
  $("pv").classList.remove("editing");
  var x=lbSet[lbIdx],body=$("pvBody");body.innerHTML="";
  _lbGen++;                                  /* 作废上一文件的异步文本读取*/
  _lbResetEdit();
  $("lbCopy").hidden=true;
  $("lbCap").textContent=x.n;$("lbIdx").textContent=(lbIdx+1)+" / "+lbSet.length;
  _syncLbRename();                          /* 可写根显示点击改名入口*/
  $("lbDl").href=x.d;$("lbDl").setAttribute("download",x.n);
  var raw=$("lbRaw");
  if((x.t==="html"||x.t==="video"||x.t==="audio")&&!x.tx){raw.style.display="";raw.href=x.u;}
  else{raw.style.display="none";}
  var ed=$("lbEdit"),pv=!!(SERVICE&&x.pv);
  ed.hidden=true;ed.disabled=false;
  if(pv){
    ed.hidden=false;
    ed.disabled=!_lbEditable(x);          /* 只读/超大：保留按钮但冻结*/
  }else if(_lbEditable(x)){
    ed.hidden=false;ed.disabled=true;     /* 文本载入后才可点*/
  }
  _lbEditBtn(false,"edit");
  if(pv&&!ed.disabled){ed.title="edit source";ed.setAttribute("aria-label","edit source");}
  else if(pv&&ed.disabled){
    ed.title="read-only or over 2 MiB";
    ed.setAttribute("aria-label",ed.title);
  }
  _pvFreeze(false);
  $("pvhDirty").hidden=true;
  $("pvhMode").hidden=true;                 /* 打开/切换预览时隐藏编辑标签*/
  _pvInfo("preview · "+fmt(x.s),false);
  _syncReflowBtn(x);
  _syncLinesBtn(x);
  _syncShareBtn(x);
  _syncHostingBtn(x);
  _syncNetBtn(x);
  if(pv&&x.t==="html"){
    /* 服务模式 HTML 默认沙箱渲染；脚本在 opaque origin 里执行，
       读不到父页/cookie，表单/弹窗/顶层跳转/下载均被 sandbox 阻断。*/
    var fr=document.createElement("iframe");
    fr.className="view";fr.src=_lbPvUrl(x);fr.setAttribute("title",x.n);
    fr.setAttribute("sandbox","allow-scripts");
    fr.setAttribute("referrerpolicy","no-referrer");
    fr.onerror=function(){body.innerHTML="";
      body.appendChild(el("pre","txt","页面加载失败：请下载查看。"));};
    var wrap=el("div","view viewwrap");wrap.appendChild(fr);body.appendChild(wrap);
  }
  else if(pv&&x.t==="img"){
    /* SVG 走 <img>，不执行脚本；比 iframe 更保守。*/
    var im=document.createElement("img");im.className="view";im.src=_lbPvUrl(x);im.alt=x.n;
    body.appendChild(im);
  }
  else if(_lbTextual(x)){_lbText(x);}
  else if(x.t==="img"){var im=document.createElement("img");im.className="view";im.src=x.u;im.alt=x.n;body.appendChild(im);}
  else if(x.t==="html"){
    /* HTML 用 iframe **直接渲染**，与单文件模式的"裸 serve"等价。旧版点预览只给
       "该类型不支持行内预览"，用户只能自己找「新窗口打开」。
       src 走 raw/ 命名空间，页内相对引用（css/图片/兄弟页）才能解析。
       圆角与**兜底白底**移到外层 `.viewwrap`——iframe 自带 `background:#fff` 又带圆角时，
       Chrome 会在圆角抗锯齿处把白底混出一圈极淡的亮边（实测最亮 78/255）；改由外层承载后
       角部只混页面自己的颜色（实测 25），而页面没写背景时白底仍从下层透出。*/
    var fr=document.createElement("iframe");
    fr.className="view";fr.src=x.u;fr.setAttribute("title",x.n);
    fr.setAttribute("referrerpolicy","no-referrer");
    fr.onerror=function(){body.innerHTML="";
      body.appendChild(el("pre","txt","页面加载失败：请用「新窗口打开」或下载查看。"));};
    /* iframe 里是用户自己的 HTML 文档，模板 CSS 够不到它的根滚动条——同源时注入同款*/
    fr.onload=function(){try{_sbInject(fr.contentDocument);_sbBackdrop(fr.contentDocument);}catch(e){}};
    var wrap=el("div","view viewwrap");wrap.appendChild(fr);body.appendChild(wrap);
  }
  else if(x.t==="video"||x.t==="audio"){
    /* 媒体：交给**浏览器原生控件**解码播放（peek 不转码、零依赖）。
       不设 autoplay；preload=metadata 只取时长/尺寸，避免一打开就整片下载。
       解码失败（多为编码不被支持，如 H.265/HEVC、.mov）时给可操作提示而不是装能播。*/
    var m=document.createElement(x.t);
    m.controls=true;m.preload="metadata";m.src=x.u;
    if(x.t==="video"){m.className="view";m.setAttribute("playsinline","");}
    m.onerror=function(){body.innerHTML="";
      var pe=el("pre","txt","这个文件浏览器解不了（通常是编码不被支持，例如 H.265/HEVC 或 .mov 容器），"
        +"不是服务端的问题——peek 只负责把字节流出去，解码在浏览器。请点右上「下载」用本地播放器打开，"
        +"或点「新窗口打开」交给系统默认播放器。");
      body.appendChild(pe);};
    body.appendChild(m);
  }
  else{
    var pre=el("pre","txt");
    if(x.t==="txt"&&(x.s||0)<=2097152){
      pre.textContent="加载中…";body.appendChild(pre);
      fetch(x.u).then(function(r){return r.text();}).then(function(t){pre.textContent=t;})
        .catch(function(){pre.textContent="读取失败，请下载查看。";});
    }else{
      pre.textContent=(x.t==="txt")?"文件较大（"+fmt(x.s)+"），行内不加载，请下载查看。"
        :"该类型不支持行内预览，请下载或直接打开。";
      body.appendChild(pre);
    }
  }
  var meta=$("lbMeta");
  meta.textContent=typeName(x.t)+((x.tx&&!x.pv)?" · 源码":"")+" · "+fmt(x.s)+" · "+fmtTime(x.mt);
  meta.title=x.p?disp(x.p):"";
  _syncLbCopy(x);
  renderActionBar();
}
function closeLb(skipFocus){
  if(!PV_VIEW)return;
  var k=_lbX()?_lbX().k:null;
  PV_VIEW=false;
  _pvFullSet(false);                        /* 退出预览自动退全屏*/
  $("pv").classList.remove("editing");
  $("pvBody").innerHTML="";$("lbEdit").hidden=true;$("lbCopy").hidden=true;
  $("lbReflow").hidden=true;$("lbLines").hidden=true;
  $("lbNet").hidden=true;
  $("lbHosting").hidden=true;
  $("lbPrev").hidden=false;$("lbNext").hidden=false;
  PV_NET=false;
  _lbGen++;_lbResetEdit();_pvChrome();
  $("selBox").hidden=false;
  render();
  if(!skipFocus&&!_pvFocusRow(k))_restoreFocus();
}
function stepLb(d){if(LBED.on||!lbSet.length)return;lbIdx=(lbIdx+d+lbSet.length)%lbSet.length;PV_NET=false;showLb();}
