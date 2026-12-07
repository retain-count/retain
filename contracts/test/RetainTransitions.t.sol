// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {RetainEscrow} from "../src/RetainEscrow.sol";
import {IRetainEscrow} from "../src/interfaces/IRetainEscrow.sol";
import {EscrowFixture} from "./helpers/EscrowFixture.sol";
import {HypeReceiver, RewardToken, TestToken} from "./RetainEscrow.t.sol";

contract RetainTransitionsTest is EscrowFixture {
    function testTokenConnectionEventsAndAuthority() external {
        vm.expectEmit(true, false, false, true);
        emit IRetainEscrow.RetainTokenSet(address(deposit));
        RetainEscrow fixedToken = new RetainEscrow(address(deposit), RATIO, BOND);
        assertEq(address(fixedToken.retainToken()), address(deposit));
        assertEq(fixedToken.tokenSetter(), address(this));
        vm.expectRevert(RetainEscrow.TokenAlreadySet.selector);
        fixedToken.setRetainToken(address(0));
        vm.expectRevert(RetainEscrow.InvalidToken.selector);
        new RetainEscrow(outsider, RATIO, BOND);
        vm.expectRevert(RetainEscrow.InvalidTerms.selector);
        new RetainEscrow(address(0), 0, BOND);
        vm.expectRevert(RetainEscrow.InvalidTerms.selector);
        new RetainEscrow(address(0), RATIO, 0);

        _deploy(address(0), RATIO);
        vm.expectRevert(RetainEscrow.UnauthorizedSetter.selector);
        vm.prank(outsider);
        escrow.setRetainToken(address(0));
        vm.expectRevert(RetainEscrow.InvalidToken.selector);
        escrow.setRetainToken(address(0));
        vm.expectRevert(RetainEscrow.InvalidToken.selector);
        escrow.setRetainToken(outsider);
        vm.expectEmit(true, false, false, true, address(escrow));
        emit IRetainEscrow.RetainTokenSet(address(deposit));
        escrow.setRetainToken(address(deposit));
        assertEq(address(escrow.retainToken()), address(deposit));
        vm.expectRevert(RetainEscrow.TokenAlreadySet.selector);
        escrow.setRetainToken(address(asset));
        vm.expectRevert(RetainEscrow.UnauthorizedSetter.selector);
        vm.prank(outsider);
        escrow.setRetainToken(address(asset));
        uint256 id = _offer(lender, P, 1 ether);
        vm.expectRevert(RetainEscrow.Unauthorized.selector);
        escrow.cancelOffer(id);
        uint256 lineId = _line(uint64(block.timestamp + 1 days), P, 1 ether, 0);
        vm.expectRevert(RetainEscrow.Unauthorized.selector);
        escrow.cancelRefiLine(lineId);
        vm.expectRevert(RetainEscrow.Unauthorized.selector);
        escrow.reclaimRefiLineBond(lineId);
    }

    function testRetainDepositDeltaRollsBackBondAndReservation() external {
        (uint256 id,) = _loan();
        uint64 expiry = uint64(block.timestamp + 1 days);
        uint256 makerToken = deposit.balanceOf(successor);
        uint256 makerHype = successor.balance;
        deposit.setFee(true);
        vm.expectRevert(RetainEscrow.RetainTransferMismatch.selector);
        _line(expiry, P, 1 ether, 100);
        assertEq(escrow.refiLineCount(), 0);
        assertEq(_lineState(1).lender, address(0));
        assertEq(address(escrow).balance, 0);
        assertEq(deposit.balanceOf(address(escrow)), 0);
        assertEq(deposit.balanceOf(successor), makerToken);
        assertEq(successor.balance, makerHype);
        deposit.setFee(false);
        uint256 lineId = _line(expiry, P, 1 ether, 100);

        uint256 borrowerToken = deposit.balanceOf(borrower);
        uint256 borrowerHype = borrower.balance;
        makerHype = successor.balance;
        deposit.setFee(true);
        vm.expectRevert(RetainEscrow.RetainTransferMismatch.selector);
        _reserve(id, lineId, P / 100);
        assertEq(_lineState(lineId).free, P);
        assertEq(_lineState(lineId).reserved, 0);
        assertEq(_reservation(id).lineId, 0);
        assertEq(address(escrow).balance, P);
        assertEq(deposit.balanceOf(address(escrow)), BOND);
        assertEq(deposit.balanceOf(borrower), borrowerToken);
        assertEq(borrower.balance, borrowerHype);
        assertEq(successor.balance, makerHype);
    }

    function testRefinanceSettlesEachPrecedingLenderAndPreservesCell() external {
        RewardToken paying = new RewardToken(RewardToken.Behavior.PAYS);
        asset = paying;
        _fundAsset(paying, borrower);
        (uint256 id, address cell) = _loan();
        vm.warp(block.timestamp + 13);
        uint256 nextOffer = _offer(successor, address(paying), P, 1 ether, 7, 300, P);
        uint256 lenderBefore = lender.balance;
        vm.expectEmit(true, true, true, true, address(escrow));
        emit IRetainEscrow.Refinanced(
            id, nextOffer, successor, P, 0.0103 ether, TOP_UP, uint64(block.timestamp + 7 days)
        );
        vm.prank(borrower);
        escrow.refinance{value: TOP_UP}(id, nextOffer);
        assertEq(lender.balance - lenderBefore, K);
        assertEq(_available(nextOffer), 0);
        assertEq(paying.reward().balanceOf(borrower), 42);
        _assertLoan(id, successor, cell, 0.0103 ether, 7 days);

        nextOffer = _offer(successor, address(paying), 2 * P, 2 ether, 14, 0, P);
        uint256 successorBefore = successor.balance;
        vm.prank(borrower);
        escrow.refinance(id, nextOffer);
        assertEq(successor.balance - successorBefore, 0.0103 ether);
        assertEq(_available(nextOffer), 2 * P - 0.0103 ether);
        assertEq(paying.reward().balanceOf(borrower), 84);
        _assertLoan(id, successor, cell, 0.0103 ether, 14 days);
    }

    function testRefinanceErrorsAndMaturityBoundary() external {
        (uint256 id, address cell) = _loan();
        uint64 maturity = _loanState(id).maturity;
        uint256 good = _offer(successor, 2 * P, 1 ether);
        uint256 wrongAsset = _offer(successor, address(deposit), P, 1 ether, 3, 400, P);
        uint256 small = _offer(successor, P, 1 ether - 1);
        uint256 zero = _offer(successor, P, 1);
        uint256 noLiquidity = _offer(successor, P, 2 ether);
        vm.startPrank(borrower);
        vm.expectRevert(RetainEscrow.LoanNotActive.selector);
        escrow.refinance(0, good);
        vm.expectRevert(RetainEscrow.CollateralMismatch.selector);
        escrow.refinance(id, 0);
        vm.expectRevert(RetainEscrow.CollateralMismatch.selector);
        escrow.refinance(id, wrongAsset);
        vm.expectRevert(RetainEscrow.PrincipalBelowMinimum.selector);
        escrow.refinance(id, small);
        vm.expectRevert(RetainEscrow.InsufficientLiquidity.selector);
        escrow.refinance(id, zero);
        vm.expectRevert(RetainEscrow.InsufficientLiquidity.selector);
        escrow.refinance(id, noLiquidity);
        vm.expectRevert(RetainEscrow.WrongValue.selector);
        escrow.refinance(id, good);
        vm.stopPrank();
        vm.expectRevert(RetainEscrow.Unauthorized.selector);
        vm.prank(outsider);
        escrow.refinance{value: 0}(id, good);
        uint256 snap = vm.snapshotState();
        vm.warp(maturity - 1);
        vm.prank(borrower);
        escrow.refinance{value: TOP_UP}(id, good);
        _assertLoan(id, successor, cell, K, 3 days);
        assertTrue(vm.revertToState(snap));
        vm.warp(maturity);
        vm.expectRevert(RetainEscrow.LoanMatured.selector);
        vm.prank(borrower);
        escrow.refinance{value: TOP_UP}(id, good);
    }

    function testRefinanceAndAutomaticRollIsolateRewardReverts() external {
        RewardToken revertingToken = new RewardToken(RewardToken.Behavior.REVERTS);
        asset = revertingToken;
        _fundAsset(revertingToken, borrower);
        (uint256 id, address cell) = _loan();
        uint256 nextOffer = _offer(successor, P, 1 ether);
        uint256 beforeBalance = lender.balance;
        vm.expectEmit(true, true, true, true, address(escrow));
        emit IRetainEscrow.RewardsHarvested(id, address(asset), borrower, false, 0);
        vm.prank(borrower);
        escrow.refinance{value: TOP_UP}(id, nextOffer);
        assertEq(lender.balance - beforeBalance, K);
        _assertLoan(id, successor, cell, K, 3 days);

        (id, cell) = _loan();
        uint256 lineId = _line(uint64(block.timestamp + 1 days), P, 1 ether, 0);
        _reserve(id, lineId, 0);
        _enable(id, TOP_UP, submitter);
        beforeBalance = lender.balance;
        vm.expectEmit(true, true, true, true, address(escrow));
        emit IRetainEscrow.RewardsHarvested(id, address(asset), borrower, false, 0);
        vm.prank(submitter);
        escrow.executeReservedRoll(id);
        assertEq(lender.balance - beforeBalance, K);
        _assertLoan(id, successor, cell, 0.0105 ether, 7 days);
    }

    function testAutoExecuteSetupDisableAndReset() external {
        (uint256 id,) = _loan();
        uint64 expiry = uint64(block.timestamp + 1 days);
        uint256 lineId = _line(expiry, P, 1 ether, 0);
        vm.expectRevert(RetainEscrow.NoReservation.selector);
        _enable(id, 0, submitter);
        _reserve(id, lineId, 0);
        vm.expectRevert(RetainEscrow.AutoExecuteNotSet.selector);
        vm.prank(borrower);
        escrow.disableAutoExecute(id);
        vm.expectRevert(RetainEscrow.Unauthorized.selector);
        vm.prank(submitter);
        escrow.setAutoExecute(id, 0, submitter);
        vm.expectRevert(RetainEscrow.InvalidTerms.selector);
        _enable(id, 0, address(0));
        vm.expectRevert(RetainEscrow.WrongValue.selector);
        vm.prank(borrower);
        escrow.setAutoExecute(id, 1, submitter);
        uint256 beforeBalance = borrower.balance;
        vm.expectEmit(true, false, false, true, address(escrow));
        emit IRetainEscrow.AutoExecuteSet(id, true, TOP_UP, submitter, TOP_UP);
        _enable(id, TOP_UP, submitter);
        vm.expectRevert(RetainEscrow.AutoExecuteAlreadySet.selector);
        _enable(id, 0, submitter);
        vm.expectRevert(RetainEscrow.Unauthorized.selector);
        vm.prank(submitter);
        escrow.disableAutoExecute(id);
        vm.expectEmit(true, false, false, true, address(escrow));
        emit IRetainEscrow.AutoExecuteSet(id, false, 0, address(0), 0);
        vm.prank(borrower);
        escrow.disableAutoExecute(id);
        RetainEscrow.Reservation memory cleared = _reservation(id);
        assertEq(cleared.lineId, lineId);
        assertEq(cleared.preFundedTopUp, 0);
        assertEq(cleared.maxTopUpHype, 0);
        assertEq(cleared.submitter, address(0));
        assertFalse(cleared.autoExecute);
        assertEq(borrower.balance, beforeBalance);
        _enable(id, 1 wei, outsider);
        assertEq(_reservation(id).submitter, outsider);
        assertEq(_reservation(id).preFundedTopUp, 1 wei);
        assertEq(_reservation(id).maxTopUpHype, 1 wei);
        vm.prank(borrower);
        escrow.disableAutoExecute(id);
        vm.warp(expiry + 1);
        vm.expectRevert(RetainEscrow.ReservationExpired.selector);
        _enable(id, 0, submitter);
        vm.warp(_loanState(id).maturity);
        vm.expectRevert(RetainEscrow.LoanMatured.selector);
        _enable(id, 0, submitter);
    }

    function testAutomaticAndManualFundingBranches() external {
        _exerciseRoll(submitter, submitter, 1 ether, 2 * TOP_UP, 0, TOP_UP);
        _exerciseRoll(submitter, submitter, 1 ether, TOP_UP, 0, 0);
        _exerciseRoll(submitter, submitter, 2 ether, 0, 0, 0);
        _exerciseRoll(submitter, submitter, 2 ether, TOP_UP, 0, TOP_UP);
        _exerciseRoll(borrower, borrower, 1 ether, 2 * TOP_UP, 0, TOP_UP);
        _exerciseRoll(borrower, borrower, 1 ether, 2 * TOP_UP, TOP_UP, 2 * TOP_UP);
        _exerciseRoll(submitter, borrower, 1 ether, 2 * TOP_UP, TOP_UP, 2 * TOP_UP);
    }

    function testRejectsUnfundedOrUnauthorizedAutomaticRoll() external {
        (uint256 id,) = _loan();
        _reserve(id, _line(uint64(block.timestamp + 1 days), P, 1 ether, 0), 0);
        _enable(id, TOP_UP - 1, submitter);
        vm.expectRevert(RetainEscrow.TopUpExceedsLimit.selector);
        vm.prank(submitter);
        escrow.executeReservedRoll(id);
        vm.expectRevert(RetainEscrow.Unauthorized.selector);
        vm.prank(submitter);
        escrow.executeReservedRoll{value: TOP_UP}(id);
        vm.expectRevert(RetainEscrow.Unauthorized.selector);
        vm.prank(outsider);
        escrow.executeReservedRoll(id);
        vm.expectRevert(RetainEscrow.WrongValue.selector);
        vm.prank(borrower);
        escrow.executeReservedRoll{value: TOP_UP - 1}(id);
        assertEq(_reservation(id).preFundedTopUp, TOP_UP - 1);
        assertEq(_loanState(id).lender, lender);
    }

    function testReleaseRepayDefaultAndRefinanceRefundPrefunding() external {
        _exerciseReservationRelease(0);
        _exerciseReservationRelease(1);
        _exerciseReservationRelease(2);
        _exerciseReservationRelease(3);
    }

    function testAllTermOperationsBeforeTokenConnection() external {
        _deploy(address(0), RATIO);
        RewardToken paying = new RewardToken(RewardToken.Behavior.PAYS);
        asset = paying;
        _fundAsset(paying, borrower);
        uint256 withdrawn = _offer(lender, P, 1 ether);
        vm.prank(lender);
        escrow.cancelOffer(withdrawn);
        HypeReceiver refusing = new HypeReceiver();
        vm.deal(address(refusing), P);
        (uint256 id,) = _borrow(_offer(address(refusing), P, 1 ether), P);
        (bool ok, uint256 claimed) = escrow.harvestRewards(id);
        assertTrue(ok);
        assertEq(claimed, 42);
        uint256 offerId = _offer(lender, P, 1 ether);
        vm.prank(borrower);
        escrow.refinance{value: TOP_UP}(id, offerId);
        assertEq(escrow.claimableHype(address(refusing)), K);
        refusing.setAccepts(true);
        vm.prank(address(refusing));
        escrow.withdrawClaimableHype();
        assertEq(address(refusing).balance, K);
        vm.prank(borrower);
        escrow.repay{value: K}(id);
        (id,) = _loan();
        vm.warp(_loanState(id).maturity);
        vm.prank(lender);
        escrow.claimDefault(id);
        assertEq(paying.balanceOf(lender), P);

        (id,) = _loan();
        vm.expectRevert(RetainEscrow.RetainTokenNotSet.selector);
        escrow.createRefiLine(address(0), 0, 0, 0, 0, 0, 1);
        vm.expectRevert(RetainEscrow.RetainTokenNotSet.selector);
        escrow.reserveRoll(0, 0);
        vm.startPrank(borrower);
        vm.expectRevert(RetainEscrow.NoReservation.selector);
        escrow.setAutoExecute(id, 1, address(0));
        vm.expectRevert(RetainEscrow.NoReservation.selector);
        escrow.disableAutoExecute(id);
        vm.expectRevert(RetainEscrow.NoReservation.selector);
        escrow.executeReservedRoll(id);
        vm.expectRevert(RetainEscrow.NoReservation.selector);
        escrow.releaseExpiredReserve(id);
        vm.stopPrank();
        escrow.setRetainToken(address(deposit));
        uint256 lineId = _line(uint64(block.timestamp + 1 days), P, 1 ether, 0);
        _reserve(id, lineId, 0);
        _enable(id, TOP_UP, submitter);
        vm.prank(submitter);
        escrow.executeReservedRoll(id);
        vm.prank(borrower);
        escrow.repay{value: 0.0105 ether}(id);
        vm.prank(successor);
        escrow.cancelRefiLine(lineId);
        assertEq(address(escrow).balance, 0);
        assertEq(deposit.balanceOf(address(escrow)), 0);
    }

    function _assertLoan(uint256 id, address maker, address cell, uint256 due, uint256 duration) private view {
        RetainEscrow.Loan memory l = _loanState(id);
        assertEq(l.lender, maker);
        assertEq(l.cell, cell);
        assertEq(l.borrower, borrower);
        assertEq(l.count, P);
        assertEq(uint8(l.status), uint8(RetainEscrow.Status.ACTIVE));
        assertEq(l.repayAmount, due);
        assertEq(l.maturity, block.timestamp + duration);
        assertEq(asset.balanceOf(cell), P);
    }

    function _exerciseRoll(
        address designated,
        address caller,
        uint256 price,
        uint256 funded,
        uint256 sent,
        uint256 refund
    ) private {
        (uint256 id, address cell) = _loan();
        uint256 lineId = _line(uint64(block.timestamp + 1 days), 2 * P, price, 0);
        _reserve(id, lineId, 0);
        _enable(id, funded, designated);
        uint256 makerBalance = lender.balance;
        uint256 borrowerBalance = borrower.balance;
        uint256 depositBalance = deposit.balanceOf(borrower);
        uint256 principal = price == 1 ether ? P : K;
        uint256 due = principal + principal / 20;
        vm.expectEmit(true, true, true, true, address(escrow));
        emit IRetainEscrow.RollExecuted(
            id,
            lineId,
            successor,
            principal,
            K - principal,
            due,
            uint64(block.timestamp + 7 days),
            principal * RATIO / 1 ether
        );
        vm.prank(caller);
        escrow.executeReservedRoll{value: sent}(id);
        assertEq(lender.balance - makerBalance, K);
        assertEq(borrower.balance + sent - borrowerBalance, refund);
        assertEq(deposit.balanceOf(borrower) - depositBalance, principal * RATIO / 1 ether);
        assertEq(_reservation(id).lineId, 0);
        _assertLoan(id, successor, cell, due, 7 days);
    }

    function _exerciseReservationRelease(uint256 method) private {
        (uint256 id,) = _loan();
        uint64 expiry = uint64(vm.getBlockTimestamp() + 1 days);
        uint256 lineId = _line(expiry, P, 1 ether, 0);
        _reserve(id, lineId, 0);
        _enable(id, TOP_UP, submitter);
        uint256 borrowerHype = borrower.balance;
        uint256 borrowerToken = deposit.balanceOf(borrower);
        uint256 sent;
        if (method == 0) {
            vm.warp(expiry + 1);
            vm.prank(outsider);
            escrow.releaseExpiredReserve(id);
        } else if (method == 1) {
            sent = K;
            vm.prank(borrower);
            escrow.repay{value: K}(id);
        } else if (method == 2) {
            vm.warp(_loanState(id).maturity);
            vm.prank(lender);
            escrow.claimDefault(id);
        } else {
            uint256 nextOffer = _offer(successor, P, 1 ether);
            sent = TOP_UP;
            vm.prank(borrower);
            escrow.refinance{value: sent}(id, nextOffer);
        }
        assertEq(borrower.balance + sent - borrowerHype, TOP_UP);
        assertEq(deposit.balanceOf(borrower) - borrowerToken, P * RATIO / 1 ether);
        assertEq(_lineState(lineId).free, P);
        assertEq(_lineState(lineId).reserved, 0);
        assertEq(_reservation(id).lineId, 0);
        vm.expectRevert(RetainEscrow.NoReservation.selector);
        escrow.releaseExpiredReserve(id);
    }
}
