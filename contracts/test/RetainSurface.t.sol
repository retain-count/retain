// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {Test} from "forge-std/Test.sol";

contract RetainSurfaceTest is Test {
    function testEscrowSelectorsMatchAllowlist() external view {
        string[34] memory allowed = [
            "setRetainToken(address)",
            "createOffer(address,uint256,uint8,uint16,uint256)",
            "cancelOffer(uint256)",
            "borrow(uint256,uint256,uint256)",
            "repay(uint256)",
            "refinance(uint256,uint256)",
            "claimDefault(uint256)",
            "harvestRewards(uint256)",
            "createRefiLine(address,uint256,uint16,uint32,uint64,uint16,uint256)",
            "cancelRefiLine(uint256)",
            "reclaimRefiLineBond(uint256)",
            "reserveRoll(uint256,uint256)",
            "setAutoExecute(uint256,uint256,address)",
            "disableAutoExecute(uint256)",
            "executeReservedRoll(uint256)",
            "releaseExpiredReserve(uint256)",
            "withdrawClaimableHype()",
            "cellImpl()",
            "retainToken()",
            "tokenSetter()",
            "retainPerHype()",
            "lenderLineBond()",
            "offerCount()",
            "loanCount()",
            "refiLineCount()",
            "offers(uint256)",
            "loans(uint256)",
            "refiLines(uint256)",
            "reservations(uint256)",
            "claimableHype(address)",
            "MIN_OFFER_HYPE()",
            "MIN_BORROW_HYPE()",
            "MAX_RATE_BPS()",
            "MAX_COMMITMENT_FEE_BPS()"
        ];
        string memory artifact = vm.readFile(string.concat(vm.projectRoot(), "/out/RetainEscrow.sol/RetainEscrow.json"));
        assertEq(vm.parseJsonKeys(artifact, ".methodIdentifiers").length, allowed.length);
        for (uint256 i; i < allowed.length; ++i) {
            _assertSelector(artifact, allowed[i]);
        }
    }

    function testCellSelectorsMatchAllowlist() external view {
        string memory artifact = vm.readFile(string.concat(vm.projectRoot(), "/out/RetainCell.sol/RetainCell.json"));
        assertEq(vm.parseJsonKeys(artifact, ".methodIdentifiers").length, 3);
        _assertSelector(artifact, "escrow()");
        _assertSelector(artifact, "release(address,address,uint256)");
        _assertSelector(artifact, "claimRewards(address,address)");
    }

    function testLensSelectorsMatchAllowlist() external view {
        string[10] memory allowed = [
            "escrow()",
            "protocolState()",
            "getOffers(uint256,uint256)",
            "getRefiLines(uint256,uint256)",
            "getLoans(uint256,uint256)",
            "getPositions(address,uint256,uint256)",
            "quoteBorrow(uint256,uint256)",
            "quoteRefinance(uint256,uint256)",
            "quoteRoll(uint256,uint256)",
            "pendingReward(uint256)"
        ];
        string memory artifact = vm.readFile(string.concat(vm.projectRoot(), "/out/RetainLens.sol/RetainLens.json"));
        assertEq(vm.parseJsonKeys(artifact, ".methodIdentifiers").length, allowed.length);
        for (uint256 i; i < allowed.length; ++i) {
            _assertSelector(artifact, allowed[i]);
        }
    }

    function _assertSelector(string memory artifact, string memory signature) private view {
        string memory path = string.concat(".methodIdentifiers['", signature, "']");
        string memory recorded = vm.parseJsonString(artifact, path);
        bytes memory selector = vm.parseBytes(string.concat("0x", recorded));
        assertEq(selector.length, 4);
        assertEq(bytes4(selector), bytes4(keccak256(bytes(signature))));
    }
}
