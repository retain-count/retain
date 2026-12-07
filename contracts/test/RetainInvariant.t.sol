// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Test} from "forge-std/Test.sol";
import {StdInvariant} from "forge-std/StdInvariant.sol";
import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {RetainEscrow} from "../src/RetainEscrow.sol";
import {HypeReceiver, TestToken} from "./RetainEscrow.t.sol";

contract EscrowHandler is Test {
    uint256 private constant P = 0.01 ether;

    struct Seal {
        address cell;
        uint256 count;
    }

    TestToken public immutable collateral;
    TestToken public immutable token;
    RetainEscrow public immutable escrow;
    HypeReceiver public immutable refusingRecipient;
    address[4] public actors;
    mapping(uint256 => Seal) public initialSeal;
    bool public tokenWasSet;

    constructor() {
        collateral = new TestToken();
        token = new TestToken();
        escrow = new RetainEscrow(address(0), 10_000 ether, 50_000 ether);
        refusingRecipient = new HypeReceiver();
        actors = [makeAddr("maker"), makeAddr("taker"), makeAddr("caller"), address(refusingRecipient)];
        for (uint256 i; i < actors.length; ++i) {
            address account = actors[i];
            vm.deal(account, 100 ether);
            token.mint(account, 10_000_000 ether);
            collateral.mint(account, 100 ether);
            vm.startPrank(account);
            token.approve(address(escrow), type(uint256).max);
            collateral.approve(address(escrow), type(uint256).max);
            vm.stopPrank();
        }
    }

    function setRetainToken(uint8 actor) external {
        if (actor % 3 == 2) vm.prank(_actor(actor));
        escrow.setRetainToken(address(token));
        tokenWasSet = true;
    }

    function createOffer(uint8 actor, uint8 liquidity, uint16 rate) external {
        vm.prank(_actor(actor));
        escrow.createOffer{value: (uint256(liquidity) % 4 + 1) * P}(address(collateral), 1 ether, 3, rate % 5001, P);
    }

    function cancelOffer(uint256 key, uint8 actor) external {
        uint256 id = _id(key, escrow.offerCount());
        (address maker,,,,,,) = escrow.offers(id);
        vm.prank(_owner(maker, actor));
        escrow.cancelOffer(id);
    }

    function borrow(uint256 key, uint8 actor, bool twoUnits) external {
        uint256 offerId = _id(key, escrow.offerCount());
        uint256 count = twoUnits ? 2 * P : P;
        address who = actors[actor % 3];
        vm.prank(who);
        (uint256 loanId, address cell) = escrow.borrow(offerId, count, count);
        initialSeal[loanId] = Seal(cell, count);
    }

    function repay(uint256 key, uint8 actor) external {
        uint256 id = _id(key, escrow.loanCount());
        (address borrower,,,,,,, uint256 due) = escrow.loans(id);
        vm.prank(_owner(borrower, actor));
        escrow.repay{value: due}(id);
    }

    function refinance(uint256 key, uint256 offerKey, uint8 actor) external {
        uint256 id = _id(key, escrow.loanCount());
        uint256 offerId = _id(offerKey, escrow.offerCount());
        (address borrower,,,,,, uint256 count, uint256 due) = escrow.loans(id);
        (,,,, uint256 price,,) = escrow.offers(offerId);
        uint256 topUp = due - Math.min(count * price / 1 ether, due);
        vm.prank(_owner(borrower, actor));
        escrow.refinance{value: topUp}(id, offerId);
    }

    function claimDefault(uint256 key, uint8 actor) external {
        uint256 id = _id(key, escrow.loanCount());
        (,,, address lender,,,,) = escrow.loans(id);
        vm.prank(_owner(lender, actor));
        escrow.claimDefault(id);
    }

    function harvestRewards(uint256 key, uint8 actor) external {
        uint256 id = _id(key, escrow.loanCount());
        vm.prank(_actor(actor));
        escrow.harvestRewards(id);
    }

    function createRefiLine(uint8 actor, uint8 liquidity, uint32 window, bool highPrice) external {
        uint256 amount = (uint256(liquidity) % 4 + 1) * P;
        uint64 expiry = uint64(block.timestamp + uint256(window) % 1 days + 1);
        vm.prank(_actor(actor));
        escrow.createRefiLine{value: amount}(
            address(collateral), highPrice ? 2 ether : 1 ether, 500, 7 days, expiry, 100, amount
        );
    }

    function cancelRefiLine(uint256 key, uint8 actor, bool holdBond) external {
        uint256 id = _id(key, escrow.refiLineCount());
        (address maker,,,,,,,,,,) = escrow.refiLines(id);
        if (holdBond && maker != address(0)) token.blockRecipient(maker);
        vm.prank(_owner(maker, actor));
        escrow.cancelRefiLine(id);
        if (holdBond) token.blockRecipient(address(0));
    }

    function reclaimRefiLineBond(uint256 key, uint8 actor) external {
        uint256 id = _id(key, escrow.refiLineCount());
        (address maker,,,,,,,,,,) = escrow.refiLines(id);
        vm.prank(_owner(maker, actor));
        escrow.reclaimRefiLineBond(id);
    }

    function reserveRoll(uint256 key, uint256 lineKey, uint8 actor) external {
        uint256 id = _id(key, escrow.loanCount());
        uint256 line = _id(lineKey, escrow.refiLineCount());
        if (actor % 2 == 0) {
            (uint256 eligibleLoan, uint256 eligibleLine) = _reservablePair();
            if (eligibleLoan != 0) (id, line) = (eligibleLoan, eligibleLine);
        }
        (address borrower,,,,,, uint256 count, uint256 due) = escrow.loans(id);
        (,,,,,, uint16 rate, uint256 price,,,) = escrow.refiLines(line);
        uint256 fee = Math.mulDiv(Math.min(count * price / 1 ether, due), rate, 10_000, Math.Rounding.Ceil);
        vm.prank(_owner(borrower, actor));
        escrow.reserveRoll{value: fee}(id, line);
    }

    function setAutoExecute(uint256 key, uint8 actor, uint8 designated, bool extra) external {
        uint256 id = actor % 2 == 0 ? _reservedLoan(key, false) : _id(key, escrow.loanCount());
        (address borrower,,,,,,, uint256 due) = escrow.loans(id);
        (, uint256 reserved,,,,,) = escrow.reservations(id);
        uint256 funded = due - Math.min(reserved, due) + (extra ? 1 : 0);
        vm.prank(_owner(borrower, actor));
        escrow.setAutoExecute{value: funded}(id, funded, _actor(designated));
    }

    function disableAutoExecute(uint256 key, uint8 actor) external {
        uint256 id = actor % 2 == 0 ? _reservedLoan(key, true) : _id(key, escrow.loanCount());
        (address borrower,,,,,,,) = escrow.loans(id);
        vm.prank(_owner(borrower, actor));
        escrow.disableAutoExecute(id);
    }

    function executeReservedRoll(uint256 key, uint8 actor, bool automatic) external {
        uint256 id = actor % 2 == 0 ? _reservedLoan(key, automatic) : _id(key, escrow.loanCount());
        (address borrower,,,,,,, uint256 due) = escrow.loans(id);
        (, uint256 reserved,,, bool enabled, address submitter,) = escrow.reservations(id);
        if (enabled && automatic) {
            vm.prank(submitter);
            escrow.executeReservedRoll(id);
        } else {
            vm.prank(_owner(borrower, actor));
            escrow.executeReservedRoll{value: due - Math.min(reserved, due)}(id);
        }
    }

    function releaseExpiredReserve(uint256 key, uint8 actor) external {
        uint256 id = actor % 2 == 0 ? _reservedLoan(key, false) : _id(key, escrow.loanCount());
        vm.prank(_actor(actor));
        escrow.releaseExpiredReserve(id);
    }

    function withdrawClaimableHype(uint8 actor) external {
        refusingRecipient.setAccepts(true);
        vm.prank(actor % 3 == 2 ? _actor(actor) : address(refusingRecipient));
        escrow.withdrawClaimableHype();
        refusingRecipient.setAccepts(false);
    }

    function advanceClock(uint32 delta, bool longStep) external {
        uint256 limit = longStep ? 4 days : 12 hours;
        vm.warp(block.timestamp + uint256(delta) % limit + 1);
    }

    function _reservedLoan(uint256 seed, bool mustBeEnabled) private view returns (uint256) {
        uint256 count = escrow.loanCount();
        for (uint256 offset; offset < count; ++offset) {
            uint256 id = (seed % count + offset) % count + 1;
            (uint256 line,,,, bool enabled,,) = escrow.reservations(id);
            if (line != 0 && (!mustBeEnabled || enabled)) return id;
        }
        return _id(seed, count);
    }

    function _reservablePair() private view returns (uint256, uint256) {
        uint256 loanCount = escrow.loanCount();
        uint256 lineCount = escrow.refiLineCount();
        for (uint256 id = 1; id <= loanCount; ++id) {
            (, RetainEscrow.Status status, uint64 maturity,,,, uint256 count, uint256 due) = escrow.loans(id);
            (uint256 reservedLine,,,,,,) = escrow.reservations(id);
            if (status != RetainEscrow.Status.ACTIVE || block.timestamp >= maturity || reservedLine != 0) continue;
            for (uint256 line = 1; line <= lineCount; ++line) {
                (, bool active, uint64 expiry,,,,, uint256 price, uint256 available,,) = escrow.refiLines(line);
                if (
                    active && block.timestamp <= expiry && expiry <= maturity
                        && Math.min(count * price / 1 ether, due) <= available
                ) return (id, line);
            }
        }
        return (0, 0);
    }

    function _id(uint256 seed, uint256 count) private pure returns (uint256) {
        return count == 0 ? 0 : seed % count + 1;
    }

    function _actor(uint8 seed) private view returns (address) {
        return actors[seed % actors.length];
    }

    function _owner(address account, uint8 seed) private view returns (address) {
        return account != address(0) && seed % 4 != 3 ? account : _actor(seed);
    }
}

contract RetainInvariantTest is StdInvariant, Test {
    EscrowHandler private handler;
    RetainEscrow private escrow;

    function setUp() external {
        handler = new EscrowHandler();
        escrow = handler.escrow();
        bytes4[] memory actions = new bytes4[](18);
        actions[0] = handler.setRetainToken.selector;
        actions[1] = handler.createOffer.selector;
        actions[2] = handler.cancelOffer.selector;
        actions[3] = handler.borrow.selector;
        actions[4] = handler.repay.selector;
        actions[5] = handler.refinance.selector;
        actions[6] = handler.claimDefault.selector;
        actions[7] = handler.harvestRewards.selector;
        actions[8] = handler.createRefiLine.selector;
        actions[9] = handler.cancelRefiLine.selector;
        actions[10] = handler.reclaimRefiLineBond.selector;
        actions[11] = handler.reserveRoll.selector;
        actions[12] = handler.setAutoExecute.selector;
        actions[13] = handler.disableAutoExecute.selector;
        actions[14] = handler.executeReservedRoll.selector;
        actions[15] = handler.releaseExpiredReserve.selector;
        actions[16] = handler.withdrawClaimableHype.selector;
        actions[17] = handler.advanceClock.selector;
        targetContract(address(handler));
        targetSelector(FuzzSelector(address(handler), actions));
    }

    function invariantEscrowAllocationsAndCustody() public view {
        uint256 hype;
        uint256 retain;
        uint256 offers = escrow.offerCount();
        uint256 loans = escrow.loanCount();
        uint256 lines = escrow.refiLineCount();
        uint256[] memory reservedByLine = new uint256[](lines + 1);
        for (uint256 id = 1; id <= offers; ++id) {
            (,,,,,, uint256 available) = escrow.offers(id);
            hype += available;
        }
        for (uint256 id = 1; id <= loans; ++id) {
            (, RetainEscrow.Status status,,, address collateral, address cell, uint256 count,) = escrow.loans(id);
            (address originalCell, uint256 originalCount) = handler.initialSeal(id);
            assertEq(cell, originalCell);
            assertEq(count, originalCount);
            if (status == RetainEscrow.Status.ACTIVE) {
                assertEq(collateral, address(handler.collateral()));
                assertGe(handler.collateral().balanceOf(cell), count);
            }
            (
                uint256 line,
                uint256 reserved,
                uint256 deposit,
                uint256 preFunded,
                bool enabled,
                address submitter,
                uint256 maximum
            ) = escrow.reservations(id);
            if (line != 0) {
                assertEq(uint8(status), uint8(RetainEscrow.Status.ACTIVE));
                reservedByLine[line] += reserved;
            }
            assertEq(preFunded, maximum);
            assertEq(submitter != address(0), enabled);
            hype += preFunded;
            retain += deposit;
        }
        for (uint256 id = 1; id <= lines; ++id) {
            (,,,,,,,, uint256 free, uint256 reserved, uint256 bond) = escrow.refiLines(id);
            assertEq(reserved, reservedByLine[id]);
            hype += free + reserved;
            retain += bond;
        }
        for (uint256 i; i < 4; ++i) {
            hype += escrow.claimableHype(handler.actors(i));
        }
        assertEq(address(escrow).balance, hype);
        assertEq(escrow.tokenSetter(), address(handler));
        address connected = address(escrow.retainToken());
        assertEq(connected != address(0), handler.tokenWasSet());
        if (connected != address(0)) {
            assertEq(connected, address(handler.token()));
            assertEq(handler.token().balanceOf(address(escrow)), retain);
        } else {
            assertEq(retain, 0);
            assertEq(lines, 0);
        }
    }

    function testHandlerReachesAllSuccessfulTransitions() external {
        handler.createOffer(0, 3, 400);
        handler.borrow(0, 1, false);
        handler.harvestRewards(0, 2);
        handler.createOffer(3, 0, 0);
        handler.cancelOffer(1, 0);
        handler.withdrawClaimableHype(0);
        handler.refinance(0, 0, 0);
        handler.setRetainToken(0);
        handler.createRefiLine(2, 1, 5 hours, false);
        handler.reserveRoll(0, 0, 0);
        handler.setAutoExecute(0, 0, 2, true);
        handler.disableAutoExecute(0, 0);
        handler.setAutoExecute(0, 0, 2, true);
        handler.executeReservedRoll(0, 0, true);
        handler.repay(0, 0);
        handler.borrow(0, 1, false);
        handler.reserveRoll(1, 0, 0);
        handler.advanceClock(1 days, true);
        handler.releaseExpiredReserve(1, 2);
        handler.cancelRefiLine(0, 0, true);
        handler.reclaimRefiLineBond(0, 0);
        handler.advanceClock(3 days, true);
        handler.claimDefault(1, 0);
        invariantEscrowAllocationsAndCustody();
    }
}
