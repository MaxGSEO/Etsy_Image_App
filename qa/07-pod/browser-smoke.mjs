import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdir, mkdtemp, readFile, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {setTimeout as wait} from 'node:timers/promises';
import {fileURLToPath} from 'node:url';

const qa = path.dirname(fileURLToPath(import.meta.url));
const evidence = path.join(qa, 'run', 'evidence');
await mkdir(evidence, {recursive: true});
const profile = await mkdtemp(path.join(qa, 'run', 'chrome-'));
const origin = 'http://127.0.0.1:8917';
const chrome = process.env.POD_CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const browser = spawn(chrome, [
  '--headless=new', '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1',
  '--user-data-dir=' + profile, '--proxy-server=http://127.0.0.1:1',
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
  '--disable-background-networking', '--disable-component-update', '--disable-sync',
  '--disable-extensions', '--no-first-run', '--no-default-browser-check', 'about:blank',
], {windowsHide: true, stdio: 'ignore'});
let ws;
const pending = new Map();
const requests = new Set();
const errors = [];
let seq = 0;

async function until(fn) {
  for (let attempt = 0; attempt < 80; attempt++) {
    const value = await fn();
    if (value) return value;
    await wait(150);
  }
  console.log(errors, await evaluate("document.body.innerText.slice(0, 900)"));
  throw new Error('Chrome or the page did not complete the requested check.');
}

function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, {resolve, reject});
    ws.send(JSON.stringify({id, method, params}));
  });
}

async function evaluate(expression) {
  const response = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
  if (response.exceptionDetails) throw new Error(response.exceptionDetails.text);
  return response.result.value;
}

async function screenshot(name) {
  const capture = await send('Page.captureScreenshot', {format: 'png', captureBeyondViewport: false});
  await writeFile(path.join(evidence, name), Buffer.from(capture.data, 'base64'));
}

try {
  const port = await until(async () => {
    const data = await readFile(path.join(profile, 'DevToolsActivePort'), 'utf8').catch(() => '');
    return data.split('\n')[0];
  });
  const [tab] = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
  ws = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, {once: true});
    ws.addEventListener('error', reject, {once: true});
  });
  ws.addEventListener('message', ({data}) => {
    const message = JSON.parse(data);
    if (message.id) {
      const call = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) call.reject(new Error(message.error.message));
      else call.resolve(message.result);
    } else if (message.method === 'Network.requestWillBeSent') {
      requests.add(message.params.request.url);
    } else if (message.method === 'Runtime.exceptionThrown') {
      errors.push(message.params.exceptionDetails.text);
    }
  });
  await send('Runtime.enable');
  await send('Network.enable');
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: 1440, height: 980, deviceScaleFactor: 1, mobile: false,
  });
  await send('Network.setBlockedURLs', {urls: ['https://*']});
  await send('Page.navigate', {url: origin + '/'});
  await until(() => evaluate("document.querySelector('#podLabLink')?.hidden === false"));
  await evaluate("document.querySelector('#podLabLink').click()");
  await until(() => evaluate("document.querySelector('#sourceHint').textContent.length"));
  for (const source of ['apify', 'scrapier']) {
    assert.equal(await evaluate(`(() => {
      const form = document.querySelector('#podSearch');
      form.elements.source.value = '${source}';
      form.elements.source.dispatchEvent(new Event('change'));
      return !document.querySelector('#podUrls').hidden && form.querySelector('button').disabled &&
        form.elements.urls.required === ('${source}' === 'scrapier');
    })()`), true);
  }
  await evaluate("document.querySelector('#tryGarden').click()");
  await until(() => evaluate("document.querySelectorAll('#podProducts article').length === 4"));
  assert.equal(await evaluate("document.querySelectorAll('#podProducts input[type=checkbox]:disabled').length"), 1);
  await evaluate(`[...document.querySelectorAll('#podProducts input[type=checkbox]:enabled')].forEach(box => box.click());
    document.querySelector('#podSave [name=buyer_group]').value = 'Balcony gardeners';
    document.querySelector('#podSave [name=test]').value = 'Compare lettering and text-free designs';`);
  await screenshot('pod-explore.png');
  await evaluate("document.querySelector('#podSave').requestSubmit()");
  await until(() => evaluate("!!document.querySelector('#podSaved article')"));
  await send('Page.reload');
  await until(() => evaluate("!!document.querySelector('#podSaved article')"));
  await evaluate("document.querySelector('[data-panel=saved]').click()");
  await evaluate("document.querySelector('#podSaved button').click()");
  await until(() => evaluate("document.querySelectorAll('#podProducts input:checked').length === 3"));
  await send('Emulation.setDeviceMetricsOverride', {
    width: 390, height: 844, deviceScaleFactor: 1, mobile: true,
  });
  await screenshot('pod-explore-mobile.png');
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), true);
  await evaluate("document.querySelector('[data-panel=saved]').click()");
  await evaluate("document.querySelector('#podSaved button:last-child').click()");
  await until(() => evaluate("document.querySelector('#concepts').hidden === false"));
  assert.equal(await evaluate("document.querySelector('#ideate [name=buyer_group]').value"), 'Balcony gardeners');
  await evaluate(`document.querySelector('#ideate [name=placement]').value='Front';
                  document.querySelector('#ideate [name=target_blank]').value='T-shirt';
                  document.querySelector('#ideate').requestSubmit()`);
  await until(() => evaluate("!!document.querySelector('#concept h3')"));
  await evaluate("document.querySelector('#modeBtnGallery').click()");
  assert.equal(await evaluate("document.querySelector('#podWorkspace').classList.contains('hidden')"), true);
  await evaluate("document.querySelector('#podLabLink').click()");
  assert.deepEqual(errors, []);
  assert.ok([...requests].every(url => url.startsWith(origin + '/') || url.startsWith('https://fonts.')));
  const result = {desktop: 'passed', mobile: 'passed', keyword: 'gardening shirt', selected: 3,
    reopenedOpportunity: 'passed', concepts: 'passed', shellSwitch: 'passed', javascriptExceptions: errors};
  await writeFile(path.join(evidence, 'browser-smoke.json'), JSON.stringify(result, null, 2) + '\n');
  console.log(result);
} finally {
  ws?.close();
  browser.kill();
}
