// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Test, Vm} from "forge-std/Test.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {RetainEscrow} from "../src/RetainEscrow.sol";
import {RetainCell} from "../src/RetainCell.sol";
import {RetainLens} from "../src/RetainLens.sol";
import {TestToken} from "./RetainEscrow.t.sol";

interface ILaunchToken is IERC20 {
    function distribute() external;
    function earned(address who) external view returns (uint256);
    function isExcluded(address who) external view returns (bool);
}

contract ElysiumTest is Test {
    struct PoolKey {
        address currency0;
        address currency1;
        uint24 fee;
        int24 tickSpacing;
        address hooks;
    }

    uint256 constant BLOCK = 15_181_546;
    address constant ROUTER = 0xc6E9a8E1a99023B67067B8A3605403b8d7B3A157;
    address constant MONTRA = 0x063F7Cc5339f92a5FD7BaF3D22233044FdA1F327;
    address constant IMG = 0x50406a751c7daF490b38E4cA118243C2e3b6FaFc;
    address constant HOOK = 0x6b1216A40B65c83e9c9e18a562C446697B8cf8EC;
    uint256 constant PRICE = 1_754_453_390_110;
    uint256 constant COUNT = 5_699_780_943_951_451_509_445;
    uint256 constant P = 0.01 ether;
    uint256 constant K_A = 0.0104 ether;
    uint256 constant K_B = 0.0105 ether;
    uint256 constant FEE = 0.0001 ether;
    uint256 constant DEPOSIT = 100 ether;
    uint256 constant BOND = 50_000 ether;

    address lenderA = makeAddr("first lender");
    address borrower = makeAddr("borrower");
    address lenderB = makeAddr("second lender");
    ILaunchToken collateral = ILaunchToken(IMG);
    TestToken deposits;
    RetainEscrow escrow;

    function setUp() external {
        string memory rpcUrl = vm.envOr("ELYSIUM_FORK_URL", string(""));
        vm.skip(bytes(rpcUrl).length == 0);
        vm.createSelectFork(rpcUrl, BLOCK);
        vm.chainId(99901);
        vm.deal(lenderA, 0.034 ether);
        vm.deal(lenderB, 0.043 ether);
        vm.deal(borrower, 0.088 ether);
        deposits = new TestToken();
        escrow = new RetainEscrow(address(deposits), 10_000 ether, BOND);
        deposits.mint(borrower, 2 * DEPOSIT);
        deposits.mint(lenderB, 2 * BOND);
        vm.prank(lenderB);
        deposits.approve(address(escrow), 2 * BOND);
        vm.startPrank(borrower);
        _swap(PoolKey(address(0), MONTRA, 10000, 200, address(0)), true, 0.08 ether, 0.08 ether);
        uint256 montra = IERC20(MONTRA).balanceOf(borrower);
        assertGt(montra, 0);
        IERC20(MONTRA).approve(ROUTER, montra);
        _swap(PoolKey(MONTRA, IMG, 0x800000, 200, HOOK), true, montra, 0);
        assertGe(collateral.balanceOf(borrower), 3 * COUNT);
        collateral.approve(address(escrow), 3 * COUNT);
        deposits.approve(address(escrow), 2 * DEPOSIT);
        vm.stopPrank();
    }

    function testElysiumOfferRollHarvestAndDefault() external {
        vm.prank(lenderA);
        uint256 offer = escrow.createOffer{value: 3 * P}(IMG, PRICE, 3, 400, P);
        (uint256 l1, address c1) = _borrow(offer);
        (uint256 l2, address c2) = _borrow(offer);
        (uint256 l3, address c3) = _borrow(offer);
        (,, uint64 maturity,,,,,) = escrow.loans(l3);
        uint64 expiry = uint64(block.timestamp + 900);
        uint256 line1 = _line(expiry, 3 * P);
        uint256 line2 = _line(maturity + 60, P);
        vm.expectRevert(RetainEscrow.InvalidReserveExpiry.selector);
        _reserve(l2, line2);
        vm.expectRevert(RetainEscrow.LoanNotMatured.selector);
        vm.prank(lenderA);
        escrow.claimDefault(l3);
        vm.prank(lenderB);
        escrow.cancelRefiLine(line2);
        _reserve(l2, line1);
        _reserve(l3, line1);
        vm.expectRevert(RetainEscrow.AlreadyReserved.selector);
        _reserve(l2, line1);
        vm.prank(lenderB);
        escrow.cancelRefiLine(line1);
        assertEq(address(escrow).balance, 2 * P);
        vm.prank(borrower);
        escrow.executeReservedRoll{value: K_A - P}(l2);
        _assertRolled(l2, c2);
        _repay(l2, K_B);
        assertEq(collateral.balanceOf(c2), 0);

        vm.warp(expiry + 2701);
        escrow.releaseExpiredReserve(l3);
        collateral.distribute();
        assertGt(collateral.earned(c1), 0);
        _harvest(l1, c1, borrower);
        _repay(l1, K_A);
        assertEq(collateral.balanceOf(c1), 0);
        vm.warp(maturity);
        uint256 b = collateral.balanceOf(lenderA);
        vm.prank(lenderA);
        escrow.claimDefault(l3);
        assertEq(collateral.balanceOf(lenderA) - b, COUNT);
        assertEq(collateral.balanceOf(c3), 0);
        assertEq(address(escrow).balance, 0);
        assertEq(deposits.balanceOf(address(escrow)), 0);
    }

    function testElysiumDefaultRewardGoesToLender() external {
        vm.prank(lenderA);
        uint256 offer = escrow.createOffer{value: P}(IMG, PRICE, 3, 400, P);
        (uint256 loan, address cell) = _borrow(offer);
        (,, uint64 maturity,,,,,) = escrow.loans(loan);
        vm.warp(maturity);
        collateral.distribute();
        assertGt(collateral.earned(cell), 0);

        uint256 b = IERC20(MONTRA).balanceOf(lenderA);
        vm.recordLogs();
        vm.prank(lenderA);
        escrow.claimDefault(loan);
        uint256 claimed = IERC20(MONTRA).balanceOf(lenderA) - b;
        assertGt(claimed, 0);
        _assertRewardTransfer(vm.getRecordedLogs(), lenderA, claimed);
        assertEq(collateral.balanceOf(lenderA), COUNT);
        assertEq(address(escrow).balance, 0);
    }

    function testElysiumDelayedConnectionAndRefinancing() external {
        escrow = new RetainEscrow(address(0), 10_000 ether, BOND);
        RetainLens lens = new RetainLens(address(escrow));
        address submitter = makeAddr("submitter");
        vm.startPrank(borrower);
        collateral.approve(address(escrow), 3 * COUNT);
        deposits.approve(address(escrow), 2 * DEPOSIT);
        vm.stopPrank();
        vm.prank(lenderB);
        deposits.approve(address(escrow), 2 * BOND);
        vm.prank(lenderA);
        uint256 offer = escrow.createOffer{value: 3 * P}(IMG, PRICE, 3, 400, P);

        (uint256 loan, address cell) = _borrow(offer);
        assertEq(lens.protocolState().retainToken, address(0));
        vm.warp(block.timestamp + 3601);
        collateral.distribute();
        (bool ok, uint256 earned) = lens.pendingReward(loan);
        assertTrue(ok);
        assertEq(earned, collateral.earned(cell));
        assertGt(earned, 0);
        _harvest(loan, cell, borrower);
        _repay(loan, K_A);
        assertEq(collateral.balanceOf(cell), 0);

        escrow.setRetainToken(address(deposits));
        (loan, cell) = _borrow(offer);
        uint256 line = _line(uint64(block.timestamp + 1 days), P);
        RetainLens.RollQuote memory quote = lens.quoteRoll(loan, line);
        assertTrue(quote.reservable);
        assertEq(quote.commitmentFee, FEE);
        assertEq(quote.topUp, K_A - P);
        _reserve(loan, line);
        vm.prank(borrower);
        escrow.setAutoExecute{value: 2 * quote.topUp}(loan, 2 * quote.topUp, submitter);
        RetainLens.LoanRow memory reserved = lens.getLoans(loan, 1)[0];
        assertEq(reserved.rc, 2);
        assertEq(reserved.reservation.lineId, line);
        assertEq(reserved.reservation.preFundedTopUp, 2 * quote.topUp);
        assertEq(reserved.reservation.submitter, submitter);
        assertTrue(lens.quoteRoll(loan, line).executable);
        uint256 oldLenderHype = lenderA.balance;
        uint256 borrowerHype = borrower.balance;
        vm.prank(submitter);
        escrow.executeReservedRoll(loan);
        assertEq(lenderA.balance - oldLenderHype, K_A);
        assertEq(borrower.balance - borrowerHype, quote.topUp);
        _assertRolled(loan, cell);
        uint256 newLenderHype = lenderB.balance;
        _repay(loan, K_B);
        assertEq(lenderB.balance - newLenderHype, K_B);
        vm.prank(lenderB);
        escrow.cancelRefiLine(line);

        (loan, cell) = _borrow(offer);
        vm.prank(lenderB);
        uint256 nextOffer = escrow.createOffer{value: P}(IMG, PRICE, 7, 500, P);
        vm.warp(block.timestamp + 60);
        assertGt(collateral.earned(cell), 0);
        (bool valid,, uint256 topUp, uint256 newRepay, uint256 newMaturity) = lens.quoteRefinance(loan, nextOffer);
        assertTrue(valid);
        uint256 borrowerReward = IERC20(MONTRA).balanceOf(borrower);
        vm.recordLogs();
        vm.prank(borrower);
        escrow.refinance{value: topUp}(loan, nextOffer);
        uint256 received = IERC20(MONTRA).balanceOf(borrower) - borrowerReward;
        assertGt(received, 0);
        _assertRewardTransfer(vm.getRecordedLogs(), borrower, received);
        RetainLens.LoanRow memory refinanced = lens.getLoans(loan, 1)[0];
        (,, uint64 maturity, address actualLender,, address actualCell, uint256 count, uint256 repayAmount) =
            escrow.loans(loan);
        assertEq(refinanced.loan.maturity, maturity);
        assertEq(maturity, newMaturity);
        assertEq(maturity, block.timestamp + 7 days);
        assertEq(refinanced.loan.lender, actualLender);
        assertEq(actualLender, lenderB);
        assertEq(refinanced.loan.cell, actualCell);
        assertEq(actualCell, cell);
        assertEq(refinanced.loan.repayAmount, repayAmount);
        assertEq(repayAmount, newRepay);
        assertEq(count, COUNT);
        assertEq(collateral.balanceOf(cell), COUNT);
        assertEq(refinanced.rc, 1);
        assertEq(lens.protocolState().retainToken, address(deposits));
        assertEq(lens.getOffers(nextOffer, 1)[0].offer.available, 0);
        assertEq(lens.getRefiLines(line, 1)[0].line.bondRetain, 0);
        _repay(loan, repayAmount);
        assertEq(lens.getLoans(loan, 1)[0].rc, 0);
        assertEq(address(escrow).balance, 0);
        assertEq(deposits.balanceOf(address(escrow)), 0);
    }

    function _assertRolled(uint256 id, address original) private view {
        (, RetainEscrow.Status status, uint64 next, address lender,, address cell,, uint256 repayAmount) =
            escrow.loans(id);
        assertEq(uint8(status), 1);
        assertEq(next, block.timestamp + 3 days);
        assertEq(lender, lenderB);
        assertEq(cell, original);
        assertEq(repayAmount, K_B);
        (uint256 lineId,,,,,,) = escrow.reservations(id);
        assertEq(lineId, 0);
    }

    function _harvest(uint256 loan, address cell, address recipient) private {
        uint256 beforeBalance = IERC20(MONTRA).balanceOf(recipient);
        vm.recordLogs();
        (bool ok, uint256 claimed) = escrow.harvestRewards(loan);
        assertTrue(ok);
        assertGt(claimed, 0);
        assertEq(IERC20(MONTRA).balanceOf(recipient) - beforeBalance, claimed);
        assertEq(collateral.balanceOf(cell), COUNT);
        _assertRewardTransfer(vm.getRecordedLogs(), recipient, claimed);
    }

    function _assertRewardTransfer(Vm.Log[] memory logs, address recipient, uint256 amount) private {
        for (uint256 i = 0; i < logs.length; ++i) {
            Vm.Log memory entry = logs[i];
            if (
                entry.emitter == MONTRA && entry.topics[0] == keccak256("Transfer(address,address,uint256)")
                    && entry.topics[1] == bytes32(uint256(uint160(IMG)))
                    && entry.topics[2] == bytes32(uint256(uint160(recipient)))
            ) {
                assertEq(abi.decode(entry.data, (uint256)), amount);
                return;
            }
        }
        fail();
    }

    function _borrow(uint256 offer) private returns (uint256 loanId, address cell) {
        vm.prank(borrower);
        (loanId, cell) = escrow.borrow(offer, COUNT, P);
        assertEq(cell.code.length, 45);
        assertEq(RetainCell(cell).escrow(), address(escrow));
        assertEq(collateral.balanceOf(cell), COUNT);
        assertFalse(collateral.isExcluded(cell));
    }

    function _line(uint64 expiry, uint256 amount) private returns (uint256 id) {
        vm.prank(lenderB);
        return escrow.createRefiLine{value: amount}(IMG, PRICE, 500, 3 days, expiry, 100, amount);
    }

    function _reserve(uint256 loan, uint256 line) private {
        vm.prank(borrower);
        escrow.reserveRoll{value: FEE}(loan, line);
    }

    function _repay(uint256 loan, uint256 amount) private {
        vm.prank(borrower);
        escrow.repay{value: amount}(loan);
    }

    function _swap(PoolKey memory pool, bool zeroForOne, uint256 amount, uint256 value) private {
        (bool ok, bytes memory result) = ROUTER.call{value: value}(
            abi.encodeWithSelector(bytes4(0x9bfaf204), pool, zeroForOne, amount, 0, borrower, block.timestamp + 60)
        );
        if (!ok) {
            assembly ("memory-safe") {
                revert(add(result, 0x20), mload(result))
            }
        }
    }
}
