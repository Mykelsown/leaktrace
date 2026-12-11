// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC721} from "@openzeppelin/contracts/token/ERC721/ERC721.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";

/// @title LeakTrace
/// @notice Onchain data licensing that makes B2B and ML-training data leaks traceable.
/// A data owner registers a dataset (only its content hash goes onchain). Each partner
/// holds an ERC-721 license. The offchain gateway serves every licensee a uniquely
/// fingerprinted copy and records the hash of that copy here. When a copy leaks, the
/// operator reports it against the license and the account that downloaded it.
contract LeakTrace is ERC721, AccessControl {
    using SafeERC20 for IERC20;

    /// @notice Role held by the backend gateway that serves files and detects leaks.
    bytes32 public constant OPERATOR_ROLE = keccak256("OPERATOR_ROLE");

    struct Dataset {
        address owner;
        bytes32 contentHash;
        string uri;
        uint256 price; // in paymentToken units, 0 means owner-issued licenses only
        uint64 licenseDuration; // seconds a purchased license stays valid
        bool active;
    }

    struct License {
        uint256 datasetId;
        uint64 expiresAt;
        bool revoked;
        string purpose;
    }

    IERC20 public immutable paymentToken;

    uint256 public nextDatasetId = 1;
    uint256 public nextLicenseId = 1;

    mapping(uint256 => Dataset) public datasets;
    mapping(uint256 => License) public licenses;
    /// @notice Address the dataset owner allowed to receive a license transfer.
    mapping(uint256 => address) public approvedTransferTo;
    /// @notice Whether an account has downloaded a copy under a license.
    mapping(uint256 => mapping(address => bool)) public hasAccessed;
    /// @notice Number of leaks reported per license.
    mapping(uint256 => uint256) public leakCount;

    event DatasetRegistered(
        uint256 indexed datasetId,
        address indexed owner,
        bytes32 contentHash,
        string uri,
        uint256 price,
        uint64 licenseDuration
    );
    event LicenseIssued(
        uint256 indexed licenseId,
        uint256 indexed datasetId,
        address indexed licensee,
        uint64 expiresAt,
        string purpose,
        uint256 pricePaid
    );
    event LicenseRevoked(uint256 indexed licenseId, uint256 indexed datasetId);
    event DatasetActiveSet(uint256 indexed datasetId, bool active);
    event TransferApproved(uint256 indexed licenseId, address indexed to);
    event AccessLogged(uint256 indexed licenseId, address indexed accessor, bytes32 fileHash);
    event LeakReported(uint256 indexed licenseId, address indexed accessor, bytes32 evidenceHash, address reporter);

    error NotDatasetOwner();
    error DatasetNotFound();
    error DatasetInactive();
    error NotForSale();
    error InvalidLicense();
    error TransferNotApproved();
    error NoAccessRecord();
    error ZeroDuration();

    constructor(IERC20 paymentToken_, address operator) ERC721("LeakTrace Data License", "LTDL") {
        paymentToken = paymentToken_;
        _grantRole(DEFAULT_ADMIN_ROLE, msg.sender);
        _grantRole(OPERATOR_ROLE, operator);
    }

    // ---------------------------------------------------------------- datasets

    function registerDataset(bytes32 contentHash, string calldata uri, uint256 price, uint64 licenseDuration)
        external
        returns (uint256 datasetId)
    {
        if (licenseDuration == 0) revert ZeroDuration();
        datasetId = nextDatasetId++;
        datasets[datasetId] = Dataset(msg.sender, contentHash, uri, price, licenseDuration, true);
        emit DatasetRegistered(datasetId, msg.sender, contentHash, uri, price, licenseDuration);
    }

    function setDatasetActive(uint256 datasetId, bool active) external onlyDatasetOwner(datasetId) {
        datasets[datasetId].active = active;
        emit DatasetActiveSet(datasetId, active);
    }

    // ---------------------------------------------------------------- licenses

    /// @notice Dataset owner grants a license directly, e.g. to a B2B partner under contract.
    function issueLicense(uint256 datasetId, address licensee, uint64 duration, string calldata purpose)
        external
        onlyDatasetOwner(datasetId)
        returns (uint256)
    {
        if (duration == 0) revert ZeroDuration();
        return _issue(datasetId, licensee, duration, purpose, 0);
    }

    /// @notice Buy a license with the payment token. Caller must approve `price` first.
    function purchaseLicense(uint256 datasetId, string calldata purpose) external returns (uint256) {
        Dataset storage d = _dataset(datasetId);
        if (!d.active) revert DatasetInactive();
        if (d.price == 0) revert NotForSale();
        // Pull payment before minting. _issue uses _mint (no receiver callback).
        paymentToken.safeTransferFrom(msg.sender, d.owner, d.price);
        return _issue(datasetId, msg.sender, d.licenseDuration, purpose, d.price);
    }

    function revokeLicense(uint256 licenseId) external onlyDatasetOwner(_licenseDataset(licenseId)) {
        licenses[licenseId].revoked = true;
        delete approvedTransferTo[licenseId];
        emit LicenseRevoked(licenseId, licenses[licenseId].datasetId);
    }

    /// @notice A resold license is itself a leak, so transfers need the dataset owner's consent.
    function approveLicenseTransfer(uint256 licenseId, address to)
        external
        onlyDatasetOwner(_licenseDataset(licenseId))
    {
        approvedTransferTo[licenseId] = to;
        emit TransferApproved(licenseId, to);
    }

    function isValid(uint256 licenseId) public view returns (bool) {
        if (_ownerOf(licenseId) == address(0)) return false;
        License storage l = licenses[licenseId];
        return !l.revoked && block.timestamp < l.expiresAt;
    }

    // ---------------------------------------------------------------- operator

    /// @notice Gateway records that `accessor` downloaded the fingerprinted copy with `fileHash`.
    function logAccess(uint256 licenseId, address accessor, bytes32 fileHash) external onlyRole(OPERATOR_ROLE) {
        if (!isValid(licenseId) || ownerOf(licenseId) != accessor) revert InvalidLicense();
        hasAccessed[licenseId][accessor] = true;
        emit AccessLogged(licenseId, accessor, fileHash);
    }

    /// @notice Gateway reports a leaked copy traced to `accessor` under `licenseId`.
    /// Attribution uses the access record, not the current owner, so a license
    /// transferred after a download still points at whoever downloaded the copy.
    function reportLeak(uint256 licenseId, address accessor, bytes32 evidenceHash) external onlyRole(OPERATOR_ROLE) {
        if (!hasAccessed[licenseId][accessor]) revert NoAccessRecord();
        leakCount[licenseId] += 1;
        emit LeakReported(licenseId, accessor, evidenceHash, msg.sender);
    }

    // ---------------------------------------------------------------- internals

    function _issue(uint256 datasetId, address licensee, uint64 duration, string calldata purpose, uint256 paid)
        internal
        returns (uint256 licenseId)
    {
        licenseId = nextLicenseId++;
        // casting to 'uint64' is safe because block timestamps fit in uint64 for billions of years
        // forge-lint: disable-next-line(unsafe-typecast)
        uint64 expiresAt = uint64(block.timestamp) + duration;
        licenses[licenseId] = License(datasetId, expiresAt, false, purpose);
        // _mint, not _safeMint: no receiver callback, so no reentrancy after payment is pulled.
        // forge-lint: disable-next-line(unsafe-oz-erc721-mint)
        _mint(licensee, licenseId);
        emit LicenseIssued(licenseId, datasetId, licensee, expiresAt, purpose, paid);
    }

    /// @dev Gate every owner-to-owner transfer on the dataset owner's approval.
    function _update(address to, uint256 tokenId, address auth) internal override returns (address from) {
        from = _ownerOf(tokenId);
        if (from != address(0) && to != address(0)) {
            if (licenses[tokenId].revoked || approvedTransferTo[tokenId] != to) revert TransferNotApproved();
            delete approvedTransferTo[tokenId];
        }
        return super._update(to, tokenId, auth);
    }

    function _dataset(uint256 datasetId) internal view returns (Dataset storage d) {
        d = datasets[datasetId];
        if (d.owner == address(0)) revert DatasetNotFound();
    }

    function _licenseDataset(uint256 licenseId) internal view returns (uint256) {
        if (_ownerOf(licenseId) == address(0)) revert InvalidLicense();
        return licenses[licenseId].datasetId;
    }

    modifier onlyDatasetOwner(uint256 datasetId) {
        if (_dataset(datasetId).owner != msg.sender) revert NotDatasetOwner();
        _;
    }

    function supportsInterface(bytes4 interfaceId) public view override(ERC721, AccessControl) returns (bool) {
        return super.supportsInterface(interfaceId);
    }
}
