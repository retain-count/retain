// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Script} from "forge-std/Script.sol";
import {console2} from "forge-std/console2.sol";
import {RetainEscrow} from "../src/RetainEscrow.sol";
import {RetainLens} from "../src/RetainLens.sol";

contract Deploy is Script {
    uint256 private constant CHAIN_ID = 99901;

    function run() external returns (RetainEscrow escrow, RetainLens lens) {
        require(block.chainid == CHAIN_ID, "unexpected chain");
        require(vm.envOr("RETAIN_TOKEN", address(0)) == address(0), "deposit token must be zero");
        uint256 retainPerHype = vm.envUint("RETAIN_PER_HYPE");
        uint256 lenderLineBond = vm.envUint("LENDER_LINE_BOND");
        address deployer = vm.envAddress("DEPLOYER");
        require(deployer != address(0), "zero deployer");

        vm.startBroadcast(deployer);
        escrow = new RetainEscrow(address(0), retainPerHype, lenderLineBond);
        lens = new RetainLens(address(escrow));
        vm.stopBroadcast();
    }

    // Generate the manifest after both receipts are final on the selected RPC.
    function manifest() external {
        require(block.chainid == CHAIN_ID, "unexpected chain");
        address escrow = vm.envAddress("DEPLOYED_ESCROW");
        address lens = vm.envAddress("DEPLOYED_LENS");
        uint256 deployBlock = vm.envUint("DEPLOY_BLOCK");
        require(escrow.code.length != 0 && lens.code.length != 0 && deployBlock != 0, "missing deployment");
        require(RetainEscrow(escrow).tokenSetter() == vm.envAddress("DEPLOYER") && address(RetainLens(lens).escrow()) == escrow,
            "deployment linkage mismatch");
        address cell = RetainEscrow(escrow).cellImpl();
        require(cell.code.length != 0, "missing cell implementation");
        address[] memory operators = vm.envAddress("OPERATORS", ",");
        for (uint256 i; i < operators.length; ++i) require(operators[i] != address(0), "zero operator");

        string memory key = "deployment";
        vm.serializeUint(key, "chainId", CHAIN_ID);
        vm.serializeAddress(key, "escrow", escrow);
        vm.serializeAddress(key, "lens", lens);
        vm.serializeAddress(key, "cellImpl", cell);
        vm.serializeUint(key, "deployBlock", deployBlock);
        console2.log(vm.serializeAddress(key, "operators", operators));
    }
}
