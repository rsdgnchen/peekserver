window.DS_FILES=__FILES__;
window.DS_ROOTS=__ROOTS__;
window.DS_DIRS=__DIRS__;
window.DS_TOKEN='__TOKEN__';
window.DS_BASE='__BASE__';
window.DS_SERVICE=__SERVICE__;
window.DS_USB_VIEW=__USB_VIEW__;
window.DS_EJECT="__USB_EJECT__";
window.DS_ADMIN_URL=__ADMIN_URL__;
window.DS_UPLOAD=__UPLOAD__;
window.DS_SHOW_HIDDEN=__SHOW_HIDDEN__;
window.DS_ROOT_NAMES=__ROOT_NAMES__;
window.DS_ROOT_IDS=__ROOT_IDS__;
window.DS_ROOT_READONLY=__ROOT_READONLY__;
window.DS_RECV_VIEW=__RECV_VIEW__;
window.DS_RECV_CAP=__RECV_CAP__;
window.DS_RECV_BYTES=__RECV_BYTES__;
window.DS_RECV_FILES=__RECV_FILES__;
window.DS_TRASH_COUNT=__TRASH_COUNT__;
window.DS_TRASH_RETENTION=__TRASH_RETENTION__;
window.DS_TRASH_RETENTION_SRC='__TRASH_RETENTION_SRC__';
window.DS_SHARE_COUNT=__SHARE_COUNT__;
window.DS_HOSTING_COUNT=__HOSTING_COUNT__;
window.DS_HOSTING_CAP=__HOSTING_CAP__;
window.DS_PLUGINS=__PLUGINS__;
window.DS_SHARE_VIEW=__SHARE_VIEW__;
window.DS_HOST_VIEW=__HOST_VIEW__;
window.DS_SHARE_ALLOW_EDIT=__SHARE_ALLOW_EDIT__;
window.DS_SHARE_EDIT_BYTES=__SHARE_EDIT_BYTES__;
window.DS_SHARE_EDIT_CAP=__SHARE_EDIT_CAP__;
window.DS_EDITED_COUNT=__EDITED_COUNT__;
window.DS_SHARE_TTL=__SHARE_TTL__;
window.DS_CSRF='__CSRF__';
window.DS_EPOCH='__EPOCH__';
window.DS_REV=__REV__;
window.DS_WATCH_SIG='__WATCH_SIG__';
window.DS_USER='__USERNAME__';
(function(){
"use strict";
var F=window.DS_FILES||[],ROOTS=window.DS_ROOTS||[];
var BASE=window.DS_BASE||"",SERVICE=!!window.DS_SERVICE,SERVE_UPLOAD=!!window.DS_UPLOAD,ROOT_NAMES=window.DS_ROOT_NAMES||{},ROOT_IDS=window.DS_ROOT_IDS||{};
var USB_VIEW=!!window.DS_USB_VIEW;
var ADMIN_URL=window.DS_ADMIN_URL||"";
var EPOCH=window.DS_EPOCH||"";   /* 0.41.1：索引代数；写请求带上，服务端重建后旧页面返回 409*/
var SERVICE_REV=(window.DS_REV===null||window.DS_REV===undefined||isNaN(Number(window.DS_REV)))?null:Number(window.DS_REV);   /* 索引修订号*/
var TRASH_COUNT=parseInt(window.DS_TRASH_COUNT||"0",10)||0,TRASH_TOTAL=TRASH_COUNT;
var TRASH_MATCHED=0;   /* 服务端分页/搜索*/
var TRASH_RETENTION=parseInt(window.DS_TRASH_RETENTION||"0",10)||0;
/* 来源三态 ui/config/default；CFG 是 config 回退值，reset 用*/
var TRASH_RETENTION_SRC=window.DS_TRASH_RETENTION_SRC||"default";
/* 保留期只看「一段时间」，UI 提供四挡点击循环；config 仍可写任意 0-365*/
var RET_STOPS=[0,30,180,365];
var TRASH_VIEW=false,TRASH_ITEMS=[],CLIP=null;
/* 触屏/无 hover 设备没有 Ctrl+V，需要常驻 paste 按钮；桌面仍可只用快捷键。*/
var TOUCH_UI=!!(window.matchMedia&&window.matchMedia("(hover: none)").matches)||
             (navigator.maxTouchPoints||0)>0;
var SHARE_COUNT=parseInt(window.DS_SHARE_COUNT||"0",10)||0;
var HOSTING_COUNT=parseInt(window.DS_HOSTING_COUNT||"0",10)||0;
var HOSTING_CAP=parseInt(window.DS_HOSTING_CAP||"0",10)||0;
var HOSTING_VIEW=false,HOSTING_ITEMS=[],HOSTING_TOTAL=0;
/* app 插件是独立 origin 的静态服务；主站只登记入口并用 iframe 打开。*/
var PLUGINS=Array.isArray(window.DS_PLUGINS)?window.DS_PLUGINS:[];
var PLUGIN_VIEW="";
function pluginById(id){
  for(var i=0;i<PLUGINS.length;i++){if(PLUGINS[i]&&PLUGINS[i].id===id)return PLUGINS[i];}
  return null;
}
/* static path 插件的 storage bridge。只认当前 iframe 的 contentWindow；
   存储走主壳同源的 /api/plugins/<id>/storage（A2 服务端 SQLite），不再用浏览器 IndexedDB。
   插件仍只拿到 get/getAll/put/delete/clear/batch，不认识 HTTP/CSRF/session。*/
var PLUGIN_BRIDGE=(function(){
  var port=null,pid="",theme="light",launch="";
  function b64ToBlob(b64,type){
    var bin=atob(b64||""),len=bin.length,arr=new Uint8Array(len);
    for(var i=0;i<len;i++)arr[i]=bin.charCodeAt(i);
    return new Blob([arr],{type:type||"application/octet-stream"});
  }
  var BLOB_CHUNK=8*1024*1024;
  function apiUrl(target,suffix){
    return "/api/plugins/"+encodeURIComponent(target)+suffix;
  }
  function fetchJSON(url,opts){
    return fetch(url,opts).then(function(resp){
      return resp.json().catch(function(){return {};}).then(function(j){
        if(!resp.ok||!j||j.success===false){
          var err=new Error((j&&j.error)||("插件请求失败 HTTP "+resp.status));
          err.code=(j&&j.code)||"";err.status=resp.status;throw err;
        }
        return j;
      });
    });
  }
  function uploadHeaders(extra){
    var h={"X-CSRF-Token":window.DS_CSRF||""};
    Object.keys(extra||{}).forEach(function(k){h[k]=extra[k];});
    return h;
  }
  function postBlobOnce(target,blob,type){
    return fetchJSON(apiUrl(target,"/blob"),{
      method:"POST",credentials:"same-origin",
      headers:uploadHeaders({"Content-Type":type}),body:blob
    });
  }
  /* 超过 CHUNK 的 Blob 走分片会话；断线时用 queryOffset 续传。
     测试可用 window.PEEK_BLOB_CHUNK 调小块大小（内部调试钩子，不写文档契约）。*/
  function uploadBlobChunked(target,blob,type,chunk){
    var uid="",off=0,size=blob.size,retries=0;
    function sessionPath(suffix){
      return "/blob/session/"+encodeURIComponent(uid)+(suffix||"");
    }
    function queryOffset(){
      return fetchJSON(apiUrl(target,sessionPath("")),
        {credentials:"same-origin",cache:"no-store"}
      ).then(function(j){return j.offset;});
    }
    function cancel(){
      return fetch(apiUrl(target,sessionPath("/cancel")),{
        method:"POST",credentials:"same-origin",
        headers:uploadHeaders({"Content-Type":"application/json"}),body:"{}"
      }).catch(function(){});
    }
    function send(start){
      var end=Math.min(size,start+chunk)-1;
      return fetchJSON(apiUrl(target,sessionPath("")),{
        method:"POST",credentials:"same-origin",
        headers:uploadHeaders({
          "Content-Type":"application/octet-stream",
          "Content-Range":"bytes "+start+"-"+end+"/"+size
        }),
        body:blob.slice(start,end+1)
      }).then(function(j){return j.offset;});
    }
    function loop(){
      if(off>=size){
        return fetchJSON(apiUrl(target,sessionPath("/complete")),{
          method:"POST",credentials:"same-origin",
          headers:uploadHeaders({"Content-Type":"application/json"}),body:"{}"
        });
      }
      return send(off).then(function(next){
        off=next;retries=0;return loop();
      },function(err){
        var retryable=!err.status||err.status>=500;
        if(retryable&&retries++<2){
          return queryOffset().then(function(n){off=n;return loop();});
        }
        if(err.status===409&&err.code==="offset"){
          return queryOffset().then(function(n){off=n;return loop();});
        }
        return cancel().then(function(){throw err;},function(){throw err;});
      });
    }
    return fetchJSON(apiUrl(target,"/blob/session"),{
      method:"POST",credentials:"same-origin",
      headers:uploadHeaders({"Content-Type":"application/json"}),
      body:JSON.stringify({size:size,type:type})
    }).then(function(j){
      uid=j.upload_id;off=j.offset||0;return loop();
    });
  }
  function uploadBlobAs(target,blob){
    if(!target)return Promise.reject(new Error("bridge not ready"));
    var type=blob.type||"application/octet-stream";
    var chunk=parseInt(window.PEEK_BLOB_CHUNK||"0",10);
    if(!(chunk>0))chunk=BLOB_CHUNK;
    if(blob.size<=chunk)return postBlobOnce(target,blob,type);
    return uploadBlobChunked(target,blob,type,chunk);
  }
  function uploadBlob(blob){return uploadBlobAs(pid,blob);}
  function encodeFor(target,v){
    if(v instanceof Blob){
      /* 大附件不再 base64 内嵌；先上传 blob，值里只留引用。*/
      return uploadBlobAs(target,v).then(function(j){
        return {__peek_blob_ref__:{id:j.id,type:j.type||v.type||"application/octet-stream",
                                   size:j.size}};
      });
    }
    if(Array.isArray(v)){
      return Promise.all(v.map(function(x){return encodeFor(target,x);}));
    }
    if(v&&typeof v==="object"){
      var ks=Object.keys(v);
      return Promise.all(ks.map(function(k){
        return encodeFor(target,v[k]);
      })).then(function(vals){
        var out={};ks.forEach(function(k,i){out[k]=vals[i];});return out;
      });
    }
    return Promise.resolve(v);
  }
  function encode(v){return encodeFor(pid,v);}
  function decodeAsync(v){
    if(v&&typeof v==="object"){
      if(v.__peek_blob_ref__&&typeof v.__peek_blob_ref__==="object"){
        var ref=v.__peek_blob_ref__;
        if(!ref.id)return Promise.reject(new Error("blob 引用无效"));
        return fetch("/api/plugins/"+encodeURIComponent(pid)+"/blob/"
                     +encodeURIComponent(ref.id),
                     {credentials:"same-origin",cache:"no-store"}).then(function(resp){
          if(!resp.ok)throw new Error("blob 读取失败 HTTP "+resp.status);
          return resp.blob();
        }).then(function(b){
          return new Blob([b],{type:ref.type||b.type||"application/octet-stream"});
        });
      }
      if(v.__peek_blob__&&typeof v.__peek_blob__==="object"){
        return Promise.resolve(b64ToBlob(v.__peek_blob__.b64,v.__peek_blob__.type));
      }
      if(Array.isArray(v))return Promise.all(v.map(decodeAsync));
      var ks=Object.keys(v);
      return Promise.all(ks.map(function(k){return decodeAsync(v[k]);}))
        .then(function(vals){
          var out={};ks.forEach(function(k,i){out[k]=vals[i];});return out;
        });
    }
    return Promise.resolve(v);
  }
  function apiFor(target,op,args){
    if(!target)return Promise.reject(new Error("bridge not ready"));
    var body={op:op};
    Object.keys(args||{}).forEach(function(k){body[k]=args[k];});
    return fetchJSON(apiUrl(target,"/storage"),{
      method:"POST",credentials:"same-origin",
      headers:{"Content-Type":"application/json",
               "X-CSRF-Token":window.DS_CSRF||""},
      body:JSON.stringify(body)
    });
  }
  function api(op,args){return apiFor(pid,op,args);}
  function keyOf(a){
    return a.key!==undefined?a.key:(a.value&&a.value.id);
  }
  function prepBatch(op){
    if(!op||!op.op||!op.store)return Promise.reject(new Error("bad batch op"));
    if(op.op==="put"){
      var key=keyOf(op);
      if(key===undefined||key===null)return Promise.reject(new Error("missing key"));
      return encode(op.value===undefined?null:op.value).then(function(v){
        return {op:"put",store:op.store,key:key,value:v};
      });
    }
    if(op.op==="delete"){
      if(op.key===undefined||op.key===null)return Promise.reject(new Error("missing key"));
      return Promise.resolve({op:"delete",store:op.store,key:op.key});
    }
    if(op.op==="clear")return Promise.resolve({op:"clear",store:op.store});
    return Promise.reject(new Error("unknown op"));
  }
  function getAllPages(store){
    var out=[];
    function page(cursor){
      var args={store:store,limit:50};
      if(cursor)args.cursor=cursor;
      return api("getAll",args).then(function(j){
        var vs=j.values||[];
        for(var i=0;i<vs.length;i++)out.push(vs[i]);
        return j.next?page(j.next):Promise.all(out.map(decodeAsync));
      });
    }
    return page("");
  }
  function handle(m){
    var a=m.args||{};
    switch(m.op){
      case "get":
        return api("get",{store:a.store,key:a.key}).then(function(j){
          return j.found?decodeAsync(j.value):undefined;
        });
      case "getAll":
        /* 服务端按 key 游标分页；插件侧 getAll 接口不变。*/
        return getAllPages(a.store);
      case "put":{
        var key=keyOf(a);
        if(key===undefined||key===null)return Promise.reject(new Error("missing key"));
        return encode(a.value===undefined?null:a.value).then(function(v){
          return api("put",{store:a.store,key:key,value:v});
        }).then(function(){return undefined;});
      }
      case "delete":
        return api("delete",{store:a.store,key:a.key}).then(function(){return undefined;});
      case "clear":
        return api("clear",{store:a.store}).then(function(){return undefined;});
      case "batch":
        if(!Array.isArray(a.ops)||a.ops.length>1000){
          return Promise.reject(new Error("bad batch"));
        }
        return Promise.all(a.ops.map(prepBatch)).then(function(ops){
          return api("batch",{ops:ops});
        }).then(function(){return undefined;});
      default:return Promise.reject(new Error("unknown op"));
    }
  }
  function onMessage(ev){
    var m=ev.data;
    if(!m||m.t!=="req")return;
    var id=m.id;
    Promise.resolve().then(function(){return handle(m);}).then(function(value){
      if(port)port.postMessage({t:"res",id:id,ok:true,value:value});
    },function(err){
      if(port)port.postMessage({t:"res",id:id,ok:false,error:String(err&&err.message||err)});
    });
  }
  function setTheme(next){
    theme=next==="dark"?"dark":"light";
    if(port){try{port.postMessage({t:"theme",theme:theme});}catch(e){}}
    pushAccent();
  }
  /* 只推当前主题下已解析的 accent 值；插件自己用 color-mix 推导 surface。*/
  function accentPayload(){
    var cs=getComputedStyle(document.documentElement);
    return {name:document.documentElement.dataset.accent||"green",
            accent:(cs.getPropertyValue("--color-accent")||"").trim()};
  }
  function pushAccent(){
    if(!port)return;
    /* 强制一次样式重算，确保 dataset.accent 刚落时读到的是新值。*/
    void document.documentElement.offsetWidth;
    var a=accentPayload();
    if(!a.accent)return;
    try{port.postMessage({t:"accent",accent:a.accent,name:a.name});}catch(e){}
  }
  function accept(ev,pluginId){
    if(!ev.data||ev.data.peek!==1||ev.data.kind!=="hello")return false;
    /* hello 必须带回本次 iframe URL 的 launch nonce；第三方文档被导航进来
       后拿不到 nonce，不能接管 bridge。*/
    if(!launch||ev.data.launch!==launch)return false;
    /* 每个插件视图只接受一次 hello。*/
    if(port)return false;
    reset();
    pid=pluginId;
    var ch=new MessageChannel();
    port=ch.port1;port.onmessage=onMessage;
    ev.source.postMessage({peek:1,kind:"ready"},"*",[ch.port2]);
    setTheme(document.documentElement.dataset.theme);
    return true;
  }
  function reset(){
    if(port){try{port.close();}catch(e){}}
    port=null;pid="";launch="";
  }
  function setLaunch(nonce){
    launch=nonce||"";
  }
  return {accept:accept,reset:reset,setTheme:setTheme,setAccent:pushAccent,
          setLaunch:setLaunch,apiFor:apiFor,uploadBlobAs:uploadBlobAs,
          encodeFor:encodeFor};
})();
window.addEventListener("message",function(e){
  var p=pluginById(PLUGIN_VIEW),fr=$("pluginFrame");
  if(!p||p.origin_kind!=="path"||!fr||e.source!==fr.contentWindow)return;
  PLUGIN_BRIDGE.accept(e,p.id);
});
/* 任何入口改 data-accent 都推给已打开的插件；不依赖命令层实现。*/
(function(){
  if(typeof MutationObserver==="undefined")return;
  var last=document.documentElement.dataset.accent||"";
  new MutationObserver(function(){
    var cur=document.documentElement.dataset.accent||"";
    if(cur===last)return;
    last=cur;
    /* 下一拍再读 computed accent，避免拿到切换前的值（rAF 在后台页会被节流）。*/
    setTimeout(function(){
      if(typeof PLUGIN_BRIDGE!=="undefined"&&PLUGIN_BRIDGE.setAccent)
        PLUGIN_BRIDGE.setAccent();
    },0);
  }).observe(document.documentElement,{attributes:true,attributeFilter:["data-accent"]});
})();
var SHARES_VIEW=false,SHARE_ITEMS=[],SHARE_PICK=[],SHARE_MADE=null,SHARE_BUSY=false;
var SHARE_VIEW=!!window.DS_SHARE_VIEW,SHARE_TTL=parseInt(window.DS_SHARE_TTL||"0",10)||0;
var HOST_VIEW=!!window.DS_HOST_VIEW;
var ROOT_RO=window.DS_ROOT_READONLY||{};
var RECV_VIEW=!!window.DS_RECV_VIEW,RECV_CAP=parseInt(window.DS_RECV_CAP||"0",10)||0;
var RECV_BYTES=parseInt(window.DS_RECV_BYTES||"0",10)||0,RECV_FILES=parseInt(window.DS_RECV_FILES||"0",10)||0;
var RECV_SEQ=0;
var SHARE_ALLOW_EDIT=!!window.DS_SHARE_ALLOW_EDIT;
var SHARE_EDIT_BYTES=parseInt(window.DS_SHARE_EDIT_BYTES||"0",10)||0;
var SHARE_EDIT_CAP=parseInt(window.DS_SHARE_EDIT_CAP||"0",10)||0;
var EDITED_VIEW=false,EDITED_COUNT=parseInt(window.DS_EDITED_COUNT||"0",10)||0,EDITED_ITEMS=[];
/* SYSTEM 与 DIR 共用树形交互；shares 下的 edited 默认展开（保留旧入口可见性）。*/
var SYS_OPEN={shares:1};
/* 创建分享的命令行状态（与接收页的 SHARE_TTL/ALLOW_REVOKE 分开命名）*/
var SHARE_TTLS=[3600,21600,86400,604800];
/* CLI 与 Web 统一短单位 1h/6h/24h/7d（不再用 hours/days 全称）*/
var SHARE_TTL_SHORT={3600:"1h",21600:"6h",86400:"24h",604800:"7d"};
function shareTtlLabel(ttl){return SHARE_TTL_SHORT[ttl]||"24h";}
var MAKE_TTL=86400,MAKE_EDIT_LIMIT=0;
var MAKE_MODE="send",MAKE_TARGET=null,MAKE_SIZE_GB=8,MAKE_SPEED_MB=0;
var CSRF=window.DS_CSRF||"",USER=window.DS_USER||"",SHOW_HIDDEN=!!window.DS_SHOW_HIDDEN;
/* 目录导航：DIRS 是服务端**已发布**的目录条目（含 id 与直接子项数），
   LOADED 记录哪些目录的子项已拉取过；更深层用 `/<token>/ls/<id>` 按需拉。*/
var DIRS=window.DS_DIRS||[],LOADED={};
var $=function(id){return document.getElementById(id);};
function rootLabel(r){return ROOT_NAMES[r]||("~/"+((r||"").split("/").pop()||r||""));}
function disp(p){for(var i=0;i<ROOTS.length;i++){var r=ROOTS[i];
  if(p===r)return ROOT_NAMES[r]||r;
  if(p&&p.indexOf(r+"/")===0)return (ROOT_NAMES[r]||r)+p.slice(r.length);}return p||"";}
/* Web 命令里的路径只显示“根名/相对路径”，不暴露根的上级目录；空格等走 shell 引号*/
function shellArg(s){s=String(s==null?"":s);
  if(/^[A-Za-z0-9_@%+=:,./-]+$/.test(s))return s;
  return "'"+s.replace(/'/g,"'\\''")+"'";}
if(SERVICE){var _ttl=$("ttl");if(_ttl)_ttl.style.display="none";}
if(!SERVICE){var _ub=$("uploadBtn");if(_ub)_ub.style.display="none";}
var LS={view:"ds-preview-mode",sort:"ds-preview-sort",theme:"peek-theme",size:"ds-preview-size",side:"ds-preview-side"};
var TYPES=[["","all"],["img","image"],["txt","text"],["html","html"],["video","video"],
  ["audio","audio"],["disk","disk"],["other","other"]];
var SORT_DEFAULT={name:"asc",type:"asc",size:"desc",mtime:"desc"};
var UP={busy:false,queue:[],idx:0,xhr:null,loaded:0,total:0,speed:0,lastT:0,lastB:0,timer:null,dir:"",strategy:null,oneStrategy:null,waiting:false,ok:0,skip:0,recv:false,folder:false,batch:false,note:""};
var BATCH=null;   /* 文件夹整批预检后的冲突策略等待态*/
var ZIP={busy:false};   /* 文件夹打包的 busy 状态（不确定动画，无百分比）*/
/* 移动/复制的轻量操作态。busy 立即设置，visible 延迟 150ms 才显示，避免同盘快路径闪烁。*/
var MOV={busy:false,visible:false,ctrl:null,timer:null,label:"moving",n:0,
         job:null,poll:null,kind:null,total:0,done:0,resumed:false};
/* 左侧 DIR 树的展开状态（path -> 0/1）。未显式设置时，当前目录的祖先默认展开。*/
var EXPANDED={};
var SETS=[],FILTER_SETS_MAX=8;   /* 自定义筛选集*/
var state={view:"list",sort:{key:"name",dir:"asc"},filters:{q:"",type:"",dir:"",set:""},
           page:1,pageSize:100,selected:{},selectedDirs:{},qv:0};   /* qv：排序缓存失效*/
var PAGE_SIZES=[100,300,500,1000];   /* 每页条数循环；50 退役*/
function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&;"}[c];});}
function typeName(t){return t==="img"?"image":(t==="txt"?"text":(t==="html"?"html":
  (t==="video"?"video":(t==="audio"?"audio":(t==="disk"?"disk":"other")))));}
function fmt(b){b=b||0;if(b<1024)return b+"B";var u=["K","M","G","T"],i=-1;
  do{b/=1024;i++;}while(b>=1024&&i<u.length-1);return (b<10?b.toFixed(1):Math.round(b))+u[i];}
function fmtRel(mt){if(!mt)return "—";var d=Date.now()/1000-mt;if(d<60)return "now";
  if(d<3600)return Math.floor(d/60)+"m";if(d<86400)return Math.floor(d/3600)+"h";
  if(d<86400*30)return Math.floor(d/86400)+"d";return Math.floor(d/86400/30)+"mo";}
function pad(x){return (x<10?"0":"")+x;}
function fmtTime(mt){if(!mt)return "";var d=new Date(mt*1000);
  return d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate())+" "+pad(d.getHours())+":"+pad(d.getMinutes());}
function fileIdx(k){for(var i=0;i<F.length;i++){if(F[i].k===k)return i;}return -1;}
function byKey(k){var i=fileIdx(k);return i<0?null:F[i];}
function nKeys(o){return Object.keys(o).length;}
function lsGet(k){try{return localStorage.getItem(k);}catch(e){return null;}}
function lsSet(k,v){try{localStorage.setItem(k,v);}catch(e){}}
function toast(m){var t=$("toast");t.textContent=m;t.classList.add("show");clearTimeout(toast._t);
  toast._t=setTimeout(function(){t.classList.remove("show");},2400);}
function el(tag,cls,txt){var e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e;}
/* 预览形态（灯箱 iframe 内是**用户自己的文档**）的根滚动条：同源时注入同款样式*/
var SB_CSS="__SB_CSS__";
__SB_JS__
