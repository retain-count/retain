import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
import { once } from 'node:events';
import { readFile, stat } from 'node:fs/promises';
import http from 'node:http';
import { after, before, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { address } from '../src/abi.mjs';
import { Rpc } from '../src/rpc.mjs';
import { CELL_IMPL, CHAIN_ID, ESCROW, LENS, MIN_HYPE, RETAIN, WAD, ZERO } from '../src/constants.mjs';

const run = promisify(execFile);
const bin = fileURLToPath(new URL('../bin/retain-mcp.mjs', import.meta.url));
const cli = fileURLToPath(new URL('../../contracts/script/retain_cli.py', import.meta.url));
const sample = (byte) => `0x${byte.repeat(20)}`;
const TOKEN = sample('ab'), LENDER = sample('23'), BORROWER = sample('d5'), CELL = sample('af'), ENDED_CELL = sample('fa');
const HASH = `0x${'ef'.repeat(32)}`;
const BLOCK = 22000000, NOW = 1796900000, MATURITY = NOW + 7 * 86400;
const TAG = `0x${BLOCK.toString(16)}`;
const CLONE = `0x363d3d373d3d3d363d73${CELL_IMPL.slice(2)}5af43d82803e903d91602b57fd5bf3`;
const PRICE = WAD / 20n, AVAILABLE = 2n * WAD, REPAY = 104n * WAD / 100n;
const DEPOSIT = 9000n * WAD, COMMITMENT = WAD / 1000n, TOP_UP = 14n * WAD / 100n;
const COUNT = 20n * WAD;
const ZERO_RES = [0, 0, 0, 0, 0, ZERO, 0];
const offer = [LENDER, 7, 400, TOKEN, PRICE, MIN_HYPE, AVAILABLE];
const loan = [BORROWER, 1, MATURITY, LENDER, TOKEN, CELL, COUNT, REPAY];
const endedLoan = [BORROWER, 2, MATURITY, LENDER, TOKEN, ENDED_CELL, COUNT, REPAY];
const reservation = [1, WAD - WAD / 10n, DEPOSIT, 0, 0, ZERO, 0];
const term = [1, LENDER, 1, MATURITY, TOKEN, 500, 7 * 86400, 50, PRICE, AVAILABLE, 0, 50_000n * WAD];
const proto = [ESCROW, CELL_IMPL, RETAIN, LENDER, 10_000n * WAD, 50_000n * WAD, 3, 3, 1, MIN_HYPE, MIN_HYPE, 5000, 2000, NOW];
const word = (value) => BigInt(value).toString(16).padStart(64, '0');
const encode = (...values) => `0x${values.map(word).join('')}`;
const array = (items) => encode(32, items.length, ...items.flat());
const stringResult = (text) => `${encode(32, Buffer.byteLength(text))}${Buffer.from(text).toString('hex').padEnd(64, '0')}`;
const bars = Buffer.alloc(730 * 6);
for (let i = 0; i < 730; i++) bars.writeInt16LE(i > 290 && i < 320 ? -180 : 0, i * 6);

let server;
let base;
const calls = [];
let onChain = CHAIN_ID;
let badCode = false;
let underfunded = false;
let dirtyClosedCell = false;
let returnLargeBody = false;
let dataUnavailable = false;
let invalidEscrow = false;
let rpcError = null;

function reply({ method, params }) {
  if (method === 'eth_chainId') return `0x${onChain.toString(16)}`;
  if (method === 'eth_blockNumber') return TAG;
  if (method === 'eth_getBlockByNumber') {
    assert.deepEqual(params, [TAG, false]);
    return { number: TAG, timestamp: `0x${NOW.toString(16)}`, baseFeePerGas: '0x3b9aca00', hash: HASH };
  }
  assert.equal(params[1], TAG);
  if (method === 'eth_getCode') {
    if ([CELL, ENDED_CELL].includes(params[0])) return badCode ? `0x${'ef'.repeat(45)}` : CLONE;
    return '0x01';
  }
  assert.equal(method, 'eth_call');
  const { to, data, from } = params[0];
  const selector = data.slice(2, 10);
  const words = data.slice(10).match(/.{64}/g)?.map((value) => BigInt(`0x${value}`)) ?? [];
  if (from) {
    if (selector === '095ea7b3') return encode(1);
    if (rpcError) return { error: rpcError };
    return '0x';
  }
  switch (selector) {
    case '0b88f3a2':
      assert.equal(to, LENS);
      return encode(...(invalidEscrow ? [ZERO, ...proto.slice(1)] : proto));
    case '97d6eb19':
      assert.equal(to, LENS);
      return array([[1, ...offer], [2, ...offer.slice(0, -1), 0], [3, ...offer.slice(0, -1), 0]]);
    case '8a72ea6a':
      assert.equal(to, ESCROW);
      return encode(...offer);
    case 'e1ec3c68': {
      assert.equal(to, ESCROW);
      if (words[0] === 99n) return encode(ZERO, 0, 0, ZERO, ZERO, ZERO, 0, 0);
      return encode(...(words[0] === 3n ? endedLoan : loan));
    }
    case '86b20104': {
      assert.equal(to, LENS);
      const loans = [[1, ...loan, ...ZERO_RES, 1, 0], [2, ...loan, ...reservation, 2, 0],
        [3, ...endedLoan, ...ZERO_RES, 0, 0]];
      return array(loans.slice(Number(words[0]) - 1, Number(words[0] - 1n + words[1])));
    }
    case '067cf832': return encode(...(words[0] === 2n ? reservation : ZERO_RES));
    case '9e89a9f0': return encode(CELL_IMPL);
    case 'dc6d0271': return encode(RETAIN);
    case '2f3c33ba': return encode(1, WAD, REPAY, MATURITY);
    case '80f66064': return array([term]);
    case 'dd6bd090': return encode(1, 1, 1, 9n * WAD / 10n, COMMITMENT, DEPOSIT, 9n * WAD / 10n, TOP_UP, WAD, MATURITY);
    case '70a08231':
      assert.equal(to, TOKEN);
      if (words[0] === BigInt(ENDED_CELL)) return encode(dirtyClosedCell ? COUNT : 0);
      assert.equal(words[0], BigInt(CELL));
      return encode(underfunded ? COUNT - 1n : COUNT + 1n);
    case 'dd62ed3e': return encode(0);
    case '313ce567': return encode(18);
    case '95d89b41': return stringResult('MONTRA');
    default: throw new Error(`Unexpected selector ${selector}`);
  }
}

before(async () => {
  server = http.createServer(async (req, res) => {
    let body = '';
    for await (const chunk of req) body += chunk;
    const request = body ? JSON.parse(body) : undefined;
    calls.push({ path: req.url, ua: req.headers['user-agent'], remoteFamily: req.socket.remoteFamily, request });
    const respond = (doc) => res.end(JSON.stringify(doc));
    if (returnLargeBody && req.url === '/site_data.json') {
      res.writeHead(200, { 'Content-Length': 32 * 1024 * 1024 + 1 });
      res.end('{}');
    } else if (dataUnavailable && req.url === '/live.json') {
      res.writeHead(403).end();
    } else if (req.url === '/live.json') {
      respond({ chainId: CHAIN_ID, escrow: ESCROW, block: BLOCK, offers: [{ id: 1, lender: LENDER, collateral: TOKEN, source: 'EXTERNAL' }],
        filledOffers: [{ id: 2, lender: LENDER, collateral: TOKEN, source: 'OPERATOR-PILOT' }],
        offerSummary: { totalCount: 3, openCount: 1, filledCount: 1, sealedLoans: 3, activeLoans: 2, repaidLoans: 1, defaultedLoans: 0 } });
    } else if (req.url === '/site_data.json') {
      respond({ asof: { block: BLOCK - 50, t: NOW - 10 }, tokens: [
        { a: TOKEN, s: 'MONTRA', dec: 18, pxH: 0.1, dd7: -0.8, liq: 1200, h1: { t0: NOW - 720 * 3600, dt: 3600, l0: -13000, d: bars.toString('base64') } },
        { a: sample('bc'), s: 'MONTRA', dec: 6, pxH: 500, liq: 200 },
      ] });
    } else if (req.url !== '/' || request === undefined) {
      res.writeHead(404).end();
    } else {
      try {
        const single = (item) => {
          const result = reply(item);
          return { jsonrpc: '2.0', id: item.id, ...(result?.error ? result : { result }) };
        };
        respond(Array.isArray(request) ? request.map(single) : single(request));
      } catch (error) {
        res.writeHead(500).end(String(error));
      }
    }
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  base = `http://localhost:${server.address().port}`;
});
after(async () => {
  if (!server?.listening) return;
  server.close();
  await once(server, 'close');
});

const message = (id, method, params) => ({ jsonrpc: '2.0', id, method, params });
const tool = (id, name, args) => message(id, 'tools/call', { name, arguments: args });

async function stdio(messages) {
  const child = spawn(process.execPath, [bin], {
    env: { ...process.env, RETAIN_RPC_URL: base, RETAIN_DATA_URL: base }, stdio: ['pipe', 'pipe', 'pipe'],
  });
  let out = '', err = '';
  child.stdout.setEncoding('utf8').on('data', (text) => { out += text; });
  child.stderr.setEncoding('utf8').on('data', (text) => { err += text; });
  child.stdin.end(messages.map((line) => `${typeof line === 'string' ? line : JSON.stringify(line)}\n`).join(''));
  const [code] = await once(child, 'close');
  assert.equal(code, 0, err);
  assert.equal(err, '');
  assert.ok(out.endsWith('\n'));
  const frames = out.trimEnd().split('\n').map((line) => JSON.parse(line));
  assert.equal(out, `${frames.map((line) => JSON.stringify(line)).join('\n')}\n`);
  for (const frame of frames) assert.equal(frame.jsonrpc, '2.0');
  return frames;
}

function result(frame) {
  assert.ok(frame.result && !frame.result.isError, JSON.stringify(frame));
  assert.deepEqual(JSON.parse(frame.result.content[0].text), frame.result.structuredContent);
  return frame.result.structuredContent;
}

test('Stdio lifecycle, version negotiation, discovery, resources and errors', async () => {
  const frames = await stdio([
    message(1, 'initialize', { protocolVersion: '2025-03-26' }), { jsonrpc: '2.0', method: 'notifications/initialized' },
    message(2, 'ping'), message(3, 'initialize', { protocolVersion: '2024-11-05' }),
    message(4, 'initialize', { protocolVersion: 'unknown' }), message(5, 'tools/list'), message(6, 'resources/list'),
    message(7, 'resources/read', { uri: 'retain://protocol/summary' }),
    message(8, 'resources/read', { uri: 'retain://protocol/contracts' }),
    message(9, 'unsupported'), message(10, 'resources/read', { uri: 'retain://other' }), '{',
    message(11, 'tools/call', { name: 'unknown' }),
  ]);
  assert.deepEqual(frames.map((frame) => frame.id), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, null, 11]);
  assert.deepEqual(frames[0].result, { protocolVersion: '2025-03-26', capabilities: { tools: {}, resources: {} },
    serverInfo: { name: 'retain-mcp', version: '1.0.0' } });
  assert.deepEqual(frames[1].result, {});
  assert.equal(frames[2].result.protocolVersion, '2024-11-05');
  assert.equal(frames[3].result.protocolVersion, '2025-06-18');
  assert.deepEqual(frames[4].result.tools.map((entry) => entry.name), [
    'retain_status', 'retain_offers', 'retain_loans', 'retain_verify_cell', 'retain_quote_lender', 'retain_build_tx',
  ]);
  for (const entry of frames[4].result.tools) assert.deepEqual(entry.annotations, {
    readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true,
  });
  assert.equal(frames[5].result.resources.length, 2);
  assert.match(frames[6].result.contents[0].text, /45-byte EIP-1167/);
  assert.equal(JSON.parse(frames[7].result.contents[0].text).contracts.RetainEscrow, ESCROW);
  assert.deepEqual(frames.slice(8).map((frame) => frame.error.code), [-32601, -32002, -32700, -32602]);
  assert.match((await run(process.execPath, [bin, '--help'])).stdout, /stdio/);
  assert.equal((await run(process.execPath, [bin, '--version'])).stdout.trim(), 'retain-mcp 1.0.0');
});

test('Status, offers, loan filters and quotes use pinned reads and tagged data', async () => {
  const from = calls.length;
  const quoteArgs = { token: 'montra', ltv: 0.45, termDays: 7, rateBps: 400, sizeHype: 1 };
  const [status, direct, offers, all, loans, detail, quote] = (await stdio([
    tool(1, 'retain_status', { rpcUrl: base, dataUrl: base }), tool(2, 'retain_status', { rpcOnly: true }),
    tool(3, 'retain_offers', { token: TOKEN }), tool(4, 'retain_offers', { includeAll: true, token: 'MONTRA' }),
    tool(5, 'retain_loans', { activeOnly: true }), tool(6, 'retain_loans', { loanId: 2 }),
    tool(7, 'retain_quote_lender', quoteArgs),
  ])).map(result);
  for (const row of [status, direct, offers, all, loans, detail, quote]) {
    assert.equal(row.chainId, CHAIN_ID);
    assert.equal(row.block.number, BLOCK);
  }
  assert.equal(status.offerSummary.cancelledCount, 1);
  assert.equal(status.protocol.retainToken, RETAIN);
  assert.equal(direct.offerSummary, null);
  assert.equal(offers.offers[0].availableWei, String(AVAILABLE));
  assert.equal(offers.offers[0].borrowUrl, `https://retaincount.xyz/#borrow?token=${TOKEN}`);
  assert.deepEqual(all.offers.map((row) => row.state), ['OPEN', 'FILLED', 'CANCELLED']);
  assert.deepEqual(all.offers.map((row) => row.source), ['EXTERNAL', 'OPERATOR-PILOT', null]);
  assert.deepEqual(loans.loans.map((row) => row.id), [1, 2]);
  assert.equal(detail.loans[0].count, '20');
  assert.equal(detail.loans[0].repayAmountHype, '1.04');
  assert.equal(detail.loans[0].rc, 2);
  assert.equal(detail.loans[0].reservation.lineId, 1);
  assert.equal(quote.token.address, TOKEN);
  assert.equal(quote.hypePerTokenWei, '45000000000000000');
  assert.equal(quote.kWei, String(REPAY - 1n));
  assert.equal(quote.priceSnapshot.block, BLOCK - 50);
  assert.equal(quote.history.closes, 721);
  assert.equal(quote.history.starts, 553);
  assert.ok(quote.history.endedBelowK > 0);
  assert.equal(quote.scenarios[0].lenderHoldsHype, quote.kHype);
  assert.equal(quote.scenarios[3].lenderHoldsHype, quote.scenarios[3].collateralValueHype);
  assert.match(quote.stakingNotice, /1,000 MONTRA/);
  assert.equal(quote.buildTx.action, 'create-offer');
  assert.equal(quote.buildTx.hypePerTokenWei, quote.hypePerTokenWei);
  const recent = calls.slice(from);
  assert.equal(recent.filter((row) => row.path === '/live.json').length, 3);
  assert.equal(recent.filter((row) => row.request?.method === 'eth_chainId').length, 7);
  assert.ok(recent.every((row) => row.remoteFamily === 'IPv4' && row.ua === 'retain-mcp/1.0.0'));
});

test('Cell checks reject wrong runtime, short collateral and nonempty ended cells', async () => {
  const verify = async (loanId) => result((await stdio([tool(1, 'retain_verify_cell', { loanId })]))[0]);
  const active = await verify(1);
  assert.equal(active.passed, true);
  assert.equal(active.codeBytes, 45);
  assert.equal(active.exactBalanceMatch, false);
  try {
    badCode = true;
    assert.equal((await verify(1)).codeMatches, false);
    badCode = false;
    underfunded = true;
    assert.equal((await verify(1)).passed, false);
    underfunded = false;
    assert.equal((await verify(3)).passed, true);
    dirtyClosedCell = true;
    assert.equal((await verify(3)).passed, false);
    dirtyClosedCell = false;
    assert.equal((await verify(99)).passed, false);
  } finally { badCode = underfunded = dirtyClosedCell = false; }
});

const actions = [
  ['create-offer', { collateral: TOKEN, hypePerTokenWei: String(PRICE), termDays: 7, rateBps: 400,
    minBorrowWei: String(MIN_HYPE), amountWei: String(AVAILABLE) }, ['--collateral', TOKEN, '--hype-per-token-wei', String(PRICE),
    '--term-days', '7', '--rate-bps', '400', '--min-borrow-wei', String(MIN_HYPE), '--amount-wei', String(AVAILABLE)]],
  ['borrow', { offerId: '1', countWei: String(COUNT), minPrincipalWei: '1000000000000000000' },
    ['--offer-id', '1', '--count-wei', String(COUNT), '--min-principal-wei', '1000000000000000000']],
  ['repay', { loanId: 1 }, ['--loan-id', '1']],
  ['cancel-offer', { offerId: 1 }, ['--offer-id', '1']],
  ['claim-default', { loanId: 1 }, ['--loan-id', '1']],
  ['reserve-roll', { loanId: 1, lineId: 1 }, ['--loan-id', '1', '--line-id', '1']],
  ['execute-roll', { loanId: 2 }, ['--loan-id', '2']],
];

test('Python CLI and MCP match every destination, wei value and calldata byte', async (t) => {
  for (const [action, args, cliArgs] of actions) await t.test(action, async () => {
    const cliResult = JSON.parse((await run('python3', ['-B', cli, 'build-tx', action, '--json', '--rpc-url', base, ...cliArgs])).stdout);
    const mcp = result((await stdio([tool(1, 'retain_build_tx', { ...args, action, rpcUrl: base })]))[0]);
    assert.equal(mcp.block.number, BLOCK);
    assert.equal(mcp.unsigned, true);
    assert.equal(mcp.broadcast, false);
    assert.equal(mcp.transactions.length, cliResult.transactions.length);
    for (const [i, tx] of mcp.transactions.entries()) {
      const expected = cliResult.transactions[i];
      assert.deepEqual(Buffer.from(tx.to.slice(2), 'hex'), Buffer.from(expected.to.slice(2), 'hex'));
      assert.equal(tx.valueWei, expected.value);
      assert.equal(tx.data, expected.data);
      assert.deepEqual(Buffer.from(tx.data.slice(2), 'hex'), Buffer.from(expected.data.slice(2), 'hex'));
      assert.deepEqual(tx.gasPolicy, { maxFeePerGasWei: '2000000001', maxPriorityFeePerGasWei: '0' });
      assert.match(tx.castSend, / --ledger$/);
    }
  });
});

test('From simulates at the pinned block and an offline build only formats steps', async () => {
  rpcError = { code: 3, message: 'execution reverted', data: '0xf37d71eb' };
  try {
    const from = calls.length;
    const res = result((await stdio([tool(1, 'retain_build_tx', { action: 'claim-default', loanId: 1, from: LENDER, signer: 'trezor' })]))[0]);
    assert.deepEqual(res.simulations, [{ step: 1, ok: false, rpcCode: 3, revertSelector: '0xf37d71eb' }]);
    assert.equal(calls.slice(from).at(-1).request.params[0].from, LENDER);
    assert.match(res.transactions[0].castSend, / --trezor$/);
  } finally { rpcError = null; }
  const approved = result((await stdio([tool(1, 'retain_build_tx', {
    action: 'reserve-roll', loanId: 1, lineId: 1, from: BORROWER,
  })]))[0]);
  assert.deepEqual(approved.simulations, [{ step: 1, ok: true }, { step: 2, ok: true }]);
  assert.match(approved.warnings.join(' '), /does not persist/);
  const from = calls.length;
  const res = result((await stdio([tool(1, 'retain_build_tx', { action: 'borrow', ...actions[1][1], collateral: TOKEN, offline: true })]))[0]);
  assert.equal(calls.length, from);
  assert.equal(res.block, null);
  assert.equal(res.gasPolicy.maxFeePerGasWei, '1500000000');
});

test('Credential fields and flags, unsupported RPC and malformed inputs are rejected without traffic', async () => {
  const from = calls.length;
  const inputs = ['privateKey', 'private_key', 'private-key', 'mnemonic', 'seed', 'keystore', 'password', 'broadcast', 'sign', 'signature'];
  const frames = await stdio([
    ...inputs.map((key, i) => tool(i + 1, 'retain_status', { [key]: 'dummy' })),
    tool(101, 'retain_status', { nested: [{ mnemonic: 'dummy' }] }),
    tool(102, 'retain_status', { rpcUrl: 'file:///bin' }), tool(103, 'retain_status', { rpcUrl: 'http://user:dummy@localhost' }),
    tool(104, 'retain_build_tx', { action: 'repay', loanId: 0 }),
    tool(105, 'retain_build_tx', { action: 'repay', loanId: 1, signer: 'invalid' }),
    tool(106, 'retain_build_tx', { action: 'borrow', ...actions[1][1], offline: true }),
    tool(107, 'retain_verify_cell', { loanId: Number.MAX_SAFE_INTEGER + 1 }),
    tool(108, 'retain_status', null),
  ]);
  for (const frame of frames) {
    assert.equal(frame.result.isError, true);
    assert.doesNotMatch(frame.result.content[0].text, /dummy/);
  }
  for (const key of inputs) await assert.rejects(run(process.execPath, [bin, `--${key}=dummy`]), (error) => {
    assert.equal(error.code, 2);
    assert.equal(error.stdout, '');
    assert.match(error.stderr, /forbidden/);
    assert.doesNotMatch(error.stderr, /dummy/);
    return true;
  });
  await assert.rejects(new Rpc(base).call('eth_sendRawTransaction', []), /read-only allowlist/);
  assert.equal(calls.length, from);
  const checksummed = '0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed';
  assert.equal(address(checksummed), checksummed.toLowerCase());
  assert.throws(() => address(checksummed.replace('5aAe', '5AAe')), /checksum/);
});

test('Wrong chain, wrong deployment, feed failure and oversized response have explicit outcomes', async () => {
  const statusRequest = tool(1, 'retain_status');
  const from = calls.length;
  try {
    onChain = 1;
    assert.match((await stdio([statusRequest]))[0].result.content[0].text, /99901/);
    assert.equal(calls.length, from + 1);
    onChain = CHAIN_ID;
    invalidEscrow = true;
    assert.match((await stdio([statusRequest]))[0].result.content[0].text, /fixed Elysium contracts/);
    invalidEscrow = false;
    dataUnavailable = true;
    const status = result((await stdio([statusRequest]))[0]);
    assert.equal(status.offerSummary, null);
    assert.match(status.liveError, /403/);
    returnLargeBody = true;
    const frame = (await stdio([tool(1, 'retain_quote_lender', { token: TOKEN, ltv: 0.45, termDays: 7, rateBps: 400, sizeHype: 1 })]))[0];
    assert.equal(frame.result.isError, true);
    assert.match(frame.result.content[0].text, /32 MiB/);
  } finally { onChain = CHAIN_ID; invalidEscrow = dataUnavailable = returnLargeBody = false; }
});

test('Package and registry metadata agree and the entry point is executable', async () => {
  const pkg = JSON.parse(await readFile(new URL('../package.json', import.meta.url)));
  const registry = JSON.parse(await readFile(new URL('../server.json', import.meta.url)));
  assert.deepEqual(pkg.dependencies, {});
  assert.equal(pkg.mcpName, registry.name);
  assert.equal(pkg.version, registry.version);
  assert.equal(pkg.name, registry.packages[0].identifier);
  assert.equal(registry.packages[0].transport.type, 'stdio');
  assert.ok(registry.description.length <= 100);
  assert.equal((await stat(bin)).mode & 0o777, 0o755);
});
