/* ---------- 主题 / 视图 / 初始化 ----------*/
/* 品牌 favicon：叶片 path 从页面内联 mark 读取，按当前主题/accent 生成 data URI；
   不写死颜色，切主题与 Web accent 命令后立即重设。*/
function _brandHex(v,fallback){
  v=String(v||"").trim();
  var m=/^#([0-9a-f]{6})$/i.exec(v);
  if(m)return m[1].toLowerCase();
  m=/^#([0-9a-f]{3})$/i.exec(v);
  if(m)return (m[1][0]+m[1][0]+m[1][1]+m[1][1]+m[1][2]+m[1][2]).toLowerCase();
  return fallback;
}
function brandFaviconHref(){
  var cs=window.getComputedStyle?window.getComputedStyle(document.documentElement):null;
  function tok(name,fallback){
    return _brandHex(cs?cs.getPropertyValue(name):"",fallback);
  }
  var accent=tok("--color-accent","2d7d4f");
  var surface=tok("--color-surface","ffffff");
  var p=document.querySelector(".tb .logo path,.login-logo path");
  if(!p)return "";
  var d=p.getAttribute("d")||"";
  if(!d)return "";
  var vb="249 40 500 920";
  try{
    if(p.getBBox){
      var b=p.getBBox();
      if(b&&b.width>0&&b.height>0)vb=(b.x-10)+" "+(b.y-10)+" "+(b.width+20)+" "+(b.height+20);
    }
  }catch(e){}
  var svg="<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
    +"<rect width='64' height='64' rx='12' fill='#"+surface+"'/>"
    +"<svg x='6' y='6' width='52' height='52' viewBox='"+vb+"' preserveAspectRatio='xMidYMid meet'>"
    +"<path fill='#"+accent+"' d='"+d+"'/></svg></svg>";
  return "data:image/svg+xml,"+encodeURIComponent(svg);
}
function syncBrandFavicon(){
  var l=document.getElementById("brandIcon");
  if(!l)return;
  var href=brandFaviconHref();
  if(href)try{l.href=href;}catch(e){}
}
function applyTheme(light,persist){
  document.documentElement.dataset.theme=light?"light":"dark";
  if(persist)lsSet(LS.theme,light?"light":"dark");
  syncBrandFavicon();
  if(typeof PLUGIN_BRIDGE!=="undefined"&&PLUGIN_BRIDGE.setTheme)
    PLUGIN_BRIDGE.setTheme(light?"light":"dark");}
function syncView(){
  var b=$("viewToggle");if(!b)return;
  var grid=state.view==="grid";
  b.setAttribute("data-view",state.view);
  b.setAttribute("data-icon",grid?"grid":"list");
  b.innerHTML=svgIcon(grid?"grid":"list",14);
  b.title=grid?"切换为列表":"切换为网格";
  b.setAttribute("aria-label",grid?"当前网格视图，切换到列表":"当前列表视图，切换到网格");}
function setCursor(k){state.cursor=k;
  Array.prototype.forEach.call(document.querySelectorAll("[data-key]"),function(n){
    n.classList.toggle("cur-row",n.getAttribute("data-key")===k);});}
function syncPickState(){
  Array.prototype.forEach.call(document.querySelectorAll("[data-key]"),function(node){
    var k=node.getAttribute("data-key"),on=!!state.selected[k];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-dir-key]"),function(node){
    var id=node.getAttribute("data-dir-key"),on=!!state.selectedDirs[id];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-dir-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-trash-key]"),function(node){
    var tid=node.getAttribute("data-trash-key"),on=!!state.selected[tid];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-trash-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-share-id]"),function(node){
    var sid=node.getAttribute("data-share-id"),on=!!state.selected[sid];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-share-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-hist-key]"),function(node){
    var hk=node.getAttribute("data-hist-key"),on=!!state.selected[hk];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-edited-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-hosting-key]"),function(node){
    var hk=node.getAttribute("data-hosting-key"),on=!!state.selected[hk];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-hosting-pick]");if(cb)cb.checked=on;});}
function selectAllFiltered(on){
  var rows=filtered();
  rows.forEach(function(x){if(on)state.selected[x.k]=1;else delete state.selected[x.k];});
  visibleDirs().forEach(function(d){if(on)state.selectedDirs[d.id]=1;else delete state.selectedDirs[d.id];});
  render();}
/* 面板头全选控件：列表与网格通用，带半选态与数量文案。*/
function syncPickAll(){
  var el=$("pickAll");if(!el)return;
  if(RECV_VIEW){el.disabled=true;el.checked=false;el.indeterminate=false;
    var tx=$("pickAllText");if(tx)tx.textContent="全选";return;}
  el.disabled=false;
  if(HOSTING_VIEW){
    var hn=Object.keys(state.selected).length,totalHost=HOSTING_ITEMS.length;
    el.checked=totalHost>0&&hn===totalHost;el.indeterminate=hn>0&&hn<totalHost;
    var th=$("pickAllText");
    if(th)th.textContent=totalHost?(el.checked?"取消全选":"全选 "+totalHost+" 条"):"全选";
    return;
  }
  if(EDITED_VIEW){
    var en=selectedEdited().length,totalEdited=EDITED_ITEMS.length;
    el.checked=totalEdited>0&&en===totalEdited;
    el.indeterminate=en>0&&en<totalEdited;
    var te=$("pickAllText");
    if(te)te.textContent=totalEdited?(el.checked?"取消全选":"全选 "+totalEdited+" 条"):"全选";
    return;
  }
  if(SHARES_VIEW){
    var sn=Object.keys(state.selected).length,totalShare=SHARE_ITEMS.length;
    el.checked=totalShare>0&&sn===totalShare;el.indeterminate=sn>0&&sn<totalShare;
    var ts=$("pickAllText");
    if(ts)ts.textContent=totalShare?(el.checked?"取消全选":"全选 "+totalShare+" 条"):"全选";
    return;
  }
  if(TRASH_VIEW){
    var n=Object.keys(state.selected).length,total=TRASH_ITEMS.length;
    el.checked=total>0&&n===total;el.indeterminate=n>0&&n<total;
    var tx=$("pickAllText");if(tx)tx.textContent=total?(el.checked?"取消全选":"全选 "+total+" 条"):"全选";
    return;
  }
  var rows=filtered().concat(visibleDirs().map(function(d){return {k:"d:"+d.id,dir:d};})),sel=0;
  for(var i=0;i<rows.length;i++){
    var r=rows[i],isDir=r.dir&&typeof r.dir==="object";
    if(isDir?state.selectedDirs[r.dir.id]:state.selected[r.k])sel++;}
  el.checked=rows.length>0&&sel===rows.length;
  el.indeterminate=sel>0&&sel<rows.length;
  var t=$("pickAllText");
  if(t)t.textContent=rows.length?(el.checked?"取消全选":"全选 "+rows.length+" 个"):"全选";}
function clearAllFilters(){
  /* 只清"筛选"维度：位置（f.dir）是**导航**而非筛选，清筛选不该把人弹回顶层。*/
  state.filters.q="";state.filters.type="";state.filters.set="";
  $("q").value="";state.page=1;sdropClose();render();}
