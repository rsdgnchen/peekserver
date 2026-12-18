# peekserver/_page.py — 由 tools/build_tokens.py 从 src/peekserver/templates/ 生成，请勿手改。
# 改页面请编辑 templates/{shell.html,js/*.js,css/*.css,login.html,tokens.css,login.css} 后重跑 ./build.sh。

_INDEX_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN" data-theme="light" data-accent="__ACCENT__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__PAGE_TITLE__</title>
<link rel="icon" id="brandIcon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg%20xmlns%3D%27http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%27%20viewBox%3D%270%200%2064%2064%27%3E%3Crect%20width%3D%2764%27%20height%3D%2764%27%20rx%3D%2712%27%20fill%3D%27%23fdfdfb%27%2F%3E%3Csvg%20x%3D%276%27%20y%3D%276%27%20width%3D%2752%27%20height%3D%2752%27%20viewBox%3D%27249%2040%20500%20920%27%20preserveAspectRatio%3D%27xMidYMid%20meet%27%3E%3Cpath%20fill%3D%27%232d7d4f%27%20d%3D%27M462.2%20942.6c49.2%2014.5%20123.3%204.6%20116-3.5-6.2-7-102.2-15-116%203.4m238-430.4c-14.2-14.4%2010.8-50.3%2017.1-65.7%203.6-8.7%2025.5-69.9%2022.5-73.2-.3-.4-7.1%202-9.6%202-32.4-.4%203.3-87.6.9-89.8-2.2-2-15%205.6-20.6-13.7s1.3-37.4%201.2-56.6c-25.7%2013.6-31.4-18.7-31.7-37.8%200-5.8%204.7-29.7%203.6-30.8-1.3-1.2-11.1%204.7-17.3-4.6-10-15-5.3-72.9-2-92-13.2%2013.5-64%2047-81.6%2044-4.8-.9-9.3-8.8-10.6-8.8-2.6%200-32.4%2029.7-43%2023.7-2.4-1.4-5.2-9.8-6.2-9.7-5.8.5-44.6%2046.6-56.3%2038.8-4.6-1.1-5.2-13.9-8.7-12.4-16.8%206.8-43.7%2075-68.5%2070.2-6.1-1.1-10-12.2-14.2-8.8-16.8%2022-32%2086.5-53.6%20101-11.7%207.8-14.2%201-20.2%201.5-9.2.9-14.3%2049.6-15%2058.2-.9%2012.9%204.4%2048.2-10.4%2054.6-12.3%205.2-17.6-8.3-15.8%2014%203.4%2042.7%2038%2091.6%2019.4%20105.6-4.3%203.2-7.5%202.5-11.7%204-6.5%202.4%204%207%207%2011%2020.3%2024.7%2027.7%2053%2054.7%2075.3%2032.4%2026.7%2081.3%2030.7%20108%2055.4%2016.6%2015.2%2070.4%20139.5%2072%20188%20.4%209-3.7%2026.5-1.4%2033.1.7%202.2%2010.5%206.1%2013%206.4%206.2.9%209.8-46.7-9-101.8-7.2-21.1-37.2-76.8-36-94%202.6-33.2%2067-33.2%2091.5-38.7%2045.5-10.3%2093.1-41.6%2098.3-47.5%205.7-6.4-4.4-8.3-5.3-14.1-2-14.5%2037.7-41.8%2047.5-54.4%203-4%2015.8-25.3%2012.3-29-.7-.8-12%205-20.3-3.4m-226.6%2022.7c-6%208.7-7%2029.9-5.2%2040.5%2039.7-35.9%2096.4-37.4%20144.5-55.9l5.7%201.4c-40.6%2016.9-99.8%2021.6-134.4%2049.2-16.1%2013-17.2%2021.8-18.4%2042.2%2046.6-36.9%20109.4-22.8%20162.5-43.9l37.7-15c-66%2039.7-116.4%2032.5-158.5%2045.3-13%204-35.8%2012.4-39.6%2027.2-5.5%2022.2%207%208.3%2017.2%204.9%2034.6-11.6%2076%201%20107.1%209.6-35-5.8-70.6-13.8-104.2%202-29%2013.6-18.4%2029-21.4%2056-13.2-18.7-12.4-45.9-19.8-66.3-14.3-39.4-86.2-38.3-118-56.8-.7-5.5%2015.1%204%2027.3%207%2026.4%206.5%2063.7%208%2084%2028.4%202.6%202.6%203%207.5%206.3%208.6C453%20579.9%20365%20550%20327%20536.7c-1-6.7%2077%2016.3%20111.6%2047.3%204.6%204%208.4%2015.7%207.9-.9-1.5-49-74.6-73-110-95.7-4.4-2.8-37.8-24-34.1-28.1%201.6-1.9%2035.5%2027.8%2041.6%2027.8%2010.5%201.2%2072.8%2038.1%2076%2035.4%202-1.6-26-36.2-28.8-40.5-29.8-46.5-55.4-120.5-46.7-119.3%2023.3%2090.8%2064%20135.2%20103.7%20188l5-48.4c-38-116.8-83.4-126.6-96.4-195.9%2030%2075.1%2060.6%2092.8%2085.2%20147.7%205.3%2011.7%2012%2042.1%2016.7%2036.8%202.3-2.6%2011-60.2%2015-68.8-19.7-55.1-50.7-109-55.5-168.3%2016.7%2067%2054.8%20159.1%2059.7%20161.7%201.6-15%2021-41.7%2019.3-55.2-2.2-17.9-39.5-64.9-49.1-136.3%208-1.3.8%2038.2%2053.6%20130%202.7-1.4%2016.9-32.2%2016.6-36-16.6-36.5-34-74-35-115.1%205.7-1%200%2038.1%2038.6%20108.9%201.4-15.4%2017.2-37.3%2018.6-51%201.5-14.2-14.4-28-13.3-86%206.8-.4.4%2043.1%2015.6%2076.6%203.1%206.8%202.5%205.4%2019.2-35.7L618.6%20115c2.2%209.8-40.1%2071.2-36.9%2073.8%203%202.4%2019.8-9.4%2024.6-7.9-6%206.8-21.5%207.5-27.1%2013.3-3.1%203-18.3%2035.3-16.8%2036.8%202.4%202.3%2041-12.1%2044-13.2a96%2096%200%200%201-19.4%2010.5c-5.6%202-23.1%205-25.9%206.7-2.4%201.5-16.1%2031.3-14.5%2032.9%204.5%204.3%2052.3-16.8%2056.2-18.5-10.3%2012.7-49.8%2017.9-58%2024.7-1.2%201-11.9%2031.4-10.5%2032.4%202.7%202.1%2052.7-17.8%2054.4-18.4-9.4%2010.7-47.7%2018-55%2025.4-1.7%201.7-14.9%2035.6-13.5%2037%2099-32.7%2070.7-21.4%20128.3-50.1-45.3%2034.5-122.3%2050.5-132.3%2058.8-4.3%203.5-17.1%2041.5-15.3%2044%2027.1-14.1%2058.4-17.8%2087-28%2033.4-12%2065.7-34.4%2067.6-30.9-37%2029.4-84.6%2037.3-127%2054-28.4%2011.3-38.3%2019.2-39.9%2052.3%2033.7-20.4%2077.1-15%20113.8-29.4L659%20397c-68.8%2047.2-149.4%2039.2-171%2062.3-5%205.5-17.9%2061.5-15.2%2065.1.5.7%2011.2-8.3%2014-9.7%2047.7-24.9%20122-27.8%20171.7-55l35.7-17c-87%2058.5-200.8%2063.5-220.6%2092.2%27%2F%3E%3C%2Fsvg%3E%3C%2Fsvg%3E">
<script nonce="__CSP_NONCE__">
(function(){try{
  var t=localStorage.getItem('peek-theme')||localStorage.getItem('ds-preview-theme');
  if(t!=='light'&&t!=='dark'){
    t=(window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches)?'dark':'light';
  }
  document.documentElement.dataset.theme=t;
  /* PC 侧栏收纳状态先应用，避免首屏闪一下再收起*/
  if(localStorage.getItem('ds-preview-side')==='0') document.documentElement.classList.add('sd-off');
  /* PC 侧栏宽度先应用，避免先 210 再跳到记忆宽度*/
  var sw=parseInt(localStorage.getItem('peek-side-w')||"",10);
  if(sw>=210&&sw<=460&&window.matchMedia&&window.matchMedia('(min-width:821px)').matches)
    document.documentElement.style.setProperty('--sidebar-w',sw+'px');
  /* 预览/工具 pane 宽度先应用，避免先 38vw 再跳到记忆宽度*/
  var pw=parseInt(localStorage.getItem('peek-pv-w2')||"",10);
  if(pw>=360&&pw<=960&&window.matchMedia&&window.matchMedia('(min-width:1001px)').matches)
    document.documentElement.style.setProperty('--pv-w',pw+'px');
}catch(e){}})();
</script>
<style>
/* ===== tokens:begin =====*/
/* ============================================================
   peek · design tokens（来自设计文档，逐字）
   ------------------------------------------------------------
   源头文件。light 为默认，dark 通过 [data-theme="dark"] 覆盖。
   规则：组件 CSS 只允许引用 --color-* / --text-* / --space-* /
         --radius-* / --border-* / --shadow-* / --dur-* / --ease-*
         禁止出现 #hex、rgb()、rgba()、裸 px 间距
   ============================================================*/

:root{
  /* ---------- color · light ----------*/
  /* Haze：底色按 accent 低彩度混色；前面的静态值为旧浏览器 fallback。*/
  --color-canvas:         #f6f6f4;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 5%, #f7f7f5);
  --color-surface:        #fdfdfb;
  --color-surface:        color-mix(in srgb, var(--color-accent) 2%, #fdfdfb);
  --color-surface-muted:  #efefec;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 10%, #eeeeec);
  --color-border:         #dedfda;
  --color-border:         color-mix(in srgb, var(--color-accent) 14%, #dcdcd8);
  --color-border-subtle:  #eaebe6;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 8%, #e9e9e5);

  --color-text:           #222321;
  --color-text-secondary: #6d6f6b;
  --color-text-tertiary:  #a3a5a1;

  --color-accent:         #2d7d4f;
  --color-accent-soft:    rgba(45,125,79,.07);
  --color-on-accent:      #ffffff;
  /* 二维码静区：深浅色都必须白底，扫描器需要高对比留白*/
  --color-qr-bg:          #ffffff;

  --color-warning:        #a8690a;
  --color-info:           #2f6fb0;
  --color-violet:         #7b4bb8;
  --color-orange:         #b5601f;
  --color-danger:         #c0392b;


  /* 选中态：light 用反色*/
  --color-selection-bg:   #2d7d4f;
  --color-selection-fg:   #ffffff;

  --color-overlay:        rgba(28,28,26,.38);

  /* ---------- texture ----------*/
  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(60,70,50,.022) 0 1px, transparent 1px 4px);
  --texture-opacity: .9;

  /* ---------- shadow ----------*/
  --shadow-window:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.10);
  --shadow-drawer:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.14);
  --shadow-lightbox: 0 0 0 1px rgba(0,0,0,.06), 0 32px 80px rgba(28,28,26,.22);

  /* ---------- type ----------*/
  /* 中文 fallback；各平台系统中文，不引入像素/打包字体*/
  --font-cjk:  "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI",
               "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC",
               "Noto Sans SC", "WenQuanYi Micro Hei";
  --font-mono: "SF Mono", Menlo, Consolas, "Cascadia Code", "Courier New",
               var(--font-cjk), monospace;
  --font-ui:   -apple-system, BlinkMacSystemFont, "Segoe UI", var(--font-cjk),
               "Helvetica Neue", sans-serif;

  --text-xs:  10.5px;
  --text-sm:  12px;
  --text-md:  13px;
  --text-lg:  15px;
  --text-xl:  19px;
  --text-2xl: 28px;

  --leading-tight: 1.25;
  --leading-base:  1.55;

  /* ---------- space · 4 base ----------*/
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 28px;
  --space-7: 40px;

  /* ---------- radius ----------*/
  --radius-sm: 2px;
  --radius-md: 4px;
  --radius-lg: 8px;
  --radius-full: 999px;

  /* ---------- border ----------*/
  --border-w: 1px;

  /* ---------- motion ----------*/
  --dur-fast: 90ms;
  --dur-base: 140ms;
  --ease-out: cubic-bezier(.2,.9,.3,1);

  /* ---------- component contract ----------*/
  --row-h: 30px;
  --hdr-h: 26px;
  --sidebar-w: 210px;
  --pv-w: clamp(420px, 48vw, 920px);
  --pv-resizer-w: 6px;
  --topbar-h: 38px;
  --cmdbar-h: 38px;
  /* 等宽字体行盒内字形视觉中心偏低，顶栏整行文字共用的一次性补偿*/
  --topbar-text-shift: -1.5px;

  /* ---------- component sizes / layout  ----------*/
  --control-xs: 18px;
  --control-sm: 22px;
  --icon-btn: 24px;
  --pv-ctl: 30px;          /* 内嵌预览 dock 的无边框图标命中区*/
  --icon-xs: 16px;
  --icon-xxs: 16px;
  --icon-sm: 16px;
  --icon-lg: 44px;
  --icon-stroke: 1.7;
  --gap-icon: 12px;
  --hit: 32px;
  --row-h-mobile: 32px;
  /* 分页条即使没有内容也保留与其他页面一致的高度（编辑/分享等特殊视图）*/
  /* 所有底栏（dock / 列表分页 / 窗口 footer）统一 32px；按行盒推导退役*/
  --foot-h: 32px;
  /* 行号 gutter 宽度；页面按行数覆盖（组件局部变量，非设计令牌）*/
  --ln-w: 5ch;
  --dot-sm: 7px;
  --cbx-size: 14px;
  --cbx-hit: 32px;
  --cbx-mark: 10px;
  --cbx-dash-w: 8px;
  --cbx-dash-h: 1.5px;
  --col-pick: 38px;
  --col-icon: 22px;
  --col-type: 60px;
  --col-size: 76px;
  --col-time: 92px;
  --col-acts: 104px;
  --align-name: left;
  --align-num: center;
  --align-acts: right;
  --win-w: 1440px;
  --win-h: 88vh;
  --win-pad: 20px;
  --sheet-max: 72vh;
  --grid-min: 150px;
  --grid-min-mobile: 120px;
  --bp-mobile: 820px;
  --bp-wide: 1920px;
  --z-texture: 999;
  --z-mask: 70;
  --z-sheet: 76;
  --z-modal: 85;
  --z-toast: 1001;
  --z-sticky: 2;
  --focus-ring: 2px;
  --focus-offset: 2px;
}

/* ============ dark ============*/
[data-theme="dark"]{
  /* Haze dark：同一条混色公式，比例更低；fallback 为中性黑。*/
  --color-canvas:         #0b0c0b;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 6%, #0b0c0b);
  --color-surface:        #101210;
  --color-surface:        color-mix(in srgb, var(--color-accent) 5%, #111311);
  --color-surface-muted:  #0b0d0b;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 8%, #0b0d0b);
  --color-border:         #202520;
  --color-border:         color-mix(in srgb, var(--color-accent) 12%, #1f241f);
  --color-border-subtle:  #171a17;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 9%, #171a17);

  --color-text:           #d4d4d4;
  --color-text-secondary: #8f8f8f;
  --color-text-tertiary:  #626262;

  --color-accent:         #7ee787;
  --color-accent-soft:    rgba(126,231,135,.10);
  --color-on-accent:      #0a0c0a;
  --color-qr-bg:          #ffffff;

  --color-warning:        #ffb000;
  --color-info:           #79c0ff;
  --color-violet:         #d2a8ff;
  --color-orange:         #ffa657;
  --color-danger:         #ff7b72;


  /* 选中态：dark 用软底彩字*/
  --color-selection-bg:   rgba(126,231,135,.10);
  --color-selection-fg:   #7ee787;

  --color-overlay:        rgba(0,0,0,.62);

  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(0,0,0,.16) 0 1px, transparent 1px 3px);
  --texture-opacity: .35;

  --shadow-window:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.6);
  --shadow-drawer:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.65);
  --shadow-lightbox: 0 0 0 1px #000, 0 40px 100px rgba(0,0,0,.75);
}

/* ============ accent ============
   green 为默认（上面的 :root / dark）；blue/violet/teal/rose 只覆盖 5 个 accent
   token。底色由 base 的 color-mix 从 --color-accent 推导，不再逐色写 base。
   浅色用墨色（降饱和），深色提亮；对底与 on-accent 都要 ≥4.5。*/
[data-theme="light"][data-accent="blue"]{
  --color-accent:         #3a5bc7;
  --color-accent-soft:    rgba(58,91,199,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #3a5bc7;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="blue"]{
  --color-accent:         #8fa8ff;
  --color-accent-soft:    rgba(143,168,255,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(143,168,255,.10);
  --color-selection-fg:   #8fa8ff;
}

[data-theme="light"][data-accent="violet"]{
  --color-accent:         #7a4bc4;
  --color-accent-soft:    rgba(122,75,196,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #7a4bc4;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="violet"]{
  --color-accent:         #c9a6f0;
  --color-accent-soft:    rgba(201,166,240,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(201,166,240,.10);
  --color-selection-fg:   #c9a6f0;
}

[data-theme="light"][data-accent="teal"]{
  --color-accent:         #0e7490;
  --color-accent-soft:    rgba(14,116,144,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #0e7490;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="teal"]{
  --color-accent:         #5fd3c4;
  --color-accent-soft:    rgba(95,211,196,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(95,211,196,.10);
  --color-selection-fg:   #5fd3c4;
}

[data-theme="light"][data-accent="rose"]{
  --color-accent:         #a63d63;
  --color-accent-soft:    rgba(166,61,99,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #a63d63;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="rose"]{
  --color-accent:         #f08fa8;
  --color-accent-soft:    rgba(240,143,168,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(240,143,168,.10);
  --color-selection-fg:   #f08fa8;
}

/* ============================================================
    平铺皮肤：Paper（light）/ Tokyo Night（dark）
   ------------------------------------------------------------
   只覆盖底色/边框/文字层；accent 仍由现有 5 套 accent 控制。
   半径归零、纹理关闭，配合无窗口壳的方形 pane。
   ============================================================*/
html[data-theme="light"]{
  /* 用户截图确认暖色大面积来自 surface；canvas/surface 一并提白，muted/border 中性化。*/
  --color-canvas:         #ffffff;
  --color-surface:        #ffffff;
  --color-surface-muted:  #f4f4f1;
  --color-border:         #d0d0cb;
  --color-border-subtle:  #e3e3df;
  --color-text:           #242422;
  --color-text-secondary: #6b6b66;
  --color-text-tertiary:  #9a9a95;
  --color-overlay:        rgba(30,30,28,.28);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}
html[data-theme="dark"]{
  --color-canvas:         #14141b;
  --color-surface:        #1a1b26;
  --color-surface-muted:  #1f2335;
  --color-border:         #2f334d;
  --color-border-subtle:  #24283b;
  --color-text:           #c0caf5;
  --color-text-secondary: #9aa5ce;
  --color-text-tertiary:  #565f89;
  --color-overlay:        rgba(8,8,12,.58);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}

/* ===== tokens:end =====*/
/* ===== components:begin =====*/
/* ============================================================
   peek · components（文档版 + 接入缺口补齐）
   ------------------------------------------------------------
   只允许引用 tokens.css 的变量（颜色/间距/字号/圆角/阴影/动效）。
   本文件是静态对照稿；生产接入时由 build_tokens 校验无 hex。
   ============================================================*/

*,*::before,*::after{ box-sizing:border-box; }
html,body{ height:100%; }
body{
  margin:0;
  background: var(--color-canvas);
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: var(--text-md);
  line-height: var(--leading-base);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
body::before{
  content:"";
  position:fixed; inset:0; z-index:var(--z-texture); pointer-events:none;
  background: var(--texture-overlay);
  opacity: var(--texture-opacity);
}
button,input,select{ font:inherit; color:inherit; }
svg{ display:block; }
[hidden]{ display:none !important; }
:focus-visible{ outline:var(--focus-ring) solid var(--color-accent); outline-offset:var(--focus-offset); }
/* ===== 舞台 =====*/
.app{
  min-height:100%;
  display:grid;
  place-items:center;
  padding: var(--win-pad);
}
.win{
  width:min(var(--win-w), 100%);
  height:var(--win-h);
  max-height:var(--win-h);
  display:flex;
  flex-direction:column;
  background: var(--color-surface);
  border: var(--border-w) solid var(--color-border);
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-window);
  overflow:hidden;
}

/* ===== 顶栏 =====*/
.tb{
  display:flex; align-items:center; gap: var(--space-2);
  height: var(--topbar-h);
  padding: 0 var(--space-3);
  flex:none;
  background: var(--color-surface-muted);
  border-bottom: var(--border-w) solid var(--color-border);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}
.tb .path{ color: var(--color-text); margin-left: var(--space-1); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.tb .path b{ color: var(--color-accent); font-weight:400; }
.tb .sp{ margin-left:auto; display:flex; align-items:center; gap: var(--space-3); flex:none; }
.tb .ttl{ color: var(--color-warning); font-variant-numeric:tabular-nums; cursor:pointer; background:none; border:0; padding:0; font:inherit; }
.tb .ttl:hover{ text-decoration:underline; text-underline-offset:2px; }
.tb .icon{
  position:relative;
  width:var(--icon-btn); height:var(--icon-btn); display:grid; place-items:center;
  padding:0;
  border: var(--border-w) solid transparent;
  background: transparent;
  color: var(--color-text-secondary);
  cursor:pointer;
  border-radius: var(--radius-sm);
  transition: color var(--dur-fast);
  flex:none;
}
.tb .icon:hover{ color: var(--color-accent); }
/* 两个图标收紧到 4px（字形边缘间距 12px）；再小会让 32px 命中区（::before）重叠*/
.tb .icon + .icon{ margin-left: calc(var(--space-1) - var(--space-3)); }
.tb .icon::before{ content:""; position:absolute; inset:calc((var(--hit) - var(--icon-btn)) / -2); }

/* ===== 命令行（恢复顶栏下方；全屏圆角不再裁底部） =====*/
.cmd{
  display:flex; align-items:center; gap: var(--space-2);
  position:relative;
  height: var(--cmdbar-h);
  padding: 0 var(--space-3);
  flex:none;
  background: var(--color-surface);
  border-bottom: var(--border-w) solid var(--color-border);
}
.cmd .p{ color: var(--color-accent); user-select:none; }
.cmd .mode{ color: var(--color-warning); white-space:nowrap; }
#pager .retbox{ display:flex; align-items:center; gap: var(--space-1);
  color: var(--color-text-secondary); font-size: var(--text-sm); }
/* 保留期是四挡循环文本按钮，值比标签亮一档*/
#pager .ret-tok{ color: var(--color-text); font-variant-numeric:tabular-nums; }
/* 保留期来源（ui/config/default）用弱化小字；reset 复用 虚线文本按钮*/
#pager .ret-src{ color: var(--color-text-tertiary); font-size: var(--text-xs); }
#pager .ret-reset{ color: var(--color-text-secondary); font-size: var(--text-sm); }
.cmd input{
  flex:1; min-width:0;
  background:transparent; border:0; outline:0;
  color: var(--color-text);
  font:inherit;
  caret-color: var(--color-accent);
}
.cmd input::placeholder{ color: var(--color-text-tertiary); }
.cmd .k{
  border: var(--border-w) solid var(--color-border);
  padding: 0 var(--space-1);
  color: var(--color-text-tertiary);
  font-size: var(--text-xs);
  white-space:nowrap;
}
.cmd .k b{ color: var(--color-text); font-weight:400; }

/* 搜索输入有内容时以清除 × 替换 ↵ filter 提示（Harb 同款）*/
.cmd .qclr{
  position:relative; flex:none;
  width:var(--icon-btn); height:var(--icon-btn);
  display:grid; place-items:center;
  padding:0; border:0; background:transparent;
  color:var(--color-text-tertiary);
  cursor:pointer;
  transition: color var(--dur-fast);
}
.cmd .qclr:hover{ color: var(--color-accent); }
.cmd .qclr::before{ content:""; position:absolute; inset:calc((var(--hit) - var(--icon-btn)) / -2); }
.cmd .qclr[hidden], .cmd .k[hidden]{ display:none; }

/* 搜索下拉。锚定在命令条正下方、与条同宽，无全屏遮罩；结果来自当前视图过滤。*/
.sdrop{
  position:absolute; left:0; right:0; top:100%;
  z-index:var(--z-mask);
  max-height:55vh; overflow:auto; overscroll-behavior:contain;
  background:var(--color-surface);
  border:var(--border-w) solid var(--color-border);
  border-top:0;
  box-shadow:var(--shadow-drawer);
  font-size:var(--text-sm);
}
.sdrop[hidden]{ display:none; }
.sdrop .ssec{
  padding:var(--space-2) var(--space-3) var(--space-1);
  color:var(--color-text-tertiary);
  font-size:var(--text-xs); letter-spacing:.1em; text-transform:uppercase;
}
.sdrop .srow{
  display:flex; align-items:center; gap:var(--space-2);
  min-height:var(--row-h); padding:var(--space-1) var(--space-3);
  color:var(--color-text); cursor:pointer;
}
.sdrop .srow:hover{ background:var(--color-surface-muted); }
.sdrop .srow.on{ background:var(--color-accent-soft); }
.sdrop .srow.on .sname{ color:var(--color-accent); }
.sdrop .srow .ticon, .sdrop .srow .ficon{
  display:inline-flex; align-items:center; justify-content:center; flex:none;
}
.sdrop .srow .scmd{
  display:inline-flex; align-items:center; justify-content:center; flex:none;
  min-width:var(--space-3); color:var(--color-accent); font-family:var(--font-mono);
}
.sdrop .srow.scmdrow .sname{ font-family:var(--font-mono); }
.sdrop .srow .sname{
  min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
  flex:0 1 auto;
}
.sdrop .srow .ssub{
  min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
  flex:1 1 auto; color:var(--color-text-tertiary); font-size:var(--text-xs);
}
.sdrop .srow .smeta{
  margin-left:auto; flex:none; color:var(--color-text-tertiary);
  font-size:var(--text-xs); font-variant-numeric:tabular-nums; white-space:nowrap;
}
.sdrop .sempty{
  padding:var(--space-3);
  color:var(--color-text-tertiary); font-size:var(--text-sm);
}
.sdrop .sfoot{
  display:flex; flex-wrap:wrap; gap:var(--space-2);
  border-top:var(--border-w) solid var(--color-border);
  padding:var(--space-1) var(--space-3);
  color:var(--color-text-tertiary); font-size:var(--text-xs);
}
.sdrop .sfoot .shint{ margin-left:auto; }
@media (max-width:820px){
  .sdrop .srow{ min-height:var(--row-h-mobile); }
  .sdrop .srow .ssub{ display:none; }
  .sdrop .srow .sname{ flex:1 1 auto; }
}
/* 命令栏 confirm 模式——问句占满输入位，右侧 cancel · confirm；沿用 .b 文本按钮*/
#cmdAsk{
  flex:1; min-width:0; display:block;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
  color: var(--color-text);
}
#cmdAsk[hidden]{ display:none; }
#cmdAsk.danger{ color: var(--color-danger); }
#cmdActs{ display:flex; align-items:baseline; gap: var(--space-1); flex:none; }
#cmdActs[hidden]{ display:none; }
#cmdActs .sep{
  color:var(--color-text-tertiary); font-size:var(--text-xs); line-height:1;
  margin:0 2px; user-select:none; pointer-events:none;
}
/* ===== 主体 =====*/
.bd{
  display:grid;
  grid-template-columns: var(--sidebar-w) minmax(0,1fr);
  min-height:0;
  flex:1;
  position:relative;
}

/* ===== 侧栏 =====*/
.sd{
  border-right: var(--border-w) solid var(--color-border);
  background: var(--color-surface-muted);
  padding: var(--space-3) 0;
  overflow:auto;
  min-height:0;
}
.sd .sdhead{ display:none; }
.sd h4{
  margin:0 0 var(--space-1);
  padding: 0 var(--space-3);
  font-size: var(--text-xs);
  font-weight:400;
  letter-spacing:.14em;
  text-transform:uppercase;
  color: var(--color-text-tertiary);
}
.sd a{
  display:flex; align-items:center; gap: var(--space-2);
  padding: 2px var(--space-3);
  color: var(--color-text);
  text-decoration:none;
  cursor:pointer;
  font-size: var(--text-sm);
}
.sd a:hover{ background: var(--color-accent-soft); color: var(--color-accent); }
.sd a.on{ color: var(--color-accent); font-weight:500; }
.sd a .n{ margin-left:auto; color: var(--color-text-tertiary); font-variant-numeric:tabular-nums; }
.sd a.on .n{ color: var(--color-accent); }
.sd .sep{ border:0; border-top: var(--border-w) dashed var(--color-border); margin: var(--space-3) var(--space-3); }

/* ===== 主区 =====*/
.mn{ display:flex; flex-direction:column; min-height:0; min-width:0; background: var(--color-surface); }

.stat{
  display:flex; align-items:center; gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  flex:none;
  border-bottom: var(--border-w) solid var(--color-border);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  min-height:34px;
  min-width:0;
  background:var(--color-surface-muted);
}
.stat b{ color: var(--color-text); font-weight:400; }
.stat .r{ margin-left:auto; display:flex; gap: var(--space-2); align-items:center; flex:none; }
.stat .r span{ color: var(--color-accent); }
.stat .r .r2{ display:flex; gap: var(--space-1); }
.stat .cnt{ white-space:nowrap; }


/* 视图切换合并为单个无边框图标（图标=当前视图，点击翻转）*/
.stat .vbtn{
  flex:none;
  border: 0;
  background: none;
  color: var(--color-text-tertiary);
  cursor: pointer;
  padding: 0 var(--space-1);
  font-size: var(--text-sm);
  border-radius: var(--radius-sm);
  line-height: 20px;
}
.stat .vbtn:hover{ color: var(--color-accent); }

/* 已激活筛选 chips（文档骨架里缺）*/
.chips{ display:flex; gap: var(--space-1); flex-wrap:wrap; padding: var(--space-1) var(--space-3) 0; flex:none; }
.chip{
  display:inline-flex; align-items:center; gap: var(--space-1);
  border: var(--border-w) solid var(--color-border);
  background: var(--color-accent-soft); color: var(--color-accent);
  padding:0 var(--space-1); font-size: var(--text-xs); line-height:18px;
}
.chip button{ border:0; background:none; color:inherit; cursor:pointer; padding:0; font:inherit; }

/* ===== 列表 =====*/
.list{ overflow:auto; flex:1; min-height:0; }


.ic{ color: var(--color-text-tertiary); font-size: var(--text-sm); text-align:center; }

.nm{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; cursor:pointer; }
.nm:hover{ text-decoration:underline; text-underline-offset:2px; }

.mt{ color: var(--color-text-secondary); font-size: var(--text-sm); text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }


/* ===== 网格 =====*/
.grid{
  display:grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: var(--space-3);
  padding: var(--space-3);
  overflow:auto;
  flex:1;
  align-content:start;
}

/* ===== 分页 =====*/
.foot{
  display:flex; align-items:center; gap: var(--space-2);
  padding: 0 var(--space-3);
  min-height:var(--foot-h);
  flex:none;
  background: var(--color-surface);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}
.foot .info{ font-variant-numeric:tabular-nums; white-space:nowrap; }
.foot .pgsize{ margin-left:auto; display:flex; align-items:center; gap: var(--space-1); color: var(--color-text-tertiary); font-size: var(--text-xs); white-space:nowrap; }
.foot select{
  background: var(--color-surface); color: var(--color-text-secondary);
  border: var(--border-w) solid var(--color-border); border-radius: var(--radius-sm);
  font-size: var(--text-xs); padding:0 var(--space-1); height:var(--control-sm);
}

/* ===== 底部选中条（文档：内嵌、常驻；不再是浮动条） =====*/
.ft{
  position:relative;
  display:flex; align-items:center; gap: var(--space-2);
  height: var(--foot-h); padding: 0 var(--space-3);
  flex:none;
  border-top: var(--border-w) solid var(--color-border);
  background: var(--color-surface-muted);
}
.ft .si{ color: var(--color-warning); font-size: var(--text-sm); white-space:nowrap; }
.ft .si b{ color: var(--color-accent); font-weight:400; }
.ft .sp{ margin-left:auto; display:flex; align-items:baseline; gap: var(--space-1); position:relative; }
/* 文本按钮之间的中点；只列显式容器，避免波及侧栏 hr.sep 与面包屑 .sep*/
.ft .sp .sep, .smft .sp .sep, .modal .mft .sep, .xacts .sep, .histrow .acts .sep, .pvh-facts .sep{
  color:var(--color-text-tertiary); font-size:var(--text-xs); line-height:1;
  margin:0 2px; user-select:none; pointer-events:none;
}
/* 上传态——左端 sel 区切成进度条 + 百分比 + 速度（多文件另给 i/n）*/
.ft .up{ display:flex; align-items:center; gap: var(--space-2); flex:1; min-width:0; }
.ft .up[hidden]{ display:none; }
.ft .upname{ color: var(--color-text-secondary); font-size: var(--text-sm);
  max-width:24ch; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.ft .upbar{ position:relative; flex:1; min-width:var(--space-7); max-width:45%; height:var(--space-1);
  background: var(--color-border-subtle); border-radius: var(--radius-sm); overflow:hidden; }
.ft .upbar i{ display:block; width:0; height:100%; background: var(--color-accent);
  transition: width var(--dur-fast) linear; }
.ft .uppct,.ft .upspd,.ft .upcnt{ color: var(--color-text-secondary); font-size: var(--text-sm);
  white-space:nowrap; }
.ft .upcnt{ color: var(--color-text-tertiary); }
.ft .up.err .upname{ color: var(--color-danger); max-width:none; }
/* 文件夹打包的不确定动画（无百分比；真实进度见）。
   去掉 width 过渡：它和 transform 动画同时启动会在圆角裁剪处留下像素残影。*/
.ft .upbar.indet{ contain: paint; }
.ft .upbar.indet i{ width:35%; transition:none; will-change:transform;
  animation: zipSlide 1.1s linear infinite; }
@keyframes zipSlide{ 0%{transform:translateX(-120%)} 100%{transform:translateX(320%)} }
@media (prefers-reduced-motion: reduce){ .ft .upbar.indet i{ animation:none; width:100%; opacity:.35; } }

/* 英文文本按钮统一为 pvtog 文本样式——去框/去底/虚线底边；
   字号与文字色阶保持现状（dock 默认仍 --text-sm，手机 --text-xs）。*/
.b{
  border:0;
  border-bottom: var(--border-w) dotted currentColor;
  background:none;
  color:var(--color-text);
  padding:0;
  font-size: var(--text-sm);
  line-height:1.2;
  cursor:pointer;
  border-radius:0;
  transition: color var(--dur-fast);
  white-space:nowrap;
}
.b:hover:not(:disabled){ color: var(--color-accent); }
.b.p{ color: var(--color-accent); }
.b.q{ color:var(--color-text-secondary); }
.b.q:hover:not(:disabled){ color: var(--color-accent); }
.b:disabled{ opacity:.4; cursor:not-allowed; }

/* 拖拽上传覆盖层（pointer-events:none 让 drop 仍落到 document）*/
.dropzone{ position:fixed; inset:0; z-index:var(--z-mask); display:grid; place-items:center; background:var(--color-overlay); pointer-events:none; }
.dropzone[hidden]{ display:none; }
.dropzone .dz-box{ background:var(--color-surface); border:var(--border-w) solid var(--color-accent); border-radius:var(--radius-sm); padding:var(--space-5) var(--space-7); color:var(--color-text); font-size:var(--text-lg); box-shadow:var(--shadow-lightbox); }
/* ===== 遮罩 =====*/
.mask{ position:fixed; inset:0; z-index:var(--z-mask); background: var(--color-overlay); }

/* ===== 内容区内嵌预览 =====*/
.pv{ display:none; flex:1; min-height:0; min-width:0; background: var(--color-surface); }
/* 编辑态不再用整框 accent outline；模式由 preview 头的 editing 标签表达*/
.mn.pv-mode .pv{ display:flex; flex-direction:column; }
/* ===== app 插件视图 =====*/
.pluginview{ display:none; flex:1; flex-direction:column; min-height:0; min-width:0; background:var(--color-surface); }
.mn.plugin-mode .pluginview{ display:flex; }
.mn.plugin-mode .stat, .mn.plugin-mode .chips, .mn.plugin-mode #content,
.mn.plugin-mode #pager, .mn.plugin-mode .ft, .mn.plugin-mode .pv{ display:none; }
/* 旧版浏览器数据导入提示——插件 pane 内横幅，不再是弹层*/
.plugin-banner{
  flex:none; display:flex; align-items:center; gap: var(--space-2);
  min-height: var(--foot-h); padding:0 var(--space-3);
  background: var(--color-surface-muted);
  border-bottom: var(--border-w) solid var(--color-border);
  font-size: var(--text-sm); color: var(--color-text-secondary);
}
.plugin-banner[hidden]{ display:none; }
.plugin-banner #pluginBannerText{
  flex:1; min-width:0;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}
.plugin-banner .sp{ flex:none; display:flex; align-items:baseline; gap: var(--space-1); }
.pluginview iframe{ flex:1; min-height:0; width:100%; height:auto; border:0; background:var(--color-surface); }
html.plugin-mode .cmd{ display:none; }
/* #actionbar 的 ID 规则在下方覆盖类选择器，需用更高的 ID+class 选择器隐藏。*/
html.plugin-mode #actionbar{ display:none; }
.pvhead{ flex:1; min-width:0; display:grid; grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); align-items:center; gap: var(--space-3); }
.pvhead[hidden]{ display:none; }
.pvh-name{ display:flex; align-items:center; gap: var(--space-2); min-width:0; flex:1; color: var(--color-text); }
.pvh-name bdi{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; direction:rtl; text-align:left; }
/* 可改名时点文件名 → 顶部命令行 rename；全屏/编辑态/只读/分享不显示。*/
.pvh-name #lbCap.rn{ cursor:pointer; text-decoration: underline dotted var(--color-text-tertiary); text-underline-offset:2px; }
.pvh-name #lbCap.rn:hover{ text-decoration-color: var(--color-accent); }
html.pv-full .pvh-name #lbCap.rn{ text-decoration:none; cursor:default; }
.pvh-dirty{ color: var(--color-accent); }
/* 编辑态模式标签（不占按钮位；干净编辑也可见）*/
.pvh-mode{ color: var(--color-text-tertiary); font-size: var(--text-xs); line-height:1.2; white-space:nowrap; }
.pvh-idx{ color: var(--color-text-tertiary); font-size: var(--text-xs); font-variant-numeric: tabular-nums; white-space:nowrap; }
.pvh-facts{ justify-self:end; display:flex; align-items:center; gap: var(--space-1); color: var(--color-text-tertiary); font-size: var(--text-xs); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:100%; }
/* meta 与首个按钮之间保持原来的 8px（gap 4 + margin 4）*/
.pvh-facts #lbMeta{ margin-right: var(--space-1); }
.pvh-facts .pvtog{ border:0; background:none; padding:0; color:var(--color-accent);
  font:inherit; font-size:var(--text-xs); line-height:1.2; cursor:pointer; white-space:nowrap;
  border-bottom: var(--border-w) dotted currentColor; }
.pvh-facts .pvtog[aria-pressed="false"]{ color:var(--color-text-tertiary); }
.pvh-facts .pvtog:hover{ color:var(--color-accent); }
.pvhead #lbRaw{ color: var(--color-text-secondary); display:inline-flex; }
.pvhead #lbRaw:hover{ color: var(--color-accent); }
#lbRaw[aria-disabled="true"]{ opacity:.35; pointer-events:none; }
.pvinfo{ color: var(--color-text-secondary); font-size: var(--text-sm); white-space:nowrap; }
.pvinfo.dirty{ color: var(--color-accent); }
.sp[hidden]{ display:none; }
.pvi{
  border:0; background:none; color: var(--color-text-secondary);
  width:var(--pv-ctl); height:var(--pv-ctl); display:inline-grid; place-items:center;
  padding:0; border-radius: var(--radius-sm); cursor:pointer;
  transition: color var(--dur-fast), background var(--dur-fast);
}
.pvi svg{ width:var(--icon-xs); height:var(--icon-xs); }
.pvi:hover:not(:disabled):not([aria-disabled="true"]){ color: var(--color-accent); background: var(--color-accent-soft); }
.pvi:disabled, .pvi[aria-disabled="true"]{ opacity:.35; cursor:default; }
.pvi[aria-disabled="true"]{ pointer-events:none; }

/* ===== 弹层（关闭 / 清空：文档骨架里缺） =====*/
.modal{
  position:fixed; inset:0; z-index:var(--z-modal);
  display:none; place-items:center;
  background: var(--color-overlay);
  padding: var(--space-6);
}
.modal.open{ display:grid; }
/* 丢弃确认从预览里弹出，压在预览与普通弹层之上。*/
.modal .mbox{
  width:min(420px, 92vw);
  background: var(--color-surface);
  border: var(--border-w) solid var(--color-border);
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-window);
  overflow:hidden;
}
.modal .mhd{
  /* 与主壳顶栏同一套 token（高度/内边距/底色/字号），不再各自一套*/
  display:flex; align-items:center; gap: var(--space-2);
  height: var(--topbar-h);
  padding: 0 var(--space-3);
  background: var(--color-surface-muted);
  border-bottom: var(--border-w) solid var(--color-border);
  font-size: var(--text-sm);
}
.modal .mhd{ position:relative; }
.modal .mhd-mark{ width:6px; height:6px; flex:none; background:var(--color-danger); }
.modal .mx{
  position:absolute; right:var(--space-2); top:50%; transform:translateY(-50%);
  width:22px; height:22px; display:grid; place-items:center;
  border:0; background:none; color:var(--color-text-secondary);
  font:inherit; font-size:var(--text-lg); line-height:1; cursor:pointer;
}
.modal .mx:hover{ color:var(--color-accent); }
.modal .mbd{ padding: var(--space-3); font-size: var(--text-sm); color: var(--color-text-secondary); line-height: var(--leading-base); }
.modal .mbd b{ color: var(--color-text); font-weight:400; }
.modal .conflict-all{ display:flex; align-items:center; gap: var(--space-1); padding:0 var(--space-3) var(--space-2); font-size: var(--text-xs); color: var(--color-text-secondary); cursor:pointer; }
/* 触屏没有 hover，overwrite 的后果用一行静态提示兜底；桌面走按钮 tooltip*/
.modal .conflict-hint{ display:none; padding:0 var(--space-3) var(--space-2); color: var(--color-text-tertiary); font-size: var(--text-xs); }
@media (hover:none){ .modal .conflict-hint{ display:block; } }
.modal .mft{ height: var(--foot-h); padding: 0 var(--space-3); border-top: var(--border-w) solid var(--color-border); display:flex; align-items:center; gap: var(--space-2); justify-content:flex-end; background: var(--color-surface-muted); color: var(--color-text-secondary); }

/* ===== 底部 sheet（手机筛选 / 详情，文档骨架里缺） =====*/
.sheet{
  position:fixed; left:0; right:0; bottom:0; z-index:var(--z-sheet);
  max-height:var(--sheet-max);
  display:flex; flex-direction:column;
  background: var(--color-surface);
  border-top: var(--border-w) solid var(--color-border);
  box-shadow: var(--shadow-drawer);
  transform: translateY(100%);
  transition: transform var(--dur-base) var(--ease-out);
}
.sheet.open{ transform:translateY(0); }

/* ===== 空态 =====*/
.empty{
  display:grid; place-items:center; gap: var(--space-2);
  padding: var(--space-7) var(--space-5);
  color: var(--color-text-tertiary);
  font-size: var(--text-sm);
  text-align:center;
  flex:1;
}
.empty .b{ margin-top: var(--space-2); }

/* ===== toast =====*/
.toast{
  position:fixed; left:50%; bottom: var(--space-6);
  transform: translateX(-50%);
  z-index:var(--z-toast);
  padding: var(--space-2) var(--space-4);
  background: var(--color-text);
  color: var(--color-canvas);
  font-size: var(--text-sm);
  border-radius: var(--radius-sm);
  pointer-events:none;
  white-space:nowrap;
}
@keyframes toastIn{
  from{ opacity:0; transform: translate(-50%, 6px); }
  to{ opacity:1; transform: translate(-50%, 0); }
}

/* ===== 响应式（文档 820px；补筛选/详情入口） =====*/
@media (max-width: 820px){
  .app{ padding:0; }
  .win{ max-height:none; height:100vh; height:100dvh; border-radius:0; border:0; width:100%; box-shadow:none; }
  .bd{ grid-template-columns:minmax(0,1fr); }
  .sd{ display:none; }
  .sd.sheet{
    display:block; position:fixed; left:0; right:0; bottom:0; top:auto;
    max-height:var(--sheet-max); z-index:var(--z-sheet); border:0; border-top: var(--border-w) solid var(--color-border);
    box-shadow: var(--shadow-drawer); padding: var(--space-3) 0;
    transform: translateY(100%); transition: transform var(--dur-base) var(--ease-out);
    background: var(--color-surface);
  }
  .sd.sheet.open{ transform:translateY(0); }
  .sd.sheet .sdhead{ display:flex; align-items:center; padding:0 var(--space-3) var(--space-2); color: var(--color-text-secondary); }
  .sd.sheet .sdhead .x{ margin-left:auto; width:var(--control-sm); height:var(--control-sm); border: var(--border-w) solid var(--color-border); background: var(--color-surface); color: var(--color-text-secondary); border-radius: var(--radius-sm); cursor:pointer; }
  .tb .path{ display:none; }
  .tb .sp{ gap: var(--space-2); }
  .tb .ttl{ font-size: var(--text-xs); }
  .cmd .k{ display:none; }
  .stat{ gap: var(--space-2); padding: var(--space-1) var(--space-2); flex-wrap:nowrap; }
  .stat .cnt{ display:none; }
  .nm{ font-size: var(--text-sm); }
  .grid{ grid-template-columns: repeat(auto-fill, minmax(var(--grid-min-mobile), 1fr)); gap: var(--space-2); padding: var(--space-2); }
  /* actionbar 抬到 --hit（32px），文本按钮的命中区才放得下*/
  .ft{ flex-wrap:nowrap; gap: var(--space-1); padding: 0 var(--space-2); min-height: var(--hit); }
  .ft .si{ font-size: var(--text-xs); }
  .ft .sp{ gap: var(--space-1); align-items:center; height: var(--hit); }
  .ft .b{ padding:0; font-size: var(--text-xs); }
  /* 文本按钮命中区 ≥32px（--hit）；上下各扩 9px、左右 2px（相邻不重叠），
     视觉仍是  pvtog 文本按钮，只多出约 3px 覆盖到内容区*/
  .ft .b{ position:relative; }
  .ft .b::before{ content:""; position:absolute; inset:-9px -2px; }
  /* 手机先只做基础适配——上传态隐藏文件名/速度，进度条吃满剩余宽度*/
  .ft .upname, .ft .upspd{ display:none; }
  .ft .upbar{ max-width:none; }
  .modal{ padding: var(--space-3); }
}
@media (prefers-reduced-motion: reduce){
  *{ transition:none !important; animation:none !important; }
}
/* ============================================================
   生产接入：保留现有 DOM/JS 的类名，映射到终端组件
   ============================================================*/

/* 图标按钮通用（当前 JS 的 #refresh/#theme/#filterBtn）*/
.icon{
  position:relative;
  width:var(--icon-btn); height:var(--icon-btn); display:grid; place-items:center;
  padding:0;
  border: var(--border-w) solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  cursor:pointer;
  border-radius: var(--radius-sm);
  transition: color var(--dur-fast), border-color var(--dur-fast);
  flex:none;
}
.icon:hover{ color: var(--color-accent); border-color: var(--color-accent); }
.icon::before{ content:""; position:absolute; inset:calc((var(--hit) - var(--icon-btn)) / -2); }
/* 原生 button 默认 padding 1px 6px；图标按钮必须清零，否则 16px 图标会右移 3px。
   .x 还缺 display:grid 时（部分容器规则只写了宽高），block SVG 会贴左 2px。*/
.x{ display:grid; place-items:center; padding:0; }

/* 侧栏：当前 JS 生成 .frow；桌面显示 filters/clear，手机变 sheet*/
.sd .sdhead{
  display:flex; align-items:center; gap: var(--space-2);
  padding:0 var(--space-3) var(--space-1);
  color: var(--color-text-tertiary); font-size: var(--text-xs);
  letter-spacing:.14em; text-transform:uppercase;
}
.sd .sdhead .sdactions{ margin-left:auto; display:flex; align-items:center; gap:var(--space-2); }
.sd .sdhead .clr{
  border:0; background:none; color: var(--color-text-secondary);
  font:inherit; font-size: var(--text-xs); line-height:1.2; cursor:pointer; padding:0;
  border-bottom: var(--border-w) dotted currentColor;
}
.sd .sdhead .clr:hover{ color: var(--color-accent); }
.sd .sdhead .eye{
  width:18px; height:18px; display:grid; place-items:center; padding:0;
  border:0; background:none; color:var(--color-text-secondary); cursor:pointer;
}
.sd .sdhead .eye:hover{ color:var(--color-accent); }
.sd .sdhead .eye svg{ width:16px; height:16px; }
.sd .sdhead .x{ display:none; }
.sd .frow{
  display:flex; align-items:center; gap: var(--space-2);
  position:relative;
  width:100%; padding:2px var(--space-3);
  background:none; border:0; border-radius:0;
  color: var(--color-text); font-size: var(--text-sm); text-align:left;
  cursor:pointer;
}
.sd .frow:hover{ background: var(--color-accent-soft); color: var(--color-accent); }
.sd .frow.on{ color: var(--color-accent); font-weight:500; }
.sd .frow .dot{ width:var(--dot-sm); height:var(--dot-sm); border-radius:50%; background:currentColor; opacity:.55; flex:none; }
/* SYSTEM 行只留 caret 槽的 3px 暗点；隐藏 frow 默认圆点，避免双标记*/
.sd .frow.sys .dot{ display:none; }
/* 目录树的展开箭头（复用 chevron-right，展开时旋转 90°；空位保持对齐）*/
.sd .frow .car{
  width:14px; height:14px; flex:none; color: var(--color-text-tertiary);
  display:inline-flex; align-items:center; justify-content:center;
  margin-left:calc(var(--space-1) * -1); margin-right:calc(var(--space-2) * -1);
  transition: transform var(--dur-fast);
}
/* 类名不要用 .empty——全局空态 `.empty` 有 40px padding，会把无子目录的行撑高*/
/* caret 槽恒在；叶子用 3px 暗点，不显示可点箭头、不旋转*/
.sd .frow .car.leaf{ visibility:visible; }
.sd .frow .car.leaf::before{ content:""; width:3px; height:3px; border-radius:50%;
  background:currentColor; opacity:.35; }
.sd .frow .car.open{ transform: rotate(90deg); }
.sd .frow .lb2{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; direction:rtl; text-align:left; }
.sd .frow .lb2 bdi{ unicode-bidi:isolate; }
.sd .frow .n{ margin-left:auto; color: var(--color-text-tertiary); font-size: var(--text-xs); font-variant-numeric:tabular-nums; }
.sd .frow.on .n{ color: var(--color-accent); }

/* PC 侧栏 DIR 树的 1px 直角引导线；dirNode 按 depth 插入 .gv/.gh*/
.sd .frow .guides{
  position:absolute; left:0; right:0; top:0; bottom:0;
  pointer-events:none; z-index:0; opacity:.55;
}
.sd .frow .guides .gv{
  position:absolute; top:0; bottom:0; width:1px;
  background:var(--color-text-tertiary);
}
.sd .frow .guides .gh{
  position:absolute; top:50%; height:1px;
  background:var(--color-text-tertiary);
}
.sd .frow > .car, .sd .frow > .dot, .sd .frow > .lb2, .sd .frow > .n{
  position:relative; z-index:1;
}

/* PC 侧栏右缘拖拽条；宽度由 --sidebar-w 控制*/
.sd-resizer{
  position:absolute; top:0; left:calc(var(--sidebar-w) - 3px);
  width:6px; height:100%; cursor:col-resize; z-index:6;
  touch-action:none;
}
.sd-resizer::before{
  content:""; position:absolute; top:50%; left:50%;
  width:3px; height:34px; transform:translate(-50%,-50%);
  border-radius:2px; background:var(--color-text-tertiary); opacity:.28;
}
.sd-resizer:hover::before, .sd-resizer:active::before{
  opacity:.8; background:var(--color-accent);
}
html.sd-resizing, html.sd-resizing *{ cursor:col-resize !important; user-select:none !important; }
html.sd-off .sd-resizer, html.pv-full .sd-resizer, html.share-mode .sd-resizer{ display:none; }
@media (max-width:820px){
  .sd .frow .guides{ display:none; }
  .sd-resizer{ display:none; }
}
/* 面包屑（当前 renderCrumb 生成 .crumbrow/.cseg/.up）*/
.crumbrow{ display:flex; align-items:center; gap: var(--space-1); min-width:0; overflow:hidden;
  font-size: var(--text-sm); }
.crumbrow .up{
  width:var(--control-xs); height:var(--control-xs); display:grid; place-items:center; padding:0;
  position:relative; border:0; background:none;
  color: var(--color-text-secondary); cursor:pointer;
  font-size: var(--text-sm); flex:none;
}
.crumbrow .up::before{ content:""; position:absolute; inset:-7px; }
.crumbrow .up:hover:not(:disabled){ color: var(--color-accent); }
.crumbrow .up:disabled{ opacity:.35; cursor:default; }
.crumbrow .cseg{
  border:0; background:none; color: var(--color-text-secondary);
  font:inherit; font-size: var(--text-sm); padding:0 var(--space-1); cursor:pointer;
  white-space:nowrap; max-width:28vw; min-width:0; flex:0 1 auto;
  overflow:hidden; text-overflow:ellipsis;
}
.crumbrow .cseg:hover{ color: var(--color-accent); }
.crumbrow .cseg.on{ color: var(--color-accent); cursor:default; }
.crumbrow .csep{ color: var(--color-text-tertiary); }

/* 返回 ↰ 的中心对齐表格图标列里的文件夹图标（实测 +7/+11 后 ±1px），
   面包屑文字随之后移 2–3px（不再强制与名字列逐像素相等）*/
.stat #crumb{ margin-left: 7px; }
@media (max-width:820px){ .stat #crumb{ margin-left: 11px; } }

/* stat 里的全选、计数、排序、视图*/
.stat .pickall{ display:flex; align-items:center; flex:none;
  /* 抵消 .stat 与表格首列 td 的 4px 内边距差；左右成对，外层宽度不变*/
  margin-left: calc(var(--space-2) - var(--space-3));
  margin-right: calc(var(--space-3) - var(--space-2)); }
.stat .cnt{ color: var(--color-text-secondary); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.stat .cnt b{ color: var(--color-text); font-weight:400; }
.sortwrap{ display:inline-flex; align-items:center; gap: var(--space-1); color: var(--color-text-tertiary); font-size: var(--text-xs); white-space:nowrap; }
.sortwrap select{
  background:transparent; color: var(--color-text-secondary);
  border:0; border-radius:0; outline:0;
  font:inherit; font-size: var(--text-xs); padding:0; height:auto;
  appearance:none; -webkit-appearance:none;
}
.sortdir{ border:0; background:none; color: var(--color-text-secondary); cursor:pointer; font:inherit; font-size: var(--text-xs); padding:0 var(--space-1); }
.sortdir:hover{ color: var(--color-accent); }
/* 桌面 .stat 右内距 12 比行动作列 8 多 4px；右移排序箭头，命中盒与行尾 → 重合*/
.stat .sortdir{ position:relative; left:var(--space-1); }
@media (max-width:820px){ .stat .sortdir{ left:0; } }
#seg{ display:inline-flex; gap: var(--space-1); }

/* 列表：保留 table（td.name/.c-icon/.acts 等被 JS 与手机详情复用）*/
#content{ flex:1; min-height:0; overflow-y:auto; overflow-x:hidden; }
#content table.filelist{ width:100%; border-collapse:collapse; table-layout:fixed; font-size: var(--text-sm); }
#content table.filelist thead th.c-type,
#content table.filelist thead th.c-size,
#content table.filelist thead th.c-time{ text-align:var(--align-num); }
#content table.filelist thead th{
  height: var(--hdr-h); padding:0 var(--space-2);
  font-size: var(--text-xs); font-weight:400; letter-spacing:.1em; text-transform:uppercase;
  color: var(--color-text-tertiary); text-align:var(--align-name); white-space:nowrap;
  border-bottom: var(--border-w) dashed var(--color-border);
  background: var(--color-surface);
  position:sticky; top:0; z-index:var(--z-sticky);
}
#content table.filelist tbody tr{
  height: var(--row-h);
  border-bottom: var(--border-w) solid transparent;
  transition: background var(--dur-fast), color var(--dur-fast);
}
#content table.filelist tbody tr:hover{ background: var(--color-accent-soft); }
#content table.filelist td{ padding:0 var(--space-2); height: var(--row-h); vertical-align:middle; }
#content table.filelist td.c-icon{ width:var(--col-icon); text-align:center; color: var(--color-text-tertiary); }
#content table.filelist td.c-icon svg{ display:inline-block; vertical-align:middle; }
#content table.filelist td.name{ overflow:hidden; }
#content table.filelist td.name a{ color:inherit; text-decoration:none; display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#content table.filelist td.name a:hover{ text-decoration:underline; text-underline-offset:2px; }
#content table.filelist td.name .sub{ display:none; }
#content table.filelist td.c-type{ color: var(--color-text-secondary); font-size: var(--text-xs); text-align:var(--align-num); }
#content table.filelist td.dim{ color: var(--color-text-secondary); font-size: var(--text-xs); text-align:var(--align-num); font-variant-numeric:tabular-nums; white-space:nowrap; }
#content table.filelist td.acts{ text-align:var(--align-acts); white-space:nowrap; }
#content table.filelist td.acts a{ color: var(--color-text-secondary); text-decoration:none; font-size: var(--text-sm); padding:0 var(--space-1); opacity:.55; }
#content table.filelist tr:hover td.acts a, #content table.filelist tr.cur-row td.acts a{ opacity:1; }
#content table.filelist td.acts a:hover{ color: var(--color-accent); }

/* `.cbx` 是 inline-block，默认 baseline 会把它放在基线上（基线下方还有字体下沿
   空间），实测比同行的类型图标高约 2.8px——用户真机判为“勾选框没和文件图标/文件名居中”。
   表格行内统一按 middle 对齐，与 `td.c-icon svg` 的 vertical-align:middle 同一条中心线。
   只作用于 table.filelist；网格卡片 `.pick` 的勾选框位置（贴 8px 内边距）保持不变。*/
#content table.filelist .cbx{ vertical-align:middle; }

/* 行状态：当前行反色；多选柔和底 + 左条；已提交左条*/
#content table.filelist tr.sel{ background: var(--color-accent-soft); }
#content table.filelist tr.sel td:first-child{ box-shadow: inset 2px 0 var(--color-accent); }
#content table.filelist tr.cur-row{ background: var(--color-selection-bg); color: var(--color-selection-fg); }
#content table.filelist tr.cur-row td.name a,
#content table.filelist tr.cur-row td.c-type,
#content table.filelist tr.cur-row td.dim,
#content table.filelist tr.cur-row td.acts a,
#content table.filelist tr.cur-row td.c-icon{ color: var(--color-selection-fg); }
#content table.filelist tr.cur-row td.c-type,
#content table.filelist tr.cur-row td.dim,
#content table.filelist tr.cur-row td.acts a,
#content table.filelist tr.cur-row td.c-icon{ opacity:.78; }

/* 自绘复选框（原 .cbx 是 18px；终端版 14px，命中区仍 32px）*/
.cbx{
  appearance:none; -webkit-appearance:none;
  width:var(--cbx-size); height:var(--cbx-size); flex:none; margin:0; position:relative;
  border: var(--border-w) solid var(--color-border);
  background: var(--color-surface);
  border-radius: var(--radius-sm);
  cursor:pointer;
}
.cbx::before{ content:""; position:absolute; inset:calc((var(--cbx-hit) - var(--cbx-size)) / -2); }
.cbx:hover{ border-color: var(--color-accent); }
.cbx:checked{ background: var(--color-accent); border-color: var(--color-accent); }
.cbx:checked::after{
  content:""; position:absolute; inset:0; background:var(--color-on-accent);
  -webkit-mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 14 14'%3E%3Cpath d='M3 7.5l2.5 2.5L11 4.5' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/var(--cbx-mark) var(--cbx-mark) no-repeat;
  mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 14 14'%3E%3Cpath d='M3 7.5l2.5 2.5L11 4.5' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/var(--cbx-mark) var(--cbx-mark) no-repeat;
}
.cbx:indeterminate{ background: var(--color-accent); border-color: var(--color-accent); }
.cbx:indeterminate::after{
  content:""; position:absolute; inset:0;
  background:linear-gradient(var(--color-on-accent),var(--color-on-accent)) center/var(--cbx-dash-w) var(--cbx-dash-h) no-repeat;
}

/* 网格卡片：当前 JS 用 .card；映射到终端卡片*/
#content .grid{ display:grid; grid-template-columns:repeat(auto-fill,minmax(var(--grid-min), 1fr)); gap: var(--space-3); padding: var(--space-3); align-content:start; }
#content .card{
  position:relative; display:flex; flex-direction:column; cursor:pointer;
  background: var(--color-surface); border: var(--border-w) solid var(--color-border);
  border-radius: var(--radius-sm); overflow:hidden;
  transition: border-color var(--dur-fast), background var(--dur-fast);
}
#content .card:hover{ border-color: var(--color-accent); }
#content .card.sel{ border-color: var(--color-accent); background: var(--color-accent-soft); box-shadow: inset 0 -2px var(--color-accent); }
#content .card.cur-row{ border-color: var(--color-accent); box-shadow: 0 0 0 1px var(--color-accent) inset; }
#content .card .thumb{ height:72px; display:grid; place-items:center; background: var(--color-surface-muted); border-bottom: var(--border-w) solid var(--color-border); overflow:hidden; color: var(--color-text-tertiary); font-size: var(--text-xl); }
#content .card .thumb img{ width:100%; height:100%; object-fit:cover; display:block; }
#content .card .info{ padding: var(--space-2); min-width:0; }
#content .card .nm{ font-size: var(--text-sm); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#content .card .nm a{ color:inherit; text-decoration:none; display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#content .card .pt{ display:none; }
#content .card .mt{ font-size: var(--text-xs); color: var(--color-text-tertiary); margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
#content .card .pick{ position:absolute; top: var(--space-1); left: var(--space-1); z-index:var(--z-sticky); }

/* 分页 footer：当前 JS 生成按钮/选择器，补类名*/
#pager.foot{ display:flex; align-items:center; gap: var(--space-2); }
/* 分页文本化——页码是虚线文字按钮，不再是方块*/
#pager button{
  min-width:0; height:auto; padding:0 var(--space-1);
  border:0; border-bottom: var(--border-w) dotted currentColor;
  background:none; color: var(--color-text-secondary);
  font:inherit; font-size: var(--text-sm); line-height:1.2; cursor:pointer; border-radius:0;
}
#pager button:hover:not(:disabled){ color: var(--color-accent); }
#pager button:disabled{ opacity:.4; cursor:not-allowed; }
#pager button.cur{ color: var(--color-accent); }
#pager .nav{ display:flex; align-items:center; gap: var(--space-1); }
#pager .pages{ font-variant-numeric:tabular-nums; white-space:nowrap; }
#pager .sep{ color: var(--color-text-tertiary); font-size: var(--text-xs); }
#pager .pgsize{ gap:0; }
/* 每页条数 = 文本按钮（100/page），点击循环 100→300→500→1000*/
#pager .sz{
  border:0; border-bottom: var(--border-w) dotted currentColor; background:none;
  color: var(--color-text-tertiary); font-size: var(--text-xs); line-height:1.3;
  padding:0; cursor:pointer;
}
#pager .sz:hover{ color: var(--color-accent); }
#pager select{
  border:0; border-bottom: var(--border-w) dotted currentColor;
  background:none; color: var(--color-text-secondary);
  font:inherit; font-size: var(--text-xs); line-height:1.2; padding:0; height:auto;
  appearance:none; -webkit-appearance:none;
}

/* 选中条：当前 JS 仍用 #actionbar；改成内嵌常驻*/
#actionbar{ position:static; left:auto; right:auto; bottom:auto; transform:none; display:flex; align-items:center; gap: var(--space-2); padding: var(--space-2) var(--space-3); border-top: var(--border-w) solid var(--color-border); background: var(--color-surface-muted); flex:none; }
#actionbar button:disabled{ opacity:.4; cursor:not-allowed; }

#pvBody{ flex:1; min-height:0; min-width:0; overflow:auto; padding:0; display:flex; align-items:center; justify-content:center; background: var(--color-canvas); outline:none; }
#pvBody .view{ max-width:100%; max-height:100%; }
#pvBody .viewwrap{ width:100%; height:100%; display:grid; place-items:center; overflow:hidden; }
#pvBody iframe.view{ width:100%; height:100%; border:0; background:transparent; }
#pvBody pre.txt{ margin:0; width:100%; height:100%; overflow:auto; padding: var(--space-4); font-family: var(--font-mono); font-size: var(--text-sm); line-height: var(--leading-base); color: var(--color-text); background: var(--color-surface); white-space:pre-wrap; overflow-wrap:anywhere; }
/* 灯箱编辑态——textarea 原生 undo/IME，footer 只留“已修改”指示（出口由 eye/× 定义）。
   mobile 16px 是 iOS 聚焦不缩放的最低阈值，属平台约束而非设计尺寸。*/

/* 源码行号（只读文本预览；与 reflow 互斥，按源码行编号）*/
#pvBody pre.txt.ln{ padding-left: calc(var(--ln-w,5ch) + var(--space-3)); }
#pvBody pre.txt.ln .lnr{ display:block; position:relative; }
#pvBody pre.txt.ln .lnr::before{ content:attr(data-n); position:absolute;
  left: calc(var(--space-1) - (var(--ln-w,5ch) + var(--space-3)));
  width: var(--ln-w,5ch); text-align:right;
  color: var(--color-text-tertiary); line-height: var(--leading-base);
  user-select:none; pointer-events:none; }
#pvBody .lb-ed{ width:100%; height:100%; display:flex; flex-direction:column; gap: var(--space-1); }
#pvBody .lb-ta{ flex:1; min-height:0; width:100%; resize:none; box-sizing:border-box; border:0; border-radius:0; background: var(--color-surface); color: var(--color-text); font-family: var(--font-mono); font-size: var(--text-sm); line-height: var(--leading-base); padding: var(--space-4); outline:none; }
/* 编辑态源码行号 gutter；仅 PC + lines 开时由 JS 插入，wrap=off 保证逐源行对齐。
   gutter 盒子固定、由 JS 同步自身 scrollTop（不再 translateY 整块位移）。*/
#pvBody .lb-ed.has-ln{ flex-direction:row; gap:0; align-items:stretch; }
#pvBody .lb-ln{ flex:0 0 auto; box-sizing:border-box; height:100%; margin:0;
  width: calc(var(--ln-w,2ch) + var(--space-5));
  padding: var(--space-4) var(--space-2) var(--space-4) var(--space-3);
  color: var(--color-text-tertiary); background: var(--color-surface);
  font-family: var(--font-mono); font-size: var(--text-sm); line-height: var(--leading-base);
  font-variant-numeric: tabular-nums; text-align:right; white-space:pre;
  overflow:hidden; user-select:none; }
#pvBody .lb-ed.has-ln .lb-ta{ width:auto; flex:1 1 auto; padding-left: var(--space-3); }
/* Markdown 渲染（灯箱内）；所有颜色/间距来自 token*/
#pvBody .md{ width:100%; height:100%; overflow:auto; padding: var(--space-4); background: var(--color-surface); color: var(--color-text); font-family: var(--font-ui); font-size: var(--text-sm); line-height: var(--leading-base); text-align:left; align-self:stretch; overflow-wrap:anywhere; }
#pvBody .md > :first-child{ margin-top:0; }
#pvBody .md h1,#pvBody .md h2,#pvBody .md h3,#pvBody .md h4,#pvBody .md h5,#pvBody .md h6{ line-height: var(--leading-tight); margin: var(--space-4) 0 var(--space-2); font-weight:600; }
#pvBody .md h1{ font-size: var(--text-2xl); }
#pvBody .md h2{ font-size: var(--text-xl); }
#pvBody .md h3{ font-size: var(--text-lg); }
#pvBody .md h4,#pvBody .md h5,#pvBody .md h6{ font-size: var(--text-sm); }
#pvBody .md p{ margin: 0 0 var(--space-3); }
#pvBody .md ul,#pvBody .md ol{ margin: 0 0 var(--space-3); padding-left: var(--space-6); }
#pvBody .md li{ margin: var(--space-1) 0; }
#pvBody .md li > ul,#pvBody .md li > ol{ margin: var(--space-1) 0; }
#pvBody .md code{ font-family: var(--font-mono); font-size: var(--text-xs); background: var(--color-surface-muted); padding: 0 var(--space-1); border-radius: var(--radius-sm); }
#pvBody .md pre{ margin: 0 0 var(--space-3); padding: var(--space-3); overflow:auto; background: var(--color-surface-muted); border: var(--border-w) solid var(--color-border); border-radius: var(--radius-sm); }
#pvBody .md pre code{ background:none; padding:0; border:0; font-size: var(--text-xs); white-space:pre; }
#pvBody .md blockquote{ margin: 0 0 var(--space-3); padding-left: var(--space-3); border-left: 2px solid var(--color-accent); color: var(--color-text-secondary); }
#pvBody .md a{ color: var(--color-accent); }
#pvBody .md hr{ border:0; border-top: var(--border-w) solid var(--color-border); margin: var(--space-4) 0; }
#pvBody .md .md-table{ overflow:auto; margin: 0 0 var(--space-3); }
#pvBody .md table{ border-collapse:collapse; width:100%; }
#pvBody .md th,#pvBody .md td{ border: var(--border-w) solid var(--color-border); padding: var(--space-1) var(--space-2); vertical-align:top; }
#pvBody .md th{ background: var(--color-surface-muted); font-weight:600; }
#pvBody .md img{ max-width:100%; border-radius: var(--radius-sm); }
#pvBody .md .md-task{ vertical-align:middle; margin-right: var(--space-1); opacity:.7; }
/* 可写根的任务框可点击（只读/分享/超限仍是 disabled）。*/
#pvBody .md .md-task:not(:disabled){ opacity:1; cursor:pointer; accent-color: var(--color-accent); }

/* 围栏语言角标 + 轻量高亮（颜色全部取 token）*/
#pvBody .md pre.md-code[data-lang]{ position:relative; padding-top: calc(var(--space-2) + var(--text-xs) * 1.4); }
#pvBody .md pre.md-code[data-lang]::before{ content:attr(data-lang); position:absolute; top:var(--space-1); right:var(--space-2); color:var(--color-text-tertiary); font-size:var(--text-xs); line-height:1; user-select:none; }
#pvBody .md .tok-k{ color:var(--color-accent); }
#pvBody .md .tok-s{ color:var(--color-warning); }
#pvBody .md .tok-c{ color:var(--color-text-tertiary); }
#pvBody .md .tok-n{ color:var(--color-info); }
#pvBody .md .tok-f{ color:var(--color-violet); }
#pvBody .md .tok-t{ color:var(--color-warning); }
#pvBody .md .tok-p{ color:var(--color-info); }
#pvBody .md .fnref{ font-size:var(--text-xs); vertical-align:super; line-height:0; }
#pvBody .md .fnref a{ color:var(--color-accent); text-decoration:none; }
#pvBody .md .md-footnotes{ margin-top:var(--space-3); font-size:var(--text-xs); color:var(--color-text-secondary); }
#pvBody .md .md-footnotes ol{ padding-left:var(--space-6); }
#pvBody .md .md-footnotes li{ margin:var(--space-1) 0; }
#pvBody .md .fn-back{ color:var(--color-text-tertiary); text-decoration:none; }
@media (max-width:820px){ #pvBody .md{ padding: var(--space-2); } }
@media (max-width:820px){ .pvhead{ gap: var(--space-2); } .pvh-facts #lbMeta{ display:none; } }
@media (max-width:820px){ #pvBody .lb-ta{ font-size:16px; } }
/* iOS Safari 聚焦 <16px 输入框会自动放大；命令栏输入框在手机上固定 16px。
   保留双指缩放，不改 viewport；桌面仍 13px。*/
@media (max-width:820px){ .cmd input{ font-size:16px; } }

/* 手机详情：当前 .xsheet 套 sheet 外观*/
.xsheet{ position:fixed; left:0; right:0; bottom:0; z-index:var(--z-sheet); max-height:var(--sheet-max); display:flex; flex-direction:column; background: var(--color-surface); border-top: var(--border-w) solid var(--color-border); box-shadow: var(--shadow-drawer); transform:translateY(100%); transition: transform var(--dur-base) var(--ease-out); }
.xsheet.open{ transform:translateY(0); }
.xsheet .xh{ display:flex; align-items:center; gap: var(--space-2); padding: var(--space-2) var(--space-3); border-bottom: var(--border-w) solid var(--color-border); background: var(--color-surface-muted); font-size: var(--text-sm); }
.xsheet .xh b{ color: var(--color-accent); font-weight:400; }
.xsheet .xh .x{ margin-left:auto; width:var(--control-sm); height:var(--control-sm); border: var(--border-w) solid var(--color-border); background: var(--color-surface); color: var(--color-text-secondary); border-radius: var(--radius-sm); cursor:pointer; }
.xsheet .xmeta, .xsheet .xpath{ margin:0; padding: var(--space-1) var(--space-3); font-size: var(--text-sm); color: var(--color-text-secondary); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.xsheet .xpath{ color: var(--color-text-tertiary); font-size: var(--text-xs); }
.xsheet .xacts{ padding: var(--space-2) var(--space-3); border-top: var(--border-w) solid var(--color-border); display:flex; align-items:baseline; gap: var(--space-2); justify-content:flex-end; }
.xsheet .xb{ border:0; border-bottom: var(--border-w) dotted currentColor; background:none; color: var(--color-text); padding:0; font-size: var(--text-sm); line-height:1.2; border-radius:0; text-decoration:none; cursor:pointer; }
.xsheet .xb:hover{ color:var(--color-accent); }
.xsheet .xb.p{ color: var(--color-accent); }

/* 遮罩 / toast：当前 JS 用 .show*/
.mask{ display:none; }
.mask.show{ display:block; }
.scrim{ display:none; }
.scrim.show{ display:block; }
.toast{ opacity:0; }
.toast.show{ opacity:1; animation: toastIn var(--dur-base) var(--ease-out); }

/* noscript 兜底*/
.ns{ padding: var(--space-6) var(--space-5); max-width:900px; margin:0 auto; font-size: var(--text-sm); }
.ns h2{ font-size: var(--text-lg); font-weight:400; color: var(--color-text); }
.ns ul{ padding-left: var(--space-4); line-height: var(--leading-base); }
.ns a{ color: var(--color-accent); }
.sr-only{ position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }

/* 手机：表格只留 复选框/图标/名称；卡片、侧栏 sheet、分页*/
@media (max-width:820px){
  #actionbar{ flex-wrap:nowrap; gap: var(--space-1);
    padding: var(--space-1); }
  /* dock 溢出时横滑（隐藏滚动条）；按钮/分隔符不压缩，sel 固定左侧*/
  #actionbar .sp{ flex-wrap:nowrap; overflow-x:auto; overflow-y:hidden;
    scrollbar-width:none; -webkit-overflow-scrolling:touch; min-width:0;
    padding-right: var(--space-2); }
  #actionbar .sp::-webkit-scrollbar{ display:none; }
  #actionbar .sp > *{ flex:none; }
  /* 列表右侧留 12px gutter，overlay 滚动条不再被 sticky 表头盖住*/
  #content table.filelist{ width:calc(100% - 12px); }
  /* 手机端面包屑横滑（隐藏滚动条），祖先段不再截断；JS 渲染后停最右*/
  .crumbrow{ overflow-x:auto; overflow-y:hidden; scrollbar-width:none;
    -webkit-overflow-scrolling:touch; }
  /* 面包屑横滑时返回 ↰ 固定左侧，祖先段从它下面滚过（背景与 .mn 同色）*/
  .crumbrow .up{ position:sticky; left:0; z-index:1; background: var(--color-surface); }
  .crumbrow::-webkit-scrollbar{ display:none; }
  .crumbrow .cseg{ max-width:none; flex:none; overflow:visible; text-overflow:clip; }
  .crumbrow .csep{ flex:none; }
  #content table.filelist thead th.c-type, #content table.filelist td.c-type,
  #content table.filelist thead th.c-time, #content table.filelist td.c-time,
  #content table.filelist thead th.c-acts, #content table.filelist td.acts{ display:none; }
  #content table.filelist thead th.dim, #content table.filelist td.dim{ display:none; }
  #content table.filelist tbody tr{ height:var(--row-h-mobile); }
  #content table.filelist td{ padding:0 var(--space-1); }
  #content table.filelist td.name a{ font-size: var(--text-sm); }
  #content .grid{ grid-template-columns:repeat(auto-fill,minmax(var(--grid-min-mobile),1fr)); gap: var(--space-2); padding: var(--space-2); }
}

/* 手机修正：筛选入口、隐藏残余列、sheet 关闭按钮*/
@media (max-width:820px){
  #content table.filelist thead th.c-size{ display:none; }
  .sd.sheet .sdhead .x{ display:grid; place-items:center; margin-left:var(--space-1); }
}
/* 类型图标配色*/
.ticon.t-img{ color: var(--color-info); }
.ticon.t-video{ color: var(--color-violet); }
.ticon.t-audio{ color: var(--color-orange); }
.ticon.t-html{ color: var(--color-text-secondary); }
.ticon.t-txt{ color: var(--color-text-secondary); }
.ticon.t-disk{ color: var(--color-warning); }
.ticon.t-other{ color: var(--color-text-tertiary); }
.ficon{ color: var(--color-warning); }

/* 滚动条自绘：细圆角、默认隐形、悬停显形；触屏常显。
   Markdown 主滚动区与其中的代码块/表格同样纳入；此前只有 txt/编辑框有规则。*/
#content,#sidebar,#pvBody pre.txt,#pvBody .lb-ta,#pvBody .md,#pvBody .md pre,#pvBody .md .md-table{ scrollbar-width:thin; scrollbar-color:transparent transparent; }
#content:hover,#sidebar:hover,#pvBody pre.txt:hover,#pvBody .lb-ta:hover,#pvBody .md:hover,#pvBody .md pre:hover,#pvBody .md .md-table:hover{
  scrollbar-color: color-mix(in srgb, var(--color-text-tertiary) 45%, transparent) transparent; }
#content::-webkit-scrollbar,#sidebar::-webkit-scrollbar,#pvBody pre.txt::-webkit-scrollbar,#pvBody .lb-ta::-webkit-scrollbar,#pvBody .md::-webkit-scrollbar,#pvBody .md pre::-webkit-scrollbar,#pvBody .md .md-table::-webkit-scrollbar{ width:12px; height:12px; }
#content::-webkit-scrollbar-track,#sidebar::-webkit-scrollbar-track,#pvBody pre.txt::-webkit-scrollbar-track,#pvBody .lb-ta::-webkit-scrollbar-track,#pvBody .md::-webkit-scrollbar-track,#pvBody .md pre::-webkit-scrollbar-track,#pvBody .md .md-table::-webkit-scrollbar-track{ background:transparent; }
#content::-webkit-scrollbar-thumb,#sidebar::-webkit-scrollbar-thumb,#pvBody pre.txt::-webkit-scrollbar-thumb,#pvBody .lb-ta::-webkit-scrollbar-thumb,#pvBody .md::-webkit-scrollbar-thumb,#pvBody .md pre::-webkit-scrollbar-thumb,#pvBody .md .md-table::-webkit-scrollbar-thumb{
  background:transparent; border:3px solid transparent; background-clip:padding-box; border-radius:var(--radius-full); }
#content:hover::-webkit-scrollbar-thumb,#sidebar:hover::-webkit-scrollbar-thumb,#pvBody pre.txt:hover::-webkit-scrollbar-thumb,#pvBody .lb-ta:hover::-webkit-scrollbar-thumb,#pvBody .md:hover::-webkit-scrollbar-thumb,#pvBody .md pre:hover::-webkit-scrollbar-thumb,#pvBody .md .md-table:hover::-webkit-scrollbar-thumb{
  background: color-mix(in srgb, var(--color-text-tertiary) 45%, transparent); background-clip:padding-box; }
#content::-webkit-scrollbar-thumb:hover,#sidebar::-webkit-scrollbar-thumb:hover,#pvBody pre.txt::-webkit-scrollbar-thumb:hover,#pvBody .lb-ta::-webkit-scrollbar-thumb:hover,#pvBody .md::-webkit-scrollbar-thumb:hover,#pvBody .md pre::-webkit-scrollbar-thumb:hover,#pvBody .md .md-table::-webkit-scrollbar-thumb:hover{
  background: color-mix(in srgb, var(--color-text-tertiary) 75%, transparent); background-clip:padding-box; }
@media (hover:none){
  #content,#sidebar,#pvBody pre.txt,#pvBody .lb-ta,#pvBody .md,#pvBody .md pre,#pvBody .md .md-table{ scrollbar-color: color-mix(in srgb, var(--color-text-tertiary) 45%, transparent) transparent; }
  #content::-webkit-scrollbar-thumb,#sidebar::-webkit-scrollbar-thumb,#pvBody pre.txt::-webkit-scrollbar-thumb,#pvBody .lb-ta::-webkit-scrollbar-thumb,#pvBody .md::-webkit-scrollbar-thumb,#pvBody .md pre::-webkit-scrollbar-thumb,#pvBody .md .md-table::-webkit-scrollbar-thumb{
    background: color-mix(in srgb, var(--color-text-tertiary) 45%, transparent); background-clip:padding-box; }
}

/* 当前行/选中行被 hover 时不得让 hover 底色盖掉反色（否则白字落在浅底上不可见）*/
#content table.filelist tbody tr.cur-row:hover{ background: var(--color-selection-bg); }
#content table.filelist tbody tr.sel:hover{ background: var(--color-accent-soft); }

/* ≥1920px 满宽（保留 .app 的 20px 外框，窗口边框/圆角不拆）*/
@media (min-width:1920px){ .win{ width:100%; } }

html.zoom .app{ padding:0; }
html.zoom .win{ width:100%; height:100vh; height:100dvh; max-height:none; border:0; border-radius:0; box-shadow:none; }
/* 预览全屏——只保留预览头 + dock，隐藏顶栏/命令行/侧栏与列表框架。
   与绿灯 zoom 独立：退出预览即移除，不写 localStorage。*/
html.pv-full .app{ padding:0; }
html.pv-full .win{ width:100%; height:100vh; height:100dvh; max-height:none; border:0; border-radius:0; box-shadow:none; }
html.pv-full .tb, html.pv-full .cmd, html.pv-full .sd{ display:none; }
html.pv-full .bd{ grid-template-columns:minmax(0,1fr); }
/* =====  内联 SVG 图标尺寸 =====*/
.tb .icon svg, .icon svg{ width:var(--icon-sm); height:var(--icon-sm); }
.vbtn svg, .sortdir svg, .x svg, .acts a svg, #pager button svg, #pvActs svg{ width:var(--icon-xs); height:var(--icon-xs); }
.crumbrow .up svg, .chips button svg{ width:var(--icon-xxs); height:var(--icon-xxs); }
.tb .icon svg, .icon svg, .vbtn svg, .sortdir svg, .x svg, .acts a svg,
#pager button svg, #pvActs svg, .crumbrow .up svg, .chips button svg{
  display:block; pointer-events:none;
}

/* 图标容器：inline 链接/按钮里的 block SVG 不得把行撑开*/
td.acts a{ display:inline-flex; align-items:center; justify-content:center; }
.sortdir{ display:inline-grid; place-items:center; }
#pager button{ display:inline-flex; align-items:center; justify-content:center; }
.chips button{ display:inline-flex; align-items:center; justify-content:center; }

/* 行内最后一个动作（下载）右侧呼吸：8px td + 4px a + 4px margin = 16px*/
td.acts a:last-child{ margin-right: var(--space-1); }

/* 行内动作正中：→ / ↓ 共享动作列中心；⤢ 靠左；右侧留空*/
td.acts{ position:relative; display:flex; align-items:center; text-align:left; }
td.acts a:last-child{
  position:absolute; left:50%; top:50%; transform:translate(-50%,-50%);
  margin-right:0;
}

/* 动作组内图标间距 token：→/↓ 共享中心，⤢ 与 ↓ 之间 12px*/
td.acts a:last-child{ margin-right:0; }
td.acts a:first-child:not(:last-child){ margin-right:var(--gap-icon); }
/* =====  创建分享：auth 壳终端弹层（同窗创建/结果） =====*/
.modal .sharemb{ width:min(800px,92vw); max-height:88vh; display:flex; flex-direction:column; }
.smtb{
  /* 与列表表头同层（26px / surface-muted / dashed），不再用 38px 顶栏高*/
  display:flex; align-items:center; gap:var(--space-2); flex:none;
  height:26px;
  padding:0 var(--space-3);
  border-bottom:var(--border-w) dashed var(--color-border);
  background:var(--color-surface-muted); color:var(--color-text-secondary); font-size:var(--text-sm);
}
.smpath{ color:var(--color-text); flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.smpath b{ color:var(--color-accent); font-weight:400; }
/* send/receive 是静态方向指示（选择/位置决定），不是可点 toggle。*/
.smpath .lmode{ display:inline-flex; align-items:baseline; gap:1px; }
.smpath .lmode span{ color:var(--color-text-tertiary); }
.smpath .lmode span.on{ color:var(--color-accent); }
/* 只显示当前方向，暗色反向词与 / 一起隐藏。*/
.smpath .lmode span:not(.on), .smpath .lsep{ display:none; }
.smpath .lsep{ color:var(--color-text-tertiary); }
.smcmd{
  /* 等于主壳命令行 `.cmd`（min-height 38 / 0 12 / surface / text-md），
     min-height 而不是 height：手机上标题+选项会换行，不能被裁掉*/
  flex:none; min-height:var(--cmdbar-h); padding:0 var(--space-3);
  border-bottom:var(--border-w) solid var(--color-border);
  background:var(--color-surface); color:var(--color-text-secondary);
  font-size:var(--text-md); line-height:1.2;
  display:flex; flex-wrap:wrap; align-items:center; gap:4px 8px;
  white-space:normal; overflow:visible; text-overflow:clip;
}
.smcmd .p{ color:var(--color-accent); }
.smcmd .hosting-cmd-paths, .smcmd .share-cmd-paths{ flex:1 1 12ch; min-width:0; color:var(--color-text);
  white-space:normal; overflow-wrap:anywhere; word-break:break-word; }
/* 桌面 flags 直接参与命令行 flex；手机端才成为独立一行*/
.smflags{ display:contents; }
/* `$ share` 后的标题空位——与选项值同一套 dotted 下划线，按内容自动宽度*/
.smcmd .share-title{
  flex:0 0 auto; width:6ch; min-width:6ch; max-width:24ch;
  background:none; border:0; border-bottom:var(--border-w) dotted currentColor;
  color:var(--color-text); font:inherit; font-size:inherit; line-height:1.2;
  padding:0 2px; margin:0;
}
.smcmd .share-title::placeholder{ color:var(--color-text-tertiary); }
.smcmd .share-title:focus{ outline:none; border-bottom-color:var(--color-accent); }
.smcmd .grp{ display:inline-flex; align-items:baseline; gap:6px; }
.smcmd .flg{ color:var(--color-text-tertiary); line-height:1.2; }
.smcmd .tok{
  border:0; background:none; padding:0; font:inherit; color:inherit;
  line-height:1.2; cursor:pointer;
}
.smcmd .tok.val{ color:var(--color-accent); border-bottom:var(--border-w) dotted currentColor; }
.smcmd .tok.edit{ color:var(--color-text-tertiary); border-bottom:var(--border-w) dotted currentColor; }
.smcmd .tok.edit.on{ color:var(--color-accent); }
.smcmd .tok.edit.on b{ color:var(--color-accent); }
.smcmd .tok.val:hover,.smcmd .tok.edit:hover{ color:var(--color-accent); }
.smcmd .tok b{ color:inherit; font-weight:400; letter-spacing:.08em; }
.smbody{ display:flex; flex-direction:column; min-height:0; flex:1; }
/* send/receive 弹层等高；内容不足时留白，不靠内容撑高。*/
.sharemb .smbody{ min-height:180px; }
.smstat{
  display:flex; align-items:center; gap:var(--space-4); flex:none;
  padding:var(--space-2) var(--space-3); border-bottom:var(--border-w) solid var(--color-border);
  color:var(--color-text-secondary); font-size:var(--text-xs);
}
.smstat b{ color:var(--color-text); font-weight:400; }
.smstat .r{ margin-left:auto; color:var(--color-accent); }
.smstat[hidden], .smkv[hidden]{ display:none; }
.smlist{
  overflow-y:auto; overflow-x:hidden; min-height:120px; max-height:42vh;
  border-bottom:var(--border-w) solid var(--color-border);
}
.smlist[hidden]{ display:none; }
.smrow{
  display:grid; grid-template-columns:18px minmax(0,1fr) 60px 76px;
  gap:var(--space-2); align-items:center;
  height:30px; padding:0 var(--space-3); font-size:var(--text-sm);
}
.smrow:hover{ background:var(--color-accent-soft); }
.smrow .ic{ color:var(--color-text-tertiary); text-align:center; }
.smrow .nm{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--color-text); }
.smrow .mt{ color:var(--color-text-secondary); font-size:var(--text-xs); text-align:right; font-variant-numeric:tabular-nums; }
.smres{ display:grid; gap:var(--space-2); padding:var(--space-3); }
.smres[hidden]{ display:none; }
.smkv{
  display:grid; grid-template-columns:64px minmax(0,1fr); gap:var(--space-2);
  align-items:center; font-size:var(--text-sm); color:var(--color-text-secondary);
}
.smkv input{
  width:100%; box-sizing:border-box; background:var(--color-surface);
  border:var(--border-w) solid var(--color-border); color:var(--color-text);
  font:inherit; font-size:var(--text-sm); padding:2px var(--space-2);
}
.smkv b{ color:var(--color-accent); font-weight:400; letter-spacing:.15em; }
/* URL 纯文本（有 copy link），与 code 值同列左对齐*/.smurl{
  color:var(--color-text); word-break:break-all; overflow-wrap:anywhere;
}
/* 结果态两列——左列信息、右列二维码；≤820 仍单列，loopback 提示占整行*/
.smrgrid{ display:grid; gap:var(--space-3); align-items:start; }
.smrfields{ display:grid; gap:var(--space-2); min-width:0; }
@media (max-width:820px){
  /* 创建态——flags 独占一行，缩进对齐 send；结果态 A——紧凑单列、QR 居中*/
  .smflags{
    display:flex; flex-wrap:wrap; align-items:baseline;
    gap:2px 6px; flex-basis:100%; margin-left:2.2ch; font-size:var(--text-sm);
  }
  .smflags .grp{ display:flex; align-items:baseline; gap:3px; }
  .sharemb .smbody{ min-height:0; }
  .smres{ padding-bottom:var(--space-2); }
  .smqr{ justify-content:center; }
  .smqr img{ width:120px; height:120px; }
  /* 手机选中行整行实心（与分享页一致），勾选框融入高亮*/
  #content table.filelist tbody tr.sel,
  #content table.filelist tbody tr.sel:hover{
    background:var(--color-selection-bg); color:var(--color-selection-fg);
  }
  #content table.filelist tbody tr.sel td.name a,
  #content table.filelist tbody tr.sel td.c-type,
  #content table.filelist tbody tr.sel td.dim,
  #content table.filelist tbody tr.sel td.acts a,
  #content table.filelist tbody tr.sel td.c-icon{ color:var(--color-selection-fg); }
  #content table.filelist tbody tr.sel td.c-type,
  #content table.filelist tbody tr.sel td.dim,
  #content table.filelist tbody tr.sel td.acts a,
  #content table.filelist tbody tr.sel td.c-icon{ opacity:.78; }
  #content table.filelist tbody tr.sel td:first-child{ box-shadow:none; }
  /* 保留：当前行（tr.cur-row）勾选框仍走普通 accent/on-accent，不做透明覆盖；
      只处理选中行，让实心底上的勾可见且不留白块。*/
  #content table.filelist tbody tr.sel .cbx{
    background:transparent; border-color:var(--color-selection-fg);
  }
  #content table.filelist tbody tr.sel .cbx:checked,
  #content table.filelist tbody tr.sel .cbx:indeterminate{
    background:transparent; border-color:transparent;
  }
  #content table.filelist tbody tr.sel .cbx:checked::after{
    background:var(--color-selection-fg);
  }
  #content table.filelist tbody tr.sel .cbx:indeterminate::after{
    background:linear-gradient(var(--color-selection-fg),var(--color-selection-fg)) center/var(--cbx-dash-w) var(--cbx-dash-h) no-repeat;
  }
}
@media not all and (max-width:820px){
  /* 右列 = 132 白框 + 左右各 12 留白；框在列内居中，左右总留白相等*/
  .smrgrid{ grid-template-columns:minmax(0,1fr) calc(132px + var(--space-3) + var(--space-3)); }
  .smrgrid.loop{ grid-template-columns:minmax(0,1fr); }
  .smqr{ justify-content:center; }
  /* 负 margin 让黑色模块顶部与首行对齐，白留白落到 .smres 的 padding 内*/
  .smqr img{ margin-top:calc(-1 * var(--space-3)); }
}
.smqr{ display:flex; align-items:center; gap:var(--space-3); flex-wrap:wrap; }
.smqr[hidden]{ display:none; }
.smqr img{
  width:132px; height:132px; display:block;
  background:var(--color-qr-bg); padding:var(--space-3);
}
.smqr img[hidden]{ display:none; }
.smqrnote{ color:var(--color-text-tertiary); font-size:var(--text-xs); }
.smqrnote[hidden]{ display:none; }
.smft{
  display:flex; align-items:center; gap:var(--space-2); flex:none;
  height:var(--foot-h); padding:0 var(--space-3); border-top:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted); color:var(--color-text-secondary); font-size:var(--text-sm);
}
.smft .sp{ margin-left:auto; display:flex; align-items:baseline; gap:var(--space-1); }
.smlist{ scrollbar-width:thin; scrollbar-color:transparent transparent; }
.smlist:hover{ scrollbar-color:color-mix(in srgb, var(--color-text-tertiary) 45%, transparent) transparent; }
.smlist::-webkit-scrollbar{ width:12px; height:12px; }
.smlist::-webkit-scrollbar-track{ background:transparent; }
.smlist::-webkit-scrollbar-thumb{
  background:transparent; border:3px solid transparent; background-clip:padding-box;
  border-radius:var(--radius-full);
}
.smlist:hover::-webkit-scrollbar-thumb{
  background:color-mix(in srgb, var(--color-text-tertiary) 45%, transparent);
  background-clip:padding-box;
}
.smlist::-webkit-scrollbar-thumb:hover{
  background:color-mix(in srgb, var(--color-text-tertiary) 75%, transparent);
  background-clip:padding-box;
}
/* 创建弹层不再使用旧 pickrow 表格*/
.share-status{ font-size:var(--text-xs); color:var(--color-warning); }
.share-status.ok{ color:var(--color-accent); }
.share-status.rev{ color:var(--color-text-tertiary); }
.share-status.danger{ color:var(--color-danger); }
#content table.sharelist td.name .sub{
  display:block; color:var(--color-text-tertiary); font-size:var(--text-xs);
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
  /* 两行都按 1.2 行高，标题与文件名之间只留约 2px（pvtog 下划线的密度）*/
  line-height:1.2; margin-top:1px;
}
#content table.sharelist td.name bdi{ display:block; line-height:1.2; }
/* receive 也显示分享页侧栏（FILTERS），沿用默认两列；sd-off/手机断点仍单列。*/
html.recv-mode .mn{ min-width:0; }
#recvCap{ margin-left:var(--space-3); color:var(--color-text-secondary); }
/* CONTENT 吃掉余量，其余列回到 token 宽度（固定布局下固定宽度不足 100% 会被
   浏览器按比例放大——实测 1.6×，--col-pick 38→61）*/
#content table.sharelist th:nth-child(2){ width:auto; }
#content table.sharelist td.acts{ justify-content:flex-end; }
/* shares 下的 edited 子行与编辑历史；子行缩进由 sysRow 按 depth 写入*/
#content table.filelist th.c-edit,
#content table.filelist td.c-edit{ width:calc(var(--col-time) + var(--space-4));
  text-align:center; white-space:nowrap; }
#content table.filelist td.c-edit .share-status{ margin-right:var(--space-2); }
/* EDIT 单元格：数字/·/close 用三栏网格，让 · 落在表头正中*/
#content table.filelist td.c-edit .edit-cell{
  display:grid; grid-template-columns:1fr auto 1fr; align-items:center;
  justify-items:center; width:100%;
}
#content table.filelist td.c-edit .edit-cell .edit-add{ justify-self:end; margin-right:var(--space-1); }
#content table.filelist td.c-edit .edit-cell .b{ justify-self:start; margin-left:var(--space-1); }
/* shares 的 EDIT：0-9 数字（0 灰、1-9 绿）· close/reopen；表头/内容居中*/
#content table.filelist td.c-edit .edit-add{
  border:0; border-bottom:var(--border-w) dotted currentColor; background:none;
  color:var(--color-text-tertiary); padding:0; min-width:var(--space-3);
  margin-right:var(--space-1); font:inherit; font-size:var(--text-sm);
  line-height:1.2; cursor:pointer; font-variant-numeric:tabular-nums;
}
#content table.filelist td.c-edit .edit-add.on{ color:var(--color-accent); }
#content table.filelist td.c-edit .edit-add:hover:not(:disabled){ color:var(--color-accent); }
#content table.filelist td.c-edit .edit-add:disabled{ opacity:.35; cursor:default; }
#content table.filelist td.c-edit .edit-sep{ color:var(--color-text-tertiary); margin:0 var(--space-1); }
/* edited 归档表 / trash 表复用 filelist 的勾选/列宽/对齐；
   文本列统一左对齐，数字列居中*/
#content table.editlist th.c-text,
#content table.editlist td.c-text,
#content table.trashlist th.c-text,
#content table.trashlist td.c-text{ text-align:var(--align-name); }
#content table.editlist td.c-text,
#content table.trashlist td.c-text{
  color:var(--color-text-secondary); font-size:var(--text-xs);
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}
#content table.editlist th.c-vers,
#content table.editlist td.c-vers{ text-align:var(--align-num); }
#content table.editlist td.c-vers{
  color:var(--color-text-secondary); font-size:var(--text-xs);
  font-variant-numeric:tabular-nums; white-space:nowrap;
}
#content table.editlist td.name,
#content table.trashlist td.name{ white-space:nowrap; text-overflow:ellipsis; }
#content table.editlist tbody tr{ cursor:pointer; }
/* 工具数据目录视图（复用 filelist 表格与底栏）*/
.histrow{
  display:grid; grid-template-columns:minmax(0,1fr) var(--col-time) var(--col-size) auto;
  gap:var(--space-2); align-items:center;
  padding:var(--space-2) var(--space-3); border-bottom:var(--border-w) solid var(--color-border);
  font-size:var(--text-sm);
}
.histrow .acts{ display:flex; gap:var(--space-1); justify-content:flex-end; }
.histrow .dim{ color:var(--color-text-secondary); font-size:var(--text-xs); }

/* shares 视图复用 filelist 列宽/对齐；c-exp 与 c-size/c-time 同一套数字对齐*/
#content table.filelist thead th.c-exp{ text-align:var(--align-num); }
#content table.filelist td.c-exp{
  color:var(--color-text-secondary); font-size:var(--text-xs);
  text-align:var(--align-num); font-variant-numeric:tabular-nums; white-space:nowrap;
}
@media (max-width:820px){
  /* 手机：保留勾选/content/expires，隐藏 size/created；覆盖全局 .dim 隐藏规则*/
  #content table.sharelist th.c-exp,#content table.sharelist td.c-exp{ display:table-cell; }
  #content table.sharelist th.c-size,#content table.sharelist td.c-size,
  #content table.sharelist th.c-time,#content table.sharelist td.c-time{ display:none; }
  #content table.sharelist th:nth-child(2){ width:auto; }
  /* edited 保留 pick/file/versions/last edit，隐藏 share/editor/size*/
  #content table.editlist th.c-share,#content table.editlist td.c-share,
  #content table.editlist th.c-editor,#content table.editlist td.c-editor,
  #content table.editlist th.c-size,#content table.editlist td.c-size{ display:none; }
  #content table.editlist thead th.c-vers,#content table.editlist td.c-vers,
  #content table.editlist thead th.c-time,#content table.editlist td.c-time{ display:table-cell; }
  #content table.trashlist th.c-text,#content table.trashlist td.c-text{ display:none; }
}

/* 接收方整页复用文件管理壳（只读分享模式）*/
html.share-mode #ttl,
html.share-mode #refresh,
html.share-mode #hiddenToggle,
html.share-mode #fDir,
html.share-mode #dirSep,
html.share-mode #dirHead,
html.share-mode #sysSep,
html.share-mode #sysHead,
html.share-mode #fSys,
html.share-mode #crumb,
html.share-mode #content .sub,
html.share-mode #content .pt,
html.share-mode #newFolderBtn,
html.share-mode #newFileBtn,
html.share-mode #uploadBtn,
html.share-mode #pathsBtn,
html.share-mode #copyBtn,
html.share-mode #cutBtn,
html.share-mode #pasteBtn,
html.share-mode #renameBtn,
html.share-mode #shareBtn,
html.share-mode #shareCopyBtn,
html.share-mode #shareRevokeBtn,
html.share-mode #shareCleanBtn,
html.share-mode #editDeleteBtn,
html.share-mode #trashBtn,
html.share-mode #restoreBtn,
html.share-mode #emptyBtn,
html.share-mode #upCancel,
html.share-mode #upFile{ display:none !important; }
html.share-mode .tb .dot{ cursor:default; }
html.share-mode .tb .dot.yellow{ pointer-events:none; }
html.share-mode #acctBtn,
html.share-mode #winZoom{ pointer-events:auto; cursor:pointer; }
html.share-mode #shareExp{
  display:inline-flex; align-items:center; gap:var(--space-1);
  margin-left:var(--space-2); color:var(--color-text-tertiary);
  font-size:var(--text-xs); white-space:nowrap;
}
html.share-mode #shareExp[hidden]{ display:none; }
html.share-mode #shareExp b{
  color:var(--color-accent); font-weight:400; font-variant-numeric:tabular-nums;
}
html.share-mode #shareExp.expired,
html.share-mode #shareExp.expired b{ color:var(--color-danger); }
html.share-mode .acts a.dead{ pointer-events:none; opacity:.35; }
/* =====  自定义筛选集 =====*/
.sd h4{ display:flex; align-items:center; gap:var(--space-1); }
.sd h4 .clr{
  border:0; background:none; color:var(--color-text-tertiary);
  font:inherit; font-size:var(--text-xs); line-height:1.2; cursor:pointer; padding:0;
  border-bottom: var(--border-w) dotted currentColor;
}
.sd h4 .clr:hover{ color:var(--color-accent); }
/* 手机端绿点没有缩放功能——按  淡色不可用，不再隐藏（分享页同口径）。*/
@media (max-width:820px){
  .tb .dots .dot.green{ cursor:default; pointer-events:none; }
  .tb .dots .dot.green::before{ opacity:.45; transition:none; }
  .tb .dots .dot.green.on::before{ box-shadow:none; }
  .tb .dots .dot.green:hover::before,
  .tb .dots .dot.green:focus-visible::before{ transform:none; box-shadow:none; }
  html.share-mode #winZoom{ pointer-events:none; cursor:default; }
}

/* PC 侧栏收纳（只在宽屏生效；手机仍用 .sd.sheet，不受影响）*/
@media (min-width:821px){
  html.sd-off .sd{ display:none; }
  html.sd-off .bd{ grid-template-columns: minmax(0,1fr); }
}

/* share-mode 默认隐藏 upCancel；receive 上传要显示取消（同一条上传引擎）。*/
html.share-mode.recv-mode #upCancel:not([hidden]){ display:inline-block !important; }
/* 手机断点会隐藏 `.stat .cnt`；receive 的可用容量是操作必要信息，强制保留。*/
html.recv-mode #recvCap{ display:inline-block !important; }

/* 触屏没有常驻 overlay 滚动条， 12px gutter 会让行高亮右侧留白；
   hover 设备（窄窗 + overlay 滚动条）保留 gutter。*/
@media (max-width:820px) and (hover:none){
  #content table.filelist{ width:100%; }
}

/* hosting 公开文件夹页复用分享壳；隐藏勾选列与批量动作，只留逐行下载。*/
html.host-view #pickAllWrap,
html.host-view #content tr > :first-child{ display:none; }
html.host-view #selBox{ display:none !important; }
html.host-view #content .cbx{ display:none !important; }

/* 手机 dock 恢复文本按钮间的中点； 已支持横向滑动，不再靠隐藏分隔保证单行。*/

/* hosting 管理视图的流量上限 ∞——绿色下划线，点击切 8/16G。*/
.hostlist .host-cap{
  background:none;border:0;padding:0 var(--space-1);margin:0;font:inherit;line-height:inherit;
  color:var(--color-accent);text-decoration:underline;text-underline-offset:2px;
  cursor:pointer;
}
.hostlist .host-cap:hover{ text-decoration-thickness:2px; }
/* =====  平铺壳：树 | 列表 | 预览（桌面）；窄屏回退单列 =====*/
.app{ display:block; padding:0; background: var(--color-canvas); }
.win{
  width:100%; height:100vh; height:100dvh; max-height:none;
  border:0; border-radius:0; box-shadow:none; background: transparent;
}
.mn{
  display:grid;
  grid-template-columns:minmax(0,1fr);
  grid-template-rows:auto auto minmax(0,1fr) auto auto;
  min-height:0; min-width:0; background: var(--color-surface);
  position:relative;
}
.mn.pv-mode, .mn.util-mode{ grid-template-columns:minmax(0,1fr) var(--pv-w); }
.mn > .stat{ grid-column:1; grid-row:1; }
.mn > .chips{ grid-column:1; grid-row:2; }
.mn > #content{ grid-column:1; grid-row:3; min-height:0; }
.mn > .pluginview{ grid-column:1 / -1; grid-row:1 / -1; }
.mn > #pager{ grid-column:1; grid-row:4; }
.mn > #actionbar{ grid-column:1; grid-row:5; }
.pv-resizer{
  display:none;
  position:absolute; top:0; bottom:0;
  right:var(--pv-w); transform:translateX(50%);
  width:var(--pv-resizer-w); z-index:2;
  cursor:col-resize; touch-action:none; background:transparent;
}
.mn.pv-mode > .pv-resizer, .mn.util-mode > .pv-resizer{ display:block; }
.pv-resizer::before{
  content:""; position:absolute; top:50%; left:50%;
  width:3px; height:34px; transform:translate(-50%,-50%);
  background:var(--color-text-tertiary); opacity:.28;
}
.pv-resizer:hover::before, .pv-resizer:focus-visible::before,
.pv-resizer:active::before{ opacity:.8; background:var(--color-accent); }
html.pv-resizing, html.pv-resizing *{ cursor:col-resize !important; user-select:none !important; }
.pv-pane{
  grid-column:2; grid-row:1 / -1;
  display:none; flex-direction:column; min-width:0; min-height:0;
  border-left: var(--border-w) solid var(--color-border);
  background: var(--color-surface);
}
.mn.pv-mode > .pv-pane:not([hidden]){ display:flex; }
.pv-pane .pvhead{
  flex:0 0 36px;
  display:flex; align-items:center; gap:var(--space-2);
  padding:0 var(--space-2);
  background:var(--color-surface-muted);
  border-bottom:var(--border-w) solid var(--color-border);
}
.pv-pane .pvh-name{ flex:1 1 auto; min-width:0; }
.pv-pane .pvh-facts{ flex:0 1 auto; margin-left:auto; max-width:58%; }
.pv-pane .pv-sub{
  flex:0 0 26px; display:flex; align-items:center;
  padding:0 var(--space-2);
  background:var(--color-surface);
  border-bottom:var(--border-w) dashed var(--color-border);
}
.pv-pane .pv-sub .pvh-facts{
  display:flex; align-items:center; width:100%; max-width:none;
  margin-left:0; gap:var(--space-1); overflow:hidden;
}
.pv-pane .pv-sub #lbMeta{
  margin-right:auto; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}
.pv-pane .pv{ display:flex; flex-direction:column; flex:1; min-height:0; }
.pv-pane #pvBody{ flex:1; }
.pvfoot{
  flex:0 0 var(--foot-h);
  display:flex; align-items:center; gap:var(--space-2);
  padding:0 var(--space-2);
  border-top:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted);
}
.pvfoot .pvinfo{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.pvfoot .pvacts{ margin-left:auto; display:flex; align-items:center; gap:var(--space-1); }
.pvfoot .pvacts[hidden]{ display:none; }
.mn.plugin-mode > .pv-pane{ display:none; }
html.pv-full .mn.pv-mode{ grid-template-columns:minmax(0,1fr); }
html.pv-full .mn.pv-mode > .stat,
html.pv-full .mn.pv-mode > .chips,
html.pv-full .mn.pv-mode > #content,
html.pv-full .mn.pv-mode > #pager,
html.pv-full .mn.pv-mode > #actionbar{ display:none; }
html.pv-full .mn.pv-mode > .pv-pane:not([hidden]){ grid-column:1; grid-row:1 / -1; border-left:0; }
html.pv-full .pv-resizer{ display:none; }
html.pv-full .mn.pv-mode > .pv-resizer,
html.pv-full .mn.util-mode > .pv-resizer{ display:none; }
@media (max-width:1000px){
  .mn.pv-mode{ grid-template-columns:minmax(0,1fr); }
  .mn.pv-mode > .stat, .mn.pv-mode > .chips, .mn.pv-mode > #content,
  .mn.pv-mode > #pager, .mn.pv-mode > #actionbar{ display:none; }
  .mn.pv-mode > .pv-pane:not([hidden]){ grid-column:1; grid-row:1 / -1; border-left:0; }
  .pv-resizer{ display:none !important; }
}

/* 顶栏：品牌 + 作用域 + 状态图标；去掉红黄绿窗口点*/
.tb{ gap: var(--space-2); }
.tb .brand-wrap{ position:relative; display:flex; flex:none; }
.tb .brand{
  display:flex; align-items:center; gap: var(--space-2); flex:none;
  padding:0 var(--space-3) 0 0;
  border:0; border-right: var(--border-w) solid var(--color-border);
  background:none; color: var(--color-text); font:inherit;
  letter-spacing:.02em; cursor:pointer;
}
.tb .brand:hover b{ color: var(--color-accent); }
.tb .brand[disabled]{ cursor:default; }
.tb .brand[disabled]:hover b{ color: var(--color-text); }
.tb .brand .caret{
  display:inline-flex; align-items:center; justify-content:center;
  color: var(--color-text-tertiary); transform:rotate(90deg);
  transition: transform var(--dur-fast) var(--ease-out);
}
.tb .brand[aria-expanded="true"] .caret{ transform:rotate(-90deg); }
.tb .brand[disabled] .caret{ display:none; }
.tb .acct{
  position:absolute; left:0; top:calc(100% + var(--space-1)); z-index:var(--z-mask);
  min-width:168px; padding:var(--space-1);
  background:var(--color-surface); border:var(--border-w) solid var(--color-border);
}
.tb .acct[hidden]{ display:none; }
.tb .acct-item{
  display:block; width:100%; padding:var(--space-1) var(--space-2);
  border:0; background:none; color:var(--color-text); font:inherit;
  text-align:left; white-space:nowrap; cursor:pointer;
}
.tb .acct-item:hover,.tb .acct-item:focus-visible{
  background:var(--color-surface-muted); color:var(--color-accent);
}
.tb .acct-item.danger{ color:var(--color-danger); }
.tb .logo{ width:16px; height:16px; display:block; flex:none; fill: var(--color-accent); }
.tb .path{ margin-left:0; color: var(--color-text-secondary); min-width:0; }
/* 主壳顶栏整行文字一起做视觉居中（品牌文字/chevron/作用域/TTL）；图标与行高不动。*/
.tb .brand b,
.tb .brand .caret,
.tb .path,
.tb .ttl{ position:relative; top:var(--topbar-text-shift); }

/* 未保存编辑的 pane 内确认条（替代 discard 弹窗）*/
.pv-pane .dirty-bar{
  flex:0 0 30px;
  display:flex; align-items:center; gap:var(--space-2);
  padding:0 var(--space-2);
  background:var(--color-surface-muted);
  border-top: var(--border-w) solid var(--color-accent);
  color:var(--color-accent);
  font-size:var(--text-xs);
}
.pv-pane .dirty-bar[hidden]{ display:none; }
.pv-pane .dirty-bar .r{ margin-left:auto; display:flex; gap:var(--space-3); }
.pv-pane .dirty-bar #pvSave{ color:var(--color-accent); }
/* ===== share / hosting 创建工具 pane（替代 800×88vh 弹层） =====*/
.mn.util-mode > .pv-pane{ display:none; }
.util-pane{
  grid-column:2; grid-row:1 / -1;
  display:none; flex-direction:column; min-width:0; min-height:0;
  border-left: var(--border-w) solid var(--color-border);
  background: var(--color-surface);
}
.mn.util-mode > .util-pane:not([hidden]){ display:flex; }
.util-head{
  flex:0 0 36px; display:flex; align-items:center; gap:var(--space-2);
  padding:0 var(--space-2);
  background:var(--color-surface-muted);
  border-bottom:var(--border-w) solid var(--color-border);
}
.util-head .t{ color:var(--color-text); font-size:var(--text-xs); letter-spacing:.1em; text-transform:uppercase; }
.util-tabs{ display:flex; gap:var(--space-3); }
.util-tabs .ut{
  border:0; background:none; padding:0 0 2px; color:var(--color-text-tertiary);
  font:inherit; font-size:var(--text-xs); letter-spacing:.06em; text-transform:lowercase;
  border-bottom:var(--border-w) dotted transparent; cursor:pointer;
}
.util-tabs .ut.on{ color:var(--color-accent); border-bottom-color:var(--color-accent); }
.util-head .x{
  margin-left:auto; width:22px; height:22px; display:grid; place-items:center;
  border:0; background:none; color:var(--color-text-secondary); font:inherit; cursor:pointer;
}
.util-head .x:hover{ color:var(--color-accent); }
.util-pane .modal{
  position:static; inset:auto; z-index:auto;
  display:none; padding:0; background:none;
  flex:1; min-height:0; overflow:hidden; place-items:stretch;
}
.util-pane .modal.open{ display:flex; }
.util-pane .modal .mbox.sharemb{
  width:100%; max-width:none; height:100%; max-height:none;
  border:0; box-shadow:none; border-radius:0;
}
.util-pane .smtb{ padding:0 var(--space-2); }
.util-pane .smbody{ flex:1; overflow:auto; }
.util-pane .smlist{ max-height:none; flex:1; }
.util-pane .smft{ flex:none; }
@media (max-width:1000px){
  .mn.util-mode{ grid-template-columns:minmax(0,1fr); }
  .mn.util-mode > .stat, .mn.util-mode > .chips, .mn.util-mode > #content,
  .mn.util-mode > #pager, .mn.util-mode > #actionbar, .mn.util-mode > .pv-pane{ display:none; }
  .mn.util-mode > .util-pane:not([hidden]){ grid-column:1; grid-row:1 / -1; border-left:0; }
  .pv-resizer{ display:none !important; }
}

/* ===== components:end =====*/
</style>
</head>
<body>
<div class="app">
  <div class="win">
    <header class="tb" id="appbar">
      <div class="brand-wrap">
        <button type="button" class="brand" id="acctBtn" aria-haspopup="menu" aria-expanded="false" title="账户">
          <!-- 品牌叶片：TinyVectors.com（https://www.tinyvectors.com/license/）；非原创，仅作 PeekServer 品牌标识-->
<svg class="logo" viewBox="249 40 500 920" width="16" height="16" aria-hidden="true" focusable="false"><path data-brand="leaf" d="M462.2 942.6c49.2 14.5 123.3 4.6 116-3.5-6.2-7-102.2-15-116 3.4m238-430.4c-14.2-14.4 10.8-50.3 17.1-65.7 3.6-8.7 25.5-69.9 22.5-73.2-.3-.4-7.1 2-9.6 2-32.4-.4 3.3-87.6.9-89.8-2.2-2-15 5.6-20.6-13.7s1.3-37.4 1.2-56.6c-25.7 13.6-31.4-18.7-31.7-37.8 0-5.8 4.7-29.7 3.6-30.8-1.3-1.2-11.1 4.7-17.3-4.6-10-15-5.3-72.9-2-92-13.2 13.5-64 47-81.6 44-4.8-.9-9.3-8.8-10.6-8.8-2.6 0-32.4 29.7-43 23.7-2.4-1.4-5.2-9.8-6.2-9.7-5.8.5-44.6 46.6-56.3 38.8-4.6-1.1-5.2-13.9-8.7-12.4-16.8 6.8-43.7 75-68.5 70.2-6.1-1.1-10-12.2-14.2-8.8-16.8 22-32 86.5-53.6 101-11.7 7.8-14.2 1-20.2 1.5-9.2.9-14.3 49.6-15 58.2-.9 12.9 4.4 48.2-10.4 54.6-12.3 5.2-17.6-8.3-15.8 14 3.4 42.7 38 91.6 19.4 105.6-4.3 3.2-7.5 2.5-11.7 4-6.5 2.4 4 7 7 11 20.3 24.7 27.7 53 54.7 75.3 32.4 26.7 81.3 30.7 108 55.4 16.6 15.2 70.4 139.5 72 188 .4 9-3.7 26.5-1.4 33.1.7 2.2 10.5 6.1 13 6.4 6.2.9 9.8-46.7-9-101.8-7.2-21.1-37.2-76.8-36-94 2.6-33.2 67-33.2 91.5-38.7 45.5-10.3 93.1-41.6 98.3-47.5 5.7-6.4-4.4-8.3-5.3-14.1-2-14.5 37.7-41.8 47.5-54.4 3-4 15.8-25.3 12.3-29-.7-.8-12 5-20.3-3.4m-226.6 22.7c-6 8.7-7 29.9-5.2 40.5 39.7-35.9 96.4-37.4 144.5-55.9l5.7 1.4c-40.6 16.9-99.8 21.6-134.4 49.2-16.1 13-17.2 21.8-18.4 42.2 46.6-36.9 109.4-22.8 162.5-43.9l37.7-15c-66 39.7-116.4 32.5-158.5 45.3-13 4-35.8 12.4-39.6 27.2-5.5 22.2 7 8.3 17.2 4.9 34.6-11.6 76 1 107.1 9.6-35-5.8-70.6-13.8-104.2 2-29 13.6-18.4 29-21.4 56-13.2-18.7-12.4-45.9-19.8-66.3-14.3-39.4-86.2-38.3-118-56.8-.7-5.5 15.1 4 27.3 7 26.4 6.5 63.7 8 84 28.4 2.6 2.6 3 7.5 6.3 8.6C453 579.9 365 550 327 536.7c-1-6.7 77 16.3 111.6 47.3 4.6 4 8.4 15.7 7.9-.9-1.5-49-74.6-73-110-95.7-4.4-2.8-37.8-24-34.1-28.1 1.6-1.9 35.5 27.8 41.6 27.8 10.5 1.2 72.8 38.1 76 35.4 2-1.6-26-36.2-28.8-40.5-29.8-46.5-55.4-120.5-46.7-119.3 23.3 90.8 64 135.2 103.7 188l5-48.4c-38-116.8-83.4-126.6-96.4-195.9 30 75.1 60.6 92.8 85.2 147.7 5.3 11.7 12 42.1 16.7 36.8 2.3-2.6 11-60.2 15-68.8-19.7-55.1-50.7-109-55.5-168.3 16.7 67 54.8 159.1 59.7 161.7 1.6-15 21-41.7 19.3-55.2-2.2-17.9-39.5-64.9-49.1-136.3 8-1.3.8 38.2 53.6 130 2.7-1.4 16.9-32.2 16.6-36-16.6-36.5-34-74-35-115.1 5.7-1 0 38.1 38.6 108.9 1.4-15.4 17.2-37.3 18.6-51 1.5-14.2-14.4-28-13.3-86 6.8-.4.4 43.1 15.6 76.6 3.1 6.8 2.5 5.4 19.2-35.7L618.6 115c2.2 9.8-40.1 71.2-36.9 73.8 3 2.4 19.8-9.4 24.6-7.9-6 6.8-21.5 7.5-27.1 13.3-3.1 3-18.3 35.3-16.8 36.8 2.4 2.3 41-12.1 44-13.2a96 96 0 0 1-19.4 10.5c-5.6 2-23.1 5-25.9 6.7-2.4 1.5-16.1 31.3-14.5 32.9 4.5 4.3 52.3-16.8 56.2-18.5-10.3 12.7-49.8 17.9-58 24.7-1.2 1-11.9 31.4-10.5 32.4 2.7 2.1 52.7-17.8 54.4-18.4-9.4 10.7-47.7 18-55 25.4-1.7 1.7-14.9 35.6-13.5 37 99-32.7 70.7-21.4 128.3-50.1-45.3 34.5-122.3 50.5-132.3 58.8-4.3 3.5-17.1 41.5-15.3 44 27.1-14.1 58.4-17.8 87-28 33.4-12 65.7-34.4 67.6-30.9-37 29.4-84.6 37.3-127 54-28.4 11.3-38.3 19.2-39.9 52.3 33.7-20.4 77.1-15 113.8-29.4L659 397c-68.8 47.2-149.4 39.2-171 62.3-5 5.5-17.9 61.5-15.2 65.1.5.7 11.2-8.3 14-9.7 47.7-24.9 122-27.8 171.7-55l35.7-17c-87 58.5-200.8 63.5-220.6 92.2"/></svg><b>peekserver</b>
          <span class="caret" data-icon="chevron-right" data-icon-size="12" aria-hidden="true"></span>
        </button>
        <div class="acct" id="acctMenu" role="menu" hidden>
          <button type="button" class="acct-item" id="acctEject" role="menuitem" hidden>eject</button>
          <button type="button" class="acct-item" id="acctAction" role="menuitem">logout</button>
          <!-- 顶栏确认改菜单内两步-->
          <button type="button" class="acct-item danger" id="acctConfirm" role="menuitem" hidden>confirm logout</button>
          <button type="button" class="acct-item" id="acctCancel" role="menuitem" hidden>cancel</button>
        </div>
      </div>
      <div class="path" title="__SCOPE_ROOTS__"><b>__SCOPE_TITLE__</b></div>
      <div class="sp">
        <button type="button" class="ttl" id="ttl" data-ttl-left="__TTL_LEFT__" title="剩余时间 · 点击关闭服务">TTL <span id="ttlVal">__TTL__</span></button>
        <button type="button" class="icon" id="refresh" title="重新扫描磁盘" aria-label="重新扫描磁盘" data-icon="refresh" data-icon-size="16"></button>
        <button type="button" class="icon" id="theme" title="切换深浅色" aria-label="切换深浅色" data-icon="theme" data-icon-size="16"></button>
        <button type="button" class="icon" id="filterBtn" title="筛选" aria-label="筛选" data-icon="panel" data-icon-size="16" aria-pressed="false"></button>
        <form id="logoutForm" class="logoutForm" method="post" action="__BASE__/logout" hidden>
          <input type="hidden" name="csrf" value="__CSRF__">
        </form>
      </div>
    </header>

    <div class="cmd">
      <span class="p" aria-hidden="true">$</span>
      <span class="mode" id="cmdMode" hidden></span>
      <input id="q" placeholder="filter files…" autocomplete="off" aria-label="搜索或过滤文件"
             role="combobox" aria-autocomplete="list" aria-controls="sdrop" aria-expanded="false">
      <!-- 搜索有内容时以清除 × 替换 ↵ filter 提示（Harb 同款）-->
      <button type="button" class="qclr" id="qClear" aria-label="清空搜索词" title="清空搜索词"
              data-icon="close" data-icon-size="14" hidden></button>
      <!-- 命令栏 confirm 模式——短确认不再开弹层-->
      <span id="cmdAsk" role="alert" aria-live="assertive" hidden></span>
      <span id="cmdActs" hidden>
        <button type="button" class="b q" id="confirmCancel">cancel</button>
        <button type="button" class="b p" id="confirmOk">confirm</button>
      </span>
      <span class="k" id="cmdHint"><b>↵</b> filter</span>
      <div class="sdrop" id="sdrop" role="listbox" aria-label="搜索结果" hidden></div>
    </div>

    <div class="bd">
      <aside class="sd" id="sidebar" aria-label="筛选">
        <div class="sdhead"><span>filters</span><span class="sdactions"><button type="button" class="clr" id="clearFilters" title="清空搜索词" hidden>clear</button><button type="button" class="eye" id="hiddenToggle" data-icon="eye-off" data-icon-size="16" aria-pressed="false" title="显示隐藏文件"></button></span><button type="button" class="x" id="filterClose" aria-label="收起筛选" data-icon="close" data-icon-size="14"></button></div>
        <h4>type</h4>
        <div id="fType"></div>
        <div id="fSets"></div>
        <hr class="sep" id="dirSep">
        <h4 id="dirHead">dir</h4>
        <div id="fDir"></div>
        <hr class="sep" id="sysSep" hidden>
        <h4 id="sysHead" hidden>system</h4>
        <div id="fSys"></div>
        <hr class="sep" id="pluginsSep" hidden>
        <h4 id="pluginsHead" hidden>plugins</h4>
        <div id="fPlugins"></div>
      </aside>
      <div class="sd-resizer" id="sdResizer" role="separator" aria-orientation="vertical" aria-label="调整侧栏宽度" title="拖动调整侧栏宽度；双击复位"></div>

      <main class="mn">
        <div class="stat" id="stat">
          <label class="pickall" id="pickAllWrap" title="全选当前筛选结果（列表与网格通用）">
            <input type="checkbox" class="cbx" id="pickAll"><span id="pickAllText" class="sr-only">全选</span>
          </label>
          <div class="crumbrow" id="crumb"></div>
          <span class="cnt" id="count"></span>
          <span class="cnt" id="recvCap" hidden></span>
          <div class="r" id="statList">
            <span class="sortwrap">sort
              <select id="sort" aria-label="排序方式">
                <option value="name">name</option>
                <option value="size">size</option>
                <option value="type">type</option>
                <option value="mtime">time</option>
              </select>
              <button type="button" class="sortdir" id="sortDir" title="切换排序方向" data-icon="arrow-up" data-icon-size="14"></button>
            </span>
            <span class="r2" id="seg">
              <button type="button" class="vbtn" id="viewToggle" title="切换为网格" aria-label="当前列表视图，切换到网格" data-icon="list" data-icon-size="14" data-view="list"></button>
            </span>
          </div>
        </div>
        <div class="chips" id="chips" hidden></div>
        <div class="list" id="content"></div>
        <div class="pluginview" id="pluginView" hidden>
          <!-- 旧版浏览器数据导入提示从弹层改为插件 pane 内横幅-->
          <div class="plugin-banner" id="pluginBanner" hidden>
            <span id="pluginBannerText"></span>
            <span class="sp">
              <button type="button" class="b q" id="pluginImportLater" hidden>later</button>
              <button type="button" class="b p" id="pluginImportOk" hidden>import</button>
            </span>
          </div>
          <iframe id="pluginFrame" title="plugin" referrerpolicy="no-referrer" sandbox="allow-scripts allow-forms allow-downloads allow-popups"></iframe>
        </div>
        <div class="foot" id="pager"></div>
        <div class="ft" id="actionbar" role="region" aria-label="文件操作">
          <span class="si" id="selBox">sel <b id="selN">[0]</b></span>
          <div class="up" id="upBox" hidden>
            <span class="upname" id="upName"></span>
            <span class="upbar"><i id="upFill"></i></span>
            <span class="uppct" id="upPct">0%</span>
            <span class="upspd" id="upSpd"></span>
            <span class="upcnt" id="upCnt"></span>
          </div>
          <div class="up" id="zipBox" hidden>
            <span class="upname" id="zipName">正在打包…</span>
            <span class="upbar indet"><i id="zipFill"></i></span>
            <span class="uppct" id="zipPct"></span>
          </div>
          <div class="up" id="movBox" hidden>
            <span class="upname" id="movName">moving…</span>
            <span class="upbar indet"><i id="movFill"></i></span>
            <span class="uppct" id="movPct"></span>
          </div>
          <input type="file" id="upFile" multiple hidden>
          <input type="file" id="recvFile" multiple hidden>
          <input type="file" id="serveUpFiles" multiple hidden>
          <span class="uppct" id="serveUpStat" hidden></span>
          <div class="sp">
            <button type="button" class="b" id="pasteBtn" title="粘贴到当前目录" hidden>paste</button>
            <button type="button" class="b" id="newFolderBtn" title="新建文件夹">new folder</button>
            <button type="button" class="b" id="newFileBtn" title="新建空文件">new file</button>
            <button type="button" class="b" id="uploadBtn" title="上传文件到当前目录">upload</button>
            <button type="button" class="b" id="serveUpBtn" title="上传文件（文件夹可直接拖入）" hidden>upload</button>
            <button type="button" class="b" id="pathsBtn" title="复制选中项的绝对路径（换行分隔）" hidden>paths</button>
            <button type="button" class="b" id="copyBtn" title="复制选中" hidden>copy</button>
            <button type="button" class="b" id="cutBtn" title="剪切选中" hidden>cut</button>
            <button type="button" class="b" id="renameBtn" title="重命名" hidden>rename</button>
            <button type="button" class="b" id="shareCurlBtn" title="复制 curl 命令" hidden>curl</button>
            <button type="button" class="b" id="zipDl" title="打包下载选中项（文件夹递归，跳过隐藏项）" hidden>download</button>
            <button type="button" class="b" id="hostingBtn" title="发布为公开链接（文件/文件夹）" hidden>hosting</button>
            <button type="button" class="b" id="shareBtn" title="创建链接（文件=发送，目录=接收）" hidden>link</button>
            <button type="button" class="b" id="recvUpload" title="上传文件" hidden>upload</button>
            <button type="button" class="b" id="shareCopyBtn" title="复制选中链接" hidden>copy</button>
            <button type="button" class="b" id="shareRegenBtn" title="重新生成选中链接（旧链接立即失效）" hidden>regenerate</button>
            <button type="button" class="b q" id="shareRevokeBtn" title="停用选中链接（立即失效）" hidden>revoke</button>
            <button type="button" class="b q" id="shareCleanBtn" title="清理选中已撤销/过期记录（不影响文件）" hidden>clean</button>
            <button type="button" class="b" id="hostCopyBtn" title="复制选中公开链接" hidden>copy url</button>
            <button type="button" class="b" id="hostRotateBtn" title="换新 token（旧链接立即失效）" hidden>rotate</button>
            <button type="button" class="b q" id="hostResetBtn" title="清零选中条目的流量计数" hidden>reset</button>
            <button type="button" class="b q danger" id="hostUnpublishBtn" title="删除选中托管记录（源文件不动）" hidden>unpublish</button>
            <button type="button" class="b q" id="trashBtn" title="移到回收站" hidden>trash</button>
            <button type="button" class="b q danger" id="editDeleteBtn" title="永久删除选中文件的全部编辑归档（不影响文件）" hidden>delete</button>
            <button type="button" class="b q" id="clearSel">clear</button>
            <button type="button" class="b q" id="upCancel" hidden>cancel</button>
            <button type="button" class="b" id="restoreBtn" title="恢复选中" hidden>restore</button>
            <button type="button" class="b q" id="emptyBtn" title="清空回收站" hidden>empty</button>
          </div>
          <span class="share-exp" id="shareExp" hidden>expires <b id="shareExpVal">--</b></span>
        </div>
      <div class="pv-resizer" id="pvResizer" role="separator" aria-orientation="vertical" aria-label="调整预览宽度" title="拖动调整预览宽度；双击复位" tabindex="0" aria-valuemin="360" aria-valuemax="960"></div>
      <aside class="pv-pane" id="pvPane" hidden>
        <div class="pvhead" id="pvHead" hidden>
          <span class="pvh-name"><bdi id="lbCap"></bdi><span class="pvh-mode" id="pvhMode" hidden>editing</span><span class="pvh-dirty" id="pvhDirty" hidden>*</span></span>
          <span class="pvh-idx" id="lbIdx"></span>
        </div>
        <div class="pv-sub" id="pvSub">
          <span class="pvh-facts"><span id="lbMeta"></span><button type="button" class="pvtog" id="lbLines" title="show line numbers" aria-label="show line numbers" aria-pressed="false" hidden>lines</button><button type="button" class="pvtog" id="lbReflow" title="reflow text" aria-label="reflow text" aria-pressed="false" hidden>reflow</button><a id="lbRaw" href="#" target="_blank" rel="noopener" style="display:none" title="open in new window" aria-label="open in new window" data-icon="external" data-icon-size="14"></a><button type="button" class="pvtog" id="lbNet" title="允许页面联网（默认关闭）" aria-label="允许页面联网" aria-pressed="false" hidden>online</button><button type="button" class="pvtog" id="lbHosting" title="复制公开链接（未发布则发布）" aria-label="复制公开链接" hidden>hosting</button><button type="button" class="pvtog" id="lbShare" title="为当前文件创建链接" aria-label="为当前文件创建链接" hidden>link</button></span>
        </div>
        <div class="pv" id="pv" hidden>
        <div id="pvBody" tabindex="-1"></div>
        </div>
        <div class="dirty-bar" id="pvDirty" hidden>
          <span>unsaved changes</span>
          <span class="r"><button type="button" class="b q" id="pvDiscard">discard</button><button type="button" class="b" id="pvSave">save</button></span>
        </div>
        <div class="pvfoot">
          <span class="pvinfo" id="pvInfo" hidden></span>
          <div class="sp pvacts" id="pvActs" role="group" aria-label="预览操作" hidden>
            <button type="button" class="pvi" id="lbCopy" title="copy text" aria-label="copy text" data-icon="copy" data-icon-size="16" hidden></button>
            <button type="button" class="pvi" id="lbEdit" title="edit" aria-label="edit" data-icon="edit" data-icon-size="16" hidden></button>
            <a class="pvi" id="lbDl" href="#" download title="download" aria-label="download" data-icon="download" data-icon-size="16"></a>
            <button type="button" class="pvi" id="lbPrev" title="previous" aria-label="previous" data-icon="chevron-left" data-icon-size="16"></button>
            <button type="button" class="pvi" id="lbNext" title="next" aria-label="next" data-icon="chevron-right" data-icon-size="16"></button>
            <button type="button" class="pvi" id="lbFull" title="fullscreen" aria-label="fullscreen" data-icon="expand" data-icon-size="16" aria-pressed="false"></button>
            <button type="button" class="pvi" id="lbClose" title="close" aria-label="close" data-icon="close" data-icon-size="16"></button>
          </div>
        </div>
      </aside>
      <aside class="util-pane" id="utilPane" hidden>
        <div class="util-head">
          <span class="t">utility</span>
          <div class="util-tabs">
            <button type="button" class="ut on" data-util="share">link</button>
            <button type="button" class="ut" data-util="hosting">hosting</button>
            <button type="button" class="ut" data-util="history" hidden>history</button>
          </div>
          <button type="button" class="x" id="utilClose" aria-label="close" title="close">×</button>
        </div>
<!-- 分享创建 = auth 壳终端弹层；同窗切换创建/结果态-->
<div class="modal" id="shareOv" role="dialog" aria-modal="true" aria-label="创建链接">
  <div class="mbox sharemb">
    <header class="smtb">
      
      <span class="smpath">peekserver@local:~/$ <span class="lmode"><span id="linkModeSend" class="on">send</span><span class="lsep">/</span><span id="linkModeRecv">receive</span></span></span>
    </header>
    <div class="smcmd" id="shareCmd"></div>
    <div class="smbody">
      <div class="smstat" id="shareSelStat"><span><span id="shareSelLabel">selected</span> <b id="shareSelN">0</b></span><span class="r" id="shareCreateStatus">__SHARE_STATUS__</span></div>
      <div class="smstat" id="shareTargetRow" hidden><span>receive into <b id="shareTargetName"></b></span><span class="r">upload only</span></div>
      <div class="smlist" id="shareSel"></div>
      <div class="smres" id="shareResult" hidden>
        <div class="smrgrid" id="shareRGrid">
          <div class="smrfields">
            <div class="smkv"><span>link</span><span class="smurl" id="shareLink"></span></div>
            <div class="smkv"><span>expires</span><b id="shareExpOut"></b></div>
            <div class="smkv" id="shareCapRow" hidden><span>capacity</span><b id="shareCapOut"></b></div>
          </div>
          <div class="smqr" id="shareQrRow" hidden><img id="shareQr" width="132" height="132" alt="link QR code"><span class="smqrnote" id="shareQrNote" hidden>// localhost link - open via LAN address to scan</span></div>
        </div>
      </div>
    </div>
    <footer class="smft">
      <span id="shareFoot">selected 0 files</span>
      <span class="sp">
        <button type="button" class="b q" data-close="shareOv">close</button>
        <button type="button" class="b" id="shareCopyCurl" title="复制 curl 命令（发给对方执行）" hidden>copy curl</button>
        <button type="button" class="b" id="shareCopy" title="复制链接" hidden>copy link</button>
        <button type="button" class="b p" id="shareCreate">create</button>
      </span>
    </footer>
  </div>
</div>
<!-- hosting 发布弹层；复用分享创建弹层的终端样式-->
<div class="modal" id="hostingOv" role="dialog" aria-modal="true" aria-label="发布为公开链接">
  <div class="mbox sharemb">
    <header class="smtb">
      
      <span class="smpath">peekserver@local:~/$ <span class="lmode"><span class="on">hosting</span></span></span>
    </header>
    <div class="smcmd" id="hostingCmd"><span class="p">$</span> peekserver link hosting
      <span class="grp"><span class="flg">--traffic</span><button type="button" class="tok val" id="hostingTrafficTok" title="切换流量上限（全局，作用于所有托管条目）" aria-label="切换流量上限"><b id="hostingTrafficText">off</b></button></span>
      <span class="hosting-cmd-paths" id="hostingCmdPaths"></span>
    </div>
    <div class="smbody">
      <div class="smstat"><span>selected <b id="hostingSelN">0</b></span><span class="r">public · global cap</span></div>
      <div class="smlist" id="hostingSel"></div>
    </div>
    <footer class="smft">
      <span id="hostingFoot">selected 0</span>
      <span class="sp">
        <button type="button" class="b q" data-close="hostingOv">cancel</button>
        <button type="button" class="b p" id="hostingCreate">publish</button>
      </span>
    </footer>
  </div>
</div>
<div class="modal" id="shareHistoryOv" role="dialog" aria-modal="true" aria-label="链接历史">
  <div class="mbox sharemb">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span><span id="shareHistoryTitle">history</span><button type="button" class="mx" data-close="shareHistoryOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="smbody"><div class="smlist" id="shareHistoryList"></div></div>
    <div class="smft"><span id="shareHistoryFoot"></span><span class="sp"><button type="button" class="b q" id="shareHistoryClear">clear all</button><button type="button" class="b" data-close="shareHistoryOv">close</button></span></div>
  </div>
</div>
      </aside>
      </main>
    </div>
  </div>
</div>

<form id="zipForm" method="post" action="__BASE__/zip" target="zipSink" hidden></form>
<iframe id="zipSink" name="zipSink" title="批量下载" style="display:none"></iframe>

<div class="scrim mask" id="scrim"></div>

<aside class="xsheet" id="xsheet" role="dialog" aria-modal="true" aria-label="文件详情">
  <div class="xh"><b id="xname"></b><button type="button" class="x" id="xclose" data-close="xsheet" aria-label="收起" data-icon="close" data-icon-size="14"></button></div>
  <p class="xmeta" id="xmeta"></p>
  <p class="xpath" id="xpath"></p>
  <div class="xacts" id="xacts">
    <button type="button" class="xb p" id="xopen" data-close="xsheet">preview</button>
    <a class="xb" id="xdl" href="#" download>download</a>
    <button type="button" class="xb p" id="xenter" data-close="xsheet">enter</button>
  </div>
</aside>

<!-- 上传同名冲突——默认 rename；overwrite 会把旧文件移到回收站。
     唯一保留的确认类弹层——四选一 + 应用到全部是选择而不是 yes/no。-->
<div class="modal" id="conflictOv" role="dialog" aria-modal="true" aria-label="同名文件已存在">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>同名文件已存在<button type="button" class="mx" data-close="conflictOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd"><b id="conflictName"></b> 已存在。</div>
    <div class="conflict-hint">overwrite：旧文件移到回收站</div>
    <label class="conflict-all" title="本次上传余下的同名冲突都按这个选择处理"><input type="checkbox" class="cbx" id="conflictAll"> 应用到全部</label>
    <div class="mft">
      <button type="button" class="b q" data-close="conflictOv" title="取消本次上传" aria-label="取消本次上传">cancel</button>
      <button type="button" class="b" data-conflict="skip" title="跳过这个文件，不上传" aria-label="跳过这个文件，不上传">skip</button>
      <button type="button" class="b" data-conflict="rename" title="自动改名后上传" aria-label="自动改名后上传">rename</button>
      <button type="button" class="b danger" data-conflict="overwrite" title="覆盖旧文件；旧文件移到回收站，可在 trash 恢复" aria-label="覆盖旧文件；旧文件移到回收站，可在 trash 恢复">overwrite</button>
    </div>
  </div>
</div>

<div class="dropzone" id="dropZone" hidden><div class="dz-box">松开以上传文件或文件夹到当前目录</div></div>

<div class="toast" id="toast" role="status" aria-live="polite"></div>

<noscript>
  <div class="ns">
    <h2>全部文件（未启用 JavaScript 的兜底清单）</h2>
    <ul>__NOSCRIPT__</ul>
  </div>
</noscript>

<script nonce="__CSP_NONCE__">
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
/* ---------- 渲染 ----------*/
/* 只记 plugin id（不记 launch token），刷新后由页面数据重新生成 iframe URL。*/
var PLUGIN_VIEW_LS="peek-plugin-view";
function _pluginViewSaved(){
  try{return sessionStorage.getItem(PLUGIN_VIEW_LS);}catch(e){return null;}
}
function _pluginViewRemember(id){
  try{
    if(id)sessionStorage.setItem(PLUGIN_VIEW_LS,id);
    else sessionStorage.removeItem(PLUGIN_VIEW_LS);
  }catch(e){}
}
/* app 插件视图。插件是独立 origin 的静态服务；这里只切 chrome + iframe。*/
function _pluginChrome(on){
  var mn=document.querySelector(".mn");
  if(mn)mn.classList.toggle("plugin-mode",!!on);
  document.documentElement.classList.toggle("plugin-mode",!!on);
}
function renderPluginView(){
  var p=pluginById(PLUGIN_VIEW);
  if(!p){closePlugin(false);return;}
  _pluginChrome(true);
  var host=$("pluginView"),fr=$("pluginFrame");
  if(host)host.hidden=false;
  if(fr){
    var sb="allow-scripts allow-forms allow-downloads allow-popups";
    if(fr.getAttribute("sandbox")!==sb)fr.setAttribute("sandbox",sb);
    if(fr.getAttribute("data-src")!==p.url){
      PLUGIN_BRIDGE.reset();
      var th=document.documentElement.dataset.theme==="dark"?"dark":"light";
      var nonce="";
      try{
        var buf=new Uint8Array(16);
        if(window.crypto&&crypto.getRandomValues)crypto.getRandomValues(buf);
        else for(var i=0;i<buf.length;i++)buf[i]=Math.floor(Math.random()*256);
        nonce=Array.prototype.map.call(buf,function(b){
          return ("0"+b.toString(16)).slice(-2);}).join("");
      }catch(e){nonce=String(Date.now())+Math.random().toString(16).slice(2);}
      PLUGIN_BRIDGE.setLaunch(nonce);
      var src=p.url+(p.url.indexOf("?")>=0?"&":"?")+"peek-theme="+encodeURIComponent(th)
        +"&peek-launch="+encodeURIComponent(nonce);
      fr.setAttribute("data-src",p.url);fr.src=src;
    }
  }
}
function openPlugin(id){
  var p=pluginById(id);if(!p)return;
  endCmd();
  if(PV_VIEW){if(!_pvCanLeave())return;closeLb(true);}
  TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;
  PLUGIN_VIEW=id;_pluginViewRemember(id);clearSelection();
  _pluginBannerHide();                       /* 切插件先收起上一条导入横幅*/
  /* launch token 1h，长开页面/重开插件前先换新鲜 URL；失败则用旧 URL。*/
  var stale=!p.expires||(Date.now()/1000>(p.expires-120));
  if(stale){
    refreshPluginLaunch(p).then(function(){
      if(PLUGIN_VIEW===id)render();
    },function(){
      if(PLUGIN_VIEW===id)render();
    });
  }else{render();}
  maybeOfferLegacyImport(id);
}
function refreshPluginLaunch(p){
  if(!p||!p.id)return Promise.resolve(p);
  return fetch("/api/plugins/"+encodeURIComponent(p.id)+"/launch",
               {credentials:"same-origin",cache:"no-store"})
    .then(function(r){return r.json();})
    .then(function(j){
      if(j&&j.success&&j.url){p.url=j.url;p.expires=j.expires||0;}
      return p;
    })
    .catch(function(){return p;});
}
function closePlugin(doRender){
  if(!PLUGIN_VIEW)return;
  _leavePluginDom();
  if(doRender!==false)render();
}
function _leavePluginDom(){
  PLUGIN_VIEW="";
  _pluginViewRemember("");
  PLUGIN_BRIDGE.reset();
  _pluginBannerHide();
  var fr=$("pluginFrame");if(fr){fr.removeAttribute("data-src");fr.src="about:blank";}
  var host=$("pluginView");if(host)host.hidden=true;
  _pluginChrome(false);
}
/* A1 数据在 v2 之前由父页存进同源 IndexedDB（peek-plugin-storage/kv），
   行形状 {k:"<pid>\\0<store>\\0<key>", v:value}。这里做一次性、通用导入：
   只读旧库、默认不删除，写入走 A2 存储 API；Blob 先走 blob 端点。*/
var LEGACY_DB="peek-plugin-storage",LEGACY_STORE="kv";
var IMPORT_PID="",IMPORT_ROWS=[],IMPORT_BUSY=false,IMPORT_PHASE="";
function _legacyDbList(){
  return new Promise(function(resolve){
    try{
      if(!window.indexedDB)return resolve(null);
      if(!indexedDB.databases)return resolve(null);
      indexedDB.databases().then(function(list){
        resolve((list||[]).map(function(d){return d&&d.name;}).filter(Boolean));
      },function(){resolve(null);});
    }catch(e){resolve(null);}
  });
}
function _legacyOpen(){
  return new Promise(function(resolve,reject){
    var created=false,req;
    try{req=indexedDB.open(LEGACY_DB);}catch(e){reject(e);return;}
    req.onupgradeneeded=function(){created=true;};
    req.onsuccess=function(){
      var db=req.result;
      if(!db.objectStoreNames.contains(LEGACY_STORE)){
        db.close();
        /* 仅探测时新建出来的空库删掉；原有库不动。*/
        if(created){try{indexedDB.deleteDatabase(LEGACY_DB);}catch(e){}}
        resolve(null);return;
      }
      resolve(db);
    };
    req.onerror=function(){reject(req.error||new Error("indexedDB open failed"));};
    req.onblocked=function(){reject(new Error("indexedDB blocked"));};
  });
}
function _legacyRows(pid){
  return _legacyDbList().then(function(names){
    if(names&&names.indexOf(LEGACY_DB)<0)return [];
    return _legacyOpen();
  }).then(function(db){
    if(!db)return [];
    return new Promise(function(resolve,reject){
      var rows=[],prefix=pid+"\u0000";
      var tx=db.transaction(LEGACY_STORE,"readonly");
      var req=tx.objectStore(LEGACY_STORE).openCursor(
        IDBKeyRange.bound(prefix,prefix+"\uffff"));
      req.onsuccess=function(){
        var cur=req.result;
        if(!cur)return;
        var row=cur.value;
        if(row&&typeof row.k==="string"&&row.k.indexOf(prefix)===0){
          var rest=row.k.slice(prefix.length),i=rest.indexOf("\u0000");
          if(i>0&&i<rest.length-1){
            rows.push({store:rest.slice(0,i),key:rest.slice(i+1),value:row.v});
          }
        }
        cur.continue();
      };
      tx.oncomplete=function(){db.close();resolve(rows);};
      tx.onerror=function(){db.close();reject(tx.error);};
      tx.onabort=function(){db.close();reject(tx.error||new Error("transaction aborted"));};
    });
  });
}
function _legacySeenKey(pid){return "peek-legacy-import:"+pid;}
function _legacyLaterKey(pid){return "peek-legacy-import-later:"+pid;}
/* 旧数据导入提示改为插件 pane 内横幅，不再开弹层*/
function _pluginBannerHide(){
  var b=$("pluginBanner");if(b)b.hidden=true;
}
function maybeOfferLegacyImport(pid){
  try{
    if(localStorage.getItem(_legacySeenKey(pid)))return;
    if(sessionStorage.getItem(_legacyLaterKey(pid)))return;
  }catch(e){}
  _legacyRows(pid).then(function(rows){
    if(!rows.length||PLUGIN_VIEW!==pid)return;
    IMPORT_PID=pid;IMPORT_ROWS=rows;
    var txt=$("pluginBannerText");
    if(txt)txt.textContent="发现 "+rows.length+" 条旧版浏览器数据，导入当前插件的服务端存储。";
    $("pluginImportOk").textContent="import";
    $("pluginImportOk").hidden=false;
    $("pluginImportOk").disabled=false;
    $("pluginImportLater").hidden=false;
    $("pluginImportLater").disabled=false;
    IMPORT_PHASE="";
    var banner=$("pluginBanner");if(banner)banner.hidden=false;
  },function(){});
}
function _importBody(text){
  var txt=$("pluginBannerText");
  if(txt)txt.textContent=text;
}
function pluginImportClick(){
  if(IMPORT_BUSY)return;
  if(IMPORT_PHASE==="done"||IMPORT_PHASE==="fail"){
    _pluginBannerHide();return;
  }
  runLegacyImport();
}
function pluginImportLater(){
  if(IMPORT_PID){
    try{sessionStorage.setItem(_legacyLaterKey(IMPORT_PID),"1");}catch(e){}
  }
  _pluginBannerHide();
}
function runLegacyImport(){
  if(IMPORT_BUSY||!IMPORT_PID)return;
  IMPORT_BUSY=true;IMPORT_PHASE="busy";
  var pid=IMPORT_PID,rows=IMPORT_ROWS,total=rows.length;
  var i=0,ops=[],bytes=0;
  $("pluginImportOk").disabled=true;
  $("pluginImportLater").disabled=true;
  function flush(batch){
    if(!batch||!batch.length)return Promise.resolve();
    return PLUGIN_BRIDGE.apiFor(pid,"batch",{ops:batch});
  }
  function step(){
    if(i>=rows.length)return flush(ops);
    var row=rows[i];
    return PLUGIN_BRIDGE.encodeFor(pid,row.value).then(function(value){
      ops.push({op:"put",store:row.store,key:row.key,value:value});
      try{bytes+=JSON.stringify(value).length+64;}catch(e){bytes+=1024;}
      i++;_importBody("正在导入 "+i+" / "+total);
      if(ops.length>=100||bytes>=4*1024*1024){
        var batch=ops;ops=[];bytes=0;
        return flush(batch).then(step);
      }
      return step();
    });
  }
  step().then(function(){
    try{localStorage.setItem(_legacySeenKey(pid),String(Date.now()));}catch(e){}
    IMPORT_BUSY=false;IMPORT_PHASE="done";
    _importBody("已导入 "+total+" 条；旧数据保留在浏览器中。");
    $("pluginImportLater").hidden=true;
    $("pluginImportOk").textContent="close";
    $("pluginImportOk").disabled=false;
  },function(err){
    IMPORT_BUSY=false;IMPORT_PHASE="fail";
    _importBody("失败："+((err&&err.message)||"导入未完成"));
    $("pluginImportLater").hidden=true;
    $("pluginImportOk").textContent="close";
    $("pluginImportOk").disabled=false;
  });
}
/* 搜索框有内容时显示清除 × 并替换 ↵ filter 提示；命令/确认态复用 #q，不显示 ×。*/
function syncSearchClear(){
  var q=$("q"),b=$("qClear"),h=$("cmdHint");
  if(!q||!b)return;
  var cmdMode=!!(CMD||WCMD||CONFIRM),has=!!q.value.length;
  b.hidden=cmdMode||!has;
  if(h&&!CONFIRM)h.hidden=!cmdMode&&has;
}
function render(){
  /* filters 的 clear 只服务搜索词——类型用 TYPE 的 all 行重置。
     只在 q 非空时出现；放在眼睛左侧，出现/消失时眼睛固定在右端不横跳。*/
  var qEl=$("q");
  if(qEl&&!CMD&&!CONFIRM)qEl.placeholder=TRASH_VIEW?"search trash…":"filter files…";   /**/
  $("clearFilters").hidden=!state.filters.q;
  syncSearchClear();
  _pvChrome();
  if(PLUGIN_VIEW){renderSidebar();renderPluginView();return;}
  if(TRASH_VIEW){renderSidebar();renderTrash();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(SHARES_VIEW){renderSidebar();renderShares();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(EDITED_VIEW){renderSidebar();renderEdited();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(HOSTING_VIEW){renderSidebar();renderHosting();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  /* 目录条目恒在文件之前（文件管理器惯例），两者一起分页*/
  var entries=visibleDirs().map(function(d){return {dir:d};})
    .concat(sorted().map(function(x){return {file:x};}));
  var pages=Math.max(1,Math.ceil(entries.length/state.pageSize));
  if(state.page>pages)state.page=pages;
  var start=(state.page-1)*state.pageSize,pageEntries=entries.slice(start,start+state.pageSize);
  renderSidebar();renderChips();renderCrumb();
  /* 计数分两个口径：已载入文件数（懒展开下 ≠ 全树总数）+ 当前显示条目数
     （含目录）。无子目录时两项相等，与旧口径一致。*/
  $("count").innerHTML="total <b>"+(F.length+visibleDirs().length)+"</b> · dirs <b>"+visibleDirs().length+"</b> · shown <b>"+entries.length+"</b>";
  renderContent(pageEntries);renderPager(pages,entries.length);
  renderActionBar();syncPickAll();
}
/* 内联 SVG 图标（零外部资源）。列表有**独立的前导图标列**：
   目录/图片/文本/网页/其他各有字形，名称列只放名称 → 文件夹名与文件名左对齐。*/
var ICONS={
  refresh:'<path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 5v5h-5"/>',
  theme:'<circle cx="12" cy="12" r="8"/><path d="M12 4v16"/>',
  edit:'<path d="M4 20h4L19.5 8.5a2.8 2.8 0 0 0-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/>',
  eye:'<path d="M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle cx="12" cy="12" r="2.6"/>',
  "eye-off":'<path d="M2.5 12S6 6 12 6c2 0 3.6.7 5 1.6M21.5 12S18 18 12 18c-2 0-3.6-.7-5-1.6"/><path d="M4 4l16 16"/>',
  /* 侧栏开关——PC 左分隔（侧栏）/ 手机底部分隔（底部 sheet）；返回上一层 ↰*/
  panel:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M9 5v14"/>',
  /* 手机底部 sheet → 底部分隔（panel 逆时针 90°）*/
  "panel-bottom":'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 15h18"/>',
  "up-level":'<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H12"/>',
  "arrow-up":'<path d="M12 19V5M6 11l6-6 6 6"/>',
  "arrow-down":'<path d="M12 5v14M6 13l6 6 6-6"/>',
  list:'<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  grid:'<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>',
  expand:'<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>',
  enter:'<path d="M5 12h14M13 6l6 6-6 6"/>',
  "chevron-left":'<path d="M15 5l-7 7 7 7"/>',
  "chevron-right":'<path d="M9 5l7 7-7 7"/>',
  close:'<path d="M6 6l12 12M18 6L6 18"/>',
  external:'<path d="M14 4h6v6M20 4l-8 8"/><path d="M20 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h4"/>',
  copy:'<rect x="8" y="9" width="11" height="11" rx="2"/><path d="M16 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/><path d="M11 13h5M13.5 13v4"/>',
  download:'<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  folder:'<path d="M3 7a2 2 0 0 1 2-2h3.7l1.8 2H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>',
  img:'<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M4.5 17l4.5-4.5 3.5 3.5 3-3 4.5 4.5"/>',
  /* 图标视觉重量对齐：三种"文档"桶（txt/html/other）原来只占 x6..18（宽 12），
     而同为 16px 方框的 folder/img 占 x3..21（宽 18）——真机量算下文档类明显瘦小。
     现统一到宽 17（x3..20）、高 18（y3..21），**折角仍 45°**（(16,3)→(20,7)），
     内部横线/代码符号按同一比例放宽，故观感一致而非"硬撑大"。*/
  txt:'<path d="M3 3h13l4 4v14H3z"/><path d="M8 10h8M8 13.5h8M8 17h5"/>',
  html:'<path d="M3 3h13l4 4v14H3z"/><path d="M11 12.5L9.5 14l1.5 1.5M14 12.5l1.5 1.5-1.5 1.5"/>',
  other:'<path d="M3 3h13l4 4v14H3z"/><path d="M8 14h8"/>',
  video:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9.5l5 2.5-5 2.5z"/>',
  audio:'<path d="M8 18V6l10-2v12"/><circle cx="5.5" cy="18" r="2.5"/><circle cx="15.5" cy="16" r="2.5"/>',
  disk:'<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.2"/>',
  wastebasket:'<path d="M5.5 7.5h13l-1 12.5H6.5zM4.5 7.5h15M9 10.5v7M12 10.5v7M15 10.5v7"/>',
  link:'<path d="M9.5 14.5l5-5"/><path d="M7.5 12.5l-2 2a3 3 0 004.2 4.2l2-2"/><path d="M16.5 11.5l2-2a3 3 0 00-4.2-4.2l-2 2"/>',
  hosting:'<circle cx="12" cy="12" r="8"/><path d="M4 12h16M12 4c3 3 3 13 0 16M12 4c-3 3-3 13 0 16"/>',
  edited:'<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h4"/>',
  plugins:'<rect x="4" y="4" width="6.5" height="6.5" rx="1.2"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.2"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.2"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.2"/><path d="M7.25 5.8v3M5.75 7.3h3"/>'
};
function svgIcon(name,size){
  return '<svg viewBox="0 0 24 24" width="'+size+'" height="'+size+'" fill="none" stroke="currentColor" '
    +'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    +(ICONS[name]||ICONS.other)+'</svg>';
}
function paintIcons(){
  Array.prototype.forEach.call(document.querySelectorAll("[data-icon]"),function(el){
    var n=el.getAttribute("data-icon"),sz=parseInt(el.getAttribute("data-icon-size")||"16",10);
    el.innerHTML=svgIcon(n,sz);
  });
}
function folderIcon(big){var s=el("span","ficon");s.innerHTML=svgIcon("folder",big?44:16);return s;}
function typeIcon(x,big){var s=el("span","ticon t-"+x.t);s.innerHTML=svgIcon(x.t,big?40:16);return s;}
function frow(label,on,count,attrs){
  var b=el("button","frow"+(on?" on":""));
  b.type="button";b.setAttribute("data-f",attrs.f);b.setAttribute("data-v",attrs.v);
  b.appendChild(el("span","dot"));
  var lb=el("span","lb2");lb.appendChild(el("bdi",null,label));
  if(attrs.title)lb.title=attrs.title;
  b.appendChild(lb);b.appendChild(el("span","n",String(count)));
  return b;
}
/* SYSTEM 行沿用 DIR 的 caret 槽与缩进；叶子显示暗点，shares 可展开 edited。
   不再加 16px 系统图标，只保留与 DIR 叶子一致的 3px 暗点。*/
function sysRow(label,on,count,attrs,opts){
  var o=opts||{},kids=!!o.kids,open=!!o.open;
  var row=frow(label,on,count,attrs);
  var car=el("span","car"+(kids?(open?" open":" live"):" leaf"));
  if(kids){
    car.innerHTML=svgIcon("chevron-right",12);
    car.setAttribute("data-sys-tree",o.tree||"shares");
    car.title="展开/收起";
  }
  row.insertBefore(car,row.firstChild);
  row.classList.add("sys");
  row.style.paddingLeft=(9+(o.depth||0)*14)+"px";
  return row;
}
function renderSidebar(){
  var f=state.filters,i,x,atRoot;
  /* 每行计数按"其余维度已生效"算——几遍单循环而不是每选项一遍 filter。
     "位置"（f.dir）也参与：空 f.dir = 各服务根的**直属**（与 inCwd 同口径）。*/
  var setsAllowed=!!(SERVICE&&!USB_VIEW&&!SHARE_VIEW&&!TRASH_VIEW&&!SHARES_VIEW&&!EDITED_VIEW
                     &&!HOSTING_VIEW);
  var tc={},tAll=0,dc={},dcTop=0,sc={},setVisible={};
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.q&&x.n.toLowerCase().indexOf(f.q)<0)continue;
    if(f.dir){if(x.dir!==f.dir)continue;}else if(!atRoot)continue;
    tc[x.t]=(tc[x.t]||0)+1;tAll++;
    if(setsAllowed&&SETS.length){for(var si=0;si<SETS.length;si++){
      if(_matchSetName(x.n,SETS[si]))sc[SETS[si].id]=(sc[SETS[si].id]||0)+1;}}}
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.q&&x.n.toLowerCase().indexOf(f.q)<0)continue;
    if(f.type&&x.t!==f.type)continue;
    dc[x.dir||""]=(dc[x.dir||""]||0)+1;
    if(atRoot)dcTop++;}
  var t=$("fType");t.innerHTML="";
  /* TYPE 可见性看"当前目录是否存在该格式"，忽略搜索与当前 type；
     行内数字仍按当前 q/dir 统计（不受当前 type 影响）。*/
  var baseTypes={};
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.dir){if(x.dir!==f.dir)continue;}else if(!atRoot)continue;
    baseTypes[x.t]=1;
    if(setsAllowed&&SETS.length){for(var sj=0;sj<SETS.length;sj++){
      if(_matchSetName(x.n,SETS[sj]))setVisible[SETS[sj].id]=1;}}}
  TYPES.forEach(function(row){
    if(row[0]&&!baseTypes[row[0]]&&f.type!==row[0])return;
    var on=row[0]?(f.type===row[0]&&!f.set):(!f.type&&!f.set);
    t.appendChild(frow(row[1],on,
      row[0]?(tc[row[0]]||0):(tAll+visibleDirs().length),{f:"type",v:row[0]}));});
  /* 自定义集与内置 TYPE 同一个单选组；行可见性沿用 （当前目录存在才显示，
     当前集即使 0 也保留；数字按当前 q/dir，不受当前 type/set 影响）。*/
  var fs=$("fSets");if(fs){fs.innerHTML="";
    if(setsAllowed){SETS.forEach(function(s){
      if(!setVisible[s.id]&&f.set!==s.id)return;
      fs.appendChild(frow(s.name,f.set===s.id,sc[s.id]||0,
        {f:"set",v:s.id,title:s.exts.join(" ")}));});}}
  var d=$("fDir");d.innerHTML="";
  var multiRoot=!!(SERVICE&&ROOTS.length>1);
  var rootPath=(!multiRoot&&ROOTS.length===1)?ROOTS[0]:null;
  if(multiRoot){
    ROOTS.forEach(function(r){syncRootRec(r);});
  }else{
    var topLabel=ROOTS.length===1?rootLabel(ROOTS[0]):"all roots";
    /* 顶层计数与子目录行同一口径（直接子项数，含目录），此前顶层只数文件。*/
    var rootDirs=0;
    for(i=0;i<DIRS.length;i++){if(ROOTS.indexOf(DIRS[i].dir)>=0)rootDirs++;}
    var rootRow=frow(topLabel,f.dir==="",dcTop+rootDirs,
                     {f:"dir",v:"",title:ROOTS.map(rootLabel).join("、")});
    /* 单根也把顶层做成可折叠节点；默认收起，当前在子目录时由 isExpanded 展开祖先。
       serve 的多根仍是旧的“all roots”平铺，不加根 caret，避免改变预览行为。*/
    if(rootPath){
      rootRow.style.paddingLeft="9px";
      var rootOpen=!!isExpanded({path:rootPath});
      var rootCar=el("span","car"+(rootDirs?(rootOpen?" open":" live"):" leaf"));
      if(rootDirs){rootCar.innerHTML=svgIcon("chevron-right",12);
        rootCar.setAttribute("data-root-tree",rootPath);rootCar.title="展开/收起";}
      rootRow.insertBefore(rootCar,rootRow.firstChild);
      if(rootOpen){
        var rootGuide=el("span","guides");rootGuide.setAttribute("aria-hidden","true");
        var rootGv=el("span","gv");rootGv.style.left="12px";rootGv.style.top="calc(50% + 7px)";rootGv.style.bottom="0";rootGuide.appendChild(rootGv);
        rootRow.insertBefore(rootGuide,rootRow.firstChild);
      }
    }
    d.appendChild(rootRow);
  }
  /* 真正的树——只画当前展开节点的子级；折叠只影响侧栏，不改变当前位置。*/
  var byParent={};
  DIRS.forEach(function(rec){var pp=parentOf(rec.path);(byParent[pp]=byParent[pp]||[]).push(rec);});
  Object.keys(byParent).forEach(function(k){byParent[k].sort(function(a,b){return cmpStr(a.name,b.name);});});
  function dirNode(rec,depth,isRoot){
    var kids=(byParent[rec.path]||[]).length>0||(rec.sub||0)>0;
    var open=kids&&isExpanded(rec);
    var row=frow((isRoot?rootLabel(rec.path):"./"+rec.name),f.dir===rec.path,rec.n,
                 {f:"dir",v:rec.path,title:disp(rec.path)});
    row.setAttribute("data-nav",rec.id);           /* 点击先按需拉这一层*/
    row.style.paddingLeft=(9+depth*14)+"px";
    row.setAttribute("data-depth",String(depth));
    var guide=el("span","guides");guide.setAttribute("aria-hidden","true");
    for(var gd=0;gd<depth;gd++){
      var gv=el("span","gv");gv.style.left=(12+gd*14)+"px";guide.appendChild(gv);
    }
    if(depth>0){
      var gh=el("span","gh");gh.style.left=(12+(depth-1)*14)+"px";gh.style.width="7px";guide.appendChild(gh);
    }
    if(open){
      var go=el("span","gv");go.style.left=(12+depth*14)+"px";go.style.top="calc(50% + 7px)";go.style.bottom="0";guide.appendChild(go);
    }
    row.insertBefore(guide,row.firstChild);
    var car=el("span","car"+(kids?(open?" open":" live"):" leaf"));
    if(kids){car.innerHTML=svgIcon("chevron-right",12);car.setAttribute("data-tree",rec.id);car.title="展开/收起";}
    row.insertBefore(car,row.firstChild);
    d.appendChild(row);
    if(open)walk(rec.path,depth+1);
  }
  function walk(parent,depth){
    (byParent[parent]||[]).forEach(function(rec){dirNode(rec,depth,false);});
  }
  if(multiRoot){
    ROOTS.forEach(function(r){
      var rec=dirById(ROOT_IDS[r]);if(!rec)return;
      dirNode(rec,0,true);
    });
  }else if(rootPath){
    if(isExpanded({path:rootPath}))walk(rootPath,1);
  }else{
    ROOTS.forEach(function(r){walk(r,1);});      /* serve 多根：保持旧的全平铺*/
  }
  /* 回收站/分享仍是独立栏目，但行构造与 DIR 一致（caret 槽 + 单击语义）；
     shares 仅在存在编辑归档时显示 caret，并把 edited 作为 depth=1 子行。*/
  var sys=$("fSys");sys.innerHTML="";
  var sysOn=!!(SERVICE&&!USB_VIEW);
  $("sysSep").hidden=!sysOn;$("sysHead").hidden=!sysOn;sys.hidden=!sysOn;
  if(sysOn){
    var trRow=sysRow("trash",TRASH_VIEW,TRASH_COUNT,{f:"trash",v:""});
    trRow.setAttribute("data-trash","1");
    sys.appendChild(trRow);
    var hasEdited=EDITED_COUNT>0;
    var shRow=sysRow("links",SHARES_VIEW,SHARE_COUNT,{f:"shares",v:""},
                     {kids:hasEdited,open:!!SYS_OPEN.shares,tree:"shares"});
    shRow.setAttribute("data-shares","1");
    sys.appendChild(shRow);
    if(hasEdited&&SYS_OPEN.shares){
      var edRow=sysRow("edited",EDITED_VIEW,EDITED_COUNT,{f:"edited",v:""},{depth:1});
      edRow.setAttribute("data-edited","1");
      sys.appendChild(edRow);
    }
    /* 公开托管管理；常驻行（发布后需要入口）*/
    var hostRow=sysRow("hosting",HOSTING_VIEW,HOSTING_COUNT,{f:"hosting",v:""});
    hostRow.setAttribute("data-hosting","1");
    sys.appendChild(hostRow);
    PLUGINS.filter(function(p){return p&&p.group==="system";}).forEach(function(p){
      var srow=sysRow(p.title,PLUGIN_VIEW===p.id,"",{f:"plugin",v:p.id});
      srow.setAttribute("data-plugin",p.id);srow.title=p.title;
      sys.appendChild(srow);
    });
  }
  var pluginRows=PLUGINS.filter(function(p){return p&&p.group!=="system";});
  var pf=$("fPlugins");
  if(pf){pf.innerHTML="";
    if(SERVICE){pluginRows.forEach(function(p){
      var prow=sysRow(p.title,PLUGIN_VIEW===p.id,"",{f:"plugin",v:p.id});
      prow.setAttribute("data-plugin",p.id);prow.title=p.title;
      pf.appendChild(prow);
    });}}
  var ph=$("pluginsHead"),ps=$("pluginsSep");
  var showPlugins=!!(SERVICE&&pluginRows.length);
  if(ph)ph.hidden=!showPlugins;
  if(ps)ps.hidden=!showPlugins;
}
function renderCrumb(){
  var c=$("crumb"),f=state.filters;
  c.innerHTML="";
  if(TRASH_VIEW){
    var top=el("button","cseg","roots");top.type="button";top.setAttribute("data-crumb","");c.appendChild(top);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","trash"));
    return;
  }
  if(SHARES_VIEW){
    var top2=el("button","cseg","roots");top2.type="button";top2.setAttribute("data-crumb","");c.appendChild(top2);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","links"));
    return;
  }
  if(EDITED_VIEW){
    var top3=el("button","cseg","roots");top3.type="button";top3.setAttribute("data-crumb","");c.appendChild(top3);
    c.appendChild(el("span","csep","›"));
    var shCrumb=el("button","cseg","links");shCrumb.type="button";shCrumb.setAttribute("data-crumb-view","shares");c.appendChild(shCrumb);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","edited"));
    return;
  }
  if(HOSTING_VIEW){
    var topH=el("button","cseg","roots");topH.type="button";topH.setAttribute("data-crumb","");c.appendChild(topH);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","hosting"));
    return;
  }
  var up=el("button","up");up.type="button";up.innerHTML=svgIcon("up-level",16);up.id="crumbUp";up.title="上一级";up.disabled=!f.dir;
  c.appendChild(up);
  var topLabel=ROOTS.length===1?rootLabel(ROOTS[0]):"roots";
  var top=el("button","cseg"+(f.dir?"":" on"),topLabel);
  top.type="button";top.setAttribute("data-crumb","");c.appendChild(top);
  if(f.dir){
    var r=rootOf(f.dir)||"";
    var rel=(r&&f.dir!==r)?f.dir.slice(r.length+1):"";
    if(ROOTS.length>1&&r){
      c.appendChild(el("span","csep","›"));
      var rb=el("button","cseg"+(f.dir===r?" on":""),rootLabel(r));
      rb.type="button";rb.setAttribute("data-crumb",r);c.appendChild(rb);
    }
    if(rel){var acc=r;
      rel.split("/").forEach(function(p){acc+="/"+p;
        c.appendChild(el("span","csep","›"));
        var b=el("button","cseg"+(acc===f.dir?" on":""),p);
        b.type="button";b.setAttribute("data-crumb",acc);c.appendChild(b);});}
  }
  /* 手机面包屑是横滑容器——每次重建后停到最右，保证当前目录可见（桌面不滚动时为 0）*/
  c.scrollLeft=c.scrollWidth;
}
function renderChips(){
  var f=state.filters,c=$("chips");c.innerHTML="";var out=[];
  if(f.q)out.push(["q",'search: "'+f.q+'"']);
  if(f.type)out.push(["type","type: "+typeName(f.type)]);
  if(f.set){var ss=setById(f.set);out.push(["set","set: "+(ss?ss.name:f.set)]);}
  if(f.dir)out.push(["dir","dir: "+(f.dir.split("/").pop()||f.dir)]);
  out.forEach(function(it){
    var s=el("span","chip");s.appendChild(document.createTextNode(it[1]));
    var b=el("button");b.type="button";b.innerHTML=svgIcon("close",12);b.title="移除该筛选";
    b.setAttribute("data-chip",it[0]);s.appendChild(b);c.appendChild(s);});
}
function renderContent(entries){
  var c=$("content");c.innerHTML="";
  if(!entries.length){
    if(RECV_VIEW){c.appendChild(el("div","empty","no files uploaded yet — press upload or drop files here"));return;}
    var f=state.filters;
    var e=el("div","empty");
    e.appendChild(document.createTextNode((f.q||f.type)?"no matching files":"nothing to show here"));
    var b=el("button","b q","clear");b.type="button";b.id="efClear";
    e.appendChild(document.createElement("br"));e.appendChild(b);c.appendChild(e);return;}
  if(RECV_VIEW){c.appendChild(listView(entries));return;}
  if(state.view==="grid")c.appendChild(gridView(entries));else c.appendChild(listView(entries));
}
function dirRow(d){
  var r=document.createElement("tr");r.className="drow";
  r.setAttribute("data-dir-key",d.id);
  if(state.selectedDirs[d.id])r.className+=" sel";
  var td0=el("td");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
  cb.checked=!!state.selectedDirs[d.id];cb.setAttribute("data-dir-pick",d.id);
  cb.setAttribute("aria-label","选中目录 "+d.name);td0.appendChild(cb);r.appendChild(td0);
  var tdi=el("td","c-icon");tdi.appendChild(folderIcon(false));r.appendChild(tdi);
  var tdn=el("td","name");
  var a=el("a",null,d.name);a.href="#";a.setAttribute("data-enter",d.id);tdn.appendChild(a);
  var sub=el("span","sub");sub.appendChild(el("bdi",null,disp(d.path)));tdn.appendChild(sub);r.appendChild(tdn);
  r.appendChild(el("td","c-type","dir"));
  r.appendChild(el("td","dim",d.n+(d.n===1?" item":" items")));
  r.appendChild(el("td","dim c-time","—"));
  var tda=el("td","acts");var go=el("a");go.innerHTML=svgIcon("enter",14);go.href="#";go.title="进入";go.setAttribute("data-enter",d.id);
  tda.appendChild(go);r.appendChild(tda);
  return r;
}
function fileRow(x){
  var r=document.createElement("tr");
  r.setAttribute("data-key",x.k);
  if(state.selected[x.k])r.className+=" sel";
  if(state.cursor===x.k)r.className+=" cur-row";
  var td0=document.createElement("td");
  var c2=document.createElement("input");c2.type="checkbox";c2.className="cbx";c2.checked=!!state.selected[x.k];
  if(RECV_VIEW){c2.disabled=true;c2.setAttribute("aria-disabled","true");}
  c2.setAttribute("data-pick",x.k);c2.setAttribute("aria-label","选中 "+x.n);td0.appendChild(c2);r.appendChild(td0);
  var tdi=el("td","c-icon");tdi.appendChild(typeIcon(x));r.appendChild(tdi);
  var tdn=el("td","name");
  if(RECV_VIEW){tdn.appendChild(document.createTextNode(x.n));}
  else{
    var a=el("a",null,x.n);
    if(SHARE_VIEW&&x.dl){a.href=x.d;a.setAttribute("download",x.n);}
    else{a.href=x.u;a.setAttribute("data-open",x.k);}
    tdn.appendChild(a);
  }
  if(!SHARE_VIEW){var sub=el("span","sub");sub.appendChild(el("bdi",null,disp(x.p||"")));tdn.appendChild(sub);}
  r.appendChild(tdn);
  r.appendChild(el("td","c-type",typeName(x.t)));
  r.appendChild(el("td","dim",fmt(x.s)));
  r.appendChild(el("td","dim c-time",fmtRel(x.mt)));
  var tda=el("td","acts");
  if(!RECV_VIEW){
    var da=el("a");da.innerHTML=svgIcon("download",14);da.href=x.d;da.title="download";da.setAttribute("download",x.n);
    if(SHARE_VIEW){
      if(!x.dl){var pva=el("a");pva.innerHTML=svgIcon("expand",14);pva.href=x.u;
        pva.title="preview";pva.setAttribute("data-open",x.k);
        tda.appendChild(pva);tda.appendChild(document.createTextNode(" "));}
      tda.appendChild(da);
    }
    else if(x.dl&&!x.tx){tda.appendChild(da);}                /* disk 下载专用；html/svg 源码可预览*/
    else{
      var pa=el("a");pa.innerHTML=svgIcon("expand",14);pa.href=x.u;pa.title="preview";pa.setAttribute("data-open",x.k);
      tda.appendChild(pa);tda.appendChild(document.createTextNode(" "));tda.appendChild(da);
    }
  }
  r.appendChild(tda);
  return r;
}
function listView(entries){
  var wrap=el("div"),tb=el("table","filelist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";h0.setAttribute("aria-label","选择");tr.appendChild(h0);
  var hi=el("th","c-icon");hi.style.width="var(--col-icon)";hi.setAttribute("aria-label","类型");tr.appendChild(hi);
  [["name","name","",""],["type","type","c-type","var(--col-type)"],["size","size","c-size","var(--col-size)"],["mtime","modified","c-time","var(--col-time)"]]
    .forEach(function(col){
      var th=el("th","sortable "+(col[2]||""),"");
      th.setAttribute("data-k",col[0]);if(col[3])th.style.width=col[3];
      if(state.sort.key===col[0])th.setAttribute("data-dir",state.sort.dir);
      th.appendChild(document.createTextNode(col[1]));tr.appendChild(th);});
  var ha=el("th","c-acts");ha.style.width="var(--col-acts)";ha.textContent="";tr.appendChild(ha);
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  entries.forEach(function(e){body.appendChild(e.dir?dirRow(e.dir):fileRow(e.file));});
  tb.appendChild(body);wrap.appendChild(tb);return wrap;
}
function dirCard(d){
  var card=el("div","card folder"+(state.selectedDirs[d.id]?" sel":""));
  card.setAttribute("data-enter",d.id);
  card.setAttribute("data-dir-key",d.id);
  var pick=el("label","pick");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
  cb.checked=!!state.selectedDirs[d.id];cb.setAttribute("data-dir-pick",d.id);
  cb.setAttribute("aria-label","选中目录 "+d.name);pick.appendChild(cb);card.appendChild(pick);
  var th=el("div","thumb fthumb");th.appendChild(folderIcon(true));card.appendChild(th);
  var info=el("div","info");var nm=el("div","nm");
  var a=el("a",null,d.name);a.href="#";a.setAttribute("data-enter",d.id);nm.appendChild(a);info.appendChild(nm);
  var pt=el("div","pt");pt.appendChild(el("bdi",null,disp(d.path)));info.appendChild(pt);
  info.appendChild(el("div","mt","dir · "+d.n+" items"));
  card.appendChild(info);return card;
}
function fileCard(x){
  var card=el("div","card"+(state.selected[x.k]?" sel":"")+(state.cursor===x.k?" cur-row":""));
  card.setAttribute("data-key",x.k);
  var pick=el("label","pick");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";cb.checked=!!state.selected[x.k];
  cb.setAttribute("data-pick",x.k);cb.setAttribute("aria-label","选中 "+x.n);pick.appendChild(cb);card.appendChild(pick);
  var th=el("div","thumb");
  if(x.t==="img"&&!x.dl){var im=document.createElement("img");im.src=x.u;im.alt=x.n;im.loading="lazy";im.decoding="async";th.appendChild(im);}
  else if(x.t==="video"||x.t==="audio")th.appendChild(typeIcon(x,true));   /* 只给字形，不预载*/
  else th.textContent=typeName(x.t);
  card.appendChild(th);
  var info=el("div","info");var nm=el("div","nm");var a=el("a",null,x.n);
  if(SHARE_VIEW&&x.dl){a.href=x.d;a.setAttribute("download",x.n);}
  else{a.href=x.u;a.setAttribute("data-open",x.k);}
  nm.appendChild(a);info.appendChild(nm);
  if(!SHARE_VIEW){var pt=el("div","pt");pt.appendChild(el("bdi",null,disp(x.p||"")));info.appendChild(pt);}
  var mt=el("div","mt",typeName(x.t)+" · "+fmt(x.s));info.appendChild(mt);
  card.appendChild(info);return card;
}
function gridView(entries){
  var g=el("div","grid");
  entries.forEach(function(e){g.appendChild(e.dir?dirCard(e.dir):fileCard(e.file));});
  return g;
}
function sizeBtn(){
  /* 每页条数 = 文本按钮，点击循环 100 → 300 → 500 → 1000 → 100（取消 50）*/
  var i=PAGE_SIZES.indexOf(state.pageSize),next=PAGE_SIZES[(i+1)%PAGE_SIZES.length];
  var b=el("button","sz",state.pageSize+"/page");b.type="button";
  b.setAttribute("data-size","1");
  b.title="每页条数："+state.pageSize+"（点击切换 "+next+"）";
  b.setAttribute("aria-label",b.title);
  return b;
}
function renderPager(pages,total){
  /* `N items · < 1/2 >` + 右侧 `100/page`；点 1/2 在命令栏输入页码*/
  var p=$("pager");p.innerHTML="";
  p.appendChild(el("span","info",(total||0)+" items"));
  if(pages>1){
    p.appendChild(el("span","sep","·"));
    var nav=el("span","nav");
    var prev=el("button","pg prev","<");prev.type="button";prev.title="上一页";prev.setAttribute("aria-label","上一页");
    prev.disabled=state.page<=1;prev.setAttribute("data-go",String(state.page-1));nav.appendChild(prev);
    var pg=el("button","pages",state.page+"/"+pages);pg.type="button";
    pg.setAttribute("data-jump",String(pages));pg.title="跳转到页码";
    pg.setAttribute("aria-label","跳转到页码");
    nav.appendChild(pg);
    var next=el("button","pg next",">");next.type="button";next.title="下一页";next.setAttribute("aria-label","下一页");
    next.disabled=state.page>=pages;next.setAttribute("data-go",String(state.page+1));nav.appendChild(next);
    p.appendChild(nav);
  }
  var box=el("span","pgsize");box.appendChild(sizeBtn());p.appendChild(box);
}
function selCount(){return nKeys(state.selected)+nKeys(state.selectedDirs);}
function clearSelection(){state.selected={};state.selectedDirs={};}
/* marks 退役后的交接方式——把选中项的绝对路径复制到剪贴板，外部 AI 直接接收。*/
function selectedPaths(){
  var out=[];
  Object.keys(state.selected).forEach(function(k){var x=byKey(k);if(x&&x.p)out.push(x.p);});
  Object.keys(state.selectedDirs).forEach(function(id){var d=dirById(id);if(d&&d.path)out.push(d.path);});
  return out;
}
function copyPaths(){
  var paths=selectedPaths();
  if(!paths.length){toast("没有选中项");return;}
  var text=paths.join("\n");
  function done(){toast("已复制 "+paths.length+" 条路径");}
  function fallback(){
    var ta=document.createElement("textarea");ta.value=text;
    ta.style.position="fixed";ta.style.left="-9999px";ta.setAttribute("readonly","");
    document.body.appendChild(ta);ta.select();
    var ok=false;try{ok=document.execCommand("copy");}catch(e){}
    document.body.removeChild(ta);
    if(ok)done();else toast("复制失败：请手动选择路径");
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done,fallback);
  }else{fallback();}
}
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
  /* 上传仅返回单条 entry，不能用它的 rev 确认整个列表已同步。*/
  if(!j||!j.entry||typeof j.rev!=="number")return;
  UP.rev=j.rev;
  SERVICE_WATCH_SIG=null;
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
  return !!(window.matchMedia&&window.matchMedia("(max-width:820px)").matches);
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
/* ---------- 浮层开关（含焦点管理） ----------*/
/* 打开时把焦点移入浮层、关闭时**归还给触发元素**——键盘用户不会"丢失焦点"到 body。
   不做完整 focus trap（浮层内 Tab 仍可走到页面其余控件）：本页是临时查看工具，
   焦点移动 + Esc 关闭 + 归还已满足  的验收判据，且实现面小、不易出 bug。*/
var _lastFocus=null;
function _rememberFocus(el){_lastFocus=el||document.activeElement;}
function _restoreFocus(){var e=_lastFocus;_lastFocus=null;if(e&&e.focus){try{e.focus();}catch(err){}}}
function _utilShow(id){
  var up=$("utilPane"),mn=document.querySelector(".mn");if(!up||!mn)return;
  up.hidden=false;mn.classList.add("util-mode");
  ["shareOv","hostingOv","shareHistoryOv"].forEach(function(x){
    if(x!==id && $(x) && $(x).classList.contains("open"))$(x).classList.remove("open");
  });
  var tab=id==="hostingOv"?"hosting":(id==="shareHistoryOv"?"history":"share");
  var hb=document.querySelector('.util-tabs .ut[data-util="history"]');
  if(hb)hb.hidden=(tab!=="history");
  Array.prototype.forEach.call(document.querySelectorAll(".util-tabs .ut"),function(b){
    b.classList.toggle("on",b.getAttribute("data-util")===tab);
  });
}
function _utilHideIfClosed(){
  var up=$("utilPane");if(!up)return;
  if($("shareOv").classList.contains("open")||$("hostingOv").classList.contains("open")||$("shareHistoryOv").classList.contains("open"))return;
  up.hidden=true;
  var mn=document.querySelector(".mn");if(mn)mn.classList.remove("util-mode");
}
function openModal(id,trigger){
  if(CONFIRM)cancelConfirm();                 /* 打开其它 modal 时先收确认*/
  if(id==="shareOv"||id==="hostingOv"||id==="shareHistoryOv")_utilShow(id);
  _rememberFocus(trigger);$(id).classList.add("open");
  var f=$(id).querySelector(".danger,.x,button");if(f&&f.focus)f.focus();
}
function closeModal(id){var el=$(id);if(!el.classList.contains("open"))return;el.classList.remove("open");_restoreFocus();
  if(id==="shareOv"||id==="hostingOv"||id==="shareHistoryOv")_utilHideIfClosed();
  /* 详情抽屉与筛选 sheet / 清单抽屉共用一层 scrim——只在没有别的浮层时才收起它*/
  if(id==="xsheet"&&!$("sidebar").classList.contains("sheet"))
    $("scrim").classList.remove("show");}
/* 工具 pane 弹层同一时刻只应打开一个，按 DOM 顺序取最后一个打开的 .modal；
   conflictOv 在 Esc 分支里按既有优先级单独处理。*/
function _topOpenModal(){
  var ms=document.querySelectorAll(".modal.open");
  for(var i=ms.length-1;i>=0;i--){
    if(ms[i].id&&ms[i].id!=="conflictOv")return ms[i].id;
  }
  return "";
}

/* 手机详情抽屉（D2）：点列表行的**空白区**滑出——类型/大小/修改时间 + 路径 + 操作。
   只在 ≤760px 生效（桌面该浮层 display:none，且这里也按同断点守卫）。
   操作按钮**静态写在模板里**（预览/下载/进入各自显隐），关闭与「进入」都走既有的
   `[data-close]` 委托，故**没有任何新增事件绑定**（的 31 不变）。*/
var _xsheetRow=null;
function xsheetOpen(tr){
  var key=tr.getAttribute("data-key"),x=key?byKey(key):null;
  var nm=tr.querySelector?tr.querySelector("td.name a"):null;
  $("xname").textContent=nm?nm.textContent:"";
  if(x)$("xmeta").textContent=typeName(x.t)+" · "+fmt(x.s)+" · "+fmtTime(x.mt);
  else{var d=tr.querySelector("td.dim");$("xmeta").textContent="文件夹 · "+(d?d.textContent.trim():"");}
  var sub=tr.querySelector("td.name .sub");
  $("xpath").textContent=x?disp(x.p):(sub?sub.textContent:"");
  var op=$("xopen"),dl=$("xdl"),en=$("xenter");
  if(x){dl.href=x.d;dl.setAttribute("download",x.n);
    op.style.display="";dl.style.display="";en.style.display="none";}
  else{op.style.display="none";dl.style.display="none";en.style.display="";}
  _xsheetRow=tr;
  _rememberFocus(nm||tr);
  $("xsheet").classList.add("open");$("scrim").classList.add("show");
  var c=$("xclose");if(c&&c.focus)c.focus();
}

/* ---------- 搜索下拉（文件/目录 + `/` Web 命令前缀建议） ----------*/
var SDROP={open:false,rows:[],nodes:[],idx:-1,total:0,blurT:null},SDROP_MAX=50;
var SDROP_CMDS=[
  {code:"peekserver accent",act:"run",label:"显示当前强调色与可选值",cat:"accent"},
  {code:"peekserver accent green",act:"run",label:"切换强调色为 green",cat:"accent"},
  {code:"peekserver accent blue",act:"run",label:"切换强调色为 blue",cat:"accent"},
  {code:"peekserver accent violet",act:"run",label:"切换强调色为 violet",cat:"accent"},
  {code:"peekserver accent teal",act:"run",label:"切换强调色为 teal",cat:"accent"},
  {code:"peekserver accent rose",act:"run",label:"切换强调色为 rose",cat:"accent"},
  {code:"peekserver set",act:"fill",fill:"peekserver set ",label:"新建/覆盖筛选集：<name> [=] <ext>...",cat:"filter set"},
  {code:"peekserver unset",act:"fill",fill:"peekserver unset ",label:"删除筛选集：<name>",cat:"filter set"}
];
function sdropAllowed(){
  var q=$("q");
  if(!q||document.activeElement!==q)return false;
  if(CONFIRM||CMD)return false;
  if(WCMD&&(!webCmdAllowed()||WCMD.busy))return false;
  if(PLUGIN_VIEW||TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW||RECV_VIEW)return false;
  if(document.querySelector(".modal.open,.xsheet.open"))return false;
  return q.offsetParent!==null;
}
function sdropClose(){
  var q=$("q"),box=$("sdrop");
  if(!SDROP.open&&(!box||box.hidden))return;
  SDROP.open=false;SDROP.rows=[];SDROP.nodes=[];SDROP.idx=-1;SDROP.total=0;
  if(box){box.hidden=true;box.innerHTML="";}
  if(q){q.setAttribute("aria-expanded","false");q.removeAttribute("aria-activedescendant");}
}
function sdropSelect(i){
  if(!SDROP.nodes.length){SDROP.idx=-1;return;}
  if(i<0)i=SDROP.nodes.length-1;
  if(i>=SDROP.nodes.length)i=0;
  SDROP.idx=i;
  for(var j=0;j<SDROP.nodes.length;j++){
    var n=SDROP.nodes[j],on=j===i;
    n.classList.toggle("on",on);
    n.setAttribute("aria-selected",on?"true":"false");
  }
  var q=$("q");
  if(q)q.setAttribute("aria-activedescendant",SDROP.nodes[i].id);
  try{SDROP.nodes[i].scrollIntoView({block:"nearest"});}catch(e){}
}
function sdropMove(d){
  if(!SDROP.nodes.length)return;
  sdropSelect((SDROP.idx<0?0:SDROP.idx)+d);
}
function sdropCmdSlash(raw){return String(raw||"").charAt(0)==="/";}
function sdropCmdDisplay(code,slash){
  var s=String(code||"");
  return slash?"/"+s.replace(/^peekserver\s+/,""):s;
}
function sdropCmdRow(cmd,box,slash){
  var i=SDROP.rows.length,row=el("div","srow scmdrow");
  var code=sdropCmdDisplay(cmd.code,slash);
  row.id="sdrop-r"+i;
  row.setAttribute("role","option");
  row.setAttribute("aria-selected","false");
  row.setAttribute("data-sdrop",String(i));
  row.setAttribute("data-sdrop-kind","cmd");
  row.setAttribute("data-sdrop-value",code);
  row.setAttribute("data-sdrop-act",cmd.act);
  row.appendChild(el("span","scmd","$"));
  row.appendChild(el("span","sname",code));
  row.appendChild(el("span","ssub",cmd.label));
  row.appendChild(el("span","smeta",cmd.cat));
  box.appendChild(row);
  SDROP.rows.push({kind:"cmd",cmd:cmd,slash:!!slash});
  SDROP.nodes.push(row);
}
function sdropCmdQuery(raw){
  var s=String(raw||"").replace(/[ \t]+/g," ").toLowerCase();
  if(s.charAt(0)==="/")s="peekserver "+s.slice(1).replace(/^\s+/,"");
  return s;
}
function sdropCmdMatches(raw){
  var qn=sdropCmdQuery(raw),out=[];
  if(!qn)return out;
  for(var i=0;i<SDROP_CMDS.length;i++){
    if(SDROP_CMDS[i].code.indexOf(qn)===0)out.push(SDROP_CMDS[i]);
  }
  return out;
}
function sdropCollectForQuery(q){
  var f=state.filters,old=f.q;
  f.q=String(q||"").toLowerCase();
  var dirs,files;
  try{dirs=visibleDirs();files=sorted();}finally{f.q=old;}
  return {dirs:dirs,files:files};
}
function sdropCmdFill(cmd,slash){
  if(!cmd)return;
  var q=$("q");
  if(typeof slash!=="boolean")slash=q?sdropCmdSlash(q.value):false;
  sdropClose();
  if(!q)return;
  q.value=sdropCmdDisplay(cmd.fill||cmd.code,slash);
  try{q.setSelectionRange(q.value.length,q.value.length);}catch(e){}
  q.focus();
}
function sdropCmdRun(cmd,slash){
  if(!cmd)return;
  var q=$("q");
  if(typeof slash!=="boolean")slash=q?sdropCmdSlash(q.value):false;
  sdropClose();
  if(!WCMD||WCMD.busy)return;
  if(q)q.value=sdropCmdDisplay(cmd.code,slash);
  submitWebCmd();
}
function sdropCmdActivate(cmd,slash){
  if(!cmd)return;
  if(cmd.act==="fill")sdropCmdFill(cmd,slash);
  else sdropCmdRun(cmd,slash);
}
function sdropRow(kind,obj,box){
  var i=SDROP.rows.length,row=el("div","srow");
  row.id="sdrop-r"+i;
  row.setAttribute("role","option");
  row.setAttribute("aria-selected","false");
  row.setAttribute("data-sdrop",String(i));
  row.setAttribute("data-sdrop-kind",kind);
  row.setAttribute("data-sdrop-value",kind==="dir"?obj.id:obj.k);
  row.appendChild(kind==="dir"?folderIcon(false):typeIcon(obj));
  var nm=kind==="dir"?obj.name:obj.n;
  var path=kind==="dir"?disp(obj.path):disp(obj.p||"");
  row.appendChild(el("span","sname",nm));
  if(path)row.appendChild(el("span","ssub",path));
  var meta=kind==="dir"?(obj.n+(obj.n===1?" item":" items")):(typeName(obj.t)+" · "+fmt(obj.s));
  row.appendChild(el("span","smeta",meta));
  box.appendChild(row);
  SDROP.rows.push(kind==="dir"?{kind:"dir",dir:obj}:{kind:"file",file:obj});
  SDROP.nodes.push(row);
}
function sdropBuild(){
  var box=$("sdrop");if(!box)return;
  var dirs=visibleDirs(),files=sorted(),total=dirs.length+files.length;
  box.innerHTML="";
  SDROP.open=true;SDROP.rows=[];SDROP.nodes=[];SDROP.idx=-1;SDROP.total=total;
  var dirsShown=Math.min(dirs.length,SDROP_MAX);
  var filesShown=Math.min(files.length,Math.max(0,SDROP_MAX-dirsShown));
  if(dirsShown){
    var dh=el("div","ssec","dirs");dh.setAttribute("role","presentation");box.appendChild(dh);
    for(var di=0;di<dirsShown;di++)sdropRow("dir",dirs[di],box);
  }
  if(filesShown){
    var fh=el("div","ssec","files");fh.setAttribute("role","presentation");box.appendChild(fh);
    for(var fi=0;fi<filesShown;fi++)sdropRow("file",files[fi],box);
  }
  if(!SDROP.rows.length){
    var em=el("div","sempty","no matching files");em.setAttribute("role","presentation");box.appendChild(em);
  }
  var foot=el("div","sfoot");foot.setAttribute("role","presentation");
  if(total>SDROP.rows.length)foot.appendChild(el("span","scount","showing "+SDROP.rows.length+" of "+total));
  else if(total)foot.appendChild(el("span","scount",total+" result"+(total===1?"":"s")));
  foot.appendChild(el("span","shint",SDROP.rows.length?"↑↓ select · ↵ open · esc close":"esc close"));
  box.appendChild(foot);
  box.hidden=false;box.scrollTop=0;
  var q=$("q");
  if(q)q.setAttribute("aria-expanded","true");
  if(SDROP.nodes.length)sdropSelect(0);
  else if(q)q.removeAttribute("aria-activedescendant");
}
function sdropCommandBuild(raw){
  var box=$("sdrop");if(!box)return;
  var cmds=sdropCmdMatches(raw);
  if(!cmds.length){sdropClose();return;}
  var slash=sdropCmdSlash(raw);
  var qn=sdropCmdQuery(raw);
  var rest=qn.replace(/^peekserver(?:\s+|$)/,"").trim();
  var dirs=[],files=[];
  if(rest){var m=sdropCollectForQuery(rest);dirs=m.dirs;files=m.files;}
  box.innerHTML="";
  SDROP.open=true;SDROP.rows=[];SDROP.nodes=[];SDROP.idx=-1;
  var total=cmds.length+dirs.length+files.length;SDROP.total=total;
  var remaining=SDROP_MAX;
  var cshow=Math.min(cmds.length,remaining);remaining-=cshow;
  var dshow=Math.min(dirs.length,remaining);remaining-=dshow;
  var fshow=Math.min(files.length,remaining);
  if(cshow){
    var ch=el("div","ssec","commands");ch.setAttribute("role","presentation");box.appendChild(ch);
    for(var ci=0;ci<cshow;ci++)sdropCmdRow(cmds[ci],box,slash);
  }
  if(dshow){
    var dh=el("div","ssec","dirs");dh.setAttribute("role","presentation");box.appendChild(dh);
    for(var di=0;di<dshow;di++)sdropRow("dir",dirs[di],box);
  }
  if(fshow){
    var fh=el("div","ssec","files");fh.setAttribute("role","presentation");box.appendChild(fh);
    for(var fi=0;fi<fshow;fi++)sdropRow("file",files[fi],box);
  }
  var foot=el("div","sfoot");foot.setAttribute("role","presentation");
  if(total>SDROP.rows.length)foot.appendChild(el("span","scount","showing "+SDROP.rows.length+" of "+total));
  else foot.appendChild(el("span","scount",total+" result"+(total===1?"":"s")));
  foot.appendChild(el("span","shint","↑↓ select · ↵ run · tab complete · esc close"));
  box.appendChild(foot);
  box.hidden=false;box.scrollTop=0;
  var q=$("q");
  if(q)q.setAttribute("aria-expanded","true");
  if(SDROP.nodes.length)sdropSelect(0);
  else if(q)q.removeAttribute("aria-activedescendant");
}
function sdropSync(){
  if(!SDROP)return;
  if(!sdropAllowed()){sdropClose();return;}
  var q=$("q"),raw=String(q.value||"");
  if(WCMD){sdropCommandBuild(raw);return;}
  var v=raw.trim().toLowerCase();
  if(!v||v!==state.filters.q){sdropClose();return;}
  sdropBuild();
}
function sdropActivate(i){
  if(typeof i!=="number"||isNaN(i))i=SDROP.idx;
  var row=SDROP.rows[i];
  if(!row)return;
  var q=$("q");
  if(row.kind==="cmd"){sdropCmdActivate(row.cmd,row.slash);return;}
  if(WCMD)endWebCmd(true);
  if(row.kind==="dir"){var d=row.dir;sdropClose();enterDir(d.id);}
  else{var x=row.file;sdropClose();openLb(x.k,q);}
}
document.addEventListener("mousedown",function(e){
  var t=e.target;
  if(t&&t.closest&&t.closest("#qClear")){e.preventDefault();return;} /* 点清除不让输入失焦*/
  if(!SDROP.open){
    if(t&&t.id==="q"&&document.activeElement===t){
      setTimeout(function(){if(document.activeElement===$("q"))sdropSync();},0);
    }
    return;
  }
  if(t&&t.id==="q")return;
  if(t&&t.closest&&t.closest("#sdrop"))return;
  sdropClose();
});

/* ---------- 事件（委托，绑定量保持在  的上限内） ----------*/
var qT=null;
function clearSearch(keepFocus){
  clearTimeout(qT);qT=null;
  state.filters.q="";$("q").value="";state.page=1;sdropClose();
  syncSearchClear();
  if(TRASH_VIEW)loadTrash();else render();   /* 只清搜索词*/
  if(keepFocus){try{$("q").focus();}catch(e){}}
}
function applySearch(){
  clearTimeout(qT);qT=null;
  if(CMD||WCMD)return;
  state.filters.q=$("q").value.trim().toLowerCase();state.page=1;
  if(TRASH_VIEW)loadTrash();else render();       /* trash 搜索走服务端*/
  sdropSync();
}
document.addEventListener("input",function(e){
  var t=e.target;
  if(t&&t.id==="shareTitleIn"){shareTitleFit(t);return;}   /* 标题空位按内容变宽*/
  if(!t||t.id!=="q")return;
  clearTimeout(qT);qT=null;
  syncSearchClear();
  if(CMD){
    if(CMD.kind==="page"){
      var d=String(t.value||"").replace(/\D/g,"");
      if(d!==t.value)t.value=d;
    }
    sdropClose();
    return;
  }
  var raw=t.value;
  if(webCmdAllowed()&&webCmdEligible(raw)){
    if(!WCMD)beginWebCmd();
    syncSearchClear();
    sdropSync();                                  /* 命令前缀建议*/
    return;
  }
  if(WCMD){endWebCmd(false);sdropClose();}
  syncSearchClear();
  sdropClose();                                /* 防抖期间旧行不可点击或激活*/
  qT=setTimeout(applySearch,120);
});
$("viewToggle").addEventListener("click",function(){
  state.view=state.view==="grid"?"list":"grid";
  lsSet(LS.view,state.view);syncView();render();});
document.addEventListener("change",function(e){
  var t=e.target;
  if(!t||t.id!=="sort")return;
  state.sort.key=t.value;
  state.sort.dir=SORT_DEFAULT[t.value];lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();});
$("sortDir").addEventListener("click",function(){state.sort.dir=state.sort.dir==="asc"?"desc":"asc";
  lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();});
$("refresh").addEventListener("click",function(){rescan();});
/* 「刷新」= **重新扫描磁盘**（POST /refresh），而不是 location.reload()：
   旧实现只重载页面，而索引来自启动快照——新增文件永远刷不出来（用户实机报的缺陷）。
   服务端把新增文件登记进白名单并回报"此刻仍在磁盘上"的完整索引，这里原地并入并重渲染，
   连筛选/排序/勾选都不用丢。*/
var RESCAN_PENDING=null;
var SERVICE_WATCH_SIG=null;
var SERVICE_WATCH_WARNED=false;
function _rescanDrain(){
  if(!RESCAN_PENDING)return;
  var p=RESCAN_PENDING;RESCAN_PENDING=null;
  rescan(p.silent,p.forceFiles,p.keepPath,p.onlyIfChanged,p.keepPreview);
}
function rescan(silent,forceFiles,keepPath,onlyIfChanged,keepPreview){
  if(PV_VIEW&&!forceFiles&&!_pvCanLeave())return;
  var b=$("refresh");
  if(TRASH_VIEW&&!forceFiles){loadTrash();return;}
  if(HOSTING_VIEW){loadHosting();return;}
  if(SHARES_VIEW){loadShares();return;}
  if(b.disabled){RESCAN_PENDING={silent:silent,forceFiles:forceFiles,keepPath:keepPath,
    onlyIfChanged:onlyIfChanged,keepPreview:keepPreview};return;}
  b.disabled=true;
  var previewGen=_lbGen,uploadRev=UP.rev;
  /* 服务模式的写接口要 CSRF；旧版漏了这个 header，POST /refresh 收到 403 HTML，
     r.json() 抛错 → 页面报"无法连接预览服务"，只能重启服务（真机反馈）。
     5s 轮询只请求签名；手动/写后强制 full，兜住内容-only 修改。*/
  var rurl=BASE+"/refresh"+(onlyIfChanged?"":"?full=1");
  /* full 只强制重扫。其他客户端可能已扫过，仍须带本页的快照版本。*/
  if(SERVICE_REV!==null)rurl+=(onlyIfChanged?"?since=":"&since=")+encodeURIComponent(SERVICE_REV);
  fetch(rurl,{method:"POST",headers:{"X-CSRF-Token":CSRF,"X-State-Epoch":EPOCH}})
  .then(function(r){
    if(r.status===409)return r.json().then(function(j){
      throw new Error((j&&j.error)||"索引已过期，请刷新页面");});
    if(!r.ok)throw new Error("HTTP "+r.status);return r.json();}).then(function(j){
    b.disabled=false;
    SERVICE_WATCH_WARNED=false;
    /* 请求期间可能已打开、切换或开始编辑。编辑中不消费快照和 rev，
       退出后按原 since 补齐；旧快照也不能判定新打开的文件已被删除。*/
    if(LBED.on){_rescanDrain();return;}
    var pvk=PV_VIEW&&_lbX()?_lbX().k:null;
    if(PV_VIEW&&previewGen!==_lbGen){
      if(j&&j.files&&!j.files.some(function(x){return x.k===pvk;})){_rescanDrain();return;}
      keepPath=null;
      keepPreview=true;
    }
    if(!j||!j.success){
      if(!silent)toast((j&&j.error)||"重新扫描失败");
      _rescanDrain();return;
    }
    /* 上传期间晚到的旧快照不能撤销刚插入的条目。后续请求仍接受 USB 重启后的低 rev。*/
    if(uploadRev!==UP.rev&&j.rev<UP.rev){_rescanDrain();return;}
    if(j.changed===false){
      if(SERVICE_REV!==null&&j.rev<SERVICE_REV){_rescanDrain();return;}
      if(j.trash_count!==undefined){TRASH_COUNT=j.trash_count;TRASH_TOTAL=TRASH_COUNT;}
      _rescanDrain();return;
    }
    var nextRev=Array.isArray(j.files)&&typeof j.rev==="number"?j.rev:SERVICE_REV;
    var sig=JSON.stringify({f:j.files||[],d:j.dirs||[]});
    if(onlyIfChanged&&SERVICE_WATCH_SIG===sig){
      SERVICE_REV=nextRev;              /* 同一快照，无需重绘*/
      _rescanDrain();return;
    }
    var filesByKey={},out=[];
    (j.files||[]).forEach(function(x){filesByKey[x.k]=x;});
    F.forEach(function(x){
      if(filesByKey[x.k])out.push(filesByKey[x.k]);        /* 服务端条目为准（w/tx/s/mt 可能变）*/
      else if(x._lazy&&!j.dirs)out.push(x);      /* 懒加载条目不在本次索引里时保留旧值*/
    });
    (j.files||[]).forEach(function(x){if(fileIdx(x.k)<0)out.push(x);});
    F=out;
    SERVICE_REV=nextRev;SERVICE_WATCH_SIG=sig;
    if(j.dirs)DIRS=j.dirs;      /* 服务模式：连同新目录（含 id）一起更新*/
    if(j.trash_count!==undefined){TRASH_COUNT=j.trash_count;TRASH_TOTAL=TRASH_COUNT;}
    LOADED={};                  /* 子目录层同样会变，下次进入时重新拉*/
    state.qv++;                 /* **必须**：sorted() 按 qv 指纹缓存，不改它就复用旧快照
                                    （实测症状——服务端/客户端集合都已是 3 条，页面仍只显示 2 条）*/
    if(PV_VIEW){
      render();
      var targetKey=null;
      if(keepPath){
        for(var k=0;k<F.length;k++){if(F[k].p===keepPath){targetKey=F[k].k;break;}}
      }
      if(!targetKey)targetKey=pvk;
      var target=targetKey&&byKey(targetKey);
      if(!target){closeLb(true);toast("文件已不存在");}
      else{
        if(pvk&&pvk!==targetKey&&state.selected[pvk]){
          delete state.selected[pvk];state.selected[targetKey]=1;   /* 选中态跟随*/
        }
        lbSet=filtered();lbIdx=-1;
        for(var i=0;i<lbSet.length;i++){if(lbSet[i].k===targetKey){lbIdx=i;break;}}
        /* 新名不匹配筛选时只保留当前预览，不改变列表。*/
        if(lbIdx<0){lbSet=[target];lbIdx=0;}
        if(keepPreview)$("lbIdx").textContent=(lbIdx+1)+" / "+lbSet.length;
        else showLb();
      }
    }else{
      render();
      _reloadCurrentDir();
    }
    if(!silent)toast(j.added?("已重新扫描：新增 "+j.added+" 个文件"):"已重新扫描：没有新文件");
    _rescanDrain();
  }).catch(function(err){b.disabled=false;
    var msg=(err&&err.message)||"无法连接预览服务";
    if(!silent){
      SERVICE_WATCH_WARNED=false;
      toast("重新扫描失败："+msg);
    }else if(!SERVICE_WATCH_WARNED&&/(401|索引已过期)/.test(msg)){
      /* 静默轮询遇到会话过期/索引代数变化只提示一次，避免每 5s 刷屏。*/
      SERVICE_WATCH_WARNED=true;
      toast("页面已过期，请刷新："+msg);
    }
    _rescanDrain();});
}
function syncSidebarBtn(){
  var b=$("filterBtn");if(!b)return;
  var mob=window.matchMedia&&window.matchMedia("(max-width:820px)").matches;
  var off=document.documentElement.classList.contains("sd-off");
  /* PC 左分隔（侧栏在左）/ 手机底部分隔（`.sd.sheet` 从底部弹出）；不做 A/B 翻转*/
  var icon=mob?"panel-bottom":"panel";
  if(b.getAttribute("data-icon")!==icon){
    b.setAttribute("data-icon",icon);
    b.innerHTML=svgIcon(icon,16);
  }
  if(mob){
    b.title="筛选";b.setAttribute("aria-label","筛选");
    b.setAttribute("aria-pressed",$("sidebar").classList.contains("open")?"true":"false");
    return;
  }
  /* 宽屏按钮 = 侧栏收纳开关；aria-pressed 反映侧栏是否展开*/
  b.title=off?"显示侧栏":"隐藏侧栏";
  b.setAttribute("aria-label",b.title);
  b.setAttribute("aria-pressed",off?"false":"true");
}
$("filterBtn").addEventListener("click",function(){
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  if(window.matchMedia&&window.matchMedia("(max-width:820px)").matches){
    var sb=$("sidebar");
    var on=!sb.classList.contains("open");
    sb.classList.toggle("sheet",on);sb.classList.toggle("open",on);
    $("scrim").classList.toggle("show",on);
    syncSidebarBtn();
    return;
  }
  /* PC 收纳/展开侧栏（持久化；手机走 sheet，不写这个键）*/
  var off=!document.documentElement.classList.contains("sd-off");
  document.documentElement.classList.toggle("sd-off",off);
  try{localStorage.setItem("ds-preview-side",off?"0":"1");}catch(e){}
  syncSidebarBtn();
});
$("filterClose").addEventListener("click",function(){var sb=$("sidebar");
  sb.classList.remove("sheet","open");$("scrim").classList.remove("show");syncSidebarBtn();});
$("theme").addEventListener("click",function(){applyTheme(document.documentElement.dataset.theme!=="light",true);});
$("ttl").addEventListener("click",function(e){
  if(e&&e.stopPropagation)e.stopPropagation();   /* 别让 document 的“点外部关菜单”立刻收起*/
  acctAsk("close",$("ttl"));
});
var ACCT_OPEN=false,ACCT_CONFIRM=null;
function acctSet(open){
  var b=$("acctBtn"),m=$("acctMenu");
  if(!b||!m)return;
  ACCT_OPEN=!!open;
  m.hidden=!ACCT_OPEN;
  b.setAttribute("aria-expanded",ACCT_OPEN?"true":"false");
  if(!ACCT_OPEN)acctReset();                 /* 直接收起菜单也结束两步态*/
  if(ACCT_OPEN&&!ACCT_CONFIRM){
    var first=m.querySelector("button:not([hidden]):not(:disabled)");
    if(first)first.focus();
  }
}
/* 顶栏确认改菜单内两步——先隐藏动作项，显示 confirm/cancel*/
function acctReset(){
  if(!ACCT_CONFIRM)return;
  ACCT_CONFIRM=null;
  var a=$("acctAction"),c=$("acctConfirm"),x=$("acctCancel");
  if(a)a.hidden=false;
  if(c){c.hidden=true;c.classList.remove("danger");}
  if(x)x.hidden=true;
  syncAcctAction();                         /* 恢复当前视图的动作名（share/close/logout）*/
}
function acctAsk(action,trigger){
  var a=$("acctAction"),c=$("acctConfirm"),x=$("acctCancel");
  if(!a||!c||!x)return;
  ACCT_CONFIRM={action:action,trigger:trigger||$("acctBtn")};
  $("acctEject").hidden=true;
  c.textContent=action==="eject"?"confirm eject":action==="logout"?"confirm logout":
    (action==="share"?(RECV_VIEW?"confirm end receive":"confirm end share"):"confirm close");
  c.classList.add("danger");c.hidden=false;x.hidden=false;a.hidden=true;
  acctSet(true);
  /* 默认焦点 cancel：回车不误确认；不移焦输入框、移动端不弹键盘*/
  try{x.focus();}catch(e){}
}
function acctRun(){
  var act=ACCT_CONFIRM?ACCT_CONFIRM.action:null;
  acctReset();acctClose(true);
  if(act==="eject"){
    toast("正在弹出，请勿拔出");
    fetch("/usb/eject",{method:"POST",headers:{"X-USB-Eject":window.DS_EJECT}})
      .then(function(r){return r.json();}).then(function(j){
        if(j.denied){window.DS_EJECT="denied";syncAcctAction();}
        if(j.success)location.replace("/");
        else toast(j.error||"弹出失败，暂勿拔出");
      }).catch(function(){toast("未确认弹出，请刷新检查，暂勿拔出");});
    return;
  }
  if(act==="logout"){$("logoutForm").submit();return;}
  if(act==="share"){closeShare();return;}
  if(act==="close")closePreviewService();
}
function acctClose(refocus){
  acctReset();
  if(!ACCT_OPEN)return;
  acctSet(false);
  if(refocus!==false){var b=$("acctBtn");if(b&&b.focus)b.focus();}
}
function syncAcctAction(){
  var b=$("acctBtn"),a=$("acctAction");
  if(!b||!a)return;
  if(ACCT_CONFIRM)return;                    /* 两步确认期间不改动作项*/
  if(USB_VIEW){
    var ulabel=ADMIN_URL?"login":"";
    a.textContent=ulabel;a.hidden=!ADMIN_URL;a.classList.remove("danger");
    var eject=$("acctEject");
    eject.hidden=!window.DS_EJECT;
    var denied=window.DS_EJECT==="denied";
    eject.disabled=denied||window.DS_EJECT==="disabled";
    eject.title=denied?"UDisks 拒绝卸载，请检查服务账户权限":(eject.disabled?"主机缺少 udisksctl":"");
    b.disabled=!ADMIN_URL&&eject.hidden;
    b.setAttribute("aria-disabled",b.disabled?"true":"false");
    b.title=eject.hidden&&ADMIN_URL?"登录管理后台":"网络 U 盘";
    return;
  }
  var label=HOST_VIEW?"":(SHARE_VIEW?(RECV_VIEW?"end receive":"end share")
    :(SERVICE?"logout":"close preview"));
  a.textContent=label;
  a.hidden=!!HOST_VIEW;
  a.classList.toggle("danger",!!SHARE_VIEW);
  b.disabled=!!HOST_VIEW;
  b.setAttribute("aria-disabled",HOST_VIEW?"true":"false");
  b.title=HOST_VIEW?"":("账户 · "+label);
  if(HOST_VIEW)acctClose(false);
}
$("acctBtn").addEventListener("click",function(e){
  e.preventDefault();e.stopPropagation();
  if(!$("acctBtn").disabled)acctSet(!ACCT_OPEN);
});
$("acctAction").addEventListener("click",function(e){
  e.preventDefault();e.stopPropagation();
  if(USB_VIEW){acctClose(true);if(ADMIN_URL)location.href=ADMIN_URL;return;}
  if(SHARE_VIEW){acctAsk("share",$("acctBtn"));return;}
  if(PV_VIEW&&!_pvCanLeave()){acctClose(true);return;}
  acctAsk(SERVICE?"logout":"close",$("acctBtn"));
});
/* 手机端全屏无缩放——绿点仍显示，但语义上不可用：
   aria-hidden + 不可聚焦 + disabled，读屏/Tab/点击都不会把它当可用控件。*/
var MQ_ZOOM=window.matchMedia?window.matchMedia("(max-width:820px)"):null;
function syncZoomAvail(){
  /* 窗口缩放已移除；保留函数给旧媒体查询回调调用。*/
}
function _onMqZoom(){syncZoomAvail();syncSidebarBtn();}
if(MQ_ZOOM){
  if(MQ_ZOOM.addEventListener)MQ_ZOOM.addEventListener("change",_onMqZoom);
  else if(MQ_ZOOM.addListener)MQ_ZOOM.addListener(_onMqZoom);
}

$("clearFilters").addEventListener("click",function(e){
  e.stopPropagation();   /* 别让侧栏委托把 trash 视图重置成文件视图*/
  clearSearch(false);    /* 只清搜索词*/
});
$("q").addEventListener("focus",function(){
  if(PV_VIEW){
    if(CMD&&CMD.fromPreview)return;             /* 预览改名不退出预览*/
    if(!_pvKeepOnListChange()){this.blur();return;}
  }
  sdropSync();
});
$("q").addEventListener("blur",function(){
  if(CONFIRM)return;                         /* 确认模式收起输入不结束命令态*/
  if(CMD)endCmd();                          /* 离开输入即放弃未提交的命令*/
  if(WCMD&&!WCMD.busy){                     /* 离开命令输入恢复原搜索*/
    if(SDROP.open){                         /* 点下拉行会先 blur；延后一拍让 click 取消*/
      if(SDROP.blurT)clearTimeout(SDROP.blurT);
      SDROP.blurT=setTimeout(function(){
        SDROP.blurT=null;
        if(WCMD&&!WCMD.busy)endWebCmd(true);
        sdropClose();
      },0);
    }else endWebCmd(true);
  }
});
$("sidebar").addEventListener("click",function(e){
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  var pbtn=e.target.closest?e.target.closest("[data-plugin]"):null;
  if(pbtn){
    var pid=pbtn.getAttribute("data-plugin");
    if(PLUGIN_VIEW===pid)closePlugin();else openPlugin(pid);
    return;
  }
  /* 点击任意非插件侧栏项 = 退出插件；后续分支照常导航/渲染。*/
  if(PLUGIN_VIEW)_leavePluginDom();
  var sysTree=e.target.closest?e.target.closest("[data-sys-tree]"):null;
  if(sysTree){
    var sk=sysTree.getAttribute("data-sys-tree");
    SYS_OPEN[sk]=SYS_OPEN[sk]?0:1;render();return;
  }
  var sharesBtn=e.target.closest?e.target.closest("[data-shares]"):null;
  if(sharesBtn){
    /* 沿用 单击语义——当前 shares 行再点收起；其余一次进入并展开。*/
    if(SHARES_VIEW&&SYS_OPEN.shares){SYS_OPEN.shares=0;render();}
    else{SYS_OPEN.shares=1;enterShares();}
    return;
  }
  var editedBtn=e.target.closest?e.target.closest("[data-edited]"):null;
  if(editedBtn){enterEdited();return;}
  var trashBtn=e.target.closest?e.target.closest("[data-trash]"):null;
  if(trashBtn){enterTrash();return;}
  var hostBtn=e.target.closest?e.target.closest("[data-hosting]"):null;
  if(hostBtn){enterHosting();return;}
  if(TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW){
    TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();}
  var rootTree=e.target.closest?e.target.closest("[data-root-tree]"):null;
  if(rootTree){
    var rp=rootTree.getAttribute("data-root-tree");
    EXPANDED[rp]=isExpanded({path:rp})?0:1;render();return;
  }
  var tree=e.target.closest?e.target.closest("[data-tree]"):null;
  if(tree){toggleDir(dirById(tree.getAttribute("data-tree")),false);return;}
  var b=e.target.closest?e.target.closest("[data-f]"):null;if(!b)return;
  var nav=b.getAttribute("data-nav");          /* 非当前一次进入；当前行再点收起*/
  if(nav){var rec=dirById(nav);
    if(!rec)return;
    if(isExpanded(rec)&&state.filters.dir===rec.path){EXPANDED[rec.path]=0;render();}
    else{EXPANDED[rec.path]=1;enterDir(rec.id);}
    return;}
  var f=b.getAttribute("data-f"),v=b.getAttribute("data-v");
  if(f==="type"||f==="set"){
    state.filters.type=(f==="type"?v:"");
    state.filters.set=(f==="set"?v:"");
  }else state.filters[f]=v;
  state.page=1;render();});
$("crumb").addEventListener("click",function(e){
  var crumbView=e.target.closest?e.target.closest("[data-crumb-view]"):null;
  if(crumbView&&crumbView.getAttribute("data-crumb-view")==="shares"){enterShares();return;}
  if(TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW){
    TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();}
  var up=e.target.closest?e.target.closest("#crumbUp"):null;
  if(up){goUp();return;}
  var b=e.target.closest?e.target.closest("[data-crumb]"):null;
  if(!b)return;
  var target=b.getAttribute("data-crumb");
  if(target!==state.filters.dir)clearSelection();  /* 切目录清空，点当前 crumb 不清*/
  state.filters.dir=target;expandAncestors(state.filters.dir);
  state.page=1;render();});
$("chips").addEventListener("click",function(e){
  var b=e.target.closest?e.target.closest("[data-chip]"):null;if(!b)return;
  var f=b.getAttribute("data-chip");
  sdropClose();
  if(f==="q"){state.filters.q="";$("q").value="";syncSearchClear();}
  else state.filters[f]="";
  state.page=1;
  if(TRASH_VIEW)loadTrash();else render();     /**/
});
$("content").addEventListener("click",function(e){
  var cn=e.target.closest?e.target.closest("[data-key]"):null;
  if(cn)setCursor(cn.getAttribute("data-key"));
},true);
$("content").addEventListener("click",function(e){
  var t=e.target;
  var hcap=t.closest?t.closest("[data-host-cap]"):null;
  if(hcap){cycleHostCap();return;}
  if(t.tagName==="INPUT")return;
  /* links 行点击重开结果态；勾选框/EDIT 按钮与链接不参与。*/
  var shr=t.closest?t.closest("tr[data-share-id]"):null;
  if(shr&&!(t.closest&&t.closest("input,button,a,select,label"))){
    var sid=shr.getAttribute("data-share-id"),sit=null;
    SHARE_ITEMS.forEach(function(x){if(String(x.id)===sid)sit=x;});
    if(sit){openShareResult(sit,shr);return;}
  }
  var chip=t.closest?t.closest("#efClear"):null;
  if(chip){clearAllFilters();return;}
  var th=t.closest?t.closest("th.sortable"):null;
  if(th){var k=th.getAttribute("data-k");
    if(state.sort.key===k)state.sort.dir=state.sort.dir==="asc"?"desc":"asc";
    else{state.sort.key=k;state.sort.dir=SORT_DEFAULT[k];}
    lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();return;}
  var he=t.closest?t.closest("[data-hist-key]"):null;
  if(he){openShareHistory(he.getAttribute("data-hist-share"),he.getAttribute("data-hist-ord"),he.getAttribute("data-hist-name"));return;}
  var en=t.closest?t.closest("[data-enter]"):null;
  if(en){e.preventDefault();enterDir(en.getAttribute("data-enter"));return;}   /* 进入目录*/
  var o=t.closest?t.closest("[data-open]"):null;
  if(o){e.preventDefault();openLb(o.getAttribute("data-open"),o);return;}
  /* 手机：点行的空白区 → 详情抽屉。名称链接/复选框/操作按钮都在上方分流或在此排除，
     保证"看详情"不抢"预览/进入/勾选"的语义。*/
  if(window.matchMedia&&window.matchMedia("(max-width:820px)").matches){
    if(!(t.closest&&t.closest("a,input,button,select,label"))){
      var mtr=t.closest?t.closest("tr"):null;if(mtr)xsheetOpen(mtr);
    }
  }
});
$("pickAll").addEventListener("change",function(){
  if(HOSTING_VIEW){
    if(this.checked)HOSTING_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(EDITED_VIEW){
    if(this.checked)EDITED_ITEMS.forEach(function(it){state.selected[editedKey(it)]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(SHARES_VIEW){
    if(this.checked)SHARE_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(TRASH_VIEW){
    if(this.checked)TRASH_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  selectAllFiltered(this.checked);});
$("content").addEventListener("change",function(e){
  var t=e.target;
  if(t&&t.getAttribute&&t.getAttribute("data-pick")){
    var k=t.getAttribute("data-pick");
    if(t.checked)state.selected[k]=1;else delete state.selected[k];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-dir-pick")){
    var id=t.getAttribute("data-dir-pick");
    if(t.checked)state.selectedDirs[id]=1;else delete state.selectedDirs[id];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-hosting-pick")){
    var hid=t.getAttribute("data-hosting-pick");
    if(t.checked)state.selected[hid]=1;else delete state.selected[hid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-trash-pick")){
    var tid=t.getAttribute("data-trash-pick");
    if(t.checked)state.selected[tid]=1;else delete state.selected[tid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-share-pick")){
    var sid=t.getAttribute("data-share-pick");
    if(t.checked)state.selected[sid]=1;else delete state.selected[sid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-edited-pick")){
    var ek=t.getAttribute("data-edited-pick");
    if(t.checked)state.selected[ek]=1;else delete state.selected[ek];
    renderActionBar();syncPickState();syncPickAll();}
});
function cyclePageSize(){
  var i=PAGE_SIZES.indexOf(state.pageSize);
  state.pageSize=PAGE_SIZES[(i+1)%PAGE_SIZES.length];
  state.page=1;lsSet(LS.size,String(state.pageSize));
  if(TRASH_VIEW)loadTrash();else render();     /**/
}
$("pager").addEventListener("click",function(e){
  var capTok=e.target.closest?e.target.closest("#hostCapTok"):null;
  if(capTok){cycleHostCap();return;}
  var szb=e.target.closest?e.target.closest("[data-size]"):null;
  if(szb){cyclePageSize();return;}
  var jb=e.target.closest?e.target.closest("[data-jump]"):null;
  if(jb){startPageCmd(parseInt(jb.getAttribute("data-jump"),10)||1);return;}
  var b=e.target.closest?e.target.closest("[data-go]"):null;if(!b||b.disabled)return;
  state.page=parseInt(b.getAttribute("data-go"),10);
  if(TRASH_VIEW)loadTrash();else render();     /**/
});
$("actionbar").addEventListener("click",function(e){
  var b=e.target.closest?e.target.closest("button"):null;if(!b)return;
  if(b.id==="pathsBtn")copyPaths();
  else if(b.id==="zipDl")zipDownload();
  else if(b.id==="hostingBtn")hostingFromSelection();
  else if(b.id==="hostCopyBtn")copyHostingUrls();
  else if(b.id==="hostRotateBtn")rotateHosting();
  else if(b.id==="hostResetBtn")resetHosting();
  else if(b.id==="hostUnpublishBtn")unpublishHosting();
  else if(b.id==="uploadBtn"){if(!UP.busy)$("upFile").click();}
  else if(b.id==="recvUpload"){if(!UP.busy&&RECV_BYTES<RECV_CAP)$("recvFile").click();}
  else if(b.id==="upCancel")upCancel();
  else if(b.id==="newFolderBtn")startCmd("mkdir");
  else if(b.id==="newFileBtn")startCmd("newfile");
  else if(b.id==="copyBtn")clipSelection("copy");
  else if(b.id==="cutBtn")clipSelection("cut");
  else if(b.id==="pasteBtn")pasteClip();
  else if(b.id==="renameBtn")startCmd("rename");
  else if(b.id==="trashBtn")openDelete();
  else if(b.id==="shareBtn")openShare();
  else if(b.id==="shareCopyBtn")copySelectedShares();
  else if(b.id==="shareCurlBtn")copySharePageCurl();
  else if(b.id==="serveUpBtn")$("serveUpFiles").click();
  else if(b.id==="shareRegenBtn")openShareRegenerate();
  else if(b.id==="shareRevokeBtn")openShareRevoke();
  else if(b.id==="shareCleanBtn")openShareClean();
  else if(b.id==="editDeleteBtn")openEditDelete();
  else if(b.id==="restoreBtn")restoreSelection();
  else if(b.id==="emptyBtn")openEmpty();
  else if(b.id==="clearSel"){clearSelection();render();}});
$("actionbar").addEventListener("change",function(e){
  if(e.target&&e.target.id==="upFile"){upStart(e.target.files);e.target.value="";}});
document.addEventListener("click",function(e){
  var t=e.target;
  var srow=t&&t.closest?t.closest("[data-sdrop]"):null;
  if(srow){
    if(SDROP.blurT){clearTimeout(SDROP.blurT);SDROP.blurT=null;}
    sdropActivate(parseInt(srow.getAttribute("data-sdrop"),10));
    return;
  }
  if(SDROP.open&&!(t&&t.id==="q"))sdropClose();
  if(ACCT_OPEN&&(!t||!t.closest||!t.closest("#acctBtn,#acctMenu")))acctClose(false);
  var qclr=t&&t.closest?t.closest("#qClear"):null;
  if(qclr){clearSearch(true);return;}          /* 复用既有 click 委托*/
  /* 命令栏确认与顶栏菜单两步都走这一条委托（不新增事件绑定）*/
  if(t&&t.id==="confirmOk"){confirmAccept(true);return;}
  if(t&&t.id==="confirmCancel"){cancelConfirm();return;}
  if(t&&t.id==="acctEject"&&USB_VIEW&&!t.disabled){if(PV_VIEW&&!_pvCanLeave())return;acctAsk("eject",t);return;}
  if(t&&t.id==="acctConfirm"){acctRun();return;}
  if(t&&t.id==="acctCancel"){
    acctReset();
    var aa=USB_VIEW&&!$("acctEject").hidden?$("acctEject"):$("acctAction");if(aa&&aa.focus)aa.focus();
    return;
  }
  var htb=t&&t.closest?t.closest("#hostingTrafficTok"):null;
  if(htb){cycleHostingTraffic();return;}
  var sb=t&&t.closest?t.closest("#shareTtlTok,#shareEditTok,#shareSizeTok,#shareSpeedTok"):null;
  if(sb){
    if(sb.id==="shareTtlTok")cycleShareTtl();
    else if(sb.id==="shareEditTok")cycleShareEditLimit();
    else if(sb.id==="shareSizeTok")cycleShareSize();
    else if(sb.id==="shareSpeedTok")cycleShareSpeed();
    return;
  }
  if(t.id==="retTok"){cycleRetention();return;}
  if(t.id==="retReset"){applyReset();return;}
  if(t.id==="pluginImportOk"){pluginImportClick();return;}
  if(t.id==="pluginImportLater"){pluginImportLater();return;}
  if(t.id==="shareCreate"){createShare();return;}
  if(t.id==="hostingCreate"){submitHostingPublish();return;}
  if(t.id==="shareCopy"){copyShare();return;}
  if(t.id==="shareCopyCurl"){copyShareCurl();return;}
  var hb=t.closest?t.closest("[data-hist-act]"):null;
  if(hb){histAction(hb.getAttribute("data-hist-act"),hb.getAttribute("data-hist-id"));return;}
  var sa=t.closest?t.closest("[data-share-add]"):null;
  if(sa){shareEditAdmin(sa.getAttribute("data-share-add"),"add");return;}
  var se=t.closest?t.closest("[data-share-edit]"):null;
  if(se){shareEditAdmin(se.getAttribute("data-share-edit"),se.getAttribute("data-share-act"));return;}
  if(t.id==="shareHistoryClear"){clearShareHistory();return;}
  if(t.id==="lbCap"){                        /* 点预览头文件名 → 顶部命令行改名*/
    var nx=_lbX();
    if(_lbRenameOK(nx)){
      if(e.preventDefault)e.preventDefault();  /* 阻止点击后浏览器把焦点移回 body*/
      startCmd("rename",{file:nx.k});
    }
    return;
  }
  /* 沿用这一条 document click 委托，零新增事件绑定*/
  if(t.id==="lbFull"){_pvFullToggle();return;}
  if(t.id==="lbReflow"){_lbToggleReflow();return;}
  if(t.id==="lbLines"){_lbToggleLines();return;}
  if(t.id==="lbHosting"){hostingFromPreview();return;}
  if(t.id==="lbShare"){openSharePreview();return;}
  if(t.id==="lbNet"){_lbToggleNet();return;}
  if(t.classList&&t.classList.contains("md-task")){
    if(t.disabled||LBED.saving)return;
    _mdTaskToggle(t);return;}
});
$("scrim").addEventListener("click",function(){$("sidebar").classList.remove("sheet","open");closeModal("xsheet");$("scrim").classList.remove("show");syncSidebarBtn();});
document.querySelectorAll("[data-close]").forEach(function(b){
  b.addEventListener("click",function(){closeModal(b.getAttribute("data-close"));
    /* 详情抽屉里的操作——「预览」与点名称同语义（走灯箱，不离开画廊）、
       「进入」按当前行找目录入口。复用这一个委托，故零新增事件绑定。*/
    if(!_xsheetRow)return;
    if(b.id==="xopen"){var k=_xsheetRow.getAttribute("data-key");
      if(k)openLb(k,_xsheetRow.querySelector("td.name a"));}
    else if(b.id==="xenter"){var en=_xsheetRow.querySelector("[data-enter]");if(en)en.click();}});});
$("hiddenToggle").addEventListener("click",function(){
  if(!SERVICE)return;
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  post("/hidden",{show:!SHOW_HIDDEN}).then(function(j){
    if(j&&j.success){location.reload();return;}
    toast((j&&j.error)||"切换失败");}).catch(function(){toast("切换失败：无法连接服务");});
});
/* 从原 #closeOk 提炼——供顶栏菜单两步与 TTL 共用*/
function closePreviewService(){
  post("/close",{}).then(function(j){
    toast(j&&j.success?"预览服务已关闭，链接失效":"关闭失败，请重试");
  }).catch(function(){toast("已关闭或无法连接（服务已停止）");});
}
$("lbClose").addEventListener("click",requestCloseLb);
/* F5/关标签前提示，避免编辑未保存的 textarea 缓冲被静默丢弃。*/
window.addEventListener("beforeunload",function(e){
  if(LBED&&LBED.dirty){e.preventDefault();e.returnValue="";}
});
$("utilClose").addEventListener("click",function(){closeModal("shareOv");closeModal("hostingOv");closeModal("shareHistoryOv");});
Array.prototype.forEach.call(document.querySelectorAll(".util-tabs .ut"),function(b){
  b.addEventListener("click",function(){
    var which=b.getAttribute("data-util");
    if(which==="history"){
      if($("shareHistoryOv").classList.contains("open"))return;
      if(typeof HIST_CTX!=="undefined"&&HIST_CTX)openShareHistory(HIST_CTX.share,HIST_CTX.ord,HIST_CTX.name);
      return;
    }
    if(which==="hosting"){if($("hostingOv").classList.contains("open"))return;closeModal("shareOv");$("hostingBtn").click();}
    else{if($("shareOv").classList.contains("open"))return;closeModal("hostingOv");$("shareBtn").click();}
  });
});
$("pvDiscard").addEventListener("click",_lbDiscard);
$("pvSave").addEventListener("click",function(){_lbSave(true,true);});
$("lbEdit").addEventListener("click",function(e){
  e.stopPropagation();
  if(LBED.on)_lbSave(true);else _lbEnterEdit();
});
$("conflictOv").addEventListener("click",function(e){
  var t=e.target;
  if(!t||!t.closest)return;
  var c=t.closest("[data-conflict]");
  if(c){_chooseConflict(c.getAttribute("data-conflict"));return;}
  if(t.closest("[data-close]"))_cancelConflict();
});
$("lbCopy").addEventListener("click",function(e){e.stopPropagation();copyLbText();});
$("lbPrev").addEventListener("click",function(e){e.stopPropagation();if(LBED.on)return;stepLb(-1);});
$("lbNext").addEventListener("click",function(e){e.stopPropagation();if(LBED.on)return;stepLb(1);});
/* 卡片式外壳：滚动容器是卡片内的 #content。固定框架（顶栏、左侧筛选栏、
   卡片头、分页条）上的滚轮统一转发给它——这些区域与 #content 不是父子链，浏览器不会
   自动滚。浮层（抽屉/灯箱/弹层）与"自身可滚的筛选栏"保持原生；文档仍可滚（≤1100px 的
   窄屏形态）时一律放行。*/
var _contentBox=$("content"),_sidebarBox=$("sidebar");
document.addEventListener("wheel",function(e){
  if(!_contentBox||document.scrollingElement.scrollHeight>window.innerHeight+1)return;
  var t=e.target;if(!t)return;
  if(t.closest&&t.closest("#pv,.modal,.xsheet"))return;   /* 预览在 #pv 内，自身可滚*/
  if(_contentBox.contains(t))return;
  if(_sidebarBox&&_sidebarBox.contains(t)&&_sidebarBox.scrollHeight>_sidebarBox.clientHeight+1)return;
  if(/^(SELECT|TEXTAREA)$/.test(t.tagName||""))return;
  e.preventDefault();_contentBox.scrollTop+=e.deltaY;},{passive:false});
document.addEventListener("keydown",function(e){
  if(e.isComposing)return;                    /* 输入法组合期间不抢 Enter/Esc*/
  /* 命令栏确认模式优先处理——y 确认、n/Esc 取消、空 Enter 取消、
     Enter 仅在焦点 #confirmOk 时确认、Delete 忽略。*/
  if(CONFIRM){
    var ck=String(e.key||"");
    if(ck==="y"||ck==="Y"){e.preventDefault();confirmAccept(false);return;}
    if(ck==="n"||ck==="N"||ck==="Escape"){e.preventDefault();cancelConfirm();return;}
    /* 确认条内左右键按空间位置移焦，Enter 激活当前焦点*/
    if(ck==="ArrowLeft"){e.preventDefault();$("confirmCancel").focus();return;}
    if(ck==="ArrowRight"){e.preventDefault();$("confirmOk").focus();return;}
    if(ck==="Enter"){
      e.preventDefault();
      if(document.activeElement===$("confirmOk"))confirmAccept(false);
      else cancelConfirm();
      return;
    }
    if(ck==="Delete"){e.preventDefault();return;}
  }
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"&&LBED.on){
    e.preventDefault();_lbSave(false);return;      /* 保存并留在编辑*/
  }
  /* 标题空位里回车直接创建（与顶部命令行“回车执行”一致）*/
  if(e.key==="Enter"&&e.target&&e.target.id==="shareTitleIn"){
    e.preventDefault();
    var sc=$("shareCreate");
    if(sc&&!sc.hidden&&!sc.disabled)createShare();
    return;
  }
  /* 先应用待处理的普通搜索，再沿用下拉的选中、激活和关闭逻辑。*/
  if(qT!==null&&e.target&&e.target.id==="q"&&!WCMD&&
     (e.key==="Enter"||e.key==="ArrowDown"||e.key==="ArrowUp"||e.key==="Escape")&&
     sdropAllowed())applySearch();
  /* 搜索/命令下拉键盘操作；仅当输入框聚焦时导航，Esc 可随时关闭下拉。*/
  if(SDROP.open&&!CMD){
    if(e.key==="Escape"){e.preventDefault();sdropClose();return;}
    if(e.target&&e.target.id==="q"){
      if(e.key==="ArrowDown"){e.preventDefault();sdropMove(1);return;}
      if(e.key==="ArrowUp"){e.preventDefault();sdropMove(-1);return;}
      if(e.key==="Tab"){
        var srowT=SDROP.rows[SDROP.idx];
        if(srowT&&srowT.kind==="cmd"){e.preventDefault();sdropCmdFill(srowT.cmd,srowT.slash);}
        else sdropClose();
        return;
      }
      if(e.key==="Enter"){
        if(SDROP.nodes.length){e.preventDefault();sdropActivate(SDROP.idx);}
        return;
      }
    }
  }
  if(e.key==="Escape"){
    if(ACCT_OPEN){e.preventDefault();acctClose(true);return;}
    if(WCMD){e.preventDefault();endWebCmd(true);render();return;}   /* Esc 恢复搜索*/
    if(CMD&&CMD.fromPreview){e.preventDefault();endCmd();return;}  /* 只取消命令*/
    endCmd();
    if($("conflictOv").classList.contains("open")){_cancelConflict();return;}
    if($("xsheet").classList.contains("open")){closeModal("xsheet");return;}
    /* 浮层（.modal.open / .xsheet.open）按最上层只关一层；conflict、xsheet 已按
       既有优先级先处理，工具 pane 弹层（link/hosting/history）之后才继续退灯箱。*/
    var ov=_topOpenModal();
    if(ov){closeModal(ov);return;}
    lbEsc();return;
  }
  if(WCMD&&e.target&&e.target.id==="q"){
    if(e.key==="Enter"){e.preventDefault();submitWebCmd();return;}
    if(e.key==="Escape"){e.preventDefault();endWebCmd(true);render();return;}
  }
  if(CMD&&e.target&&e.target.id==="q"){
    if(e.key==="Enter"){e.preventDefault();cmdSubmit();return;}
    if(e.key==="Escape"){e.preventDefault();endCmd();return;}
  }
  var tag=(e.target&&e.target.tagName||"").toLowerCase();
  var typing=tag==="input"||tag==="textarea"||tag==="select";
  if(!typing&&!document.querySelector(".modal.open")){
    if(e.key==="/"&&!e.ctrlKey&&!e.metaKey&&!e.altKey
       &&!document.querySelector(".xsheet.open")&&!LBED.on){
      var qs=$("q");
      if(qs&&qs.offsetParent!==null){e.preventDefault();qs.focus();return;}
    }
    var mod=e.ctrlKey||e.metaKey;
    if(mod&&e.key.toLowerCase()==="c"){e.preventDefault();clipSelection("copy");return;}
    if(mod&&e.key.toLowerCase()==="x"){e.preventDefault();clipSelection("cut");return;}
    if(mod&&e.key.toLowerCase()==="v"){
      if(e.shiftKey)return;   /* Ctrl+Shift+V 跳过内部 CLIP，强制系统剪贴板*/
      if(CLIP){e.preventDefault();pasteClip();return;}   /* 内部剪贴板仍优先*/
      return;                  /* CLIP 为空时放行原生 paste（系统文件/图片）*/
    }
    if(mod&&e.shiftKey&&e.key.toLowerCase()==="n"){e.preventDefault();startCmd("mkdir");return;}
    if(e.key==="F2"){e.preventDefault();startCmd("rename");return;}
    if(e.key==="Delete"){e.preventDefault();openDelete();return;}
  }
  if(CMD&&CMD.fromPreview)return;            /* 命令输入时左右键不翻预览*/
  if(!PV_VIEW)return;
  if(e.key==="ArrowLeft")stepLb(-1);
  if(e.key==="ArrowRight")stepLb(1);});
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
function initSidebarWidth(){
  var rz=$("sdResizer"),side=$("sidebar");
  if(!rz||!side)return;
  var MIN=210,MAX=460,KEY="peek-side-w";
  function pc(){return !!(window.matchMedia&&window.matchMedia("(min-width:821px)").matches);}
  function maxW(){return Math.max(MIN,Math.min(MAX,window.innerWidth-360));}
  function apply(w){
    w=Math.max(MIN,Math.min(maxW(),Math.round(w||MIN)));
    document.documentElement.style.setProperty("--sidebar-w",w+"px");
    return w;
  }
  var stored=parseInt(lsGet(KEY)||"",10),lastW=MIN;
  if(pc()&&stored>=MIN)lastW=apply(stored);
  var dragging=false,startX=0,startW=0;
  function move(e){
    if(!dragging)return;
    lastW=apply(startW+(e.clientX-startX));
  }
  function end(){
    if(!dragging)return;
    dragging=false;
    document.documentElement.classList.remove("sd-resizing");
    document.removeEventListener("pointermove",move);
    document.removeEventListener("pointerup",end);
    document.removeEventListener("pointercancel",end);
    lsSet(KEY,String(lastW));
  }
  rz.addEventListener("pointerdown",function(e){
    if(!pc()||(e.pointerType==="mouse"&&e.button!==0))return;
    e.preventDefault();
    dragging=true;startX=e.clientX;startW=side.getBoundingClientRect().width;
    document.documentElement.classList.add("sd-resizing");
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",end);
    document.addEventListener("pointercancel",end);
  });
  rz.addEventListener("dblclick",function(){
    if(!pc())return;
    lastW=apply(MIN);lsSet(KEY,String(lastW));
  });
  window.addEventListener("resize",function(){
    if(!pc()||dragging)return;
    var w=parseInt(lsGet(KEY)||"",10);
    lastW=apply(w>=MIN?w:MIN);
  });
}


function initPreviewWidth(){
  var rz=$("pvResizer");if(!rz)return;
  var MIN=360,MAX=960,KEY="peek-pv-w2";
  function pc(){return !!(window.matchMedia&&window.matchMedia("(min-width:1001px)").matches);}
  function pane(){var u=$("utilPane");return (u&&!u.hidden)?u:$("pvPane");}
  function defaultW(){return Math.max(420,Math.min(920,Math.round(window.innerWidth*0.48)));}
  function maxW(){
    var side=$("sidebar");
    var sw=document.documentElement.classList.contains("sd-off")?0:(side?side.getBoundingClientRect().width:210);
    return Math.max(MIN,Math.min(MAX,window.innerWidth-sw-420));
  }
  function apply(w){
    w=Math.max(MIN,Math.min(maxW(),Math.round(w)));
    document.documentElement.style.setProperty("--pv-w",w+"px");
    rz.setAttribute("aria-valuenow",String(w));
    return w;
  }
  var stored=parseInt(lsGet(KEY)||"",10),lastW=0;
  var dragging=false,startX=0,startW=0;
  if(pc())lastW=apply(stored>=MIN?stored:defaultW());
  function move(e){if(!dragging)return;lastW=apply(startW-(e.clientX-startX));}
  function end(){
    if(!dragging)return;
    dragging=false;
    document.documentElement.classList.remove("pv-resizing");
    document.removeEventListener("pointermove",move);
    document.removeEventListener("pointerup",end);
    document.removeEventListener("pointercancel",end);
    lsSet(KEY,String(lastW));
  }
  rz.addEventListener("pointerdown",function(e){
    if(!pc()||(e.pointerType==="mouse"&&e.button!==0))return;
    e.preventDefault();
    var p=pane();if(!p)return;
    dragging=true;startX=e.clientX;startW=p.getBoundingClientRect().width;
    document.documentElement.classList.add("pv-resizing");
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",end);
    document.addEventListener("pointercancel",end);
  });
  rz.addEventListener("dblclick",function(){
    if(!pc())return;
    try{localStorage.removeItem(KEY);}catch(e){}
    lastW=apply(defaultW());
  });
  rz.addEventListener("keydown",function(e){
    if(!pc())return;
    if(e.key==="ArrowLeft"||e.key==="ArrowRight"){
      e.preventDefault();
      lastW=apply(lastW+(e.key==="ArrowLeft"?16:-16));
      lsSet(KEY,String(lastW));
    }else if(e.key==="Home"){
      e.preventDefault();
      try{localStorage.removeItem(KEY);}catch(err){}
      lastW=apply(defaultW());
    }
  });
  window.addEventListener("resize",function(){
    if(!pc()||dragging)return;
    var w=parseInt(lsGet(KEY)||"",10);
    lastW=apply(w>=MIN?w:defaultW());
  });
}

function initRecv(){
  if(!RECV_VIEW)return;
  var fi=$("recvFile");
  fi.onchange=function(){upStart(fi.files,{recv:true});fi.value="";};
  recvSync();
}
function initUsb(){
  if(!USB_VIEW)return;
  ["ttl","sysSep","sysHead","fSys","pluginsSep","pluginsHead","fPlugins","fSets",
   "pathsBtn","hostingBtn","shareBtn","lbHosting","lbShare"].forEach(function(id){
    var e=$(id);if(e)e.hidden=true;});
  var del=$("trashBtn");
  if(del){del.textContent="delete";del.title="永久删除";}
  var fs=$("fSets");if(fs)fs.hidden=true;
}
function init(){
  var sv=lsGet(LS.view);state.view=(sv==="grid")?"grid":"list";
  var ss=lsGet(LS.sort);
  if(ss&&ss.indexOf(":")>0){var p=ss.split(":");state.sort.key=p[0];state.sort.dir=p[1]==="asc"?"asc":"desc";}
  else{state.sort.key="name";state.sort.dir="asc";}
  var sz=parseInt(lsGet(LS.size)||"",10);
  state.pageSize=PAGE_SIZES.indexOf(sz)>=0?sz:100;   /* 旧 50/200 迁移到 100*/
  var st=lsGet(LS.theme)||lsGet("ds-preview-theme");
  if(st!=="light"&&st!=="dark")st=document.documentElement.dataset.theme||"light";
  applyTheme(st==="light",false);
  applyShareMode();
  initUsb();
  syncAcctAction();
  paintIcons();
  initRecv();
  var _hb=$("hiddenToggle");
  if(_hb){
    if(!SERVICE){_hb.hidden=true;}
    else{
      _hb.innerHTML=svgIcon(SHOW_HIDDEN?"eye":"eye-off",16);
      _hb.setAttribute("aria-pressed",SHOW_HIDDEN?"true":"false");
      _hb.title=SHOW_HIDDEN?"隐藏隐藏文件":"显示隐藏文件";
    }
  }
  $("sort").value=state.sort.key;
  $("sortDir").innerHTML=svgIcon(state.sort.dir==="asc"?"arrow-up":"arrow-down",14);
  syncView();syncZoomAvail();initSidebarWidth();initPreviewWidth();render();syncSidebarBtn();
  /* 浏览器刷新后回到离开前的插件；插件已不可用时清掉记录。*/
  var _pvSaved=_pluginViewSaved();
  if(_pvSaved){
    if(pluginById(_pvSaved))openPlugin(_pvSaved);
    else _pluginViewRemember("");
  }
  if(!RECV_VIEW){
    loadFilterSets();                          /* 自定义筛选集（服务端持久化）*/
  }
  watchButtonSeps(document.querySelector("#actionbar > .sp:not(.pvacts)"));
  /* 所有 .smft footer（分享/历史/hosting）+ 预览头文本开关；未来同款 footer 自动覆盖*/
  Array.prototype.forEach.call(document.querySelectorAll(".smft .sp"),function(sp){
    watchButtonSeps(sp);
  });
  watchButtonSeps(document.querySelector(".pvh-facts"));
  /* 命令栏确认按钮之间补 `·`（与列表底栏同款）*/
  watchButtonSeps($("cmdActs"));
  watchButtonSeps(document.querySelector("#pluginBanner .sp"));
  /* 其余文本按钮组——手机详情抽屉*/
  watchButtonSeps($("xacts"));
  Array.prototype.forEach.call(document.querySelectorAll(".modal .mft"),function(m){
    watchButtonSeps(m);
  });
  (function(){
    var mClose=$("ttl"),ttlVal=$("ttlVal"),left=parseInt(mClose.getAttribute("data-ttl-left")||"-1",10);
    if(left<0)return;
    function f(s){var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),c=s%60;
      return (h?h+":"+(m<10?"0":"")+m:String(m))+":"+(c<10?"0":"")+c;}
    var timer=setInterval(function(){
      if(left<=0){ttlVal.textContent="--";mClose.classList.add("ending");clearInterval(timer);return;}
      ttlVal.textContent=f(left);
      mClose.classList.toggle("ending",left<=60);left--;
    },1000);
  })();
  document.documentElement.setAttribute("data-ready",String(Math.round(performance.now())));
}
function serveUpload(files, folder) {
  if (!files || !files.length) return;
  var list = [], skipped = 0;
  for (var i = 0; i < files.length; i++) {
    var item = files[i];
    var f = item.file || item;
    var rel = item.rel || f.__peekRel ||
      (folder ? (f.webkitRelativePath || f.name) : "");
    var segs = (rel || f.name).split("/");
    var hidden = false;
    for (var j = 0; j < segs.length; j++) {
      if (segs[j].charAt(0) === ".") { hidden = true; break; }
    }
    if (hidden) { skipped++; continue; }
    list.push({f: f, rel: rel});
  }
  var stat = $("serveUpStat");
  if (!list.length) {
    if (stat) { stat.hidden = false; stat.textContent = "没有可上传的文件" +
      (skipped ? "（跳过 " + skipped + " 个隐藏）" : ""); }
    return;
  }
  var done = 0, ok = 0, failed = 0;
  if (stat) { stat.hidden = false; stat.textContent = "0/" + list.length; }
  function next() {
    if (failed) return;
    if (done >= list.length) {
      if (stat) stat.textContent = "完成 " + ok + "/" + list.length +
        (skipped ? "（跳过 " + skipped + " 个隐藏）" : "");
      setTimeout(function () {
        fetch(BASE + "/refresh", {method: "POST"}).catch(function () {}).then(function () {
          location.reload();
        });
      }, 300);
      return;
    }
    var item = list[done];
    done++;
    var xhr = new XMLHttpRequest();
    var url = BASE + "/upload";
    if (item.rel) url += "?path=" + encodeURIComponent(item.rel);
    xhr.open("POST", url);
    xhr.upload.onprogress = function (e) {
      if (stat && e.lengthComputable && e.total > 0) {
        stat.textContent = done + "/" + list.length + "  " +
          Math.round(e.loaded * 100 / e.total) + "%";
      }
    };
    xhr.onload = function () {
      var j = null;
      try { j = JSON.parse(xhr.responseText || "{}"); } catch (e) { j = null; }
      if (xhr.status === 200 && j && j.success) { ok++; next(); return; }
      failed++;
      if (stat) stat.textContent = "失败：" +
        ((j && j.error) || ("HTTP " + xhr.status));
    };
    xhr.onerror = function () {
      failed++;
      if (stat) stat.textContent = "失败：无法连接";
    };
    var fd = new FormData();
    fd.append("file", item.f, item.f.name);
    xhr.send(fd);
  }
  next();
}
var SERVE_WATCH_SIG = window.DS_WATCH_SIG || null;
function serveWatchPoll() {
  if (!SERVE_UPLOAD || document.hidden) return;
  fetch(BASE + "/watch", {cache: "no-store"}).then(function (r) {
    return r.json();
  }).then(function (j) {
    if (!j || !j.success) return;
    if (SERVE_WATCH_SIG === null) { SERVE_WATCH_SIG = j.sig; return; }
    if (j.sig !== SERVE_WATCH_SIG) { SERVE_WATCH_SIG = j.sig; rescan(true); }
  }).catch(function () {});
}
function _servicePollNow() {
  if (!SERVICE || SHARE_VIEW || RECV_VIEW || document.hidden) return;
  if (TRASH_VIEW || SHARES_VIEW || EDITED_VIEW || HOSTING_VIEW) return;
  if (UP.busy || MOV.busy || ZIP.busy || LBED.on) return;
  /* 抽屉实际用 .open（.show 只用于 scrim/toast）；旧选择器恒为 null 等于不拦刷新。*/
  if (document.querySelector(".modal.open") || document.querySelector(".xsheet.open")) return;
  /* 搜索框/命令输入有焦点不再暂停；render() 不重建 #q，焦点与输入值不受影响。*/
  rescan(true, false, null, true, true);
}
function serviceWatchPoll() { _servicePollNow(); }
if (SERVICE && !SHARE_VIEW && !RECV_VIEW) {
  setInterval(serviceWatchPoll, 5000);
  /* 手机后台切回/bfcache 恢复时立刻补一次，不等下一个 5s tick。*/
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) _servicePollNow();
  });
  window.addEventListener("pageshow", function () {
    if (!document.hidden) _servicePollNow();
  });
}
if (SERVE_UPLOAD) {
  setInterval(serveWatchPoll, 3000);
  var _dz = $("dropZone");
  if (_dz) {
    var _dzb = _dz.querySelector(".dz-box");
    if (_dzb) _dzb.textContent = "松开以上传文件或文件夹";
  }
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (!t) return;
    if (t.id === "serveUpFiles") { serveUpload(t.files, false); t.value = ""; }
  });
}
init();
resumeMoveJob();
})();
</script>
</body>
</html>
"""

_LOGIN_TEMPLATE = r"""<!doctype html>
<html lang="zh-cn" data-theme="light" data-accent="__ACCENT__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" id="brandIcon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg%20xmlns%3D%27http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%27%20viewBox%3D%270%200%2064%2064%27%3E%3Crect%20width%3D%2764%27%20height%3D%2764%27%20rx%3D%2712%27%20fill%3D%27%23fdfdfb%27%2F%3E%3Csvg%20x%3D%276%27%20y%3D%276%27%20width%3D%2752%27%20height%3D%2752%27%20viewBox%3D%27249%2040%20500%20920%27%20preserveAspectRatio%3D%27xMidYMid%20meet%27%3E%3Cpath%20fill%3D%27%232d7d4f%27%20d%3D%27M462.2%20942.6c49.2%2014.5%20123.3%204.6%20116-3.5-6.2-7-102.2-15-116%203.4m238-430.4c-14.2-14.4%2010.8-50.3%2017.1-65.7%203.6-8.7%2025.5-69.9%2022.5-73.2-.3-.4-7.1%202-9.6%202-32.4-.4%203.3-87.6.9-89.8-2.2-2-15%205.6-20.6-13.7s1.3-37.4%201.2-56.6c-25.7%2013.6-31.4-18.7-31.7-37.8%200-5.8%204.7-29.7%203.6-30.8-1.3-1.2-11.1%204.7-17.3-4.6-10-15-5.3-72.9-2-92-13.2%2013.5-64%2047-81.6%2044-4.8-.9-9.3-8.8-10.6-8.8-2.6%200-32.4%2029.7-43%2023.7-2.4-1.4-5.2-9.8-6.2-9.7-5.8.5-44.6%2046.6-56.3%2038.8-4.6-1.1-5.2-13.9-8.7-12.4-16.8%206.8-43.7%2075-68.5%2070.2-6.1-1.1-10-12.2-14.2-8.8-16.8%2022-32%2086.5-53.6%20101-11.7%207.8-14.2%201-20.2%201.5-9.2.9-14.3%2049.6-15%2058.2-.9%2012.9%204.4%2048.2-10.4%2054.6-12.3%205.2-17.6-8.3-15.8%2014%203.4%2042.7%2038%2091.6%2019.4%20105.6-4.3%203.2-7.5%202.5-11.7%204-6.5%202.4%204%207%207%2011%2020.3%2024.7%2027.7%2053%2054.7%2075.3%2032.4%2026.7%2081.3%2030.7%20108%2055.4%2016.6%2015.2%2070.4%20139.5%2072%20188%20.4%209-3.7%2026.5-1.4%2033.1.7%202.2%2010.5%206.1%2013%206.4%206.2.9%209.8-46.7-9-101.8-7.2-21.1-37.2-76.8-36-94%202.6-33.2%2067-33.2%2091.5-38.7%2045.5-10.3%2093.1-41.6%2098.3-47.5%205.7-6.4-4.4-8.3-5.3-14.1-2-14.5%2037.7-41.8%2047.5-54.4%203-4%2015.8-25.3%2012.3-29-.7-.8-12%205-20.3-3.4m-226.6%2022.7c-6%208.7-7%2029.9-5.2%2040.5%2039.7-35.9%2096.4-37.4%20144.5-55.9l5.7%201.4c-40.6%2016.9-99.8%2021.6-134.4%2049.2-16.1%2013-17.2%2021.8-18.4%2042.2%2046.6-36.9%20109.4-22.8%20162.5-43.9l37.7-15c-66%2039.7-116.4%2032.5-158.5%2045.3-13%204-35.8%2012.4-39.6%2027.2-5.5%2022.2%207%208.3%2017.2%204.9%2034.6-11.6%2076%201%20107.1%209.6-35-5.8-70.6-13.8-104.2%202-29%2013.6-18.4%2029-21.4%2056-13.2-18.7-12.4-45.9-19.8-66.3-14.3-39.4-86.2-38.3-118-56.8-.7-5.5%2015.1%204%2027.3%207%2026.4%206.5%2063.7%208%2084%2028.4%202.6%202.6%203%207.5%206.3%208.6C453%20579.9%20365%20550%20327%20536.7c-1-6.7%2077%2016.3%20111.6%2047.3%204.6%204%208.4%2015.7%207.9-.9-1.5-49-74.6-73-110-95.7-4.4-2.8-37.8-24-34.1-28.1%201.6-1.9%2035.5%2027.8%2041.6%2027.8%2010.5%201.2%2072.8%2038.1%2076%2035.4%202-1.6-26-36.2-28.8-40.5-29.8-46.5-55.4-120.5-46.7-119.3%2023.3%2090.8%2064%20135.2%20103.7%20188l5-48.4c-38-116.8-83.4-126.6-96.4-195.9%2030%2075.1%2060.6%2092.8%2085.2%20147.7%205.3%2011.7%2012%2042.1%2016.7%2036.8%202.3-2.6%2011-60.2%2015-68.8-19.7-55.1-50.7-109-55.5-168.3%2016.7%2067%2054.8%20159.1%2059.7%20161.7%201.6-15%2021-41.7%2019.3-55.2-2.2-17.9-39.5-64.9-49.1-136.3%208-1.3.8%2038.2%2053.6%20130%202.7-1.4%2016.9-32.2%2016.6-36-16.6-36.5-34-74-35-115.1%205.7-1%200%2038.1%2038.6%20108.9%201.4-15.4%2017.2-37.3%2018.6-51%201.5-14.2-14.4-28-13.3-86%206.8-.4.4%2043.1%2015.6%2076.6%203.1%206.8%202.5%205.4%2019.2-35.7L618.6%20115c2.2%209.8-40.1%2071.2-36.9%2073.8%203%202.4%2019.8-9.4%2024.6-7.9-6%206.8-21.5%207.5-27.1%2013.3-3.1%203-18.3%2035.3-16.8%2036.8%202.4%202.3%2041-12.1%2044-13.2a96%2096%200%200%201-19.4%2010.5c-5.6%202-23.1%205-25.9%206.7-2.4%201.5-16.1%2031.3-14.5%2032.9%204.5%204.3%2052.3-16.8%2056.2-18.5-10.3%2012.7-49.8%2017.9-58%2024.7-1.2%201-11.9%2031.4-10.5%2032.4%202.7%202.1%2052.7-17.8%2054.4-18.4-9.4%2010.7-47.7%2018-55%2025.4-1.7%201.7-14.9%2035.6-13.5%2037%2099-32.7%2070.7-21.4%20128.3-50.1-45.3%2034.5-122.3%2050.5-132.3%2058.8-4.3%203.5-17.1%2041.5-15.3%2044%2027.1-14.1%2058.4-17.8%2087-28%2033.4-12%2065.7-34.4%2067.6-30.9-37%2029.4-84.6%2037.3-127%2054-28.4%2011.3-38.3%2019.2-39.9%2052.3%2033.7-20.4%2077.1-15%20113.8-29.4L659%20397c-68.8%2047.2-149.4%2039.2-171%2062.3-5%205.5-17.9%2061.5-15.2%2065.1.5.7%2011.2-8.3%2014-9.7%2047.7-24.9%20122-27.8%20171.7-55l35.7-17c-87%2058.5-200.8%2063.5-220.6%2092.2%27%2F%3E%3C%2Fsvg%3E%3C%2Fsvg%3E">
<title>PeekServer · __MODE__</title>
<script nonce="__CSP_NONCE__">
(function(){
  "use strict";
  try{
    var t=localStorage.getItem("peek-theme");
    if(t!=="light"&&t!=="dark"){
      t=(window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches)?"dark":"light";
    }
    document.documentElement.dataset.theme=t;
  }catch(e){}
})();
</script>
<style>
/* ===== tokens:begin =====*/
/* ============================================================
   peek · design tokens（来自设计文档，逐字）
   ------------------------------------------------------------
   源头文件。light 为默认，dark 通过 [data-theme="dark"] 覆盖。
   规则：组件 CSS 只允许引用 --color-* / --text-* / --space-* /
         --radius-* / --border-* / --shadow-* / --dur-* / --ease-*
         禁止出现 #hex、rgb()、rgba()、裸 px 间距
   ============================================================*/

:root{
  /* ---------- color · light ----------*/
  /* Haze：底色按 accent 低彩度混色；前面的静态值为旧浏览器 fallback。*/
  --color-canvas:         #f6f6f4;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 5%, #f7f7f5);
  --color-surface:        #fdfdfb;
  --color-surface:        color-mix(in srgb, var(--color-accent) 2%, #fdfdfb);
  --color-surface-muted:  #efefec;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 10%, #eeeeec);
  --color-border:         #dedfda;
  --color-border:         color-mix(in srgb, var(--color-accent) 14%, #dcdcd8);
  --color-border-subtle:  #eaebe6;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 8%, #e9e9e5);

  --color-text:           #222321;
  --color-text-secondary: #6d6f6b;
  --color-text-tertiary:  #a3a5a1;

  --color-accent:         #2d7d4f;
  --color-accent-soft:    rgba(45,125,79,.07);
  --color-on-accent:      #ffffff;
  /* 二维码静区：深浅色都必须白底，扫描器需要高对比留白*/
  --color-qr-bg:          #ffffff;

  --color-warning:        #a8690a;
  --color-info:           #2f6fb0;
  --color-violet:         #7b4bb8;
  --color-orange:         #b5601f;
  --color-danger:         #c0392b;


  /* 选中态：light 用反色*/
  --color-selection-bg:   #2d7d4f;
  --color-selection-fg:   #ffffff;

  --color-overlay:        rgba(28,28,26,.38);

  /* ---------- texture ----------*/
  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(60,70,50,.022) 0 1px, transparent 1px 4px);
  --texture-opacity: .9;

  /* ---------- shadow ----------*/
  --shadow-window:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.10);
  --shadow-drawer:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.14);
  --shadow-lightbox: 0 0 0 1px rgba(0,0,0,.06), 0 32px 80px rgba(28,28,26,.22);

  /* ---------- type ----------*/
  /* 中文 fallback；各平台系统中文，不引入像素/打包字体*/
  --font-cjk:  "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI",
               "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC",
               "Noto Sans SC", "WenQuanYi Micro Hei";
  --font-mono: "SF Mono", Menlo, Consolas, "Cascadia Code", "Courier New",
               var(--font-cjk), monospace;
  --font-ui:   -apple-system, BlinkMacSystemFont, "Segoe UI", var(--font-cjk),
               "Helvetica Neue", sans-serif;

  --text-xs:  10.5px;
  --text-sm:  12px;
  --text-md:  13px;
  --text-lg:  15px;
  --text-xl:  19px;
  --text-2xl: 28px;

  --leading-tight: 1.25;
  --leading-base:  1.55;

  /* ---------- space · 4 base ----------*/
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 28px;
  --space-7: 40px;

  /* ---------- radius ----------*/
  --radius-sm: 2px;
  --radius-md: 4px;
  --radius-lg: 8px;
  --radius-full: 999px;

  /* ---------- border ----------*/
  --border-w: 1px;

  /* ---------- motion ----------*/
  --dur-fast: 90ms;
  --dur-base: 140ms;
  --ease-out: cubic-bezier(.2,.9,.3,1);

  /* ---------- component contract ----------*/
  --row-h: 30px;
  --hdr-h: 26px;
  --sidebar-w: 210px;
  --pv-w: clamp(420px, 48vw, 920px);
  --pv-resizer-w: 6px;
  --topbar-h: 38px;
  --cmdbar-h: 38px;
  /* 等宽字体行盒内字形视觉中心偏低，顶栏整行文字共用的一次性补偿*/
  --topbar-text-shift: -1.5px;

  /* ---------- component sizes / layout  ----------*/
  --control-xs: 18px;
  --control-sm: 22px;
  --icon-btn: 24px;
  --pv-ctl: 30px;          /* 内嵌预览 dock 的无边框图标命中区*/
  --icon-xs: 16px;
  --icon-xxs: 16px;
  --icon-sm: 16px;
  --icon-lg: 44px;
  --icon-stroke: 1.7;
  --gap-icon: 12px;
  --hit: 32px;
  --row-h-mobile: 32px;
  /* 分页条即使没有内容也保留与其他页面一致的高度（编辑/分享等特殊视图）*/
  /* 所有底栏（dock / 列表分页 / 窗口 footer）统一 32px；按行盒推导退役*/
  --foot-h: 32px;
  /* 行号 gutter 宽度；页面按行数覆盖（组件局部变量，非设计令牌）*/
  --ln-w: 5ch;
  --dot-sm: 7px;
  --cbx-size: 14px;
  --cbx-hit: 32px;
  --cbx-mark: 10px;
  --cbx-dash-w: 8px;
  --cbx-dash-h: 1.5px;
  --col-pick: 38px;
  --col-icon: 22px;
  --col-type: 60px;
  --col-size: 76px;
  --col-time: 92px;
  --col-acts: 104px;
  --align-name: left;
  --align-num: center;
  --align-acts: right;
  --win-w: 1440px;
  --win-h: 88vh;
  --win-pad: 20px;
  --sheet-max: 72vh;
  --grid-min: 150px;
  --grid-min-mobile: 120px;
  --bp-mobile: 820px;
  --bp-wide: 1920px;
  --z-texture: 999;
  --z-mask: 70;
  --z-sheet: 76;
  --z-modal: 85;
  --z-toast: 1001;
  --z-sticky: 2;
  --focus-ring: 2px;
  --focus-offset: 2px;
}

/* ============ dark ============*/
[data-theme="dark"]{
  /* Haze dark：同一条混色公式，比例更低；fallback 为中性黑。*/
  --color-canvas:         #0b0c0b;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 6%, #0b0c0b);
  --color-surface:        #101210;
  --color-surface:        color-mix(in srgb, var(--color-accent) 5%, #111311);
  --color-surface-muted:  #0b0d0b;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 8%, #0b0d0b);
  --color-border:         #202520;
  --color-border:         color-mix(in srgb, var(--color-accent) 12%, #1f241f);
  --color-border-subtle:  #171a17;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 9%, #171a17);

  --color-text:           #d4d4d4;
  --color-text-secondary: #8f8f8f;
  --color-text-tertiary:  #626262;

  --color-accent:         #7ee787;
  --color-accent-soft:    rgba(126,231,135,.10);
  --color-on-accent:      #0a0c0a;
  --color-qr-bg:          #ffffff;

  --color-warning:        #ffb000;
  --color-info:           #79c0ff;
  --color-violet:         #d2a8ff;
  --color-orange:         #ffa657;
  --color-danger:         #ff7b72;


  /* 选中态：dark 用软底彩字*/
  --color-selection-bg:   rgba(126,231,135,.10);
  --color-selection-fg:   #7ee787;

  --color-overlay:        rgba(0,0,0,.62);

  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(0,0,0,.16) 0 1px, transparent 1px 3px);
  --texture-opacity: .35;

  --shadow-window:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.6);
  --shadow-drawer:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.65);
  --shadow-lightbox: 0 0 0 1px #000, 0 40px 100px rgba(0,0,0,.75);
}

/* ============ accent ============
   green 为默认（上面的 :root / dark）；blue/violet/teal/rose 只覆盖 5 个 accent
   token。底色由 base 的 color-mix 从 --color-accent 推导，不再逐色写 base。
   浅色用墨色（降饱和），深色提亮；对底与 on-accent 都要 ≥4.5。*/
[data-theme="light"][data-accent="blue"]{
  --color-accent:         #3a5bc7;
  --color-accent-soft:    rgba(58,91,199,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #3a5bc7;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="blue"]{
  --color-accent:         #8fa8ff;
  --color-accent-soft:    rgba(143,168,255,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(143,168,255,.10);
  --color-selection-fg:   #8fa8ff;
}

[data-theme="light"][data-accent="violet"]{
  --color-accent:         #7a4bc4;
  --color-accent-soft:    rgba(122,75,196,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #7a4bc4;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="violet"]{
  --color-accent:         #c9a6f0;
  --color-accent-soft:    rgba(201,166,240,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(201,166,240,.10);
  --color-selection-fg:   #c9a6f0;
}

[data-theme="light"][data-accent="teal"]{
  --color-accent:         #0e7490;
  --color-accent-soft:    rgba(14,116,144,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #0e7490;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="teal"]{
  --color-accent:         #5fd3c4;
  --color-accent-soft:    rgba(95,211,196,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(95,211,196,.10);
  --color-selection-fg:   #5fd3c4;
}

[data-theme="light"][data-accent="rose"]{
  --color-accent:         #a63d63;
  --color-accent-soft:    rgba(166,61,99,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #a63d63;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="rose"]{
  --color-accent:         #f08fa8;
  --color-accent-soft:    rgba(240,143,168,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(240,143,168,.10);
  --color-selection-fg:   #f08fa8;
}

/* ============================================================
    平铺皮肤：Paper（light）/ Tokyo Night（dark）
   ------------------------------------------------------------
   只覆盖底色/边框/文字层；accent 仍由现有 5 套 accent 控制。
   半径归零、纹理关闭，配合无窗口壳的方形 pane。
   ============================================================*/
html[data-theme="light"]{
  /* 用户截图确认暖色大面积来自 surface；canvas/surface 一并提白，muted/border 中性化。*/
  --color-canvas:         #ffffff;
  --color-surface:        #ffffff;
  --color-surface-muted:  #f4f4f1;
  --color-border:         #d0d0cb;
  --color-border-subtle:  #e3e3df;
  --color-text:           #242422;
  --color-text-secondary: #6b6b66;
  --color-text-tertiary:  #9a9a95;
  --color-overlay:        rgba(30,30,28,.28);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}
html[data-theme="dark"]{
  --color-canvas:         #14141b;
  --color-surface:        #1a1b26;
  --color-surface-muted:  #1f2335;
  --color-border:         #2f334d;
  --color-border-subtle:  #24283b;
  --color-text:           #c0caf5;
  --color-text-secondary: #9aa5ce;
  --color-text-tertiary:  #565f89;
  --color-overlay:        rgba(8,8,12,.58);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}

/* ===== tokens:end =====*/
/* ===== login:begin =====*/
/* login.css — 登录页专用组件；只引用 tokens.css 的 token，不写死颜色。*/

/* 登录页不加载组件 CSS（templates/css/）的全局 reset：必须自己清 body 默认 margin。
   否则深色主题下 8px 边距露出浏览器默认白底，看起来像一圈莫名其妙的边框；
   100vh + margin 还会多出 16px 滚动高度。*/
html, body{
  margin:0;
  padding:0;
  height:100%;
  background:var(--color-canvas);
  color:var(--color-text);
}
body{
  font-family:var(--font-mono);
  font-size:var(--text-md);
  line-height:var(--leading-base);
}
.login-wrap{
  min-height:100vh;
  box-sizing:border-box;
  display:flex;
  align-items:center;
  justify-content:center;
  padding:var(--space-5);
  background:var(--color-canvas);
  color:var(--color-text);
  position:relative;
  overflow:hidden;
}
.login-wrap::before{
  content:"";
  position:fixed;
  inset:0;
  z-index:var(--z-texture);
  background:var(--texture-overlay);
  opacity:var(--texture-opacity);
  pointer-events:none;
}
.login-win{
  position:relative;
  z-index:var(--z-sticky);
  width:min(800px, 100%);
  max-height:88vh;
  display:flex;
  flex-direction:column;
  background:var(--color-surface);
  border:var(--border-w) solid var(--color-border);
  border-radius:var(--radius-sm);
  box-shadow:var(--shadow-window);
  overflow:hidden;
}
.login-tb{
  /* 与主壳顶栏同一套 token（高度/内边距/底色/字号）；窗口高度会随之 +13px*/
  display:flex;
  align-items:center;
  gap:var(--space-2);
  height:var(--topbar-h);
  box-sizing:border-box;
  padding:0 var(--space-3);
  border-bottom:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted);
  flex:none;
}
.login-logo{width:16px; height:16px; display:block; flex:none; fill:var(--color-accent);}
.login-path{
  font-size:var(--text-sm);
  color:var(--color-text-secondary);
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
}
.login-path b{color:var(--color-accent); font-weight:400;}
.login-theme{
  margin-left:auto;
  width:var(--control-sm);
  height:var(--control-sm);
  position:relative;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  padding:0;
  border:0;
  border-radius:var(--radius-sm);
  background:none;
  color:var(--color-text-secondary);
  cursor:pointer;
  flex:none;
}
.login-theme::before{content:""; position:absolute; inset:calc((var(--hit) - var(--control-sm)) / -2);}
.login-theme svg{display:block;}
.login-theme:hover{color:var(--color-accent);}
.login-theme:focus-visible{outline:var(--focus-ring) solid var(--color-accent); outline-offset:var(--focus-offset);}

.login-form{
  display:flex;
  flex-direction:column;
  min-height:0;
  flex:1;
}
.login-cmd{
  /* 与主壳命令行 `.cmd` 同尺寸（38px / 0 12 / surface / text-md）*/
  display:flex;
  align-items:center;
  gap:var(--space-2);
  height:var(--cmdbar-h);
  box-sizing:border-box;
  padding:0 var(--space-3);
  border-bottom:var(--border-w) solid var(--color-border);
  background:var(--color-surface);
  flex:none;
}
.login-cmd:focus-within{border-bottom-color:var(--color-accent);}
.login-p{
  color:var(--color-accent);
  font-size:var(--text-md);
  white-space:nowrap;
  user-select:none;
}
.login-input{
  flex:1;
  min-width:0;
  padding:var(--space-1) 0;
  background:transparent;
  border:0;
  outline:0;
  color:var(--color-text);
  font:inherit;
  font-size:var(--text-md);
  letter-spacing:2px;
  caret-color:var(--color-accent);
}
.login-input:focus-visible{outline:none;}
.login-key{
  flex:none;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  gap:2px;
  line-height:1;
  padding:var(--space-1) var(--space-2);
  border:var(--border-w) solid var(--color-border);
  border-radius:var(--radius-sm);
  background:transparent;
  color:var(--color-text-secondary);
  font:inherit;
  font-size:var(--text-xs);
  cursor:pointer;
}
.login-key b{color:var(--color-accent); font-weight:400;}
.login-key:hover{border-color:var(--color-accent); color:var(--color-accent);}
.login-key:focus-visible{outline:var(--focus-ring) solid var(--color-accent); outline-offset:var(--focus-offset);}

.login-bd{
  position:relative;
  display:grid;
  grid-template-columns:180px minmax(0, 1fr);
  min-height:180px;
  flex:1;
  overflow:hidden;
  background:var(--color-surface);
}
.login-sd{
  padding:var(--space-2) 0;
  border-right:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted);
  overflow:hidden;
}
.login-sd h4{
  margin:0 0 var(--space-1);
  padding:0 var(--space-3);
  color:var(--color-text-tertiary);
  font-size:var(--text-xs);
  font-weight:400;
  letter-spacing:.14em;
  text-transform:uppercase;
}
.login-sdrow{
  display:flex;
  align-items:center;
  gap:var(--space-2);
  padding:0 var(--space-3);
  color:var(--color-text-secondary);
  font-size:var(--text-sm);
  line-height:var(--leading-tight);
}
.login-sdrow .n{margin-left:auto; color:var(--color-text-tertiary);}
.login-sdrow.on{color:var(--color-accent);}
.login-sep{
  margin:var(--space-2);
  border:0;
  border-top:var(--border-w) dashed var(--color-border);
}
.login-mn{
  display:flex;
  flex-direction:column;
  min-width:0;
  min-height:0;
}
.login-stat{
  display:flex;
  align-items:center;
  gap:var(--space-4);
  padding:var(--space-2) var(--space-3);
  border-bottom:var(--border-w) solid var(--color-border);
  color:var(--color-text-secondary);
  font-size:var(--text-xs);
  flex:none;
}
.login-stat b{color:var(--color-text); font-weight:400;}
.login-stat .r{margin-left:auto; color:var(--color-text-tertiary);}
.login-hdr,
.login-row{
  display:grid;
  grid-template-columns:14px 18px minmax(0, 1fr) 60px 70px;
  gap:var(--space-2);
  padding:3px var(--space-3);
}
.login-hdr{
  border-bottom:var(--border-w) solid var(--color-border);
  color:var(--color-text-tertiary);
  font-size:var(--text-xs);
  letter-spacing:.04em;
}
.login-row{
  color:var(--color-text-secondary);
  font-size:var(--text-sm);
  white-space:nowrap;
  cursor:default;
  transition:background var(--dur-fast) var(--ease-out);
}
.login-row .cur{display:inline-block; width:10px; color:transparent; font-size:var(--text-sm);}
.login-row span:nth-child(3){
  overflow:hidden;
  text-overflow:ellipsis;
  color:var(--color-text);
}
.login-row:hover,
.login-row.on{background:var(--color-accent-soft);}
.login-row:hover span:nth-child(3),
.login-row.on span:nth-child(3){color:var(--color-accent);}
.login-row:hover .cur::before,
.login-row.on .cur::before{content:"▸"; color:var(--color-accent);}
.login-list{overflow:hidden;}

.login-ovl{
  position:absolute;
  inset:0;
  z-index:var(--z-sheet);
  display:flex;
  align-items:center;
  justify-content:center;
  padding:var(--space-4);
  background:var(--color-overlay);
  backdrop-filter:blur(2px);
  pointer-events:none;
}
.login-hint{
  max-width:min(100%, 560px);
  margin:0;
  padding:var(--space-2) var(--space-3);
  border:var(--border-w) solid var(--color-border);
  border-left:calc(var(--border-w) * 3) solid var(--color-accent);
  border-radius:var(--radius-sm);
  background:var(--color-surface);
  background:color-mix(in srgb, var(--color-surface) 84%, transparent);
  color:var(--color-text);
  font-size:var(--text-sm);
  line-height:var(--leading-base);
  backdrop-filter:blur(4px);
}
.login-hint::before{content:"// "; color:var(--color-text-tertiary);}
.login-hint.error{border-left-color:var(--color-danger);}
.login-hint b{color:var(--color-accent);font-weight:400;font-variant-numeric:tabular-nums;}
.login-ended{
  display:none;
  color:var(--color-text-tertiary);
  font-size:var(--text-sm);
  white-space:nowrap;
}
.login-form.static .login-input,
.login-form.static .login-key{display:none;}
.login-form.static .login-ended{display:inline; margin-left:var(--space-1);}
.login-hint.error::before{color:var(--color-danger);}

.login-ft{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:var(--space-2);
  padding:var(--space-1) var(--space-3);
  border-top:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted);
  color:var(--color-text-tertiary);
  font-size:var(--text-xs);
  flex:none;
}
.login-ft span:first-child{color:var(--color-accent);}

@media (max-width:820px){
  .login-wrap{padding:var(--space-2);}
  .login-win{width:100%; max-height:92vh;}
  .login-bd{grid-template-columns:1fr; min-height:0;}
  .login-sd{display:none;}
  .login-cmd{flex-wrap:wrap;}
  .login-input{flex:1 1 140px;}
  .login-key{margin-left:auto;}
  .login-hint{padding:var(--space-2) var(--space-3);}
}

/* ===== login:end =====*/
</style>
</head>
<body>
<div class="login-wrap">
  <main class="login-win" aria-label="登录">
    <header class="login-tb">
      <!-- 品牌叶片：TinyVectors.com（https://www.tinyvectors.com/license/）；非原创，仅作 PeekServer 品牌标识-->
<svg class="login-logo" viewBox="249 40 500 920" width="16" height="16" aria-hidden="true" focusable="false"><path data-brand="leaf" d="M462.2 942.6c49.2 14.5 123.3 4.6 116-3.5-6.2-7-102.2-15-116 3.4m238-430.4c-14.2-14.4 10.8-50.3 17.1-65.7 3.6-8.7 25.5-69.9 22.5-73.2-.3-.4-7.1 2-9.6 2-32.4-.4 3.3-87.6.9-89.8-2.2-2-15 5.6-20.6-13.7s1.3-37.4 1.2-56.6c-25.7 13.6-31.4-18.7-31.7-37.8 0-5.8 4.7-29.7 3.6-30.8-1.3-1.2-11.1 4.7-17.3-4.6-10-15-5.3-72.9-2-92-13.2 13.5-64 47-81.6 44-4.8-.9-9.3-8.8-10.6-8.8-2.6 0-32.4 29.7-43 23.7-2.4-1.4-5.2-9.8-6.2-9.7-5.8.5-44.6 46.6-56.3 38.8-4.6-1.1-5.2-13.9-8.7-12.4-16.8 6.8-43.7 75-68.5 70.2-6.1-1.1-10-12.2-14.2-8.8-16.8 22-32 86.5-53.6 101-11.7 7.8-14.2 1-20.2 1.5-9.2.9-14.3 49.6-15 58.2-.9 12.9 4.4 48.2-10.4 54.6-12.3 5.2-17.6-8.3-15.8 14 3.4 42.7 38 91.6 19.4 105.6-4.3 3.2-7.5 2.5-11.7 4-6.5 2.4 4 7 7 11 20.3 24.7 27.7 53 54.7 75.3 32.4 26.7 81.3 30.7 108 55.4 16.6 15.2 70.4 139.5 72 188 .4 9-3.7 26.5-1.4 33.1.7 2.2 10.5 6.1 13 6.4 6.2.9 9.8-46.7-9-101.8-7.2-21.1-37.2-76.8-36-94 2.6-33.2 67-33.2 91.5-38.7 45.5-10.3 93.1-41.6 98.3-47.5 5.7-6.4-4.4-8.3-5.3-14.1-2-14.5 37.7-41.8 47.5-54.4 3-4 15.8-25.3 12.3-29-.7-.8-12 5-20.3-3.4m-226.6 22.7c-6 8.7-7 29.9-5.2 40.5 39.7-35.9 96.4-37.4 144.5-55.9l5.7 1.4c-40.6 16.9-99.8 21.6-134.4 49.2-16.1 13-17.2 21.8-18.4 42.2 46.6-36.9 109.4-22.8 162.5-43.9l37.7-15c-66 39.7-116.4 32.5-158.5 45.3-13 4-35.8 12.4-39.6 27.2-5.5 22.2 7 8.3 17.2 4.9 34.6-11.6 76 1 107.1 9.6-35-5.8-70.6-13.8-104.2 2-29 13.6-18.4 29-21.4 56-13.2-18.7-12.4-45.9-19.8-66.3-14.3-39.4-86.2-38.3-118-56.8-.7-5.5 15.1 4 27.3 7 26.4 6.5 63.7 8 84 28.4 2.6 2.6 3 7.5 6.3 8.6C453 579.9 365 550 327 536.7c-1-6.7 77 16.3 111.6 47.3 4.6 4 8.4 15.7 7.9-.9-1.5-49-74.6-73-110-95.7-4.4-2.8-37.8-24-34.1-28.1 1.6-1.9 35.5 27.8 41.6 27.8 10.5 1.2 72.8 38.1 76 35.4 2-1.6-26-36.2-28.8-40.5-29.8-46.5-55.4-120.5-46.7-119.3 23.3 90.8 64 135.2 103.7 188l5-48.4c-38-116.8-83.4-126.6-96.4-195.9 30 75.1 60.6 92.8 85.2 147.7 5.3 11.7 12 42.1 16.7 36.8 2.3-2.6 11-60.2 15-68.8-19.7-55.1-50.7-109-55.5-168.3 16.7 67 54.8 159.1 59.7 161.7 1.6-15 21-41.7 19.3-55.2-2.2-17.9-39.5-64.9-49.1-136.3 8-1.3.8 38.2 53.6 130 2.7-1.4 16.9-32.2 16.6-36-16.6-36.5-34-74-35-115.1 5.7-1 0 38.1 38.6 108.9 1.4-15.4 17.2-37.3 18.6-51 1.5-14.2-14.4-28-13.3-86 6.8-.4.4 43.1 15.6 76.6 3.1 6.8 2.5 5.4 19.2-35.7L618.6 115c2.2 9.8-40.1 71.2-36.9 73.8 3 2.4 19.8-9.4 24.6-7.9-6 6.8-21.5 7.5-27.1 13.3-3.1 3-18.3 35.3-16.8 36.8 2.4 2.3 41-12.1 44-13.2a96 96 0 0 1-19.4 10.5c-5.6 2-23.1 5-25.9 6.7-2.4 1.5-16.1 31.3-14.5 32.9 4.5 4.3 52.3-16.8 56.2-18.5-10.3 12.7-49.8 17.9-58 24.7-1.2 1-11.9 31.4-10.5 32.4 2.7 2.1 52.7-17.8 54.4-18.4-9.4 10.7-47.7 18-55 25.4-1.7 1.7-14.9 35.6-13.5 37 99-32.7 70.7-21.4 128.3-50.1-45.3 34.5-122.3 50.5-132.3 58.8-4.3 3.5-17.1 41.5-15.3 44 27.1-14.1 58.4-17.8 87-28 33.4-12 65.7-34.4 67.6-30.9-37 29.4-84.6 37.3-127 54-28.4 11.3-38.3 19.2-39.9 52.3 33.7-20.4 77.1-15 113.8-29.4L659 397c-68.8 47.2-149.4 39.2-171 62.3-5 5.5-17.9 61.5-15.2 65.1.5.7 11.2-8.3 14-9.7 47.7-24.9 122-27.8 171.7-55l35.7-17c-87 58.5-200.8 63.5-220.6 92.2"/></svg>
      <span class="login-path">peekserver@local:~/$ <b>__MODE__</b></span>
      <button type="button" class="login-theme" id="loginTheme" title="切换深浅色" aria-label="切换深浅色"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 4v16"/></svg></button>
    </header>
    <form class="login-form__FORM_CLASS__" id="loginForm" action="__FORM_ACTION__" method="post">
      <input type="hidden" name="csrf" value="__CSRF__">
      <input type="hidden" name="next" value="__NEXT__">
      <div class="login-cmd">
        <span class="login-p" aria-hidden="true">$ __FIELD__:</span>
        <input class="login-input" id="authInput" name="__INPUT_NAME__" __INPUT_ATTRS__ autofocus>
        <button class="login-key" type="submit"><b>↵</b> __SUBMIT__</button>
        <span class="login-ended" id="loginEnded">__ENDED__</span>
      </div>
      <div class="login-bd">
        <aside class="login-sd" aria-hidden="true">
          <h4>type</h4>
          <div class="login-sdrow on"><span>#</span> all <span class="n">7</span></div>
          <div class="login-sdrow"><span>+</span> folders <span class="n">2</span></div>
          <div class="login-sdrow"><span>·</span> text <span class="n">3</span></div>
          <div class="login-sdrow"><span>·</span> image <span class="n">1</span></div>
          <div class="login-sdrow"><span>·</span> other <span class="n">1</span></div>
          <hr class="login-sep">
          <h4>dir</h4>
          <div class="login-sdrow"><span>▸</span> icons <span class="n">3</span></div>
          <div class="login-sdrow"><span>▸</span> notes <span class="n">2</span></div>
        </aside>
        <div class="login-mn" aria-hidden="true">
          <div class="login-stat">
            <span>total <b>7</b></span>
            <span>type <b>all</b></span>
            <span class="r">ready</span>
          </div>
          <div class="login-hdr">
            <span>#</span><span>type</span><span>name</span><span>size</span><span>time</span>
          </div>
          <div class="login-list">
            <div class="login-row on"><span class="cur"></span><span>+</span><span>icons/</span><span>—</span><span>now</span></div>
            <div class="login-row"><span class="cur"></span><span>·</span><span>hero.png</span><span>184K</span><span>2m</span></div>
            <div class="login-row"><span class="cur"></span><span>·</span><span>index.html</span><span>8.2K</span><span>1h</span></div>
            <div class="login-row"><span class="cur"></span><span>·</span><span>notes.md</span><span>2.1K</span><span>1d</span></div>
            <div class="login-row"><span class="cur"></span><span>·</span><span>backup.zip</span><span>1.4M</span><span>3d</span></div>
          </div>
        </div>
        <div class="login-ovl">
          <p class="login-hint__HINT_CLASS__" id="loginHint" role="status" aria-live="polite" data-wait="__WAIT__">__HINT__</p>
        </div>
      </div>
    </form>
    <footer class="login-ft">
      <span>__FOOTER__</span>
      <span>v__VERSION__</span>
    </footer>
  </main>
</div>
<script nonce="__CSP_NONCE__">
(function(){
  "use strict";
  /* 品牌 favicon：与主壳同一叶片，按当前主题/accent 生成*/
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
    var p=document.querySelector(".login-logo path,.tb .logo path");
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
  var theme=document.getElementById("loginTheme");
  function apply(t){
    document.documentElement.dataset.theme=t;
    syncBrandFavicon();
  }
  function current(){
    return document.documentElement.dataset.theme==="dark"?"dark":"light";
  }
  apply(current());
  if(theme){
    theme.addEventListener("click",function(){
      var next=current()==="dark"?"light":"dark";
      apply(next);
      try{localStorage.setItem("peek-theme",next);}catch(e){}
    });
  }
  var hint=document.getElementById("loginHint");
  var wait=hint?parseInt(hint.getAttribute("data-wait"),10):0;
  if(hint&&wait>0){
    var text=hint.textContent;
    var timer=setInterval(function(){
      wait-=1;
      if(wait<=0){hint.textContent="可以重试了";clearInterval(timer);return;}
      hint.textContent=text.replace(/\d+ 秒/,wait+" 秒");
    },1000);
  }

})();
</script>
</body>
</html>
"""

_TOOL_CSS = r"""/* ============================================================
   peek · design tokens（来自设计文档，逐字）
   ------------------------------------------------------------
   源头文件。light 为默认，dark 通过 [data-theme="dark"] 覆盖。
   规则：组件 CSS 只允许引用 --color-* / --text-* / --space-* /
         --radius-* / --border-* / --shadow-* / --dur-* / --ease-*
         禁止出现 #hex、rgb()、rgba()、裸 px 间距
   ============================================================*/

:root{
  /* ---------- color · light ----------*/
  /* Haze：底色按 accent 低彩度混色；前面的静态值为旧浏览器 fallback。*/
  --color-canvas:         #f6f6f4;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 5%, #f7f7f5);
  --color-surface:        #fdfdfb;
  --color-surface:        color-mix(in srgb, var(--color-accent) 2%, #fdfdfb);
  --color-surface-muted:  #efefec;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 10%, #eeeeec);
  --color-border:         #dedfda;
  --color-border:         color-mix(in srgb, var(--color-accent) 14%, #dcdcd8);
  --color-border-subtle:  #eaebe6;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 8%, #e9e9e5);

  --color-text:           #222321;
  --color-text-secondary: #6d6f6b;
  --color-text-tertiary:  #a3a5a1;

  --color-accent:         #2d7d4f;
  --color-accent-soft:    rgba(45,125,79,.07);
  --color-on-accent:      #ffffff;
  /* 二维码静区：深浅色都必须白底，扫描器需要高对比留白*/
  --color-qr-bg:          #ffffff;

  --color-warning:        #a8690a;
  --color-info:           #2f6fb0;
  --color-violet:         #7b4bb8;
  --color-orange:         #b5601f;
  --color-danger:         #c0392b;


  /* 选中态：light 用反色*/
  --color-selection-bg:   #2d7d4f;
  --color-selection-fg:   #ffffff;

  --color-overlay:        rgba(28,28,26,.38);

  /* ---------- texture ----------*/
  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(60,70,50,.022) 0 1px, transparent 1px 4px);
  --texture-opacity: .9;

  /* ---------- shadow ----------*/
  --shadow-window:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.10);
  --shadow-drawer:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.14);
  --shadow-lightbox: 0 0 0 1px rgba(0,0,0,.06), 0 32px 80px rgba(28,28,26,.22);

  /* ---------- type ----------*/
  /* 中文 fallback；各平台系统中文，不引入像素/打包字体*/
  --font-cjk:  "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI",
               "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC",
               "Noto Sans SC", "WenQuanYi Micro Hei";
  --font-mono: "SF Mono", Menlo, Consolas, "Cascadia Code", "Courier New",
               var(--font-cjk), monospace;
  --font-ui:   -apple-system, BlinkMacSystemFont, "Segoe UI", var(--font-cjk),
               "Helvetica Neue", sans-serif;

  --text-xs:  10.5px;
  --text-sm:  12px;
  --text-md:  13px;
  --text-lg:  15px;
  --text-xl:  19px;
  --text-2xl: 28px;

  --leading-tight: 1.25;
  --leading-base:  1.55;

  /* ---------- space · 4 base ----------*/
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 28px;
  --space-7: 40px;

  /* ---------- radius ----------*/
  --radius-sm: 2px;
  --radius-md: 4px;
  --radius-lg: 8px;
  --radius-full: 999px;

  /* ---------- border ----------*/
  --border-w: 1px;

  /* ---------- motion ----------*/
  --dur-fast: 90ms;
  --dur-base: 140ms;
  --ease-out: cubic-bezier(.2,.9,.3,1);

  /* ---------- component contract ----------*/
  --row-h: 30px;
  --hdr-h: 26px;
  --sidebar-w: 210px;
  --pv-w: clamp(420px, 48vw, 920px);
  --pv-resizer-w: 6px;
  --topbar-h: 38px;
  --cmdbar-h: 38px;
  /* 等宽字体行盒内字形视觉中心偏低，顶栏整行文字共用的一次性补偿*/
  --topbar-text-shift: -1.5px;

  /* ---------- component sizes / layout  ----------*/
  --control-xs: 18px;
  --control-sm: 22px;
  --icon-btn: 24px;
  --pv-ctl: 30px;          /* 内嵌预览 dock 的无边框图标命中区*/
  --icon-xs: 16px;
  --icon-xxs: 16px;
  --icon-sm: 16px;
  --icon-lg: 44px;
  --icon-stroke: 1.7;
  --gap-icon: 12px;
  --hit: 32px;
  --row-h-mobile: 32px;
  /* 分页条即使没有内容也保留与其他页面一致的高度（编辑/分享等特殊视图）*/
  /* 所有底栏（dock / 列表分页 / 窗口 footer）统一 32px；按行盒推导退役*/
  --foot-h: 32px;
  /* 行号 gutter 宽度；页面按行数覆盖（组件局部变量，非设计令牌）*/
  --ln-w: 5ch;
  --dot-sm: 7px;
  --cbx-size: 14px;
  --cbx-hit: 32px;
  --cbx-mark: 10px;
  --cbx-dash-w: 8px;
  --cbx-dash-h: 1.5px;
  --col-pick: 38px;
  --col-icon: 22px;
  --col-type: 60px;
  --col-size: 76px;
  --col-time: 92px;
  --col-acts: 104px;
  --align-name: left;
  --align-num: center;
  --align-acts: right;
  --win-w: 1440px;
  --win-h: 88vh;
  --win-pad: 20px;
  --sheet-max: 72vh;
  --grid-min: 150px;
  --grid-min-mobile: 120px;
  --bp-mobile: 820px;
  --bp-wide: 1920px;
  --z-texture: 999;
  --z-mask: 70;
  --z-sheet: 76;
  --z-modal: 85;
  --z-toast: 1001;
  --z-sticky: 2;
  --focus-ring: 2px;
  --focus-offset: 2px;
}

/* ============ dark ============*/
[data-theme="dark"]{
  /* Haze dark：同一条混色公式，比例更低；fallback 为中性黑。*/
  --color-canvas:         #0b0c0b;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 6%, #0b0c0b);
  --color-surface:        #101210;
  --color-surface:        color-mix(in srgb, var(--color-accent) 5%, #111311);
  --color-surface-muted:  #0b0d0b;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 8%, #0b0d0b);
  --color-border:         #202520;
  --color-border:         color-mix(in srgb, var(--color-accent) 12%, #1f241f);
  --color-border-subtle:  #171a17;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 9%, #171a17);

  --color-text:           #d4d4d4;
  --color-text-secondary: #8f8f8f;
  --color-text-tertiary:  #626262;

  --color-accent:         #7ee787;
  --color-accent-soft:    rgba(126,231,135,.10);
  --color-on-accent:      #0a0c0a;
  --color-qr-bg:          #ffffff;

  --color-warning:        #ffb000;
  --color-info:           #79c0ff;
  --color-violet:         #d2a8ff;
  --color-orange:         #ffa657;
  --color-danger:         #ff7b72;


  /* 选中态：dark 用软底彩字*/
  --color-selection-bg:   rgba(126,231,135,.10);
  --color-selection-fg:   #7ee787;

  --color-overlay:        rgba(0,0,0,.62);

  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(0,0,0,.16) 0 1px, transparent 1px 3px);
  --texture-opacity: .35;

  --shadow-window:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.6);
  --shadow-drawer:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.65);
  --shadow-lightbox: 0 0 0 1px #000, 0 40px 100px rgba(0,0,0,.75);
}

/* ============ accent ============
   green 为默认（上面的 :root / dark）；blue/violet/teal/rose 只覆盖 5 个 accent
   token。底色由 base 的 color-mix 从 --color-accent 推导，不再逐色写 base。
   浅色用墨色（降饱和），深色提亮；对底与 on-accent 都要 ≥4.5。*/
[data-theme="light"][data-accent="blue"]{
  --color-accent:         #3a5bc7;
  --color-accent-soft:    rgba(58,91,199,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #3a5bc7;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="blue"]{
  --color-accent:         #8fa8ff;
  --color-accent-soft:    rgba(143,168,255,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(143,168,255,.10);
  --color-selection-fg:   #8fa8ff;
}

[data-theme="light"][data-accent="violet"]{
  --color-accent:         #7a4bc4;
  --color-accent-soft:    rgba(122,75,196,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #7a4bc4;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="violet"]{
  --color-accent:         #c9a6f0;
  --color-accent-soft:    rgba(201,166,240,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(201,166,240,.10);
  --color-selection-fg:   #c9a6f0;
}

[data-theme="light"][data-accent="teal"]{
  --color-accent:         #0e7490;
  --color-accent-soft:    rgba(14,116,144,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #0e7490;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="teal"]{
  --color-accent:         #5fd3c4;
  --color-accent-soft:    rgba(95,211,196,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(95,211,196,.10);
  --color-selection-fg:   #5fd3c4;
}

[data-theme="light"][data-accent="rose"]{
  --color-accent:         #a63d63;
  --color-accent-soft:    rgba(166,61,99,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #a63d63;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="rose"]{
  --color-accent:         #f08fa8;
  --color-accent-soft:    rgba(240,143,168,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(240,143,168,.10);
  --color-selection-fg:   #f08fa8;
}

/* ============================================================
    平铺皮肤：Paper（light）/ Tokyo Night（dark）
   ------------------------------------------------------------
   只覆盖底色/边框/文字层；accent 仍由现有 5 套 accent 控制。
   半径归零、纹理关闭，配合无窗口壳的方形 pane。
   ============================================================*/
html[data-theme="light"]{
  /* 用户截图确认暖色大面积来自 surface；canvas/surface 一并提白，muted/border 中性化。*/
  --color-canvas:         #ffffff;
  --color-surface:        #ffffff;
  --color-surface-muted:  #f4f4f1;
  --color-border:         #d0d0cb;
  --color-border-subtle:  #e3e3df;
  --color-text:           #242422;
  --color-text-secondary: #6b6b66;
  --color-text-tertiary:  #9a9a95;
  --color-overlay:        rgba(30,30,28,.28);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}
html[data-theme="dark"]{
  --color-canvas:         #14141b;
  --color-surface:        #1a1b26;
  --color-surface-muted:  #1f2335;
  --color-border:         #2f334d;
  --color-border-subtle:  #24283b;
  --color-text:           #c0caf5;
  --color-text-secondary: #9aa5ce;
  --color-text-tertiary:  #565f89;
  --color-overlay:        rgba(8,8,12,.58);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}

/* HTML 工具页基础，独立于主壳；只使用上面的 token*/
*,*::before,*::after{box-sizing:border-box}
html,body{margin:0}
body{font-family:var(--font-mono);font-size:var(--text-sm);line-height:var(--leading-base);background:var(--color-canvas);color:var(--color-text)}
a{color:var(--color-accent)}
button,input,select,textarea{font:inherit;color:inherit}
@media (prefers-color-scheme: dark){:root{
  /* Haze dark：同一条混色公式，比例更低；fallback 为中性黑。*/
  --color-canvas:         #0b0c0b;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 6%, #0b0c0b);
  --color-surface:        #101210;
  --color-surface:        color-mix(in srgb, var(--color-accent) 5%, #111311);
  --color-surface-muted:  #0b0d0b;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 8%, #0b0d0b);
  --color-border:         #202520;
  --color-border:         color-mix(in srgb, var(--color-accent) 12%, #1f241f);
  --color-border-subtle:  #171a17;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 9%, #171a17);

  --color-text:           #d4d4d4;
  --color-text-secondary: #8f8f8f;
  --color-text-tertiary:  #626262;

  --color-accent:         #7ee787;
  --color-accent-soft:    rgba(126,231,135,.10);
  --color-on-accent:      #0a0c0a;
  --color-qr-bg:          #ffffff;

  --color-warning:        #ffb000;
  --color-info:           #79c0ff;
  --color-violet:         #d2a8ff;
  --color-orange:         #ffa657;
  --color-danger:         #ff7b72;


  /* 选中态：dark 用软底彩字*/
  --color-selection-bg:   rgba(126,231,135,.10);
  --color-selection-fg:   #7ee787;

  --color-overlay:        rgba(0,0,0,.62);

  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(0,0,0,.16) 0 1px, transparent 1px 3px);
  --texture-opacity: .35;

  --shadow-window:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.6);
  --shadow-drawer:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.65);
  --shadow-lightbox: 0 0 0 1px #000, 0 40px 100px rgba(0,0,0,.75);
}}
"""


_SHARE_UNLOCK_TEMPLATE = _LOGIN_TEMPLATE
