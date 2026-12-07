// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {IERC20, SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {IRetainCell} from "./interfaces/IRetainCell.sol";

contract RetainCell is IRetainCell {
    using SafeERC20 for IERC20;

    error OnlyEscrow();
    error CollateralDecreased();
    error InvalidRewardReturn();

    address public immutable escrow;

    constructor(address escrow_) {
        escrow = escrow_;
    }

    modifier onlyEscrow() {
        if (msg.sender != escrow) revert OnlyEscrow();
        _;
    }

    function release(address token, address to, uint256 amount) external onlyEscrow {
        IERC20(token).safeTransfer(to, amount);
    }

    function claimRewards(address collateralToken, address to) external onlyEscrow returns (uint256 claimed) {
        uint256 beforeBalance = IERC20(collateralToken).balanceOf(address(this));
        (bool success, bytes memory result) = collateralToken.call(abi.encodeWithSelector(bytes4(0xef5cfb8c), to));
        if (!success) {
            assembly ("memory-safe") {
                revert(add(result, 0x20), mload(result))
            }
        }
        if (IERC20(collateralToken).balanceOf(address(this)) < beforeBalance) revert CollateralDecreased();
        if (result.length == 0) return 0;
        if (result.length < 32) revert InvalidRewardReturn();
        return abi.decode(result, (uint256));
    }
}
