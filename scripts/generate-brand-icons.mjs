import fs from "fs";
import path from "path";
import sharp from "sharp";

const src = "apps/web/public/logo.png";
const { data, info } = await sharp(src).ensureAlpha().raw().toBuffer({ resolveWithObject: true });

for (let i = 0; i < data.length; i += 4) {
  const r = data[i];
  const g = data[i + 1];
  const b = data[i + 2];
  // Treat near-black studio background as transparent.
  if (r < 28 && g < 28 && b < 28) {
    data[i + 3] = 0;
  }
}

const transparent = await sharp(data, { raw: info }).png().toBuffer();
const webPublic = "apps/web/public";
const webApp = "apps/web/src/app";
const extIcons = "apps/extension/public/icons";
fs.mkdirSync(extIcons, { recursive: true });

const square = (size) =>
  sharp(transparent)
    .resize(size, size, {
      fit: "contain",
      background: { r: 0, g: 0, b: 0, alpha: 0 },
    })
    .png();

await sharp(transparent).png().toFile(path.join(webPublic, "logo.png"));
await sharp(transparent)
  .resize(256, 256, {
    fit: "contain",
    background: { r: 0, g: 0, b: 0, alpha: 0 },
  })
  .png()
  .toFile(path.join(webPublic, "logo-mark.png"));
await square(32).toFile(path.join(webPublic, "favicon-32.png"));
await square(180).toFile(path.join(webPublic, "apple-touch-icon.png"));
await square(32).toFile(path.join(webApp, "icon.png"));
await square(180).toFile(path.join(webApp, "apple-icon.png"));

for (const size of [16, 32, 48, 128]) {
  await square(size).toFile(path.join(extIcons, `icon-${size}.png`));
}

console.log(`icons generated from ${info.width}x${info.height}`);
