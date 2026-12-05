// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title AuditRegistry — registre on-chain d'empreintes d'audit DeepTradeSim
/// @notice Ne stocke JAMAIS de données financières : uniquement des empreintes SHA-256 (bytes32) de rapports / configurations / têtes de chaîne.
/// @dev    Accès : `owner` gère les `registrars` ; seuls les registrars écrivent. Lecture publique. Aucune fonction ne manipule de fonds (non payable).
///         Les hash sont ceux calculés par src/blockchain/hashing.py (SHA-256), donc vérifiables hors chaîne.
contract AuditRegistry {
    struct Record {
        address registrar;
        uint64  timestamp;
        string  experimentId;
        string  kind;           // "backtesting_report", "strategy_config", "performance_metrics", ...
    }
    struct Anchor { uint256 height; bytes32 headHash; uint64 timestamp; address registrar; }

    address public owner;
    mapping(address => bool) public isRegistrar;
    mapping(bytes32 => Record) private _records;
    mapping(bytes32 => bool)   private _exists;
    mapping(string  => bool)   private _experiments;
    Anchor[] private _anchors;

    event RegistrarSet(address indexed registrar, bool allowed);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event ReportRegistered(bytes32 indexed reportHash, string experimentId, string kind, address indexed registrar);
    event ExperimentRegistered(string experimentId, bytes32 indexed configHash, address indexed registrar);
    event ChainAnchored(uint256 indexed height, bytes32 headHash, address indexed registrar);

    error NotOwner();
    error NotRegistrar();
    error AlreadyRegistered(bytes32 hash);
    error ZeroHash();
    error EmptyString();
    error ZeroAddress();
    error ExperimentExists();
    error AnchorNotIncreasing();

    modifier onlyOwner()     { if (msg.sender != owner) revert NotOwner(); _; }
    modifier onlyRegistrar() { if (!isRegistrar[msg.sender]) revert NotRegistrar(); _; }

    constructor() { owner = msg.sender; isRegistrar[msg.sender] = true; emit RegistrarSet(msg.sender, true); }

    function setRegistrar(address who, bool allowed) external onlyOwner {
        if (who == address(0)) revert ZeroAddress();
        isRegistrar[who] = allowed; emit RegistrarSet(who, allowed);
    }

    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert ZeroAddress();
        emit OwnershipTransferred(owner, newOwner); owner = newOwner;
    }

    /// @notice Enregistre l'empreinte d'un rapport (immuable : un même hash ne peut être enregistré qu'une fois).
    function registerReport(bytes32 reportHash, string calldata experimentId, string calldata kind) external onlyRegistrar {
        if (reportHash == bytes32(0)) revert ZeroHash();
        if (bytes(experimentId).length == 0 || bytes(kind).length == 0) revert EmptyString();
        if (_exists[reportHash]) revert AlreadyRegistered(reportHash);
        _exists[reportHash] = true;
        _records[reportHash] = Record(msg.sender, uint64(block.timestamp), experimentId, kind);
        emit ReportRegistered(reportHash, experimentId, kind, msg.sender);
    }

    /// @notice Enregistre l'identifiant d'une expérience avec le hash de sa configuration.
    function registerExperiment(string calldata experimentId, bytes32 configHash) external onlyRegistrar {
        if (bytes(experimentId).length == 0) revert EmptyString();
        if (configHash == bytes32(0)) revert ZeroHash();
        if (_experiments[experimentId]) revert ExperimentExists();
        _experiments[experimentId] = true;
        emit ExperimentRegistered(experimentId, configHash, msg.sender);
        if (!_exists[configHash]) {
            _exists[configHash] = true;
            _records[configHash] = Record(msg.sender, uint64(block.timestamp), experimentId, "strategy_config");
            emit ReportRegistered(configHash, experimentId, "strategy_config", msg.sender);
        }
    }

    /// @notice Ancre la tête de la blockchain DeepTradeSim (hauteur strictement croissante).
    function anchorChainHead(uint256 height, bytes32 headHash) external onlyRegistrar {
        if (headHash == bytes32(0)) revert ZeroHash();
        if (_anchors.length > 0 && height <= _anchors[_anchors.length - 1].height) revert AnchorNotIncreasing();
        _anchors.push(Anchor(height, headHash, uint64(block.timestamp), msg.sender));
        emit ChainAnchored(height, headHash, msg.sender);
    }

    /// @notice Vérifie un événement/rapport par son empreinte.
    function verifyReport(bytes32 reportHash) external view returns (bool exists, address registrar, uint64 timestamp, string memory experimentId, string memory kind) {
        Record storage r = _records[reportHash];
        return (_exists[reportHash], r.registrar, r.timestamp, r.experimentId, r.kind);
    }

    function isExperimentRegistered(string calldata experimentId) external view returns (bool) { return _experiments[experimentId]; }
    function anchorCount() external view returns (uint256) { return _anchors.length; }
    function latestAnchor() external view returns (uint256 height, bytes32 headHash, uint64 timestamp) {
        Anchor storage a = _anchors[_anchors.length - 1]; return (a.height, a.headHash, a.timestamp);
    }
}
