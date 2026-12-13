# retain-mcp

[![npm version of retain-mcp](https://img.shields.io/npm/v/retain-mcp?style=flat&labelColor=09231B&color=007A4D)](https://www.npmjs.com/package/retain-mcp) [![contract tests (forge test and halmos) on main](https://img.shields.io/github/actions/workflow/status/retain-count/retain/verify.yml?branch=main&label=forge%20%2B%20halmos&style=flat&labelColor=09231B)](https://github.com/retain-count/retain/actions/workflows/verify.yml) [![Sourcify verification of RetainEscrow](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsourcify.dev%2Fserver%2Fv2%2Fcontract%2F99901%2F0x1c3ad48dedf52fd1ea547535ebaada89eebec81d&query=%24.match&label=Sourcify%20RetainEscrow&style=flat&labelColor=09231B&color=007A4D)](https://repo.sourcify.dev/99901/0x1c3ad48dedf52fd1ea547535ebaada89eebec81d) [![Sourcify verification of RetainCell](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsourcify.dev%2Fserver%2Fv2%2Fcontract%2F99901%2F0xda2034cb9ddcf713da41a36a86a588987b9b5f55&query=%24.match&label=Sourcify%20RetainCell&style=flat&labelColor=09231B&color=007A4D)](https://repo.sourcify.dev/99901/0xda2034cb9ddcf713da41a36a86a588987b9b5f55) [![Sourcify verification of RetainLens](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsourcify.dev%2Fserver%2Fv2%2Fcontract%2F99901%2F0xd3b8b21e3d1b843309eadf905c6cc178a5edc712&query=%24.match&label=Sourcify%20RetainLens&style=flat&labelColor=09231B&color=007A4D)](https://repo.sourcify.dev/99901/0xd3b8b21e3d1b843309eadf905c6cc178a5edc712) [![license](https://img.shields.io/github/license/retain-count/retain?style=flat&labelColor=09231B&color=007A4D)](LICENSE)

Loan 12 on Elysium was repaid at block 23,066,623. Ask this server about it today and the loan record still says 766.96714 KNTQ, the cell that held them says 0, and the check passes. Both numbers are right.

![Loan 12's cell after repayment, drawn as an empty quartz block on a daylight bench. Engraved inside it is the loan record, loans(12).count = 766967140000000000000, 766.96714 KNTQ. Its end face carries the cell's 45 bytes of EIP-1167 code, delegating to RetainCell 0xda20…5f55. A rule beside it runs from 0 to 800 KNTQ: the record is marked at 766.96714, balanceOf(cell) at 0. Above it: retain_verify_cell → passed: true, cell 0x1218…934a, block 23,759,644.](https://raw.githubusercontent.com/retain-count/retain/main/.github/readme/retain-mcp-cover-947e67e3f9c9.png)

`retain-mcp` is an MCP server for [retain](https://retaincount.xyz), fixed-term HYPE loans on Elysium (chain 99901). It reads offers, loans and the 45-byte cell that holds each loan's collateral, prices an offer before you post it, and returns transactions for you to sign. It takes no keys and sends nothing.

`npx -y retain-mcp` · stdio · Node.js 18 or newer · no dependencies · 6 tools · 2 resources

## Loan 12 from a shell

Nothing to configure. Pipe three JSON-RPC lines into the server. It answers each request on its own line and exits when the input ends.

```sh
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"shell","version":"0"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"retain_verify_cell","arguments":{"loanId":12}}}' \
  | npx -y retain-mcp
```

The reply to `id` 2 carries the result twice: as JSON text in `content` and as `structuredContent`. Every reply in this README was recorded on Node.js 26.13.1; the package supports Node.js 18 or newer. This one was read at block 23,759,644, 13 Dec 2026 06:56 UTC, and is reformatted here:

```json
{
  "chainId": 99901,
  "block": {
    "number": 23759644,
    "hex": "0x16a8b1c",
    "timestamp": 1797145003,
    "utc": "2026-12-13T06:56:43.000Z",
    "baseFeePerGas": "500100000"
  },
  "loanId": 12,
  "status": "REPAID",
  "cell": "0x12180eed68ffa327e18d1836b7caf4e5767d934a",
  "collateral": "0xe45a355d9e9cad2ad85f2d03e3ee3102a036acf0",
  "cellImpl": "0xda2034cb9ddcf713da41a36a86a588987b9b5f55",
  "codeBytes": 45,
  "codeMatches": true,
  "implementationMatches": true,
  "countWei": "766967140000000000000",
  "balanceWei": "0",
  "exactBalanceMatch": false,
  "balancePass": true,
  "passed": true
}
```

Run it yourself and the block will be later. The other fields stay as printed for as long as the cell stays empty.

## Two numbers, one cell

![The two numbers retain_verify_cell compares, for two KNTQ loans on one 0 to 800 KNTQ scale. Top: the 45 bytes both cells run, with bytes 11 to 30 bracketed as 0xda2034cb9ddcf713da41a36a86a588987b9b5f55 = RetainEscrow.cellImpl(). Loan 12, REPAID: countWei 766.96714, balanceWei 0; the rule for REPAID is balance == 0, so balancePass is true and exactBalanceMatch false. Loan 2, ACTIVE: countWei and balanceWei both 655.11737; the rule is balance >= count, balancePass and exactBalanceMatch true. Bottom: passed = codeMatches && implementationMatches && balancePass, true for both.](https://raw.githubusercontent.com/retain-count/retain/main/.github/readme/retain-mcp-two-f17ac53424e2.png)

- `countWei` comes from the loan record, `RetainEscrow.loans(12)`. It is the count sealed when the loan opened, and nothing lowers it afterwards. [`repay`](https://github.com/retain-count/retain/blob/f0b56a17efb1625f3825b25c60047eebc2167257/contracts/src/RetainEscrow.sol#L187-L198) marks the loan `REPAID` and has the cell send exactly that count back to the borrower.
- `balanceWei` is the collateral token's `balanceOf(cell)` at the same block.
- `balancePass` reads the two by status. An `ACTIVE` loan passes with `balance >= count`. A `REPAID` or `DEFAULTED` loan passes only with an empty cell, so a repaid cell that later receives tokens from anyone fails. `exactBalanceMatch` is the plain `balance == count`, reported beside it and left out of `passed`.
- `codeMatches` compares the cell's runtime code, byte for byte, with a 45-byte EIP-1167 clone that the package builds from the RetainCell address it ships with, `0xda2034cb9ddcf713da41a36a86a588987b9b5f55`.
- `implementationMatches` compares `RetainEscrow.cellImpl()` with that same shipped address. It does not read the cell's code. The two checks run separately, and `passed` needs both.
- `passed` is [`codeMatches && implementationMatches && balancePass`](https://github.com/retain-count/retain/blob/f0b56a17efb1625f3825b25c60047eebc2167257/mcp/src/chain.mjs#L150-L169).

Loan 2 shows the other side. At block 23,759,654 it was `ACTIVE` with 655.11737 KNTQ in the record and in the cell, so `exactBalanceMatch` was true as well. It matures at 16 Dec 2026 04:13 UTC. After that, read it again.

## Where the count went

The check reads the present. The history of loan 12 is in two transactions and one record, and all three name the same cell, `0x12180eed68ffa327e18d1836b7caf4e5767d934a`, and the same count.

| Source | Loan 12 |
|---|---|
| [Borrow](https://elyscan.live/tx/0x224cf99ffd126b36962548b99a4838777f43a3ccfd05ecbf3235b905eb097a79), block 22,852,234 | 766.96714 KNTQ into the cell, 0.999999999898657295 HYPE to the borrower, K fixed at 1.039999999894603587 HYPE |
| [Repayment](https://elyscan.live/tx/0xa60f6c14f06010d6f29c2573441a2a821006b29844207214c9e99737c51380bc), block 23,066,623 | K paid to the lender, `Released` with the same 766.96714 KNTQ to the borrower, cell balance 766.96714 → 0 |
| `retain_loans` with `{"loanId": 12}` | the record, below |

```json
{
  "block": {"number": 23759631},
  "loanCount": 12,
  "loans": [
    {
      "id": 12,
      "status": "REPAID",
      "symbol": "KNTQ",
      "decimals": 18,
      "cell": "0x12180eed68ffa327e18d1836b7caf4e5767d934a",
      "countWei": "766967140000000000000",
      "count": "766.96714",
      "repayAmountWei": "1039999999894603587",
      "repayAmountHype": "1.039999999894603587",
      "maturityUtc": "2026-12-19T01:58:11.000Z",
      "receiptUrl": "https://retaincount.xyz/#loan/12"
    }
  ]
}
```

Left out of this excerpt: `chainId`, the rest of `block`, and `borrower`, `maturity`, `lender`, `collateral`, `rc`, `matured`, `onChainStatus`, `reservation` in the loan. The [receipt page](https://retaincount.xyz/#loan/12) shows the same loan without a wallet.

`retain_verify_cell` cannot tell you where a count went, how much HYPE moved, or what KNTQ was worth. A pass covers one cell's 45 bytes, the implementation address inside them, and one balance. It is not a review of RetainEscrow, RetainCell or the collateral token.

## Add it to a client

```sh
claude mcp add retain -- npx -y retain-mcp     # Claude Code
codex mcp add retain -- npx -y retain-mcp      # Codex
```

A client that reads an `mcpServers` JSON file takes this entry:

```json
{
  "mcpServers": {
    "retain": { "command": "npx", "args": ["-y", "retain-mcp"] }
  }
}
```

The server speaks MCP over stdio and accepts protocol versions 2025-06-18, 2025-03-26 and 2024-11-05. A request for any other version is answered with 2025-06-18. It runs without flags. `--version` and `--help` print and exit, and any other flag exits with status 2.

## What each tool reads

- **`retain_status`** answers with the contract addresses, the fixed limits and the offer and loan counts. Call it with no arguments, or with any of the optional `rpcOnly`, `rpcUrl` and `dataUrl`. Chain values come from `RetainLens.protocolState()`, the offer tallies in `offerSummary` from `live.json`.
- **`retain_offers`** lists open offers, or every offer with `includeAll: true`. Filter with `token`, a symbol or an address. Terms come from `RetainLens.getOffers()`, the `source` label from `live.json`.
- **`retain_loans`** returns terms, cell, count, K, maturity and any reservation, for one `loanId` or all loans (`activeOnly: true` keeps the open ones). It reads `RetainLens.getLoans()`.
- **`retain_verify_cell`** runs the cell check above for a required `loanId`. It reads the cell's code, `RetainEscrow.loans()`, `RetainEscrow.cellImpl()` and the token's `balanceOf()`.
- **`retain_quote_lender`** prices an offer you might post. All five arguments are required: `token`, `ltv`, `termDays`, `rateBps`, `sizeHype`. Prices come from the snapshot in `site_data.json`.
- **`retain_build_tx`** returns unsigned steps for seven actions: `create-offer`, `borrow`, `repay`, `cancel-offer`, `claim-default`, `reserve-roll` and `execute-roll`. It takes the action's fields, and optionally `from`, `offline` and `signer`.

Three things to know when you read the replies:

- **One block per call.** Every chain read inside a call uses the block in its `block` field, and the next call may use a later one. No tool takes an earlier block as an argument.
- **The feeds have their own blocks.** `live.json` and `site_data.json` come from the data endpoint, each with its own block. The block of `live.json` is `offerSummary.block` in `retain_status` and `liveBlock` in `retain_offers`. The block of `site_data.json` is `priceSnapshot.block` in `retain_quote_lender`. The chain reads of a call are at `block.number`. In the quote below, the price snapshot was 3,151 blocks behind the chain. `rpcOnly: true` leaves `live.json` out of `retain_status` and `retain_offers`, and `offerSummary` and `liveBlock` come back null. If `live.json` fails, `liveError` says so and the chain fields still arrive. `retain_quote_lender` cannot answer without `site_data.json`.
- **Units.** Fields ending in `Wei` are decimal strings of wei or token base units. Check `decimals` before converting: `"766967140000000000000"` at 18 decimals is 766.96714. In the read tools `loanId` is a JSON integer. `rateBps` covers the whole 3-, 7- or 14-day term.

## Pricing an offer before you post it

Offer 8, the one loan 12 drew on, lent HYPE for 7 days at 400 bps. Quote the same term and rate at 45% of the snapshot price, for 1 HYPE. These are the `tools/call` params:

```json
{
  "name": "retain_quote_lender",
  "arguments": {"token": "KNTQ", "ltv": 0.45, "termDays": 7, "rateBps": 400, "sizeHype": 1}
}
```

Part of the reply, read at block 23,759,725:

```json
{
  "priceSnapshot": {"block": 23756574, "timestamp": 1797144628},
  "token": {
    "address": "0xe45a355d9e9cad2ad85f2d03e3ee3102a036acf0",
    "symbol": "KNTQ",
    "decimals": 18,
    "pxH": 0.0028908160629340838
  },
  "hypePerTokenWei": "1300867228320337",
  "countWei": "768717958473892152917",
  "principalWei": "999999999999999999",
  "kWei": "1039999999999999999",
  "breakEvenPriceRatio": 0.46799999999999975,
  "breakEvenDrop": 0.5320000000000003,
  "dd7": -0.4086357350784152,
  "history": {
    "windowDays": 30,
    "from": 1794553200,
    "to": 1797141600,
    "dt": 3600,
    "closes": 720,
    "step": 168,
    "starts": 552,
    "endedBelowK": 0,
    "share": 0
  },
  "lenderOutcome": "min(K, V_T) HYPE",
  "buildTx": {
    "action": "create-offer",
    "collateral": "0xe45a355d9e9cad2ad85f2d03e3ee3102a036acf0",
    "hypePerTokenWei": "1300867228320337",
    "termDays": 7,
    "rateBps": 400,
    "minBorrowWei": "10000000000000000",
    "amountWei": "1000000000000000000"
  }
}
```

Left out of this excerpt: `chainId`, `block`, `ltv`, `termDays`, `rateBps`, `sizeHype`, `hypePerToken`, `count`, `principalHype`, `kHype`, `dd7ExceedsBreakEvenDrop`, `scenarios`, `warnings`.

- `hypePerTokenWei` is `ltv × pxH`, in HYPE wei per 10^18 base units of the token (one whole KNTQ), rounded down: 0.001300867228320337 HYPE.
- `countWei` is the size divided by that price, rounded down: 768.717958473892152917 KNTQ. `principalWei` is the count times the price, rounded down again: 0.999999999999999999 HYPE.
- `kWei` adds the interest rounded up, as [the contract does](https://github.com/retain-count/retain/blob/f0b56a17efb1625f3825b25c60047eebc2167257/contracts/src/RetainEscrow.sol#L533-L535): 1.039999999999999999 HYPE.
- `breakEvenPriceRatio` is where the count is worth exactly K, 0.468 of the snapshot price. `dd7` is the deepest fall from an hourly close to a low within the next 7 days in the snapshot's data, −40.9%.
- `history` counts the past: of 552 seven-day windows in the last 30 days of hourly closes, 0 ended below break-even.

![retain_quote_lender for KNTQ at ltv 0.45, 7 days, 400 bps, 1 HYPE, drawn as a model at maturity. The x axis is the KNTQ price at maturity divided by the snapshot price, the y axis HYPE. A dashed line is the count's value, a flat line is K = 1.039999999999999999 HYPE, and the lender's side, min(K, V_T), follows the value up to break-even at 0.468 and K above it. Points mark the scenarios at 0, -30, -50 and -70 percent. A side panel: 552 seven-day windows in 30 days, 0 ended below break-even.](https://raw.githubusercontent.com/retain-count/retain/main/.github/readme/retain-mcp-quote-82e1b0ba5e9d.png)

`lenderOutcome` reads `min(K, V_T) HYPE`. That is a model of the lender's side at maturity. The contract reads no price and sells nothing. A loan repaid before maturity pays the lender K. An unpaid one lets the lender claim the sealed count from maturity, and what that count fetches is up to the market. `scenarios` applies 0, −30%, −50% and −70% to the snapshot price under the same model.

## Unsigned steps

`retain_build_tx` turns an action into calls for you to sign. It never signs. Here it is asked to borrow from offer 8 with loan 12's count, as `tools/call` params:

```json
{
  "name": "retain_build_tx",
  "arguments": {
    "action": "borrow", "offerId": 8,
    "countWei": "766967140000000000000", "minPrincipalWei": "10000000000000000"
  }
}
```

Part of the reply:

```json
{
  "block": {"number": 23759737},
  "unsigned": true,
  "broadcast": false,
  "transactions": [
    {
      "step": 1,
      "description": "Approve the exact collateral count.",
      "to": "0xe45a355d9e9cad2ad85f2d03e3ee3102a036acf0",
      "valueWei": "0",
      "data": "0x095ea7b30000000000000000000000001c3ad48dedf52fd1ea547535ebaada89eebec81d00000000000000000000000000000000000000000000002993cea643914a4000",
      "signature": "approve(address,uint256)"
    },
    {
      "step": 2,
      "description": "Seal collateral and borrow HYPE.",
      "to": "0x1c3ad48dedf52fd1ea547535ebaada89eebec81d",
      "valueWei": "0",
      "data": "0xadf459ca000000000000000000000000000000000000000000000000000000000000000800000000000000000000000000000000000000000000002993cea643914a4000000000000000000000000000000000000000000000000000002386f26fc10000",
      "signature": "borrow(uint256,uint256,uint256)"
    }
  ],
  "quote": {"valid": false, "principal": "999999999898657295", "repayAmount": "1039999999894603587"},
  "warnings": ["The quoted principal does not meet the borrowing terms."]
}
```

Left out of this excerpt: `action`, `chainId`, `offline`, `signer`, `from`, `gasPolicy`, `simulations` at the top, `gasPolicy`, `castSend`, `unsigned`, `broadcast` in each step, and `maturityIfNow` in `quote`. In `block`, only `number` is kept.

The Lens quote returns loan 12's own principal and K, with `valid: false`. The warning does not say why: the builder writes that line whenever the quote is invalid or its principal is below `minPrincipalWei`. The reason is in offer 8. `retain_offers` with `includeAll: true` read it at block 23,759,689 with `availableWei` `"101342705"`, 0.000000000101342705 HYPE. The Lens [counts a principal as within an offer](https://github.com/retain-count/retain/blob/f0b56a17efb1625f3825b25c60047eebc2167257/contracts/src/RetainLens.sol#L236-L238) only when it is at least `minBorrowHype` and at most what is left, and the 0.999999999898657295 HYPE principal is far above that. The steps are still built, so you can read them.

- Each step's `to`, `valueWei` and `data` are the call. `signature` names it. `gasPolicy` caps the fee at the larger of 1.5 gwei and twice the base fee plus one, with no priority fee.
- Each step also carries `castSend`, the same call written as a Foundry command for the `signer` you choose: `ledger` by default, `trezor` or `interactive`. Nothing runs it unless you do.
- Add a public address as `from` and each step is also run as an `eth_call` from it, at the same block. The steps run separately, so an approval in step 1 does not carry into the simulation of step 2. A step that reverts reports `ok: false`, the RPC error code and, when the node returns one, the 4-byte `revertSelector`.
- `offline: true` builds without any RPC call: `create-offer`, `cancel-offer`, `claim-default`, and `borrow` with an explicit `collateral`. Leave `from` unset. The fee cap falls back to 1.5 gwei, and no chain checks or quote are made. The quote's `buildTx` field is already shaped for it: pass it with `"offline": true` and the reply is one `createOffer` call to `0x1c3ad48dedf52fd1ea547535ebaada89eebec81d` with `valueWei` `"1000000000000000000"`.

The server accepts no private key, mnemonic, seed, keystore, password or signature, in arguments or in flags, and refuses anything named like one. Its RPC client can call only `eth_chainId`, `eth_blockNumber`, `eth_getBlockByNumber`, `eth_call` and `eth_getCode`.

## Error, false or empty

Five replies from one session, around block 23,759,786:

| Call | Reply | Read it as |
|---|---|---|
| `tools/call` for `retain_send` | `"error": {"code": -32602, "message": "Unknown tool"}` | The request never reached a tool. Names come from `tools/list`. |
| `retain_verify_cell` with `{"loanId": "12"}` | `"isError": true`, `Invalid argument: loanId.` | The input was refused: `loanId` is a JSON integer. |
| `retain_loans` with `{"loanId": 9999}` | `"isError": true`, `Loan does not exist at the pinned block.` | The tool could not answer. |
| `retain_verify_cell` with `{"loanId": 9999}` | `"passed": false`, `"status": "NONE"`, `"reason": "Loan does not exist at the pinned block."` | The check ran and failed. |
| `retain_offers` with `{"token": "KNTQ"}` | `"offers": []` | Normal. No KNTQ offer was open at that block. `includeAll: true` lists the filled ones. |

A tool error arrives as a result with `isError` and a one-line `error` in `content`. A protocol error arrives as a JSON-RPC `error` object. Loan 12's `"balanceWei": "0"` is neither: it is the expected value for a repaid loan.

## Endpoints

| Setting | Default |
|---|---|
| `RETAIN_RPC_URL`, or `rpcUrl` where a tool lists it | `https://rpc.elysium.kinetiq.xyz` |
| `RETAIN_DATA_URL`, or `dataUrl` where a tool lists it | `https://data.retaincount.xyz` |

The RPC endpoint must serve chain 99901. Requests go over IPv4 with a `retain-mcp/<version>` User-Agent, time out after 15 seconds and stop at 32 MiB. A feed request gets one retry after a 429, 502, 503 or 504. An endpoint with a username, a password, a fragment or an IPv6 literal host is refused.

## Two resources

- `retain://protocol/summary`, Markdown: how a loan works, the four contract addresses and the endpoints.
- `retain://protocol/contracts`, JSON: chain 99901, deploy block 19,161,727, the block that linked RETAIN (20,087,652), the addresses, and the fixed parameters: terms of 3, 7 or 14 days, at most 5,000 bps a term, a 2,000 bps cap on commitment fees, 0.01 HYPE minimum per offer and per borrow, 10,000 RETAIN per reserved HYPE and a 50,000 RETAIN line bond.

Both are fixed text inside the package. Reading them makes no network request.

[retaincount.xyz](https://retaincount.xyz) · [contracts and source](https://github.com/retain-count/retain)
