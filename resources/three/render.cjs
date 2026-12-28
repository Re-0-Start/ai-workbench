'use strict';
const {chromium} = require('../../vendor_js/node_modules/playwright-core');
const {browser:executablePath, html, size, frames} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
(async () => {
  let browser;
  const watchdog = setTimeout(async () => {
    try {await browser?.close()} finally {process.exit(1)}
  }, 88000);
  try {
    browser = await chromium.launch({executablePath, headless:true, chromiumSandbox:true, timeout:15000,
      args:['--use-angle=swiftshader','--disable-background-networking','--disable-component-update',
        '--disable-extensions','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND']});
    const context = await browser.newContext({offline:true, serviceWorkers:'block', acceptDownloads:false,
      viewport:{width:size,height:size}, deviceScaleFactor:1});
    await context.route(/.*/,route=>route.abort());
    const page = await context.newPage();
    await page.setContent(html, {timeout:15000,waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>document.body.dataset.status!=='opening',null,{timeout:20000});
    const output = [];
    for(let index=0;index<frames;index++) {
      output.push(await page.evaluate(i=>window.assetFrame(i),index));
    }
    process.stdout.write(JSON.stringify(output));
  } finally {
    await browser?.close();
    clearTimeout(watchdog);
  }
})().catch(()=>{process.exitCode=1});
