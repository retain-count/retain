// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {RetainEscrow} from "../src/RetainEscrow.sol";
import {EscrowFixture} from "./helpers/EscrowFixture.sol";
import {TestToken} from "./RetainEscrow.t.sol";

contract StateProbe {
    address private target;
    bytes private query;
    bytes32 private resultHash;
    bool private reject;

    function observe(address target_, bytes calldata query_, bytes calldata result) external {
        target = target_;
        query = query_;
        resultHash = keccak256(result);
    }

    function setReject(bool reject_) external {
        reject = reject_;
    }

    function checkState() public view {
        require(!reject, "receipt refused");
        if (target != address(0)) {
            (bool ok, bytes memory actual) = target.staticcall(query);
            require(ok && keccak256(actual) == resultHash, "liability not consumed");
        }
    }

    receive() external payable {
        checkState();
    }
}

contract ObservedToken is TestToken {
    StateProbe private probe;
    address private watchedSender;
    address private watchedRecipient;

    function watch(StateProbe probe_, address sender, address recipient) external {
        probe = probe_;
        watchedSender = sender;
        watchedRecipient = recipient;
    }

    function _update(address from, address to, uint256 value) internal override {
        if (address(probe) != address(0) && from == watchedSender && to == watchedRecipient) probe.checkState();
        super._update(from, to, value);
    }
}

contract RetainPayoutsTest is EscrowFixture {
    function testOfferAndCreditAreConsumedBeforePayout() external {
        StateProbe observer = new StateProbe();
        address maker = address(observer);
        vm.deal(maker, 1 ether);
        uint256 id = _offer(maker, P, 1 ether);
        RetainEscrow.Offer memory expected = RetainEscrow.Offer(maker, 3, 400, address(asset), 1 ether, P, 0);
        observer.observe(address(escrow), abi.encodeCall(escrow.offers, (id)), abi.encode(expected));
        uint256 balance = maker.balance;
        vm.prank(maker);
        escrow.cancelOffer(id);
        assertEq(maker.balance - balance, P);
        vm.prank(maker);
        vm.expectRevert(RetainEscrow.InsufficientLiquidity.selector);
        escrow.cancelOffer(id);

        id = _offer(maker, P, 1 ether);
        observer.setReject(true);
        vm.prank(maker);
        escrow.cancelOffer(id);
        assertEq(escrow.claimableHype(maker), P);
        observer.setReject(false);
        observer.observe(address(escrow), abi.encodeCall(escrow.claimableHype, (maker)), abi.encode(0));
        balance = maker.balance;
        vm.prank(maker);
        escrow.withdrawClaimableHype();
        assertEq(maker.balance - balance, P);
        assertEq(escrow.claimableHype(maker), 0);
        vm.expectRevert(RetainEscrow.WrongValue.selector);
        vm.prank(maker);
        escrow.withdrawClaimableHype();
    }

    function testCloseConsumesLoanBeforeCollateralReturns() external {
        StateProbe observer = new StateProbe();
        ObservedToken token = new ObservedToken();
        asset = token;
        _fundAsset(token, borrower);
        (uint256 id, address cell) = _loan();
        (uint256 defaultId, address defaultCell) = _loan();
        RetainEscrow.Loan memory expected = _loanState(id);
        expected.status = RetainEscrow.Status.REPAID;
        observer.observe(address(escrow), abi.encodeCall(escrow.loans, (id)), abi.encode(expected));
        token.watch(observer, cell, borrower);
        uint256 beforeBalance = token.balanceOf(borrower);
        vm.prank(borrower);
        escrow.repay{value: K}(id);
        assertEq(token.balanceOf(borrower) - beforeBalance, P);
        vm.expectRevert(RetainEscrow.LoanNotActive.selector);
        vm.prank(borrower);
        escrow.repay{value: K}(id);

        expected = _loanState(defaultId);
        vm.warp(expected.maturity);
        expected.status = RetainEscrow.Status.DEFAULTED;
        observer.observe(address(escrow), abi.encodeCall(escrow.loans, (defaultId)), abi.encode(expected));
        token.watch(observer, defaultCell, lender);
        beforeBalance = token.balanceOf(lender);
        vm.prank(lender);
        escrow.claimDefault(defaultId);
        assertEq(token.balanceOf(lender) - beforeBalance, P);
        vm.expectRevert(RetainEscrow.LoanNotActive.selector);
        vm.prank(lender);
        escrow.claimDefault(defaultId);
    }

    function testRefinanceAndRollReplaceClaimBeforeOldLenderReceivesHype() external {
        StateProbe observer = new StateProbe();
        lender = address(observer);
        vm.deal(lender, 1 ether);
        (uint256 refiId,) = _loan();
        (uint256 rollId,) = _loan();
        uint256 target = _offer(successor, P, 1 ether);
        uint256 balance = lender.balance;
        RetainEscrow.Loan memory expected = _loanState(refiId);
        expected.lender = successor;
        observer.observe(address(escrow), abi.encodeCall(escrow.loans, (refiId)), abi.encode(expected));
        vm.prank(borrower);
        escrow.refinance{value: TOP_UP}(refiId, target);
        assertEq(lender.balance - balance, K);
        assertEq(_available(target), 0);
        assertEq(escrow.claimableHype(lender), 0);

        uint256 line = _line(uint64(block.timestamp + 1 days), P, 1 ether, 0);
        _reserve(rollId, line, 0);
        _enable(rollId, TOP_UP, submitter);
        expected = _loanState(rollId);
        expected.lender = successor;
        expected.maturity = uint64(block.timestamp + 7 days);
        expected.repayAmount = 0.0105 ether;
        observer.observe(address(escrow), abi.encodeCall(escrow.loans, (rollId)), abi.encode(expected));
        balance = lender.balance;
        vm.prank(submitter);
        escrow.executeReservedRoll(rollId);
        assertEq(lender.balance - balance, K);
        assertEq(escrow.claimableHype(lender), 0);
        assertEq(_reservation(rollId).lineId, 0);
    }

    function testDisableAndExpiryClearReservationBeforeRefunds() external {
        StateProbe observer = new StateProbe();
        borrower = address(observer);
        vm.deal(borrower, 1 ether);
        ObservedToken token = new ObservedToken();
        deposit = token;
        _deploy(address(token), RATIO);
        _fundAsset(asset, borrower);
        (uint256 id,) = _loan();
        uint64 expiry = uint64(block.timestamp + 1 days);
        uint256 lineId = _line(expiry, P, 1 ether, 0);
        _reserve(id, lineId, 0);
        _enable(id, TOP_UP, submitter);
        RetainEscrow.Reservation memory expected = _reservation(id);
        expected.preFundedTopUp = 0;
        expected.maxTopUpHype = 0;
        expected.autoExecute = false;
        expected.submitter = address(0);
        observer.observe(address(escrow), abi.encodeCall(escrow.reservations, (id)), abi.encode(expected));
        uint256 balance = borrower.balance;
        vm.prank(borrower);
        escrow.disableAutoExecute(id);
        assertEq(borrower.balance - balance, TOP_UP);
        assertEq(escrow.claimableHype(borrower), 0);
        _enable(id, TOP_UP, submitter);
        delete expected;
        observer.observe(address(escrow), abi.encodeCall(escrow.reservations, (id)), abi.encode(expected));
        token.watch(observer, address(escrow), borrower);
        uint256 depositBalance = token.balanceOf(borrower);
        balance = borrower.balance;
        vm.warp(expiry + 1);
        vm.prank(outsider);
        escrow.releaseExpiredReserve(id);
        assertEq(borrower.balance - balance, TOP_UP);
        assertEq(token.balanceOf(borrower) - depositBalance, P * RATIO / 1 ether);
        assertEq(_lineState(lineId).reserved, 0);
        vm.expectRevert(RetainEscrow.NoReservation.selector);
        escrow.releaseExpiredReserve(id);
    }

    function testLineCancelAndBondReclaimConsumeBalancesBeforePayout() external {
        StateProbe observer = new StateProbe();
        successor = address(observer);
        vm.deal(successor, 1 ether);
        ObservedToken token = new ObservedToken();
        deposit = token;
        _deploy(address(token), RATIO);
        uint64 expiry = uint64(block.timestamp + 1 days);
        uint256 lineId = _line(expiry, P, 1 ether, 0);
        RetainEscrow.RefiLine memory expected = _lineState(lineId);
        expected.active = false;
        expected.free = 0;
        expected.bondRetain = 0;
        observer.observe(address(escrow), abi.encodeCall(escrow.refiLines, (lineId)), abi.encode(expected));
        token.watch(observer, address(escrow), successor);
        uint256 balance = successor.balance;
        uint256 bondBalance = token.balanceOf(successor);
        vm.prank(successor);
        escrow.cancelRefiLine(lineId);
        assertEq(successor.balance - balance, P);
        assertEq(token.balanceOf(successor) - bondBalance, BOND);
        assertEq(escrow.claimableHype(successor), 0);

        lineId = _line(expiry, P, 1 ether, 0);
        observer.observe(address(escrow), abi.encodeCall(escrow.refiLines, (lineId)), abi.encode(expected));
        token.blockRecipient(successor);
        vm.prank(successor);
        escrow.cancelRefiLine(lineId);
        assertEq(_lineState(lineId).bondRetain, BOND);
        token.blockRecipient(address(0));
        bondBalance = token.balanceOf(successor);
        vm.prank(successor);
        escrow.reclaimRefiLineBond(lineId);
        assertEq(token.balanceOf(successor) - bondBalance, BOND);
        vm.expectRevert(RetainEscrow.BondUnavailable.selector);
        vm.prank(successor);
        escrow.reclaimRefiLineBond(lineId);
    }
}
