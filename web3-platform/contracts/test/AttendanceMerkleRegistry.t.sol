// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AttendanceMerkleRegistry} from "../src/AttendanceMerkleRegistry.sol";

// Minimal cheatcode interface - avoids the forge-std dependency so the
// contracts build fully offline with only the Solidity compiler.
interface Vm {
    function prank(address sender) external;
    function expectRevert(bytes4 selector) external;
}

contract AttendanceMerkleRegistryTest {
    Vm private constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    AttendanceMerkleRegistry private registry;

    function setUp() public {
        registry = new AttendanceMerkleRegistry();
    }

    function testOwnerIsDeployer() public view {
        require(registry.owner() == address(this), "owner");
    }

    function testAnchorAndVerify() public {
        bytes32 root = keccak256(abi.encode("hour-1"));
        uint256 id = registry.anchor(root, 5);
        require(id == 0, "id");
        require(registry.anchorCount() == 1, "count");
        require(registry.verify(root), "verify");

        AttendanceMerkleRegistry.Anchor memory a = registry.getAnchor(0);
        require(a.root == root, "root");
        require(a.count == 5, "count field");
        require(a.submitter == address(this), "submitter");
    }

    function testUnknownRootDoesNotVerify() public view {
        require(!registry.verify(keccak256("never-anchored")), "unexpected verify");
    }

    function testDuplicateRootRejected() public {
        bytes32 root = keccak256("dup");
        registry.anchor(root, 1);
        vm.expectRevert(AttendanceMerkleRegistry.DuplicateRoot.selector);
        registry.anchor(root, 1);
    }

    function testEmptyRootRejected() public {
        vm.expectRevert(AttendanceMerkleRegistry.EmptyRoot.selector);
        registry.anchor(bytes32(0), 1);
    }

    function testNonOwnerRejected() public {
        vm.prank(address(0xBEEF));
        vm.expectRevert(AttendanceMerkleRegistry.NotOwner.selector);
        registry.anchor(keccak256("x"), 1);
    }
}
