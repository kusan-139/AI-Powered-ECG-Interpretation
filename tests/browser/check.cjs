'use strict';
// Test only the disposable loopback server created by tests.private_browser.
const {chromium} = require('../../.runtime/browser-test/node_modules/playwright-core');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const path = require('node:path');
const fs = require('node:fs');
const options = JSON.parse(fs.readFileSync(0, 'utf8'));
assert(Number.isInteger(options.port) && options.port > 0 && options.port <= 65535);
const base = 'http://127.0.0.1:' + options.port;
const lock = JSON.parse(fs.readFileSync('runs/ptbxl/workflow-v1/lock-with-optional.json','utf8'));
const steps = [];
let stage = 'launch';
const mark = name => {stage = name; process.stderr.write(name + '\n');};
const errors = [];
function code() {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now()/30000)));
  const mac = crypto.createHmac('sha1', Buffer.from(options.key,'hex')).update(counter).digest();
  return String((mac.readUInt32BE(mac[19] & 15) & 0x7fffffff) % 1000000).padStart(6,'0');
}

async function test(context) {
  await context.route('**/*', route => new URL(route.request().url()).origin === base ?
    route.continue() : route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  page.on('pageerror', error => errors.push(error.name));
  const go = async route => (await page.goto(base+route,{waitUntil:'domcontentloaded'})).status();
  const visible = sel => page.locator(sel).first().waitFor({state:'visible'});
  const absent = async sel => assert.equal(await page.locator(sel).count(),0);
  async function login(role, dest) {
    mark('signin '+role);
    await context.clearCookies();
    await go('/signin');
    await page.fill('input[name=username]','fixture-'+role);
    await page.fill('input[name=password]',options.password);
    if (role === 'owner') await page.fill('input[name=otp]',code());
    const submit = page.waitForResponse(r => new URL(r.url()).pathname === '/signin' && r.request().method()==='POST');
    await page.click('form.account-form button[type=submit]');
    const auth = await submit;
    assert.equal(await auth.request().headerValue('origin'),base);
    assert.equal(auth.status(),303);
    await page.waitForURL(base+dest);
    steps.push(stage);
  }
  async function predict(rate, arch, optional=false) {
    const dataset = arch ? 'ptbxl' : 'mitbih';
    mark(dataset+' '+rate+' '+(arch || 'beat')+(optional?' optional':''));
    assert.equal(await go('/'+dataset+'.html?role=researcher'),200);
    await page.waitForSelector('#upload-fields:enabled');
    if (arch) {
      await page.selectOption('#sample-rate',String(rate));
      await page.selectOption('#architecture',arch);
      if (optional) await page.check('#add-context');
    } else {
      assert.equal(await page.locator('#sample-rate option').count(),1);
      assert.equal(await page.inputValue('#sample-rate'),'360');
    }
    await page.setInputFiles('#waveform-file',path.resolve('examples/synthetic-ecg/synthetic-'+dataset+'-'+rate+'hz.csv'));
    await page.selectOption('#csv-unit','mV');
    await page.fill('input[name=example_id]','fixture');
    if (arch && await page.isVisible('#age')) {
      await page.fill('#age','53');
      await page.selectOption('#sex','1');
      if (arch!=='resnet1d') await page.fill('#weight','66');
    }
    const wait = page.waitForResponse(r=>r.url().startsWith(base+'/api/predict_ecg_'),{timeout:36000});
    await page.click('#waveform-form button[type=submit]');
    const response = await wait;
    const body = await response.json();
    if (!response.ok()) throw Error('prediction '+response.status()+' '+body.error?.code);
    await visible('#result-card:is([data-state=success],[data-state=abstention])');
    steps.push(stage);
    return body;
  }

  mark('anonymous and benchmark');
  await go('/admin');
  assert.equal(new URL(page.url()).pathname,'/signin');
  await go('/');
  await page.selectOption('#bench-rate','500');
  await page.selectOption('#bench-arch','resnet1d');
  await visible('a[href="/api/workflow/resnet1d-500-both-42"]');
  await page.getByText('Checkpoint SHA-256 '+lock['resnet1d-500-both-42'],{exact:true}).first().waitFor();
  steps.push(stage);

  await login('pending','/application');
  await go('/ptbxl.html');
  assert.equal(new URL(page.url()).pathname,'/application');
  assert.equal((await context.request.post(base+'/api/predict_ecg_ptbxl')).status(),403);
  await login('patient','/dashboard');
  assert.equal(await go('/admin'),403);
  assert.equal(await go('/reviews'),403);
  const patient = await predict(100,'transformer');
  assert.equal(await page.getAttribute('#ecg-app','data-view'),'patient');
  await absent('#feedback,#score-description,#explain,#comparison');
  const download = page.waitForEvent('download');
  await page.click('#download-result');
  const copy = JSON.parse(fs.readFileSync(await (await download).path(), 'utf8'));
  assert.equal(copy.request_id,patient.request_id);
  for (const key of ['receipt','scores','model','lineage']) assert(!(key in copy));
  for (const key of ['receipt','comparisons','scores','lineage']) assert(!(key in patient));
  mark('patient help');
  await go('/help');
  assert(!(await page.innerText('body')).includes('Submitting a review'));
  await page.fill('#help-question','What CSV file format can I upload?');
  await page.click('#help-chat button[type=submit]');
  await visible('#help-thread p');
  steps.push(stage);

  await login('researcher','/dashboard');
  assert.equal(await go('/admin'),403);
  const models = new Set();
  let explained = false;
  let review;
  for (const rate of [100,500]) {
    const result = await predict(rate,'transformer');
    const all = [result,...result.comparisons];
    assert.equal(all.length,3);
    await visible('#comparison table');
    assert.equal(await page.locator('#comparison table button').count(),3);
    await page.click('#lead-next');
    await page.click('#zoom-in');
    const lead = await page.innerText('#lead-indicator');
    for (const r of all) {
      assert.equal(r.lineage.raw_input_sha256,result.lineage.raw_input_sha256);
      assert.equal(r.model.checkpoint_sha256,lock[r.model.candidate]);
      models.add(r.model.candidate);
      await page.selectOption('#architecture',r.model.architecture);
      assert.equal(await page.inputValue('#review-choice'), r.request_id);
      assert.equal(await page.innerText('#lead-indicator'),lead);
      if (!explained && r.model.methods.includes('ig')) {
        mark('waveform attribution');
        await page.selectOption('#method','ig');
        await page.check('#explain');
        await page.locator('#map-status').filter({hasText:'percentile scale'}).waitFor({timeout:35000});
        await page.uncheck('#explain');
        explained = true;
        steps.push(stage);
      }
    }
    if (rate===100) {
      mark('save comparison review');
      const selected = all.at(-1);
      await page.selectOption('#verdict','incorrect');
      await page.selectOption('#review-labels select[name=MI]','uncertain');
      await page.selectOption('#review-labels select[name=CD]',selected.decision.labels.includes('CD')?'absent':'present');
      await page.check('#retain');
      const wait = page.waitForResponse(base+'/api/feedback');
      await page.click('#save-review');
      const saved = await (await wait).json();
      assert.equal(saved.status,'pending');
      review = saved.review_id;
      await page.locator('#save-status').filter({hasText:'Saved'}).waitFor();
      const detail = await (await context.request.get(base+'/api/reviews/'+review)).json();
      assert.equal(detail.payload.request_id,selected.request_id);
      assert.equal(detail.payload.model.checkpoint_sha256,selected.model.checkpoint_sha256);
      steps.push(stage);
    }
  }
  assert(explained);
  const both = await predict(500,'resnet1d');
  assert.equal(both.model.context.height,null);
  assert.equal(both.model.context.weight,null);
  await page.fill('#height','165');
  assert(!(await page.isVisible('#feedback')));
  const extra = await predict(500,'bilstm',true);
  assert.equal(extra.model.candidate,'bilstm-500-weight-42');
  assert.equal(extra.model.checkpoint_sha256,lock[extra.model.candidate]);
  models.add(extra.model.candidate);
  assert.equal(models.size,7);
  await predict(360,null);
  await visible('#feedback');
  await go('/reviews');
  await visible('article strong');
  await login('owner','/admin');
  mark('adjudicate pending review');
  await visible('#training');
  await page.click('a[href="/admin/reviews/'+review+'"]');
  await visible('button[value=uncertain]');
  await page.locator('form').filter({has:page.locator('button[value=uncertain]')}).locator('input[name=reason]').fill('Synthetic adjudication');
  await page.click('button[value=uncertain]');
  await page.getByText(/uncertain/i).first().waitFor();
  await login('researcher','/dashboard');
  await go('/reviews');
  assert.equal(await page.innerText('article strong'),'Uncertain');
  steps.push('adjudication reflected in researcher history');
  assert.equal(errors.length,0);
  return {steps,models:[...models],checkpoints:lock,page_errors:errors.length};
}

(async()=>{
  const context = await chromium.launchPersistentContext(path.join(options.tmp,'profile'),{
    executablePath: path.join(process.env['ProgramFiles(x86)'],'Microsoft/Edge/Application/msedge.exe'),
    headless:true, acceptDownloads:true, downloadsPath:options.tmp, serviceWorkers:'block',
    args:['--disk-cache-dir='+path.join(options.tmp,'cache'),'--disable-background-networking',
      '--disable-sync','--no-first-run','--disable-breakpad','--disable-crash-reporter',
      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']
  });
  try {
    const evidence = await test(context);
    process.stdout.write(JSON.stringify({...evidence,edge:context.browser().version()}));
  } finally {await context.close();}
})().catch(error=>{
  const where=String(error.stack).match(/check\.cjs:\d+:\d+/);
  process.stderr.write(stage+' failed '+error.name+' '+(where?.[0] || '')+' '+error.message.split('\n')[0].slice(0,120)+'\n');
  process.exitCode=1;
});
