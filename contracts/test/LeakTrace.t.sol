// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IERC20Errors, IERC721Errors} from "@openzeppelin/contracts/interfaces/draft-IERC6093.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {LeakTrace} from "../src/LeakTrace.sol";
import {MockUSDC} from "./mocks/MockUSDC.sol";

contract LeakTraceTest is Test {
    LeakTrace lt;
    MockUSDC usdc;

    address dataOwner = makeAddr("dataOwner");
    address operator = makeAddr("operator");
    address partner = makeAddr("partner");
    address buyer2 = makeAddr("buyer2");
    address stranger = makeAddr("stranger");

    bytes32 constant CONTENT = keccak256("customers.csv");
    uint256 constant PRICE = 25e6; // 25 USDC
    uint64 constant DURATION = 30 days;

    uint256 datasetId;

    function setUp() public {
        usdc = new MockUSDC();
        lt = new LeakTrace(usdc, operator);
        vm.prank(dataOwner);
        datasetId = lt.registerDataset(CONTENT, "ipfs://meta", PRICE, DURATION);
        usdc.mint(partner, 1_000e6);
        usdc.mint(buyer2, 1_000e6);
    }

    function _buy(address who) internal returns (uint256 id) {
        vm.startPrank(who);
        usdc.approve(address(lt), PRICE);
        id = lt.purchaseLicense(datasetId, "model training");
        vm.stopPrank();
    }

    // ------------------------------------------------------------ datasets

    function test_registerDataset_storesFields() public view {
        (address owner, bytes32 hash, string memory uri, uint256 price, uint64 dur, bool active) =
            lt.datasets(datasetId);
        assertEq(owner, dataOwner);
        assertEq(hash, CONTENT);
        assertEq(uri, "ipfs://meta");
        assertEq(price, PRICE);
        assertEq(dur, DURATION);
        assertTrue(active);
    }

    function test_registerDataset_zeroDurationReverts() public {
        vm.expectRevert(LeakTrace.ZeroDuration.selector);
        lt.registerDataset(CONTENT, "", PRICE, 0);
    }

    // ------------------------------------------------------------ purchase (ERC-20)

    function test_purchase_paysOwnerAndMintsValidLicense() public {
        uint256 before = usdc.balanceOf(dataOwner);
        uint256 id = _buy(partner);
        assertEq(usdc.balanceOf(dataOwner) - before, PRICE);
        assertEq(lt.ownerOf(id), partner);
        assertTrue(lt.isValid(id));
    }

    function test_purchase_withoutApprovalReverts() public {
        vm.prank(partner);
        vm.expectRevert(abi.encodeWithSelector(IERC20Errors.ERC20InsufficientAllowance.selector, address(lt), 0, PRICE));
        lt.purchaseLicense(datasetId, "x");
    }

    function test_purchase_inactiveDatasetReverts() public {
        vm.prank(dataOwner);
        lt.setDatasetActive(datasetId, false);
        vm.prank(partner);
        vm.expectRevert(LeakTrace.DatasetInactive.selector);
        lt.purchaseLicense(datasetId, "x");
    }

    function test_purchase_freeDatasetNotForSale() public {
        vm.prank(dataOwner);
        uint256 free = lt.registerDataset(CONTENT, "", 0, DURATION);
        vm.prank(partner);
        vm.expectRevert(LeakTrace.NotForSale.selector);
        lt.purchaseLicense(free, "x");
    }

    // ------------------------------------------------------------ issue / revoke / expiry

    function test_issue_onlyDatasetOwner() public {
        vm.prank(stranger);
        vm.expectRevert(LeakTrace.NotDatasetOwner.selector);
        lt.issueLicense(datasetId, partner, DURATION, "b2b");

        vm.prank(dataOwner);
        uint256 id = lt.issueLicense(datasetId, partner, DURATION, "b2b");
        assertEq(lt.ownerOf(id), partner);
    }

    function test_expiry_makesLicenseInvalid() public {
        uint256 id = _buy(partner);
        vm.warp(block.timestamp + DURATION);
        assertFalse(lt.isValid(id));
    }

    function test_revoke_onlyOwner_andInvalidates() public {
        uint256 id = _buy(partner);
        vm.prank(stranger);
        vm.expectRevert(LeakTrace.NotDatasetOwner.selector);
        lt.revokeLicense(id);

        vm.prank(dataOwner);
        lt.revokeLicense(id);
        assertFalse(lt.isValid(id));
    }

    // ------------------------------------------------------------ transfers (ERC-721)

    function test_transfer_withoutOwnerApprovalReverts() public {
        uint256 id = _buy(partner);
        vm.prank(partner);
        vm.expectRevert(LeakTrace.TransferNotApproved.selector);
        lt.transferFrom(partner, buyer2, id);
    }

    function test_transfer_withApprovalSucceedsOnceAndClears() public {
        uint256 id = _buy(partner);
        vm.prank(dataOwner);
        lt.approveLicenseTransfer(id, buyer2);

        vm.prank(partner);
        lt.transferFrom(partner, buyer2, id);
        assertEq(lt.ownerOf(id), buyer2);
        assertEq(lt.approvedTransferTo(id), address(0));

        // Approval was single-use: buyer2 cannot pass it on.
        vm.prank(buyer2);
        vm.expectRevert(LeakTrace.TransferNotApproved.selector);
        lt.transferFrom(buyer2, stranger, id);
    }

    function test_transfer_stillNeedsERC721Auth() public {
        uint256 id = _buy(partner);
        vm.prank(dataOwner);
        lt.approveLicenseTransfer(id, buyer2);
        // Dataset owner approval alone does not let a stranger move the token.
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(IERC721Errors.ERC721InsufficientApproval.selector, stranger, id));
        lt.transferFrom(partner, buyer2, id);
    }

    function test_transfer_revokedLicenseCannotMove() public {
        uint256 id = _buy(partner);
        vm.startPrank(dataOwner);
        lt.approveLicenseTransfer(id, buyer2);
        lt.revokeLicense(id);
        vm.stopPrank();
        vm.prank(partner);
        vm.expectRevert(LeakTrace.TransferNotApproved.selector);
        lt.transferFrom(partner, buyer2, id);
    }

    // ------------------------------------------------------------ access + leaks

    function test_logAccess_onlyOperator() public {
        uint256 id = _buy(partner);
        bytes32 role = lt.OPERATOR_ROLE();
        vm.prank(stranger);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, stranger, role)
        );
        lt.logAccess(id, partner, bytes32("f"));
    }

    function test_logAccess_rejectsNonHolderAndInvalid() public {
        uint256 id = _buy(partner);
        vm.startPrank(operator);
        vm.expectRevert(LeakTrace.InvalidLicense.selector);
        lt.logAccess(id, stranger, bytes32("f"));

        vm.warp(block.timestamp + DURATION);
        vm.expectRevert(LeakTrace.InvalidLicense.selector);
        lt.logAccess(id, partner, bytes32("f"));
        vm.stopPrank();
    }

    function test_reportLeak_requiresAccessRecord() public {
        uint256 id = _buy(partner);
        vm.prank(operator);
        vm.expectRevert(LeakTrace.NoAccessRecord.selector);
        lt.reportLeak(id, partner, bytes32("e"));
    }

    function test_reportLeak_emitsAndCounts() public {
        uint256 id = _buy(partner);
        vm.startPrank(operator);
        lt.logAccess(id, partner, bytes32("file"));
        vm.expectEmit(true, true, false, true);
        emit LeakTrace.LeakReported(id, partner, bytes32("evidence"), operator);
        lt.reportLeak(id, partner, bytes32("evidence"));
        vm.stopPrank();
        assertEq(lt.leakCount(id), 1);
    }

    /// The case that matters: partner downloads, then the license is moved to someone
    /// else. A leak of partner's copy must still be attributable to partner.
    function test_reportLeak_afterTransfer_stillBlamesDownloader() public {
        uint256 id = _buy(partner);
        vm.prank(operator);
        lt.logAccess(id, partner, bytes32("partner-copy"));

        vm.prank(dataOwner);
        lt.approveLicenseTransfer(id, buyer2);
        vm.prank(partner);
        lt.transferFrom(partner, buyer2, id);
        assertEq(lt.ownerOf(id), buyer2);

        vm.prank(operator);
        lt.reportLeak(id, partner, bytes32("evidence"));
        assertEq(lt.leakCount(id), 1);

        // buyer2 never downloaded, so it cannot be blamed.
        vm.prank(operator);
        vm.expectRevert(LeakTrace.NoAccessRecord.selector);
        lt.reportLeak(id, buyer2, bytes32("evidence"));
    }

    function testFuzz_purchase_anyPrice(uint96 price) public {
        vm.assume(price > 0);
        vm.prank(dataOwner);
        uint256 ds = lt.registerDataset(CONTENT, "", price, DURATION);
        usdc.mint(stranger, price);
        vm.startPrank(stranger);
        usdc.approve(address(lt), price);
        uint256 id = lt.purchaseLicense(ds, "fuzz");
        vm.stopPrank();
        assertEq(lt.ownerOf(id), stranger);
        assertEq(usdc.balanceOf(stranger), 0);
    }
}
