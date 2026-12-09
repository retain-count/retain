// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {RetainCell} from "../src/RetainCell.sol";
import {RetainEscrow} from "../src/RetainEscrow.sol";
import {RetainLens} from "../src/RetainLens.sol";
import {EscrowFixture} from "./helpers/EscrowFixture.sol";
import {HypeReceiver, TestToken} from "./RetainEscrow.t.sol";

contract BalanceReducingToken is TestToken {
    uint256 private immutable loss;

    constructor(uint256 loss_) {
        loss = loss_;
    }

    function claimRewards(address) external returns (uint256) {
        _burn(msg.sender, loss);
        return 0;
    }
}

contract RetainHalmosTest is EscrowFixture {
    uint256 private constant START = 1_000;
    uint256 private constant LIQUIDITY = 100 ether;
    uint256 private constant BPS = 10_000;

    RetainLens private lens;
    HypeReceiver private rejectingLender;

    function setUp() public override {
        // The funded actors are distinct EOAs with concrete addresses in both runners.
        lender = address(0x1001);
        successor = address(0x1002);
        borrower = address(0x1003);
        outsider = address(0x1004);
        submitter = address(0x1005);
        super.setUp();
        vm.warp(START);
        lens = new RetainLens(address(escrow));
        rejectingLender = new HypeReceiver();
        vm.deal(address(rejectingLender), LIQUIDITY);
    }

    // Terms are 3, 7 or 14 days. Elapsed time is strictly within the term.
    // The setup loan uses funded collateral and the minimum principal. Caller is unrestricted.
    function check_noMidTermDefaultClaim(uint8 termDays, uint32 elapsed, address caller) public {
        vm.assume(_validTerm(termDays));
        vm.assume(elapsed < uint256(termDays) * 1 days);
        (uint256 id, address cell) = _open(lender, asset, P, 1 ether, termDays, 400);
        uint256 beforeBalance = asset.balanceOf(cell);
        assert(beforeBalance == P);
        vm.warp(START + elapsed);
        _revertsAs(
            caller,
            address(escrow),
            abi.encodeCall(escrow.claimDefault, (id)),
            0,
            caller == lender ? RetainEscrow.LoanNotMatured.selector : RetainEscrow.Unauthorized.selector
        );
        assert(asset.balanceOf(cell) == beforeBalance);
        assert(_loanState(id).status == RetainEscrow.Status.ACTIVE);
    }

    // Covers all valid terms (3/7/14 days), all pre-maturity timestamps, both standard and non-round odd collateral
    // counts, and both direct push payout and pull claimableHype fallback.
    // Halmos models EVM GAS as an unconstrained symbolic value; gas-starved calls may revert only with InsufficientRewardGas.
    function check_repayReturnsExactCount(
        uint8 termDays,
        uint32 elapsed,
        bool rejectPayout,
        bool oddCount
    ) public {
        vm.assume(_validTerm(termDays));
        vm.assume(elapsed < uint256(termDays) * 1 days);
        uint256 count = oddCount ? 0.03 ether + 13_579 : P;
        address maker = rejectPayout ? address(rejectingLender) : lender;
        uint256 unsealed = asset.balanceOf(borrower);
        (uint256 id, address cell) = _open(maker, asset, count, 1 ether, termDays, 400);
        RetainEscrow.Loan memory loan = _loanState(id);
        uint256 beforeRepay = asset.balanceOf(borrower);
        uint256 beforeHype = maker.balance;
        uint256 beforeCredit = escrow.claimableHype(maker);
        assert(asset.balanceOf(cell) == count);
        vm.warp(START + elapsed);
        if (!_succeedsOrGasFloor(borrower, address(escrow), abi.encodeCall(escrow.repay, (id)), loan.repayAmount)) {
            assert(asset.balanceOf(cell) == count);
            assert(_loanState(id).status == RetainEscrow.Status.ACTIVE);
            return;
        }
        assert(asset.balanceOf(borrower) == beforeRepay + count);
        assert(asset.balanceOf(borrower) == unsealed);
        assert(asset.balanceOf(cell) == 0);
        assert(_loanState(id).status == RetainEscrow.Status.REPAID);
        assert(maker.balance - beforeHype == (rejectPayout ? 0 : loan.repayAmount));
        assert(escrow.claimableHype(maker) - beforeCredit == (rejectPayout ? loan.repayAmount : 0));
    }

    // Expiry is above the setup timestamp. Line funds fit the funded successor balance and cover P.
    // Fee is at most 2,000 bps. The second line ID is unrestricted.
    function check_singleLoanReserveIsolationAndExpiryBound(
        uint64 expiry,
        uint64 lineFunds,
        uint16 feeBps,
        uint256 secondLineId
    ) public {
        vm.assume(expiry > START);
        vm.assume(lineFunds >= P);
        vm.assume(feeBps <= 2_000);
        (uint256 id, address cell) = _open(lender, asset, P, 1 ether, 3, 400);
        uint256 lineId = _postLine(expiry, lineFunds, 1 ether, 7, 500, feeBps);
        uint256 fee = _ceilProduct(P, feeBps, BPS);
        bytes memory reserve = abi.encodeCall(escrow.reserveRoll, (id, lineId));
        RetainEscrow.RefiLine memory beforeLine = _lineState(lineId);
        if (expiry > _loanState(id).maturity) {
            _revertsAs(borrower, address(escrow), reserve, fee, RetainEscrow.InvalidReserveExpiry.selector);
            assert(_reservation(id).lineId == 0);
            assert(_lineState(lineId).free == beforeLine.free);
            assert(_lineState(lineId).reserved == beforeLine.reserved);
        } else {
            _succeeds(borrower, address(escrow), reserve, fee);
            RetainEscrow.RefiLine memory afterLine = _lineState(lineId);
            assert(afterLine.free + afterLine.reserved == beforeLine.free + beforeLine.reserved);
            assert(_reservation(id).lineId == lineId);
            assert(afterLine.reserved == P);
            _revertsAs(
                borrower,
                address(escrow),
                abi.encodeCall(escrow.reserveRoll, (id, secondLineId)),
                fee,
                RetainEscrow.AlreadyReserved.selector
            );
            assert(_lineState(lineId).reserved == afterLine.reserved);
            assert(_lineState(lineId).free == afterLine.free);
        }
        assert(asset.balanceOf(cell) == P);
        assert(_loanState(id).status == RetainEscrow.Status.ACTIVE);
    }

    // New term is 3/7/14 days; expiry is in [START + 1, maturity] and execution is at or before expiry and before maturity.
    // Covers both full-principal coverage (topUp == 0) and partial-principal coverage (topUp > 0).
    function check_reservedRollPreservesCellAndCountAtomically(
        uint8 refiDays,
        uint32 expiryOffset,
        uint32 elapsed,
        bool partialRefi
    ) public {
        vm.assume(_validTerm(refiDays));
        vm.assume(expiryOffset > 0 && expiryOffset <= 3 days);
        vm.assume(elapsed <= expiryOffset && elapsed < 3 days);
        uint256 refiPrice = partialRefi ? 0.7 ether : 1.04 ether;
        uint256 raw = P * refiPrice / 1 ether;
        (uint256 id, address cell) = _open(lender, asset, P, 1 ether, 3, 400);
        RetainEscrow.Loan memory beforeLoan = _loanState(id);
        uint256 beforeDeposit = deposit.balanceOf(borrower);
        uint256 lineId = _postLine(uint64(START + expiryOffset), LIQUIDITY, refiPrice, refiDays, 500, 100);
        uint256 reserved = raw < K ? raw : K;
        uint256 fee = _ceilProduct(reserved, 100, BPS);
        assert(_rc(id) == 1);
        _succeeds(borrower, address(escrow), abi.encodeCall(escrow.reserveRoll, (id, lineId)), fee);
        RetainEscrow.Reservation memory reservation = _reservation(id);
        assert(reservation.hype == reserved);
        assert(beforeDeposit - deposit.balanceOf(borrower) == reservation.retainDeposit);
        assert(_rc(id) == 2);
        vm.warp(START + elapsed);
        uint256 beforeExecute = deposit.balanceOf(borrower);
        if (!_succeedsOrGasFloor(borrower, address(escrow), abi.encodeCall(escrow.executeReservedRoll, (id)), K - reserved)) {
            assert(_loanState(id).cell == cell && asset.balanceOf(cell) == P);
            assert(_rc(id) == 2);
            return;
        }
        RetainEscrow.Loan memory afterLoan = _loanState(id);
        assert(afterLoan.cell == beforeLoan.cell && afterLoan.cell == cell);
        assert(afterLoan.count == beforeLoan.count && asset.balanceOf(cell) >= afterLoan.count);
        assert(afterLoan.status == RetainEscrow.Status.ACTIVE && afterLoan.lender == successor);
        assert(afterLoan.maturity == START + elapsed + uint256(refiDays) * 1 days);
        assert(deposit.balanceOf(borrower) - beforeExecute == reservation.retainDeposit);
        assert(deposit.balanceOf(borrower) == beforeDeposit);
        assert(_rc(id) == 1);
    }

    // Caller and replacement address are unrestricted, including the setter and the original token.
    function check_setRetainTokenOneShotImmutable(address caller, address replacement) public {
        RetainEscrow unlinked = new RetainEscrow(address(0), RATIO, BOND);
        assert(address(unlinked.retainToken()) == address(0));
        _succeeds(address(this), address(unlinked), abi.encodeCall(unlinked.setRetainToken, (address(deposit))), 0);
        assert(address(unlinked.retainToken()) == address(deposit));
        _revertsAs(
            caller,
            address(unlinked),
            abi.encodeCall(unlinked.setRetainToken, (replacement)),
            0,
            caller == address(this) ? RetainEscrow.TokenAlreadySet.selector : RetainEscrow.UnauthorizedSetter.selector
        );
        assert(address(unlinked.retainToken()) == address(deposit));
    }

    // Caller differs from escrow. Loss is at least one base unit and at most the sealed amount.
    // Recipient is unrestricted and release is attempted for the full sealed amount.
    function check_cellOnlyEscrowAndRewardNoCollateralDrain(address caller, address recipient, uint64 loss) public {
        vm.assume(caller != address(escrow));
        vm.assume(loss > 0 && loss <= P);
        BalanceReducingToken token = new BalanceReducingToken(loss);
        _fundAsset(token, borrower);
        (, address cell) = _open(lender, token, P, 1 ether, 3, 400);
        RetainCell clone = RetainCell(cell);
        assert(clone.escrow() == address(escrow));
        assert(token.balanceOf(cell) == P);
        _revertsAs(
            caller,
            cell,
            abi.encodeCall(clone.release, (address(token), recipient, P)),
            0,
            RetainCell.OnlyEscrow.selector
        );
        bytes memory claim = abi.encodeCall(clone.claimRewards, (address(token), recipient));
        _revertsAs(caller, cell, claim, 0, RetainCell.OnlyEscrow.selector);
        _revertsAs(address(escrow), cell, claim, 0, RetainCell.CollateralDecreased.selector);
        assert(token.balanceOf(cell) == P);
    }

    // Verifies floor principal, ceiling interest, ceiling commitment fee, ceiling $RETAIN deposit, and full escrow
    // HYPE + $RETAIN solvency across 8 symbolic rounding regimes (zero/min/max/prime/exact-divisor/odd-wei) and any
    // symbolic line liquidity (uint64 lineFunds >= principal). Full uint16 feeBps symbolic coverage is additionally
    // proved in check_singleLoanReserveIsolationAndExpiryBound.
    function check_roundingFavorsProtocolSolvency(
        uint8 regime,
        uint64 lineFunds
    ) public {
        vm.assume(regime < 8);
        (uint256 count, uint256 price, uint16 rateBps, uint16 feeBps) = _roundingRegime(regime);
        uint256 principal = count * price / 1 ether;
        vm.assume(lineFunds >= principal);
        assert(principal * 1 ether <= count * price && (principal + 1) * 1 ether > count * price);

        uint256 due = principal + _ceilProduct(principal, rateBps, BPS);
        uint256 beforeBorrow = borrower.balance;
        (uint256 id,) = _open(lender, asset, count, price, 3, rateBps);
        assert(borrower.balance - beforeBorrow == principal);
        assert(_available(1) == LIQUIDITY - principal);
        assert(_loanState(id).repayAmount == due && due >= principal);
        uint256 interest = due - principal;
        assert(interest * BPS >= principal * rateBps && interest * BPS < principal * rateBps + BPS);

        uint256 lineId = _postLine(uint64(START + 3 days), lineFunds, price, 7, 0, feeBps);
        uint256 fee = _ceilProduct(principal, feeBps, BPS);
        uint256 expectedDeposit = _ceilProduct(principal, RATIO, 1 ether);
        uint256 beforeFee = successor.balance;
        uint256 beforeBond = deposit.balanceOf(address(escrow));
        _succeeds(borrower, address(escrow), abi.encodeCall(escrow.reserveRoll, (id, lineId)), fee);
        RetainEscrow.Reservation memory reservation = _reservation(id);
        assert(reservation.hype == principal && reservation.retainDeposit == expectedDeposit);
        assert(fee * BPS >= principal * feeBps && fee * BPS < principal * feeBps + BPS);
        assert(expectedDeposit * 1 ether >= principal * RATIO && expectedDeposit * 1 ether < principal * RATIO + 1 ether);
        assert(successor.balance - beforeFee == fee);
        assert(deposit.balanceOf(address(escrow)) - beforeBond == expectedDeposit);
        assert(address(escrow).balance == _available(1) + _lineState(lineId).free + reservation.hype);
        assert(deposit.balanceOf(address(escrow)) == _lineState(lineId).bondRetain + reservation.retainDeposit);
    }

    function _roundingRegime(uint8 regime)
        private
        pure
        returns (uint256 count, uint256 price, uint16 rateBps, uint16 feeBps)
    {
        if (regime == 0) return (P + 1, 1 ether + 3, 1, 1);
        if (regime == 1) return (P + 13_579, 1 ether + 7_777, 400, 100);
        if (regime == 2) return (P + 9_999, 1 ether + 1, 0, 0);
        if (regime == 3) return (0.03 ether + 1, 0.5 ether + 7, 5_000, 2_000);
        if (regime == 4) return (10 ether + 777, 0.001 ether + 333, 4_999, 1_999);
        if (regime == 5) return (P + 3, 2.5 ether + 11, 333, 777);
        if (regime == 6) return (0.02 ether, 1 ether, 500, 200);
        return (P + 1, 2 ether - 1, 1_234, 567);
    }

    function testNoMidTermDefaultClaim() public {
        check_noMidTermDefaultClaim(7, 7 days - 1, lender);
    }

    function testRepayReturnsExactCount() public {
        check_repayReturnsExactCount(14, 14 days - 1, true, true);
    }

    function testSingleLoanReserveIsolationAndExpiryBound() public {
        check_singleLoanReserveIsolationAndExpiryBound(uint64(START + 3 days), 0.02 ether, 1999, 1);
    }

    function testReservedRollPreservesCellAndCountAtomically() public {
        check_reservedRollPreservesCellAndCountAtomically(14, 2 days, 2 days, true);
    }

    function testSetRetainTokenOneShotImmutable() public {
        check_setRetainTokenOneShotImmutable(address(this), address(asset));
    }

    function testCellOnlyEscrowAndRewardNoCollateralDrain() public {
        check_cellOnlyEscrowAndRewardNoCollateralDrain(outsider, borrower, 1);
    }

    function testRoundingFavorsProtocolSolvency() public {
        check_roundingFavorsProtocolSolvency(3, 1 ether);
    }

    function testRoundingZeroRemainder() public {
        check_roundingFavorsProtocolSolvency(6, 1 ether);
    }

    function _validTerm(uint8 days_) private pure returns (bool) {
        return days_ == 3 || days_ == 7 || days_ == 14;
    }

    function _ceilProduct(uint256 x, uint256 y, uint256 denominator) private pure returns (uint256) {
        return x * y / denominator + (mulmod(x, y, denominator) == 0 ? 0 : 1);
    }

    function _rc(uint256 id) private view returns (uint8) {
        RetainLens.LoanRow[] memory rows = lens.getLoans(id, 1);
        assert(rows.length == 1 && rows[0].id == id);
        return rows[0].rc;
    }

    function _open(address maker, TestToken token, uint256 count, uint256 price, uint8 days_, uint16 rate)
        private
        returns (uint256 id, address cell)
    {
        bytes memory offer = abi.encodeCall(escrow.createOffer, (address(token), price, days_, rate, P));
        uint256 offerId = abi.decode(_succeeds(maker, address(escrow), offer, LIQUIDITY), (uint256));
        bytes memory borrow = abi.encodeCall(escrow.borrow, (offerId, count, P));
        return abi.decode(_succeeds(borrower, address(escrow), borrow, 0), (uint256, address));
    }

    function _postLine(uint64 expiry, uint256 funds, uint256 price, uint8 days_, uint16 rate, uint16 fee)
        private
        returns (uint256)
    {
        bytes memory line = abi.encodeCall(
            escrow.createRefiLine, (address(asset), price, rate, uint32(days_) * 1 days, expiry, fee, funds)
        );
        return abi.decode(_succeeds(successor, address(escrow), line, funds), (uint256));
    }

    function _succeeds(address actor, address target, bytes memory input, uint256 value)
        private
        returns (bytes memory)
    {
        vm.prank(actor);
        (bool ok, bytes memory result) = target.call{value: value}(input);
        assert(ok);
        return result;
    }

    function _succeedsOrGasFloor(address actor, address target, bytes memory input, uint256 value)
        private
        returns (bool)
    {
        vm.prank(actor);
        (bool ok, bytes memory result) = target.call{value: value}(input);
        if (!ok) {
            assert(bytes4(result) == RetainEscrow.InsufficientRewardGas.selector);
            return false;
        }
        return true;
    }

    function _revertsAs(address actor, address target, bytes memory input, uint256 value, bytes4 errorSelector)
        private
    {
        vm.prank(actor);
        (bool ok, bytes memory result) = target.call{value: value}(input);
        assert(!ok && bytes4(result) == errorSelector);
    }
}
