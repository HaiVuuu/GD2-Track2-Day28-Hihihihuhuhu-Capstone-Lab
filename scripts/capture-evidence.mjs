// Capture real UI from the running local applications, using an isolated browser.
import { chromium } from '../.work/browser/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
const env = Object.fromEntries((await fs.readFile('.env','utf8')).split('\n').filter(x=>x.includes('=')&&!x.startsWith('#')).map(x=>[x.slice(0,x.indexOf('=')),x.slice(x.indexOf('=')+1)]));
const mode = process.argv[2] || 'grafana';
const browser = await chromium.launch({headless:true,executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
const errors=[];
let page;
try {
 const context = await browser.newContext({viewport:{width:1600,height:1100}});
 page = await context.newPage();
 page.on('pageerror',e=>errors.push(e.message));
 page.on('console',m=>{if(m.type()==='error')errors.push(m.text())});
 page.on('close',()=>{});
 if (mode === 'grafana') {
  const login = await context.request.post('http://127.0.0.1:28105/login',{data:{user:'admin',password:env.GRAFANA_ADMIN_PASSWORD}});
  if (!login.ok()) throw new Error('Grafana login failed');
  await page.goto('http://127.0.0.1:28105/d/day28/day28-platform-agents?from=now-1h&to=now&refresh=',{waitUntil:'domcontentloaded'});
  await page.getByText('Agent QPS',{exact:true}).waitFor({timeout:60000});
  await page.waitForFunction(()=>document.querySelectorAll('canvas').length>=1,null,{timeout:120000});
  await fs.writeFile('.work/grafana-ui-errors.txt',errors.join('\n'));
  await page.getByText('Targets UP',{exact:true}).scrollIntoViewIfNeeded();
  await page.waitForTimeout(3000);
  await fs.writeFile('.work/grafana-layout.json',JSON.stringify(await page.locator('[data-panelid]').evaluateAll(es=>es.map(e=>({id:e.getAttribute('data-panelid'),rect:e.getBoundingClientRect().toJSON(),style:getComputedStyle(e).visibility})))));
  await page.screenshot({path:'evidence/cp6-grafana.png',fullPage:false,animations:'disabled'});
  await page.getByText('LiteLLM spend (USD)',{exact:true}).evaluate(el=>el.scrollIntoView({block:'center'}));
  await page.waitForTimeout(1500);
  await page.screenshot({path:'evidence/cp6-grafana-costs.png',fullPage:false,animations:'disabled'});
 } else {
  await page.setViewportSize({width:1600,height:1100});
  await page.goto('http://127.0.0.1:28109/auth/sign-in',{waitUntil:'domcontentloaded'});
  console.log('Langfuse sign-in loaded');
  await page.getByLabel('Email',{exact:true}).fill('minh@day28.local');
  await page.getByLabel('Password',{exact:false}).fill(env.LANGFUSE_ADMIN_PASSWORD);
  console.log('Langfuse credentials filled');
  await page.getByRole('button',{name:/sign in|log in/i}).click();
  console.log('Langfuse sign-in submitted');
  await page.waitForURL(url=>!url.pathname.includes('/auth/'),{timeout:60000});
  console.log('Langfuse authenticated');
  const traces = await context.request.get('http://127.0.0.1:28109/api/public/traces?name=agent-chat&limit=10',{headers:{Authorization:'Basic '+Buffer.from(env.LANGFUSE_PUBLIC_KEY+':'+env.LANGFUSE_SECRET_KEY).toString('base64')}});
  if(!traces.ok()) throw new Error('Trace lookup failed');
  const trace = (await traces.json()).data.find(t=>t.name==='agent-chat');
  if(!trace) throw new Error('No agent trace');
  await page.goto('http://127.0.0.1:28109/project/day28/traces/'+encodeURIComponent(trace.id),{waitUntil:'domcontentloaded'});
  await page.getByText('agent-chat',{exact:true}).first().waitFor({timeout:120000});
  await page.getByText('tool:',{exact:false}).first().waitFor({timeout:120000});
  await page.waitForTimeout(2000);
  await page.screenshot({path:'evidence/cp6-langfuse.png',fullPage:true});
 }
 console.log('Saved real '+mode+' UI screenshot.');
} catch(error) {
 if(page) await fs.writeFile('.work/'+mode+'-page-state.txt', JSON.stringify({url:page.url(),text:await page.locator('body').innerText().catch(()=>'' )}));
 console.error('Evidence capture failed ('+error.name+'); credentials omitted.');
 process.exitCode=1;
} finally { await fs.writeFile('.work/'+mode+'-ui-errors.txt',errors.join('\n')); await browser.close(); }
