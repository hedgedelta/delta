// Makes ../page.html: everything in one file, so that the page needs nothing from the internet.
import { build } from "esbuild";
import { compile, optimize } from "@tailwindcss/node";
import { Scanner } from "@tailwindcss/oxide";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url)), src = path.join(here, "src");
const js = (await build({ entryPoints: [path.join(src, "main.jsx")], bundle: true, minify: true, write: false, format: "iife", target: "es2022", jsx: "automatic", define: { "process.env.NODE_ENV": '"production"' }, loader: { ".webp": "dataurl" }, legalComments: "eof", charset: "utf8" })).outputFiles[0].text;
const tw = await compile(await readFile(path.join(src, "app.css"), "utf8"), { base: here, onDependency() {} });
const fonts = Object.fromEntries(await Promise.all(["archivo", "jetbrains-mono"].map(async n => [n, (await readFile(path.join(src, `fonts/${n}.woff2`))).toString("base64")])));
const css = optimize(tw.build(new Scanner({ sources: [{ base: src, pattern: "**/*", negated: false }] }).scan()), { minify: true }).code.replace(/url\("?fonts\/([\w-]+)\.woff2"?\)/g, (_, n) => `url(data:font/woff2;base64,${fonts[n]})`);
await writeFile(path.join(here, "..", "page.html"), `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>HedgeDelta Research</title>
<style>${css}</style>
</head>
<body>
<div id="app"></div>
<script>${js.replaceAll("</script", "<\\/script")}</script>
</body>
</html>
`);
console.log(`page.html: ${Math.round((js.length + css.length) / 1024)} KB`);
