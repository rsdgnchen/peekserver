/* ---------- 过滤 / 排序（单一管线，//） ----------*/
/* 搜索词是大小写不敏感的子串；目录也复用同一匹配口径（文件用 n，目录用 name）。*/
function matchName(name,q){return !q||String(name==null?"":name).toLowerCase().indexOf(q)>=0;}
function match(x,q,t,d){
  if(!matchName(x.n,q))return false;
  if(t&&x.t!==t)return false;
  if(d&&x.dir!==d)return false;
  return true;
}
function inCwd(x){
  /* 当前"位置"：f.dir 为空 = 各服务根的**直属**文件（不是"所有已加载文件"，
     否则进入子目录再返回会看到一堆没有目录上下文的平铺文件）。*/
  if(state.filters.dir)return x.dir===state.filters.dir;
  return ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
}
function filtered(){var f=state.filters;return F.filter(function(x){
  return inCwd(x)&&match(x,f.q,f.type,f.dir)&&matchesSet(x,f.set);});}
/* 自定义筛选集——后缀（大小写不敏感，支持 .tar.gz）；未知/空 set 视为不过滤。*/
function setById(id){for(var i=0;i<SETS.length;i++){if(SETS[i].id===id)return SETS[i];}return null;}
function _matchSetName(name,s){
  var n=String(name||"").toLowerCase();
  for(var i=0;i<s.exts.length;i++){var e=s.exts[i];
    if(n.length>=e.length&&n.slice(n.length-e.length)===e)return true;}
  return false;}
function matchesSet(x,id){if(!id)return true;var s=setById(id);if(!s)return true;
  return _matchSetName(x.n,s);}
function loadFilterSets(){
  if(!SERVICE||SHARE_VIEW||USB_VIEW)return;
  fetch(BASE+"/settings/filter-sets",{cache:"no-store"}).then(function(r){return r.json();})
    .then(function(j){
      if(!j||!j.success)return;
      SETS=j.sets||[];FILTER_SETS_MAX=parseInt(j.max,10)||8;
      if(state.filters.set&&!setById(state.filters.set))state.filters.set="";
      render();}).catch(function(){});
}
/* 排序/比较：复用**同一个 `Intl.Collator`** 实例。逐次 `String.localeCompare(name,"zh",{numeric:true})`
   在 5000 文件规模下每次重排要构造/查表上千次，实测把筛选/排序拖到 ~135ms（量算）；
   复用 collator 后同一操作降到个位数毫秒级。*/
var COLL=(typeof Intl!=="undefined"&&Intl.Collator)?new Intl.Collator("zh",{numeric:true}):null;
function cmpStr(a,b){return COLL?COLL.compare(a,b):(a<b?-1:(a>b?1:0));}
function byName(x,y){return cmpStr(String(x.n),String(y.n));}
/* 排序结果按"筛选+排序"指纹缓存：翻页/选中/抽屉等操作不会重排 5000 条*/
var _sortKey=null,_sortRows=null;
function sorted(){
  var f=state.filters;
  var key=[f.q,f.type,f.set,f.dir,state.sort.key,state.sort.dir,state.qv].join("");
  if(key===_sortKey&&_sortRows)return _sortRows;
  var k=state.sort.key,d=state.sort.dir==="asc"?1:-1;
  _sortRows=filtered().sort(function(x,y){var p;
    if(k==="size")p=((x.s||0)-(y.s||0))*d;
    else if(k==="mtime")p=((x.mt||0)-(y.mt||0))*d;
    else if(k==="type")p=cmpStr(typeName(x.t),typeName(y.t))*d;
    else p=byName(x,y)*d;
    return p||byName(x,y);});
  _sortKey=key;return _sortRows;}
/* ---------- 目录导航（按需展开；客户端只传服务端发布过的目录 id） ----------*/
function rootOf(p){for(var i=0;i<ROOTS.length;i++){if(p===ROOTS[i]||p.indexOf(ROOTS[i]+"/")===0)return ROOTS[i];}return null;}
function dirById(id){for(var i=0;i<DIRS.length;i++){if(DIRS[i].id===id)return DIRS[i];}return null;}
/* rescan 的 /refresh 快照与进入目录的 /ls 可能互相覆盖；刷新后若当前在子目录，
   重新拉一次该目录，保证以 /ls 为准（根目录不需要）。*/
function _reloadCurrentDir(){
  var cur=state.filters.dir;
  if(!cur||rootOf(cur)===cur)return;
  var rec=dirById(dirIdByPath(cur));
  if(rec)loadDir(rec,function(){render();});
}
/* 多根时把根也做成 DIR 树节点；记录放进 DIRS 以复用 dirById/enterDir，
   dir 设为父目录，保证 visibleDirs() 不会把根混进内容区列表。*/
function syncRootRec(r){
  var id=ROOT_IDS[r];if(!id)return null;
  var rec=dirById(id),nf=0,nd=0,i;
  for(i=0;i<F.length;i++){if(F[i].dir===r)nf++;}
  for(i=0;i<DIRS.length;i++){if(DIRS[i].dir===r&&DIRS[i].id!==id)nd++;}
  if(!rec){rec={id:id,path:r,dir:parentOf(r),name:rootLabel(r)};DIRS.push(rec);}
  rec.name=rootLabel(r);rec.n=nf+nd;rec.sub=nd>0?1:0;
  return rec;
}
function visibleDirs(){
  var f=state.filters;
  /* （supersedes 的隐藏口径）：搜索词按目录名参与匹配；type/筛选集是
     "文件维度"，目录没有类型/后缀，保留全部目录供导航（不参与 type/set 过滤）。
     位置 f.dir 仍是导航而非筛选。*/
  return DIRS.filter(function(d){
    if(f.q&&!matchName(d.name,f.q))return false;
    if(f.dir)return d.dir===f.dir;
    return ROOTS.length?ROOTS.indexOf(d.dir)>=0:false;
  }).sort(function(a,b){return cmpStr(a.name,b.name);});
}
function loadDir(d,cb){
  if(LOADED[d.id]){cb&&cb();return;}
  LOADED[d.id]=1;   /* 先置位：并发点击只发一次请求*/
  fetch(BASE+"/ls/"+encodeURIComponent(d.id)).then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){delete LOADED[d.id];toast("目录读取失败");return;}
    (j.files||[]).forEach(function(x){if(fileIdx(x.k)<0){x._lazy=1;F.push(x);}});
    (j.dirs||[]).forEach(function(nd){if(!dirById(nd.id))DIRS.push(nd);});
    state.qv++;                 /* 同上：集合变了，排序缓存必须失效*/
    render();cb&&cb();
  }).catch(function(){delete LOADED[d.id];toast("目录读取失败：无法连接预览服务");});
}
function parentOf(p){var i=String(p||"").lastIndexOf("/");return i>0?p.slice(0,i):"";}
function isExpanded(rec){
  if(Object.prototype.hasOwnProperty.call(EXPANDED,rec.path))return !!EXPANDED[rec.path];
  var cur=state.filters.dir;
  return !!(cur&&cur.indexOf(rec.path+"/")===0);   /* 当前目录的祖先默认展开*/
}
function expandAncestors(path){
  var parts=String(path||"").split("/");
  for(var i=parts.length-1;i>0;i--){var p=parts.slice(0,i).join("/");if(p)EXPANDED[p]=1;}
}
function toggleDir(rec,navigate){
  if(!rec)return;
  if(isExpanded(rec)){EXPANDED[rec.path]=0;render();return;}   /* 再点一次 = 收起*/
  EXPANDED[rec.path]=1;
  if(navigate){enterDir(rec.id);return;}
  if(LOADED[rec.id]){render();return;}
  loadDir(rec,function(){render();});
}
function enterDir(d){var rec=d&&d.id?d:dirById(d);if(!rec)return;
  endCmd();                                  /* 导航即取消未提交的命令*/
  clearSelection();                          /* 旧选择不可见，不随导航带入批量操作*/
  loadDir(rec,function(){state.filters.dir=rec.path;state.page=1;expandAncestors(rec.path);render();});}
function goUp(){
  var cur=state.filters.dir;if(!cur)return;
  endCmd();                                  /* 导航即取消未提交的命令*/
  clearSelection();                          /* 返回上级同样清空隐藏选择*/
  var r=rootOf(cur);
  var parts=cur.split("/");parts.pop();          /* 用 split 而非正则：避免 Python 转义告警*/
  state.filters.dir=(r&&cur!==r)?(parts.join("/")||r):"";
  state.page=1;render();
}
