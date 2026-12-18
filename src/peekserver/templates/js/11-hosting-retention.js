/* ---------- hosting 管理视图 ----------*/
function enterHosting(){
  if(!SERVICE)return;
  endCmd();
  HOSTING_VIEW=true;TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;
  clearSelection();state.filters.q="";state.filters.type="";state.filters.set="";state.page=1;
  $("q").value="";syncSearchClear();loadHosting();
}
function loadHosting(){
  if(!SERVICE)return;
  fetch(BASE+"/hosting").then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"读取 hosting 失败");return;}
    HOSTING_ITEMS=j.items||[];
    HOSTING_COUNT=parseInt(j.count,10)||HOSTING_ITEMS.length;
    HOSTING_CAP=parseInt(j.cap,10)||0;
    HOSTING_TOTAL=parseInt(j.total,10)||0;
    render();
  }).catch(function(){toast("读取 hosting 失败");});
}
function selectedHosting(){
  return HOSTING_ITEMS.filter(function(it){return !!state.selected[it.id];});
}
function hostCapLabel(cap){
  cap=(cap===undefined?HOSTING_CAP:cap);
  return cap?cap+" G":"off";
}
function hostCapValueLabel(bytes){
  if(!bytes)return "off";
  return Math.round(bytes/(1024*1024*1024))+" G";
}
function hostFormat(it){
  if(it.kind==="dir")return "folder";
  var n=it.name||"",i=n.lastIndexOf(".");
  if(i<=0||i===n.length-1)return "file";
  return n.slice(i+1).toLowerCase();
}
function renderHosting(){
  $("count").innerHTML="<b>"+HOSTING_COUNT+"</b> items";
  var p=$("pager");p.innerHTML="";
  var box=el("span","retbox");
  box.appendChild(document.createTextNode("cap "));
  var tok=el("button","ret-tok",hostCapLabel());
  tok.type="button";tok.id="hostCapTok";
  tok.title="点击切换：off → 8 G → 16 G → off（每条目各自上限；文件夹按整包汇总）";
  tok.setAttribute("aria-label","托管流量上限 "+hostCapLabel()+"" +"，点击切换");
  box.appendChild(tok);
  box.appendChild(el("span","sep","·"));
  box.appendChild(el("span","ret-src",fmt(HOSTING_TOTAL)+" served"));
  p.appendChild(box);
  var c=$("content");c.innerHTML="";
  if(!HOSTING_ITEMS.length){
    c.appendChild(el("div","empty","hosting is empty"));
    return;
  }
  var tb=el("table","filelist hostlist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";tr.appendChild(h0);
  tr.appendChild(el("th",null,"file"));
  tr.appendChild(el("th","c-text","type"));
  tr.appendChild(el("th","c-size","size"));
  tr.appendChild(el("th","c-time","published"));
  tr.appendChild(el("th","c-size","traffic"));
  tr.appendChild(el("th","c-text","status"));
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  HOSTING_ITEMS.forEach(function(it){
    var row=document.createElement("tr");
    row.setAttribute("data-hosting-key",it.id);
    if(state.selected[it.id])row.className="sel";
    var td0=document.createElement("td");
    var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
    cb.checked=!!state.selected[it.id];cb.setAttribute("data-hosting-pick",it.id);
    cb.setAttribute("aria-label","选中 "+it.name);td0.appendChild(cb);row.appendChild(td0);
    var nm=el("td","name");
    var a=el("a",null,it.name);a.href=it.url||"#";a.target="_blank";a.rel="noopener";
    if(it.status==="missing")a.title="源文件已不可用";
    else if(it.source)a.title=it.source;
    nm.appendChild(a);row.appendChild(nm);
    row.appendChild(el("td","c-text",hostFormat(it)));
    row.appendChild(el("td","dim c-size",it.kind==="dir"?(it.size?fmt(it.size):"—"):fmt(it.size)));
    row.appendChild(el("td","dim c-time",fmtTime(it.created_at)));
    var trTd=el("td","dim c-size");
    trTd.appendChild(document.createTextNode(fmt(it.traffic)+" / "));
    var capBtn=el("button","host-cap",it.cap?hostCapValueLabel(it.cap):"∞");
    capBtn.type="button";capBtn.setAttribute("data-host-cap","1");
    capBtn.title="点击切换 off → 8 G → 16 G（每条目各自上限）";
    capBtn.setAttribute("aria-label","流量上限 "+hostCapValueLabel(it.cap)+"，点击切换");
    trTd.appendChild(capBtn);
    row.appendChild(trTd);
    var st=el("td","c-text",it.status);
    if(it.status==="cap hit")st.className="c-text danger";
    if(it.status==="missing")st.className="c-text dim";
    row.appendChild(st);
    body.appendChild(row);
  });
  tb.appendChild(body);c.appendChild(tb);
}
function cycleHostCap(){
  var next=HOSTING_CAP===0?8:(HOSTING_CAP===8?16:0);
  post("/hosting/cap",{cap:next}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败：cap 未保存");return;}
    HOSTING_CAP=parseInt(j.cap,10)||0;
    toast("cap: "+hostCapLabel());
    loadHosting();
  }).catch(function(){toast("失败：无法连接服务");});
}
function copyHostingUrls(){
  var sel=selectedHosting();
  if(!sel.length){toast("没有选中项");return;}
  _copyText(sel.map(function(it){return it.url;}).join("\n"),function(){
    toast("已复制 "+sel.length+" 条公开链接");
  },function(){toast("复制失败：请手动复制");});
}
function unpublishHosting(){
  var sel=selectedHosting();
  if(!sel.length){toast("没有选中项");return;}
  startConfirm({mode:"unpublish:",text:"停用 "+sel.length+" 条托管链接？源文件不受影响。",
    danger:true,ok:"unpublish",trigger:$("hostUnpublishBtn"),
    onOk:function(){
      return post("/hosting/unpublish",{ids:sel.map(function(it){return it.id;})}).then(function(j){
        if(!j||!j.success){toast((j&&j.error)||"失败");return false;}
        toast("已停用 "+j.done+" 条");clearSelection();loadHosting();return true;
      }).catch(function(){toast("失败：无法连接服务");return false;});
    }});
}
function rotateHosting(){
  var sel=selectedHosting();
  if(sel.length!==1){toast("请只选一条");return;}
  startConfirm({mode:"rotate:",text:"换新 token？旧链接立即失效，统计/cap 保留。",
    danger:false,ok:"rotate",trigger:$("hostRotateBtn"),
    onOk:function(){
      var id=sel[0].id;
      return post("/hosting/rotate",{id:id}).then(function(j){
        if(!j||!j.success){toast((j&&j.error)||"失败");return false;}
        _copyText(j.url,function(){toast("已换链接，新 URL 已复制");},
                  function(){toast("已换链接");});
        clearSelection();loadHosting();return true;
      }).catch(function(){toast("失败：无法连接服务");return false;});
    }});
}
function resetHosting(){
  var sel=selectedHosting();
  if(!sel.length){toast("没有选中项");return;}
  startConfirm({mode:"reset:",text:"清零 "+sel.length+" 条条目的流量计数？",
    danger:false,ok:"reset",trigger:$("hostResetBtn"),
    onOk:function(){
      return post("/hosting/reset",{ids:sel.map(function(it){return it.id;})}).then(function(j){
        if(!j||!j.success){toast((j&&j.error)||"失败");return false;}
        toast("已清零 "+j.done+" 条");clearSelection();loadHosting();return true;
      }).catch(function(){toast("失败：无法连接服务");return false;});
    }});
}

function _retToast(j){
  toast("auto-clean: "+(j.days?j.days+" days":"off")+(j.purged?(" · purged "+j.purged):""));
}
function postRetention(days){
  post("/trash/retention",{days:days}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    TRASH_RETENTION=days;TRASH_RETENTION_SRC=j.src||"ui";
    _retToast({days:days,purged:j.purged});
    loadTrash();
  }).catch(function(){toast("失败：无法连接服务");});
}
/* 删除 settings 覆盖、回落到 config（无键即默认 0）；保留 filter_sets。*/
function postRetentionReset(){
  post("/trash/retention",{reset:true}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败：设置未保存");return;}
    TRASH_RETENTION=parseInt(j.days,10)||0;
    TRASH_RETENTION_SRC=j.src||"default";
    _retToast(j);
    loadTrash();
  }).catch(function(){toast("失败：无法连接服务");});
}
/* 保留期四挡循环；点击即生效，不再二次确认*/
function retentionLabel(days){
  return days>0?(days+" days"):"off";
}
function _retNext(days){
  for(var i=0;i<RET_STOPS.length;i++){
    if(RET_STOPS[i]>days)return RET_STOPS[i];
  }
  return 0;
}
function cycleRetention(){
  postRetention(_retNext(TRASH_RETENTION));
}
/* reset 也直接生效（删 settings 覆盖 → 回落 config）*/
function applyReset(){
  postRetentionReset();
}
