// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {RetainEscrow} from "./RetainEscrow.sol";

/// @notice Paginated escrow state and quotes at the current block timestamp.
contract RetainLens {
    uint256 private constant REWARD_READ_GAS = 200_000;

    struct ProtocolState {
        address escrow;
        address cellImpl;
        address retainToken;
        address tokenSetter;
        uint256 retainPerHype;
        uint256 lenderLineBond;
        uint256 offerCount;
        uint256 loanCount;
        uint256 refiLineCount;
        uint256 minOfferHype;
        uint256 minBorrowHype;
        uint256 maxRateBps;
        uint256 maxCommitmentFeeBps;
        uint256 timestamp;
    }

    struct OfferRow {
        uint256 id;
        RetainEscrow.Offer offer;
    }

    struct RefiLineRow {
        uint256 id;
        RetainEscrow.RefiLine line;
    }

    struct LoanRow {
        uint256 id;
        RetainEscrow.Loan loan;
        RetainEscrow.Reservation reservation;
        uint8 rc;
        bool matured;
    }

    struct RollQuote {
        bool expiryOk;
        bool reservable;
        bool executable;
        uint256 reservedHype;
        uint256 commitmentFee;
        uint256 retainDeposit;
        uint256 refiUsed;
        uint256 topUp;
        uint256 newRepayAmount;
        uint256 newMaturityIfNow;
    }

    RetainEscrow public immutable escrow;

    constructor(address escrow_) {
        escrow = RetainEscrow(escrow_);
    }

    function protocolState() external view returns (ProtocolState memory state) {
        state.escrow = address(escrow);
        state.cellImpl = escrow.cellImpl();
        state.retainToken = address(escrow.retainToken());
        state.tokenSetter = escrow.tokenSetter();
        state.retainPerHype = escrow.retainPerHype();
        state.lenderLineBond = escrow.lenderLineBond();
        state.offerCount = escrow.offerCount();
        state.loanCount = escrow.loanCount();
        state.refiLineCount = escrow.refiLineCount();
        state.minOfferHype = escrow.MIN_OFFER_HYPE();
        state.minBorrowHype = escrow.MIN_BORROW_HYPE();
        state.maxRateBps = escrow.MAX_RATE_BPS();
        state.maxCommitmentFeeBps = escrow.MAX_COMMITMENT_FEE_BPS();
        state.timestamp = block.timestamp;
    }

    function getOffers(uint256 fromId, uint256 limit) public view returns (OfferRow[] memory rows) {
        (uint256 first, uint256 length) = _page(fromId, limit, escrow.offerCount());
        rows = new OfferRow[](length);
        for (uint256 i; i < length; ++i) {
            uint256 id = first + i;
            rows[i] = OfferRow(id, _offer(id));
        }
    }

    function getRefiLines(uint256 fromId, uint256 limit) public view returns (RefiLineRow[] memory rows) {
        (uint256 first, uint256 length) = _page(fromId, limit, escrow.refiLineCount());
        rows = new RefiLineRow[](length);
        for (uint256 i; i < length; ++i) {
            uint256 id = first + i;
            rows[i] = RefiLineRow(id, _line(id));
        }
    }

    function getLoans(uint256 fromId, uint256 limit) public view returns (LoanRow[] memory rows) {
        (uint256 first, uint256 length) = _page(fromId, limit, escrow.loanCount());
        rows = new LoanRow[](length);
        for (uint256 i; i < length; ++i) {
            uint256 id = first + i;
            RetainEscrow.Loan memory loan = _loan(id);
            RetainEscrow.Reservation memory reservation = _reservation(id);
            uint8 rc = loan.status == RetainEscrow.Status.ACTIVE ? (reservation.lineId == 0 ? 1 : 2) : 0;
            rows[i] = LoanRow(id, loan, reservation, rc, block.timestamp >= loan.maturity);
        }
    }

    function getPositions(address account, uint256 fromId, uint256 scan)
        external
        view
        returns (
            OfferRow[] memory offers,
            RefiLineRow[] memory refiLines,
            LoanRow[] memory loans,
            uint256 claimableHype
        )
    {
        offers = getOffers(fromId, scan);
        refiLines = getRefiLines(fromId, scan);
        loans = getLoans(fromId, scan);
        uint256 offerMatches;
        uint256 lineMatches;
        uint256 loanMatches;
        for (uint256 i; i < offers.length; ++i) {
            if (offers[i].offer.lender == account && offers[i].offer.available != 0) {
                offers[offerMatches++] = offers[i];
            }
        }
        for (uint256 i; i < refiLines.length; ++i) {
            if (refiLines[i].line.lender == account) refiLines[lineMatches++] = refiLines[i];
        }
        for (uint256 i; i < loans.length; ++i) {
            RetainEscrow.Loan memory loan = loans[i].loan;
            if (loan.borrower == account || loan.lender == account) loans[loanMatches++] = loans[i];
        }
        // The matches were compacted in order into the already allocated arrays.
        assembly ("memory-safe") {
            mstore(offers, offerMatches)
            mstore(refiLines, lineMatches)
            mstore(loans, loanMatches)
        }
        claimableHype = escrow.claimableHype(account);
    }

    function quoteBorrow(uint256 offerId, uint256 count)
        external
        view
        returns (bool valid, uint256 principal, uint256 repayAmount, uint256 maturityIfNow)
    {
        RetainEscrow.Offer memory offer = _offer(offerId);
        if (offer.lender == address(0)) return (false, 0, 0, 0);
        (bool fits, uint256 raw) = _scaled(count, offer.hypePerToken);
        principal = raw;
        (bool repayFits, uint256 due) = _repayAmount(principal, offer.rateBps);
        repayAmount = due;
        maturityIfNow = block.timestamp + uint256(offer.termDays) * 1 days;
        valid = fits && repayFits && maturityIfNow <= type(uint64).max && _withinOffer(offer, principal);
    }

    function quoteRefinance(uint256 loanId, uint256 offerId)
        external
        view
        returns (bool valid, uint256 newPrincipal, uint256 topUp, uint256 newRepayAmount, uint256 newMaturityIfNow)
    {
        RetainEscrow.Loan memory loan = _loan(loanId);
        RetainEscrow.Offer memory offer = _offer(offerId);
        if (loan.status == RetainEscrow.Status.NONE || offer.lender == address(0)) return (false, 0, 0, 0, 0);
        (bool fits, uint256 raw) = _scaled(loan.count, offer.hypePerToken);
        newPrincipal = Math.min(raw, loan.repayAmount);
        topUp = loan.repayAmount - newPrincipal;
        (bool repayFits, uint256 due) = _repayAmount(newPrincipal, offer.rateBps);
        newRepayAmount = due;
        newMaturityIfNow = block.timestamp + uint256(offer.termDays) * 1 days;
        valid = fits && repayFits && newMaturityIfNow <= type(uint64).max && _live(loan)
            && offer.collateral == loan.collateral && _withinOffer(offer, newPrincipal);
    }

    function quoteRoll(uint256 loanId, uint256 refiLineId) external view returns (RollQuote memory quote) {
        RetainEscrow.Loan memory loan = _loan(loanId);
        RetainEscrow.RefiLine memory line = _line(refiLineId);
        if (loan.status == RetainEscrow.Status.NONE || line.lender == address(0)) return quote;
        RetainEscrow.Reservation memory reservation = _reservation(loanId);
        bool sameLine = reservation.lineId == refiLineId;
        bool inWindow = _live(loan) && block.timestamp <= line.reserveExpiry;
        quote.expiryOk = line.reserveExpiry <= loan.maturity;
        bool fits = true;
        if (sameLine) {
            quote.reservedHype = reservation.hype;
            quote.retainDeposit = reservation.retainDeposit;
        } else {
            uint256 raw;
            (fits, raw) = _scaled(loan.count, line.refiPrincipalPerToken);
            quote.reservedHype = Math.min(raw, loan.repayAmount);
            (bool depositFits, uint256 deposit) = _deposit(quote.reservedHype);
            fits = fits && depositFits;
            quote.retainDeposit = deposit;
        }
        quote.commitmentFee = Math.mulDiv(quote.reservedHype, line.commitmentFeeBps, 10_000, Math.Rounding.Ceil);
        quote.refiUsed = Math.min(quote.reservedHype, loan.repayAmount);
        quote.topUp = loan.repayAmount - quote.refiUsed;
        (bool repayFits, uint256 due) = _repayAmount(quote.refiUsed, line.refiInterestBps);
        quote.newRepayAmount = due;
        quote.newMaturityIfNow = block.timestamp + line.refiDuration;
        quote.reservable = fits && address(escrow.retainToken()) != address(0) && inWindow && quote.expiryOk
            && reservation.lineId == 0 && line.active && loan.collateral == line.collateral && quote.reservedHype != 0
            && quote.reservedHype <= line.free;
        quote.executable = sameLine && inWindow && repayFits && quote.newMaturityIfNow <= type(uint64).max;
    }

    function pendingReward(uint256 loanId) external view returns (bool ok, uint256 amount) {
        RetainEscrow.Loan memory loan = _loan(loanId);
        if (loan.cell == address(0)) return (false, 0);
        bytes memory input = abi.encodeWithSelector(bytes4(0x008cc262), loan.cell);
        address collateral = loan.collateral;
        assembly ("memory-safe") {
            ok := staticcall(REWARD_READ_GAS, collateral, add(input, 32), mload(input), 0, 32)
            ok := and(ok, iszero(lt(returndatasize(), 32)))
            amount := mul(ok, mload(0))
        }
    }

    function _page(uint256 fromId, uint256 limit, uint256 count) private pure returns (uint256 first, uint256 length) {
        if (limit == 0 || fromId > count) return (0, 0);
        if (fromId == 0) return (1, Math.min(limit - 1, count));
        return (fromId, Math.min(limit, count - fromId + 1));
    }

    function _live(RetainEscrow.Loan memory loan) private view returns (bool) {
        return loan.status == RetainEscrow.Status.ACTIVE && block.timestamp < loan.maturity;
    }

    function _withinOffer(RetainEscrow.Offer memory offer, uint256 principal) private pure returns (bool) {
        return principal != 0 && principal >= offer.minBorrowHype && principal <= offer.available;
    }

    function _scaled(uint256 count, uint256 price) private pure returns (bool, uint256) {
        (uint256 upper,) = Math.mul512(count, price);
        if (upper >= 1 ether) return (false, 0);
        return (true, Math.mulDiv(count, price, 1 ether));
    }

    function _repayAmount(uint256 principal, uint256 rate) private pure returns (bool, uint256) {
        return Math.tryAdd(principal, Math.mulDiv(principal, rate, 10_000, Math.Rounding.Ceil));
    }

    function _deposit(uint256 hype) private view returns (bool, uint256) {
        uint256 rate = escrow.retainPerHype();
        (bool fits, uint256 floor) = _scaled(hype, rate);
        if (!fits) return (false, 0);
        return Math.tryAdd(floor, mulmod(hype, rate, 1 ether) == 0 ? 0 : 1);
    }

    function _offer(uint256 id) private view returns (RetainEscrow.Offer memory offer) {
        (
            offer.lender,
            offer.termDays,
            offer.rateBps,
            offer.collateral,
            offer.hypePerToken,
            offer.minBorrowHype,
            offer.available
        ) = escrow.offers(id);
    }

    function _loan(uint256 id) private view returns (RetainEscrow.Loan memory loan) {
        (
            loan.borrower,
            loan.status,
            loan.maturity,
            loan.lender,
            loan.collateral,
            loan.cell,
            loan.count,
            loan.repayAmount
        ) = escrow.loans(id);
    }

    function _line(uint256 id) private view returns (RetainEscrow.RefiLine memory line) {
        (
            line.lender,
            line.active,
            line.reserveExpiry,
            line.collateral,
            line.refiInterestBps,
            line.refiDuration,
            line.commitmentFeeBps,
            line.refiPrincipalPerToken,
            line.free,
            line.reserved,
            line.bondRetain
        ) = escrow.refiLines(id);
    }

    function _reservation(uint256 id) private view returns (RetainEscrow.Reservation memory reservation) {
        (
            reservation.lineId,
            reservation.hype,
            reservation.retainDeposit,
            reservation.preFundedTopUp,
            reservation.autoExecute,
            reservation.submitter,
            reservation.maxTopUpHype
        ) = escrow.reservations(id);
    }
}
