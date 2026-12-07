// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {RetainEscrow} from "../src/RetainEscrow.sol";
import {EscrowFixture} from "./helpers/EscrowFixture.sol";
import {TestToken} from "./RetainEscrow.t.sol";

contract PrecisionToken is TestToken {
    uint8 private immutable precision;

    constructor(uint8 precision_) {
        precision = precision_;
    }

    function decimals() public view override returns (uint8) {
        return precision;
    }
}

contract RetainArithmeticTest is EscrowFixture {
    function testFuzzRoundingSixDecimals(uint256 seed, bool cap) external {
        _rounding(6, seed, cap);
    }

    function testFuzzRoundingEightDecimals(uint256 seed, bool cap) external {
        _rounding(8, seed, cap);
    }

    function testFuzzRoundingEighteenDecimals(uint256 seed, bool cap) external {
        _rounding(18, seed, cap);
    }

    function testFuzzMaturitySeparatesBorrowerActionsAndDefault(uint8 edge) external {
        (uint256 repayId,) = _loan();
        (uint256 refiId,) = _loan();
        (uint256 rollId,) = _loan();
        (uint256 defaultId,) = _loan();
        uint64 maturity = _loanState(rollId).maturity;
        uint256 nextOffer = _offer(successor, P, 1 ether);
        _reserve(rollId, _line(maturity, P, 1 ether, 0), 0);
        uint256 offset = bound(edge, 0, 2);
        vm.warp(maturity - 1 + offset);
        vm.startPrank(borrower);
        if (offset != 0) vm.expectRevert(RetainEscrow.LoanMatured.selector);
        escrow.repay{value: K}(repayId);
        if (offset != 0) vm.expectRevert(RetainEscrow.LoanMatured.selector);
        escrow.refinance{value: TOP_UP}(refiId, nextOffer);
        if (offset != 0) vm.expectRevert(RetainEscrow.LoanMatured.selector);
        escrow.executeReservedRoll{value: TOP_UP}(rollId);
        vm.stopPrank();
        if (offset == 0) vm.expectRevert(RetainEscrow.LoanNotMatured.selector);
        vm.prank(lender);
        escrow.claimDefault(defaultId);
    }

    function testFuzzReleaseAndRollAtExpiry(uint32 wait, uint8 edge, bool atMaturity) external {
        (uint256 releaseId,) = _loan();
        (uint256 rollId,) = _loan();
        uint64 maturity = _loanState(rollId).maturity;
        uint64 expiry = atMaturity ? maturity : uint64(block.timestamp + bound(wait, 1, 2 days));
        uint256 lineId = _line(expiry, 2 * P, 1 ether, 0);
        _reserve(releaseId, lineId, 0);
        _reserve(rollId, lineId, 0);
        uint256 offset = bound(edge, 0, 2);
        vm.warp(expiry - 1 + offset);
        bool canRelease = offset == 2 || (atMaturity && offset == 1);
        if (!canRelease) vm.expectRevert(RetainEscrow.ReservationStillLive.selector);
        vm.prank(outsider);
        escrow.releaseExpiredReserve(releaseId);
        assertEq(_reservation(releaseId).lineId, canRelease ? 0 : lineId);
        if (atMaturity && offset != 0) vm.expectRevert(RetainEscrow.LoanMatured.selector);
        else if (offset == 2) vm.expectRevert(RetainEscrow.ReservationExpired.selector);
        vm.prank(borrower);
        escrow.executeReservedRoll{value: TOP_UP}(rollId);
        assertEq(_reservation(rollId).lineId, canRelease ? lineId : 0);
    }

    function testReleaseAllowsNonActiveLoanWithOutstandingReservation() external {
        (uint256 id,) = _loan();
        uint256 lineId = _line(uint64(block.timestamp + 1 days), P, 1 ether, 0);
        _reserve(id, lineId, 0);
        // Ordinary settlement releases the reservation atomically. Exercise the defensive status predicate directly.
        vm.record();
        RetainEscrow.Loan memory loan = _loanState(id);
        (bytes32[] memory reads,) = vm.accesses(address(escrow));
        uint256 packed = uint160(loan.borrower) | (uint256(loan.status) << 160) | (uint256(loan.maturity) << 168);
        for (uint256 i; i < reads.length; ++i) {
            if (uint256(vm.load(address(escrow), reads[i])) == packed) {
                uint256 updated = (packed & ~(uint256(0xff) << 160)) | (uint256(RetainEscrow.Status.REPAID) << 160);
                vm.store(address(escrow), reads[i], bytes32(updated));
                break;
            }
        }
        assertEq(uint8(_loanState(id).status), uint8(RetainEscrow.Status.REPAID));
        vm.prank(outsider);
        escrow.releaseExpiredReserve(id);
        assertEq(_reservation(id).lineId, 0);
        assertEq(_lineState(lineId).free, P);
    }

    function _rounding(uint8 precision, uint256 seed, bool cap) private {
        _deploy(address(deposit), 123 ether + 1);
        asset = new PrecisionToken(precision);
        _fundAsset(asset, borrower);
        uint256 unit = 10 ** uint256(precision);
        uint256 count = bound(seed, 1, 7) * unit + 1;
        uint256 price = 0.5 ether * 1 ether / unit + 1;
        assertGt(count * price % 1 ether, 0);
        uint256 principal = count * price / 1 ether;
        uint256 due = principal + _ceil(principal * 333, 10_000);
        uint256 offerId = _offer(lender, address(asset), 5 ether, price, 3, 333, P);
        uint256 beforeBalance = borrower.balance;
        (uint256 id, address cell) = _borrow(offerId, count);
        assertEq(borrower.balance - beforeBalance, principal);
        assertEq(_available(offerId), 5 ether - principal);
        assertEq(_loanState(id).repayAmount, due);
        assertEq(asset.balanceOf(cell), count);

        uint256 rollPrice = cap ? 2 * price : price / 2 + 1;
        uint256 reserveRaw = count * rollPrice / 1 ether;
        uint256 reserved = reserveRaw > due ? due : reserveRaw;
        uint256 fee = _ceil(reserved * 17, 10_000);
        uint256 lineId = _line(uint64(block.timestamp + 1 days), 5 ether, rollPrice, 17);
        beforeBalance = successor.balance;
        _reserve(id, lineId, fee);
        assertEq(_lineState(lineId).free, 5 ether - reserved);
        assertEq(_reservation(id).hype, reserved);
        assertEq(_reservation(id).retainDeposit, reserved * 123 + _ceil(reserved, 1 ether));
        assertEq(successor.balance - beforeBalance, fee);
        beforeBalance = lender.balance;
        vm.prank(borrower);
        escrow.executeReservedRoll{value: due - reserved}(id);
        assertEq(lender.balance - beforeBalance, due);
        due = reserved + _ceil(reserved * 500, 10_000);
        assertEq(_loanState(id).repayAmount, due);

        uint256 refiPrice = cap ? price / 3 + 1 : 2 * price;
        uint256 refiRaw = count * refiPrice / 1 ether;
        uint256 nextPrincipal = refiRaw > due ? due : refiRaw;
        uint256 nextOffer = _offer(lender, address(asset), 5 ether, refiPrice, 14, 271, P);
        beforeBalance = successor.balance;
        uint256 borrowerBefore = borrower.balance;
        vm.prank(borrower);
        escrow.refinance{value: due - nextPrincipal}(id, nextOffer);
        assertEq(_available(nextOffer), 5 ether - nextPrincipal);
        assertEq(successor.balance - beforeBalance, due);
        assertEq(borrowerBefore - borrower.balance, due - nextPrincipal);
        assertEq(_loanState(id).repayAmount, nextPrincipal + _ceil(nextPrincipal * 271, 10_000));
        assertEq(_loanState(id).cell, cell);
        assertEq(_loanState(id).count, count);
    }

    function _ceil(uint256 a, uint256 b) private pure returns (uint256) {
        return (a + b - 1) / b;
    }
}
