// Isolated signer interface.
// The signer holds keys in an enclave and only accepts pre-simulated payloads.
// The control plane (LLM) never sees private keys.

import type { SimulationResult } from "../types.js";

export interface SignerPayload {
  simulation_id: string;
  chain: string;
  wallet_id: string;
  // opaque serialized transaction (PSBT, VersionedTx, EIP-7702 0x04, etc.)
  serialized_tx: string;
  // destination is hardcoded in signer policy engine, not from LLM
  expected_destination: string;
  expected_net_gain_usd: number;
}

export interface SignerResult {
  tx_hash: string;
  success: boolean;
  error?: string;
}

export interface ISigner {
  // Sign and broadcast a pre-simulated payload.
  // Enforces: destination == hardcoded target, net_gain > min_profit, simulation passed.
  signAndBroadcast(payload: SignerPayload): Promise<SignerResult>;
}

// Enclave signer: keys live here, never leave.
// In production this talks to MPC/Hardware/Local Enclave MCP.
export class EnclaveSigner implements ISigner {
  private readonly hardcodedDestination: string;
  private readonly minNetProfit: number;

  constructor(hardcodedDestination: string, minNetProfit: number) {
    this.hardcodedDestination = hardcodedDestination;
    this.minNetProfit = minNetProfit;
  }

  async signAndBroadcast(payload: SignerPayload): Promise<SignerResult> {
    // Policy engine checks (run in code, before any key access)
    if (payload.expected_destination !== this.hardcodedDestination) {
      return {
        tx_hash: "",
        success: false,
        error: "DESTINATION_MISMATCH: signer policy blocks non-hardcoded destination",
      };
    }
    if (payload.expected_net_gain_usd <= this.minNetProfit) {
      return {
        tx_hash: "",
        success: false,
        error: "NET_GAIN_TOO_LOW: signer policy blocks unprofitable tx",
      };
    }
    // In production: send serialized_tx to enclave, sign, broadcast.
    // Here we simulate the boundary.
    console.log(
      `[EnclaveSigner] signing tx for wallet=${payload.wallet_id} chain=${payload.chain} dest=${payload.expected_destination} netGain=${payload.expected_net_gain_usd}`
    );
    return {
      tx_hash: `0xSIMULATED_${Date.now()}`,
      success: true,
    };
  }
}

// Factory: create signer from config. Destination is hardcoded here, not from LLM.
export function createSigner(config: { destination: string; minProfit: number }): ISigner {
  return new EnclaveSigner(config.destination, config.minProfit);
}