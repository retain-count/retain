import { ADDRESS, address } from './abi.mjs';
import { ACTION_FIELDS, buildTx, id } from './build.mjs';
import { displayOffer, getLive, getLoans, getOffers, pinnedChain, protocolState, publicIntegers, publicProtocol, tokenMeta, verifyCell } from './chain.mjs';
import { CHAIN_ID, MIN_HYPE, RetainError, SITE_URL, TERM_DAYS, integer, units } from './constants.mjs';
import { quoteLender } from './quote.mjs';
import { endpoint, utc } from './rpc.mjs';

const string = { type: 'string', minLength: 1 };
const url = { ...string, description: 'HTTP or HTTPS endpoint.' };
const flag = { type: 'boolean' };
const addressSchema = { type: 'string', pattern: ADDRESS.source };
const idSchema = { type: 'integer', minimum: 1, maximum: Number.MAX_SAFE_INTEGER };
const uintSchema = { anyOf: [
  { type: 'string', pattern: '^[0-9]{1,78}$' }, { type: 'integer', minimum: 0, maximum: Number.MAX_SAFE_INTEGER },
], description: 'Unsigned integer. Use a decimal string for values larger than the JSON safe integer range.' };
const buildId = { ...uintSchema, anyOf: [
  { type: 'string', pattern: '^0*[1-9][0-9]{0,77}$', maxLength: 78 }, idSchema,
] };
const read = { rpcOnly: flag, rpcUrl: url, dataUrl: url };
const annotations = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true };
const outputSchema = { type: 'object' };
const definition = (name, description, properties, required = []) => ({
  name, description, inputSchema: { type: 'object', properties, required, additionalProperties: false }, outputSchema, annotations,
});

const builderFields = {
  action: { enum: Object.keys(ACTION_FIELDS) }, from: addressSchema,
  signer: { enum: ['ledger', 'trezor', 'interactive'], default: 'ledger' }, rpcUrl: url, offline: flag,
  collateral: addressSchema, hypePerTokenWei: uintSchema, termDays: { type: 'integer', minimum: 0, maximum: 255 },
  rateBps: { type: 'integer', minimum: 0, maximum: 65535 }, minBorrowWei: uintSchema, amountWei: uintSchema,
  offerId: buildId, loanId: buildId, lineId: buildId, countWei: uintSchema, minPrincipalWei: uintSchema,
};
const buildDefinition = definition('retain_build_tx', 'Build unsigned transaction steps. Simulate them with eth_call when given a from address.', builderFields, ['action']);
buildDefinition.inputSchema.anyOf = Object.entries(ACTION_FIELDS).map(([action, fields]) => ({
  properties: { action: { const: action } }, required: fields,
}));

export const tools = [
  definition('retain_status', 'Read protocol parameters and offer counts at one Elysium block.', read),
  definition('retain_offers', 'List open lending offers or include closed offers.', { ...read, token: string, includeAll: flag }),
  definition('retain_loans', 'Read loan terms, cells and reservations at one Elysium block.', { ...read, loanId: idSchema, activeOnly: flag }),
  definition('retain_verify_cell', 'Check the exact 45-byte proxy and sealed balance of a loan.', { loanId: idSchema, rpcUrl: url }, ['loanId']),
  definition('retain_quote_lender', 'Quote fixed-term lender terms against a published price snapshot.', {
    token: string, ltv: { type: 'number', minimum: 0.05, maximum: 0.95 }, termDays: { enum: TERM_DAYS },
    rateBps: { type: 'integer', minimum: 0, maximum: 5000 }, sizeHype: { type: 'number', minimum: Number(units(MIN_HYPE)) }, dataUrl: url,
  }, ['token', 'ltv', 'termDays', 'rateBps', 'sizeHype']),
  buildDefinition,
];

export function isObject(value) { return value !== null && typeof value === 'object' && !Array.isArray(value); }

export function blockedKey(key) {
  const normalized = key.toLowerCase().replace(/[^a-z0-9]/g, '');
  return /privatekey|mnemonic|seed|keystore|password|broadcast/.test(normalized) ||
    (normalized.includes('sign') && key !== 'signer');
}

function rejectCredentials(args) {
  const pending = [args];
  while (pending.length) {
    for (const [key, value] of Object.entries(pending.pop())) {
      if (blockedKey(key)) throw new RetainError('Credential, signature and broadcast inputs are forbidden.');
      if (value !== null && typeof value === 'object') pending.push(value);
    }
  }
}

function conforms(value, schema) {
  if (schema.anyOf) return schema.anyOf.some((part) => conforms(value, part));
  if (schema.enum) return schema.enum.includes(value);
  if (typeof value !== (schema.type === 'integer' ? 'number' : schema.type)) return false;
  if (schema.type === 'string') return value.length >= (schema.minLength ?? 0) &&
    value.length <= (schema.maxLength ?? Infinity) && (!schema.pattern || new RegExp(schema.pattern).test(value));
  if (schema.type === 'number' || schema.type === 'integer') return Number.isFinite(value) &&
    (schema.type !== 'integer' || Number.isSafeInteger(value)) &&
    value >= (schema.minimum ?? -Infinity) && value <= (schema.maximum ?? Infinity);
  return true;
}

function validate(name, args) {
  if (!isObject(args)) throw new RetainError('Tool arguments must be a JSON object.');
  rejectCredentials(args);
  const schema = tools.find((tool) => tool.name === name).inputSchema;
  let required = schema.required;
  let allowed = Object.keys(schema.properties);
  if (name === 'retain_build_tx') {
    if (!Object.hasOwn(ACTION_FIELDS, args.action)) throw new RetainError('Unsupported transaction action.');
    required = [...required, ...ACTION_FIELDS[args.action]];
    allowed = [...required, 'from', 'signer', 'rpcUrl', 'offline', ...(args.action === 'borrow' ? ['collateral'] : [])];
  }
  if (Object.keys(args).some((key) => !allowed.includes(key))) throw new RetainError('Unexpected tool argument.');
  for (const key of required) if (!Object.hasOwn(args, key)) throw new RetainError(`Missing argument: ${key}.`);
  for (const [key, value] of Object.entries(args)) {
    if (!conforms(value, schema.properties[key])) throw new RetainError(`Invalid argument: ${key}.`);
    if (key === 'rpcUrl' || key === 'dataUrl') endpoint(value);
  }
}

function summaryOf(live) {
  const summary = live?.offerSummary;
  if (!isObject(summary)) return null;
  const keys = ['totalCount', 'openCount', 'filledCount', 'sealedLoans', 'activeLoans', 'repaidLoans', 'defaultedLoans'];
  const result = Object.fromEntries(keys.map((key) => [key, Number.isSafeInteger(summary[key]) && summary[key] >= 0 ? summary[key] : null]));
  const { totalCount, openCount, filledCount } = result;
  return { ...result, block: live.block, cancelledCount: [totalCount, openCount, filledCount].includes(null)
    ? null : Math.max(0, totalCount - openCount - filledCount) };
}

function offerIndex(entries) {
  return new Map((Array.isArray(entries) ? entries : []).filter((row) => row &&
    ((Number.isSafeInteger(row.id) && row.id > 0) || (typeof row.id === 'string' && /^[1-9][0-9]*$/.test(row.id))))
    .map((row) => [String(row.id), row]));
}

async function listOffers(args, chain, state) {
  const offers = await getOffers(chain, state.offerCount);
  const { live, liveError } = await getLive(args, chain);
  const filled = offerIndex(live?.filledOffers);
  const current = offerIndex(live?.offers);
  const want = ADDRESS.test(args.token ?? '') ? address(args.token) : args.token?.toLowerCase();
  const candidates = args.includeAll ? offers : offers.filter((row) => row.available >= row.minBorrowHype);
  const meta = await tokenMeta(chain, candidates.map((row) => row.collateral));
  const result = [];
  for (const row of candidates) {
    const token = meta.get(row.collateral);
    if (want && want !== row.collateral && want !== token.symbol?.toLowerCase()) continue;
    const key = String(row.id);
    const fill = filled.get(key);
    const external = fill ?? current.get(key);
    const source = typeof external?.collateral === 'string' && external.collateral.toLowerCase() === row.collateral &&
      typeof external.lender === 'string' && external.lender.toLowerCase() === row.lender &&
      ['OPERATOR-PILOT', 'EXTERNAL'].includes(external.source) ? external.source : null;
    const open = row.available >= row.minBorrowHype;
    const status = open ? 'OPEN' : fill ? 'FILLED' : row.available === 0n && live?.block === chain.block.number &&
      live.offerSummary?.filledCount === filled.size ? 'CANCELLED' : 'CLOSED';
    result.push({ ...displayOffer(row, token), source, state: status,
      borrowUrl: `${SITE_URL}/#borrow?token=${encodeURIComponent(row.collateral)}` });
  }
  return { offerCount: integer(state.offerCount), offers: result, liveBlock: live?.block ?? null, liveError };
}

async function listLoans(args, chain, state) {
  const rows = await getLoans(chain, state.loanCount, args.loanId === undefined ? undefined : id(args.loanId, 'loanId'));
  const loans = args.activeOnly ? rows.filter((row) => row.status === 'ACTIVE') : rows;
  const meta = await tokenMeta(chain, loans.map((row) => row.collateral));
  return { loanCount: integer(state.loanCount), loans: loans.map((row) => {
    const { id: loanId, count, repayAmount, reservation, status, ...loan } = row;
    const token = meta.get(row.collateral);
    return { ...loan, id: integer(loanId), status: status === 'ACTIVE' && row.matured ? 'MATURED' : status, onChainStatus: status,
      ...token, countWei: String(count), count: units(count, token.decimals), repayAmountWei: String(repayAmount),
      repayAmountHype: units(repayAmount), maturityUtc: utc(row.maturity),
      reservation: { ...publicIntegers(reservation), lineId: integer(reservation.lineId) }, receiptUrl: `${SITE_URL}/#loan/${loanId}` };
  }) };
}

export async function callTool(name, args) {
  validate(name, args);
  if (name === 'retain_build_tx') return buildTx(args);
  const chain = await pinnedChain(args);
  const base = { chainId: CHAIN_ID, block: chain.block };
  if (name === 'retain_verify_cell') return { ...base, ...await verifyCell(chain, id(args.loanId, 'loanId')) };
  if (name === 'retain_quote_lender') return quoteLender(args, chain);
  const state = await protocolState(chain);
  if (name === 'retain_status') {
    const { live, liveError } = await getLive(args, chain);
    return { ...base, protocol: publicProtocol(state), offerSummary: summaryOf(live), liveError };
  }
  if (name === 'retain_offers') return { ...base, ...await listOffers(args, chain, state) };
  return { ...base, ...await listLoans(args, chain, state) };
}
