/* ---------- Markdown：CommonMark 子集，程序化 DOM，无原始 HTML ----------
   覆盖：标题/段落/强调/删除线/行内代码/围栏代码/引用/有序无序嵌套列表/任务列表/
   GFM 表格/hr/链接/图片/自动链接；不做公式/高亮/脚注/原始 HTML。
   安全：所有节点 createElement/textContent；URL 只允许 http(s)/mailto/相对路径，
   javascript:/data:/协议相对一律丢弃；相对图片按 `rb`（raw 基址）解析。*/
var MD_MAX=1024*1024;

/* Markdown 内联解析的 O(n²) 收敛。不可信 md 可含大量未闭合 `[`/
   反引号，旧实现每个 `[` 都向段尾重扫配对 `]`、每个反引号都重数 run，1 MiB 级可
   卡死预览标签页。这里两层处理：
   ① `_mdBracketIndex`/`_mdBacktickIndex` 每段内联文本只预扫描一次，`_mdLinkAt`/
      `_mdRefAt`/行内代码改查表 O(1)；索引只加速，输出与旧逐字符扫描逐字节一致。
   ② `_mdSpend` 是兜底工作量预算：其余扫描（链接目标括号、强调、自动链接、引用
      标签归一化）仍可能按段长重复，累计扫描字符超预算即抛 mdOver；`_lbRender`
      捕获后降级为 textContent 纯文本并 toast，绝不执行 HTML。*/
var _MD_WORK=0,_MD_BUDGET=4000000;
function _mdSpend(n){
  _MD_WORK+=n;
  if(_MD_WORK>_MD_BUDGET){
    var err=new Error("markdown work budget exceeded");
    err.mdOver=true;throw err;
  }
}
function _mdFind(text,needle,from){       /* indexOf + 计费：扫描工作量进预算*/
  var p=text.indexOf(needle,from);
  _mdSpend(p<0?text.length-from:p-from+needle.length);
  return p;
}
/* `[`→`]` 配对表：m[i] 存匹配 `]` 的下标+1（0=未闭合）。语义与旧扫描一致：
   `\` 跳过下一个字符，方括号按深度配对（栈的 LIFO 结果即从该 `[` 起深度归零处）。*/
function _mdBracketIndex(text){
  var n=text.length,m=new Int32Array(n),st=[],j;
  for(j=0;j<n;j++){
    var c=text.charAt(j);
    if(c==="\\"){j++;continue;}
    if(c==="[")st.push(j);
    else if(c==="]"&&st.length)m[st.pop()]=j+1;
  }
  return m;
}
/* 反引号 run 索引：起点/长度 + 区间最大值的段树，用来 O(log R) 查“之后第一个长度
   ≥ n 的 run”。旧实现用 indexOf(n 个反引号) 从每个反引号位置重扫，是全函数热点。*/
function _mdBacktickIndex(text){
  var n=text.length,st=[],ln=[],i=0,j;
  while(i<n){
    i=text.indexOf("`",i);
    if(i<0)break;
    j=i+1;
    while(j<n&&text.charAt(j)==="`")j++;
    st.push(i);ln.push(j-i);i=j;
  }
  var R=st.length,sz=1,k;
  while(sz<R)sz<<=1;
  var tree=new Int32Array(sz*2);
  for(k=0;k<R;k++)tree[sz+k]=ln[k];
  for(k=sz-1;k>0;k--)tree[k]=tree[k*2]>tree[k*2+1]?tree[k*2]:tree[k*2+1];
  var suf=new Int32Array(R+1);            /* suf[k]=k..R-1 的最大 run 长度，快速判无解*/
  for(k=R-1;k>=0;k--)suf[k]=ln[k]>suf[k+1]?ln[k]:suf[k+1];
  return {st:st,ln:ln,R:R,sz:sz,tree:tree,suf:suf};
}
function _mdRunSearch(b,node,nl,nr,ql,thr){
  if(nr<=ql||b.tree[node]<thr)return -1;
  if(nr-nl===1)return nl<b.R?nl:-1;
  var mid=(nl+nr)>>1,p=_mdRunSearch(b,node*2,nl,mid,ql,thr);
  return p>=0?p:_mdRunSearch(b,node*2+1,mid,nr,ql,thr);
}
function _mdNextRun(b,ql,thr){
  if(ql>=b.R||b.suf[ql]<thr)return -1;
  return _mdRunSearch(b,1,0,b.sz,ql,thr);
}
function _mdDecode(s){
  return String(s==null?"":s)
    .replace(/&(amp|lt|gt|quot||nbsp);/g,function(m,k){
      return {"amp":"&","lt":"<","gt":">","quot":"\"","":"'","nbsp":"\u00a0"}[k]||m;})
    .replace(/&#x([0-9a-f]+);/gi,function(m,n){
      try{return String.fromCodePoint(parseInt(n,16));}catch(e){return m;}})
    .replace(/&#(\d+);/g,function(m,n){
      try{return String.fromCodePoint(parseInt(n,10));}catch(e){return m;}});
}
function _mdUrl(raw,base){
  var u=String(raw==null?"":raw).trim();
  /* 浏览器 URL 解析会剥掉 tab/换行；先剔控制字符，防止 java\tscript: 绕过白名单。*/
  u=u.replace(/[\u0000-\u001F\u007F]/g,"");
  if(!u)return null;
  if(u.slice(0,2)==="//")return null;
  if(/^[a-z][a-z0-9+.-]*:/i.test(u))return /^(https?|mailto):/i.test(u)?u:null;
  if(u.charAt(0)==="#")return u;
  if(u.charAt(0)==="/")return u;
  if(!base)return u;
  try{var a=document.createElement("a");a.href=base+u;return a.getAttribute("href");}
  catch(e){return null;}
}
function _mdLinkAt(text,i,ix){
  if(text.charAt(i)!=="[")return null;
  /* 配对 `]` 直接查预扫描表，不再从 i 扫到段尾（未闭合 `[` 时旧版 O(n²)）。*/
  var j=(ix&&ix.br?ix.br[i]:0)-1;
  if(j<0)return null;
  if(text.charAt(j+1)!=="(")return null;
  var from=j+2,k=from,depth2=0,end=-1,quote="";
  for(;k<text.length;k++){
    var ch=text.charAt(k);
    if(ch==="\\"){k++;continue;}
    if(quote){if(ch===quote)quote="";continue;}
    if(ch==="\""||ch==="'"){quote=ch;continue;}
    if(ch==="(")depth2++;
    else if(ch===")"){if(depth2===0){end=k;break;}depth2--;}
  }
  _mdSpend(k-from);                       /* 链接目标的括号扫描仍可能很长，计费*/
  if(end<0)return null;
  var inner=text.slice(from,end).trim(),url=inner,title=null;
  var m=inner.match(/^(\S+)(?:\s+["'](.*)["'])?$/);
  if(m){url=m[1];title=m[2]||null;}
  return {label:text.slice(i+1,j),url:url,title:title,end:end+1};
}

/* Markdown P1/P2——脚注、引用式链接、语言角标、轻量高亮。全部 DOM/textContent。*/
var _MD_REFS={},_MD_REFS_ANY=false,_MD_FOOT={},_MD_FOOT_ORDER=[];
function _mdKey(s){return String(s==null?"":s).trim().toLowerCase().replace(/\s+/g," ");}
function _mdFootNum(key){
  var f=_MD_FOOT[key];if(!f)return 0;
  if(!f.num){f.num=_MD_FOOT_ORDER.length+1;_MD_FOOT_ORDER.push(key);}
  return f.num;
}
function _mdRefAt(text,i,ix){
  if(text.charAt(i)!=="[")return null;
  /* 全文没有任何引用定义时直接失败——否则每个已闭合 `[` 都要对大段 label
     做 trim/lowercase 归一化，平衡嵌套方括号会再次 O(n²)。*/
  if(!_MD_REFS_ANY)return null;
  var j=(ix&&ix.br?ix.br[i]:0)-1;
  if(j<0)return null;
  var label=text.slice(i+1,j),key=_mdKey(label),end=j+1,ref=null;
  _mdSpend(j-i+1);                        /* label 归一化按步计费*/
  if(text.charAt(end)==="["){
    var close=_mdFind(text,"]",end+1);
    if(close<0)return null;
    var id=_mdKey(text.slice(end+1,close))||key;
    ref=_MD_REFS[id];end=close+1;
  }else{ref=_MD_REFS[key];}
  if(!ref)return null;
  return {label:label,url:ref.url,title:ref.title,end:end};
}
function _mdPrepare(lines){
  var out=[];
  for(var i=0;i<lines.length;i++){
    var line=lines[i];
    var fm=line.match(/^ {0,3}\[\^([^\]]+)\]:\s?(.*)$/);
    if(fm){
      var key=_mdKey(fm[1]),body=[fm[2]||""];
      i++;
      while(i<lines.length&&/^(?: {4,}|\t)/.test(lines[i])){
        body.push(lines[i].replace(/^(?: {4,}|\t)/,""));i++;
      }
      i--;
      if(key&&!_MD_FOOT[key])
        _MD_FOOT[key]={text:body.join("\n").replace(/\s+$/,""),num:0,refs:0};
      out.push("");continue;
    }
    var rm=line.match(/^ {0,3}\[([^\]^][^\]]*)\]:\s*(\S+)(?:\s+["'(](.*)["')])?\s*$/);
    if(rm){
      var rk=_mdKey(rm[1]);
      if(rk&&!_MD_REFS[rk]){_MD_REFS[rk]={url:rm[2],title:rm[3]||null};_MD_REFS_ANY=true;}
      out.push("");continue;
    }
    out.push(line);
  }
  return out;
}
var _MD_LANG={
  js:{kw:"var let const function return if else for while do switch case break continue new class extends super this try catch finally throw typeof instanceof in of delete void yield async await import export from default static get set true false null undefined",lc:"//",bc:"/*"},
  py:{kw:"def class return if elif else for while in not and or is None True False import from as try except finally raise with lambda pass break continue global nonlocal yield assert del async await",lc:"#"},
  sh:{kw:"if then else elif fi for while until do done case esac function in export local return break continue echo cd set unset source",lc:"#"},
  json:{kw:"true false null"},
  css:{kw:"",bc:"/*"},
  html:{kw:""}
};
function _mdLangOf(raw){
  var l=String(raw||"").toLowerCase().replace(/^language-/,"").split(/[\s,]/)[0];
  if(/^(js|javascript|mjs|cjs|jsx|ts|typescript|tsx)$/.test(l))return "js";
  if(/^(py|python)$/.test(l))return "py";
  if(/^(sh|bash|shell|zsh)$/.test(l))return "sh";
  if(/^json$/.test(l))return "json";
  if(/^(css|scss|less)$/.test(l))return "css";
  if(/^(html|htm|xml|svg)$/.test(l))return "html";
  return "";
}
function _mdTok(cls,text){var s=document.createElement("span");s.className="tok-"+cls;s.textContent=text;return s;}
function _mdHighlight(text,rawLang){
  var lang=_mdLangOf(rawLang);if(!lang)return null;
  if(text.length>200000||text.split("\n").length>3000)return null;
  var cfg=_MD_LANG[lang],kw=cfg.kw?(" "+cfg.kw+" "):"";
  var frag=document.createDocumentFragment(),i=0,buf="";
  function flush(){if(buf){frag.appendChild(document.createTextNode(buf));buf="";}}
  function push(cls,str){flush();frag.appendChild(_mdTok(cls,str));}
  while(i<text.length){
    var c=text.charAt(i);
    if(lang==="html"&&text.slice(i,i+4)==="<!--"){
      var hc=text.indexOf("-->",i+4);hc=hc<0?text.length:hc+3;push("c",text.slice(i,hc));i=hc;continue;
    }
    if(cfg.lc&&text.slice(i,i+cfg.lc.length)===cfg.lc){
      var le=text.indexOf("\n",i);le=le<0?text.length:le;push("c",text.slice(i,le));i=le;continue;
    }
    if(cfg.bc&&text.slice(i,i+2)===cfg.bc){
      var be=text.indexOf("*/",i+2);be=be<0?text.length:be+2;push("c",text.slice(i,be));i=be;continue;
    }
    if(c==='"'||c==="'"||(lang==="js"&&c==="`")){
      var q=c,j=i+1;
      while(j<text.length){var ch=text.charAt(j);
        if(ch==="\\"){j+=2;continue;}
        if(ch===q){j++;break;}
        j++;
      }
      push("s",text.slice(i,j));i=j;continue;
    }
    if(lang==="html"&&c==="<"){
      var gt=text.indexOf(">",i+1);
      if(gt>i){push("t",text.slice(i,gt+1));i=gt+1;continue;}
    }
    if(/[0-9]/.test(c)){
      var nm=text.slice(i).match(/^(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/);
      if(nm){push("n",nm[0]);i+=nm[0].length;continue;}
    }
    if(/[A-Za-z_$]/.test(c)){
      var id=text.slice(i).match(/^[A-Za-z_$][\w$]*/)[0];
      var after=text.slice(i+id.length);
      if(kw&&kw.indexOf(" "+id+" ")>=0)push("k",id);
      else if((lang==="css"||lang==="html")&&/^\s*:/.test(after))push("p",id);
      else if(lang==="js"&&/^\s*\(/.test(after))push("f",id);
      else buf+=id;
      i+=id.length;continue;
    }
    if(lang==="css"&&c==="@"){
      var at=text.slice(i).match(/^@[A-Za-z-]+/);
      if(at){push("k",at[0]);i+=at[0].length;continue;}
    }
    buf+=c;i++;
  }
  flush();return frag;
}
function _mdAppendFootnotes(root,base){
  var keys=_MD_FOOT_ORDER.slice();
  Object.keys(_MD_FOOT).forEach(function(k){if(keys.indexOf(k)<0)keys.push(k);});
  if(!keys.length)return;
  var sec=document.createElement("section");sec.className="md-footnotes";
  sec.appendChild(document.createElement("hr"));
  var ol=document.createElement("ol");
  keys.forEach(function(k){
    var num=_mdFootNum(k),li=document.createElement("li");
    li.id="fn-"+num;
    li.appendChild(_mdInline(_MD_FOOT[k].text,base));
    var back=document.createElement("a");back.className="fn-back";
    back.href="#fnref-"+num;back.textContent="↩";
    li.appendChild(document.createTextNode(" "));li.appendChild(back);
    ol.appendChild(li);
  });
  sec.appendChild(ol);root.appendChild(sec);
}

function _mdInline(text,base){
  var frag=document.createDocumentFragment(),buf="",i=0,ix=null,btRun=-1,spent=0;
  function flush(){if(buf){frag.appendChild(document.createTextNode(_mdDecode(buf)));buf="";}}
  /* 按需建索引（纯文本段落不分配）；同一段内所有查表共用一份。
     没有 `]` 时任何 `[` 都不可能配对，跳过配对表（1 MiB 全是 `[` 的恶意文本省 4 MB/一次扫描）。*/
  function mdIx(){
    if(!ix){
      ix={br:null,bt:null};
      if(text.indexOf("[")>=0&&text.indexOf("]")>=0)ix.br=_mdBracketIndex(text);
      if(text.indexOf("`")>=0)ix.bt=_mdBacktickIndex(text);
    }
    return ix;
  }
  function btRunAt(pos){                  /* pos 单调递增 → 游标只前进，总计 O(run 数)*/
    var b=ix.bt;
    while(btRun+1<b.R&&b.st[btRun+1]<=pos)btRun++;
    if(btRun>=0&&pos<b.st[btRun]+b.ln[btRun])return btRun;
    return -1;
  }
  while(i<text.length){
    /* 预算兜底（本地累计，每 1024 步同步一次，避免每字符写全局/函数调用开销）。*/
    spent++;
    if((spent&1023)===0){_mdSpend(spent);spent=0;}
    var c=text.charAt(i);
    if(c==="\\"&&i+1<text.length&&/[\\`*_{}\[\]()#+\-.!>~|]/.test(text.charAt(i+1))){
      buf+=text.charAt(i+1);i+=2;continue;
    }
    if(c==="["&&text.charAt(i+1)==="^"){
      var fend=_mdFind(text,"]",i+2);
      if(fend>i+2){
        var fkey=_mdKey(text.slice(i+2,fend));
        if(_MD_FOOT[fkey]){
          var fnum=_mdFootNum(fkey),first=(_MD_FOOT[fkey].refs||0)===0;
          _MD_FOOT[fkey].refs=(_MD_FOOT[fkey].refs||0)+1;
          flush();var sup=document.createElement("sup");sup.className="fnref";
          var fa=document.createElement("a");fa.href="#fn-"+fnum;fa.textContent="["+fnum+"]";
          if(first)fa.id="fnref-"+fnum;
          sup.appendChild(fa);frag.appendChild(sup);i=fend+1;continue;
        }
      }
    }
    if(c==="`"){
      mdIx();
      var btr=btRunAt(i);
      if(btr<0){buf+=c;i++;continue;}
      var bt=ix.bt,n=bt.ln[btr]-(i-bt.st[btr]);
      var btNext=_mdNextRun(bt,btr+1,n);  /* 旧版每个反引号都 indexOf 重扫*/
      if(btNext>=0){
        var btClose=bt.st[btNext];
        flush();var code=document.createElement("code");
        code.textContent=_mdDecode(text.slice(i+n,btClose).replace(/\n/g," "));
        frag.appendChild(code);i=btClose+n;continue;
      }
    }
    if(c==="!"&&text.charAt(i+1)==="["){
      mdIx();
      var pic=_mdLinkAt(text,i+1,ix);if(!pic)pic=_mdRefAt(text,i+1,ix);
      if(pic){
        flush();var pu=_mdUrl(pic.url,base);
        if(pu){
          var im=document.createElement("img");im.src=pu;
          im.alt=_mdDecode(pic.label.replace(/[*_~`]/g,""));
          im.loading="lazy";im.setAttribute("referrerpolicy","no-referrer");
          if(pic.title)im.title=_mdDecode(pic.title);
          frag.appendChild(im);
        }else{frag.appendChild(document.createTextNode(_mdDecode(pic.label)));}
        i=pic.end;continue;
      }
    }
    if(c==="["){
      mdIx();
      var lk=_mdLinkAt(text,i,ix);if(!lk)lk=_mdRefAt(text,i,ix);
      if(lk){
        flush();var href=_mdUrl(lk.url,base);
        if(href){
          var a=document.createElement("a");a.href=href;a.target="_blank";
          a.rel="noopener noreferrer";if(lk.title)a.title=_mdDecode(lk.title);
          a.appendChild(_mdInline(lk.label,base));frag.appendChild(a);
        }else{frag.appendChild(_mdInline(lk.label,base));}
        i=lk.end;continue;
      }
    }
    if(c==="<"){
      var gt=_mdFind(text,">",i+1);
      if(gt>i){
        var inner=text.slice(i+1,gt);
        if(/^(https?:\/\/|mailto:)/i.test(inner)){
          flush();var a2=document.createElement("a");a2.href=inner;a2.textContent=inner;
          a2.target="_blank";a2.rel="noopener noreferrer";frag.appendChild(a2);
          i=gt+1;continue;
        }
      }
    }
    if(c==="*"||c==="_"||c==="~"){
      var mark=c;
      if(c==="~"){
        if(text.charAt(i+1)!=="~"){buf+=c;i++;continue;}mark="~~";
      }else if(text.charAt(i+1)===c){mark=c+c;}
      var close2=_mdFind(text,mark,i+mark.length);
      while(close2>=0&&text.charAt(close2-1)==="\\")close2=_mdFind(text,mark,close2+mark.length);
      if(close2>i+mark.length){
        flush();var e=document.createElement(mark==="~~"?"del":(mark.length===2?"strong":"em"));
        e.appendChild(_mdInline(text.slice(i+mark.length,close2),base));frag.appendChild(e);
        i=close2+mark.length;continue;
      }
    }
    if(c==="\n"){
      var hard=/  $/.test(buf)||/\\$/.test(buf);
      if(hard){
        buf=buf.replace(/ {2}$/,"").replace(/\\$/,"");
        flush();frag.appendChild(document.createElement("br"));
      }else{buf+=" ";}
      i++;continue;
    }
    buf+=c;i++;
  }
  if(spent)_mdSpend(spent);
  flush();return frag;
}
function _mdSplitRow(line){
  var s=String(line==null?"":line).trim();
  if(s.charAt(0)==="|")s=s.slice(1);
  if(s.charAt(s.length-1)==="|")s=s.slice(0,-1);
  var out=[],cur="",esc=false;
  for(var i=0;i<s.length;i++){
    var c=s.charAt(i);
    if(esc){cur+=c;esc=false;continue;}
    if(c==="\\"){esc=true;continue;}
    if(c==="|"){out.push(cur.trim());cur="";continue;}
    cur+=c;
  }
  out.push(cur.trim());return out;
}
function _mdTableStart(lines,i){
  if(i+1>=lines.length)return false;
  var head=_mdSplitRow(lines[i]),sep=_mdSplitRow(lines[i+1]);
  if(!head.length||head.length!==sep.length)return false;
  return sep.every(function(c){return /^:?-{2,}:?$/.test(c);});
}
function _mdTable(lines,i,parent,base){
  var head=_mdSplitRow(lines[i]),sep=_mdSplitRow(lines[i+1]);
  var aligns=sep.map(function(c){
    var l=c.charAt(0)===":",r=c.charAt(c.length-1)===":";
    return l&&r?"center":(r?"right":(l?"left":""));
  });
  var wrap=document.createElement("div");wrap.className="md-table";
  var table=document.createElement("table");
  var thead=document.createElement("thead"),tr=document.createElement("tr");
  head.forEach(function(cell,idx){
    var th=document.createElement("th");th.appendChild(_mdInline(cell,base));
    if(aligns[idx])th.style.textAlign=aligns[idx];
    tr.appendChild(th);
  });
  thead.appendChild(tr);table.appendChild(thead);
  var tbody=document.createElement("tbody"),j=i+2;
  while(j<lines.length&&lines[j].trim()!==""&&lines[j].indexOf("|")>=0){
    var cells=_mdSplitRow(lines[j]),tr2=document.createElement("tr");
    head.forEach(function(_c,idx){
      var td=document.createElement("td");td.appendChild(_mdInline(cells[idx]||"",base));
      if(aligns[idx])td.style.textAlign=aligns[idx];tr2.appendChild(td);
    });
    tbody.appendChild(tr2);j++;
  }
  table.appendChild(tbody);wrap.appendChild(table);parent.appendChild(wrap);
  return j;
}
function _mdListMarker(line){
  var m=String(line).match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
  if(!m)return null;
  var indent=m[1].replace(/\t/g,"    ").length;
  return {indent:indent,ordered:/\d/.test(m[2]),
          num:/\d/.test(m[2])?parseInt(m[2],10):null,text:m[3]};
}
function _mdList(lines,i,parent,base){
  var first=_mdListMarker(lines[i]),ordered=first.ordered;
  var list=document.createElement(ordered?"ol":"ul");
  if(ordered&&first.num&&first.num!==1)list.setAttribute("start",String(first.num));
  var baseIndent=first.indent;
  while(i<lines.length){
    var m=_mdListMarker(lines[i]);
    if(!m||m.indent!==baseIndent||m.ordered!==ordered)break;
    var li=document.createElement("li"),text=m.text,checked=null;
    var task=text.match(/^\[([ xX])\]\s+(.*)$/);
    if(task){checked=task[1].toLowerCase()==="x";text=task[2];}
    var cont=[],nested=-1;
    i++;
    while(i<lines.length){
      if(lines[i].trim()==="")break;
      var mm=_mdListMarker(lines[i]);
      if(mm&&mm.indent===baseIndent)break;
      var indent=lines[i].match(/^\s*/)[0].replace(/\t/g,"    ").length;
      if(mm&&mm.indent>baseIndent){nested=i;break;}
      if(indent>baseIndent){cont.push(lines[i].slice(Math.min(lines[i].length,baseIndent+2)));i++;continue;}
      break;
    }
    if(checked!==null){
      var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx md-task";
      cb.disabled=true;cb.checked=checked;
      cb.setAttribute("aria-label",checked?"已完成":"未完成");li.appendChild(cb);
    }
    var body=[text].concat(cont).join("\n");
    if(body)li.appendChild(_mdInline(body,base));
    if(nested>=0)i=_mdList(lines,nested,li,base);
    list.appendChild(li);
    if(i<lines.length&&lines[i].trim()==="")break;
  }
  parent.appendChild(list);return i;
}
function _mdBlockStart(lines,i){
  var line=lines[i];
  if(/^\s*$/.test(line))return true;
  if(/^ {0,3}(`{3,}|~{3,})/.test(line))return true;
  if(/^ {0,3}#{1,6}\s+/.test(line))return true;
  if(/^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line))return true;
  if(/^ {0,3}>/.test(line))return true;
  if(_mdTableStart(lines,i))return true;
  if(_mdListMarker(line))return true;
  return false;
}
function _mdBlocks(lines,start,end,parent,base){
  var i=start;
  while(i<end){
    var line=lines[i];
    if(/^\s*$/.test(line)){i++;continue;}
    var fence=line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if(fence){
      var mark=fence[1].charAt(0),n=fence[1].length,code=[];
      i++;
      while(i<end){
        var cm=lines[i].match(/^ {0,3}(`{3,}|~{3,})\s*$/);
        if(cm&&cm[1].charAt(0)===mark&&cm[1].length>=n){i++;break;}
        code.push(lines[i]);i++;
      }
      var pre=document.createElement("pre");pre.className="md-code";
      if(fence[2].trim())pre.setAttribute("data-lang",fence[2].trim());
      var ce=document.createElement("code");
      var hl=_mdHighlight(code.join("\n"),fence[2].trim());
      if(hl)ce.appendChild(hl);else ce.textContent=code.join("\n");
      pre.appendChild(ce);parent.appendChild(pre);continue;
    }
    var h=line.match(/^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/);
    if(h){
      var hel=document.createElement("h"+h[1].length);
      hel.appendChild(_mdInline(h[2],base));parent.appendChild(hel);i++;continue;
    }
    if(i+1<end&&!/^\s*$/.test(line)&&line.indexOf("|")<0
       &&!/^ {0,3}(`{3,}|~{3,})/.test(line)&&!/^ {0,3}#{1,6}\s+/.test(line)
       &&!/^ {0,3}>/.test(line)&&!_mdListMarker(line)
       &&!/^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)){
      var se=lines[i+1].match(/^ {0,3}(=+|-+)\s*$/);
      if(se){
        var sh=document.createElement("h"+(se[1].charAt(0)==="="?1:2));
        sh.appendChild(_mdInline(line.replace(/^\s+|\s+$/g,""),base));
        parent.appendChild(sh);i+=2;continue;
      }
    }
    if(/^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)){
      parent.appendChild(document.createElement("hr"));i++;continue;
    }
    if(/^ {0,3}>/.test(line)){
      var inner=[];
      while(i<end&&(/^ {0,3}>/.test(lines[i])||/^\s*$/.test(lines[i]))){
        inner.push(lines[i].replace(/^ {0,3}>\s?/,""));i++;
      }
      var bq=document.createElement("blockquote");
      _mdBlocks(inner,0,inner.length,bq,base);parent.appendChild(bq);continue;
    }
    if(_mdTableStart(lines,i)){i=_mdTable(lines,i,parent,base);continue;}
    if(_mdListMarker(line)){i=_mdList(lines,i,parent,base);continue;}
    var para=[];
    while(i<end&&!/^\s*$/.test(lines[i])&&!_mdBlockStart(lines,i)){
      para.push(lines[i]);i++;
    }
    if(para.length){
      var p=document.createElement("p");p.appendChild(_mdInline(para.join("\n"),base));
      parent.appendChild(p);
    }else{i++;}
  }
}
function mdRender(src,base){
  var s=String(src==null?"":src),
      lines=s.replace(/\r\n?/g,"\n").split("\n");
  /* 预算与文档大小成正比（下限保护小文档），把最坏工作量收敛到 O(n)；
     超限抛 mdOver → _lbRender 降级纯文本。正常 md 不会触达（见  自测）。*/
  _MD_WORK=0;_MD_BUDGET=Math.max(4000000,s.length*8);
  _MD_REFS={};_MD_REFS_ANY=false;_MD_FOOT={};_MD_FOOT_ORDER=[];
  lines=_mdPrepare(lines);
  var root=document.createElement("div");root.className="md";
  _mdBlocks(lines,0,lines.length,root,base||"");
  _mdAppendFootnotes(root,base||"");
  return root;
}
