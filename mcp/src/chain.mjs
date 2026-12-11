import { asAddress, callData, decode, record, rows, symbol, words } from './abi.mjs';
import { CELL_IMPL, CHAIN_ID, ESCROW, LENS, RETAIN, RetainError, ZERO, integer, units } from './constants.mjs';
import { dataJson, Rpc, RpcError, pin } from './rpc.mjs';

const protocolFields = [
  ['escrow', 'address'], ['cellImpl', 'address'], ['retainToken', 'address'], ['tokenSetter', 'address'],
  ['retainPerHype'], ['lenderLineBond'], ['offerCount'], ['loanCount'], ['refiLineCount'],
  ['minOfferHype'], ['minBorrowHype'], ['maxRateBps', 16], ['maxCommitmentFeeBps', 16], ['timestamp', 64],
];
const offerFields = [
  ['lender', 'address'], ['termDays', 8], ['rateBps', 16], ['collateral', 'address'],
  ['hypePerToken'], ['minBorrowHype'], ['available'],
];
const loanFields = [
  ['borrower', 'address'], ['status', 8], ['maturity', 64], ['lender', 'address'], ['collateral', 'address'],
  ['cell', 'address'], ['count'], ['repayAmount'],
];
const reservationFields = [
  ['lineId'], ['hype'], ['retainDeposit'], ['preFundedTopUp'], ['autoExecute', 'bool'],
  ['submitter', 'address'], ['maxTopUpHype'],
];
const rollFields = [
  ['expiryOk', 'bool'], ['reservable', 'bool'], ['executable', 'bool'], ['reservedHype'], ['commitmentFee'],
  ['retainDeposit'], ['refiUsed'], ['topUp'], ['newRepayAmount'], ['newMaturityIfNow', 64],
];
const loanStatuses = ['NONE', 'ACTIVE', 'REPAID', 'DEFAULTED'];
const PAGE = 200n;

export const publicIntegers = (obj) => Object.fromEntries(Object.entries(obj).map(([k, v]) => [k, typeof v === 'bigint' ? String(v) : v]));

const decodeOffer = (w) => decode(w, offerFields);
const decodeLoan = (w) => {
  const loan = decode(w, loanFields);
  if (!loanStatuses[loan.status]) throw new RetainError('Unrecognized loan status.');
  return { ...loan, status: loanStatuses[loan.status] };
};
const decodeReservation = (w) => decode(w, reservationFields);

export const pinnedChain = (args) => pin(new Rpc(args.rpcUrl));
export const contractCall = (chain, to, name, ...values) => chain.call(to, callData(name, ...values));

export async function protocolState(chain) {
  const result = record(await contractCall(chain, LENS, 'protocolState'), protocolFields);
  if (result.escrow !== ESCROW || result.cellImpl !== CELL_IMPL || result.retainToken !== RETAIN) {
    throw new RetainError('Lens deployment does not match the fixed Elysium contracts.');
  }
  return result;
}

export function publicProtocol(state) {
  return { ...publicIntegers(state), offerCount: integer(state.offerCount), loanCount: integer(state.loanCount),
    refiLineCount: integer(state.refiLineCount) };
}

async function sequentialRows(chain, method, count, width, first = 1n) {
  const all = [];
  for (let start = first; start < first + count; start += PAGE) {
    const left = first + count - start;
    const size = Number(left > PAGE ? PAGE : left);
    const page = rows(await contractCall(chain, LENS, method, start, size), width, size);
    if (page.length !== size || page.some((row, i) => row[0] !== start + BigInt(i))) {
      throw new RetainError('Lens returned incomplete or out-of-order rows.');
    }
    all.push(...page);
  }
  return all;
}

export async function getOffers(chain, total) {
  const page = await sequentialRows(chain, 'getOffers', total, 8);
  return page.map(([id, ...w]) => ({ id, ...decodeOffer(w) }));
}

export async function getLoans(chain, total, id) {
  if (id !== undefined && id > total) throw new RetainError('Loan does not exist at the pinned block.');
  const page = await sequentialRows(chain, 'getLoans', id === undefined ? total : 1n, 18, id);
  return page.map((w) => ({
    id: w[0], ...decodeLoan(w.slice(1, 9)), reservation: decodeReservation(w.slice(9, 16)),
    ...decode(w.slice(16), [['rc', 8], ['matured', 'bool']]),
  }));
}

export async function getOffer(chain, id) {
  const offer = decodeOffer(words(await contractCall(chain, ESCROW, 'offers', id), 7));
  if (offer.lender === ZERO) throw new RetainError('Offer does not exist at the pinned block.');
  return offer;
}

export async function getLoan(chain, id) {
  return decodeLoan(words(await contractCall(chain, ESCROW, 'loans', id), 8));
}

export async function getReservation(chain, id) {
  return record(await contractCall(chain, ESCROW, 'reservations', id), reservationFields);
}

export async function checkLine(chain, id) {
  const data = await contractCall(chain, LENS, 'getRefiLines', id, 1);
  if (rows(data, 12, 1)[0]?.[0] !== id) throw new RetainError('Refinance line does not exist at the pinned block.');
}

export async function quoteBorrow(chain, id, count) {
  return record(await contractCall(chain, LENS, 'quoteBorrow', id, count), [
    ['valid', 'bool'], ['principal'], ['repayAmount'], ['maturityIfNow', 64],
  ]);
}

export async function quoteRoll(chain, id, lineId) {
  return record(await contractCall(chain, LENS, 'quoteRoll', id, lineId), rollFields);
}

export async function tokenMeta(chain, tokens) {
  const meta = new Map();
  for (const token of new Set(tokens)) {
    const optional = async (name, parse) => {
      try { return parse(await contractCall(chain, token, name)); }
      catch (error) {
        if (!(error instanceof RetainError)) throw error;
        return null;
      }
    };
    const [label, decimals] = await Promise.all([
      optional('symbol', symbol),
      optional('decimals', (hex) => {
        const [dec] = words(hex, 1);
        return dec <= 255n ? Number(dec) : null;
      }),
    ]);
    meta.set(token, { symbol: label, decimals });
  }
  return meta;
}

export async function getLive(args, chain) {
  if (args.rpcOnly) return { live: null, liveError: null };
  try {
    const live = await dataJson('live.json', args.dataUrl);
    if ((live.chainId != null && live.chainId !== CHAIN_ID) ||
        (live.escrow != null && (typeof live.escrow !== 'string' || live.escrow.toLowerCase() !== ESCROW)) ||
        !Number.isSafeInteger(live.block) || live.block < 0 || live.block > chain.block.number) {
      throw new RetainError('Live snapshot does not match the pinned chain view.');
    }
    return { live, liveError: null };
  } catch (error) {
    if (!(error instanceof RetainError)) throw error;
    return { live: null, liveError: error.message };
  }
}

const runtime = `0x363d3d373d3d3d363d73${CELL_IMPL.slice(2)}5af43d82803e903d91602b57fd5bf3`;

export async function verifyCell(chain, id) {
  const loan = await getLoan(chain, id);
  const base = { loanId: integer(id), status: loan.status };
  if (loan.status === 'NONE') return { ...base, passed: false, reason: 'Loan does not exist at the pinned block.' };
  const [code, impl, balance] = await Promise.all([
    chain.code(loan.cell), contractCall(chain, ESCROW, 'cellImpl').then((hex) => asAddress(words(hex, 1)[0])),
    contractCall(chain, loan.collateral, 'balanceOf', loan.cell).then((hex) => words(hex, 1)[0]),
  ]);
  if (typeof code !== 'string' || !/^0x(?:[0-9a-f]{2})*$/i.test(code)) throw new RetainError('Invalid cell bytecode response.');
  const codeMatches = code.toLowerCase() === runtime;
  const implementationMatches = impl === CELL_IMPL;
  const exactBalanceMatch = balance === loan.count;
  const balancePass = loan.status === 'ACTIVE' ? balance >= loan.count : balance === 0n;
  return {
    ...base, cell: loan.cell, collateral: loan.collateral, cellImpl: impl, codeBytes: (code.length - 2) / 2,
    codeMatches, implementationMatches, countWei: String(loan.count), balanceWei: String(balance),
    exactBalanceMatch, balancePass, passed: codeMatches && implementationMatches && balancePass,
  };
}

export function displayOffer(offer, meta) {
  const { id, hypePerToken, available, minBorrowHype, ...fields } = offer;
  return {
    id: integer(id), ...fields, ...meta, hypePerTokenWei: String(hypePerToken),
    hypePerToken: meta.decimals === null ? null : units(hypePerToken * 10n ** BigInt(meta.decimals), 36),
    availableWei: String(available), availableHype: units(available),
    minBorrowHype: units(minBorrowHype), minBorrowHypeWei: String(minBorrowHype),
  };
}

export async function simulate(chain, tx, from) {
  try {
    const result = await chain.call(tx.to, tx.data, from, BigInt(tx.valueWei));
    if (typeof result !== 'string' || !/^0x(?:[0-9a-f]{2})*$/i.test(result)) throw new RetainError('Invalid simulation response.');
    const ok = tx.signature !== 'approve(address,uint256)' || result === '0x' || words(result, 1)[0] === 1n;
    return { step: tx.step, ok };
  } catch (error) {
    if (!(error instanceof RpcError)) throw error;
    return { step: tx.step, ok: false, rpcCode: error.code, revertSelector: error.selector };
  }
}
