import { address, cleanSymbol, uint } from './abi.mjs';
import { CHAIN_ID, MIN_HYPE, RetainError, WAD, units } from './constants.mjs';
import { dataJson } from './rpc.mjs';

const DAY = 86_400;
const WINDOW = 30;

// Convert the JSON numbers' decimal form to integer ratios before computing any wei value.
function fraction(number) {
  const [digits, exponent = '0'] = String(number).split('e');
  const [whole, part = ''] = digits.split('.');
  const power = Number(exponent) - part.length;
  const coefficient = BigInt(whole + part);
  return power < 0 ? [coefficient, 10n ** BigInt(-power)] : [coefficient * 10n ** BigInt(power), 1n];
}

function history(path, days, breakEven) {
  if (!path || !Number.isSafeInteger(path.t0) || path.t0 < 0 || !Number.isSafeInteger(path.dt) || path.dt < 1 ||
      !Number.isSafeInteger(path.l0) || typeof path.d !== 'string' || path.d.length % 4 !== 0 ||
      /[^A-Za-z0-9+/=]/.test(path.d)) return null;
  const packed = Buffer.from(path.d, 'base64');
  if (packed.length % 6 || packed.toString('base64') !== path.d) return null;
  const total = packed.length / 6;
  const windowSize = Math.floor(WINDOW * DAY / path.dt) + 1;
  const skip = Math.max(0, total - windowSize);
  const step = Math.max(1, Math.round(days * DAY / path.dt));
  const closes = [];
  let acc = path.l0;
  for (let i = 0; i < total; i++) {
    acc += packed.readInt16LE(i * 6);
    if (!Number.isSafeInteger(acc)) return null;
    if (i >= skip) closes.push(acc);
  }
  const starts = Math.max(0, closes.length - step);
  const threshold = Math.log2(breakEven) * 4096;
  let endedBelowK = 0;
  for (let start = 0; start < starts; start++) if (closes[start + step] - closes[start] < threshold) endedBelowK++;
  const from = path.t0 + skip * path.dt;
  return { windowDays: WINDOW, from, to: from + Math.max(0, closes.length - 1) * path.dt, dt: path.dt,
    closes: closes.length, step, starts, endedBelowK, share: starts ? endedBelowK / starts : null };
}

export async function quoteLender(args, chain) {
  const site = await dataJson('site_data.json', args.dataUrl);
  if (site.chainId != null && site.chainId !== CHAIN_ID) throw new RetainError('Price snapshot describes another chain.');
  const key = args.token.toLowerCase();
  const tokens = Array.isArray(site.tokens) ? site.tokens : [];
  const liquidity = (row) => Number.isFinite(row.liq) ? row.liq : -1;
  let token;
  for (const row of tokens) {
    if (!row || typeof row.a !== 'string') continue;
    if (row.a.toLowerCase() !== key && (typeof row.s !== 'string' || row.s.toLowerCase() !== key)) continue;
    if (!token || liquidity(row) > liquidity(token)) token = row;
  }
  if (!token) throw new RetainError('Token was not found in the price snapshot.');
  const collateral = address(token.a, 'Price snapshot token');
  const { pxH, dec } = token;
  if (!Number.isFinite(pxH) || pxH <= 0 || !Number.isInteger(dec) || dec < 0 || dec > 255) {
    throw new RetainError('Price snapshot has no usable price or decimals for this token.');
  }
  const [pxN, pxD] = fraction(pxH);
  const [ltvN, ltvD] = fraction(args.ltv);
  const [sizeN, sizeD] = fraction(args.sizeHype);
  const scale = 10n ** BigInt(dec);
  const price = uint(ltvN * pxN * WAD * WAD / (ltvD * pxD * scale), 'Quote price');
  const amount = uint(sizeN * WAD / sizeD, 'Quote size');
  if (price === 0n) throw new RetainError('LTV-adjusted price rounds to zero.');
  const count = uint(amount * WAD / price, 'Covered count');
  if (count === 0n) throw new RetainError('Size covers less than one collateral base unit.');
  const principal = count * price / WAD;
  const k = uint(principal + (principal * BigInt(args.rateBps) + 9_999n) / 10_000n, 'Repayment');
  const valueN = count * pxN * WAD;
  const valueD = pxD * scale;
  const ratioScale = 10n ** 18n;
  const breakEven = Number((k * valueD * ratioScale) / valueN) / Number(ratioScale);
  const drop = 1 - breakEven;
  const dd7 = Number.isFinite(token.dd7) ? token.dd7 : null;
  const symbol = cleanSymbol(token.s);
  const snapshot = {
    block: Number.isSafeInteger(site.asof?.block) ? site.asof.block : null,
    timestamp: Number.isSafeInteger(site.asof?.t) ? site.asof.t : null,
  };
  const scenarios = [0, -30, -50, -70].map((priceChangePct) => {
    const value = valueN * BigInt(100 + priceChangePct) / (valueD * 100n);
    const held = value < k ? value : k;
    return { priceChangePct, collateralValueHype: units(value), lenderHoldsHype: units(held) };
  });
  return {
    chainId: CHAIN_ID, block: chain.block, priceSnapshot: snapshot, token: { address: collateral, symbol, decimals: dec, pxH },
    ltv: args.ltv, termDays: args.termDays, rateBps: args.rateBps, sizeHype: units(amount),
    hypePerTokenWei: String(price), hypePerToken: units(price * scale, 36), countWei: String(count), count: units(count, dec),
    principalWei: String(principal), principalHype: units(principal), kWei: String(k), kHype: units(k),
    breakEvenPriceRatio: breakEven, breakEvenDrop: drop, dd7, dd7ExceedsBreakEvenDrop: dd7 === null ? null : -dd7 > drop,
    history: history(token.h1, args.termDays, breakEven), scenarios, lenderOutcome: 'min(K, V_T) HYPE',
    buildTx: { action: 'create-offer', collateral, hypePerTokenWei: String(price), termDays: args.termDays,
      rateBps: args.rateBps, minBorrowWei: String(MIN_HYPE), amountWei: String(amount) },
    warnings: principal < MIN_HYPE ? ['A full fill is below the 0.01 HYPE minimum.'] : [],
    ...(symbol?.toUpperCase() === 'MONTRA' && { stakingNotice: 'Montra staking uses the wallet’s lowest balance each day (1,000 MONTRA minimum). Sealing MONTRA moves it out of the wallet and can affect that round’s rewards.' }),
  };
}
