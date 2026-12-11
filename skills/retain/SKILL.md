---
name: retain
description: Read, verify, quote, and build unsigned transactions for Retain fixed-term oracle-free P2P HYPE loans on Elysium (chain 99901).
---

# retain

Fixed-term peer-to-peer HYPE loans against any Elysium token. A lender posts HYPE per token, a 3, 7 or 14 day term and a flat rate for that term. A borrower seals a count of the token in a 45-byte cell made for that loan alone and takes the HYPE. Nothing reads a price and nothing liquidates: repay K before maturity and the same count comes back; miss it and, from maturity, the lender may claim the count.

Use this skill to answer questions about the protocol, read its live state, check a loan's cell, work out a lender's terms, and prepare transactions that the user signs in their own wallet.

## Chain, contracts, data

| What | Value |
|---|---|
| Chain | Elysium mainnet, chain ID `99901`, gas token HYPE |
| RPC | `https://rpc.elysium.kinetiq.xyz` (call it over IPv4 and send a `User-Agent` header; without one it answers 403) |
| RetainEscrow | `0x1c3ad48dedf52fd1ea547535ebaada89eebec81d`: offers, reserve lines, loans, every payout |
| RetainLens | `0xd3b8b21e3d1b843309eadf905c6cc178a5edc712`: read-only paging and quotes |
| RetainCell | `0xda2034cb9ddcf713da41a36a86a588987b9b5f55`: the code every 45-byte cell runs by `DELEGATECALL` |
| $RETAIN | `0x95b1a956c528cad84ae1781896f9a798c38e2dc8`: reservation deposits and reserve-line bonds |
| Protocol summary | `https://retaincount.xyz/llms.txt` |
| Live state (15 s) | `https://data.retaincount.xyz/live.json`: open and filled offers, reserve lines, loans with their event ledger, `offerSummary` |
| Market data | `https://data.retaincount.xyz/site_data.json`: every listed token's pool price in HYPE (`pxH`), decimals (`dec`), hourly path (`h1`), worst 7-day drop (`dd7`) |
| Loan receipt | `https://retaincount.xyz/#loan/<loanId>` |
| Source | `https://github.com/retain-count/retain` (MIT; ABIs in `contracts/abi/`) |

The three contracts are immutable: no admin key, no pause, no upgrade path. Deployed at block 19161727; $RETAIN was linked once through `setRetainToken` at block 20087652.

## Rules

- **No oracle, no liquidation.** The escrow records the count and never asks what it is worth. A price fall during the term changes nothing.
- **One cell per loan.** `borrow` deploys a 45-byte EIP-1167 clone: `0x363d3d373d3d3d363d73` + the RetainCell address + `5af43d82803e903d91602b57fd5bf3`. The count sits in it until the loan ends.
- **Terms.** `termDays` is 3, 7 or 14. `rateBps` ≤ 5000, a flat rate for the one term. `hypePerToken` is HYPE wei per 10^18 base units of the collateral, so HYPE per whole token = `hypePerToken × 10^dec / 10^36`. Minimum offer and minimum borrow: 0.01 HYPE.
- **K.** `principal = count × hypePerToken / 1e18` (rounded down); `K = principal + ceil(principal × rateBps / 10000)`.
- **Repay or claim.** `repay(loanId)` by the borrower only while `block.timestamp < maturity`, with `msg.value` exactly K; the count goes back. `claimDefault(loanId)` by the lender only once `block.timestamp >= maturity`; the count goes to the lender.
- **0% protocol fee.** Interest goes to the lender in full. A reserve line's commitment fee goes to its lender in full.
- **RESERVE-B, RC 1 → 2 → 1.** Lender B posts a reserve line (`createRefiLine`) with HYPE and a $RETAIN bond. The borrower calls `reserveRoll(loanId, lineId)`: `msg.value` = the commitment fee, and a $RETAIN deposit (approve it to RetainEscrow first) that comes back in full; the line's `reserveExpiry` must be on or before the loan's maturity. Before maturity and `reserveExpiry`, `executeReservedRoll(loanId)` with `msg.value` = the top-up pays lender A K, and the loan, its cell and its count continue under lender B. `rc` is 1 on a term, 2 while a line is locked to the loan, 0 once the loan has ended.
- **What a lender holds at maturity:** `min(K, V_T)` in HYPE, where `V_T` is the count's value then: K when the count is worth more than K, the count itself when it is worth less. That is a put sold for the rate. Quote it in HYPE for one term.
- **Rewards.** Rewards a sealed token pays are claimed from its cell with `harvestRewards(loanId)`, in that token's own reward asset: to the borrower during the term and after repayment, to the lender once maturity passes unpaid.
- **MONTRA staking.** Montra staking counts each day at the lowest balance the wallet held that day (1,000 MONTRA minimum), and MONTRA sold or sent out of the wallet before a staking round ends gives up that round's rewards on that part (`https://montralaunch.com/staking`). Sealing MONTRA in a cell sends it out of the wallet: tell a MONTRA borrower before they borrow.

## Commands

`contracts/script/retain_cli.py` needs Python 3 and nothing else. Every read of one command is pinned to one block, and the block is printed. Add `--json` to any command for machine output; `--rpc-only` keeps it off the data endpoints.

```sh
git clone https://github.com/retain-count/retain && cd retain
CLI=contracts/script/retain_cli.py

python3 $CLI status                    # RetainLens.protocolState() and the counts; live.json offerSummary when reachable
python3 $CLI offers                    # open offers; --all adds filled and cancelled ones; --token MONTRA (or 0x...)
python3 $CLI loans --active            # loans, maturity in UTC and time left or MATURED; --id 3 for one loan
python3 $CLI verify 3                  # the cell's 45 bytes, the count and the cell's balance; exit 1 on any mismatch
python3 $CLI quote-lender --token MONTRA --ltv 0.45 --days 7 --rate-bps 400 --size-hype 1.0
python3 $CLI build-tx create-offer --collateral 0x063f7cc5339f92a5fd7baf3d22233044fda1f327 \
  --hype-per-token-wei <from quote-lender> --term-days 7 --rate-bps 400 \
  --min-borrow-wei 10000000000000000 --amount-wei 1000000000000000000
```

- `quote-lender` turns an LTV of today's pool price into `hypePerToken` wei, the count the offer covers, K, how far the price can fall before the count is worth less than K (against the token's worst 7-day drop on record and its recorded hourly starts), and `min(K, V_T)` at 0%, −30%, −50% and −70%. It ends with the matching `build-tx create-offer` line.
- `build-tx` actions: `create-offer`, `borrow --offer-id --count-wei --min-principal-wei` (approve, then borrow), `repay --loan-id` (value = K read on chain), `cancel-offer --offer-id`, `claim-default --loan-id`, `reserve-roll --loan-id --line-id` (approve $RETAIN, then reserveRoll with the commitment fee), `execute-roll --loan-id` (value = the top-up). Each step prints `to`, `value`, calldata and a `cast send` line with the site's fee policy (`maxFeePerGas = max(1.5 gwei, 2 × baseFee + 1)`, priority 0). `--from <address>` adds read-only checks and a simulation; `--signer ledger|trezor|interactive` picks the signing flag.

Check a cell with the single-purpose script too:

```sh
python3 contracts/script/verify_cell.py 1 --rpc-url https://rpc.elysium.kinetiq.xyz
```

## Safety

- Never ask for, accept, store or pass on a private key, seed phrase or keystore password. Neither script takes one.
- Never send a transaction for the user. `build-tx` output is unsigned: the user reads the calldata, then signs in their own wallet or on a hardware signer (`--ledger`, `--trezor`), or with `--interactive`. Re-run `build-tx` just before signing; K, the top-up and the fee are read at one block.
- Quote every rate for its one term and every outcome in HYPE. Never turn a rate into a per-year figure.
- Say plainly that a lender who is not repaid holds the count, whatever it is worth at maturity.
