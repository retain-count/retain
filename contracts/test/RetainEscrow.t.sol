// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Test} from "forge-std/Test.sol";
import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {RetainEscrow} from "../src/RetainEscrow.sol";
import {RetainCell} from "../src/RetainCell.sol";

contract TestToken is ERC20 {
    address public blockedRecipient;
    bool public fee;

    constructor() ERC20("Test Asset", "ASSET") {}

    function mint(address to, uint256 amount) external {
        _mint(to, amount);
    }

    function setFee(bool value) external {
        fee = value;
    }

    function blockRecipient(address recipient) external {
        blockedRecipient = recipient;
    }

    function _update(address from, address to, uint256 value) internal virtual override {
        require(to == address(0) || to != blockedRecipient);
        if (fee && from != address(0) && to != address(0) && value != 0) {
            super._update(from, address(0), 1);
            value -= 1;
        }
        super._update(from, to, value);
    }
}

contract RewardToken is TestToken {
    enum Behavior {
        PAYS,
        REVERTS,
        DECREASES_BALANCE
    }

    TestToken public immutable reward;
    Behavior public immutable behavior;

    constructor(Behavior behavior_) {
        reward = new TestToken();
        behavior = behavior_;
    }

    function claimRewards(address to) external returns (uint256) {
        if (behavior == Behavior.REVERTS) revert();
        if (behavior == Behavior.DECREASES_BALANCE) _burn(msg.sender, 1);
        reward.mint(to, 42);
        return 42;
    }
}

contract HypeReceiver {
    bool public accepts;

    function setAccepts(bool value) external {
        accepts = value;
    }

    receive() external payable {
        require(accepts);
    }
}

contract RetainEscrowTest is Test {
    uint256 constant MIN = 0.01 ether;
    uint256 constant BOND = 50 ether;
    address lenderA = makeAddr("first lender");
    address lenderB = makeAddr("second lender");
    address borrower = makeAddr("borrower");
    address third = makeAddr("third party");
    TestToken collateral;
    TestToken depositToken;
    RetainEscrow escrow;

    function setUp() external {
        collateral = new TestToken();
        depositToken = new TestToken();
        escrow = new RetainEscrow(address(depositToken), 123 ether + 1, BOND);
        vm.deal(lenderA, 100 ether);
        vm.deal(lenderB, 100 ether);
        vm.deal(borrower, 100 ether);
        collateral.mint(borrower, 100 ether);
        depositToken.mint(borrower, 1000 ether);
        depositToken.mint(lenderB, 1000 ether);
        vm.startPrank(borrower);
        collateral.approve(address(escrow), type(uint256).max);
        depositToken.approve(address(escrow), type(uint256).max);
        vm.stopPrank();
        vm.prank(lenderB);
        depositToken.approve(address(escrow), type(uint256).max);
    }

    function testCellRuntimeAndCallBoundary() external {
        (, address cell) = _borrow(_offer(lenderA, MIN, 1 ether), MIN);
        assertEq(
            cell.code,
            abi.encodePacked(hex"363d3d373d3d3d363d73", escrow.cellImpl(), hex"5af43d82803e903d91602b57fd5bf3")
        );
        assertEq(cell.code.length, 45);
        assertEq(RetainCell(cell).escrow(), address(escrow));
        assertEq(RetainCell(escrow.cellImpl()).escrow(), address(escrow));
        vm.expectRevert(RetainCell.OnlyEscrow.selector);
        RetainCell(cell).release(address(collateral), borrower, MIN);
        vm.expectRevert(RetainCell.OnlyEscrow.selector);
        RetainCell(cell).claimRewards(address(collateral), borrower);
        (bool success,) = cell.call(hex"deadbeef");
        assertFalse(success);
        _accounting(0, 0, 0);
    }

    function testBorrowDeltaMinimumFloorCeilAndDust() external {
        uint256 price = 1 ether + 1;
        uint256 id = _offer(lenderA, MIN * 2 - 1, price);
        collateral.setFee(true);
        vm.expectRevert(RetainEscrow.CollateralMismatch.selector);
        _borrow(id, MIN);
        collateral.setFee(false);
        vm.expectRevert(RetainEscrow.PrincipalBelowMinimum.selector);
        vm.prank(borrower);
        escrow.borrow(id, MIN, MIN + 1);
        uint256 beforeBalance = borrower.balance;
        (uint256 loanId, address cell) = _borrow(id, MIN + 1);
        assertEq(borrower.balance - beforeBalance, MIN + 1);
        assertEq(collateral.balanceOf(cell), MIN + 1);
        (,, uint64 maturity,,,,, uint256 k) = escrow.loans(loanId);
        assertEq(maturity, block.timestamp + 3 days);
        assertEq(k, MIN + 1 + MIN * 400 / 10000 + 1);
        vm.expectRevert(RetainEscrow.PrincipalBelowMinimum.selector);
        _borrow(id, MIN - 3);
        vm.expectRevert(RetainEscrow.PrincipalBelowMinimum.selector);
        _borrow(id, MIN - 2);
        uint256 lenderBalance = lenderA.balance;
        vm.prank(lenderA);
        escrow.cancelOffer(id);
        assertEq(lenderA.balance - lenderBalance, MIN - 2);
        _accounting(0, 0, 0);
    }

    function testRepayBoundaryAndClaimableWithdrawal() external {
        HypeReceiver recipient = new HypeReceiver();
        vm.deal(address(recipient), 1 ether);
        (uint256 id, address cell) = _borrow(_offer(address(recipient), MIN, 1 ether), MIN);
        (,, uint64 maturity,,,,, uint256 k) = escrow.loans(id);
        (uint256 late,) = _borrow(_offer(lenderA, MIN, 1 ether), MIN);
        vm.warp(maturity - 1);
        uint256 beforeToken = collateral.balanceOf(borrower);
        vm.prank(borrower);
        escrow.repay{value: k}(id);
        assertEq(collateral.balanceOf(cell), 0);
        assertEq(collateral.balanceOf(borrower) - beforeToken, MIN);
        assertEq(escrow.claimableHype(address(recipient)), k);
        _accounting(k, 0, 0);
        recipient.setAccepts(true);
        uint256 beforeHype = address(recipient).balance;
        vm.prank(address(recipient));
        escrow.withdrawClaimableHype();
        assertEq(address(recipient).balance - beforeHype, k);
        _accounting(0, 0, 0);
        vm.warp(maturity);
        vm.expectRevert(RetainEscrow.LoanMatured.selector);
        vm.prank(borrower);
        escrow.repay{value: k}(late);
    }

    function testDefaultBoundary() external {
        (uint256 id, address cell) = _borrow(_offer(lenderA, MIN, 1 ether), MIN);
        (,, uint64 maturity,,,,,) = escrow.loans(id);
        vm.warp(maturity - 1);
        vm.expectRevert(RetainEscrow.LoanNotMatured.selector);
        vm.prank(lenderA);
        escrow.claimDefault(id);
        vm.warp(maturity);
        vm.prank(lenderA);
        escrow.claimDefault(id);
        assertEq(collateral.balanceOf(cell), 0);
        assertEq(collateral.balanceOf(lenderA), MIN);
        _accounting(0, 0, 0);
    }

    function testReservationBoundsAndCeil() external {
        (uint256 id,) = _borrow(_offer(lenderA, MIN + 1, 1 ether), MIN + 1);
        (,, uint64 maturity,,,,, uint256 k) = escrow.loans(id);
        uint256 tooLate = _line(maturity + 1, MIN, 1 ether);
        vm.expectRevert(RetainEscrow.InvalidReserveExpiry.selector);
        _reserve(id, tooLate, 0);
        uint256 tooSmall = _line(maturity, MIN, 2 ether);
        vm.expectRevert(RetainEscrow.InsufficientLiquidity.selector);
        _reserve(id, tooSmall, 0);

        uint256 lineId = _line(maturity, 2 * MIN, 2 ether);
        uint256 fee = (k + 99) / 100;
        uint256 balance = lenderB.balance;
        _reserve(id, lineId, fee);
        (, uint256 hype, uint256 deposit, uint256 topUp,,,) = escrow.reservations(id);
        assertEq(hype, k);
        assertEq(topUp, 0);
        assertEq(deposit, k * 123 + 1);
        assertEq(lenderB.balance - balance, fee);
        vm.expectRevert(RetainEscrow.AlreadyReserved.selector);
        _reserve(id, lineId, fee);
        _accounting(4 * MIN, deposit, 3 * BOND);
    }

    function testCancelledLineRollAtExpiryAndBondAfterLastReservation() external {
        (uint256 first, address cell) = _borrow(_offer(lenderA, 2 * MIN + 2, 1 ether), MIN + 1);
        (uint256 second,) = _borrow(1, MIN + 1);
        (,, uint64 maturity,,,,, uint256 k) = escrow.loans(first);
        uint64 expiry = uint64(block.timestamp + 900);
        uint256 lineId = _line(expiry, 3 * MIN, 1 ether);
        uint256 fee = MIN / 100 + 1;
        _reserve(first, lineId, fee);
        _reserve(second, lineId, fee);
        (, uint256 hype, uint256 deposit,,,,) = escrow.reservations(first);
        uint256 balance = lenderB.balance;
        vm.prank(lenderB);
        escrow.cancelRefiLine(lineId);
        assertEq(lenderB.balance - balance, 3 * MIN - 2 * hype);
        _accounting(2 * hype, 2 * deposit, BOND);

        vm.warp(expiry);
        vm.expectRevert(RetainEscrow.ReservationStillLive.selector);
        escrow.releaseExpiredReserve(second);
        vm.expectRevert(RetainEscrow.WrongValue.selector);
        vm.prank(borrower);
        escrow.executeReservedRoll(first);
        balance = lenderA.balance;
        uint256 borrowerDeposit = depositToken.balanceOf(borrower);
        vm.prank(borrower);
        escrow.executeReservedRoll{value: k - hype}(first);
        assertEq(lenderA.balance - balance, k);
        assertEq(depositToken.balanceOf(borrower) - borrowerDeposit, deposit);
        (, RetainEscrow.Status status, uint64 nextMaturity, address nextLender,, address nextCell,, uint256 nextK) =
            escrow.loans(first);
        assertEq(uint8(status), uint8(RetainEscrow.Status.ACTIVE));
        assertEq(nextMaturity, uint256(expiry) + 3 days);
        assertGt(nextMaturity, maturity);
        assertEq(nextLender, lenderB);
        assertEq(nextCell, cell);
        assertEq(nextK, hype + (hype + 19) / 20);
        (uint256 cleared,,,,,,) = escrow.reservations(first);
        assertEq(cleared, 0);
        _accounting(hype, deposit, BOND);

        vm.warp(expiry + 1);
        vm.expectRevert(RetainEscrow.ReservationExpired.selector);
        vm.prank(borrower);
        escrow.executeReservedRoll{value: k - hype}(second);
        balance = lenderB.balance;
        uint256 beforeBond = depositToken.balanceOf(lenderB);
        vm.prank(third);
        escrow.releaseExpiredReserve(second);
        assertEq(lenderB.balance - balance, hype);
        assertEq(depositToken.balanceOf(lenderB) - beforeBond, BOND);
        vm.expectRevert(RetainEscrow.BondUnavailable.selector);
        vm.prank(lenderB);
        escrow.reclaimRefiLineBond(lineId);
        _accounting(0, 0, 0);
    }

    function testRepayAndDefaultAutoReleaseAndMaturityStopsRoll() external {
        (uint256 first,) = _borrow(_offer(lenderA, 2 * MIN, 1 ether), MIN);
        (uint256 second,) = _borrow(1, MIN);
        (,, uint64 maturity,,,,, uint256 k) = escrow.loans(first);
        uint256 lineId = _line(maturity, MIN * 2, 1 ether);
        _reserve(first, lineId, MIN / 100);
        _reserve(second, lineId, MIN / 100);
        vm.prank(borrower);
        escrow.repay{value: k}(first);
        (uint256 cleared,,,,,,) = escrow.reservations(first);
        assertEq(cleared, 0);
        vm.warp(maturity);
        vm.expectRevert(RetainEscrow.LoanMatured.selector);
        vm.prank(borrower);
        escrow.executeReservedRoll{value: k - MIN}(second);
        vm.prank(lenderA);
        escrow.claimDefault(second);
        (cleared,,,,,,) = escrow.reservations(second);
        assertEq(cleared, 0);
        _accounting(MIN * 2, 0, BOND);
    }

    function testReclaimAfterAutomaticBondTransferFails() external {
        uint256 lineId = _line(uint64(block.timestamp + 1 days), MIN, 1 ether);
        depositToken.blockRecipient(lenderB);
        vm.prank(lenderB);
        escrow.cancelRefiLine(lineId);
        _accounting(0, 0, BOND);
        depositToken.blockRecipient(address(0));
        vm.prank(lenderB);
        escrow.reclaimRefiLineBond(lineId);
        _accounting(0, 0, 0);
    }

    function testRewardIsolationAcrossRepayAndDefault() external {
        _exerciseSettlement(collateral);
        RewardToken revertingToken = new RewardToken(RewardToken.Behavior.REVERTS);
        _exerciseSettlement(revertingToken);
        RewardToken drainingToken = new RewardToken(RewardToken.Behavior.DECREASES_BALANCE);
        _exerciseSettlement(drainingToken);
        assertEq(drainingToken.reward().totalSupply(), 0);
        _accounting(0, 0, 0);
    }

    function testRewardRecipientAndGasFloor() external {
        RewardToken paying = new RewardToken(RewardToken.Behavior.PAYS);
        collateral = paying;
        _fundCollateral();
        (uint256 id,) = _borrow(_offer(lenderA, MIN, 1 ether), MIN);
        (bool success, bytes memory result) =
            address(escrow).call{gas: 180_000}(abi.encodeCall(escrow.harvestRewards, (id)));
        assertFalse(success);
        assertEq(bytes4(result), RetainEscrow.InsufficientRewardGas.selector);
        (bool ok, uint256 claimed) = escrow.harvestRewards(id);
        assertTrue(ok);
        assertEq(claimed, 42);
        assertEq(paying.reward().balanceOf(borrower), 42);
        (,, uint64 maturity,,,,,) = escrow.loans(id);
        vm.warp(maturity);
        escrow.harvestRewards(id);
        assertEq(paying.reward().balanceOf(lenderA), 42);
        _accounting(0, 0, 0);
    }

    function _exerciseSettlement(TestToken token) private {
        collateral = token;
        _fundCollateral();
        (uint256 first, address cell) = _borrow(_offer(lenderA, 2 * MIN, 1 ether), MIN);
        (uint256 second,) = _borrow(_offer(lenderA, MIN, 1 ether), MIN);
        (bool ok, uint256 claimed) = escrow.harvestRewards(first);
        assertFalse(ok);
        assertEq(claimed, 0);
        assertEq(token.balanceOf(cell), MIN);
        (,, uint64 maturity,,,,, uint256 k) = escrow.loans(first);
        uint256 beforeBalance = token.balanceOf(borrower);
        vm.prank(borrower);
        escrow.repay{value: k}(first);
        assertEq(token.balanceOf(borrower) - beforeBalance, MIN);
        vm.warp(maturity);
        beforeBalance = token.balanceOf(lenderA);
        vm.prank(lenderA);
        escrow.claimDefault(second);
        assertEq(token.balanceOf(lenderA) - beforeBalance, MIN);
        _accounting(MIN, 0, 0);
        vm.prank(lenderA);
        escrow.cancelOffer(second - 1);
    }

    function _fundCollateral() private {
        collateral.mint(borrower, 100 ether);
        vm.prank(borrower);
        collateral.approve(address(escrow), type(uint256).max);
    }

    function _offer(address lender, uint256 amount, uint256 price) private returns (uint256) {
        vm.prank(lender);
        return escrow.createOffer{value: amount}(address(collateral), price, 3, 400, MIN);
    }

    function _borrow(uint256 offerId, uint256 count) private returns (uint256, address) {
        vm.prank(borrower);
        return escrow.borrow(offerId, count, 0);
    }

    function _line(uint64 expiry, uint256 amount, uint256 price) private returns (uint256) {
        vm.prank(lenderB);
        return escrow.createRefiLine{value: amount}(address(collateral), price, 500, 3 days, expiry, 100, amount);
    }

    function _reserve(uint256 loanId, uint256 lineId, uint256 fee) private {
        vm.prank(borrower);
        escrow.reserveRoll{value: fee}(loanId, lineId);
    }

    function _accounting(uint256 hype, uint256 deposits, uint256 bonds) private view {
        assertEq(address(escrow).balance, hype);
        assertEq(depositToken.balanceOf(address(escrow)), deposits + bonds);
    }
}
