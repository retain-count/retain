import { createInterface } from 'node:readline';
import { once } from 'node:events';
import {
  CELL_IMPL, CHAIN_ID, DATA_URL, DEPLOY_BLOCK, ESCROW, LENS, LINK_BLOCK,
  MAX_RATE_BPS, MIN_HYPE, NAME, RETAIN, RetainError, RPC_URL, SITE_URL, TERM_DAYS, VERSION,
} from './constants.mjs';
import { callTool, isObject, tools } from './tools.mjs';

const protocols = ['2025-06-18', '2025-03-26', '2024-11-05'];
const deployment = {
  chainId: CHAIN_ID, network: 'Elysium', deployBlock: DEPLOY_BLOCK, retainTokenLinkedBlock: LINK_BLOCK,
  contracts: { RetainEscrow: ESCROW, RetainLens: LENS, RetainCell: CELL_IMPL, RETAIN },
  parameters: { termDays: TERM_DAYS, maxRateBps: MAX_RATE_BPS, maxCommitmentFeeBps: 2000,
    minOfferHypeWei: String(MIN_HYPE), minBorrowHypeWei: String(MIN_HYPE),
    retainPerHype: String(10_000n * 10n ** 18n), lenderLineBond: String(50_000n * 10n ** 18n) },
  endpoints: { rpc: RPC_URL, data: DATA_URL, site: SITE_URL },
};
const resources = [
  { uri: 'retain://protocol/summary', name: 'Retain protocol summary', mimeType: 'text/markdown', text: `# Retain on Elysium (${CHAIN_ID})

Borrow HYPE for 3, 7 or 14 days. Each loan seals a fixed collateral count in its own 45-byte EIP-1167 cell. Repay K before maturity to recover that count. At maturity the lender can claim the sealed count if the loan is unpaid. There is no price oracle or early liquidation. At maturity the lender outcome in HYPE is min(K, V_T).

A reserved roll keeps the same cell and collateral count. The new lender takes over, and the RETAIN deposit comes back when the reservation ends.

- RetainEscrow: \`${ESCROW}\`
- RetainLens: \`${LENS}\`
- RetainCell implementation: \`${CELL_IMPL}\`
- RETAIN: \`${RETAIN}\`
- RPC: ${RPC_URL}
- Data: ${DATA_URL}
- Site: ${SITE_URL}

Contract reads are pinned to one Elysium block. The server builds unsigned steps, accepts no credentials and sends no transactions. Review the steps before using your wallet.
` },
  { uri: 'retain://protocol/contracts', name: 'Retain contract deployment', mimeType: 'application/json', text: JSON.stringify(deployment, null, 2) },
];

const error = (id, code, message) => ({ jsonrpc: '2.0', id, error: { code, message } });
const success = (id, result) => ({ jsonrpc: '2.0', id, result });
const textContent = (value) => [{ type: 'text', text: JSON.stringify(value) }];

export async function dispatch(request) {
  if (!isObject(request) || request.jsonrpc !== '2.0' || typeof request.method !== 'string') {
    return error(null, -32600, 'Invalid Request');
  }
  if (!Object.hasOwn(request, 'id')) return null;
  const { id, method, params = {} } = request;
  if (typeof id !== 'string' && !Number.isSafeInteger(id)) return error(null, -32600, 'Invalid Request');
  if (!isObject(params)) return error(id, -32602, 'Invalid params');
  switch (method) {
    case 'initialize':
      return success(id, {
        protocolVersion: protocols.includes(params.protocolVersion) ? params.protocolVersion : protocols[0],
        capabilities: { tools: {}, resources: {} }, serverInfo: { name: NAME, version: VERSION },
      });
    case 'ping': return success(id, {});
    case 'tools/list': return success(id, { tools });
    case 'resources/list': return success(id, { resources: resources.map(({ text, ...resource }) => resource) });
    case 'resources/read': {
      const resource = resources.find(({ uri }) => uri === params.uri);
      if (!resource) return error(id, -32002, 'Resource not found');
      const { name, ...content } = resource;
      return success(id, { contents: [content] });
    }
    case 'tools/call': {
      if (!tools.some((tool) => tool.name === params.name)) return error(id, -32602, 'Unknown tool');
      try {
        const result = await callTool(params.name, params.arguments === undefined ? {} : params.arguments);
        return success(id, { content: textContent(result), structuredContent: result });
      } catch (failure) {
        if (!(failure instanceof RetainError)) return error(id, -32603, 'Internal error');
        return success(id, { isError: true, content: textContent({ error: failure.message }) });
      }
    }
    default: return error(id, -32601, 'Method not found');
  }
}

export async function serve(input, output) {
  const lines = createInterface({ input, crlfDelay: Infinity });
  for await (const line of lines) {
    if (!line.trim()) continue;
    let request;
    let response;
    try { request = JSON.parse(line); }
    catch { response = error(null, -32700, 'Parse error'); }
    response ??= await dispatch(request);
    if (response !== null && !output.write(`${JSON.stringify(response)}\n`)) await once(output, 'drain');
  }
}
