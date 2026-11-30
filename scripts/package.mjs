import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, "..");

const PLUGIN_SLUG = "decky-sync";
const REQUIRED_FILES = [
  "plugin.json",
  "package.json",
  "main.py",
  "dist/index.js",
  "README.md",
  "LICENSE",
];

function copyPythonModuleTree(srcDir, destDir) {
  if (!fs.existsSync(srcDir)) {
    throw new Error(`Missing required backend directory: ${srcDir}`);
  }
  fs.mkdirSync(destDir, { recursive: true });
  for (const entry of fs.readdirSync(srcDir, { withFileTypes: true })) {
    if (entry.name === "__pycache__" || entry.name.endsWith(".pyc") || entry.name.endsWith(".pyo")) {
      continue;
    }
    const srcPath = path.join(srcDir, entry.name);
    const destPath = path.join(destDir, entry.name);
    if (entry.isDirectory()) {
      copyPythonModuleTree(srcPath, destPath);
    } else if (entry.isFile() && entry.name.endsWith(".py")) {
      fs.copyFileSync(srcPath, destPath);
    }
  }
}

for (const relPath of REQUIRED_FILES) {
  const fullPath = path.join(projectRoot, relPath);
  if (!fs.existsSync(fullPath)) {
    throw new Error(`Missing required build artifact: ${relPath}. Run "npm run build" first.`);
  }
}

const buildDir = path.join(projectRoot, "build");
const stageRoot = path.join(buildDir, "_stage");
const pluginStageDir = path.join(stageRoot, PLUGIN_SLUG);
const zipPath = path.join(buildDir, `${PLUGIN_SLUG}.zip`);

fs.rmSync(stageRoot, { recursive: true, force: true });
fs.mkdirSync(pluginStageDir, { recursive: true });
if (fs.existsSync(zipPath)) {
  fs.rmSync(zipPath, { force: true });
}

for (const relPath of REQUIRED_FILES) {
  const src = path.join(projectRoot, relPath);
  const dest = path.join(pluginStageDir, relPath);
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.copyFileSync(src, dest);
}

copyPythonModuleTree(path.join(projectRoot, "py_modules"), path.join(pluginStageDir, "py_modules"));

if (process.platform === "win32") {
  // Build zip using .NET ZipFile with forward-slash entry paths so SteamOS/Linux unzip extracts cleanly
  const psScript = `
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$stageRoot = '${stageRoot.replace(/'/g, "''")}'
$zipPath = '${zipPath.replace(/'/g, "''")}'
$zip = [System.IO.Compression.ZipFile]::Open($zipPath, [System.IO.Compression.ZipArchiveMode]::Create)
try {
  Get-ChildItem -Path $stageRoot -Recurse -File | ForEach-Object {
    $rel = $_.FullName.Substring($stageRoot.Length).TrimStart('\\', '/') -replace '\\\\', '/'
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $_.FullName, $rel, [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
  }
} finally {
  $zip.Dispose()
}
`;
  execFileSync("powershell.exe", ["-NoProfile", "-Command", psScript], {
    stdio: "inherit",
  });
} else {
  execFileSync("zip", ["-r", zipPath, PLUGIN_SLUG], {
    cwd: stageRoot,
    stdio: "inherit",
  });
}

fs.rmSync(stageRoot, { recursive: true, force: true });
console.log(`Packaged Decky plugin to: ${zipPath}`);
