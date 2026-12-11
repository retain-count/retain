import { RetainError, integer } from './constants.mjs';

// Four-byte Keccak selectors for the deployed, static-argument interfaces.
const functions = {
  createOffer: ['25bdee13', 'address,uint256,uint8,uint16,uint256'],
  cancelOffer: ['ef706adf', 'uint256'],
  borrow: ['adf459ca', 'uint256,uint256,uint256'],
  repay: ['371fd8e6', 'uint256'],
  claimDefault: ['facd66c7', 'uint256'],
  reserveRoll: ['bdd9a561', 'uint256,uint256'],
  executeReservedRoll: ['27e4143b', 'uint256'],
  offers: ['8a72ea6a', 'uint256'],
  loans: ['e1ec3c68', 'uint256'],
  reservations: ['067cf832', 'uint256'],
  cellImpl: ['9e89a9f0', ''],
  retainToken: ['dc6d0271', ''],
  protocolState: ['0b88f3a2', ''],
  getOffers: ['97d6eb19', 'uint256,uint256'],
  getLoans: ['86b20104', 'uint256,uint256'],
  getRefiLines: ['80f66064', 'uint256,uint256'],
  quoteBorrow: ['2f3c33ba', 'uint256,uint256'],
  quoteRoll: ['dd6bd090', 'uint256,uint256'],
  approve: ['095ea7b3', 'address,uint256'],
  allowance: ['dd62ed3e', 'address,address'],
  balanceOf: ['70a08231', 'address'],
  decimals: ['313ce567', ''],
  symbol: ['95d89b41', ''],
};

const MASK = (1n << 64n) - 1n;
const ROTATION = [0, 1, 62, 28, 27, 36, 44, 6, 55, 20, 3, 10, 43, 25, 39, 41, 45, 15, 21, 8, 18, 2, 61, 56, 14];
const ROUND = [
  0x1n, 0x8082n, 0x800000000000808an, 0x8000000080008000n, 0x808bn, 0x80000001n,
  0x8000000080008081n, 0x8000000000008009n, 0x8an, 0x88n, 0x80008009n, 0x8000000an,
  0x8000808bn, 0x800000000000008bn, 0x8000000000008089n, 0x8000000000008003n,
  0x8000000000008002n, 0x8000000000000080n, 0x800an, 0x800000008000000an, 0x8000000080008081n,
  0x8000000000008080n, 0x80000001n, 0x8000000080008008n,
];
const rotate = (value, bits) => ((value << BigInt(bits)) | (value >> BigInt(64 - bits))) & MASK;

// A lowercase address body fits in one Keccak-256 rate block (EIP-55).
function addressDigest(body) {
  const bytes = Buffer.alloc(136);
  bytes.write(body, 'ascii');
  bytes[40] = 1;
  bytes[135] = 128;
  const state = Array.from({ length: 25 }, (_, i) => i < 17 ? bytes.readBigUInt64LE(i * 8) : 0n);
  for (const rc of ROUND) {
    const parity = Array.from({ length: 5 }, (_, i) => state[i] ^ state[i + 5] ^ state[i + 10] ^ state[i + 15] ^ state[i + 20]);
    const next = new Array(25);
    for (let i = 0; i < 25; i++) {
      const x = i % 5, y = Math.floor(i / 5);
      const delta = parity[(x + 4) % 5] ^ rotate(parity[(x + 1) % 5], 1);
      next[y + 5 * ((2 * x + 3 * y) % 5)] = rotate(state[i] ^ delta, ROTATION[i]);
    }
    for (let i = 0; i < 25; i++) {
      const x = i % 5, row = i - x;
      state[i] = next[i] ^ (~next[row + (x + 1) % 5] & next[row + (x + 2) % 5]);
    }
    state[0] ^= rc;
  }
  const digest = Buffer.alloc(32);
  for (let i = 0; i < 4; i++) digest.writeBigUInt64LE(state[i], i * 8);
  return digest.toString('hex');
}

export const ADDRESS = /^0x[0-9a-fA-F]{40}$/;

export function address(value, label = 'address') {
  if (typeof value !== 'string' || !ADDRESS.test(value)) throw new RetainError(`${label} must be a 20-byte 0x address.`);
  const body = value.slice(2);
  const lower = body.toLowerCase();
  if (body !== lower && body !== body.toUpperCase()) {
    const hash = addressDigest(lower);
    const expected = [...lower].map((c, i) => parseInt(hash[i], 16) >= 8 ? c.toUpperCase() : c).join('');
    if (expected !== body) throw new RetainError(`${label} has an invalid EIP-55 checksum.`);
  }
  return `0x${lower}`;
}

export function uint(value, label, bits = 256) {
  if (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0) value = BigInt(value);
  if (typeof value === 'string' && /^[0-9]{1,78}$/.test(value)) value = BigInt(value);
  if (typeof value !== 'bigint' || value < 0n || value >= (1n << BigInt(bits))) {
    throw new RetainError(`${label} must be an unsigned ${bits}-bit integer. Use decimal strings for large amounts.`);
  }
  return value;
}

export function signature(name) { return `${name}(${functions[name][1]})`; }

export function callData(name, ...args) {
  const [selector, types] = functions[name];
  const kinds = types ? types.split(',') : [];
  if (args.length !== kinds.length) throw new RetainError(`Wrong argument count for ${name}.`);
  return `0x${selector}${kinds.map((kind, i) => (
    kind === 'address' ? address(args[i]).slice(2) : uint(args[i], name, Number(kind.slice(4))).toString(16)
  ).padStart(64, '0')).join('')}`;
}

export function words(hex, count) {
  if (typeof hex !== 'string' || !/^0x[0-9a-f]*$/i.test(hex) || (hex.length - 2) % 64 !== 0 ||
      (count !== undefined && hex.length !== 2 + count * 64)) throw new RetainError('Invalid ABI response.');
  return Array.from({ length: (hex.length - 2) / 64 }, (_, i) => BigInt(`0x${hex.slice(2 + i * 64, 66 + i * 64)}`));
}

export function asAddress(word) {
  return `0x${uint(word, 'ABI address', 160).toString(16).padStart(40, '0')}`;
}

function bool(word) { return uint(word, 'ABI boolean', 1) === 1n; }
const num = (word, bits) => integer(uint(word, 'ABI integer', bits));

export function record(hex, fields, offset = 0) { return decode(words(hex, fields.length + offset).slice(offset), fields); }

export function decode(w, fields) {
  return Object.fromEntries(fields.map(([name, type], i) => {
    const v = w[i];
    return [name, type === 'address' ? asAddress(v) : type === 'bool' ? bool(v) : type ? num(v, type) : v];
  }));
}

export function rows(hex, width, limit) {
  const data = words(hex);
  if (data[0] !== 32n || data[1] > BigInt(limit) || data[1] !== BigInt(Math.floor((data.length - 2) / width)) ||
      data.length !== 2 + Number(data[1]) * width) throw new RetainError('Invalid ABI row array.');
  return Array.from({ length: Number(data[1]) }, (_, i) => data.slice(2 + i * width, 2 + (i + 1) * width));
}

export function symbol(hex) {
  if (typeof hex !== 'string' || !/^0x(?:[0-9a-f]{2})*$/i.test(hex)) return null;
  const buf = Buffer.from(hex.slice(2), 'hex');
  let value;
  if (buf.length === 32) value = buf;
  else if (buf.length >= 64 && BigInt(`0x${buf.toString('hex', 0, 32)}`) === 32n) {
    const length = BigInt(`0x${buf.toString('hex', 32, 64)}`);
    if (length <= BigInt(buf.length - 64)) value = buf.subarray(64, 64 + Number(length));
  }
  return value ? cleanSymbol(value.toString('utf8')) : null;
}

export function cleanSymbol(value) {
  return typeof value === 'string' ? value.replace(/[\p{Cc}\p{Cf}]/gu, '').trim().slice(0, 24) || null : null;
}
