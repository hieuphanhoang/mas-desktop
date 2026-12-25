// Renders assets/icon.svg into assets/icon.ico (needs Microsoft Edge). Run it only after changing the drawing.
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

const assets = path.join(import.meta.dirname, "../assets");
const svg = fs.readFileSync(path.join(assets, "icon.svg"), "utf8");
const browser = await chromium.launch({ channel: "msedge" });
const images = [];
for (const size of [16, 20, 24, 32, 48, 64, 256]) {
  const page = await browser.newPage({ viewport: { width: size, height: size } });
  await page.setContent(`<style>body{margin:0}svg{display:block;width:${size}px;height:${size}px}</style>${svg}`);
  images.push({ size, png: await page.screenshot({ omitBackground: true }) });
}
await browser.close();

// ICO: a 6-byte header, one 16-byte entry per picture, then the PNG files themselves.
const head = Buffer.alloc(6 + 16 * images.length);
head.writeUInt16LE(1, 2);
head.writeUInt16LE(images.length, 4);
let offset = head.length;
images.forEach(({ size, png }, i) => {
  const at = 6 + 16 * i;
  head.writeUInt8(size % 256, at);
  head.writeUInt8(size % 256, at + 1);
  head.writeUInt16LE(1, at + 4);
  head.writeUInt16LE(32, at + 6);
  head.writeUInt32LE(png.length, at + 8);
  head.writeUInt32LE(offset, at + 12);
  offset += png.length;
});
fs.writeFileSync(path.join(assets, "icon.ico"), Buffer.concat([head, ...images.map((i) => i.png)]));
fs.writeFileSync(process.argv[2] ?? path.join(assets, "..", "work", "icon-256.png"), images.at(-1).png);
console.log(`icon.ico: ${offset} bytes, ${images.length} sizes`);
