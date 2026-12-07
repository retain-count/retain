// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Clones} from "@openzeppelin/contracts/proxy/Clones.sol";
import {IERC20, SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {SafeCast} from "@openzeppelin/contracts/utils/math/SafeCast.sol";
import {RetainCell} from "./RetainCell.sol";
import {IRetainCell} from "./interfaces/IRetainCell.sol";
import {IRetainEscrow} from "./interfaces/IRetainEscrow.sol";

contract RetainEscrow is IRetainEscrow, ReentrancyGuardTransient {
    using SafeERC20 for IERC20;

    error InvalidTerms();
    error WrongValue();
    error Unauthorized();
    error InsufficientLiquidity();
    error PrincipalBelowMinimum();
    error CollateralMismatch();
    error LoanNotActive();
    error LoanMatured();
    error LoanNotMatured();
    error LineInactive();
    error InvalidReserveExpiry();
    error AlreadyReserved();
    error NoReservation();
    error ReservationExpired();
    error ReservationStillLive();
    error BondUnavailable();
    error HypeTransferFailed();
    error InsufficientRewardGas();
    error UnauthorizedSetter();
    error TokenAlreadySet();
    error InvalidToken();
    error RetainTokenNotSet();
    error RetainTransferMismatch();
    error AutoExecuteAlreadySet();
    error AutoExecuteNotSet();
    error TopUpExceedsLimit();

    uint256 public constant MIN_OFFER_HYPE = 0.01 ether;
    uint256 public constant MIN_BORROW_HYPE = 0.01 ether;
    uint256 public constant MAX_RATE_BPS = 5000;
    uint256 public constant MAX_COMMITMENT_FEE_BPS = 2000;
    uint256 private constant REWARD_GAS = 200_000;
    uint256 private constant PUSH_GAS = 30_000;

    enum Status {
        NONE,
        ACTIVE,
        REPAID,
        DEFAULTED
    }

    struct Offer {
        address lender;
        uint8 termDays;
        uint16 rateBps;
        address collateral;
        uint256 hypePerToken;
        uint256 minBorrowHype;
        uint256 available;
    }

    struct Loan {
        address borrower;
        Status status;
        uint64 maturity;
        address lender;
        address collateral;
        address cell;
        uint256 count;
        uint256 repayAmount;
    }

    struct RefiLine {
        address lender;
        bool active;
        uint64 reserveExpiry;
        address collateral;
        uint16 refiInterestBps;
        uint32 refiDuration;
        uint16 commitmentFeeBps;
        uint256 refiPrincipalPerToken;
        uint256 free;
        uint256 reserved;
        uint256 bondRetain;
    }

    struct Reservation {
        uint256 lineId;
        uint256 hype;
        uint256 retainDeposit;
        uint256 preFundedTopUp;
        bool autoExecute;
        address submitter;
        uint256 maxTopUpHype;
    }

    address public immutable cellImpl;
    IERC20 public retainToken;
    address public immutable tokenSetter;
    uint256 public immutable retainPerHype;
    uint256 public immutable lenderLineBond;
    uint256 public offerCount;
    uint256 public loanCount;
    uint256 public refiLineCount;
    mapping(uint256 => Offer) public offers;
    mapping(uint256 => Loan) public loans;
    mapping(uint256 => RefiLine) public refiLines;
    mapping(uint256 => Reservation) public reservations;
    mapping(address => uint256) public claimableHype;

    constructor(address _retainToken, uint256 _retainPerHype, uint256 _lenderLineBond) {
        if (_retainPerHype == 0 || _lenderLineBond == 0) revert InvalidTerms();
        tokenSetter = msg.sender;
        if (_retainToken != address(0)) _setRetainToken(_retainToken);
        retainPerHype = _retainPerHype;
        lenderLineBond = _lenderLineBond;
        cellImpl = address(new RetainCell(address(this)));
    }

    function setRetainToken(address token_) external {
        if (msg.sender != tokenSetter) revert UnauthorizedSetter();
        if (address(retainToken) != address(0)) revert TokenAlreadySet();
        _setRetainToken(token_);
    }

    function createOffer(
        address collateral,
        uint256 hypePerToken,
        uint8 termDays,
        uint16 rateBps,
        uint256 minBorrowHype
    ) external payable nonReentrant returns (uint256 offerId) {
        if (
            msg.value < MIN_OFFER_HYPE || minBorrowHype < MIN_BORROW_HYPE || collateral.code.length == 0
                || hypePerToken == 0 || !_validDuration(uint256(termDays) * 1 days) || rateBps > MAX_RATE_BPS
        ) revert InvalidTerms();

        offerId = ++offerCount;
        offers[offerId] = Offer(msg.sender, termDays, rateBps, collateral, hypePerToken, minBorrowHype, msg.value);
        emit OfferPosted(offerId, msg.sender, collateral, hypePerToken, termDays, rateBps, msg.value, minBorrowHype);
    }

    function cancelOffer(uint256 offerId) external nonReentrant {
        Offer storage offer = offers[offerId];
        if (msg.sender != offer.lender) revert Unauthorized();
        uint256 amount = offer.available;
        if (amount == 0) revert InsufficientLiquidity();
        offer.available = 0;
        _payoutHype(msg.sender, amount);
        emit OfferCancelled(offerId, msg.sender, amount);
    }

    function borrow(uint256 offerId, uint256 count, uint256 minPrincipalHype)
        external
        nonReentrant
        returns (uint256 loanId, address cell)
    {
        Offer storage offer = offers[offerId];
        uint256 principal = Math.mulDiv(count, offer.hypePerToken, 1 ether);
        _requireOfferLiquidity(offer, principal);
        if (principal < minPrincipalHype) revert PrincipalBelowMinimum();

        uint256 repayAmount = _repayAmount(principal, offer.rateBps);
        uint64 maturity = _maturity(uint256(offer.termDays) * 1 days);
        offer.available -= principal;
        loanId = ++loanCount;
        cell = Clones.clone(cellImpl);
        loans[loanId] =
            Loan(msg.sender, Status.ACTIVE, maturity, offer.lender, offer.collateral, cell, count, repayAmount);

        IERC20 collateral = IERC20(offer.collateral);
        uint256 beforeBalance = collateral.balanceOf(cell);
        collateral.safeTransferFrom(msg.sender, cell, count);
        if (collateral.balanceOf(cell) != beforeBalance + count) revert CollateralMismatch();
        (bool paid,) = msg.sender.call{value: principal}("");
        if (!paid) revert HypeTransferFailed();
        emit Sealed(
            loanId, cell, msg.sender, offerId, offer.lender, offer.collateral, count, principal, repayAmount, maturity
        );
    }

    function repay(uint256 loanId) external payable nonReentrant {
        Loan storage loan = _activeLoan(loanId);
        if (msg.sender != loan.borrower) revert Unauthorized();
        if (block.timestamp >= loan.maturity) revert LoanMatured();
        if (msg.value != loan.repayAmount) revert WrongValue();
        loan.status = Status.REPAID;
        _releaseReserve(loanId, loan.borrower);
        _tryHarvestRewards(loanId, loan, loan.borrower);
        IRetainCell(loan.cell).release(loan.collateral, loan.borrower, loan.count);
        _payoutHype(loan.lender, msg.value);
        emit Repaid(loanId, loan.lender, msg.value);
        emit Released(loanId, loan.borrower, loan.count);
    }

    function refinance(uint256 loanId, uint256 newOfferId) external payable nonReentrant {
        Loan storage loan = _activeLoan(loanId);
        if (msg.sender != loan.borrower) revert Unauthorized();
        if (block.timestamp >= loan.maturity) revert LoanMatured();
        Offer storage offer = offers[newOfferId];
        if (offer.collateral != loan.collateral) revert CollateralMismatch();

        uint256 oldRepayAmount = loan.repayAmount;
        uint256 newPrincipal = Math.min(Math.mulDiv(loan.count, offer.hypePerToken, 1 ether), oldRepayAmount);
        _requireOfferLiquidity(offer, newPrincipal);
        uint256 topUp = oldRepayAmount - newPrincipal;
        if (msg.value != topUp) revert WrongValue();

        address oldLender = loan.lender;
        offer.available -= newPrincipal;
        _releaseReserve(loanId, loan.borrower);
        _tryHarvestRewards(loanId, loan, loan.borrower);
        loan.lender = offer.lender;
        loan.maturity = _maturity(uint256(offer.termDays) * 1 days);
        loan.repayAmount = _repayAmount(newPrincipal, offer.rateBps);
        _payoutHype(oldLender, oldRepayAmount);
        emit Refinanced(loanId, newOfferId, loan.lender, newPrincipal, loan.repayAmount, topUp, loan.maturity);
    }

    function claimDefault(uint256 loanId) external nonReentrant {
        Loan storage loan = _activeLoan(loanId);
        if (msg.sender != loan.lender) revert Unauthorized();
        if (block.timestamp < loan.maturity) revert LoanNotMatured();
        loan.status = Status.DEFAULTED;
        _releaseReserve(loanId, loan.borrower);
        _tryHarvestRewards(loanId, loan, loan.lender);
        IRetainCell(loan.cell).release(loan.collateral, loan.lender, loan.count);
        emit DefaultClaimed(loanId, loan.lender, loan.count);
        emit Released(loanId, loan.lender, loan.count);
    }

    function harvestRewards(uint256 loanId) external nonReentrant returns (bool ok, uint256 claimed) {
        Loan storage loan = loans[loanId];
        if (loan.status == Status.NONE) revert LoanNotActive();
        address recipient = loan.status == Status.REPAID
            || (loan.status == Status.ACTIVE && block.timestamp < loan.maturity)
            ? loan.borrower
            : loan.lender;
        return _tryHarvestRewards(loanId, loan, recipient);
    }

    function createRefiLine(
        address collateral,
        uint256 refiPrincipalPerToken,
        uint16 refiInterestBps,
        uint32 refiDuration,
        uint64 reserveExpiry,
        uint16 commitmentFeeBps,
        uint256 maxReserveHype
    ) external payable nonReentrant returns (uint256 refiLineId) {
        if (address(retainToken) == address(0)) revert RetainTokenNotSet();
        if (msg.value != maxReserveHype) revert WrongValue();
        if (
            msg.value < MIN_OFFER_HYPE || collateral.code.length == 0 || refiPrincipalPerToken == 0
                || refiInterestBps > MAX_RATE_BPS || !_validDuration(refiDuration)
                || commitmentFeeBps > MAX_COMMITMENT_FEE_BPS
        ) revert InvalidTerms();
        if (block.timestamp >= reserveExpiry) revert InvalidReserveExpiry();

        refiLineId = ++refiLineCount;
        refiLines[refiLineId] = RefiLine(
            msg.sender,
            true,
            reserveExpiry,
            collateral,
            refiInterestBps,
            refiDuration,
            commitmentFeeBps,
            refiPrincipalPerToken,
            maxReserveHype,
            0,
            lenderLineBond
        );
        _takeRetain(lenderLineBond);
        emit RefiLinePosted(
            refiLineId,
            msg.sender,
            collateral,
            refiPrincipalPerToken,
            refiInterestBps,
            refiDuration,
            reserveExpiry,
            commitmentFeeBps,
            maxReserveHype,
            lenderLineBond
        );
    }

    function cancelRefiLine(uint256 refiLineId) external nonReentrant {
        RefiLine storage line = refiLines[refiLineId];
        if (msg.sender != line.lender) revert Unauthorized();
        if (!line.active) revert LineInactive();
        uint256 free = line.free;
        line.free = 0;
        line.active = false;
        uint256 bond = _tryReturnBond(line);
        _payoutHype(line.lender, free);
        emit RefiLineCancelled(refiLineId, msg.sender, free, bond);
    }

    function reclaimRefiLineBond(uint256 refiLineId) external nonReentrant {
        RefiLine storage line = refiLines[refiLineId];
        if (msg.sender != line.lender) revert Unauthorized();
        uint256 bond = _takeBond(line);
        if (bond == 0) revert BondUnavailable();
        retainToken.safeTransfer(line.lender, bond);
        emit RefiLineBondReclaimed(refiLineId, line.lender, bond);
    }

    function reserveRoll(uint256 loanId, uint256 refiLineId) external payable nonReentrant {
        if (address(retainToken) == address(0)) revert RetainTokenNotSet();
        Loan storage loan = _activeLoan(loanId);
        if (msg.sender != loan.borrower) revert Unauthorized();
        if (block.timestamp >= loan.maturity) revert LoanMatured();
        if (reservations[loanId].lineId != 0) revert AlreadyReserved();

        RefiLine storage line = refiLines[refiLineId];
        if (!line.active) revert LineInactive();
        if (line.collateral != loan.collateral) revert CollateralMismatch();
        if (line.reserveExpiry > loan.maturity || block.timestamp > line.reserveExpiry) revert InvalidReserveExpiry();

        uint256 rawRefi = Math.mulDiv(loan.count, line.refiPrincipalPerToken, 1 ether);
        uint256 reservedHype = Math.min(rawRefi, loan.repayAmount);
        if (reservedHype == 0 || reservedHype > line.free) revert InsufficientLiquidity();
        uint256 fee = Math.mulDiv(reservedHype, line.commitmentFeeBps, 10_000, Math.Rounding.Ceil);
        if (msg.value != fee) revert WrongValue();
        uint256 deposit = Math.mulDiv(reservedHype, retainPerHype, 1 ether, Math.Rounding.Ceil);

        line.free -= reservedHype;
        line.reserved += reservedHype;
        reservations[loanId] = Reservation(refiLineId, reservedHype, deposit, 0, false, address(0), 0);
        _takeRetain(deposit);
        _payoutHype(line.lender, fee);
        emit RollReserved(loanId, refiLineId, reservedHype, fee, deposit);
    }

    function setAutoExecute(uint256 loanId, uint256 maxTopUpHype, address submitter) external payable nonReentrant {
        Reservation storage reservation = reservations[loanId];
        if (reservation.lineId == 0) revert NoReservation();
        Loan storage loan = _activeLoan(loanId);
        if (msg.sender != loan.borrower) revert Unauthorized();
        if (block.timestamp >= loan.maturity) revert LoanMatured();
        if (block.timestamp > refiLines[reservation.lineId].reserveExpiry) revert ReservationExpired();
        if (reservation.autoExecute) revert AutoExecuteAlreadySet();
        if (submitter == address(0)) revert InvalidTerms();
        if (msg.value != maxTopUpHype) revert WrongValue();

        reservation.autoExecute = true;
        reservation.submitter = submitter;
        reservation.maxTopUpHype = maxTopUpHype;
        reservation.preFundedTopUp = msg.value;
        emit AutoExecuteSet(loanId, true, maxTopUpHype, submitter, msg.value);
    }

    function disableAutoExecute(uint256 loanId) external nonReentrant {
        Reservation storage reservation = reservations[loanId];
        if (reservation.lineId == 0) revert NoReservation();
        if (msg.sender != loans[loanId].borrower) revert Unauthorized();
        if (!reservation.autoExecute) revert AutoExecuteNotSet();

        uint256 refund = reservation.preFundedTopUp;
        reservation.preFundedTopUp = 0;
        reservation.autoExecute = false;
        reservation.submitter = address(0);
        reservation.maxTopUpHype = 0;
        _payoutHype(msg.sender, refund);
        emit AutoExecuteSet(loanId, false, 0, address(0), 0);
    }

    function executeReservedRoll(uint256 loanId) external payable nonReentrant {
        Reservation memory reservation = reservations[loanId];
        if (reservation.lineId == 0) revert NoReservation();
        Loan storage loan = _activeLoan(loanId);
        bool automatic = reservation.autoExecute && msg.sender == reservation.submitter && msg.value == 0;
        if (!automatic && msg.sender != loan.borrower) revert Unauthorized();
        if (block.timestamp >= loan.maturity) revert LoanMatured();

        RefiLine storage line = refiLines[reservation.lineId];
        if (block.timestamp > line.reserveExpiry) revert ReservationExpired();
        uint256 oldRepayAmount = loan.repayAmount;
        uint256 refiUsed = Math.min(reservation.hype, oldRepayAmount);
        uint256 topUp = oldRepayAmount - refiUsed;
        uint256 refund = reservation.preFundedTopUp;
        if (automatic) {
            if (topUp > refund) revert TopUpExceedsLimit();
            refund -= topUp;
        } else if (msg.value != topUp) {
            revert WrongValue();
        }

        address oldLender = loan.lender;
        uint256 unused = reservation.hype - refiUsed;
        line.reserved -= reservation.hype;
        if (line.active) line.free += unused;
        delete reservations[loanId];
        uint256 newRepayAmount = _repayAmount(refiUsed, line.refiInterestBps);
        uint64 newMaturity = _maturity(line.refiDuration);
        _tryHarvestRewards(loanId, loan, loan.borrower);
        loan.lender = line.lender;
        loan.maturity = newMaturity;
        loan.repayAmount = newRepayAmount;

        _payoutHype(oldLender, oldRepayAmount);
        if (!line.active) _payoutHype(line.lender, unused);
        _payoutHype(loan.borrower, refund);
        retainToken.safeTransfer(loan.borrower, reservation.retainDeposit);
        _returnBondAndEmit(reservation.lineId, line);
        emit RollExecuted(
            loanId,
            reservation.lineId,
            line.lender,
            refiUsed,
            topUp,
            newRepayAmount,
            newMaturity,
            reservation.retainDeposit
        );
    }

    function releaseExpiredReserve(uint256 loanId) external nonReentrant {
        uint256 lineId = reservations[loanId].lineId;
        if (lineId == 0) revert NoReservation();
        Loan storage loan = loans[loanId];
        if (
            block.timestamp <= refiLines[lineId].reserveExpiry && block.timestamp < loan.maturity
                && loan.status == Status.ACTIVE
        ) revert ReservationStillLive();
        _releaseReserve(loanId, loan.borrower);
    }

    function withdrawClaimableHype() external nonReentrant {
        uint256 amount = claimableHype[msg.sender];
        if (amount == 0) revert WrongValue();
        claimableHype[msg.sender] = 0;
        (bool paid,) = msg.sender.call{value: amount}("");
        if (!paid) revert HypeTransferFailed();
        emit HypeWithdrawn(msg.sender, amount);
    }

    function _releaseReserve(uint256 loanId, address borrower) private {
        Reservation memory reservation = reservations[loanId];
        if (reservation.lineId == 0) return;
        delete reservations[loanId];
        RefiLine storage line = refiLines[reservation.lineId];
        line.reserved -= reservation.hype;
        if (line.active) line.free += reservation.hype;
        else _payoutHype(line.lender, reservation.hype);
        _payoutHype(borrower, reservation.preFundedTopUp);
        retainToken.safeTransfer(borrower, reservation.retainDeposit);
        _returnBondAndEmit(reservation.lineId, line);
        emit ReserveReleased(
            loanId, reservation.lineId, reservation.hype, reservation.preFundedTopUp, reservation.retainDeposit
        );
    }

    function _takeBond(RefiLine storage line) private returns (uint256 bond) {
        if (line.active || line.reserved != 0) return 0;
        bond = line.bondRetain;
        line.bondRetain = 0;
    }

    function _tryReturnBond(RefiLine storage line) private returns (uint256 bond) {
        bond = _takeBond(line);
        if (bond != 0 && !retainToken.trySafeTransfer(line.lender, bond)) {
            line.bondRetain = bond;
            return 0;
        }
    }

    function _returnBondAndEmit(uint256 lineId, RefiLine storage line) private {
        uint256 bond = _tryReturnBond(line);
        if (bond != 0) emit RefiLineBondReclaimed(lineId, line.lender, bond);
    }

    function _tryHarvestRewards(uint256 loanId, Loan storage loan, address recipient)
        private
        returns (bool ok, uint256 claimed)
    {
        // Reserve headroom for EIP-150 and for constructing the call.
        if (gasleft() < REWARD_GAS * 64 / 63 + 20_000) revert InsufficientRewardGas();
        try IRetainCell(loan.cell).claimRewards{gas: REWARD_GAS}(loan.collateral, recipient) returns (uint256 amount) {
            ok = true;
            claimed = amount;
        } catch {}
        emit RewardsHarvested(loanId, loan.collateral, recipient, ok, claimed);
    }

    function _payoutHype(address recipient, uint256 amount) private {
        if (amount == 0) return;
        (bool paid,) = recipient.call{value: amount, gas: PUSH_GAS}("");
        if (!paid) {
            claimableHype[recipient] += amount;
            emit HypeCredited(recipient, amount);
        }
    }

    function _setRetainToken(address token_) private {
        if (token_.code.length == 0) revert InvalidToken();
        retainToken = IERC20(token_);
        emit RetainTokenSet(token_);
    }

    function _takeRetain(uint256 amount) private {
        uint256 beforeBalance = retainToken.balanceOf(address(this));
        retainToken.safeTransferFrom(msg.sender, address(this), amount);
        uint256 afterBalance = retainToken.balanceOf(address(this));
        if (afterBalance < beforeBalance || afterBalance - beforeBalance != amount) revert RetainTransferMismatch();
    }

    function _requireOfferLiquidity(Offer storage offer, uint256 principal) private view {
        if (principal == 0 || principal > offer.available) revert InsufficientLiquidity();
        if (principal < offer.minBorrowHype) revert PrincipalBelowMinimum();
    }

    function _activeLoan(uint256 loanId) private view returns (Loan storage loan) {
        loan = loans[loanId];
        if (loan.status != Status.ACTIVE) revert LoanNotActive();
    }

    function _validDuration(uint256 duration) private pure returns (bool) {
        return duration == 3 days || duration == 7 days || duration == 14 days;
    }

    function _maturity(uint256 duration) private view returns (uint64) {
        return SafeCast.toUint64(block.timestamp + duration);
    }

    function _repayAmount(uint256 principal, uint256 rate) private pure returns (uint256) {
        return principal + Math.mulDiv(principal, rate, 10_000, Math.Rounding.Ceil);
    }
}
