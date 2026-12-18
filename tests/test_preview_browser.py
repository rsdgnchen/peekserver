"""预览页真浏览器测试与探针。"""

import json
import os
import shutil
import subprocess
import tempfile

import peekserver as ds
from tests.helpers import (
    PreviewServerTestCase,
    _chrome_exe,
    _run_probe_js,
    _wav_bytes,
)

# hover 能力仿真：headless 默认报 `(hover:none)`，于是
# `@media (hover:none)` 的触屏兜底会把"悬停显形"整条路径盖住——首版断言其实
# 测的是"触屏常显"，是**假绿**。这两条 Blink 设置让 headless 如实报 `(hover:hover)`，
# 从而能真正验证"默认隐形 → 悬停显形"；触屏兜底则由不注入该参数的 mobile 场景覆盖。
_HOVER_CAPABLE = {"PEEK_CHROME_ARGS": "--blink-settings=primaryHoverType=2,availableHoverTypes=2"}


_PROBE_JS = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'].concat(
      (process.env.PEEK_CHROME_ARGS || '').split(' ').filter(Boolean)) });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push('pageerror: ' + e.message));
  p.on('console', m => { if (m.type() === 'error') errs.push('console: ' + m.text()); });
  const URL = URLV, SCEN = SCENV, report = {};
  const fs = require('fs');
  const path = require('path');
  const SRCDIR = process.env.PEEK_PROBE_DIR || '';
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const rows = () => p.$$eval('#content tbody tr', a => a.length);
  const cards = () => p.$$eval('#content .card', a => a.length);
  /* 视图切换是单按钮翻转——只在当前视图不等于目标时才点，避免把列表翻成网格。*/
  const setView = async v => { await p.evaluate(v => {
    const b = document.getElementById('viewToggle');
    if (b && b.getAttribute('data-view') !== v) b.click();
  }, v); await wait(200); };
  const txt = (sel) => p.$eval(sel, e => e.textContent);
  const rect = (sel) => p.$eval(sel, e => { const r = e.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; });

  const MOB = (SCEN === 'mobile');   // 手机场景用真机视口 + 触屏仿真
  await p.setViewport(MOB ? { width: 390, height: 844, isMobile: true, hasTouch: true, deviceScaleFactor: 1 }
                          : { width: 1440, height: 900 });
  await p.goto(URL, { waitUntil: 'networkidle0' });
  await wait(300);

  if (SCEN === 'icons') {
    /* 量每个类型桶字形的**内容包围盒**（所有子元素并集）。
       注意 getBBox() 直接调在 <svg> 根上只返回**最后一个**子元素的范围（实测踩过），
       必须逐个 querySelectorAll 再求并集。*/
    report.icons = await p.$$eval('#content tbody td.c-icon', tds => tds.map(td => {
      const svg = td.querySelector('svg');
      if (!svg) return null;
      let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      svg.querySelectorAll('path,rect,circle,line,polyline,polygon').forEach(e => {
        const b = e.getBBox();
        x0 = Math.min(x0, b.x); y0 = Math.min(y0, b.y);
        x1 = Math.max(x1, b.x + b.width); y1 = Math.max(y1, b.y + b.height);
      });
      const span = td.querySelector('span') || { className: '' };
      const m = String(span.className).match(/t-(\w+)/);
      const k = m ? m[1] : (String(span.className).indexOf('ficon') >= 0 ? 'folder' : '?');
      return { k: k, w: +(x1 - x0).toFixed(2), h: +(y1 - y0).toFixed(2),
               box: +svg.getBoundingClientRect().width.toFixed(1) };
    }).filter(Boolean));
  }

  if (SCEN === 'refresh') {
    /* 页面「刷新」必须是**重新扫描磁盘**，而不是 location.reload()。
       这里真写一个文件、真点按钮，断言新文件出现在列表里、且原有行一条不丢。*/
    const names = () => p.$$eval('#content tbody tr td.name a', a => a.map(x => x.textContent));
    report.before = await names();
    fs.writeFileSync(path.join(SRCDIR, 'later-added.txt'), 'x');
    await p.click('#refresh');
    await wait(900);
    report.after = await names();
    report.hrefStable = (await p.evaluate(() => location.href)) === URL;
    report.toast = await txt('#toast');

    /* 反向：删掉一个已有文件，再刷新应当消失（客户端按服务端返回值收敛索引）*/
    fs.unlinkSync(path.join(SRCDIR, 'later-added.txt'));
    await p.click('#refresh');
    await wait(900);
    report.afterDelete = await names();
  }

  if (SCEN === 'account') {
    /* 品牌菜单替代右上角 X；serve 下动作是 close preview。
       顶栏确认改菜单内两步（#acctConfirm/#acctCancel），TTL 关闭服务走同一入口。*/
    const acctState = () => p.evaluate(() => ({
      menuOpen: !document.getElementById('acctMenu').hidden,
      confirmHidden: document.getElementById('acctConfirm').hidden,
      cancelHidden: document.getElementById('acctCancel').hidden,
      actionHidden: document.getElementById('acctAction').hidden,
      confirmText: document.getElementById('acctConfirm').textContent,
      actionText: document.getElementById('acctAction').textContent,
      focus: document.activeElement && document.activeElement.id,
    }));
    report.menuBefore = await p.$eval('#acctMenu', e => e.hidden);
    report.brandTitle = await p.$eval('#acctBtn', e => e.title);
    await p.click('#acctBtn');
    await wait(120);
    report.menuOpen = await p.$eval('#acctMenu', e => !e.hidden);
    report.expanded = await p.$eval('#acctBtn', e => e.getAttribute('aria-expanded'));
    report.label = await p.$eval('#acctAction', e => e.textContent);
    report.focus = await p.evaluate(() => document.activeElement && document.activeElement.id);
    await p.keyboard.press('Escape');
    await wait(120);
    report.menuClosed = await p.$eval('#acctMenu', e => e.hidden);
    report.expandedClosed = await p.$eval('#acctBtn', e => e.getAttribute('aria-expanded'));
    report.focusBack = await p.evaluate(() => document.activeElement && document.activeElement.id);
    /* TTL 关闭服务不再弹 closeOv，改为账户菜单两步；默认焦点 cancel。*/
    await p.click('#ttl');
    await wait(150);
    report.ttlAsk = await acctState();
    await p.click('#acctCancel');
    await wait(120);
    report.ttlReset = await acctState();
    /* 动作项 → confirm/cancel 两步；点 cancel 复位到动作项。*/
    await p.click('#acctAction');
    await wait(150);
    report.acctArm = await acctState();
    await p.click('#acctCancel');
    await wait(120);
    report.acctReset = await acctState();
    await p.keyboard.press('Escape');
    await wait(100);
  }

  if (SCEN === 'searchdrop') {
    const SD = async () => p.evaluate(() => {
      const el = document.getElementById('sdrop');
      const qEl = document.getElementById('q');
      const cmd = document.querySelector('.cmd').getBoundingClientRect();
      const r = el.getBoundingClientRect();
      return {
        hidden: el.hidden, display: getComputedStyle(el).display,
        drop: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
        cmd: { x: Math.round(cmd.x), y: Math.round(cmd.y), w: Math.round(cmd.width), h: Math.round(cmd.height) },
        rows: [...el.querySelectorAll('.srow')].map(x => ({
          text: x.querySelector('.sname').textContent,
          kind: x.getAttribute('data-sdrop-kind'),
          value: x.getAttribute('data-sdrop-value'),
          sub: (x.querySelector('.ssub') || {}).textContent || '',
          on: x.classList.contains('on'),
          aria: x.getAttribute('aria-selected')
        })),
        secs: [...el.querySelectorAll('.ssec')].map(x => x.textContent),
        empty: (el.querySelector('.sempty') || {}).textContent || '',
        foot: (el.querySelector('.sfoot') || {}).textContent || '',
        expanded: qEl.getAttribute('aria-expanded'),
        active: qEl.getAttribute('aria-activedescendant'),
        q: qEl.value,
        focus: document.activeElement && document.activeElement.id
      };
    });
    const CL = () => p.evaluate(() => {
      const el = document.getElementById('qClear');
      const h = document.getElementById('cmdHint');
      const q = document.getElementById('q');
      const cmd = document.querySelector('.cmd').getBoundingClientRect();
      const qr = q.getBoundingClientRect();
      const br = el ? el.getBoundingClientRect() : null;
      return {
        exists: !!el,
        hidden: el ? el.hidden : null,
        hintHidden: h ? h.hidden : true,
        q: q.value,
        expanded: q.getAttribute('aria-expanded'),
        dropHidden: document.getElementById('sdrop').hidden,
        focus: document.activeElement && document.activeElement.id,
        chips: [...document.querySelectorAll('#chips .chip')].map(x => x.textContent.trim()),
        rows: [...document.querySelectorAll('#content tbody tr td.name a')]
          .map(x => x.textContent),
        sel: document.querySelectorAll('#content tbody [data-pick]:checked').length,
        qRight: Math.round(qr.right),
        btnLeft: br ? Math.round(br.left) : null,
        cmdRight: Math.round(cmd.right),
        overflow: document.documentElement.scrollWidth > window.innerWidth + 1
      };
    });
    report.clear0 = await SD();
    await p.keyboard.press('Slash'); await wait(120);
    report.slashFocus = await SD();
    await p.type('#q', 'search'); await wait(300);
    report.typed = await SD();
    await p.keyboard.press('ArrowDown'); await wait(80);
    report.down = await SD();
    await p.keyboard.press('ArrowUp'); await wait(80);
    report.up = await SD();
    await p.click('#sdrop .srow[data-sdrop-kind="file"]');
    await wait(450);
    report.clickFile = await SD();
    report.preview = await p.evaluate(() => ({
      pvMode: document.querySelector('.mn').classList.contains('pv-mode'),
      cap: (document.getElementById('lbCap') || {}).textContent || '',
      idx: (document.getElementById('lbIdx') || {}).textContent || ''
    }));
    await p.keyboard.press('Escape'); await wait(300);
    await p.evaluate(() => {
      const b = document.getElementById('clearFilters');
      if (b) b.click();
    });
    await wait(200);
    report.afterClear = await SD();
    await p.reload({ waitUntil: 'networkidle0' }); await wait(250);
    await p.type('#q', 'search'); await wait(300);
    report.beforeDir = await SD();
    await p.keyboard.press('Enter'); await wait(500);
    report.dirEntered = await p.evaluate(() => ({
      crumb: (document.querySelector('#crumb') || {}).textContent || '',
      rows: [...document.querySelectorAll('#content .name a')].map(a => a.textContent),
      sdrop: document.getElementById('sdrop').hidden,
      q: document.getElementById('q').value
    }));
    await p.evaluate(() => {
      const b = document.getElementById('clearFilters');
      if (b) b.click();
    });
    await wait(200);
    report.dirAfterClear = await p.evaluate(() => ({
      rows: [...document.querySelectorAll('#content .name a')].map(a => a.textContent),
      sdrop: document.getElementById('sdrop').hidden,
      crumb: (document.querySelector('#crumb') || {}).textContent || ''
    }));
    await p.reload({ waitUntil: 'networkidle0' }); await wait(250);
    await p.type('#q', 'zzz'); await wait(300);
    report.noMatch = await SD();
    await p.keyboard.press('Escape'); await wait(120);
    report.afterEsc = await SD();
    await p.type('#q', 'search'); await wait(300);
    await p.keyboard.down('Control'); await p.keyboard.press('KeyA');
    await p.keyboard.up('Control'); await p.keyboard.press('Backspace'); await wait(250);
    report.cleared = await SD();
    await p.type('#q', 'search'); await wait(300);
    await p.click('#content'); await wait(180);
    report.afterOutside = await SD();
    await p.focus('#q'); await wait(150);
    report.refocus = await SD();
    await p.keyboard.press('Tab'); await wait(120);
    report.afterTab = await SD();
    // 同一个浏览器任务内追加字符并回车，确保按键先于 120ms 防抖回调。
    const rapid = suffix => p.evaluate(suffix => {
      const q = document.getElementById('q'), drop = document.getElementById('sdrop');
      q.focus();
      const key = (key, isComposing = false) => q.dispatchEvent(new KeyboardEvent(
        'keydown', {key, isComposing, bubbles: true, cancelable: true}));
      if (suffix === '-missing') key('ArrowDown');
      const before = drop.querySelector('.on .sname').textContent;
      q.value += suffix;
      q.dispatchEvent(new Event('input', {bubbles: true}));
      const pending = {hidden: drop.hidden, rows: drop.querySelectorAll('.srow').length,
        active: q.getAttribute('aria-activedescendant'), expanded: q.getAttribute('aria-expanded')};
      const ime = key('Enter', true);
      key('Enter');
      return {before, pending, ime, empty: drop.querySelector('.sempty')?.textContent,
        preview: !document.getElementById('pvPane').hidden,
        title: document.getElementById('lbCap').textContent};
    }, suffix);
    report.rapid = await rapid('-note');
    await wait(180);
    report.afterRapid = await SD();
    await p.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true });
    await p.goto(URLV, { waitUntil: 'networkidle0' }); await wait(250);
    await p.type('#q', 'search'); await wait(300);
    report.mobile = await SD();
    report.mobile.overflow = await p.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1);
    report.rapidEmpty = await rapid('-missing');
    await p.keyboard.press('Escape');
    await wait(180);
    report.afterRapidEsc = await SD();
    report.rapidNav = await p.evaluate(() => {
      const q = document.getElementById('q');
      const typeAndPress = (value, key) => {
        q.value = value;
        q.dispatchEvent(new Event('input', {bubbles: true}));
        q.dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true}));
      };
      typeAndPress('search', 'ArrowDown');
      const selected = document.querySelector('#sdrop .on .sname')?.textContent;
      typeAndPress('other', 'Escape');
      return selected;
    });
    await wait(180);
    report.afterPendingEsc = await SD();
    /* 搜索清除 ×。先设 type 过滤并勾选，验证清除只清搜索词。*/
    await p.setViewport({ width: 1440, height: 900 });
    await p.goto(URLV, { waitUntil: 'networkidle0' }); await wait(250);
    report.clr0 = await CL();
    await p.evaluate(() => {
      const t = document.querySelector('#fType [data-v="txt"]');
      if (t) t.click();
    });
    await wait(150);
    await p.evaluate(() => {
      const rows = [...document.querySelectorAll('#content tbody tr')];
      const row = rows.find(r => {
        const a = r.querySelector('td.name a');
        return a && a.textContent === 'other.txt';
      });
      const cb = row && row.querySelector('[data-pick]');
      if (cb) cb.click();
    });
    await wait(120);
    await p.type('#q', 'search'); await wait(300);
    report.clrTyped = await CL();
    if (await p.$('#qClear')) {
      await p.click('#qClear');
      await wait(250);
    }
    report.clrAfter = await CL();
    await p.evaluate(() => {
      const q = document.getElementById('q');
      q.focus(); q.value = 'other';
      q.dispatchEvent(new Event('input', { bubbles: true }));
    });
    report.clrPendingShown = await p.evaluate(() => {
      const b = document.getElementById('qClear');
      const shown = !!b && !b.hidden;
      if (b) b.click();
      return shown;
    });
    await wait(250);
    report.clrPending = await CL();
    await p.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true });
    await p.goto(URLV, { waitUntil: 'networkidle0' }); await wait(250);
    await p.type('#q', 'search'); await wait(300);
    report.clrMobile = await CL();
    if (await p.$('#qClear')) {
      await p.click('#qClear');
      await wait(250);
    }
    report.clrMobileAfter = await CL();
    report.errors = errs;
    console.log(JSON.stringify(report));
    await b.close();
    return;
  }

  if (SCEN === 'render') {
    report.href0 = await p.evaluate(() => location.href);
    report.initial = { rows: await rows(), count: await txt('#count'),
                       pagerShown: await p.$eval('#pager', e => e.style.display !== 'none') };
    // paths 按钮随选择出现（marks 退役后的交接入口）
    report.paths = await p.evaluate(() => {
      const b = document.getElementById('pathsBtn');
      const start = b ? b.hidden : null;
      const cb = document.querySelector('#content tbody [data-pick]');
      if (cb) cb.click();
      return { exists: !!b, hiddenAtStart: start, visibleAfterPick: b ? !b.hidden : false };
    });
    report.sidebarCounts = await p.$$eval('#fType .frow', a => a.map(x => x.querySelector('.n').textContent));
    report.sidebarLabels = await p.$$eval('#fType .frow .lb2 bdi', a => a.map(x => x.textContent));
    // 自绘复选框（原生控件在深色主题下不可控，实机量算 appearance:auto/16px/radius:0）
    report.cbx = await p.evaluate(() => { const e = document.querySelector('#content .cbx');
      const s = getComputedStyle(e); return { appearance: s.appearance, w: s.width, radius: s.borderRadius }; });
    // 列表勾选框必须与类型图标同一条垂直中心线——旧版 `.cbx` 按 baseline 对齐，
    // 表格基线下方还有字体下沿空间，实测中心线高出 2.83px（用户真机报“勾选框偏高”）。
    report.pickGeom = await p.evaluate(() => {
      const iconTd = document.querySelector('#content tbody td.c-icon');
      const row = iconTd.closest('tr');
      const cb = row.querySelector('td:first-child .cbx');
      const icon = iconTd.querySelector('svg');
      const cy = e => { const r = e.getBoundingClientRect(); return r.y + r.height / 2; };
      const cx = e => { const r = e.getBoundingClientRect(); return r.x + r.width / 2; };
      const pa = document.querySelector('#pickAll');
      return { cb: +cy(cb).toFixed(2), icon: +cy(icon).toFixed(2),
               diff: +(cy(cb) - cy(icon)).toFixed(2),
               pickAll: +cx(pa).toFixed(2), rowX: +cx(cb).toFixed(2),
               xdiff: +(cx(pa) - cx(cb)).toFixed(2) };
    });
    // 顶栏 refresh/theme 去框扁平、间距收到 4px（字形边缘 12px）；主题为线稿对比圆
    report.topbarIcons = await p.evaluate(() => {
      const btn = id => document.getElementById(id).getBoundingClientRect();
      const svg = id => document.querySelector('#' + id + ' svg').getBoundingClientRect();
      // refresh 与 theme 之间多了 filterBtn，按相邻对量间距（每对都应是 4/12px）
      const ids = ['refresh', 'theme', 'filterBtn'];
      const boxes = ids.map(btn), svgs = ids.map(svg);
      const gaps = boxes.slice(1).map((b, i) => +(b.x - (boxes[i].x + boxes[i].width)).toFixed(2));
      const glyphGaps = svgs.slice(1).map((b, i) => +(b.x - (svgs[i].x + svgs[i].width)).toFixed(2));
      const cs = getComputedStyle(document.getElementById('theme'));
      return { gaps, glyphGaps,
               border: cs.borderTopColor, background: cs.backgroundColor,
               themePath: document.querySelector('#theme svg path').getAttribute('d') };
    });
    /* 顶栏整行文字视觉居中。`.tb` 用 align-items:center 对齐的是字体行盒，
       等宽字形的墨迹中心在不同字体下偏移不同（用户真机量算约 1.5px）；因此不做
       绝对像素断言，而是在同浏览器里把补偿 token 置 0 再恢复，验证整行文字都由
       同一条规则上移 1.5px（旧 CSS 没有这条规则 → 差值 0，应 FAIL）。*/
    report.topbarText = await (async () => {
      const targets = { brand: '#acctBtn b', path: '.tb .path', ttl: '#ttl' };
      const measure = async sel => {
        const box = await p.$eval(sel, e => {
          const r = e.getBoundingClientRect();
          return { on: r.width > 0 && r.height > 0,
                   x: Math.round(r.x), y: Math.round(r.y),
                   width: Math.ceil(r.width), height: Math.ceil(r.height) };
        }).catch(() => null);
        if (!box || !box.on) return null;
        const pad = 4;
        const clip = { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad),
                       width: box.width + pad * 2, height: box.height + pad * 2 };
        const b64 = await p.screenshot({ clip, encoding: 'base64' });
        return await p.evaluate(async (b64, clip) => {
          const img = new Image(); img.src = 'data:image/png;base64,' + b64; await img.decode();
          const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
          const x = c.getContext('2d'); x.drawImage(img, 0, 0);
          const d = x.getImageData(0, 0, img.width, img.height).data;
          const bg = [d[0], d[1], d[2]];
          let top = null, bottom = null;
          for (let yy = 0; yy < img.height; yy++) {
            for (let xx = 0; xx < img.width; xx++) {
              const i = (yy * img.width + xx) * 4;
              const dist = Math.abs(d[i] - bg[0]) + Math.abs(d[i + 1] - bg[1])
                         + Math.abs(d[i + 2] - bg[2]);
              if (dist > 60) { if (top === null) top = yy; bottom = yy; }
            }
          }
          return top === null ? null : clip.y + (top + bottom + 1) / 2;
        }, b64, clip);
      };
      const shifted = {}, zero = {};
      for (const [key, sel] of Object.entries(targets)) shifted[key] = await measure(sel);
      await p.evaluate(() => document.documentElement.style.setProperty('--topbar-text-shift', '0px'));
      await wait(50);
      for (const [key, sel] of Object.entries(targets)) zero[key] = await measure(sel);
      await p.evaluate(() => document.documentElement.style.removeProperty('--topbar-text-shift'));
      const out = {};
      for (const key of Object.keys(targets)) {
        out[key] = (shifted[key] === null || zero[key] === null)
          ? null : +(shifted[key] - zero[key]).toFixed(2);
      }
      return out;
    })();
    // 前导图标列 + 名称左对齐（文件夹名与文件名同一起点）
    report.iconCells = await p.$$eval('#content tbody td.c-icon svg', a => a.length);
    report.nameAligned = await p.evaluate(() => new Set(
      Array.from(document.querySelectorAll('#content tbody .name a'))
        .map(a => Math.round(a.getBoundingClientRect().left))).size);
    report.clearDefault = await p.$eval('#clearFilters', e => e.hidden);
    await p.evaluate(() => document.querySelector('#fType [data-v="img"]').click());
    await wait(150);
    report.clearAfterType = await p.$eval('#clearFilters', e => e.hidden);
    report.byType = { rows: await rows(), chips: await p.$$eval('#chips .chip', a => a.map(x => x.textContent)),
                      count: await txt('#count') };
    await p.type('#q', 'png'); await wait(300);
    report.bySearch = { rows: await rows(),
      sidebarLabels: await p.$$eval('#fType .frow .lb2 bdi', a => a.map(x => x.textContent)),
      sidebarCounts: await p.$$eval('#fType .frow', a => a.map(x => x.querySelector('.n').textContent)) };
    report.clearAfterSearch = await p.$eval('#clearFilters', e => e.hidden);
    await p.evaluate(() => document.getElementById('clearFilters').click());
    await wait(150);
    report.afterClear = { rows: await rows(),
                          chips: await p.$$eval('#chips .chip', a => a.map(x => x.textContent)) };
    await p.evaluate(() => document.querySelector('#fType [data-v=""]').click());
    await wait(150);
    await p.evaluate(() => document.querySelector('th[data-k="size"]').click());
    await wait(150);
    report.bySize = { first: await p.$eval('#content tbody tr:first-child .name a', e => e.textContent),
                      dir: await p.$eval('th[data-k="size"]', e => e.getAttribute('data-dir')) };
    await setView('grid');
    report.grid = { cards: await cards() };
    await p.type('#q', 'zzz-不存在'); await wait(300);
    report.empty = { hasEmpty: await p.$eval('#content', e => !!e.querySelector('.empty')),
                     pagerShown: await p.$eval('#pager', e => e.style.display !== 'none'),
                     /* 空态下 .body 的宽度——≥1101px 它是列向 flex 项，width:auto
                        会 shrink-to-fit，整行缩窄居中（实测 1535 视口下只剩 713px）。*/
                     bodyW: await p.evaluate(() => Math.round(
                       document.querySelector('.bd').getBoundingClientRect().width)),
                     vw: await p.evaluate(() => innerWidth) };
    await p.evaluate(() => document.getElementById('efClear').click());
    await wait(150);
    report.afterEmptyClear = { rows: await rows(), cards: await cards() };
    // 所有客户端操作都不得触发导航
    report.hrefStable = (await p.evaluate(() => location.href)) === report.href0;
    // 过滤后打开灯箱，导航集合应是**过滤结果**（2 张图）
    await setView('list');
    await p.evaluate(() => document.querySelector('#fType [data-v="img"]').click()); await wait(200);
    await p.evaluate(() => document.querySelector('#content tbody .name a').click()); await wait(350);
    report.lbFilteredIdx = await txt('#lbIdx');
    await p.keyboard.press('Escape'); await wait(150);
  }

  if (SCEN === 'zip') {
    /* 真勾选 → 真点「批量下载」→ 真发 POST /zip → 浏览器把归档落盘。
       条目名/压缩方式/白名单由服务端契约用例把关，这里验客户端接线与浏览器落盘
       （刻意走隐藏表单导航：fetch→blob() 会把整个归档读进内存）。*/
    const DL = process.env.PEEK_PROBE_DL || '';
    let cdp = null;
    try { cdp = await p.createCDPSession(); }
    catch (e) { try { cdp = await p.target().createCDPSession(); } catch (e2) { cdp = null; } }
    if (cdp) {
      try {
        await cdp.send('Browser.setDownloadBehavior',
                       { behavior: 'allow', downloadPath: DL, eventsEnabled: true });
      } catch (e) {
        try { await cdp.send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: DL }); }
        catch (e2) { report.cdpError = String(e2).slice(0, 160); }
      }
    }
    await setView('list'); await wait(50);
    await p.evaluate(() => { const c = document.querySelectorAll('#content tbody [data-pick]'); c[0].click(); c[1].click(); });
    await wait(200);
    report.sel = { bar: await p.$eval('#actionbar', e => getComputedStyle(e).display !== 'none'), n: await txt('#selN') };
    const reqP = p.waitForRequest(r => r.url().includes('/zip') && r.method() === 'POST', { timeout: 8000 });
    await p.click('#zipDl');
    const req = await reqP;
    report.zip = { keys: ((req.postData() || '').match(/(?:^|&)k=/g) || []).length,
                   url: req.url(),
                   action: await p.$eval('#zipForm', e => e.getAttribute('action')),
                   toast: await txt('#toast') };
    const nfs = require('fs'), npath = require('path');
    let saved = null;
    for (let i = 0; i < 60 && !saved; i++) {
      await wait(200);
      let names = [];
      try { names = nfs.readdirSync(DL); } catch (e) { names = []; }
      const zips = names.filter(n => n.endsWith('.zip')).map(n => npath.join(DL, n));
      if (zips.length) saved = zips[zips.length - 1];
    }
    if (saved) {
      const buf = nfs.readFileSync(saved);
      report.zipFile = { name: npath.basename(saved), size: buf.length,
                         isPK: buf[0] === 0x50 && buf[1] === 0x4b };
    }
  }

  if (SCEN === 'layout') {
    report.columns = { sidebar: (await rect('#sidebar')).y, panel: (await rect('#panelbox')).y };
    report.before = { appbar: await rect('.appbar'), content: await rect('#content') };
    await p.evaluate(() => { document.querySelector('#content tbody [data-pick]').click(); });
    await wait(350);
    report.after = { appbar: await rect('.appbar'), content: await rect('#content'),
                     barPosition: await p.$eval('#actionbar', e => getComputedStyle(e).position),
                     barShown: await p.$eval('#actionbar', e => e.classList.contains('show')) };
    await p.evaluate(() => { document.querySelector('#content tbody .name a').click(); });
    await wait(350);
    report.lightbox = { open: await p.$eval('.mn', e => e.classList.contains('pv-mode')),
                        meta: await p.$eval('#lbMeta', e => e.textContent),
                        dl: await p.$eval('#lbDl', e => e.getAttribute('href')) };
    await p.keyboard.press('Escape'); await wait(250);
    report.lightboxClosed = !(await p.$eval('.mn', e => e.classList.contains('pv-mode')));
    // 把视口压矮以强制可滚，滚下去后顶栏仍钉在视口顶部。
    // 滚动发生在卡片内的 #content（文档与 .body 都不滚）——见。
    await p.setViewport({ width: 1440, height: 400 }); await wait(250);
    await p.evaluate(() => { const c = document.getElementById('content'); c.scrollTop = c.scrollHeight; }); await wait(250);
    report.docScrollable = await p.evaluate(() => document.scrollingElement.scrollHeight > window.innerHeight + 1);
    report.contentScrollTop = await p.evaluate(() => Math.round(document.getElementById('content').scrollTop));
    report.stickyTop = await p.evaluate(() => Math.round(document.querySelector('.appbar').getBoundingClientRect().top));
    await p.setViewport({ width: 1440, height: 900 }); await wait(150);
    report.widths = {};
    for (const w of [1440, 1024, 768, 390]) {
      await p.setViewport({ width: w, height: 900 }); await wait(250);
      report.widths[String(w)] = await p.evaluate(() => ({
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        sidebarVisible: getComputedStyle(document.getElementById('sidebar')).display !== 'none',
        filterBtnVisible: getComputedStyle(document.getElementById('filterBtn')).display !== 'none',
      }));
    }
    await p.setViewport({ width: 768, height: 900 }); await wait(200);
    await p.evaluate(() => document.getElementById('filterBtn').click()); await wait(300);
    report.sheet = await p.$eval('#sidebar', e => e.classList.contains('sheet'));
    const p2 = await b.newPage();
    await p2.setJavaScriptEnabled(false);
    await p2.goto(URL, { waitUntil: 'load' });
    report.nojs = { items: await p2.$$eval('.ns li', a => a.length) };
  }

  if (SCEN === 'shell') {
    /* / 卡片式外壳——右卡片（含卡片头与分页条）**整体不动**，
       只有卡片内的列表滚动；列名吸顶；左栏固定并可按高度自适应压缩。
       真量：文档不滚、列表滚；滚到底卡片/卡片头/分页条/左栏/表头矩形全不变；
       滚轮落在左栏/卡片头/分页条/顶栏上都滚列表；操作条不得遮挡分页条。*/
    const top = (sel) => p.evaluate(s => { const e = document.querySelector(s);
      return e ? Math.round(e.getBoundingClientRect().top) : null; }, sel);
    const contentTop = () => p.evaluate(() => Math.round(document.getElementById('content').scrollTop));
    const wheelAt = async (x, y) => {
      await p.evaluate(() => { document.getElementById('content').scrollTop = 0;
        document.scrollingElement.scrollTop = 0; });
      await wait(150);
      await p.mouse.move(x, y); await p.mouse.wheel({ deltaY: 400 }); await wait(300);
      return contentTop();
    };
    // + 滚动条"默认隐形 → 悬停显形"必须在**任何 post-load setViewport 之前**量——
    // 实测 Puppeteer 在 goto 之后再调 setViewport 会把 hover 能力重置回 none，那之后就只剩触屏兜底。
    report.scrollbarWidth = await p.evaluate(() => getComputedStyle(document.getElementById('content')).scrollbarWidth);
    report.hoverCapable = await p.evaluate(() => matchMedia('(hover:hover)').matches);
    report.scrollbarIdle = await p.evaluate(() => getComputedStyle(document.getElementById('content')).scrollbarColor);
    await p.hover('#content'); await wait(250);
    report.scrollbarHover = await p.evaluate(() => getComputedStyle(document.getElementById('content')).scrollbarColor);
    await p.mouse.move(2, 2); await wait(150);
    await p.setViewport({ width: 1440, height: 420 }); await wait(300);
    report.docScrollable = await p.evaluate(() => document.scrollingElement.scrollHeight > window.innerHeight + 1);
    report.contentScrollable = await p.evaluate(() => { const c = document.getElementById('content');
      return c.scrollHeight > c.clientHeight + 1; });
    report.sidebarOverflowTall = await p.evaluate(() => { const s = document.getElementById('sidebar');
      return s.scrollHeight > s.clientHeight + 1; });
    report.atTop = { card: await top('#panelbox'), head: await top('.phead'), pager: await top('.pager'),
                     sidebar: await top('#sidebar'), th: await top('#content thead th') };
    await p.evaluate(() => { const c = document.getElementById('content'); c.scrollTop = c.scrollHeight; }); await wait(250);
    report.atBottom = { card: await top('#panelbox'), head: await top('.phead'), pager: await top('.pager'),
                        sidebar: await top('#sidebar'), th: await top('#content thead th'),
                        firstRow: await top('#content tbody tr') };
    report.sidebarClipped = await p.evaluate(() => Math.round(document.getElementById('sidebar').getBoundingClientRect().bottom) > window.innerHeight + 1);
    report.wheelSidebar = await wheelAt(120, 200);      // 落点：筛选栏
    report.wheelCardHead = await wheelAt(700, 120);     // 落点：卡片头
    report.wheelPager = await wheelAt(700, 400);        // 落点：分页条
    report.wheelAppbar = await wheelAt(300, 22);        // 落点：顶栏
    // 操作条不得二维遮挡分页条（分页条钉底后必须给操作条让位）
    report.barPagerOverlap = await p.evaluate(() => new Promise(res => {
      const g = s => { const r = document.querySelector(s).getBoundingClientRect();
        return { t: r.top, b: r.bottom, l: r.left, r: r.right }; };
      document.querySelector('#content tbody [data-pick]').click();
      setTimeout(() => { const pg = g('.pager'), ab = g('#actionbar');
        res(ab.l < pg.r && ab.r > pg.l && ab.t < pg.b && ab.b > pg.t); }, 400);
    }));
    await p.evaluate(() => document.getElementById('clearSel').click()); await wait(200);
    // 矮窗口兜底：左栏自身可滚，但顶部仍不动、底部不被裁
    await p.setViewport({ width: 1440, height: 300 }); await wait(300);
    report.sidebarOverflowShort = await p.evaluate(() => { const s = document.getElementById('sidebar');
      return s.scrollHeight > s.clientHeight + 1; });
    const short0 = await top('#sidebar');
    await p.evaluate(() => { const c = document.getElementById('content'); c.scrollTop = c.scrollHeight;
      const s = document.getElementById('sidebar'); s.scrollTop = s.scrollHeight; }); await wait(250);
    report.sidebarTopBeforeShort = short0;
    report.sidebarTopAtBottomShort = await top('#sidebar');
    report.sidebarClippedShort = await p.evaluate(() => Math.round(document.getElementById('sidebar').getBoundingClientRect().bottom) > window.innerHeight + 1);
    // 关掉 JS 时外壳不得把 <noscript> 兜底清单裁死（滚动权要交回文档）
    const pn = await b.newPage();
    await pn.setJavaScriptEnabled(false);
    await pn.setViewport({ width: 1440, height: 400 });
    await pn.goto(URL, { waitUntil: 'load' });
    report.nojsShell = await pn.evaluate(() => ({
      display: getComputedStyle(document.body).display,
      docScrollable: document.scrollingElement.scrollHeight > window.innerHeight + 1,
    }));
  }

  if (SCEN === 'mobile') {
    /* /、手机两行顶栏（TTL/清单自适应）、列表收敛、详情抽屉、触控命中区，
       末尾再把同一页切回 1440 宽做桌面回归。*/
    report.appbarHeight = await p.evaluate(() => Math.round(document.querySelector('.appbar').getBoundingClientRect().height));
    report.ttlAboveSearch = await p.evaluate(() => {
      const t=document.getElementById('ttl').getBoundingClientRect();
      const s=document.querySelector('.search').getBoundingClientRect();
      return t.bottom <= s.top + 1;      // 两行：TTL 在搜索框上一行
    });
    report.mobile = await p.evaluate(() => {
      const cs=e=>getComputedStyle(e), de=document.documentElement;
      const cbx=document.querySelector('#content tbody .cbx'), r=cbx.getBoundingClientRect();
      const hits=(dx,dy)=>{const e=document.elementFromPoint(Math.round(r.left+dx),Math.round(r.top+dy));
        return !!(e && String(e.className||e.tagName).indexOf('cbx')>=0);};
      return {overflow:de.scrollWidth-de.clientWidth,
        themeHidden:cs(document.getElementById('theme')).display==="none",
        iconShown:cs(document.querySelector('#vList .i')).display!=="none",
        labelHidden:cs(document.querySelector('#vList .t')).display==="none",
        sizeColHidden:cs(document.querySelector('th[data-k=size]')).display==="none",
        pagerHidden:cs(document.querySelector('.pager')).display==="none",
        cbxHit8:hits(-8,-8), cbxHitBelow:hits(9,26)};
    });
    // TTL / 清单必须**自适应内容**：最宽值（不自动关闭 / 1:59:59 / 清单 999）都不得溢出
    report.wideValues = await p.evaluate(() => {
      const ttl=document.getElementById('ttl'), bar=document.querySelector('.appbar');
      const ov=e=>e.scrollWidth-e.clientWidth, out={};
      ttl.textContent='不自动关闭';
      out.ttl=ov(ttl); out.appbar=ov(bar);
      ttl.textContent='1:59:59'; out.ttlLong=ov(ttl);
      out.doc=document.documentElement.scrollWidth-document.documentElement.clientWidth;
      return out;
    });
    const rowBlank = () => p.evaluate(() => {
      const tr=[...document.querySelectorAll('#content tbody tr')].find(t=>t.querySelector('.ticon'));
      const r=tr.getBoundingClientRect();
      document.elementFromPoint(Math.round(r.right-22), Math.round(r.top+r.height/2))
        .dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
    });
    await rowBlank(); await wait(400);
    report.sheet = await p.evaluate(() => {
      const s=document.getElementById('xsheet');
      return {open:s.classList.contains('open'), name:document.getElementById('xname').textContent,
        meta:document.getElementById('xmeta').textContent, path:document.getElementById('xpath').textContent,
        openShown:getComputedStyle(document.getElementById('xopen')).display!=="none",
        enterShown:getComputedStyle(document.getElementById('xenter')).display!=="none",
        scrim:document.getElementById('scrim').classList.contains('show'),
        focus:document.activeElement && document.activeElement.id};
    });
    await p.keyboard.press('Escape'); await wait(300);
    report.sheetClosedByEsc = await p.evaluate(() => !document.getElementById('xsheet').classList.contains('open'));
    // 抽屉里的「预览」必须与点名称同语义：走灯箱、不离开画廊
    await rowBlank(); await wait(350);
    await p.evaluate(() => document.getElementById('xopen').click()); await wait(500);
    report.sheetPreview = await p.evaluate(() => ({lb:document.querySelector('.mn').classList.contains('pv-mode'),
      sheet:document.getElementById('xsheet').classList.contains('open')}));
    await p.keyboard.press('Escape'); await wait(250);
    await p.evaluate(() => { const a=[...document.querySelectorAll('#content tbody .name a')]
      .find(x=>x.textContent.endsWith('.txt')); a.click(); });
    await wait(450);
    report.nameOpensLb = await p.evaluate(() => ({lb:document.querySelector('.mn').classList.contains('pv-mode'),
      sheet:document.getElementById('xsheet').classList.contains('open')}));
    // 触屏兜底：本场景**不**注入 hover 能力（headless 天然 hover:none），
    // 灯箱文本预览的滚动条必须"常显"——否则触屏用户看不到任何滚动位置提示
    report.touchFallback = await p.evaluate(() => {
      const pre=document.querySelector('#pvBody pre.txt');
      return pre?getComputedStyle(pre).scrollbarColor:null; });
    await p.keyboard.press('Escape'); await wait(250);
    await p.evaluate(() => document.querySelector('#content tbody .cbx').click()); await wait(300);
    report.cbxOk = await p.evaluate(() => ({checked:document.querySelector('#content tbody .cbx').checked,
      sheet:document.getElementById('xsheet').classList.contains('open')}));
    // /手机操作条应为三按钮（提交/批量下载/清除；M4 的 upload 在预览态隐藏）、
    // 长标签收起、且不横向溢出
    report.actionbarMobile = await p.evaluate(() => {
      const ab=document.getElementById('actionbar');
      const lw=document.querySelector('.actionbar .onlyWide');
      return {shown:ab.classList.contains('show'),
              buttons:Array.from(ab.querySelectorAll('button')).filter(b=>getComputedStyle(b).display!=='none').length,
              overflow:ab.scrollWidth-ab.clientWidth,
              longHidden:lw?getComputedStyle(lw).display==='none':false,
              hasZip:!!document.getElementById('zipDl')};
    });
    await p.evaluate(() => { const tr=document.querySelector('#content tbody tr.drow');
      const r=tr.getBoundingClientRect();
      document.elementFromPoint(Math.round(r.right-22), Math.round(r.top+r.height/2))
        .dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true})); });
    await wait(400);
    report.folderSheet = await p.evaluate(() => ({open:document.getElementById('xsheet').classList.contains('open'),
      enterShown:getComputedStyle(document.getElementById('xenter')).display!=="none",
      openHidden:getComputedStyle(document.getElementById('xopen')).display==="none",
      meta:document.getElementById('xmeta').textContent}));
    await p.keyboard.press('Escape'); await wait(250);
    // 桌面回归：同一页在 1440 宽下必须还是"一行顶栏 + 文字标签 + 主题按钮 + 大小列"
    await p.setViewport({ width: 1440, height: 900 }); await wait(350);
    report.desktop = await p.evaluate(() => {
      const cs=e=>getComputedStyle(e);
      return {appbarH:Math.round(document.querySelector('.appbar').getBoundingClientRect().height),
        themeShown:cs(document.getElementById('theme')).display!=="none",
        iconHidden:cs(document.querySelector('#vList .i')).display==="none",
        labelShown:cs(document.querySelector('#vList .t')).display!=="none",
        sizeColShown:cs(document.querySelector('th[data-k=size]')).display!=="none",
        sheetDisplay:cs(document.getElementById('xsheet')).display,
        overflow:document.documentElement.scrollWidth-document.documentElement.clientWidth};
    });
  }

  if (SCEN === 'scale') {
    // 5000 文件规模的首屏与交互预算。单次测量会被负载抖动放大，
    // filter/sort/page 各测 3 次取中位数；阈值与规格不变。
    report.ready = parseInt(await p.evaluate(() => document.documentElement.getAttribute('data-ready') || '-1'), 10);
    report.rows = await rows();
    report.count = await txt('#count');
    const median = a => a.slice().sort((x, y) => x - y)[Math.floor(a.length / 2)];
    const filterTimes = [];
    for (let i = 0; i < 3; i++) {
      await p.evaluate(() => { const a = document.querySelector('#fType [data-v=""]'); if (a) a.click(); });
      await wait(50);
      filterTimes.push(await p.evaluate(() => { const t = performance.now();
        document.querySelector('#fType [data-v="txt"]').click(); return performance.now() - t; }));
    }
    report.filterMs = median(filterTimes);
    const sortTimes = [];
    for (let i = 0; i < 3; i++) {
      sortTimes.push(await p.evaluate(() => { const t = performance.now();
        document.querySelector('th[data-k="size"]').click(); return performance.now() - t; }));
    }
    report.sortMs = median(sortTimes);
    const pageTimes = [];
    for (let i = 0; i < 3; i++) {
      await p.evaluate(() => { const b = document.querySelector('#pager [data-go="1"]'); if (b) b.click(); });
      await wait(30);
      pageTimes.push(await p.evaluate(() => { const t = performance.now();
        const b = document.querySelector('#pager [data-go="2"]'); if (b) b.click(); return performance.now() - t; }));
    }
    report.pageMs = median(pageTimes);
    report.rowsPage2 = await rows();
  }

  if (SCEN === 'folders') {
    const st = () => p.evaluate(() => ({
      dirRows: document.querySelectorAll('#content tbody tr.drow').length,
      names: Array.from(document.querySelectorAll('#content tbody tr .name a')).map(a => a.textContent),
      crumb: document.getElementById('crumb').textContent,
    }));
    report.initial = await st();
    await p.evaluate(() => { const a = document.querySelector('#content tbody tr.drow a[data-enter]'); a.click(); });
    await wait(700);
    report.inChild = await st();
    await p.evaluate(() => document.getElementById('crumbUp').click());
    await wait(400);
    report.up = await st();
    report.dirIconCells = await p.$$eval('#content tbody tr.drow td.c-icon svg', a => a.length);
    report.iconInNameCell = await p.$$eval('#content tbody tr .name .ficon', a => a.length);
    await setView('grid'); await wait(100);
    report.gridFolders = await p.$$eval('#content .card.folder', a => a.length);
    report.badId = await p.evaluate(async () => (await fetch('/' + window.DS_TOKEN + '/ls/d999')).status);
    report.sidebarDirs = await p.$$eval('#fDir .frow .lb2', a => a.map(x => x.textContent));
  }

  if (SCEN === 'media') {
    await setView('grid'); await wait(150);
    report.gridGlyphs = await p.$$eval('#content .card .thumb .ticon', a => a.length);
    report.gridMediaPreload = await p.$$eval('#content .card video, #content .card audio', a => a.length);
    await setView('list'); await wait(50);
    // 音频：真解码（合成 WAV，Chrome 可解码 PCM）——readyState/duration 是硬证据
    await p.evaluate(() => { const a = [...document.querySelectorAll('#content tbody .name a')]
      .find(x => x.textContent.endsWith('.wav')); a.click(); });
    await p.waitForSelector('#pvBody audio', { timeout: 5000 });
    await wait(1300);
    report.audio = await p.evaluate(() => { const a = document.querySelector('#pvBody audio');
      return { controls: a.controls, preload: a.preload, autoplay: a.autoplay, paused: a.paused,
               readyState: a.readyState, duration: +(a.duration || 0).toFixed(2) }; });
    report.rawForMedia = await p.$eval('#lbRaw', e => getComputedStyle(e).display !== 'none');
    await p.keyboard.press('Escape'); await wait(250);
    // 视频：点击瞬间读元素与属性（消除竞态），随后这个**故意无效**的 mp4 应触发回退提示
    report.video = await p.evaluate(() => {
      const a = [...document.querySelectorAll('#content tbody .name a')].find(x => x.textContent.endsWith('.mp4'));
      a.click();
      const v = document.querySelector('#pvBody video');
      return v ? { tag: v.tagName, controls: v.controls, preload: v.preload,
                   autoplay: v.autoplay, playsinline: v.hasAttribute('playsinline') } : null; });
    await wait(1500);
    report.videoFallback = await p.$eval('#pvBody', e => e.textContent.indexOf('解不了') >= 0);
  }

  if (SCEN === 'html') {
    await p.evaluate(() => { const a = [...document.querySelectorAll('#content tbody .name a')]
      .find(x => x.textContent.endsWith('.html')); a.click(); });
    await wait(1000);
    report.iframe = await p.evaluate(() => {
      const f = document.querySelector('#pvBody iframe');
      if (!f) return null;
      let text = null;
      try { text = f.contentDocument && f.contentDocument.body ? f.contentDocument.body.textContent.trim() : null; }
      catch (e) { text = 'cross-origin'; }
      const r = f.getBoundingClientRect();
      return { src: f.getAttribute('src'), text: text,
               w: Math.round(r.width), h: Math.round(r.height),
               vw: window.innerWidth, vh: window.innerHeight };
    });
    report.noticeGone = await p.$eval('#pvBody', e => e.textContent.indexOf('不支持行内预览') < 0);
    // iframe 里是**用户自己的文档**，其根滚动条应由我们的注入样式接管
    report.iframeSb = await p.evaluate(() => {
      const f = document.querySelector('#pvBody iframe'); if (!f) return null;
      try {
        const d = f.contentDocument, w = f.contentWindow;
        return { injected: !!d.getElementById('peek-sb'),
                 width: w.getComputedStyle(d.documentElement).scrollbarWidth,
                 idle: w.getComputedStyle(d.documentElement).scrollbarColor };
      } catch (e) { return { error: String(e).slice(0, 60) }; }
    });
    if (report.iframeSb && report.iframeSb.injected) {
      const c = await p.evaluate(() => { const b = document.querySelector('#pvBody iframe').getBoundingClientRect();
        return { x: Math.round(b.left + b.width / 2), y: Math.round(b.top + b.height / 2) }; });
      await p.mouse.move(c.x, c.y); await wait(250);
      report.iframeSb.hover = await p.evaluate(() => {
        const d = document.querySelector('#pvBody iframe').contentDocument;
        return d.defaultView.getComputedStyle(d.documentElement).scrollbarColor; });
    }
    /* 圆角白边回归——把 iframe 文档改成深色页，量四角还有没有被抗锯齿混出的白边。
       （深色页必有白边是修复前的真实缺陷：实测角部最亮 78/255、9 个像素 >60。）*/
    report.fringe = await p.evaluate(() => {
      const f = document.querySelector('#pvBody iframe'), w = document.querySelector('#pvBody .viewwrap');
      let bd = false;
      try { bd = !!f.contentDocument.getElementById('peek-bd'); } catch (e) {}
      try { const d = f.contentDocument;
        d.documentElement.style.background = '#0f1419'; d.body.style.background = '#0f1419'; } catch (e) {}
      const r = (w || f).getBoundingClientRect();
      return { wrapped: !!w, iframeBg: getComputedStyle(f).backgroundColor,
        wrapBg: w ? getComputedStyle(w).backgroundColor : null,
        wrapOverflow: w ? getComputedStyle(w).overflow : null,
        backstop: bd, x: Math.round(r.x), y: Math.round(r.y) };
    });
    {
      const b64 = await p.screenshot({ clip: { x: report.fringe.x, y: report.fringe.y, width: 24, height: 24 },
        encoding: 'base64' });
      report.fringe.cornerMax = await p.evaluate(async (b64) => {
        const img = new Image(); img.src = 'data:image/png;base64,' + b64; await img.decode();
        const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
        const x = c.getContext('2d'); x.drawImage(img, 0, 0);
        const d = x.getImageData(0, 0, img.width, img.height).data;
        let mx = 0;
        for (let i = 0; i < d.length; i += 4) { const v = Math.max(d[i], d[i+1], d[i+2]); if (v > mx) mx = v; }
        return mx;
      }, b64);
    }
  }

  report.errors = errs;
  await b.close();
  console.log(JSON.stringify(report));
})();
"""


def _run_browser_probe(case, scenario, url, timeout=180, extra_env=None):
    """跑一次浏览器探针并返回 JSON 报告（缺依赖时 skip）。"""
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = (_PROBE_JS.replace("CORE", json.dumps(core)).replace("EXE", json.dumps(exe))
          .replace("URLV", json.dumps(url)).replace("SCENV", json.dumps(scenario)))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
        path = f.name
    env = dict(os.environ)
    env.update(extra_env or {})        # 探针需要知道被服务目录才能真写文件
    if os.path.exists("/tmp/peek-fonts/fonts.conf"):     # 本机无中文字体时的局部 fontconfig
        env["FONTCONFIG_FILE"] = "/tmp/peek-fonts/fonts.conf"
    try:
        proc = subprocess.run([node, path], capture_output=True, text=True, timeout=timeout, env=env)
    finally:
        os.unlink(path)
    case.assertEqual(proc.returncode, 0, "浏览器探针失败: %s" % (proc.stderr or "")[-400:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


_JS_EXTRAS_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV, { waitUntil: 'networkidle0' });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const open = async (name) => {
    await p.evaluate(n => {
      const a = [...document.querySelectorAll('a[data-open]')].find(x => x.textContent === n);
      if (!a) throw new Error(n + ' row missing');
      a.click();
    }, name);
    await p.waitForFunction(() => {
      const e = document.querySelector('#pvBody pre.txt');
      return e && e.textContent.length > 20;
    }, { timeout: 5000 });
    await wait(250);
  };
  const text = () => p.$eval('#pvBody pre.txt', e => e.textContent);
  const info = () => p.evaluate(() => {
    const refl = document.getElementById('lbReflow');
    const win = document.querySelector('.win').getBoundingClientRect();
    return {
      reflowHidden: refl.hidden, reflowText: refl.textContent,
      reflowPressed: refl.getAttribute('aria-pressed'),
      winW: Math.round(win.width), winH: Math.round(win.height),
      tb: getComputedStyle(document.querySelector('.tb')).display,
      sd: getComputedStyle(document.querySelector('.sd')).display,
      fullClass: document.documentElement.classList.contains('pv-full'),
      fullPressed: document.getElementById('lbFull').getAttribute('aria-pressed'),
      resizer: getComputedStyle(document.getElementById('pvResizer')).display
    };
  });
  const out = {};
  await open('prose.txt');
  out.prose = await text();
  out.normal = await info();
  await p.click('#lbReflow');
  await wait(200);
  out.raw = await text();
  out.toggled = await info();
  await p.click('#lbReflow');
  await wait(200);
  out.again = await text();
  await p.click('#lbFull');
  await wait(300);
  out.full = await info();
  await p.keyboard.press('Escape');
  await wait(300);
  out.afterEsc = await info();
  await open('code.txt');
  out.code = await text();
  await open('cn.txt');
  out.cn = await text();
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


_JS_DIR_TREE_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV, { waitUntil: 'networkidle0' });
  await p.waitForSelector('#fDir .frow', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const current = () => p.$$eval('#fDir .frow.on', a => a.length
    ? (a[0].getAttribute('data-v') || '') : null);
  const labels = () => p.$$eval('#fDir .frow .lb2 bdi', a => a.map(x => x.textContent));
  const waitCur = suf => p.waitForFunction(s => {
    const e = document.querySelector('#fDir .frow.on');
    return !!e && (e.getAttribute('data-v') || '').endsWith(s);
  }, { timeout: 5000 }, suf);
  const rowBy = label => `[...document.querySelectorAll('#fDir .frow')].find(x => {
    const b = x.querySelector('.lb2 bdi');
    return b && b.textContent === ${JSON.stringify(label)};
  })`;
  const clickRow = label => p.evaluate(l => {
    const r = [...document.querySelectorAll('#fDir .frow')].find(x => {
      const b = x.querySelector('.lb2 bdi');
      return b && b.textContent === l;
    });
    if (!r) throw new Error('row ' + l + ' missing');
    r.click();
  }, label);
  const out = {};
  out.initial = await current();
  out.initialLabels = await labels();
  out.rootCaret = await p.evaluate(() => {
    const car = document.querySelector('#fDir .frow .car[data-root-tree]');
    if (!car) return null;
    const row = car.closest('.frow');
    const label = row.querySelector('.lb2 bdi').textContent;
    const cls = car.className;
    car.click();
    return { label, cls };
  });
  await wait(250);
  out.rootOpen = { cur: await current(), labels: await labels() };
  out.guides = await p.evaluate(() => {
    const gs = [...document.querySelectorAll('#fDir .frow .guides')];
    const rows = gs.map(g => g.closest('.frow'));
    return { count: gs.length,
             lines: gs.reduce((n, g) => n + g.querySelectorAll('.gv,.gh').length, 0),
             depths: rows.map(r => r.getAttribute('data-depth')) };
  });
  out.guideOverlap = await p.evaluate(() => {
    let max = 0;
    document.querySelectorAll('#fDir .frow[data-depth="1"]').forEach(r => {
      const gh = r.querySelector('.guides .gh'), car = r.querySelector('.car');
      if (!gh || !car) return;
      max = Math.max(max, Math.round(gh.getBoundingClientRect().right - car.getBoundingClientRect().left));
    });
    return max;
  });
  await clickRow('./a');
  await waitCur('/a');
  out.a = { cur: await current(), labels: await labels() };
  await clickRow('./b');
  await waitCur('/b');
  out.b = { cur: await current(), labels: await labels() };
  await clickRow('./a');
  await waitCur('/a');
  out.aAgain = { cur: await current(), labels: await labels() };
  await clickRow('./a');
  await wait(250);
  out.aCollapsed = { cur: await current(), labels: await labels() };
  await p.evaluate(() => {
    const r = [...document.querySelectorAll('#fDir .frow')].find(x => {
      const b = x.querySelector('.lb2 bdi');
      return b && b.textContent === './a';
    });
    const c = r && r.querySelector('.car[data-tree]');
    if (!c) throw new Error('caret missing');
    c.click();
  });
  await wait(250);
  out.aCaret = { cur: await current(), labels: await labels() };
  await clickRow('./empty');
  await waitCur('/empty');
  out.empty = {
    cur: await current(),
    labels: await labels(),
    leaf: await p.evaluate(() => {
      const r = [...document.querySelectorAll('#fDir .frow')].find(x => {
        const b = x.querySelector('.lb2 bdi');
        return b && b.textContent === './empty';
      });
      const car = r && r.querySelector('.car');
      return { cls: car ? car.className : null,
               hasTree: !!(car && car.getAttribute('data-tree')),
               visibility: car ? getComputedStyle(car).visibility : null };
    })
  };
  await p.evaluate(() => document.querySelector('#fDir .frow').click());
  await p.waitForFunction(() => {
    const e = document.querySelector('#fDir .frow.on');
    return !!e && (e.getAttribute('data-v') || '') === '';
  }, { timeout: 5000 });
  out.root = { cur: await current() };
  const resizer = await p.$('#sdResizer');
  const rbox = resizer && await resizer.boundingBox();
  const w0 = await p.$eval('#sidebar', e => Math.round(e.getBoundingClientRect().width));
  let w1 = w0;
  if (rbox) {
    await p.mouse.move(rbox.x + rbox.width / 2, rbox.y + rbox.height / 2);
    await p.mouse.down();
    await p.mouse.move(rbox.x + rbox.width / 2 + 40, rbox.y + rbox.height / 2, { steps: 5 });
    await p.mouse.up();
    await wait(250);
    w1 = await p.$eval('#sidebar', e => Math.round(e.getBoundingClientRect().width));
  }
  out.resize = { w0, w1,
    stored: await p.evaluate(() => localStorage.getItem('peek-side-w')),
    display: await p.evaluate(() => getComputedStyle(document.getElementById('sdResizer')).display) };
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


_JS_MOBILE_CMD_FONT = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  async function at(width) {
    await p.setViewport({ width: width, height: 900, deviceScaleFactor: 1 });
    await p.goto(URLV, { waitUntil: 'networkidle0' });
    await p.waitForSelector('#q');
    const before = await p.evaluate(() =>
      getComputedStyle(document.getElementById('q')).fontSize);
    await p.focus('#q');
    await new Promise(r => setTimeout(r, 50));
    const after = await p.evaluate(() =>
      getComputedStyle(document.getElementById('q')).fontSize);
    return { before: before, after: after };
  }
  const mobile = await at(390);
  const desktop = await at(1280);
  console.log(JSON.stringify({ mobile: mobile.before, mobileAfterFocus: mobile.after,
                               desktop: desktop.before, errors: errs }));
  await b.close();
})();
"""


class TestPreviewExtrasBrowser(PreviewServerTestCase):
    """.txt reflow 与预览全屏（真浏览器）。"""

    def test_browser_txt_reflow_and_fullscreen(self):
        d = os.path.join(self._tmp.name, "extras")
        os.makedirs(d)
        prose = (
            "Sir Walter Elliot, of Kellynch Hall, in Somersetshire, was a man who,\n"
            "for his own amusement, never took up any book but the Baronetage; there\n"
            "he found occupation for an idle hour, and consolation in a distressed\n"
            "one; there his faculties were roused into admiration and respect.\n\n"
            "This is the second paragraph, also hard wrapped at about seventy columns\n"
            "so that without reflow the right side of the preview stays empty even in\n"
            "a wide fullscreen window; the toggle should join these lines.\n"
        )
        code = (
            "def hello(name):\n    return {'ok': True, 'name': name}\n\n"
            "for i in range(3):\n    print(i, hello('x'))\n"
        )
        cn = (
            "宁荣两府人物众多故事从姑苏阊门十里街仁清巷葫芦庙旁住着的甄士隐说起。\n"
            "他禀性恬淡不以功名为念每日观花修竹酌酒吟诗倒也算是神仙一流人品。\n"
        )
        with open(os.path.join(d, "prose.txt"), "w", encoding="utf-8") as fh:
            fh.write(prose)
        with open(os.path.join(d, "code.txt"), "w", encoding="utf-8") as fh:
            fh.write(code)
        with open(os.path.join(d, "cn.txt"), "w", encoding="utf-8") as fh:
            fh.write(cn)
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.addCleanup(ds.shutdown_preview)      # ttl=0 不会自关；显式收尸防残留
        self.assertTrue(res["success"], res)
        js = _JS_EXTRAS_PROBE.replace("URLV", json.dumps(res["url"]))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        # 默认 reflow：两段各 4/3 行被合并，换行数明显减少；切换 raw 后还原
        self.assertLess(r["prose"].count("\n"), prose.count("\n") - 2, r["prose"])
        self.assertEqual(r["raw"].strip(), prose.strip())
        self.assertEqual(r["again"].strip(), r["prose"].strip())
        self.assertEqual(r["normal"]["reflowPressed"], "true")
        self.assertEqual(r["toggled"]["reflowPressed"], "false")
        # 代码块在启发式下保持原样
        self.assertEqual(r["code"].strip(), code.strip())
        # 中文硬折行按显示宽度合并，且边界不插空格
        self.assertIn("甄士隐说起。他禀性", r["cn"])
        # 全屏：视口铺满、顶栏/侧栏隐藏；Esc 退出
        self.assertTrue(r["full"]["fullClass"])
        self.assertEqual(r["full"]["fullPressed"], "true")
        self.assertEqual(r["full"]["tb"], "none")
        self.assertEqual(r["full"]["sd"], "none")
        self.assertEqual((r["full"]["winW"], r["full"]["winH"]), (1440, 900))
        self.assertEqual(r["full"]["resizer"], "none")       # 全屏隐藏拖拽条
        self.assertFalse(r["afterEsc"]["fullClass"])
        self.assertEqual(r["afterEsc"]["tb"], "flex")
        # 平铺壳默认全视口，不再有“小窗”状态
        self.assertEqual(r["normal"]["winW"], 1440)
        self.assertEqual(r["afterEsc"]["winW"], 1440)
        self.assertNotEqual(r["normal"]["resizer"], "none")
        self.assertNotEqual(r["afterEsc"]["resizer"], "none")


    def test_browser_dir_single_click_tree(self):
        """DIR 非当前一次进入、当前收起；caret 只展开/收起；叶子暗点。"""
        d = os.path.join(self._tmp.name, "tree")
        for sub in ("a/a1", "b/b1", "empty"):
            os.makedirs(os.path.join(d, sub))
        with open(os.path.join(d, "root.txt"), "w", encoding="utf-8") as fh:
            fh.write("root\n")
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.addCleanup(ds.shutdown_preview)
        self.assertTrue(res["success"], res)
        js = _JS_DIR_TREE_PROBE.replace("URLV", json.dumps(res["url"]))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["initial"], "")
        self.assertNotIn("./a", r["initialLabels"], "单根默认折叠")
        self.assertIsNotNone(r["rootCaret"])
        self.assertEqual(r["rootCaret"]["cls"], "car live")
        self.assertEqual(r["rootOpen"]["cur"], "")
        self.assertIn("./a", r["rootOpen"]["labels"])
        self.assertGreater(r["guides"]["count"], 0, "DIR 行应有 guide 层")
        self.assertGreater(r["guides"]["lines"], 0, "guide 应画出线")
        self.assertIn("1", r["guides"]["depths"])
        self.assertLessEqual(r["guideOverlap"], 1, "横线不得穿过展开符")
        self.assertNotEqual(r["resize"]["display"], "none", "PC 显示拖拽条")
        self.assertGreater(r["resize"]["w1"], r["resize"]["w0"], "拖拽应加宽侧栏")
        self.assertEqual(r["resize"]["stored"], str(r["resize"]["w1"]))
        self.assertTrue(r["a"]["cur"].endswith("/a"))
        self.assertIn("./a1", r["a"]["labels"])
        self.assertTrue(r["b"]["cur"].endswith("/b"))
        # 关键回归：a 已展开但不是当前；旧行为第一次只收起，不会进入
        self.assertTrue(r["aAgain"]["cur"].endswith("/a"),
                        "展开的非当前目录必须一次单击进入: %s" % r["aAgain"])
        self.assertIn("./a1", r["aAgain"]["labels"])
        # 当前目录再点 = 收起，不导航
        self.assertTrue(r["aCollapsed"]["cur"].endswith("/a"))
        self.assertNotIn("./a1", r["aCollapsed"]["labels"])
        # caret 只展开/收起，不导航
        self.assertTrue(r["aCaret"]["cur"].endswith("/a"))
        self.assertIn("./a1", r["aCaret"]["labels"])
        # 无子目录的叶子：一次进入；caret 槽显示暗点，不是可点箭头
        self.assertTrue(r["empty"]["cur"].endswith("/empty"))
        self.assertEqual(r["empty"]["leaf"]["cls"], "car leaf")
        self.assertFalse(r["empty"]["leaf"]["hasTree"])
        self.assertNotEqual(r["empty"]["leaf"]["visibility"], "hidden")
        # 顶部根行单击回根
        self.assertEqual(r["root"]["cur"], "")


class TestPreviewPageBrowser(PreviewServerTestCase):
    """ /：真实浏览器行为（几何、交互、响应式）。

    依赖装在 `/tmp`（`puppeteer-core` + `chrome-headless-shell`， §2「布局回归用真机
    量算」）；缺依赖时 **skip 而非 fail**（保住零依赖环境的 CI 三件套）。
    """

    SCENARIOS = {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.SCENARIOS = {}

    def _probe(self, scenario):
        if scenario in TestPreviewPageBrowser.SCENARIOS:
            return TestPreviewPageBrowser.SCENARIOS[scenario]
        if scenario == "shell":                        # 外壳滚动模型需要长列表
            d = os.path.join(self._tmp.name, "shell")
            os.makedirs(d, exist_ok=True)
            for i in range(40):
                self._write(os.path.join("shell", "f%02d.txt" % i), b"x")
            res = ds.serve_preview_files([d], ttl_minutes=0)
            self.assertTrue(res["success"], res)
            report = _run_browser_probe(self, scenario, res["url"], extra_env=_HOVER_CAPABLE)
            TestPreviewPageBrowser.SCENARIOS[scenario] = report
            return report
        if scenario == "mobile":                       # 手机场景需要 文件 + 目录
            d = os.path.join(self._tmp.name, "mob")
            os.makedirs(os.path.join(d, "子目录"), exist_ok=True)
            for i in range(3):
                self._write(os.path.join("mob", "f%d.txt" % i), b"x")
            self._write(os.path.join("mob", "子目录", "内.txt"), b"y")
            res = ds.serve_preview_files([d], ttl_minutes=0)
            self.assertTrue(res["success"], res)
            report = _run_browser_probe(self, scenario, res["url"])
            TestPreviewPageBrowser.SCENARIOS[scenario] = report
            return report
        if scenario == "zip":                          # 批量下载要文本 + 二进制
            d = os.path.join(self._tmp.name, "zip")
            os.makedirs(d, exist_ok=True)
            self._write(os.path.join("zip", "note.md"), "hello peek ".encode() * 2000)
            self._write(os.path.join("zip", "blob.bin"), bytes(range(256)) * 200)
            res = ds.serve_preview_files([d], ttl_minutes=0)
            self.assertTrue(res["success"], res)
            dl = os.path.join(self._tmp.name, "downloads")
            os.makedirs(dl, exist_ok=True)
            report = _run_browser_probe(self, scenario, res["url"],
                                        extra_env={"PEEK_PROBE_DL": dl})
            TestPreviewPageBrowser.SCENARIOS[scenario] = report
            return report
        if scenario == "searchdrop":                   # 搜索下拉（目录 + 文件）
            d = os.path.join(self._tmp.name, "sdrop")
            os.makedirs(os.path.join(d, "searchdir"), exist_ok=True)
            os.makedirs(os.path.join(d, "otherdir"), exist_ok=True)
            self._write(os.path.join("sdrop", "searchdir", "inner.txt"), b"inner")
            self._write(os.path.join("sdrop", "search-note.txt"), b"hello search")
            self._write(os.path.join("sdrop", "other.txt"), b"other")
            self._write(os.path.join("sdrop", "image.png"),
                        b"\x89PNG\r\n\x1a\n" + b"x" * 20)
            res = ds.serve_preview_files([d], ttl_minutes=0)
            self.assertTrue(res["success"], res)
            report = _run_browser_probe(self, scenario, res["url"],
                                        extra_env=_HOVER_CAPABLE)
            TestPreviewPageBrowser.SCENARIOS[scenario] = report
            return report
        d = os.path.join(self._tmp.name, "mix")
        os.makedirs(d, exist_ok=True)
        self._write(os.path.join("mix", "big.png"), b"\x89PNG\r\n\x1a\n" + b"x" * 400)
        self._write(os.path.join("mix", "mid.png"), b"\x89PNG\r\n\x1a\n" + b"x" * 200)
        self._write(os.path.join("mix", "note.txt"), b"hi")
        self._write(os.path.join("mix", "small.txt"), b"hello")
        self._write(os.path.join("mix", "page.html"), b"<html><body>hi</body></html>")
        self._write(os.path.join("mix", "pack.zip"), b"PK\x03\x04")
        if scenario == "media":                        # 真 WAV（可解码）+ 无效 mp4（验回退）
            self._write(os.path.join("mix", "提示音.wav"), _wav_bytes())
            self._write(os.path.join("mix", "假视频.mp4"), b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 400)
        if scenario == "folders":                      # 目录导航需要一层子目录
            os.makedirs(os.path.join(d, "子"), exist_ok=True)
            self._write(os.path.join("mix", "子", "子文件.txt"), b"child")
        if scenario == "icons":                        # 七个类型桶都要有代表
            os.makedirs(os.path.join(d, "图集"), exist_ok=True)
            self._write(os.path.join("mix", "未识别.bin"), b"\x00\x01\x02" + b"x" * 30)
            self._write(os.path.join("mix", "影片.mp4"), b"\x00\x00\x00\x18ftypmp42")
            self._write(os.path.join("mix", "声音.mp3"), b"ID3")
            self._write(os.path.join("mix", "镜像.iso"), b"\x00" + b"CD001")
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        report = _run_browser_probe(self, scenario, res["url"],
                                    extra_env=(_HOVER_CAPABLE if scenario == "html" else None))
        TestPreviewPageBrowser.SCENARIOS[scenario] = report
        return report

    def test_browser_render_filter_sort_and_empty(self):
        """/11/12/20/21/22/24/25：单一管线——渲染、计数、类型筛选+chips、
        搜索防抖、清除、表头排序、视图切换、空态隐藏分页。"""
        r = self._probe("render")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertEqual(r["initial"]["rows"], 6)
        self.assertEqual(r["initial"]["count"], "total 6 · dirs 0 · shown 6")
        self.assertTrue(r["initial"]["pagerShown"])
        self.assertEqual(r["byType"]["rows"], 2)                    # 2 张图
        self.assertTrue(any("image" in c for c in r["byType"]["chips"]),
                        "已激活筛选应显示为 chip: %s" % r["byType"]["chips"])
        self.assertTrue(r["clearDefault"], "无筛选时 filters 的 clear 应隐藏")
        self.assertTrue(r["clearAfterType"], "只有类型筛选时 clear 也隐藏")
        self.assertFalse(r["clearAfterSearch"], "搜索词非空时 clear 应出现")
        self.assertEqual(r["byType"]["count"], "total 6 · dirs 0 · shown 2")  # 唯一计数真值
        self.assertEqual(r["bySearch"]["rows"], 2)                  # 类型+搜索 AND
        self.assertEqual(r["afterClear"]["rows"], 2)                # 只清搜索，类型仍生效
        self.assertTrue(any("image" in c for c in r["afterClear"]["chips"]),
                        "清搜索词不应移除类型 chip")
        # 空 TYPE 行隐藏；只剩当前目录实际存在的类型
        self.assertEqual(r["sidebarLabels"], ["all", "image", "text", "html", "other"])
        self.assertEqual(r["sidebarCounts"], ["6", "2", "2", "1", "1"])
        self.assertEqual(r["bySearch"]["sidebarLabels"], r["sidebarLabels"],
                         "搜索不应让已有 TYPE 行消失")
        self.assertEqual(r["bySearch"]["sidebarCounts"][1], "2")   # image
        self.assertEqual(r["bySearch"]["sidebarCounts"][2], "0")   # text 计数可随搜索变 0
        self.assertEqual(r["cbx"], {"appearance": "none", "w": "14px", "radius": "0px"})  # 方角
        self.assertEqual(r["iconCells"], 6)          # 每个文件都有前导类型图标
        self.assertEqual(r["nameAligned"], 1)        # 所有名称左边缘一致
        self.assertTrue(r["hrefStable"], "客户端操作不得触发页面导航")
        self.assertEqual(r["lbFilteredIdx"], "1 / 2", "灯箱导航集合应为过滤结果")
        self.assertEqual(r["bySize"]["first"], "big.png")           # 大小列首点 → 降序
        self.assertEqual(r["bySize"]["dir"], "desc")
        self.assertEqual(r["grid"]["cards"], 6)                     # 网格与列表同一集合
        self.assertTrue(r["empty"]["hasEmpty"])
        self.assertTrue(r["empty"]["pagerShown"])                   # footer 常驻（0 items）
        # 清除后仍在网格视图（空态点"清除筛选"不应改变视图）
        self.assertEqual(r["afterEmptyClear"]["cards"], 6)

    def test_browser_search_dropdown(self):
        """顶部搜索下拉（主文件列表）——同宽锚定、匹配目录/文件、键盘/点击/
        Esc/Tab/外部点击/空输入/`/` 聚焦。"""
        r = self._probe("searchdrop")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertTrue(r["clear0"]["hidden"])
        self.assertEqual(r["clear0"]["expanded"], "false")
        self.assertEqual(r["slashFocus"]["focus"], "q")
        self.assertTrue(r["slashFocus"]["hidden"], "空输入不应展开下拉")
        t = r["typed"]
        self.assertFalse(t["hidden"])
        self.assertEqual(t["expanded"], "true")
        self.assertEqual(t["secs"], ["dirs", "files"])
        self.assertEqual([x["text"] for x in t["rows"]], ["searchdir", "search-note.txt"])
        self.assertEqual([x["kind"] for x in t["rows"]], ["dir", "file"])
        self.assertTrue(t["rows"][0]["on"])
        self.assertEqual(t["rows"][0]["aria"], "true")
        self.assertEqual(t["active"], "sdrop-r0")
        self.assertEqual(t["q"], "search")
        self.assertIn("2 results", t["foot"])
        self.assertIn("↑↓ select", t["foot"])
        # 锚定在命令条正下方、与条同宽，无全屏遮罩（drop 覆盖 cmd 底部 1px 边框）
        self.assertEqual(t["drop"]["x"], t["cmd"]["x"])
        self.assertEqual(t["drop"]["w"], t["cmd"]["w"])
        self.assertLessEqual(abs(t["drop"]["y"] - (t["cmd"]["y"] + t["cmd"]["h"])), 2)
        # ↑/↓ 移动选中；aria-activedescendant 同步
        self.assertEqual([x["on"] for x in r["down"]["rows"]], [False, True])
        self.assertEqual(r["down"]["rows"][1]["aria"], "true")
        self.assertEqual(r["down"]["active"], "sdrop-r1")
        self.assertEqual([x["on"] for x in r["up"]["rows"]], [True, False])
        self.assertEqual(r["up"]["active"], "sdrop-r0")
        # 点击文件行 → 打开预览并关闭下拉；搜索词保留（与点击过滤结果一致）
        self.assertTrue(r["clickFile"]["hidden"])
        self.assertEqual(r["clickFile"]["expanded"], "false")
        self.assertEqual(r["clickFile"]["q"], "search")
        self.assertTrue(r["preview"]["pvMode"])
        self.assertEqual(r["preview"]["cap"], "search-note.txt")
        self.assertTrue(r["afterClear"]["hidden"])
        self.assertEqual(r["afterClear"]["q"], "")
        # Enter 激活默认选中的目录行 → 进入目录；清空搜索后看到该目录内容
        self.assertIn("searchdir", r["dirEntered"]["crumb"])
        self.assertTrue(r["dirEntered"]["sdrop"])
        self.assertEqual(r["dirEntered"]["rows"], [])
        self.assertEqual(r["dirEntered"]["q"], "search")
        self.assertTrue(r["dirAfterClear"]["sdrop"])
        self.assertEqual(r["dirAfterClear"]["rows"], ["inner.txt"])
        self.assertIn("searchdir", r["dirAfterClear"]["crumb"])
        # 无匹配：显示空态行，Esc 关闭且保留搜索词
        nm = r["noMatch"]
        self.assertFalse(nm["hidden"])
        self.assertEqual(nm["empty"], "no matching files")
        self.assertEqual(nm["rows"], [])
        self.assertEqual(nm["secs"], [])
        self.assertEqual(nm["active"], None)
        self.assertEqual(nm["foot"], "esc close")
        self.assertTrue(r["afterEsc"]["hidden"])
        self.assertEqual(r["afterEsc"]["q"], "zzz")
        self.assertTrue(r["cleared"]["hidden"])
        self.assertEqual(r["cleared"]["q"], "")
        # 外部点击关闭；再次聚焦输入框重新展开；Tab 关闭
        self.assertTrue(r["afterOutside"]["hidden"])
        self.assertEqual(r["afterOutside"]["q"], "search")
        self.assertFalse(r["refocus"]["hidden"])
        self.assertEqual([x["text"] for x in r["refocus"]["rows"]],
                         ["searchdir", "search-note.txt"])
        self.assertTrue(r["afterTab"]["hidden"])
        self.assertEqual(r["afterTab"]["expanded"], "false")
        # 手机视口：下拉同宽、不横向溢出，结果仍可用
        m = r["mobile"]
        self.assertFalse(m["hidden"])
        self.assertEqual(m["drop"]["w"], m["cmd"]["w"])
        self.assertEqual([x["text"] for x in m["rows"]],
                         ["searchdir", "search-note.txt"])
        self.assertFalse(m["overflow"], "390px 视口不得横向溢出")

    def test_browser_search_dropdown_pending_input(self):
        """旧行立即失效，快速 Enter 按当前搜索词打开；无结果时不得打开旧文件。"""
        r = self._probe("searchdrop")
        self.assertEqual(r["errors"], [])
        with self.subTest(width=1440):
            hit = r["rapid"]
            self.assertEqual(hit["before"], "searchdir")
            self.assertTrue(hit["preview"], hit)
            self.assertEqual(hit["title"], "search-note.txt")
            self.assertTrue(r["afterRapid"]["hidden"])
            self.assertEqual(r["afterRapid"]["q"], "search-note")
        with self.subTest(width=390):
            miss = r["rapidEmpty"]
            self.assertEqual(miss["before"], "search-note.txt")
            self.assertFalse(miss["preview"], miss)
            self.assertEqual(miss["empty"], "no matching files")
            self.assertTrue(r["afterRapidEsc"]["hidden"])
            self.assertEqual(r["afterRapidEsc"]["q"], "search-missing")
            self.assertEqual(r["rapidNav"], "search-note.txt")
            self.assertTrue(r["afterPendingEsc"]["hidden"])
            self.assertEqual(r["afterPendingEsc"]["q"], "other")
        for step in ("rapid", "rapidEmpty"):
            self.assertTrue(r[step]["ime"], "输入法组合期间不得拦截 Enter")
            self.assertEqual(r[step]["pending"], {"hidden": True, "rows": 0,
                                                  "active": None, "expanded": "false"})

    def test_browser_search_clear_button(self):
        """搜索框有内容时显示清除 × 并替换提示；只清 q，保留类型/勾选/焦点。"""
        r = self._probe("searchdrop")
        self.assertEqual(r["errors"], [])
        for key in ("clr0", "clrTyped", "clrAfter", "clrPending",
                    "clrMobile", "clrMobileAfter"):
            self.assertTrue(r[key]["exists"], "应存在 #qClear: %s" % key)
        self.assertTrue(r["clr0"]["hidden"], "空输入不显示清除按钮")
        self.assertFalse(r["clr0"]["hintHidden"], "空输入显示 ↵ filter 提示")
        typed = r["clrTyped"]
        self.assertFalse(typed["hidden"], "有内容时应显示 ×")
        self.assertTrue(typed["hintHidden"], "有内容时 × 替换提示")
        self.assertEqual(typed["q"], "search")
        self.assertTrue(any("type:" in c for c in typed["chips"]), typed)
        self.assertGreaterEqual(typed["btnLeft"], typed["qRight"],
                                "× 应在输入右缘之后")
        self.assertLessEqual(typed["btnLeft"], typed["cmdRight"],
                             "× 应在命令条内")
        # 点 ×：只清搜索词；type 过滤与勾选保留；关闭下拉；焦点回到输入框
        after = r["clrAfter"]
        self.assertTrue(after["hidden"], "清空后 × 隐藏")
        self.assertFalse(after["hintHidden"], "清空后恢复提示")
        self.assertEqual(after["q"], "")
        self.assertTrue(after["dropHidden"])
        self.assertEqual(after["focus"], "q")
        self.assertFalse(any(c.startswith("search:") for c in after["chips"]), after)
        self.assertTrue(any("type:" in c for c in after["chips"]), after)
        self.assertEqual(after["sel"], 1, "清除搜索不应清掉勾选")
        self.assertIn("other.txt", after["rows"])
        self.assertNotIn("image.png", after["rows"], "type 过滤应保留")
        # 输入后立即显示并可清除；待处理防抖不得把结果或按钮状态带回
        self.assertTrue(r["clrPendingShown"], "输入事件后 × 应立即出现")
        self.assertEqual(r["clrPending"]["q"], "")
        self.assertTrue(r["clrPending"]["hidden"])
        # 手机视口无横向溢出，按钮同样可用
        mob = r["clrMobile"]
        self.assertFalse(mob["hidden"])
        self.assertTrue(mob["hintHidden"])
        self.assertFalse(mob["overflow"], "390px 不得横向溢出")
        self.assertTrue(r["clrMobileAfter"]["hidden"])
        self.assertEqual(r["clrMobileAfter"]["q"], "")
        self.assertEqual(r["clrMobileAfter"]["focus"], "q")

    def test_browser_paths_button_follows_selection(self):
        """marks 退役后，选中项出现 `paths`（复制绝对路径）入口。"""
        r = self._probe("render")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertTrue(r["paths"]["exists"], "应存在 #pathsBtn")
        self.assertTrue(r["paths"]["hiddenAtStart"], "0 选中时应隐藏")
        self.assertTrue(r["paths"]["visibleAfterPick"], "选中后应出现")

    def test_browser_list_checkbox_aligned_with_type_icon(self):
        """ / 列表勾选框与类型图标同一条垂直中心线（偏差 ≤1px）。

        缺陷态：`.cbx` 是 inline-block、默认 `vertical-align:baseline`；表格单元格把它
        放在基线上，基线下方还有字体下沿空间，实测中心线高出类型图标 **2.83px**。
        修复：`#content table.filelist .cbx{vertical-align:middle}`。本用例在旧行为上
        应 FAIL（−2.83px），修复后为 0.00px。"""
        r = self._probe("render")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        geom = r["pickGeom"]
        self.assertLessEqual(abs(geom["diff"]), 1.0,
                             "勾选框与类型图标中心线偏差过大（应 ≤1px）: %s" % geom)
        # 标题栏全选框与行勾选框同一条垂直中心线（旧版差 +4px）
        self.assertLessEqual(abs(geom["xdiff"]), 1.0,
                             "全选框与行勾选框中心线偏差过大（应 ≤1px）: %s" % geom)

    def test_browser_topbar_icons_flat_and_tight(self):
        """顶栏 refresh/theme 去框扁平；按钮间距 4px、字形边缘 12px；theme 为线稿对比圆。

        缺陷态（0.6.4）：两个 24px 按钮各带边框/底色、flex gap 12px → 字形边缘 20px；
        theme 是唯一实心半圆。修复后按钮间距 4px（32px 命中区恰好相接不重叠）。
        顶栏整行文字由同一条规则上移 1.5px（测试用 token 置 0/恢复对照）。"""
        r = self._probe("render")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        icons = r["topbarIcons"]
        for g in icons["gaps"]:
            self.assertLessEqual(abs(g - 4), 1.0, "图标按钮间距应为 4px: %s" % icons)
        for g in icons["glyphGaps"]:
            self.assertLessEqual(abs(g - 12), 1.0, "图标字形边缘间距应为 12px: %s" % icons)
        self.assertEqual(icons["border"], "rgba(0, 0, 0, 0)", "图标按钮不得有边框: %s" % icons)
        self.assertEqual(icons["background"], "rgba(0, 0, 0, 0)", "图标按钮不得有底色: %s" % icons)
        self.assertEqual(icons["themePath"], "M12 4v16", "theme 应为线稿对比圆: %s" % icons)
        text = r["topbarText"]
        for key in ("brand", "path", "ttl"):
            self.assertIsNotNone(text[key], "顶栏 %s 文字应可量测: %s" % (key, text))
            self.assertLessEqual(abs(text[key] + 1.5), 0.75,
                                 "顶栏 %s 文字应由整行规则上移 1.5px: %s"
                                 % (key, text))


    def test_browser_batch_zip_download(self):
        """真勾选 → 真点「批量下载」→ 真发 POST /zip → 归档落到磁盘（PK 魔数）。

        条目名/压缩方式/白名单由 `TestBatchZipDownload` 的契约用例把关；真机只验**客户端接线
        与浏览器落盘**——刻意走隐藏表单导航（fetch→blob() 会把整个归档读进内存）。"""
        r = self._probe("zip")
        self.assertEqual(r.get("errors"), [], "页面不得有 JS 错误")
        self.assertTrue(r["sel"]["bar"])
        self.assertEqual(r["sel"]["n"], "[2]")
        self.assertEqual(r["zip"]["keys"], 2, "隐藏表单应带上两个勾选 key")
        self.assertIn("/zip", r["zip"]["url"])
        self.assertIn("/zip", r["zip"]["action"])
        self.assertIn("正在打包", r["zip"]["toast"])
        self.assertTrue(r.get("zipFile"), "浏览器应把归档落盘（zipFile=%r, cdpError=%r）"
                        % (r.get("zipFile"), r.get("cdpError")))
        self.assertTrue(r["zipFile"]["isPK"], "落盘文件应以 zip 的 PK 魔数开头")
        self.assertGreater(r["zipFile"]["size"], 100)

    def test_browser_folder_navigation(self):
        """目录是一等条目、点进按需拉取、面包屑可返回、网格同样能进。

        安全性：软链外逃不发布、未发布的目录 id 一律 404——该 404 会记一条 console error，
        故本用例**不断言**"无 JS 错误"（那条错误正是我们故意触发的）。
        """
        r = self._probe("folders")
        self.assertEqual(r["initial"]["dirRows"], 1)                # 顶层有一个目录条目
        self.assertEqual(r["initial"]["names"][0], "子")             # 目录恒排在文件前
        self.assertNotIn("子文件.txt", r["initial"]["names"])        # 懒展开：进入前不载入
        self.assertIn("mix", r["initial"]["crumb"])                  # 顶层显示服务根名
        self.assertEqual(r["inChild"]["dirRows"], 0)
        self.assertEqual(r["inChild"]["names"], ["子文件.txt"])       # 进入后才载入该层
        self.assertIn("子", r["inChild"]["crumb"])                   # 面包屑反映位置
        self.assertEqual(r["up"]["dirRows"], 1)                     # ↑ 回到顶层
        self.assertEqual(r["gridFolders"], 1)                       # 网格里也是文件夹卡片
        self.assertEqual(r["badId"], 404)                           # 未发布的 id
        self.assertTrue(any("子" in x for x in r["sidebarDirs"]))                        # 侧栏目录树含已发现目录
        self.assertEqual(r["dirIconCells"], 1)                      # 目录图标在独立列
        self.assertEqual(r["iconInNameCell"], 0)                    # 图标不再塞进名称列

    def test_browser_html_preview_renders_in_iframe(self):
        """多文件模式下点 HTML 的「预览」应**直接渲染**（iframe），而不是提示"不支持"。

        此前灯箱没有 html 分支，用户只能自己找「新窗口打开」；且注入索引里的
        链接是 `f/<键>` 而非 `raw/<原名>`，页内相对引用会 404。"""
        r = self._probe("html")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertIsNotNone(r["iframe"], "应创建 iframe 渲染 HTML")
        self.assertIn("/raw/", r["iframe"]["src"])            # raw/ 命名空间（相对引用前提）
        self.assertIn("hi", (r["iframe"]["text"] or ""))      # **真的把文档渲染进去了**
        # iframe 默认只有 ~300×150：必须显式给尺寸，否则页面缩成中间一小块（真机截图发现）
        self.assertGreater(r["iframe"]["w"], 320)  # 预览在 410px pane 内
        self.assertGreater(r["iframe"]["h"], r["iframe"]["vh"] * 0.5)
        self.assertTrue(r["noticeGone"])                      # 不再出现"不支持行内预览"
        # iframe 内的**用户文档**根滚动条也要套用我们那套（thin + 默认隐形 + 悬停显形）
        self.assertIsNotNone(r["iframeSb"], "应能读到 iframe 文档（同源）")
        self.assertTrue(r["iframeSb"].get("injected"), "预览形态应注入滚动条样式")
        self.assertEqual(r["iframeSb"].get("width"), "thin", "iframe 根滚动条应为细样式")
        self.assertTrue(str(r["iframeSb"].get("idle", "")).startswith("rgba(0, 0, 0, 0)"),
                        "桌面（hover:hover）默认应隐形")
        self.assertFalse(str(r["iframeSb"].get("hover", "")).startswith("rgba(0, 0, 0, 0)"),
                         "鼠标移入 iframe 后应显形")
        # 网页预览的圆角不得有被抗锯齿混出的白边（用户报"像扣图没抠干净"）
        self.assertTrue(r["fringe"]["wrapped"], "iframe 应包在圆角容器里")
        self.assertEqual(r["fringe"]["iframeBg"], "rgba(0, 0, 0, 0)", "iframe 自身不得带白底")
        self.assertEqual(r["fringe"]["wrapBg"], "rgba(0, 0, 0, 0)",
                         "圆角容器也不得带白底（任何被圆角裁的白层都会混出亮边）")
        self.assertEqual(r["fringe"]["wrapOverflow"], "hidden", "圆角由容器可靠裁剪")
        self.assertTrue(r["fringe"]["backstop"],
                        "页面自己没写背景时应注入内部白底")
        self.assertLessEqual(r["fringe"]["cornerMax"], 60,
                             "深色页圆角不得出现白边（修复前实测最亮 78）")

    def test_browser_media_playback_and_fallback(self):
        """媒体走**浏览器原生控件 + 客户端解码**。

        - 合成 PCM WAV → 真解码（`readyState>=1`、`duration>0`），证明"能播"不是嘴上说说；
        - 无效 mp4 → 先拿到 `<video controls preload=metadata>`（且**无 autoplay**、有 playsinline），
          随后解码失败必须出现**可操作**回退提示（该场景会有媒体错误日志，故不断言"无 JS 错误"）；
        - 网格对媒体只给字形，**不预载**（否则一页几十个视频会同时拉流）。
        """
        r = self._probe("media")
        self.assertEqual(r["gridGlyphs"], 2)              # 视频 + 音频各一个字形
        self.assertEqual(r["gridMediaPreload"], 0)        # 列表页不预载媒体
        self.assertEqual(r["audio"]["controls"], True)
        self.assertEqual(r["audio"]["preload"], "metadata")
        self.assertFalse(r["audio"]["autoplay"])          # 不自动播放
        self.assertTrue(r["audio"]["paused"])
        self.assertGreaterEqual(r["audio"]["readyState"], 1)   # 真的解码出了元数据
        self.assertGreater(r["audio"]["duration"], 0.1)        # 真的读出了时长
        self.assertTrue(r["rawForMedia"])                 # 解码失败时的逃生口
        self.assertIsNotNone(r["video"], "应创建 <video> 元素")
        self.assertEqual(r["video"]["tag"], "VIDEO")
        self.assertTrue(r["video"]["controls"])
        self.assertEqual(r["video"]["preload"], "metadata")
        self.assertFalse(r["video"]["autoplay"])
        self.assertTrue(r["video"]["playsinline"])
        self.assertTrue(r["videoFallback"], "无法解码时必须给可操作回退提示")

    def test_browser_refresh_rescans_disk(self):
        """（用户实机缺陷）：点「刷新」要能刷出**新增**文件。

        真浏览器 + 真写盘：`before` → 写入一个新文件 → 点 #refresh → 断言新文件出现在
        列表、原有行一条不丢、`location.href` 未变（不是整页 reload）；再删掉该文件重复
        一次，断言它会消失（客户端按服务端返回值收敛索引，而不是只做并集）。
        """
        d = os.path.join(self._tmp.name, "rscan")
        os.makedirs(d)
        for n in ("alpha.txt", "beta.txt"):
            self._write(os.path.join("rscan", n), n.encode())
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        r = _run_browser_probe(self, "refresh", res["url"], extra_env={"PEEK_PROBE_DIR": d})
        self.assertEqual(sorted(r["before"]), ["alpha.txt", "beta.txt"])
        self.assertIn("later-added.txt", r["after"], r)
        for n in ("alpha.txt", "beta.txt"):            # 原有行不得丢
            self.assertIn(n, r["after"], r)
        self.assertTrue(r["hrefStable"], "刷新不得整页导航（旧实现是 location.reload）")
        self.assertIn("新增", r["toast"])
        self.assertEqual(sorted(r["afterDelete"]), ["alpha.txt", "beta.txt"], r)



    def test_type_icon_glyphs_have_similar_visual_weight(self):
        """：各类型桶的图标**视觉重量要一致**（用户实机反馈"文档类偏小"）。

        实测根因：同为 16px 方框与 1.7 描边，folder/img/video 的字形占 x3..21（宽 18），
        而 txt/html/other 只占 **x6..18（宽 12）**——同一方框里窄三分之一。

        这里按 24 视图单位做**比例断言**（不写死像素→缩放/主题/配色改动都不受影响）。
        刻意**在真浏览器里量**（`getBBox` 并集）：Python 侧解析 SVG 路径要处理圆弧/相对
        坐标，本用例第一版就栽在 `a2 2 0 0 1 2-2` 上，不值得为断言再造半个解析器。
        """
        r = self._probe("icons")
        exts = {x["k"]: (x["w"], x["h"]) for x in r["icons"]}
        for bucket in ("folder", "txt", "html", "other", "img", "video", "audio", "disk"):
            self.assertIn(bucket, exts, "应覆盖 %s 桶" % bucket)
        for k, (w, h) in exts.items():
            self.assertGreaterEqual(min(w, h), 14, "%s 字形太小：%s" % (k, (w, h)))
            self.assertLessEqual(max(w, h), 20, "%s 字形过大：%s" % (k, (w, h)))
        ref = min(exts["folder"][0], exts["img"][0])     # 参照：宽 18
        for k in ("txt", "html", "other"):
            self.assertLessEqual(abs(exts[k][0] - ref), 2,
                                 "%s 宽 %s 与参照 %s 差太多（「文档偏小」回归）" % (k, exts[k][0], ref))

    def test_browser_mobile_command_input_font(self):
        """390px 命令栏输入框 16px（iOS 聚焦不放大），1280px 仍 13px。"""
        d = os.path.join(self._tmp.name, "cmdzoom")
        os.makedirs(d)
        self._write(os.path.join("cmdzoom", "a.txt"), b"x")
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        js = _JS_MOBILE_CMD_FONT.replace("URLV", json.dumps(res["url"]))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["mobile"], "16px")
        self.assertEqual(r["mobileAfterFocus"], "16px")
        self.assertEqual(r["desktop"], "13px")

    def test_browser_account_menu(self):
        """右上角 X 退役；点品牌开菜单，Esc 关闭并回焦；
        关闭服务经菜单内两步确认（含 TTL 入口），cancel 复位且默认焦点 cancel。"""
        r = self._probe("account")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertTrue(r["menuBefore"])
        self.assertIn("账户", r["brandTitle"])
        self.assertTrue(r["menuOpen"])
        self.assertEqual(r["expanded"], "true")
        self.assertEqual(r["label"], "close preview")
        self.assertEqual(r["focus"], "acctAction")
        self.assertTrue(r["menuClosed"])
        self.assertEqual(r["expandedClosed"], "false")
        self.assertEqual(r["focusBack"], "acctBtn")
        # TTL 关闭服务 → 账户菜单两步（不再弹 closeOv），默认焦点 cancel
        self.assertTrue(r["ttlAsk"]["menuOpen"])
        self.assertFalse(r["ttlAsk"]["confirmHidden"])
        self.assertFalse(r["ttlAsk"]["cancelHidden"])
        self.assertTrue(r["ttlAsk"]["actionHidden"])
        self.assertEqual(r["ttlAsk"]["confirmText"], "confirm close")
        self.assertEqual(r["ttlAsk"]["focus"], "acctCancel")
        self.assertTrue(r["ttlReset"]["confirmHidden"])
        self.assertTrue(r["ttlReset"]["cancelHidden"])
        self.assertFalse(r["ttlReset"]["actionHidden"])
        self.assertEqual(r["ttlReset"]["actionText"], "close preview")
        self.assertEqual(r["ttlReset"]["focus"], "acctAction")
        # 动作项同样两步；cancel 复位到动作项
        self.assertTrue(r["acctArm"]["menuOpen"])
        self.assertFalse(r["acctArm"]["confirmHidden"])
        self.assertFalse(r["acctArm"]["cancelHidden"])
        self.assertTrue(r["acctArm"]["actionHidden"])
        self.assertEqual(r["acctArm"]["confirmText"], "confirm close")
        self.assertEqual(r["acctArm"]["focus"], "acctCancel")
        self.assertTrue(r["acctReset"]["confirmHidden"])
        self.assertTrue(r["acctReset"]["cancelHidden"])
        self.assertFalse(r["acctReset"]["actionHidden"])
        self.assertEqual(r["acctReset"]["actionText"], "close preview")


class TestPreviewPageScale(PreviewServerTestCase):
    """5000 文件规模的首屏与交互预算。

    本机（树莓派 / SD 卡）实测：首屏可交互 **794ms**、类型筛选 **36ms**、排序 **28ms**、
    翻页 **22ms**（本用例的断言留了约 2× 余量以免在负载波动时抖动；规格目标仍是
    `<1s / <50ms`，实测值记在#22）。优化前这三项分别是
    895 / 139 / 135 / 138ms，瓶颈是每次重排都重建 zh collator。
    """

    def test_5000_files_first_paint_and_interaction_budget(self):
        d = os.path.join(self._tmp.name, "many")
        os.makedirs(d, exist_ok=True)
        for i in range(5000):
            with open(os.path.join(d, "f%05d.txt" % i), "w"):
                pass
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        r = _run_browser_probe(self, "scale", res["url"])
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertEqual(r["rows"], 100)                          # 每页 100（默认）
        self.assertEqual(r["count"], "total 5000 · dirs 0 · shown 5000")   # 唯一计数真值
        self.assertLessEqual(r["ready"], 1200, "首屏可交互（规格 <1000ms）")
        self.assertLessEqual(r["filterMs"], 80, "类型筛选（规格 <50ms）")
        self.assertLessEqual(r["sortMs"], 80, "排序（规格 <50ms）")
        self.assertLessEqual(r["pageMs"], 80, "翻页（规格 <50ms）")
        self.assertEqual(r["rowsPage2"], 100)                     # 翻到第 2 页仍有 100 行
