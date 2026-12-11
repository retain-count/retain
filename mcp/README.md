# retain-mcp

Read fixed-term HYPE loans on Elysium (`99901`). Inspect a loan's 45-byte collateral cell, quote terms, or prepare unsigned transactions. Node.js 18 or later. No runtime dependencies.

## Connect

Use `npx -y retain-mcp` as a stdio server command in your MCP client.

```json
{
  "mcpServers": {
    "retain": { "command": "npx", "args": ["-y", "retain-mcp"] }
  }
}
```

The default RPC is `https://rpc.elysium.kinetiq.xyz`. The price and activity feed is `https://data.retaincount.xyz`. Set `RETAIN_RPC_URL` or `RETAIN_DATA_URL` to use another endpoint. Tools also accept endpoint overrides where listed by `tools/list`. Requests use IPv4.

## Tools

| Tool | Result |
| --- | --- |
| `retain_status` | Protocol addresses, terms, limits and offer counts. |
| `retain_offers` | Open offers, or all offers with `includeAll: true`. Filter by symbol or collateral address. |
| `retain_loans` | Loan terms, sealed counts and reservations. Filter by `loanId` or `activeOnly`. |
| `retain_verify_cell` | Compare the deployed bytecode and collateral balance for a `loanId`. |
| `retain_quote_lender` | Quote a token, LTV, term, rate and size using the published price snapshot. Calculate the fixed repayment amount `K`, historical term windows and `min(K, V_T)` at maturity. |
| `retain_build_tx` | Build steps for `create-offer`, `borrow`, `repay`, `cancel-offer`, `claim-default`, `reserve-roll` and `execute-roll`. |

Resources are `retain://protocol/summary` and `retain://protocol/contracts`.

Chain reads are pinned to one block. The price and activity feeds carry their own snapshot blocks. `rpcOnly: true` skips the supplemental feed on status and offers. The offer `source` is `null` when the feed has no matching attribution. Monetary values in wei and token base units are decimal strings. Rates in `rateBps` apply to one 3-, 7- or 14-day term.

The builder returns `to`, `valueWei` and `data` for each step. An optional public `from` address adds simulations at the pinned block. Each simulation is independent, so an approval does not persist to a later step. The server accepts no credentials and sends no transactions. Review the steps before using your wallet.

`offline: true` builds `create-offer`, `cancel-offer`, `claim-default`, or `borrow` with explicit `collateral`. Leave `from` unset for offline builds.

[Retain](https://retaincount.xyz) · [MIT License](LICENSE)
