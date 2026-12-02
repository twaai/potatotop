// Runs the in-browser scanner's parser + safety check (extracted from web/scanner.html) under Node.
// Usage: node tests/test_web_scanner.mjs web/scanner.html tests/_fixtures   (run tests/test_safety.py first)
import fs from "node:fs";
import path from "node:path";

const html = fs.readFileSync(process.argv[2], "utf8");
const afterStart = html.split("// ==PARSER START==")[1];
const code = afterStart.slice(afterStart.indexOf("\n") + 1).split("// ==PARSER END==")[0];
const api = new Function(code + "\nreturn { parseGGUF, safetyCheck, describe };")();

const expect = { "qwen35-2b": "clean", "minicpm5-2b": "clean", "01-clean": "clean", "02-qwen-like": "clean", "03-power": "danger",
  "04-ssti": "danger", "05-hidden-exe": "danger", "06-hidden-data": "danger", "07-hidden-instr": "warning", "08-alt-key": "danger", "timdedid": "danger" };
const files = process.argv.slice(3).flatMap((p) => fs.statSync(p).isDirectory() ? fs.readdirSync(p).map((f) => path.join(p, f)) : [p]);
let ok = 0, n = 0;
for (const f of files) {
  const size = fs.statSync(f).size, fd = fs.openSync(f, "r");
  const readRange = async (start, len) => { const b = Buffer.alloc(len); const got = fs.readSync(fd, b, 0, len, start); return new Uint8Array(b.buffer, b.byteOffset, got); };
  const t0 = Date.now();
  try {
    const info = await api.parseGGUF(readRange, size);
    let tail = null;
    if (info.dataEnd != null && size - info.dataEnd > 64) tail = await readRange(info.dataEnd, 4096);
    const s = api.safetyCheck(info, size, tail, path.basename(f) + " " + (info.kv["general.name"] || ""));
    const d = api.describe(info, size, path.basename(f), 16);
    const want = Object.entries(expect).find(([k]) => f.includes(k))?.[1];
    n++; ok += s.verdict === want;
    console.log(`${s.verdict === want ? "PASS" : "FAIL"} ${s.verdict.padEnd(8)} (want ${want}) ${path.basename(f)} | ${d.name} ${d.quant} | extra bytes after data: ${info.dataEnd == null ? "?" : size - info.dataEnd} | ${Date.now() - t0} ms`);
    for (const [l, t] of s.findings) console.log(`      [${l}] ${t}`);
  } catch (e) { n++; console.log(`ERROR ${path.basename(f)}: ${e.message}`); }
  fs.closeSync(fd);
}
console.log(`${ok}/${n} correct`);
process.exit(ok === n ? 0 : 1);
