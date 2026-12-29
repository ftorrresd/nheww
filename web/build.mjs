// Builds the web app into the files the Python program serves: src/nheww/web/static, or the
// folder given. Every file has its content's hash in its name, but the three with a fixed address:
// index.html, the manifest and the service worker.
//
// Next to each file of text is a smaller one of the same, compressed (".br"), which is what goes to the
// phones: made here once, as small as it gets, so that the program has nothing to compress.
import { build } from "esbuild";
import { createHash } from "node:crypto";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { brotliCompressSync } from "node:zlib";

const here = path.dirname(fileURLToPath(import.meta.url));
const out = path.resolve(process.argv[2] ?? path.join(here, "../src/nheww/web/static"));

const TARGET = ["es2022", "safari16.4", "chrome111", "firefox114"];
// "none" when the service worker itself is broken: see docs/DESIGN.md, "The app on a device".
const WORKER = process.env.WORKER ?? "sw";
const ICONS = ["icon-192", "icon-512", "maskable-192", "maskable-512", "iphone-180", "badge-96"]; // `make icons`

await rm(out, { recursive: true, force: true });
const files = {
  absWorkingDir: here,
  outdir: out,
  entryNames: "assets/[name]-[hash]",
  bundle: true,
  minify: true,
  target: TARGET,
  metafile: true,
  logLevel: "warning",
};
const app = await build({
  ...files,
  entryPoints: {
    app: "src/main.tsx",
    samples: "src/samples.ts", // the browser loads it by itself (src/recorder.ts)
    icon: "../assets/logo/app-icon.svg",
    ...Object.fromEntries(ICONS.map((name) => [name, `icons/${name}.png`])),
  },
  assetNames: "assets/[name]-[hash]",
  publicPath: "/",
  format: "esm",
  loader: { ".woff2": "file", ".svg": "copy", ".png": "copy" },
});
// What runs before the page is drawn cannot be a module: the browser does not wait for those.
const early = await build({ ...files, entryPoints: { early: "src/early.ts" }, format: "iife" });

const built = Object.keys({ ...app.metafile.outputs, ...early.metafile.outputs }).map(
  (file) => "/" + path.relative(out, path.resolve(here, file)).split(path.sep).join("/"),
);
const named = (name, extension) =>
  built.filter(
    (f) => f.replace(/-[A-Z0-9]{8}\.\w+$/, "") === `/assets/${name}` && f.endsWith(`.${extension}`),
  );
/** The text of a file of web/, with the addresses of the files it asks for as %name.extension%. */
async function filled(file) {
  const asked = [];
  const text = (await readFile(path.join(here, file), "utf8")).replace(
    /%([\w-]+)\.(\w+)%/g,
    (_, name, extension) => {
      const found = named(name, extension);
      if (found.length !== 1) throw new Error(`${file} asks for ${name}.${extension}: ${found}`);
      asked.push(found[0]);
      return found[0];
    },
  );
  return { text, asked };
}

const page = await filled("index.html");
await mkdir(out, { recursive: true });
await writeFile(path.join(out, "index.html"), page.text);
await writeFile(path.join(out, "manifest.webmanifest"), (await filled("manifest.json")).text);

// The service worker keeps the page and the files it asks for (the icon of the Home Screen is the
// system's to keep). Its version changes when they do, or when it does.
const worker = await build({
  absWorkingDir: here,
  entryPoints: [`worker/${WORKER}.ts`],
  bundle: true,
  minify: true,
  format: "iife",
  target: TARGET,
  define: {
    VERSION: JSON.stringify("%version%-%served%"),
    FILES: JSON.stringify(page.asked.filter((file) => !file.endsWith(".png"))),
    ICON: JSON.stringify(named("icon-192", "png")[0]),
    BADGE: JSON.stringify(named("badge-96", "png")[0]),
  },
  write: false,
  logLevel: "warning",
});
for (const file of built.filter((name) => /\.(js|css|svg)$/.test(name))) {
  const at = path.join(out, file);
  await writeFile(`${at}.br`, brotliCompressSync(await readFile(at)));
}

const code = worker.outputFiles[0].text;
const version = createHash("sha256").update(code).update(page.text).digest("hex").slice(0, 12);
await writeFile(path.join(out, "sw.js"), code.replace("%version%", version));
console.log(`${built.length + 3} files in ${out}`);
