// Local transport adapted from Anthropic记忆系统复现/local-run/bridge.cjs.
// Anthropic Cookbook, Notebook cell 24, output. See README.md and LICENSE.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const vm = require('node:vm');
const {setTimeout: sleep} = require('node:timers/promises');

const digest = '2e3d52ca2ff61559cb35a5400886b8606b74c804698bb02e4de5e7f35fd9431b';
function loadLead() {
  const bytes = fs.readFileSync(path.join(__dirname, 'lead-workflow.js'));
  if (crypto.createHash('sha256').update(bytes).digest('hex') !== digest)
    throw Error('Unrecognized workflow');
  const script = bytes.toString('utf8');
  const head = /^let files = \[[\s\S]*?\];\nlet memDir = "[^"]+";\nlet groupSize = 20;\n/;
  if (!head.test(script)) throw Error('Unrecognized workflow parameters');
  // Only fixed program text enters vm. All three runtime values arrive as arguments.
  const adapted = script.replace(head,
    'let files = config.files;\nlet memDir = config.memDir;\nlet groupSize = config.groupSize;\n');
  return vm.runInNewContext('(async (step,config)=>{\n' + adapted + '\n})',
    Object.create(null), {timeout: 1000, contextCodeGeneration: {strings: false, wasm: false}});
}

function directory(name, create = false) {
  if (create && !fs.existsSync(name)) fs.mkdirSync(name);
  if (!fs.lstatSync(name).isDirectory()) throw Error('Expected a local run directory');
}

function readObject(name) {
  const info = fs.lstatSync(name);
  if (!info.isFile() || info.size > 4 * 1024 * 1024) throw Error('Invalid JSON file: ' + name);
  try {
    const data = JSON.parse(fs.readFileSync(name, 'utf8').replace(/^\uFEFF/, ''));
    if (data && typeof data === 'object' && !Array.isArray(data)) return data;
  } catch {}
  throw Error('Invalid JSON object: ' + name);
}

function config() {
  const obj = readObject('manifest.json');
  const {files, memDir, groupSize} = obj;
  if (Object.keys(obj).sort().join(',') !== 'files,groupSize,memDir' ||
      !Number.isSafeInteger(groupSize) || groupSize < 1 ||
      !Array.isArray(files) || !files.length ||
      typeof memDir !== 'string' || !/^[\p{L}\p{N}_-]+$/u.test(memDir) || /^(inputs|threads)$/i.test(memDir))
    throw Error('Invalid manifest');
  directory('inputs');
  const seen = new Set();
  for (const file of files) {
    if (typeof file !== 'string' || !/^inputs\/[\p{L}\p{N}_-][\p{L}\p{N}_. -]*\.(txt|md)$/iu.test(file) ||
        seen.has(file.toLowerCase()) || !fs.lstatSync(file).isFile())
      throw Error('Invalid or duplicate input');
    seen.add(file.toLowerCase());
  }
  return obj;
}

let journal;
const log = (event, info) => fs.writeSync(journal, JSON.stringify({
  time: new Date().toISOString(), event, info
}) + '\n', null, 'utf8');

function write(name, obj) {
  // Make each task visible only after the entire JSON is ready.
  if (fs.existsSync(name)) throw Error('Existing run artifact: ' + name);
  const tmp = name + '.part';
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 2) + '\n', {flag: 'wx'});
  fs.renameSync(tmp, name);
}

async function run() {
  const lead = loadLead();
  const params = config();
  const timeout = Number(process.env.DREAM_BRIDGE_TIMEOUT_MS ?? 180 * 60000);
  if (!Number.isSafeInteger(timeout) || timeout < 1) throw Error('Invalid bridge timeout');
  if (fs.existsSync('events.jsonl') || fs.existsSync('workflow-result.json') ||
      fs.existsSync('workflow-result.json.part')) throw Error('Recorded run exists');
  directory('threads', true);
  directory(params.memDir, true);
  if (fs.readdirSync('threads').some(n => /\.(task|result)\.json(\.part)?$/i.test(n)))
    throw Error('Recorded thread artifacts exist');
  // Exclusive creation is also the inter-process lock. Never overwrite a completed or failed run.
  journal = fs.openSync('events.jsonl', 'wx');
  let next = 0, fatal;
  const step = {
    async workflow(w) {
      log('workflow', w.name);
      let result;
      for (const phase of w.phases) {
        log('phase', phase.title);
        result = await phase.run(step, result);
        if (fatal) throw fatal;
        log('completed', phase.title);
      }
      return result;
    },
    async parallel(items, fn) {
      return Promise.all(items.map(async item => {
        try { return {ok: true, value: await fn(item)}; }
        catch (e) {
          if (fatal) throw fatal;
          return {ok: false, reason: e.message};
        }
      }));
    },
    async agent(task) {
      const organizer = task.agent === 'memory-organizer';
      const id = organizer ? 'organizer' : String(next++).padStart(2, '0');
      const base = 'threads/' + id;
      const result = base + '.result.json';
      try {
        if (fs.existsSync(result)) throw Error('Premature result for ' + id);
        write(base + '.task.json', task);
        log('task', id);
        const deadline = performance.now() + timeout;
        while (!fs.existsSync(result)) {
          if (fatal) throw fatal;
          const left = deadline - performance.now();
          if (left <= 0) throw Error('No result for ' + id);
          await sleep(Math.min(35, left));
        }
        if (fatal) throw fatal;
      } catch (e) {
        fatal = e;
        throw e;
      }
      // Host replies are parsed only as data. Agent-level failures follow the recorded Lead policy.
      const reply = readObject(result);
      if (typeof reply.error === 'string' && reply.error) throw Error(reply.error);
      const valid = organizer ?
        Number.isSafeInteger(reply.index_entries) && reply.index_entries >= 0 &&
          Array.isArray(reply.changes) && reply.changes.every(change => typeof change === 'string') :
        typeof reply.summary === 'string' && reply.summary.trim();
      if (!valid) throw Error('Bad return type ' + id);
      log('returned', id);
      return reply;
    }
  };
  const result = await lead(step, params);
  write('workflow-result.json', result);
  log('end', result);
  console.log(JSON.stringify(result));
}

run().catch(err => {
  if (journal !== undefined) log('failure', err.message);
  console.error(err.message);
  process.exitCode = 1;
}).finally(() => {
  if (journal !== undefined) fs.closeSync(journal);
});
