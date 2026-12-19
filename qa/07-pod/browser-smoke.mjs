import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp, readFile, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {setTimeout as wait} from 'node:timers/promises';
import {fileURLToPath} from 'node:url';

const qa = path.dirname(fileURLToPath(import.meta.url));
const evidence = path.join(qa, 'run', 'evidence');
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
  await send('Page.navigate', {url: origin + '/pod-lab'});
  await until(() => evaluate("document.querySelector('#counts')?.textContent.includes('3 products')"));
  assert.ok(!(await evaluate("document.querySelector('#counts').textContent")).includes('\u00c2'));
  await screenshot('pod-library-desktop.png');
  await evaluate(`document.querySelector('#filters [name="search"]').value = 'roots dawn';
                  document.querySelector('#filters').requestSubmit()`);
  await until(() => evaluate("document.querySelector('#counts').textContent.includes('2 phrase occurrences')"));
  assert.equal(await evaluate("document.querySelectorAll('#observations article').length"), 2);
  const brief = JSON.parse(await readFile(path.join(evidence, 'concept-brief.json'), 'utf8'));
  await evaluate(`const picker = document.querySelector('#versions');
                  picker.value = '${brief.concept_id}/1';
                  picker.dispatchEvent(new Event('change', {bubbles: true}));`);
  await until(() => evaluate("document.querySelector('#validation').textContent.includes('Validation passed')"));
  assert.equal(await evaluate("document.querySelector('#prepare button[value=handoff]').disabled"), false);
  await send('Emulation.setDeviceMetricsOverride', {
    width: 390, height: 844, deviceScaleFactor: 1, mobile: true,
  });
  await evaluate("document.querySelector('#concept').scrollIntoView()");
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true);
  await screenshot('pod-concept-mobile.png');
  assert.deepEqual(errors, []);
  assert.ok([...requests].every(url => url.startsWith(origin + '/')), 'Only loopback requests are permitted');
  const result = {desktop: 'passed', mobile: 'passed', filter: 'passed', reopenedConcept: 'passed',
    javascriptExceptions: errors, requestOrigins: [...new Set([...requests].map(url => new URL(url).origin))]};
  await writeFile(path.join(evidence, 'browser-smoke.json'), JSON.stringify(result, null, 2) + '\n');
  console.log(result);
} finally {
  ws?.close();
  browser.kill();
}
