// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

interface IRetainEscrow {
    event RetainTokenSet(address indexed retainToken);
    event OfferPosted(
        uint256 indexed offerId,
        address indexed lender,
        address indexed collateral,
        uint256 hypePerToken,
        uint8 termDays,
        uint16 rateBps,
        uint256 amount,
        uint256 minBorrowHype
    );
    event OfferCancelled(uint256 indexed offerId, address indexed lender, uint256 refundedHype);
    event Sealed(
        uint256 indexed loanId,
        address indexed cell,
        address indexed borrower,
        uint256 offerId,
        address lender,
        address collateral,
        uint256 count,
        uint256 principal,
        uint256 repayAmount,
        uint64 maturity
    );
    event Repaid(uint256 indexed loanId, address indexed lender, uint256 repayAmount);
    event Refinanced(
        uint256 indexed loanId,
        uint256 indexed newOfferId,
        address indexed newLender,
        uint256 newPrincipal,
        uint256 newRepayAmount,
        uint256 topUp,
        uint64 newMaturity
    );
    event DefaultClaimed(uint256 indexed loanId, address indexed lender, uint256 count);
    event Released(uint256 indexed loanId, address indexed to, uint256 count);
    event RewardsHarvested(
        uint256 indexed loanId, address indexed collateral, address indexed to, bool ok, uint256 claimed
    );
    event RefiLinePosted(
        uint256 indexed refiLineId,
        address indexed lender,
        address indexed collateral,
        uint256 refiPrincipalPerToken,
        uint16 refiInterestBps,
        uint32 refiDuration,
        uint64 reserveExpiry,
        uint16 commitmentFeeBps,
        uint256 maxReserveHype,
        uint256 bondRetain
    );
    event RefiLineCancelled(
        uint256 indexed refiLineId, address indexed lender, uint256 refundedFreeHype, uint256 refundedBondRetain
    );
    event RefiLineBondReclaimed(uint256 indexed refiLineId, address indexed lender, uint256 refundedBondRetain);
    event RollReserved(
        uint256 indexed loanId,
        uint256 indexed refiLineId,
        uint256 reservedHype,
        uint256 commitmentFee,
        uint256 retainDeposit
    );
    event AutoExecuteSet(
        uint256 indexed loanId, bool enabled, uint256 maxTopUpHype, address submitter, uint256 preFundedTopUp
    );
    event RollExecuted(
        uint256 indexed loanId,
        uint256 indexed refiLineId,
        address indexed newLender,
        uint256 refiUsed,
        uint256 topUpUsed,
        uint256 newRepayAmount,
        uint64 newMaturity,
        uint256 retainRefund
    );
    event ReserveReleased(
        uint256 indexed loanId,
        uint256 indexed refiLineId,
        uint256 hypeToLine,
        uint256 topUpRefund,
        uint256 retainRefund
    );
    event HypeCredited(address indexed recipient, uint256 amount);
    event HypeWithdrawn(address indexed recipient, uint256 amount);

    function setRetainToken(address token_) external;
    function createOffer(
        address collateral,
        uint256 hypePerToken,
        uint8 termDays,
        uint16 rateBps,
        uint256 minBorrowHype
    ) external payable returns (uint256 offerId);
    function cancelOffer(uint256 offerId) external;
    function borrow(uint256 offerId, uint256 count, uint256 minPrincipalHype)
        external
        returns (uint256 loanId, address cell);
    function repay(uint256 loanId) external payable;
    function refinance(uint256 loanId, uint256 newOfferId) external payable;
    function claimDefault(uint256 loanId) external;
    function harvestRewards(uint256 loanId) external returns (bool ok, uint256 claimed);
    function createRefiLine(
        address collateral,
        uint256 refiPrincipalPerToken,
        uint16 refiInterestBps,
        uint32 refiDuration,
        uint64 reserveExpiry,
        uint16 commitmentFeeBps,
        uint256 maxReserveHype
    ) external payable returns (uint256 refiLineId);
    function cancelRefiLine(uint256 refiLineId) external;
    function reclaimRefiLineBond(uint256 refiLineId) external;
    function reserveRoll(uint256 loanId, uint256 refiLineId) external payable;
    function setAutoExecute(uint256 loanId, uint256 maxTopUpHype, address submitter) external payable;
    function disableAutoExecute(uint256 loanId) external;
    function executeReservedRoll(uint256 loanId) external payable;
    function releaseExpiredReserve(uint256 loanId) external;
    function withdrawClaimableHype() external;
}
