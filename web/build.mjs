// Builds the web app into the files the Python program serves: src/nheww/web/static, or the
// folder given. Every file but index.html has its content's hash in its name.
import { build } from "esbuild";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const out = path.resolve(process.argv[2] ?? path.join(here, "../src/nheww/web/static"));

await rm(out, { recursive: true, force: true });
const { metafile } = await build({
  absWorkingDir: here,
  entryPoints: { app: "src/main.tsx", icon: "../assets/logo/nheww-mark.svg" },
  outdir: out,
  entryNames: "assets/[name]-[hash]",
  assetNames: "assets/[name]-[hash]",
  publicPath: "/",
  bundle: true,
  minify: true,
  format: "esm",
  target: ["es2022", "safari16.4", "chrome111", "firefox114"],
  loader: { ".woff2": "file", ".svg": "copy" },
  metafile: true,
  logLevel: "warning",
});

const built = Object.keys(metafile.outputs).map(
  (file) => "/" + path.relative(out, path.resolve(here, file)).split(path.sep).join("/"),
);
const page = await readFile(path.join(here, "index.html"), "utf8");
await mkdir(out, { recursive: true });
await writeFile(
  path.join(out, "index.html"),
  page.replace(/%(\w+)\.(\w+)%/g, (_, name, extension) => {
    const found = built.filter((f) => f.startsWith(`/assets/${name}-`) && f.endsWith(`.${extension}`));
    if (found.length !== 1) throw new Error(`index.html asks for ${name}.${extension}: ${found}`);
    return found[0];
  }),
);
console.log(`${built.length + 1} files in ${out}`);
