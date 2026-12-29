// Creates one new EVM wallet (Ethereum + L2/EVM-compatible networks).
// The secret is written ONLY to wallet/seed.txt (permissions 600) and is never printed.
import { Wallet } from "ethers";
import fs from "node:fs";
import path from "node:path";

const dir = path.resolve("wallet");
fs.mkdirSync(dir, { recursive: true });

const secretPath = path.join(dir, "seed.txt");
if (fs.existsSync(secretPath)) {
  console.error("Wallet already exists (wallet/seed.txt). Refusing to overwrite.");
  process.exit(1);
}

const wallet = Wallet.createRandom();
const content = [
  "!!! NEVER SHARE THIS FILE. ANYONE WITH IT CAN STEAL ALL FUNDS !!!",
  "Network family: EVM (Ethereum, Arbitrum, Optimism, Base, Polygon, BSC, etc.)",
  "Address: " + wallet.address,
  "Mnemonic: " + wallet.mnemonic.phrase,
  "PrivateKey: " + wallet.privateKey,
  "Created (UTC): " + new Date().toISOString(),
  "",
].join("\n");

fs.writeFileSync(secretPath, content, { mode: 0o600 });
fs.chmodSync(secretPath, 0o600);

fs.writeFileSync(
  path.join(dir, "address.json"),
  JSON.stringify({ address: wallet.address }, null, 2) + "\n"
);

console.log("New EVM wallet address:", wallet.address);
console.log("Secret saved to wallet/seed.txt (mode 600).");
console.log("Back it up offline NOW (write the mnemonic on paper, store it safely).");
