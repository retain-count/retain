<p align="center">
  <img src=".github/readme/retain.png" width="880" alt="A glass cell holding a stack of layers marked count sits on two rails that overlap beneath it: rail A, dark, engraved TERM-A, and rail B, amber, engraved RESERVE-B. Along the cell's base the reference count reads RC 1, then RC 2 at reserveRoll, then RC 1 again at executeReservedRoll. The cell is marked CELL-45. The mark and the name retain sit at the top left.">
</p>

<h3 align="center">HYPE loans against a count of tokens, with no oracle and no liquidation.</h3>

<p align="center">
  <a href="https://repo.sourcify.dev/99901/0x1c3ad48dedf52fd1ea547535ebaada89eebec81d"><img alt="sourcify" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fsourcify.dev%2Fserver%2Fv2%2Fcontract%2F99901%2F0x1c3ad48dedf52fd1ea547535ebaada89eebec81d&query=%24.match&label=sourcify&style=flat&labelColor=09231B&color=009E64"></a>
  <a href="https://github.com/retain-count/retain/actions/workflows/verify.yml"><img alt="foundry + halmos" src="https://img.shields.io/github/actions/workflow/status/retain-count/retain/verify.yml?branch=main&label=foundry%20%2B%20halmos&style=flat&labelColor=09231B&color=009E64"></a>
  <a href="contracts/foundry.toml"><img alt="solc 0.8.30" src="https://img.shields.io/badge/solc-0.8.30-4A6058?style=flat&labelColor=09231B"></a>
  <a href="https://elyscan.live/address/0x1c3ad48dedf52fd1ea547535ebaada89eebec81d"><img alt="Elysium 99901" src="https://img.shields.io/badge/Elysium-99901-009E64?style=flat&labelColor=09231B"></a>
  <a href="LICENSE"><img alt="license MIT" src="https://img.shields.io/badge/license-MIT-D48817?style=flat&labelColor=09231B"></a>
</p>

<p align="center">
  <a href="https://retaincount.xyz">Site</a> · <a href="https://retaincount.xyz/#borrow">Borrow</a> · <a href="https://retaincount.xyz/#lend">Lend</a> · <a href="https://retaincount.xyz/#roll">Roll</a> · <a href="https://retaincount.xyz/#docs">Docs</a> · <a href="#verify-the-bytes">Verify the bytes</a> · <a href="https://x.com/retaincountxyz">X</a>
</p>

retain lends HYPE against any Elysium token for 3, 7 or 14 days. The borrower's tokens go into a 45-byte cell deployed for that loan alone. The contract records how many went in and never asks what they are worth: the lender sets the HYPE per token once, in the offer, and no oracle reprices it and nothing liquidates. Repay the fixed sum K before maturity and the same count comes back. Miss it, and from maturity the lender may claim the count. In between, the price can fall any distance and the loan does not change.

A second lender can promise the next term in advance. A reserve line holds HYPE for the next term; a borrower can reserve part of it from the first day, with a commitment fee and a $RETAIN deposit, and before maturity roll onto it in one transaction. Lender B's HYPE and the borrower's shortfall pay lender A, and the count stays in its cell.

```sh
RPC=https://rpc.elysium.kinetiq.xyz
# fixed at deployment: $RETAIN per reserved HYPE, and the bond a reserve line posts
cast call 0x1c3ad48dedf52fd1ea547535ebaada89eebec81d "retainPerHype()(uint256)" --rpc-url $RPC
cast call 0x1c3ad48dedf52fd1ea547535ebaada89eebec81d "lenderLineBond()(uint256)" --rpc-url $RPC
# the $RETAIN token, zero until it is linked
cast call 0x1c3ad48dedf52fd1ea547535ebaada89eebec81d "retainToken()(address)" --rpc-url $RPC
# offer 1: lender, termDays, rateBps, collateral, hypePerToken, minBorrowHype, available
cast call 0x1c3ad48dedf52fd1ea547535ebaada89eebec81d "offers(uint256)(address,uint8,uint16,address,uint256,uint256,uint256)" 1 --rpc-url $RPC
```

## Contracts

Three contracts. [`RetainEscrow`](contracts/src/RetainEscrow.sol) holds every offer, reserve line and loan and the HYPE in them, and records each loan's count; the count itself sits in that loan's cell. [`RetainCell`](contracts/src/RetainCell.sol) is the code behind each loan's cell; RetainEscrow creates it once, in its constructor. [`RetainLens`](contracts/src/RetainLens.sol) only reads.

| Contract | Address | Used for |
|---|---|---|
| RetainEscrow | [`0x1c3ad48dedf52fd1ea547535ebaada89eebec81d`](https://elyscan.live/address/0x1c3ad48dedf52fd1ea547535ebaada89eebec81d) | offers, reserve lines, loans, every payout |
| RetainCell | [`0xda2034cb9ddcf713da41a36a86a588987b9b5f55`](https://elyscan.live/address/0xda2034cb9ddcf713da41a36a86a588987b9b5f55) | the code each 45-byte cell runs by `DELEGATECALL` |
| RetainLens | [`0xd3b8b21e3d1b843309eadf905c6cc178a5edc712`](https://elyscan.live/address/0xd3b8b21e3d1b843309eadf905c6cc178a5edc712) | paging and quotes, read-only |
| $RETAIN | [`0x95b1a956c528cad84ae1781896f9a798c38e2dc8`](https://elyscan.live/address/0x95b1a956c528cad84ae1781896f9a798c38e2dc8) | reservation deposits and reserve-line bonds |

Deployed at block 19161727 on Elysium, chain 99901. The ABIs are in [`contracts/abi/`](contracts/abi), the addresses in [`contracts/deployments/99901.json`](contracts/deployments/99901.json).

The site reads these Elysium contracts to price, route and measure tokens for display. RetainEscrow calls none of them.

| Contract | Address | Read for |
|---|---|---|
| PoolManager | [`0xE2e105d3F7209A9DA11f83cCf3E7398a753823F1`](https://elyscan.live/address/0xE2e105d3F7209A9DA11f83cCf3E7398a753823F1) | pool state |
| StateView | [`0x27eD73aE0652fdCf71d6793412A7525f32bE9dfE`](https://elyscan.live/address/0x27eD73aE0652fdCf71d6793412A7525f32bE9dfE) | pool prices |
| V4Quoter | [`0x379F556c5a748BD7Cc9baF0F7A344094Ac1814f5`](https://elyscan.live/address/0x379F556c5a748BD7Cc9baF0F7A344094Ac1814f5) | round-trip quotes |
| Montra registry | [`0xF1E2FA75422F889e565F3142bdbf60B28dce2aa7`](https://elyscan.live/address/0xF1E2FA75422F889e565F3142bdbf60B28dce2aa7) | the token list |
| Montra router | [`0xc6E9a8E1a99023B67067B8A3605403b8d7B3A157`](https://elyscan.live/address/0xc6E9a8E1a99023B67067B8A3605403b8d7B3A157) | routes to HYPE |
| Montra lens | [`0xb4c202910C40C3A83F6C55683460790AaEc487d4`](https://elyscan.live/address/0xb4c202910C40C3A83F6C55683460790AaEc487d4) | token details |
| Kinlend Morpho | [`0x8410eD2fCec62F4B314B15697F9c5e5524763A10`](https://elyscan.live/address/0x8410eD2fCec62F4B314B15697F9c5e5524763A10) | LLTV of the price-fed markets the site compares with |

## The cell

Each loan deploys one EIP-1167 clone of RetainCell: 45 bytes that copy the call, run RetainCell's code by `DELEGATECALL` against the cell's own balance, and return or revert. Only RetainEscrow can move anything through it: `release` and `claimRewards` are `onlyEscrow` ([L29](https://github.com/retain-count/retain/blob/main/contracts/src/RetainCell.sol#L29)).

```text
363d3d373d3d3d363d73              copy the call, prepare DELEGATECALL
<RetainCell, 20 bytes>            0xda2034cb9ddcf713da41a36a86a588987b9b5f55
5af43d82803e903d91602b57fd5bf3    forward all gas, return or revert
```

A loan's cell is the sixth field of `loans(loanId)`:

```sh
cast code $(cast call 0x1c3ad48dedf52fd1ea547535ebaada89eebec81d "loans(uint256)(address,uint8,uint64,address,address,address,uint256,uint256)" <loanId> --rpc-url $RPC | sed -n 6p) --rpc-url $RPC
```

The count goes in at `borrow`:

`contracts/src/RetainEscrow.sol`: [L158-L185](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L158-L185)
```solidity
function borrow(uint256 offerId, uint256 count, uint256 minPrincipalHype)
    external
    nonReentrant
    returns (uint256 loanId, address cell)
{
    Offer storage offer = offers[offerId];
    uint256 principal = Math.mulDiv(count, offer.hypePerToken, 1 ether);
    _requireOfferLiquidity(offer, principal);
    if (principal < minPrincipalHype) revert PrincipalBelowMinimum();

    uint256 repayAmount = _repayAmount(principal, offer.rateBps);
    uint64 maturity = _maturity(uint256(offer.termDays) * 1 days);
    offer.available -= principal;
    loanId = ++loanCount;
    cell = Clones.clone(cellImpl);
    loans[loanId] =
        Loan(msg.sender, Status.ACTIVE, maturity, offer.lender, offer.collateral, cell, count, repayAmount);

    IERC20 collateral = IERC20(offer.collateral);
    uint256 beforeBalance = collateral.balanceOf(cell);
    collateral.safeTransferFrom(msg.sender, cell, count);
    if (collateral.balanceOf(cell) != beforeBalance + count) revert CollateralMismatch();
    (bool paid,) = msg.sender.call{value: principal}("");
    if (!paid) revert HypeTransferFailed();
    emit Sealed(
        loanId, cell, msg.sender, offerId, offer.lender, offer.collateral, count, principal, repayAmount, maturity
    );
}
```

- `principal = count × hypePerToken`, rounded down ([L164](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L164)).
- The cell's balance must rise by exactly `count`. A token that keeps part of a transfer reverts with `CollateralMismatch` ([L179](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L179)).
- The principal is sent with all remaining gas. A borrower that cannot take HYPE cannot borrow ([L181](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L181)).
- `maturity` is the block time plus `termDays` days.

Three cells from a separate test build of RetainEscrow that ran on Elysium mainnet on 2026-12-05, blocks 17,666,631 to 17,672,378, with a 120-second day. It is not a contract you use; its cells show the 45 bytes on the real chain, with that build's RetainCell `0xef0fd4aa0b68570ef3881785dde5748ad0eefa62` in the middle:

| Loan | Cell | Sealed in | Block |
|---|---|---|---|
| 1 | [`0xdd25c4c0e88593ff9c7ad9ec9166508de85ee844`](https://elyscan.live/address/0xdd25c4c0e88593ff9c7ad9ec9166508de85ee844) | [`0xeb773837…`](https://elyscan.live/tx/0xeb773837d649252e60435b56eabb1cac0f8431ba0403feff0b9ebd2474785720) | 17,667,779 |
| 2 | [`0x2f6c07580ac1fa3cd4eeae2949902831e5956cff`](https://elyscan.live/address/0x2f6c07580ac1fa3cd4eeae2949902831e5956cff) | [`0xf10da1eb…`](https://elyscan.live/tx/0xf10da1eb67364eefca0daf9d54a589c3cc6dbea0a45932b4c3a60cac2f5ad552) | 17,667,928 |
| 3 | [`0xb109415d3e66aaef8d2d3d0073391cb61dd155d5`](https://elyscan.live/address/0xb109415d3e66aaef8d2d3d0073391cb61dd155d5) | [`0xe6692284…`](https://elyscan.live/tx/0xe66922840f62e283da5cae309b673f8056c78e2a9d9051e3a63810b7dc7afabd) | 17,668,081 |

```sh
cast code 0xdd25c4c0e88593ff9c7ad9ec9166508de85ee844 --rpc-url https://rpc.elysium.kinetiq.xyz
# 0x363d3d373d3d3d363d73ef0fd4aa0b68570ef3881785dde5748ad0eefa625af43d82803e903d91602b57fd5bf3
```

## A term

`K` is the principal plus interest, the interest rounded up. A term is 3, 7 or 14 days and nothing else.

`contracts/src/RetainEscrow.sol`: [L533-L535](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L533-L535)
```solidity
function _repayAmount(uint256 principal, uint256 rate) private pure returns (uint256) {
    return principal + Math.mulDiv(principal, rate, 10_000, Math.Rounding.Ceil);
}
```
`contracts/src/RetainEscrow.sol`: [L525-L527](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L525-L527)
```solidity
function _validDuration(uint256 duration) private pure returns (bool) {
    return duration == 3 days || duration == 7 days || duration == 14 days;
}
```

`repay` and `claimDefault` are the only two ways a count leaves its cell:

`contracts/src/RetainEscrow.sol`: [L187-L199](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L187-L199)
```solidity
function repay(uint256 loanId) external payable nonReentrant {
    Loan storage loan = _activeLoan(loanId);
    if (msg.sender != loan.borrower) revert Unauthorized();
    if (block.timestamp >= loan.maturity) revert LoanMatured();
    if (msg.value != loan.repayAmount) revert WrongValue();
    loan.status = Status.REPAID;
    _releaseReserve(loanId, loan.borrower);
    _tryHarvestRewards(loanId, loan, loan.borrower);
    IRetainCell(loan.cell).release(loan.collateral, loan.borrower, loan.count);
    _payoutHype(loan.lender, msg.value);
    emit Repaid(loanId, loan.lender, msg.value);
    emit Released(loanId, loan.borrower, loan.count);
}
```
`contracts/src/RetainEscrow.sol`: [L225-L235](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L225-L235)
```solidity
function claimDefault(uint256 loanId) external nonReentrant {
    Loan storage loan = _activeLoan(loanId);
    if (msg.sender != loan.lender) revert Unauthorized();
    if (block.timestamp < loan.maturity) revert LoanNotMatured();
    loan.status = Status.DEFAULTED;
    _releaseReserve(loanId, loan.borrower);
    _tryHarvestRewards(loanId, loan, loan.lender);
    IRetainCell(loan.cell).release(loan.collateral, loan.lender, loan.count);
    emit DefaultClaimed(loanId, loan.lender, loan.count);
    emit Released(loanId, loan.lender, loan.count);
}
```

- Only the borrower repays, only before maturity, and only with exactly `K` ([L191](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L191)).
- The count stored at `borrow` is what comes back; nothing recomputes it ([L195](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L195)).
- Only the lender claims, and only from maturity ([L228](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L228)).
- Both end a reservation if the loan holds one, and harvest rewards on the way out.

## Reserve, execute, release

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/readme/fig1-rails-dark.svg">
    <img src=".github/readme/fig1-rails-light.svg" width="880" alt="A timing diagram with rows for the borrower, lender A on rail A, lender B on rail B, the cell, the submitter, and the reference count from RetainLens. Lender A posts createOffer; the borrower calls borrow and the count enters the cell at RC 1. Lender B posts createRefiLine. reserveRoll locks part of line.free to the loan, takes the retainDeposit, and RC becomes 2. executeReservedRoll, by the borrower or by the submitter that setAutoExecute named, pays lender A K from refiUsed and the borrower's topUp; lender B becomes loan.lender, newMaturity is refiDuration later, and RC returns to 1. The count row stays one flat band from borrow to the end. Below, five calls end RC 2, each with its window: executeReservedRoll up to reserveExpiry and before maturity; repay before maturity, returning the count; refinance onto a new term offer before maturity, returning the reserved HYPE and the deposit; releaseExpiredReserve by anyone after reserveExpiry, returning the reserved HYPE and the deposit; claimDefault from maturity, giving the count to lender A. The axis marks reserveExpiry <= maturityA.">
  </picture>
</p>
<sub>FIG. 1. A loan and its roll, from <code>borrow</code>, <code>reserveRoll</code>, <code>executeReservedRoll</code>, <code>releaseExpiredReserve</code>, <code>repay</code> and <code>claimDefault</code> in <code>RetainEscrow.sol</code>, and <code>rc</code> in <code>RetainLens.sol</code>. A diagram of the rules: the spacing is not to scale.</sub>

A reserve line is posted with HYPE and a $RETAIN bond:

`contracts/src/RetainEscrow.sol`: [L256-L263](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L256-L263), [L279](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L279)
```solidity
if (address(retainToken) == address(0)) revert RetainTokenNotSet();
if (msg.value != maxReserveHype) revert WrongValue();
if (
    msg.value < MIN_OFFER_HYPE || collateral.code.length == 0 || refiPrincipalPerToken == 0
        || refiInterestBps > MAX_RATE_BPS || !_validDuration(refiDuration)
        || commitmentFeeBps > MAX_COMMITMENT_FEE_BPS
) revert InvalidTerms();
if (block.timestamp >= reserveExpiry) revert InvalidReserveExpiry();
// ...
_takeRetain(lenderLineBond);
```

The borrower reserves part of it for one loan, paying the commitment fee to lender B and depositing $RETAIN:

`contracts/src/RetainEscrow.sol`: [L315-L340](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L315-L340)
```solidity
function reserveRoll(uint256 loanId, uint256 refiLineId) external payable nonReentrant {
    if (address(retainToken) == address(0)) revert RetainTokenNotSet();
    Loan storage loan = _activeLoan(loanId);
    if (msg.sender != loan.borrower) revert Unauthorized();
    if (block.timestamp >= loan.maturity) revert LoanMatured();
    if (reservations[loanId].lineId != 0) revert AlreadyReserved();

    RefiLine storage line = refiLines[refiLineId];
    if (!line.active) revert LineInactive();
    if (line.collateral != loan.collateral) revert CollateralMismatch();
    if (line.reserveExpiry > loan.maturity || block.timestamp > line.reserveExpiry) revert InvalidReserveExpiry();

    uint256 rawRefi = Math.mulDiv(loan.count, line.refiPrincipalPerToken, 1 ether);
    uint256 reservedHype = Math.min(rawRefi, loan.repayAmount);
    if (reservedHype == 0 || reservedHype > line.free) revert InsufficientLiquidity();
    uint256 fee = Math.mulDiv(reservedHype, line.commitmentFeeBps, 10_000, Math.Rounding.Ceil);
    if (msg.value != fee) revert WrongValue();
    uint256 deposit = Math.mulDiv(reservedHype, retainPerHype, 1 ether, Math.Rounding.Ceil);

    line.free -= reservedHype;
    line.reserved += reservedHype;
    reservations[loanId] = Reservation(refiLineId, reservedHype, deposit, 0, false, address(0), 0);
    _takeRetain(deposit);
    _payoutHype(line.lender, fee);
    emit RollReserved(loanId, refiLineId, reservedHype, fee, deposit);
}
```

- The line must expire no later than the loan: `reserveExpiry <= maturity` ([L325](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L325)).
- The reserved HYPE leaves `line.free` and is bound to this `loanId`; a loan holds one reservation ([L320](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L320)).
- The fee goes to lender B in the same transaction and is not refunded.

Up to and including `reserveExpiry`, and before maturity, the roll executes:

`contracts/src/RetainEscrow.sol`: [L375-L423](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L375-L423)
```solidity
function executeReservedRoll(uint256 loanId) external payable nonReentrant {
    Reservation memory reservation = reservations[loanId];
    if (reservation.lineId == 0) revert NoReservation();
    Loan storage loan = _activeLoan(loanId);
    bool automatic = reservation.autoExecute && msg.sender == reservation.submitter && msg.value == 0;
    if (!automatic && msg.sender != loan.borrower) revert Unauthorized();
    if (block.timestamp >= loan.maturity) revert LoanMatured();

    RefiLine storage line = refiLines[reservation.lineId];
    if (block.timestamp > line.reserveExpiry) revert ReservationExpired();
    uint256 oldRepayAmount = loan.repayAmount;
    uint256 refiUsed = Math.min(reservation.hype, oldRepayAmount);
    uint256 topUp = oldRepayAmount - refiUsed;
    uint256 refund = reservation.preFundedTopUp;
    if (automatic) {
        if (topUp > refund) revert TopUpExceedsLimit();
        refund -= topUp;
    } else if (msg.value != topUp) {
        revert WrongValue();
    }

    address oldLender = loan.lender;
    uint256 unused = reservation.hype - refiUsed;
    line.reserved -= reservation.hype;
    if (line.active) line.free += unused;
    delete reservations[loanId];
    uint256 newRepayAmount = _repayAmount(refiUsed, line.refiInterestBps);
    uint64 newMaturity = _maturity(line.refiDuration);
    _tryHarvestRewards(loanId, loan, loan.borrower);
    loan.lender = line.lender;
    loan.maturity = newMaturity;
    loan.repayAmount = newRepayAmount;

    _payoutHype(oldLender, oldRepayAmount);
    if (!line.active) _payoutHype(line.lender, unused);
    _payoutHype(loan.borrower, refund);
    retainToken.safeTransfer(loan.borrower, reservation.retainDeposit);
    _returnBondAndEmit(reservation.lineId, line);
    emit RollExecuted(
        loanId,
        reservation.lineId,
        line.lender,
        refiUsed,
        topUp,
        newRepayAmount,
        newMaturity,
        reservation.retainDeposit
    );
}
```

- `refiUsed` and the borrower's top-up pay lender A the old `K`; lender B becomes the lender; the count stays in the same cell.
- The new maturity is the execution time plus `refiDuration` ([L402](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L402)).
- With `setAutoExecute` the borrower pre-funds exactly `maxTopUpHype` and names one `submitter` ([L351](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L351)). Only that address may execute for the borrower, only with no HYPE attached (with HYPE attached it reverts `Unauthorized`), and only within the pre-funded top-up ([L379](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L379)).

A reservation that is not executed stays until a call ends it; after `reserveExpiry` anyone may make that call:

`contracts/src/RetainEscrow.sol`: [L425-L434](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L425-L434)
```solidity
function releaseExpiredReserve(uint256 loanId) external nonReentrant {
    uint256 lineId = reservations[loanId].lineId;
    if (lineId == 0) revert NoReservation();
    Loan storage loan = loans[loanId];
    if (
        block.timestamp <= refiLines[lineId].reserveExpiry && block.timestamp < loan.maturity
            && loan.status == Status.ACTIVE
    ) revert ReservationStillLive();
    _releaseReserve(loanId, loan.borrower);
}
```
`contracts/src/RetainEscrow.sol`: [L445-L459](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L445-L459)
```solidity
function _releaseReserve(uint256 loanId, address borrower) private {
    Reservation memory reservation = reservations[loanId];
    if (reservation.lineId == 0) return;
    delete reservations[loanId];
    RefiLine storage line = refiLines[reservation.lineId];
    line.reserved -= reservation.hype;
    if (line.active) line.free += reservation.hype;
    else _payoutHype(line.lender, reservation.hype);
    _payoutHype(borrower, reservation.preFundedTopUp);
    retainToken.safeTransfer(borrower, reservation.retainDeposit);
    _returnBondAndEmit(reservation.lineId, line);
    emit ReserveReleased(
        loanId, reservation.lineId, reservation.hype, reservation.preFundedTopUp, reservation.retainDeposit
    );
}
```

- Reserved HYPE goes back to the line, or to lender B if the line was cancelled; a pre-funded top-up and the $RETAIN deposit go back to the borrower in full.
- `repay`, `refinance` and `claimDefault` end a reservation the same way.
- An executed roll ends it differently: the reserved HYPE pays lender A, a pre-funded top-up comes back less what it paid toward K, and the $RETAIN deposit comes back in full.

## Rewards

Some Elysium tokens pay rewards to whoever holds them. A cell is an ordinary holder, so rewards keep accruing to the sealed count, and `harvestRewards` sends them on in the asset they are paid in, never converted:

`contracts/src/RetainEscrow.sol`: [L237-L245](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L237-L245)
```solidity
function harvestRewards(uint256 loanId) external nonReentrant returns (bool ok, uint256 claimed) {
    Loan storage loan = loans[loanId];
    if (loan.status == Status.NONE) revert LoanNotActive();
    address recipient = loan.status == Status.REPAID
        || (loan.status == Status.ACTIVE && block.timestamp < loan.maturity)
        ? loan.borrower
        : loan.lender;
    return _tryHarvestRewards(loanId, loan, recipient);
}
```

- To the borrower while the loan is open and before maturity, and after it is repaid; to the lender once maturity has passed unpaid, and after a claim.
- `refinance` and an executed roll harvest to the borrower before the lender changes.
- RetainEscrow calls the cell with 200,000 gas (`REWARD_GAS`) and reverts with `InsufficientRewardGas` unless 223,174 are left at that point, so a low gas limit cannot skip the claim ([L485](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L485)). The cell calls the token without a limit of its own, so the token gets what is left of those 200,000. A token whose own claim fails does not stop the loan, and the event records `ok = false` ([L486](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L486)).
- The cell checks its balance of the sealed token before and after, and reverts with `CollateralDecreased` if the claim took any of it ([L37](https://github.com/retain-count/retain/blob/main/contracts/src/RetainCell.sol#L37)).

On Elysium mainnet, in the same test build, a third party called `harvestRewards` on a cell sealed with IMG ([`0x50406a751c7daf490b38e4ca118243c2e3b6fafc`](https://elyscan.live/address/0x50406a751c7daf490b38e4ca118243c2e3b6fafc)). 0.004875524146343139 MONTRA went to the borrower [`0x11a3a315d9f333d1c8318c36aa9c7866cda3d3d2`](https://elyscan.live/address/0x11a3a315d9f333d1c8318c36aa9c7866cda3d3d2), in the token it was paid in: [`0x436c5ba5…`](https://elyscan.live/tx/0x436c5ba5c69a38c492f7277882e24416de417a0507714f0a450c48494ded3652).

## $RETAIN

$RETAIN does two things in RetainEscrow, and both come back:

- A reservation deposit: the reserved HYPE times `retainPerHype`, rounded up ([L332](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L332)). It returns in full when the reservation ends.
- A reserve-line bond of `lenderLineBond` ([L279](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L279)). It returns once the line is closed and holds no reservation.

`retainPerHype` and `lenderLineBond` are fixed in the constructor. The token itself is linked once, by the deployer:

`contracts/src/RetainEscrow.sol`: [L116-L129](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L116-L129), [L502-L506](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L502-L506)
```solidity
constructor(address _retainToken, uint256 _retainPerHype, uint256 _lenderLineBond) {
    if (_retainPerHype == 0 || _lenderLineBond == 0) revert InvalidTerms();
    tokenSetter = msg.sender;
    if (_retainToken != address(0)) _setRetainToken(_retainToken);
    retainPerHype = _retainPerHype;
    lenderLineBond = _lenderLineBond;
    cellImpl = address(new RetainCell(address(this)));
}

function setRetainToken(address token_) external {
    if (msg.sender != tokenSetter) revert UnauthorizedSetter();
    if (address(retainToken) != address(0)) revert TokenAlreadySet();
    _setRetainToken(token_);
}
// ...
function _setRetainToken(address token_) private {
    if (token_.code.length == 0) revert InvalidToken();
    retainToken = IERC20(token_);
    emit RetainTokenSet(token_);
}
```

`retainToken()` returns `0x95b1a956c528cad84ae1781896f9a798c38e2dc8`, linked once in [`0x51eed499…`](https://elyscan.live/tx/0x51eed4993a4b915b5eaf371e017080d1c58de6d02e9a864eb27e9a85246b002f). That address is the only official `$RETAIN` contract accepted by RetainEscrow on Elysium (market page: [`dexscreener.com/elysium/0x95b1a956c528cad84ae1781896f9a798c38e2dc8`](https://dexscreener.com/elysium/0x95b1a956c528cad84ae1781896f9a798c38e2dc8)); unrelated contracts on the same chain may share the ticker. `setRetainToken` now reverts for everyone: `TokenAlreadySet` for the deployer, `UnauthorizedSetter` for any other caller.

Loan #1 completed the full lifecycle on Elysium mainnet — sealed, rolled onto a reserve line (`RC 1 -> 2 -> 1`) in [`0x535a4ba6…`](https://elyscan.live/tx/0x535a4ba6ae36a556aec8220c5eee57f6e0d7d4aa46455b40a530d57034436436), and repaid in full in [`0x57f873d7…`](https://elyscan.live/tx/0x57f873d762499a60d9acea27bd43e797c351dae2d580617c3690620d720d5949) — readable without a wallet at [`https://retaincount.xyz/#loan/1`](https://retaincount.xyz/#loan/1).

RetainEscrow takes no fee of its own. Every HYPE a borrower pays goes to a lender, and every $RETAIN deposit and bond goes back to whoever posted it.

## Who moves what

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/readme/fig2-moves-dark.svg">
    <img src=".github/readme/fig2-moves-light.svg" width="880" alt="A flow diagram of RetainEscrow, RetainCell and RetainLens. Each role box lists the calls it may make: the borrower borrow, repay, refinance, reserveRoll, setAutoExecute, disableAutoExecute and executeReservedRoll; lender A createOffer, cancelOffer and claimDefault; lender B createRefiLine, cancelRefiLine and reclaimRefiLineBond; the submitter executeReservedRoll; anyone harvestRewards, releaseExpiredReserve and withdrawClaimableHype; the tokenSetter setRetainToken, once. HYPE arrows carry the principal and any pre-funded top-up back to the borrower, repayAmount, topUp and commitmentFee into the escrow, repayAmount and unlent available back to lender A, and to lender B the fee, its free HYPE on cancelRefiLine and, once its line is cancelled, the reserved HYPE of a reservation released without a roll; an executed roll pays reserved HYPE to lender A and makes lender B the lender, cancelled line or not. The count moves from the borrower into a RetainCell and back, or to lender A by claimDefault, and only the escrow can move it (onlyEscrow). Rewards go from the collateral token to the borrower while the loan is repaid or active before maturity, else to the lender. The retainDeposit and bondRetain go into the escrow and back. Inside the escrow are the balances it holds, Offer.available, RefiLine.free and reserved, Reservation.preFundedTopUp and retainDeposit, RefiLine.bondRetain and claimableHype, then the payout path that credits claimableHype when a push fails, and four immutables. RetainLens reads the escrow and, for pendingReward, the collateral token, along dashed arrows. There is no admin.">
  </picture>
</p>
<sub>FIG. 2. From the access checks and token transfers in <code>RetainEscrow.sol</code> and <code>RetainCell.sol</code>, and the reads in <code>RetainLens.sol</code>: thick arrows move tokens, thin arrows are calls, dashed arrows read. Lender A is the loan's lender until a roll; after one, lender B is.</sub>

- **borrower**: `borrow`, `repay`, `refinance`, `reserveRoll`, `setAutoExecute`, `disableAutoExecute`, `executeReservedRoll`.
- **lender A**: `createOffer`, `cancelOffer`, and `claimDefault` from maturity while it is the loan's lender. After a roll, lender B is the loan's lender and the claim is lender B's.
- **lender B**: `createRefiLine`, `cancelRefiLine`, `reclaimRefiLineBond`.
- **submitter**: `executeReservedRoll` for the one loan that named it, from that loan's pre-funded top-up.
- **tokenSetter**: `setRetainToken`, once, while `retainToken` is zero.
- **anyone**: `harvestRewards`, `releaseExpiredReserve` once a reservation can end, and `withdrawClaimableHype` for what was credited to it.
- **nobody else**: RetainEscrow has no owner, no pause, no upgrade and no rescue function. RetainCell takes calls from RetainEscrow only.

## Rounding and payouts

Every amount is an integer. Where a division leaves a remainder, what a borrower receives is rounded down and what a borrower owes is rounded up.

| Amount | Rounded | Line |
|---|---|---|
| principal, `count × hypePerToken` | down | [RetainEscrow.sol L164](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L164) |
| refinance principal | down | [RetainEscrow.sol L209](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L209) |
| reserved HYPE, `count × refiPrincipalPerToken` | down | [RetainEscrow.sol L327](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L327) |
| commitment fee | up | [RetainEscrow.sol L330](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L330) |
| $RETAIN deposit | up | [RetainEscrow.sol L332](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L332) |
| interest in `K` | up | [RetainEscrow.sol L534](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L534) |

HYPE goes out with 30,000 gas. A recipient that cannot take it with that much is credited instead, and takes everything credited later with `withdrawClaimableHype`:

`contracts/src/RetainEscrow.sol`: [L493-L500](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L493-L500)
```solidity
function _payoutHype(address recipient, uint256 amount) private {
    if (amount == 0) return;
    (bool paid,) = recipient.call{value: amount, gas: PUSH_GAS}("");
    if (!paid) {
        claimableHype[recipient] += amount;
        emit HypeCredited(recipient, amount);
    }
}
```
`contracts/src/RetainEscrow.sol`: [L436-L443](https://github.com/retain-count/retain/blob/main/contracts/src/RetainEscrow.sol#L436-L443)
```solidity
function withdrawClaimableHype() external nonReentrant {
    uint256 amount = claimableHype[msg.sender];
    if (amount == 0) revert WrongValue();
    claimableHype[msg.sender] = 0;
    (bool paid,) = msg.sender.call{value: amount}("");
    if (!paid) revert HypeTransferFailed();
    emit HypeWithdrawn(msg.sender, amount);
}
```

Two sends do not use this path: the principal of a `borrow` and `withdrawClaimableHype` go with all remaining gas, and the call reverts if the HYPE does not arrive.

## Read the state

RetainLens answers at the current block, with RetainEscrow's own rounding, and writes nothing. It reads RetainEscrow and, for `pendingReward`, the collateral token.

| Function | Returns |
|---|---|
| `protocolState()` | escrow, cellImpl, retainToken, tokenSetter, retainPerHype, lenderLineBond, offer, loan and line counts, limits, timestamp |
| `getOffers(fromId, limit)` | `(id, Offer)[]` |
| `getRefiLines(fromId, limit)` | `(id, RefiLine)[]` |
| `getLoans(fromId, limit)` | `(id, Loan, Reservation, rc, matured)[]`; `rc` is 1 on a term, 2 while a reserve line is locked to the loan, 0 once it has ended |
| `getPositions(account, fromId, scan)` | one account's offers, lines, loans and `claimableHype` |
| `quoteBorrow(offerId, count)` | valid, principal, repayAmount, maturityIfNow |
| `quoteRefinance(loanId, offerId)` | valid, newPrincipal, topUp, newRepayAmount, newMaturityIfNow |
| `quoteRoll(loanId, refiLineId)` | expiryOk, reservable, executable, reservedHype, commitmentFee, retainDeposit, refiUsed, topUp, newRepayAmount, newMaturityIfNow |
| `pendingReward(loanId)` | ok, amount |

Ids start at 1. `fromId` 0 returns up to `limit − 1` rows from id 1 ([L228](https://github.com/retain-count/retain/blob/main/contracts/src/RetainLens.sol#L228)).

- ABIs: [`contracts/abi/`](contracts/abi), one JSON file per contract and interface.
- Addresses and the deployment block: [`contracts/deployments/99901.json`](contracts/deployments/99901.json).
- The site's live JSON endpoints (no API key): [`https://data.retaincount.xyz/live.json`](https://data.retaincount.xyz/live.json) holds open and filled offers, reserve lines, active and settled loans with their `rc` and event ledger, and `claimableHype` (refreshed every 15 seconds); [`https://data.retaincount.xyz/site_data.json`](https://data.retaincount.xyz/site_data.json) holds the token universe, pool prices, V4Quoter round-trip quotes and price paths.
- Wallet-free protocol summary and permanent loan receipts: [`https://retaincount.xyz/llms.txt`](https://retaincount.xyz/llms.txt) and `https://retaincount.xyz/#loan/<loanId>` (such as [`https://retaincount.xyz/#loan/1`](https://retaincount.xyz/#loan/1)).
- A command line with no dependencies, [`contracts/script/retain_cli.py`](contracts/script/retain_cli.py): `status`, `offers`, `loans` and `verify <loanId>` read at one block, `quote-lender` works out a lender's terms from a token's recorded hours, and `build-tx` prints unsigned transactions as `cast send` lines. It takes no key and sends nothing.
- For agents: [`skills/retain/SKILL.md`](skills/retain/SKILL.md), installed with `npx skills add retain-count/retain`.
- For MCP clients (Claude, Codex, Cursor): [`mcp/`](mcp), run with `npx -y retain-mcp` (read-only and unsigned transactions; zero runtime dependencies). Its tools and their inputs, before you install: [![retain-mcp tools on Glama](https://img.shields.io/badge/Glama-retain--mcp%20tools-4A6058?style=flat&labelColor=09231B)](https://glama.ai/mcp/servers/retain-count/retain)

## Build and test

```sh
cd contracts
./script/install-deps.sh    # OpenZeppelin Contracts v5.4.0 and forge-std v1.12.0, pinned by commit
forge build
forge test
```

Output of that run on 2026-12-06:

```text
Ran 1 test for test/Elysium.t.sol:ElysiumTest
Suite result: ok. 0 passed; 0 failed; 1 skipped; finished in 1.03ms (0.00ns CPU time)
Ran 10 tests for test/RetainEscrow.t.sol:RetainEscrowTest
Suite result: ok. 10 passed; 0 failed; 0 skipped; finished in 8.74ms (7.16ms CPU time)
Ran 5 tests for test/RetainPayouts.t.sol:RetainPayoutsTest
Suite result: ok. 5 passed; 0 failed; 0 skipped; finished in 8.34ms (6.77ms CPU time)
Ran 10 tests for test/RetainTransitions.t.sol:RetainTransitionsTest
Suite result: ok. 10 passed; 0 failed; 0 skipped; finished in 15.93ms (14.04ms CPU time)
Ran 8 tests for test/RetainLens.t.sol:RetainLensTest
Suite result: ok. 8 passed; 0 failed; 0 skipped; finished in 336.57ms (18.98ms CPU time)
Ran 6 tests for test/RetainArithmetic.t.sol:RetainArithmeticTest
Suite result: ok. 6 passed; 0 failed; 0 skipped; finished in 335.82ms (1.56s CPU time)
Ran 3 tests for test/RetainSurface.t.sol:RetainSurfaceTest
Suite result: ok. 3 passed; 0 failed; 0 skipped; finished in 427.79ms (495.95ms CPU time)
Ran 2 tests for test/RetainInvariant.t.sol:RetainInvariantTest
Suite result: ok. 2 passed; 0 failed; 0 skipped; finished in 1.91s (1.90s CPU time)
Ran 8 test suites in 1.91s (3.04s CPU time): 44 tests passed, 0 failed, 1 skipped (45 total tests)
```

Symbolic invariant checks ([`contracts/test/RetainHalmos.t.sol`](contracts/test/RetainHalmos.t.sol)) run in CI alongside the Foundry suite ([`.github/workflows/verify.yml`](.github/workflows/verify.yml)):

```sh
cd contracts
HALMOS_ALLOW_DOWNLOAD=1 halmos --contract RetainHalmosTest --solver bitwuzla-0.8.1 --solver-threads 2 --solver-timeout-branching 100ms --solver-timeout-assertion 60s --statistics --no-status
```

The Elysium suite runs the same contracts against Elysium state at block 15,181,546:

```sh
ELYSIUM_FORK_URL=https://rpc.elysium.kinetiq.xyz forge test --match-contract Elysium   # from contracts/
```

Output on 2026-12-06:

```text
Ran 3 tests for test/Elysium.t.sol:ElysiumTest
[PASS] testElysiumDefaultRewardGoesToLender() (gas: 870339)
[PASS] testElysiumDelayedConnectionAndRefinancing() (gas: 6646011)
[PASS] testElysiumOfferRollHarvestAndDefault() (gas: 1953213)
Suite result: ok. 3 passed; 0 failed; 0 skipped; finished in 594.05ms (9.67ms CPU time)
Ran 1 test suite in 598.43ms (594.05ms CPU time): 3 tests passed, 0 failed, 0 skipped (3 total tests)
```

## Verify the bytes

| Contract | Creation transaction | Constructor arguments |
|---|---|---|
| RetainEscrow | [`0x6d62162712a26a80bbc5057f255d4eba05fffbcf97ed399ca2ab37de7cbfa2da`](https://elyscan.live/tx/0x6d62162712a26a80bbc5057f255d4eba05fffbcf97ed399ca2ab37de7cbfa2da) | `0x000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000021e19e0c9bab2400000000000000000000000000000000000000000000000000a968163f0a57b400000` |
| RetainLens | [`0xe5c84bb4dd3b4b8007f30bbafff16b634f2762b625d7ec86eaeb82c06b7dc343`](https://elyscan.live/tx/0xe5c84bb4dd3b4b8007f30bbafff16b634f2762b625d7ec86eaeb82c06b7dc343) | `0x0000000000000000000000001c3ad48dedf52fd1ea547535ebaada89eebec81d` |

RetainEscrow's constructor takes the $RETAIN token, zero at deployment, then `retainPerHype` and `lenderLineBond`. RetainLens takes the RetainEscrow address. RetainCell is created by RetainEscrow's constructor, so it has no transaction of its own.

`verify_bytes.py` rebuilds each creation input from the compiled initcode and the arguments, then compares every runtime byte after filling the immutables from the constructor values, the deployer and the RetainCell address. It checks the RetainCell runtime along with RetainEscrow's.

```sh
# from the repository root
python3 contracts/script/verify_bytes.py RetainEscrow 0x1c3ad48dedf52fd1ea547535ebaada89eebec81d 0x6d62162712a26a80bbc5057f255d4eba05fffbcf97ed399ca2ab37de7cbfa2da 0x000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000021e19e0c9bab2400000000000000000000000000000000000000000000000000a968163f0a57b400000 --rpc-url $RPC
python3 contracts/script/verify_bytes.py RetainLens 0xd3b8b21e3d1b843309eadf905c6cc178a5edc712 0xe5c84bb4dd3b4b8007f30bbafff16b634f2762b625d7ec86eaeb82c06b7dc343 0x0000000000000000000000001c3ad48dedf52fd1ea547535ebaada89eebec81d --rpc-url $RPC
```

```text
RetainEscrow: 13627 creation bytes, 11940 runtime bytes
Immutables: cellImpl, lenderLineBond, retainPerHype, tokenSetter
RetainCell: 1030 runtime bytes (escrow) at 0xda2034cb9ddcf713da41a36a86a588987b9b5f55
retainToken: 0x0000000000000000000000000000000000000000
PASS at block 19161755
RetainLens: 9675 creation bytes, 9350 runtime bytes
Immutables: escrow
retainToken: 0x0000000000000000000000000000000000000000
PASS at block 19161843
```

The same sources are matched on Sourcify (all three contracts `exact_match`) and verified on Elyscan (`RetainEscrow` and `RetainLens`):

```sh
curl -s https://sourcify.dev/server/v2/contract/99901/0x1c3ad48dedf52fd1ea547535ebaada89eebec81d | jq .match
# verify any loan's 45-byte EIP-1167 cell bytecode and collateral balance directly against RPC
python3 contracts/script/verify_cell.py 1 --rpc-url $RPC
# the same check with every read pinned to one block
python3 contracts/script/retain_cli.py verify 1 --rpc-url $RPC
```

## What it relies on

| What | How |
|---|---|
| Elysium block time | Maturity and `reserveExpiry` are compared with `block.timestamp`, and every maturity is set as `block.timestamp` plus the term. |
| The collateral token | Only what arrives is sealed: the cell's balance must rise by exactly `count`. If a reward claim lowers that balance, the claim reverts. |
| Reward-paying tokens | RetainEscrow gives the cell 200,000 gas, and the cell calls `claimRewards(to)`, selector `0xef5cfb8c`, with what is left of it. A token without it pays nothing and the loan goes on. |
| Wallets that receive HYPE | 30,000 gas to take a payout; otherwise it is credited and withdrawn with `withdrawClaimableHype`. |
| The tokenSetter | One call, `setRetainToken`, while `retainToken` is zero. |
| The site's prices | Display only: Montra pools, V4Quoter quotes and GeckoTerminal candles. The contracts read no price. |

## License

MIT. See [LICENSE](LICENSE).
