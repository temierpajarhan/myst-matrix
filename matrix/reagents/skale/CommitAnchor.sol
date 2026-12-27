// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title CommitAnchor
/// @notice Free-sFUEL commit anchor on SKALE: any registered node signer can pin
///         a generation digest plus a public Arweave transaction id. `sFUEL` is
///         free on SKALE, so the contract must protect itself from spam by a
///         stranger writing arbitrary `lastGen` values.
/// @dev `arweaveTx` carries only a PUBLIC transaction id. Never put secrets on chain.
contract CommitAnchor {
    struct Record {
        address signer;
        uint64 lastGen;
        bytes32 pcdDigest;
        string arweaveTx;
        uint64 updatedAt;
    }

    address public owner;
    mapping(bytes32 => Record) private _records;

    event NodeRegistered(bytes32 indexed nodeId, address indexed signer);
    event NodeSignerUpdated(bytes32 indexed nodeId, address indexed signer);
    event StateCommitted(
        bytes32 indexed nodeId,
        address indexed signer,
        uint64 gen,
        bytes32 pcdDigest,
        string arweaveTx
    );

    error NotOwner();
    error NotNodeSigner(bytes32 nodeId);
    error NodeAlreadyRegistered(bytes32 nodeId);
    error NodeNotRegistered(bytes32 nodeId);
    error StaleGeneration(uint64 offered, uint64 current);
    error EmptyNodeId();
    error ZeroSigner();
    error TxTooLong();

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    constructor() {
        owner = msg.sender;
    }

    /// @notice Register a node id and the only address allowed to commit for it.
    /// @dev Owner-only. A taken nodeId can never be re-registered by anyone:
    ///      rotation is only possible through `updateSigner` (owner-only).
    function registerNode(bytes32 nodeId, address signer) external onlyOwner {
        if (nodeId == bytes32(0)) revert EmptyNodeId();
        if (signer == address(0)) revert ZeroSigner();
        if (_records[nodeId].signer != address(0)) revert NodeAlreadyRegistered(nodeId);
        _records[nodeId].signer = signer;
        emit NodeRegistered(nodeId, signer);
    }

    function updateSigner(bytes32 nodeId, address signer) external onlyOwner {
        if (signer == address(0)) revert ZeroSigner();
        Record storage record = _records[nodeId];
        if (record.signer == address(0)) revert NodeNotRegistered(nodeId);
        record.signer = signer;
        emit NodeSignerUpdated(nodeId, signer);
    }

    /// @notice Commit a strictly newer generation for a registered node.
    function commitState(
        bytes32 nodeId,
        uint64 gen,
        bytes32 pcdDigest,
        string calldata arweaveTx
    ) external {
        Record storage record = _records[nodeId];
        if (record.signer == address(0)) revert NodeNotRegistered(nodeId);
        if (msg.sender != record.signer) revert NotNodeSigner(nodeId);
        if (gen <= record.lastGen) revert StaleGeneration(gen, record.lastGen);
        if (bytes(arweaveTx).length > 128) revert TxTooLong();
        record.lastGen = gen;
        record.pcdDigest = pcdDigest;
        record.arweaveTx = arweaveTx;
        record.updatedAt = uint64(block.timestamp);
        emit StateCommitted(nodeId, msg.sender, gen, pcdDigest, arweaveTx);
    }

    function getRecord(bytes32 nodeId)
        external
        view
        returns (address signer, uint64 lastGen, bytes32 pcdDigest, string memory arweaveTx, uint64 updatedAt)
    {
        Record storage record = _records[nodeId];
        return (record.signer, record.lastGen, record.pcdDigest, record.arweaveTx, record.updatedAt);
    }

    function transferOwnership(address newOwner) external onlyOwner {
        owner = newOwner;
    }
}
