#!/usr/bin/env bun
import { createHash, randomUUID } from "node:crypto"
import {
  copyFile,
  lstat,
  mkdir,
  open,
  readFile,
  readdir,
  realpath,
  rename,
  rm,
  stat,
} from "node:fs/promises"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"

const PROJECT_ROOT = fileURLToPath(new URL("..", import.meta.url))
const CORE_TEMPLATE = join(PROJECT_ROOT, "src/clipboard-termux.ts")
const ADAPTER_TEMPLATE = join(PROJECT_ROOT, "src/opencode/2.3.2/clipboard.ts")
const TEST_TEMPLATE = join(PROJECT_ROOT, "src/opencode/2.3.2/clipboard-termux.test.template.ts")
const PRISTINE_ADAPTER_SHA256 = "10940dac3f0983f46078406fe21ba9f01dc054e64ebc059d3151ab19717e3039"
const SUPPORTED_VERSION = "2.3.2"
const STATE_DIRECTORY = ".opencode-termux-clipboard"
const ADAPTER_RELATIVE = "packages/tui/src/clipboard.ts"
const CORE_RELATIVE = "packages/tui/src/clipboard-termux.ts"
const TEST_RELATIVE = "packages/tui/test/clipboard-termux.test.ts"
const BACKUP_FILENAME = "backup-clipboard.ts"
const MANIFEST_FILENAME = "manifest.json"

type PatchStatus = "pristine" | "applied"
type PathKind = "missing" | "file" | "directory" | "other"

type Inspection = {
  root: string
  status: PatchStatus
  adapter: string
  core: string
  test: string
  state: string
  backup: string
  manifest: string
  adapterHash: string
  patchedAdapterHash: string
}

async function pathKind(path: string): Promise<PathKind> {
  try {
    const entry = await lstat(path)
    if (entry.isSymbolicLink()) return "other"
    if (entry.isFile()) return "file"
    if (entry.isDirectory()) return "directory"
    return "other"
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return "missing"
    throw error
  }
}

async function assertKind(path: string, expected: "file" | "directory", label: string): Promise<void> {
  const actual = await pathKind(path)
  if (actual !== expected) {
    throw new Error(`${label} must be a ${expected} and must not be a symlink: ${path}`)
  }
}

async function sha256(path: string): Promise<string> {
  return createHash("sha256").update(await readFile(path)).digest("hex")
}

async function validateSource(rootInput: string): Promise<string> {
  const root = await realpath(resolve(rootInput))
  await assertKind(root, "directory", "OpenCode root")
  const packagePath = join(root, "package.json")
  await assertKind(packagePath, "file", "OpenCode package manifest")
  const manifest = JSON.parse(await readFile(packagePath, "utf8")) as { name?: string; version?: string }
  if (manifest.name !== "opencode" || manifest.version !== SUPPORTED_VERSION) {
    throw new Error(
      `Unsupported OpenCode source: expected name=opencode version=${SUPPORTED_VERSION}, ` +
        `found name=${manifest.name ?? "missing"} version=${manifest.version ?? "missing"}`,
    )
  }
  for (const directory of ["packages", "packages/tui", "packages/tui/src", "packages/tui/test"]) {
    await assertKind(join(root, directory), "directory", "Expected OpenCode directory")
  }
  const adapter = join(root, ADAPTER_RELATIVE)
  await assertKind(adapter, "file", "Expected OpenCode clipboard adapter")
  return root
}

async function validateManifest(path: string, patchedAdapterHash: string): Promise<void> {
  const manifest = JSON.parse(await readFile(path, "utf8")) as Record<string, unknown>
  const files = manifest.files as Record<string, string> | undefined
  const valid =
    manifest.format === 1 &&
    manifest.openCodeVersion === SUPPORTED_VERSION &&
    manifest.pristineAdapterSha256 === PRISTINE_ADAPTER_SHA256 &&
    manifest.patchedAdapterSha256 === patchedAdapterHash &&
    files?.[ADAPTER_RELATIVE] === patchedAdapterHash &&
    files?.[CORE_RELATIVE] === (await sha256(CORE_TEMPLATE)) &&
    files?.[TEST_RELATIVE] === (await sha256(TEST_TEMPLATE))
  if (!valid) throw new Error(`Unexpected or invalid patch manifest: ${path}`)
}

async function inspectPatch(rootInput: string): Promise<Inspection> {
  const root = await validateSource(rootInput)
  const adapter = join(root, ADAPTER_RELATIVE)
  const core = join(root, CORE_RELATIVE)
  const test = join(root, TEST_RELATIVE)
  const state = join(root, STATE_DIRECTORY)
  const backup = join(state, BACKUP_FILENAME)
  const manifest = join(state, MANIFEST_FILENAME)
  const adapterHash = await sha256(adapter)
  const patchedAdapterHash = await sha256(ADAPTER_TEMPLATE)

  if (adapterHash === PRISTINE_ADAPTER_SHA256) {
    const remaining = await Promise.all([pathKind(core), pathKind(test), pathKind(state)])
    if (remaining.every((kind) => kind === "missing")) {
      return { root, status: "pristine", adapter, core, test, state, backup, manifest, adapterHash, patchedAdapterHash }
    }
    throw new Error("Partial or unexpected clipboard patch state exists; refusing to modify it")
  }

  if (adapterHash !== patchedAdapterHash) {
    throw new Error(
      `Clipboard adapter differs from the supported pristine and patched versions: ${adapter}\n` +
        "Refusing to overwrite or roll back unexpected source.",
    )
  }

  await assertKind(core, "file", "Patched core implementation")
  await assertKind(test, "file", "Patched clipboard tests")
  await assertKind(state, "directory", "Patch state directory")
  await assertKind(backup, "file", "Pristine adapter backup")
  await assertKind(manifest, "file", "Patch manifest")
  const stateEntries = (await readdir(state)).sort()
  if (stateEntries.join("\n") !== [BACKUP_FILENAME, MANIFEST_FILENAME].sort().join("\n")) {
    throw new Error(`Unexpected files in patch state directory: ${state}`)
  }
  if ((await sha256(core)) !== (await sha256(CORE_TEMPLATE))) throw new Error(`Modified patched core file: ${core}`)
  if ((await sha256(test)) !== (await sha256(TEST_TEMPLATE))) throw new Error(`Modified patched test file: ${test}`)
  if ((await sha256(backup)) !== PRISTINE_ADAPTER_SHA256) throw new Error(`Invalid pristine adapter backup: ${backup}`)
  await validateManifest(manifest, patchedAdapterHash)
  return { root, status: "applied", adapter, core, test, state, backup, manifest, adapterHash, patchedAdapterHash }
}

async function writeNewFile(path: string, contents: string | Uint8Array, mode = 0o644): Promise<void> {
  let created = false
  try {
    const handle = await open(path, "wx", mode)
    created = true
    try {
      await handle.writeFile(contents)
    } finally {
      await handle.close()
    }
  } catch (error) {
    if (created) await rm(path, { force: true })
    throw error
  }
}

async function writeAtomic(path: string, contents: string | Uint8Array, mode = 0o644): Promise<void> {
  const temporary = join(dirname(path), `.${basenameSafe(path)}.clipboard-${process.pid}-${randomUUID()}.tmp`)
  try {
    const handle = await open(temporary, "wx", mode)
    try {
      await handle.writeFile(contents)
    } finally {
      await handle.close()
    }
    await rename(temporary, path)
  } finally {
    await rm(temporary, { force: true })
  }
}

function basenameSafe(path: string): string {
  return path.slice(path.lastIndexOf("/") + 1).replaceAll(/[^A-Za-z0-9._-]/g, "_")
}

export async function applyPatch(rootInput: string): Promise<PatchStatus> {
  const inspection = await inspectPatch(rootInput)
  if (inspection.status === "applied") return "applied"

  const { root, adapter, core, test, state, backup, manifest, patchedAdapterHash } = inspection
  let coreCreated = false
  let testCreated = false
  let stateCreated = false
  try {
    await mkdir(state)
    stateCreated = true
    await copyFile(adapter, backup, 0)
    if ((await sha256(backup)) !== PRISTINE_ADAPTER_SHA256) throw new Error("Failed to preserve the pristine adapter")
    await writeNewFile(core, await readFile(CORE_TEMPLATE))
    coreCreated = true
    await writeNewFile(test, await readFile(TEST_TEMPLATE))
    testCreated = true
    const adapterMode = (await stat(adapter)).mode & 0o777
    await writeAtomic(adapter, await readFile(ADAPTER_TEMPLATE), adapterMode)
    const manifestContents = `${JSON.stringify(
      {
        format: 1,
        openCodeVersion: SUPPORTED_VERSION,
        pristineAdapterSha256: PRISTINE_ADAPTER_SHA256,
        patchedAdapterSha256: patchedAdapterHash,
        files: {
          [ADAPTER_RELATIVE]: patchedAdapterHash,
          [CORE_RELATIVE]: await sha256(CORE_TEMPLATE),
          [TEST_RELATIVE]: await sha256(TEST_TEMPLATE),
        },
      },
      null,
      2,
    )}\n`
    await writeAtomic(manifest, manifestContents)
    await inspectPatch(root)
    return "applied"
  } catch (error) {
    if (stateCreated) {
      try {
        if (await pathKind(backup) === "file") await writeAtomic(adapter, await readFile(backup))
      } catch {}
    }
    if (coreCreated) await rm(core, { force: true })
    if (testCreated) await rm(test, { force: true })
    if (stateCreated) await rm(state, { recursive: true, force: true })
    throw error
  }
}

export async function rollbackPatch(rootInput: string): Promise<PatchStatus> {
  const inspection = await inspectPatch(rootInput)
  if (inspection.status === "pristine") return "pristine"
  const { root, adapter, core, test, state, backup } = inspection
  const adapterMode = (await stat(adapter)).mode & 0o777
  await writeAtomic(adapter, await readFile(backup), adapterMode)
  await rm(core)
  await rm(test)
  await rm(state, { recursive: true })
  await inspectPatch(root)
  return "pristine"
}

async function main(): Promise<void> {
  const [command, root, ...extra] = Bun.argv.slice(2)
  if (!root || extra.length > 0 || !["check", "apply", "rollback"].includes(command ?? "")) {
    throw new Error(
      "Usage: bun run scripts/patch-opencode.ts <check|apply|rollback> /path/to/opencode-source",
    )
  }
  const status = command === "apply" ? await applyPatch(root) : command === "rollback" ? await rollbackPatch(root) : (await inspectPatch(root)).status
  console.log(JSON.stringify({ command, openCodeVersion: SUPPORTED_VERSION, status }))
}

if (import.meta.main) {
  main().catch((error) => {
    console.error(error instanceof Error ? error.message : String(error))
    process.exitCode = 1
  })
}
