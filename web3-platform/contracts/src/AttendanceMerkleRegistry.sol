// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title AttendanceMerkleRegistry
/// @notice Append-only registry of hourly Merkle roots over the backend's
///         hash-chained attendance audit log. Deployed to the local Anvil
///         node only; there is no public RPC anywhere in this project.
contract AttendanceMerkleRegistry {
    struct Anchor {
        bytes32 root;
        uint64 count;
        uint64 timestamp;
        address submitter;
    }

    address public owner;
    Anchor[] private _anchors;
    /// @dev root => anchor id + 1 (0 means "not anchored").
    mapping(bytes32 => uint256) private _rootIndex;

    event RootAnchored(uint256 indexed id, bytes32 indexed root, uint64 count, address submitter);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    error NotOwner();
    error EmptyRoot();
    error DuplicateRoot();
    error ZeroAddress();

    constructor() {
        owner = msg.sender;
        emit OwnershipTransferred(address(0), msg.sender);
    }

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    /// @notice Anchor one Merkle root covering `count` audit leaves.
    /// @return id The anchor id (0-based, append-only).
    function anchor(bytes32 root, uint64 count) external onlyOwner returns (uint256 id) {
        if (root == bytes32(0)) revert EmptyRoot();
        if (_rootIndex[root] != 0) revert DuplicateRoot();
        id = _anchors.length;
        // forge-lint: disable-next-line(unsafe-typecast) -- block.timestamp fits uint64 for millennia
        _anchors.push(
            Anchor({root: root, count: count, timestamp: uint64(block.timestamp), submitter: msg.sender})
        );
        _rootIndex[root] = id + 1;
        emit RootAnchored(id, root, count, msg.sender);
    }

    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert ZeroAddress();
        emit OwnershipTransferred(owner, newOwner);
        owner = newOwner;
    }

    function anchorCount() external view returns (uint256) {
        return _anchors.length;
    }

    function getAnchor(uint256 id) external view returns (Anchor memory) {
        return _anchors[id];
    }

    /// @notice True when this exact root was anchored at least once.
    function verify(bytes32 root) external view returns (bool) {
        return _rootIndex[root] != 0;
    }
}
