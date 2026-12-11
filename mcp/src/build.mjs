import { address, asAddress, callData, signature, uint, words } from './abi.mjs';
import { CHAIN_ID, ESCROW, GAS_FLOOR, MAX_RATE_BPS, MIN_HYPE, RETAIN, RetainError, TERM_DAYS } from './constants.mjs';
import { checkLine, contractCall, getLoan, getOffer, getReservation, publicIntegers, quoteBorrow, quoteRoll, simulate } from './chain.mjs';
import { Rpc, pin } from './rpc.mjs';

export const ACTION_FIELDS = {
  'create-offer': ['collateral', 'hypePerTokenWei', 'termDays', 'rateBps', 'minBorrowWei', 'amountWei'],
  borrow: ['offerId', 'countWei', 'minPrincipalWei'],
  repay: ['loanId'],
  'cancel-offer': ['offerId'],
  'claim-default': ['loanId'],
  'reserve-roll': ['loanId', 'lineId'],
  'execute-roll': ['loanId'],
};

const OFFLINE_ACTIONS = new Set(['create-offer', 'borrow', 'cancel-offer', 'claim-default']);
const shellArgument = (value) => `'${value.replaceAll("'", "'\\''")}'`;

export function id(value, name) {
  const result = uint(value, name);
  if (result === 0n) throw new RetainError(`${name} starts at 1.`);
  return result;
}

export async function buildTx(args) {
  const { action, offline = false, signer = 'ledger' } = args;
  const from = args.from === undefined ? undefined : address(args.from, 'from');
  if (offline && (!OFFLINE_ACTIONS.has(action) || from || (action === 'borrow' && !args.collateral))) {
    throw new RetainError('Offline builds require a supported action, no from address, and explicit collateral for borrow.');
  }
  const values = {};
  for (const field of ACTION_FIELDS[action]) {
    if (field === 'collateral') values[field] = address(args[field], field);
    else if (field.endsWith('Id')) values[field] = id(args[field], field);
    else values[field] = uint(args[field], field, { termDays: 8, rateBps: 16 }[field] ?? 256);
  }
  const inputCollateral = values.collateral ?? (args.collateral === undefined ? undefined : address(args.collateral, 'collateral'));
  const rpc = new Rpc(args.rpcUrl);
  const chain = offline ? null : await pin(rpc);
  const gasPolicy = { maxFeePerGasWei: String(chain?.gas ?? GAS_FLOOR), maxPriorityFeePerGasWei: '0' };
  const transactions = [];
  const warnings = [];
  let quote = null;
  const add = (description, to, fn, params, value = 0n) => {
    const sig = signature(fn);
    const data = callData(fn, ...params);
    const castSend = ['cast', 'send', to, shellArgument(sig), ...params.map(String),
      ...(value ? ['--value', String(value)] : []), '--rpc-url', shellArgument(rpc.url),
      '--gas-price', gasPolicy.maxFeePerGasWei, '--priority-gas-price', '0', `--${signer}`].join(' ');
    transactions.push({ step: transactions.length + 1, description, to, valueWei: String(value), data,
      signature: sig, gasPolicy, castSend, unsigned: true, broadcast: false });
  };
  const { loanId, lineId, offerId, countWei, minPrincipalWei, amountWei, hypePerTokenWei, termDays, rateBps, minBorrowWei } = values;
  const activeLoan = async () => {
    const loan = await getLoan(chain, loanId);
    if (loan.status === 'NONE') throw new RetainError('Loan does not exist at the pinned block.');
    if (loan.status !== 'ACTIVE') warnings.push(`The loan has status ${loan.status}.`);
    const role = action === 'claim-default' ? 'lender' : 'borrower';
    if (from && from !== loan[role]) warnings.push(`The from address differs from the loan’s ${role}.`);
    return loan;
  };
  switch (action) {
    case 'create-offer': {
      if (amountWei < MIN_HYPE || minBorrowWei < MIN_HYPE || minBorrowWei > amountWei ||
          hypePerTokenWei === 0n || !TERM_DAYS.includes(Number(termDays)) || rateBps > BigInt(MAX_RATE_BPS)) {
        warnings.push('Offer terms fall outside the contract limits or cannot fund the minimum borrow.');
      }
      if (chain && ['0x', '0x0'].includes(await chain.code(inputCollateral))) warnings.push('Collateral has no code at the pinned block.');
      add('Post a fixed-term lending offer.', ESCROW, 'createOffer', [inputCollateral, hypePerTokenWei, termDays, rateBps, minBorrowWei], amountWei);
      break;
    }
    case 'borrow': {
      let collateral = inputCollateral;
      if (chain) {
        const offer = await getOffer(chain, offerId);
        if (collateral && offer.collateral !== collateral) throw new RetainError('Collateral does not match the offer.');
        collateral = offer.collateral;
        quote = publicIntegers(await quoteBorrow(chain, offerId, countWei));
        if (!quote.valid || BigInt(quote.principal) < minPrincipalWei) warnings.push('The quoted principal does not meet the borrowing terms.');
      }
      add('Approve the exact collateral count.', collateral, 'approve', [ESCROW, countWei]);
      add('Seal collateral and borrow HYPE.', ESCROW, 'borrow', [offerId, countWei, minPrincipalWei]);
      break;
    }
    case 'repay': {
      const loan = await activeLoan();
      if (BigInt(loan.maturity) <= BigInt(chain.block.timestamp)) warnings.push('The loan has reached maturity.');
      add('Repay the fixed amount and release the sealed count.', ESCROW, 'repay', [loanId], loan.repayAmount);
      break;
    }
    case 'cancel-offer': {
      if (chain) {
        const offer = await getOffer(chain, offerId);
        if (from && from !== offer.lender) warnings.push('The from address differs from the offer’s lender.');
        if (offer.available === 0n) warnings.push('There is no available HYPE to withdraw.');
      }
      add('Cancel the offer and withdraw its available HYPE.', ESCROW, 'cancelOffer', [offerId]);
      break;
    }
    case 'claim-default': {
      if (chain) {
        const loan = await activeLoan();
        if (BigInt(loan.maturity) > BigInt(chain.block.timestamp)) warnings.push('The loan has not reached maturity.');
      }
      add('Claim the collateral of a matured unpaid loan.', ESCROW, 'claimDefault', [loanId]);
      break;
    }
    case 'reserve-roll': {
      await activeLoan();
      await checkLine(chain, lineId);
      const token = asAddress(words(await contractCall(chain, ESCROW, 'retainToken'), 1)[0]);
      if (token !== RETAIN) throw new RetainError('Escrow token does not match the fixed RETAIN deployment.');
      const terms = await quoteRoll(chain, loanId, lineId);
      quote = publicIntegers(terms);
      if (!terms.reservable) warnings.push('The pinned quote does not allow this reservation.');
      add('Approve the exact refundable RETAIN deposit.', RETAIN, 'approve', [ESCROW, terms.retainDeposit]);
      add('Reserve a refinance line and pay its commitment fee.', ESCROW, 'reserveRoll', [loanId, lineId], terms.commitmentFee);
      break;
    }
    case 'execute-roll': {
      await activeLoan();
      const reservation = await getReservation(chain, loanId);
      if (!reservation.lineId) throw new RetainError('The loan has no reservation at the pinned block.');
      const terms = await quoteRoll(chain, loanId, reservation.lineId);
      quote = publicIntegers({ lineId: reservation.lineId, ...terms });
      if (!terms.executable) warnings.push('The pinned quote does not allow execution.');
      add('Execute the reserved roll and pay the quoted top-up.', ESCROW, 'executeReservedRoll', [loanId], terms.topUp);
      break;
    }
  }
  let simulations = null;
  if (from) {
    simulations = [];
    for (const tx of transactions) simulations.push(await simulate(chain, tx, from));
    if (transactions.length > 1) warnings.push('Each simulation uses the same block independently. An approval step does not persist into the next simulation.');
  }
  return {
    action, chainId: CHAIN_ID, block: chain?.block ?? null, offline, signer, from: from ?? null,
    unsigned: true, broadcast: false, gasPolicy, transactions, simulations, quote, warnings,
  };
}
