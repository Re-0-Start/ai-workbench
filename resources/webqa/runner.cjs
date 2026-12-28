'use strict';

// Input is a local snapshot from packs/webqa.py. Never start a server, load project
// modules in Node, connect to an existing browser, or interpolate data into JS.
const fs = require('node:fs');
const path = require('node:path');
const modules = path.resolve(__dirname, '../../vendor_js/node_modules');
const { chromium } = require(path.join(modules, 'playwright-core'));
const axeSource = fs.readFileSync(path.join(modules, 'axe-core/axe.min.js'), 'utf8');
const { cfg, assets } = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = 'https://webqa.invalid';
const mime = {
  html: 'text/html; charset=utf-8', htm: 'text/html; charset=utf-8', css: 'text/css; charset=utf-8',
  js: 'text/javascript; charset=utf-8', mjs: 'text/javascript; charset=utf-8',
  json: 'application/json', webmanifest: 'application/manifest+json', png: 'image/png',
  jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', avif: 'image/avif',
  svg: 'image/svg+xml', gif: 'image/gif', ico: 'image/x-icon',
  woff: 'font/woff', woff2: 'font/woff2', ttf: 'font/ttf', otf: 'font/otf',
  mp3: 'audio/mpeg', wav: 'audio/wav', ogg: 'audio/ogg', mp4: 'video/mp4',
  webm: 'video/webm', vtt: 'text/vtt',
};
const headers = {
  'X-Content-Type-Options': 'nosniff',
  'X-DNS-Prefetch-Control': 'off',
  'Referrer-Policy': 'no-referrer',
  'Permissions-Policy': 'camera=(), microphone=(), display-capture=(), geolocation=(), usb=(), serial=(), hid=(), clipboard-read=(), clipboard-write=()',
  'Content-Security-Policy': [
    "sandbox allow-scripts allow-same-origin allow-forms", "default-src 'none'",
    "script-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:", "media-src 'self' data: blob:", "font-src 'self' data:",
    "connect-src 'self'", "manifest-src 'self'", "base-uri 'self'", "form-action 'self'",
    "frame-src 'none'", "object-src 'none'", "worker-src 'none'",
  ].join('; '),
};

async function routeSite(context, requests) {
  await context.addInitScript(() => {
    let blocked = 0;
    document.addEventListener('securitypolicyviolation', () => blocked++);
    Object.defineProperty(window, '__webqaBlocked', {get: () => blocked});
  });
  await context.routeWebSocket(/.*/, socket => {
    requests.blocked++;
    return socket.close();
  });
  await context.route(/.*/, async route => {
    const req = route.request();
    const deny = () => {
      requests.blocked++;
      return route.abort('blockedbyclient');
    };
    if (++requests.total > 256 || !['GET', 'HEAD'].includes(req.method())) return deny();
    const url = new URL(req.url());
    if (url.origin !== origin || url.username || url.password) return deny();
    let key;
    try {
      key = decodeURIComponent(url.pathname.slice(1));
    } catch {
      return deny();
    }
    if (key.length > 512 || key.includes('\\') || key.split('/').some(p => p.startsWith('.'))) return deny();
    if (!key || key.endsWith('/')) key += 'index.html';
    if (!Object.hasOwn(assets, key)) {
      if (requests.missing.length < 32 && !requests.missing.includes(key)) {
        requests.missing.push(key.split(/[?#]/, 1)[0].slice(0, 160));
      }
      return route.fulfill({status: 404, headers, contentType: 'text/plain', body: 'Not found'});
    }
    const body = req.method() === 'HEAD' ? Buffer.alloc(0) : Buffer.from(assets[key], 'base64');
    if (requests.bytes + body.length > 48 * 1024 * 1024) return deny();
    requests.bytes += body.length;
    requests.served++;
    const contentType = mime[path.extname(key).slice(1).toLowerCase()];
    return route.fulfill({status: 200, headers, contentType, body});
  });
}

async function interact(page) {
  const result = [];
  let stopped = false;
  for (const {action, selector, value} of cfg.steps) {
    const item = {action, selector, status: 'skipped'};
    result.push(item);
    if (stopped) continue;
    try {
      const target = page.locator('css=' + selector);
      await target.waitFor({state: 'visible'});
      if (action === 'click') await target.click();
      else if (action === 'fill') {
        const sensitive = await target.evaluate(el => ['password', 'file'].includes(el.type));
        if (sensitive) throw new Error('Unsupported input type');
        await target.fill(value);
      } else if (action === 'press') await target.press(value);
      else if (action === 'contains_text') {
        await page.waitForFunction(({selector, value}) => {
          const nodes = document.querySelectorAll(selector);
          const el = nodes[0];
          return nodes.length === 1 && el.getClientRects().length > 0 &&
            getComputedStyle(el).visibility === 'visible' && el.innerText?.includes(value);
        }, {selector, value});
      } else if (action !== 'visible') throw new Error('Unsupported action');
      item.status = 'passed';
    } catch (error) {
      stopped = true;
      item.status = 'failed';
      item.reason = error.name === 'TimeoutError' ? 'timeout' : 'unsupported-or-ambiguous';
    }
  }
  return result;
}

function measure() {
  const root = document.documentElement;
  const width = root.clientWidth;
  const overflow = Math.max(0, root.scrollWidth - width);
  const candidates = [];
  const elements = document.getElementsByTagName('*');
  if (overflow > 1) {
    for (let i = 0; i < Math.min(elements.length, 12000) && candidates.length < 12; i++) {
      const el = elements[i];
      const rect = el.getBoundingClientRect();
      if (rect.width && (rect.right > width + 1 || rect.left < -1)) {
        const id = /^[a-zA-Z_][\w-]{0,48}$/.test(el.id) ? '#' + el.id : '';
        candidates.push({element: el.localName + id, left: Math.round(rect.left),
                         right: Math.round(rect.right), width: Math.round(rect.width)});
      }
    }
  }
  const nav = performance.getEntriesByType('navigation')[0];
  return {
    layout: {client_width: width, scroll_width: root.scrollWidth, overflow_px: overflow,
             candidates, elements: elements.length},
    timing: {dom_content_loaded_ms: Math.round(nav?.domContentLoadedEventEnd || 0),
             load_ms: Math.round(nav?.loadEventEnd || 0)},
    policyBlocks: window.__webqaBlocked || 0,
  };
}

async function accessibility(page, nodeCount) {
  const empty = {version: '', violations: [], passed_rules: 0, needs_review: []};
  if (nodeCount > 12000) return {...empty, error: 'dom-limit'};
  try {
    await page.addScriptTag({content: axeSource});
    return await page.evaluate(async () => {
      const result = await window.axe.run(document, {iframes: false, resultTypes: ['violations']});
      return {
        version: result.testEngine.version,
        passed_rules: result.passes.length,
        needs_review: result.incomplete.map(item => item.id),
        violations: result.violations.map(item => ({
          id: item.id, help: item.help, impact: item.impact, count: item.nodes.length,
          targets: item.nodes.slice(0, 8).map(n =>
            n.target.join(' > ').replace(/\[[^\]]*=[^\]]*\]/g, '[…]').slice(0, 160)),
        })),
      };
    });
  } catch {
    return {...empty, error: 'axe-unavailable'};
  }
}

async function inspect(browser, viewport, shot) {
  const {width, height, mobile = false} = viewport;
  const context = await browser.newContext({
    viewport: {width, height}, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 1,
    colorScheme: cfg.colorScheme, reducedMotion: 'reduce',
    offline: true, serviceWorkers: 'block', acceptDownloads: false, permissions: [],
    locale: 'zh-CN', timezoneId: 'UTC',
  });
  try {
    const requests = {total: 0, served: 0, bytes: 0, blocked: 0, missing: []};
    const view = {width, height, mobile, requests, errors: [], console_errors: 0, page_errors: 0};
    const issue = (code, message) => view.errors.push({code, message});
    await routeSite(context, requests);
    const page = await context.newPage();
    page.setDefaultTimeout(1800);
    page.setDefaultNavigationTimeout(8000);
    page.on('console', msg => { if (msg.type() === 'error') view.console_errors++; });
    page.on('pageerror', () => view.page_errors++);
    page.on('popup', popup => popup.close().catch(() => {}));
    page.on('dialog', dialog => dialog.dismiss().catch(() => {}));
    page.on('download', download => download.cancel().catch(() => {}));
    const entry = origin + '/' + cfg.entry.split('/').map(encodeURIComponent).join('/');
    const response = await page.goto(entry, {waitUntil: 'load'});
    if (!response?.ok()) throw new Error('Page unavailable');
    if (cfg.delay) await page.waitForTimeout(cfg.delay);
    view.steps = await interact(page);
    if (cfg.delay && cfg.steps.length) await page.waitForTimeout(cfg.delay);
    if (new URL(page.url()).origin !== origin) throw new Error('Unexpected page');
    const {layout, timing, policyBlocks} = await page.evaluate(measure);
    requests.blocked += policyBlocks;
    Object.assign(view, {layout, timing});
    await page.screenshot({path: shot, type: 'png', animations: 'disabled', timeout: 6000,
                           mask: [page.locator('input[type="password"],input[type="file"]')]});
    view.axe = await accessibility(page, layout.elements);
    if (mobile && layout.client_width > width + 1) issue('mobile-viewport', '移动布局宽度超过设备宽度，请检查 meta viewport 和固定缩放。');
    if (layout.overflow_px > 1) issue('overflow', '检查超宽元素、固定宽度和容器边距，候选元素见 JSON。');
    if (view.steps.some(item => item.status === 'failed')) issue('step-failed', '检查失败步骤的目标、可见性和预期文本。');
    if (requests.blocked) issue('blocked-request', '检查外部依赖、受限操作和请求上限。');
    if (requests.missing.length) issue('missing-asset', '检查发布目录中的资源路径和大小写。');
    if (view.console_errors) issue('console-error', '页面或浏览器输出了错误，请在可信开发环境中复查。');
    if (view.page_errors) issue('page-error', '页面抛出未捕获的异常，请检查本地脚本。');
    if (view.axe.error) issue('axe-unavailable', '无障碍检查未完成，请检查页面安全策略和 DOM 规模。');
    if (view.axe.violations.length) issue('accessibility', '按下列 axe 规则和元素定位修复。');
    return view;
  } finally {
    await context.close();
  }
}

async function main() {
  let browser;
  const timer = setTimeout(async () => {
    const forceExit = setTimeout(() => process.exit(4), 5000);
    try { await browser?.close(); } finally { clearTimeout(forceExit); process.exit(4); }
  }, 85000);
  try {
    browser = await chromium.launch({
      executablePath: cfg.browser, headless: true, chromiumSandbox: true, timeout: 15000,
      args: ['--disable-background-networking', '--disable-component-update', '--disable-sync',
             '--disable-extensions', '--disable-quic', '--dns-prefetch-disable',
             '--host-resolver-rules=MAP * ~NOTFOUND', '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'],
    });
    const data = {browser: browser.version(), views: []};
    for (const [index, viewport] of cfg.viewports.entries()) {
      data.views.push(await inspect(browser, viewport, cfg.shots[index]));
    }
    process.stdout.write(JSON.stringify(data));
  } catch {
    process.exitCode = browser ? 3 : 2;
  } finally {
    await browser?.close();
    clearTimeout(timer);
  }
}

main().catch(() => { process.exitCode = 1; });
