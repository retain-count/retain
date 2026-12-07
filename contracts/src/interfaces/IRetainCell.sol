// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

interface IRetainCell {
    function escrow() external view returns (address);
    function release(address token, address to, uint256 amount) external;
    function claimRewards(address collateralToken, address to) external returns (uint256 claimed);
}
