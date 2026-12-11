export const NAME = 'retain-mcp';
export const VERSION = '1.0.0';
export const CHAIN_ID = 99901;
export const RPC_URL = 'https://rpc.elysium.kinetiq.xyz';
export const DATA_URL = 'https://data.retaincount.xyz';
export const SITE_URL = 'https://retaincount.xyz';
export const ESCROW = '0x1c3ad48dedf52fd1ea547535ebaada89eebec81d';
export const LENS = '0xd3b8b21e3d1b843309eadf905c6cc178a5edc712';
export const CELL_IMPL = '0xda2034cb9ddcf713da41a36a86a588987b9b5f55';
export const RETAIN = '0x95b1a956c528cad84ae1781896f9a798c38e2dc8';
export const ZERO = '0x' + '0'.repeat(40);
export const DEPLOY_BLOCK = 19161727;
export const LINK_BLOCK = 20087652;
export const WAD = 10n ** 18n;
export const MIN_HYPE = WAD / 100n;
export const GAS_FLOOR = 1_500_000_000n;
export const TERM_DAYS = [3, 7, 14];
export const MAX_RATE_BPS = 5_000;

export class RetainError extends Error {}

export function units(value, decimals = 18) {
  if (decimals === null) return null;
  if (decimals === 0) return String(value);
  const digits = String(value).padStart(decimals + 1, '0');
  const fraction = digits.slice(-decimals).replace(/0+$/, '');
  return digits.slice(0, -decimals) + (fraction ? `.${fraction}` : '');
}

export function integer(value) {
  return value <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(value) : String(value);
}
