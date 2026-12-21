// Encrypts events.json -> events.enc.json, then deletes events.json.
// Run by GitHub Actions after the calendar sync. Uses only Node built-ins (free, no packages).
import { readFileSync, writeFileSync, unlinkSync, existsSync } from "node:fs";
import { pbkdf2Sync, randomBytes, createCipheriv } from "node:crypto";

const SALT = "lburns2004-echo-calendar-v1"; // must match CAL_SALT in index.html
const ITER = 200000;                         // must match CAL_ITER in index.html
const SRC = "events.json";
const OUT = "events.enc.json";

const pass = process.env.CALENDAR_PASSPHRASE || "";
if (pass.length < 12) {
  console.error("CALENDAR_PASSPHRASE secret is missing or shorter than 12 characters.");
  process.exit(1);
}
if (!existsSync(SRC)) {
  console.log("No events.json found – nothing to encrypt.");
  process.exit(0);
}

const plain = readFileSync(SRC);
JSON.parse(plain.toString("utf8")); // fail loudly if the sync wrote invalid JSON

const key = pbkdf2Sync(pass, SALT, ITER, 32, "sha256");
const iv = randomBytes(12);
const cipher = createCipheriv("aes-256-gcm", key, iv);
const data = Buffer.concat([cipher.update(plain), cipher.final(), cipher.getAuthTag()]);

writeFileSync(OUT, JSON.stringify({ v: 1, iv: iv.toString("base64"), data: data.toString("base64") }));
unlinkSync(SRC);
console.log(`Encrypted ${plain.length} bytes -> ${OUT}; removed ${SRC}.`);
