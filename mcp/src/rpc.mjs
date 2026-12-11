import http from 'node:http';
import https from 'node:https';
import { CHAIN_ID, DATA_URL, GAS_FLOOR, NAME, RetainError, RPC_URL, VERSION } from './constants.mjs';

const ALLOWED_METHODS = new Set(['eth_chainId', 'eth_blockNumber', 'eth_getBlockByNumber', 'eth_call', 'eth_getCode']);
const MAX_BYTES = 32 * 1024 * 1024;
const TIMEOUT_MS = 15_000;
const RETRYABLE = new Set([429, 502, 503, 504]);

export function endpoint(value) {
  let url;
  try { url = new URL(value); } catch { throw new RetainError('Expected an HTTP or HTTPS endpoint.'); }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.hash || url.hostname.startsWith('[')) {
    throw new RetainError('Expected an IPv4-capable HTTP or HTTPS endpoint without credentials or a fragment.');
  }
  return url;
}

class HttpError extends RetainError {
  constructor(status) {
    super(`HTTP endpoint returned ${status}.`);
    this.status = status;
  }
}

function httpJson(url, payload) {
  const body = payload === undefined ? undefined : JSON.stringify(payload);
  const headers = { 'User-Agent': `${NAME}/${VERSION}`, Accept: 'application/json' };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    headers['Content-Length'] = Buffer.byteLength(body);
  }
  return new Promise((resolve, reject) => {
    const request = (url.protocol === 'https:' ? https : http).request(url, {
      family: 4, method: body === undefined ? 'GET' : 'POST', headers,
    });
    const timeout = setTimeout(() => request.destroy(new RetainError('HTTP request timed out.')), TIMEOUT_MS);
    const fail = (error) => { clearTimeout(timeout); reject(error); };
    request.on('error', (error) => fail(error instanceof RetainError ? error : new RetainError('HTTP request failed.')));
    request.on('response', (response) => {
      response.on('error', () => fail(new RetainError('HTTP response was interrupted.')));
      if (response.statusCode < 200 || response.statusCode >= 300) {
        fail(new HttpError(response.statusCode));
        response.destroy();
        return;
      }
      if (Number(response.headers['content-length']) > MAX_BYTES) {
        request.destroy(new RetainError('HTTP response exceeds 32 MiB.'));
        return;
      }
      const chunks = [];
      let size = 0;
      response.on('data', (chunk) => {
        size += chunk.length;
        if (size > MAX_BYTES) request.destroy(new RetainError('HTTP response exceeds 32 MiB.'));
        else chunks.push(chunk);
      });
      response.on('end', () => {
        clearTimeout(timeout);
        try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
        catch { reject(new RetainError('HTTP endpoint did not return valid JSON.')); }
      });
    });
    request.end(body);
  });
}

export class RpcError extends RetainError {
  constructor(method, error) {
    super(`${method} failed at the RPC endpoint.`);
    this.code = Number.isSafeInteger(error?.code) ? error.code : null;
    const data = error?.data?.data ?? error?.data;
    this.selector = typeof data === 'string' && /^0x[0-9a-f]{8}/i.test(data) ? data.slice(0, 10).toLowerCase() : null;
  }
}

export class Rpc {
  #id = 0;
  #url;

  constructor(url = process.env.RETAIN_RPC_URL || RPC_URL) { this.#url = endpoint(url); }
  get url() { return this.#url.href; }

  async call(method, params = []) {
    if (!ALLOWED_METHODS.has(method)) throw new RetainError('RPC method is outside the read-only allowlist.');
    const id = ++this.#id;
    const reply = await httpJson(this.#url, { jsonrpc: '2.0', id, method, params });
    if (reply?.error && (reply.id === id || reply.id == null)) throw new RpcError(method, reply.error);
    if (reply?.jsonrpc !== '2.0' || reply.id !== id || !Object.hasOwn(reply, 'result')) {
      throw new RetainError('Invalid JSON-RPC reply.');
    }
    return reply.result;
  }
}

function quantity(value) {
  if (typeof value !== 'string' || !/^0x[0-9a-f]{1,64}$/i.test(value)) throw new RetainError('Invalid RPC quantity.');
  return BigInt(value);
}

function safeNumber(value) {
  if (value > BigInt(Number.MAX_SAFE_INTEGER)) throw new RetainError('RPC quantity exceeds the JSON number range.');
  return Number(value);
}

export async function pin(rpc) {
  const chainId = quantity(await rpc.call('eth_chainId'));
  if (chainId !== BigInt(CHAIN_ID)) throw new RetainError(`RPC must serve Elysium chain ${CHAIN_ID}.`);
  const number = quantity(await rpc.call('eth_blockNumber'));
  const tag = `0x${number.toString(16)}`;
  const header = await rpc.call('eth_getBlockByNumber', [tag, false]);
  if (!header || (header.number !== undefined && quantity(header.number) !== number)) {
    throw new RetainError('RPC did not return the pinned block header.');
  }
  const timestamp = safeNumber(quantity(header.timestamp));
  const baseFee = header.baseFeePerGas == null ? null : quantity(header.baseFeePerGas);
  const computed = baseFee === null ? 0n : 2n * baseFee + 1n;
  const block = { number: safeNumber(number), hex: tag, timestamp, utc: utc(timestamp), baseFeePerGas: baseFee?.toString() ?? null };
  return {
    block,
    gas: computed > GAS_FLOOR ? computed : GAS_FLOOR,
    call(to, data, from, value = 0n) {
      return rpc.call('eth_call', [{ to, data, ...(from && { from }), ...(value && { value: `0x${value.toString(16)}` }) }, tag]);
    },
    code(target) { return rpc.call('eth_getCode', [target, tag]); },
  };
}

export function utc(seconds) {
  const date = new Date(Number(seconds) * 1000);
  return Number.isNaN(date.valueOf()) ? null : date.toISOString();
}

export async function dataJson(name, override) {
  const url = endpoint(override ?? (process.env.RETAIN_DATA_URL || DATA_URL));
  url.pathname = `${url.pathname.replace(/\/+$/, '')}/${name}`;
  for (let attempt = 0; ; attempt++) {
    try {
      const result = await httpJson(url);
      if (result === null || typeof result !== 'object' || Array.isArray(result)) throw new RetainError('Data response is not a JSON object.');
      return result;
    } catch (error) {
      if (!(error instanceof HttpError) || !RETRYABLE.has(error.status) || attempt >= 1) throw error;
      await new Promise((resolve) => setTimeout(resolve, 750));
    }
  }
}
