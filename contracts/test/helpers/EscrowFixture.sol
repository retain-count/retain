// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Test} from "forge-std/Test.sol";
import {RetainEscrow} from "../../src/RetainEscrow.sol";
import {TestToken} from "../RetainEscrow.t.sol";

abstract contract EscrowFixture is Test {
    uint256 internal constant P = 0.01 ether;
    uint256 internal constant K = 0.0104 ether;
    uint256 internal constant BOND = 50_000 ether;
    uint256 internal constant RATIO = 10_000 ether;
    uint256 internal constant TOP_UP = K - P;

    address internal lender = makeAddr("lender");
    address internal successor = makeAddr("successor");
    address internal borrower = makeAddr("borrower");
    address internal submitter = makeAddr("submitter");
    address internal outsider = makeAddr("outsider");
    TestToken internal asset;
    TestToken internal deposit;
    RetainEscrow internal escrow;

    function setUp() public virtual {
        asset = new TestToken();
        deposit = new TestToken();
        _deploy(address(deposit), RATIO);
        vm.deal(lender, 100 ether);
        vm.deal(successor, 100 ether);
        vm.deal(borrower, 100 ether);
        vm.deal(submitter, 100 ether);
        _fundAsset(asset, borrower);
    }

    function _deploy(address token, uint256 rate) internal {
        escrow = new RetainEscrow(token, rate, BOND);
        deposit.mint(successor, 10 * BOND);
        deposit.mint(borrower, 10_000 ether);
        vm.prank(successor);
        deposit.approve(address(escrow), type(uint256).max);
        vm.prank(borrower);
        deposit.approve(address(escrow), type(uint256).max);
    }

    function _fundAsset(TestToken token, address account) internal {
        token.mint(account, 100 ether);
        vm.prank(account);
        token.approve(address(escrow), type(uint256).max);
    }

    function _offer(
        address maker,
        address token,
        uint256 available,
        uint256 price,
        uint8 term,
        uint16 rate,
        uint256 min
    ) internal returns (uint256) {
        vm.prank(maker);
        return escrow.createOffer{value: available}(token, price, term, rate, min);
    }

    function _offer(address maker, uint256 available, uint256 price) internal returns (uint256) {
        return _offer(maker, address(asset), available, price, 3, 400, P);
    }

    function _borrow(uint256 offerId, uint256 count) internal returns (uint256, address) {
        vm.prank(borrower);
        return escrow.borrow(offerId, count, 0);
    }

    function _loan() internal returns (uint256 id, address cell) {
        return _borrow(_offer(lender, P, 1 ether), P);
    }

    function _line(uint64 expiry, uint256 amount, uint256 price, uint16 commitment) internal returns (uint256) {
        vm.prank(successor);
        return escrow.createRefiLine{value: amount}(address(asset), price, 500, 7 days, expiry, commitment, amount);
    }

    function _reserve(uint256 loanId, uint256 lineId, uint256 fee) internal {
        vm.prank(borrower);
        escrow.reserveRoll{value: fee}(loanId, lineId);
    }

    function _enable(uint256 id, uint256 amount, address caller) internal {
        vm.prank(borrower);
        escrow.setAutoExecute{value: amount}(id, amount, caller);
    }

    function _available(uint256 id) internal view returns (uint256 available) {
        (,,,,,, available) = escrow.offers(id);
    }

    function _loanState(uint256 id) internal view returns (RetainEscrow.Loan memory l) {
        (l.borrower, l.status, l.maturity, l.lender, l.collateral, l.cell, l.count, l.repayAmount) = escrow.loans(id);
    }

    function _lineState(uint256 id) internal view returns (RetainEscrow.RefiLine memory l) {
        (
            l.lender,
            l.active,
            l.reserveExpiry,
            l.collateral,
            l.refiInterestBps,
            l.refiDuration,
            l.commitmentFeeBps,
            l.refiPrincipalPerToken,
            l.free,
            l.reserved,
            l.bondRetain
        ) = escrow.refiLines(id);
    }

    function _reservation(uint256 id) internal view returns (RetainEscrow.Reservation memory r) {
        (r.lineId, r.hype, r.retainDeposit, r.preFundedTopUp, r.autoExecute, r.submitter, r.maxTopUpHype) =
            escrow.reservations(id);
    }
}
