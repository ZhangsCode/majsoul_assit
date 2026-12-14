/* UTF-8 JSON Lines adapter. The policy modules never read stdin or write stdout. */
'use strict';
const readline = require('node:readline');
const engines = new Map([
  ['rules', () => require('./rules/policy.js')],
  ['kobalab', () => require('./kobalab.js')]
]);
const key = process.argv[2] || 'rules';
if (!engines.has(key)) throw new Error('Unknown decision engine');
const {advise} = engines.get(key)();

function handle(line) {
  let id = null;
  try {
    if (Buffer.byteLength(line, 'utf8') > 32768) throw new Error();
    const request = JSON.parse(line);
    if (request.version !== 1 || !Number.isSafeInteger(request.id) || request.id < 1 ||
        !request.state || typeof request.state !== 'object' || Array.isArray(request.state)) {
      throw new Error();
    }
    id = request.id;
    return {version:1, id, advice:advise(request.state)};
  } catch {
    return {version:1, id, advice:{ok:false, message:'引擎无法解析牌面'}};
  }
}

const input = readline.createInterface({input:process.stdin, crlfDelay:Infinity});
input.on('line', line => process.stdout.write(JSON.stringify(handle(line)) + '\n'));
