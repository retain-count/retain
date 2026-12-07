// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {RetainEscrow} from "../src/RetainEscrow.sol";
import {RetainLens} from "../src/RetainLens.sol";
import {IRetainEscrow} from "../src/interfaces/IRetainEscrow.sol";
import {EscrowFixture} from "./helpers/EscrowFixture.sol";
import {HypeReceiver, TestToken} from "./RetainEscrow.t.sol";

contract EarnedToken is TestToken {
    function earned(address who) external view returns (uint256) {
        return balanceOf(who) / 123;
    }
}

contract RetainLensTest is EscrowFixture {
    RetainLens private lens;

    function setUp() public override {
        super.setUp();
        lens = new RetainLens(address(escrow));
    }

    function testProtocolStateAndPaginatedFields() external {
        (uint256 id,) = _loan();
        (uint256 liveId,) = _loan();
        uint256 lineId = _line(uint64(block.timestamp + 1 days), 2 * P, 1 ether, 0);
        _reserve(id, lineId, 0);
        _enable(id, TOP_UP, submitter);
        uint256 closedId;
        (closedId,) = _loan();
        vm.prank(borrower);
        escrow.repay{value: K}(closedId);

        RetainLens.ProtocolState memory state = lens.protocolState();
        assertEq(state.escrow, address(escrow));
        assertEq(state.cellImpl, escrow.cellImpl());
        assertEq(state.retainToken, address(deposit));
        assertEq(state.tokenSetter, address(this));
        assertEq(state.retainPerHype, RATIO);
        assertEq(state.lenderLineBond, BOND);
        assertEq(state.offerCount, 3);
        assertEq(state.loanCount, 3);
        assertEq(state.refiLineCount, 1);
        assertEq(state.minOfferHype, escrow.MIN_OFFER_HYPE());
        assertEq(state.minBorrowHype, escrow.MIN_BORROW_HYPE());
        assertEq(state.maxRateBps, escrow.MAX_RATE_BPS());
        assertEq(state.maxCommitmentFeeBps, escrow.MAX_COMMITMENT_FEE_BPS());
        assertEq(state.timestamp, block.timestamp);

        RetainLens.OfferRow[] memory offers = lens.getOffers(0, type(uint256).max);
        for (uint256 i; i < offers.length; ++i) {
            assertEq(offers[i].id, i + 1);
            _assertGetter(abi.encode(offers[i].offer), abi.encodeCall(escrow.offers, (i + 1)));
        }
        assertEq(offers.length, 3);
        RetainLens.RefiLineRow[] memory lines = lens.getRefiLines(lineId, type(uint256).max);
        assertEq(lines.length, 1);
        assertEq(lines[0].id, lineId);
        assertEq(abi.encode(lines[0].line), abi.encode(_lineState(lineId)));
        RetainLens.LoanRow[] memory loans = lens.getLoans(1, type(uint256).max);
        assertEq(loans.length, 3);
        for (uint256 i; i < loans.length; ++i) {
            assertEq(loans[i].id, i + 1);
            assertEq(abi.encode(loans[i].loan), abi.encode(_loanState(i + 1)));
            assertEq(abi.encode(loans[i].reservation), abi.encode(_reservation(i + 1)));
            assertFalse(loans[i].matured);
        }
        assertEq(loans[id - 1].rc, 2);
        assertEq(loans[liveId - 1].rc, 1);
        assertEq(loans[closedId - 1].rc, 0);
        vm.warp(loans[liveId - 1].loan.maturity);
        assertTrue(lens.getLoans(liveId, 1)[0].matured);
        assertEq(lens.getLoans(liveId, 1)[0].rc, 1);
    }

    function testPageBoundsUseOnlyIssuedIds() external {
        _loan();
        _loan();
        _line(uint64(block.timestamp + 1 days), P, 1 ether, 0);
        _line(uint64(block.timestamp + 1 days), P, 1 ether, 0);
        assertEq(lens.getOffers(0, 0).length, 0);
        assertEq(lens.getOffers(0, 1).length, 0);
        assertEq(lens.getOffers(0, 2)[0].id, 1);
        assertEq(lens.getOffers(1, 0).length, 0);
        assertEq(lens.getOffers(1, type(uint256).max).length, 2);
        assertEq(lens.getOffers(2, 1)[0].id, 2);
        assertEq(lens.getOffers(3, 1).length, 0);
        assertEq(lens.getRefiLines(0, 2)[0].id, 1);
        assertEq(lens.getRefiLines(1, 0).length, 0);
        assertEq(lens.getRefiLines(1, type(uint256).max).length, 2);
        assertEq(lens.getRefiLines(2, 1)[0].id, 2);
        assertEq(lens.getRefiLines(3, 1).length, 0);
        assertEq(lens.getLoans(0, 2)[0].id, 1);
        assertEq(lens.getLoans(1, 0).length, 0);
        assertEq(lens.getLoans(1, type(uint256).max).length, 2);
        assertEq(lens.getLoans(2, 1)[0].id, 2);
        assertEq(lens.getLoans(3, 1).length, 0);
    }

    function testPositionsFindOwnershipWithinScanAndAlwaysReadCredit() external {
        HypeReceiver refusing = new HypeReceiver();
        address account = address(refusing);
        vm.deal(account, 1 ether);
        deposit.mint(account, BOND);
        vm.prank(account);
        deposit.approve(address(escrow), BOND);
        uint256 emptied = _offer(account, P, 1 ether);
        vm.prank(account);
        escrow.cancelOffer(emptied);
        _offer(lender, P, 1 ether);
        uint256 offer = _offer(account, 2 * P, 1 ether);
        (uint256 loanId,) = _borrow(offer, P);
        vm.prank(account);
        uint256 line =
            escrow.createRefiLine{value: P}(address(asset), 1 ether, 0, 3 days, uint64(block.timestamp + 1 days), 0, P);
        (
            RetainLens.OfferRow[] memory offers,
            RetainLens.RefiLineRow[] memory lines,
            RetainLens.LoanRow[] memory loans,
            uint256 credit
        ) = lens.getPositions(account, 1, 100);
        assertEq(credit, P);
        assertEq(credit, escrow.claimableHype(account));
        assertEq(offers.length, 1);
        assertEq(offers[0].id, offer);
        assertEq(lines.length, 1);
        assertEq(lines[0].id, line);
        assertEq(loans.length, 1);
        assertEq(loans[0].id, loanId);
        (offers, lines, loans, credit) = lens.getPositions(borrower, 1, 1);
        assertEq(offers.length + lines.length, 0);
        assertEq(credit, 0);
        assertEq(loans.length, 1);
        assertEq(loans[0].id, loanId);
        (offers, lines, loans, credit) = lens.getPositions(account, 2, 1);
        assertEq(offers.length + lines.length + loans.length, 0);
        assertEq(credit, P);
    }

    function testBorrowQuoteMatchesSealedAndFlagsInvalidAmounts() external {
        uint256 offer = _offer(lender, 2 * P, 1 ether + 1);
        (bool valid, uint256 principal, uint256 due, uint256 maturity) = lens.quoteBorrow(offer, P + 1);
        assertTrue(valid);
        address predictedCell = vm.computeCreateAddress(address(escrow), vm.getNonce(address(escrow)));
        vm.expectEmit(true, true, true, true, address(escrow));
        emit IRetainEscrow.Sealed(
            1, predictedCell, borrower, offer, lender, address(asset), P + 1, principal, due, uint64(maturity)
        );
        vm.prank(borrower);
        escrow.borrow(offer, P + 1, principal);
        (valid,,,) = lens.quoteBorrow(offer, P - 1);
        assertFalse(valid);
        vm.expectRevert(RetainEscrow.PrincipalBelowMinimum.selector);
        _borrow(offer, P - 1);
        (valid,,,) = lens.quoteBorrow(offer, P);
        assertFalse(valid);
        vm.expectRevert(RetainEscrow.InsufficientLiquidity.selector);
        _borrow(offer, P);
        (valid,,,) = lens.quoteBorrow(999, type(uint256).max);
        assertFalse(valid);
    }

    function testBorrowQuoteLeavesCollateralTransferChecksToExecution() external {
        uint256 offer = _offer(lender, P, 1 ether);
        asset.setFee(true);
        (bool valid, uint256 principal,,) = lens.quoteBorrow(offer, P);
        assertTrue(valid);
        vm.expectRevert(RetainEscrow.CollateralMismatch.selector);
        vm.prank(borrower);
        escrow.borrow(offer, P, principal);
    }

    function testRefinanceQuoteMatchesEventAndRejectsMismatchedOrMatured() external {
        (uint256 id,) = _loan();
        uint256 offer = _offer(successor, address(asset), 2 * P, 2 ether, 14, 333, P);
        uint256 mismatch = _offer(successor, address(deposit), P, 1 ether, 3, 400, P);
        (bool valid,,,,) = lens.quoteRefinance(id, mismatch);
        assertFalse(valid);
        vm.expectRevert(RetainEscrow.CollateralMismatch.selector);
        vm.prank(borrower);
        escrow.refinance(id, mismatch);
        (valid,,,,) = lens.quoteRefinance(0, offer);
        assertFalse(valid);
        uint256 principal;
        uint256 due;
        uint256 topUp;
        uint256 maturity;
        (valid, principal, topUp, due, maturity) = lens.quoteRefinance(id, offer);
        assertTrue(valid);
        assertEq(principal, K);
        assertEq(topUp, 0);
        vm.expectEmit(true, true, true, true, address(escrow));
        emit IRetainEscrow.Refinanced(id, offer, successor, principal, due, topUp, uint64(maturity));
        vm.prank(borrower);
        escrow.refinance{value: topUp}(id, offer);
        uint256 other = _offer(lender, P, 1 ether);
        vm.warp(maturity);
        (valid,,,,) = lens.quoteRefinance(id, other);
        assertFalse(valid);
        vm.expectRevert(RetainEscrow.LoanMatured.selector);
        vm.prank(borrower);
        escrow.refinance(id, other);
    }

    function testRollQuoteUsesReservedLineAndMatchesActualEvents() external {
        (uint256 id,) = _loan();
        uint64 maturity = _loanState(id).maturity;
        uint256 bad = _line(maturity + 1, P, 1 ether, 103);
        RetainLens.RollQuote memory quote = lens.quoteRoll(id, bad);
        assertFalse(quote.expiryOk);
        assertFalse(quote.reservable);
        vm.expectRevert(RetainEscrow.InvalidReserveExpiry.selector);
        _reserve(id, bad, quote.commitmentFee);
        uint64 expiry = uint64(block.timestamp + 1 days);
        uint256 correct = _line(expiry, P, 1 ether, 103);
        uint256 other = _line(expiry, P, 0.8 ether, 103);
        quote = lens.quoteRoll(id, correct);
        assertTrue(quote.expiryOk);
        assertTrue(quote.reservable);
        assertFalse(quote.executable);
        vm.expectEmit(true, true, false, true, address(escrow));
        emit IRetainEscrow.RollReserved(id, correct, quote.reservedHype, quote.commitmentFee, quote.retainDeposit);
        _reserve(id, correct, quote.commitmentFee);
        RetainLens.RollQuote memory wrong = lens.quoteRoll(id, other);
        assertFalse(wrong.executable);
        assertFalse(wrong.reservable);
        vm.expectRevert(RetainEscrow.AlreadyReserved.selector);
        _reserve(id, other, wrong.commitmentFee);
        uint256 snap = vm.snapshotState();
        vm.warp(expiry);
        quote = lens.quoteRoll(id, correct);
        assertTrue(quote.executable);
        assertFalse(quote.reservable);
        assertEq(quote.reservedHype, _reservation(id).hype);
        vm.expectEmit(true, true, true, true, address(escrow));
        emit IRetainEscrow.RollExecuted(
            id,
            correct,
            successor,
            quote.refiUsed,
            quote.topUp,
            quote.newRepayAmount,
            uint64(quote.newMaturityIfNow),
            quote.retainDeposit
        );
        vm.prank(borrower);
        escrow.executeReservedRoll{value: quote.topUp}(id);
        assertTrue(vm.revertToState(snap));
        vm.warp(expiry + 1);
        assertFalse(lens.quoteRoll(id, correct).executable);
        vm.expectRevert(RetainEscrow.ReservationExpired.selector);
        vm.prank(borrower);
        escrow.executeReservedRoll{value: quote.topUp}(id);
    }

    function testPendingRewardMatchesEarnedAndHandlesMissingSelectorAndIds() external {
        (uint256 id,) = _loan();
        (bool ok, uint256 amount) = lens.pendingReward(id);
        assertFalse(ok);
        assertEq(amount, 0);
        (ok, amount) = lens.pendingReward(12);
        assertFalse(ok);
        assertEq(amount, 0);
        assertFalse(lens.quoteRoll(id, 12).reservable);
        assertFalse(lens.quoteRoll(id, 12).executable);
        EarnedToken token = new EarnedToken();
        asset = token;
        _fundAsset(token, borrower);
        address cell;
        (id, cell) = _loan();
        (ok, amount) = lens.pendingReward(id);
        assertTrue(ok);
        assertEq(amount, token.earned(cell));
        assertGt(amount, 0);
    }

    function _assertGetter(bytes memory encoded, bytes memory input) private view {
        (bool ok, bytes memory returned) = address(escrow).staticcall(input);
        assertTrue(ok);
        assertEq(encoded, returned);
    }
}
