// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {LeakTrace} from "../src/LeakTrace.sol";
import {MockUSDC} from "../test/mocks/MockUSDC.sol";

/// @notice Deploys LeakTrace.
/// Env:
///   PRIVATE_KEY       deployer key (testnet-only wallet)
///   OPERATOR_ADDRESS  backend gateway address that gets OPERATOR_ROLE
///   USDC_ADDRESS      payment token. Leave unset on a local anvil chain to deploy MockUSDC.
contract Deploy is Script {
    function run() external {
        uint256 pk = vm.envUint("PRIVATE_KEY");
        address operator = vm.envAddress("OPERATOR_ADDRESS");
        address usdc = vm.envOr("USDC_ADDRESS", address(0));

        vm.startBroadcast(pk);
        if (usdc == address(0)) {
            require(block.chainid == 31337, "USDC_ADDRESS required off local chain");
            MockUSDC mock = new MockUSDC();
            mock.mint(vm.addr(pk), 1_000_000e6);
            usdc = address(mock);
            console.log("MockUSDC:", usdc);
        }
        LeakTrace lt = new LeakTrace(IERC20(usdc), operator);
        vm.stopBroadcast();

        console.log("LeakTrace:", address(lt));
        console.log("USDC:", usdc);
        console.log("Operator:", operator);
    }
}
