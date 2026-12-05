import { afterEach, expect, test } from "bun:test"
import { createHash } from "node:crypto"
import { copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { applyPatch, rollbackPatch } from "../scripts/patch-opencode"

const PROJECT_ROOT = fileURLToPath(new URL("..", import.meta.url))
const PATCH_SCRIPT = join(PROJECT_ROOT, "scripts/patch-opencode.ts")
const PRISTINE_FIXTURE = join(PROJECT_ROOT, "test/fixtures/opencode-2.3.2/packages/tui/src/clipboard.ts")
const PATCHED_ADAPTER = join(PROJECT_ROOT, "src/opencode/2.3.2/clipboard.ts")
const CORE_TEMPLATE = join(PROJECT_ROOT, "src/clipboard-termux.ts")
const TEST_TEMPLATE = join(PROJECT_ROOT, "src/opencode/2.3.2/clipboard-termux.test.template.ts")
const temporaryRoots: string[] = []

afterEach(async () => {
  await Promise.all(temporaryRoots.splice(0).map((path) => rm(path, { recursive: true, force: true })))
})

async function makeSource(version = "2.3.2"): Promise<string> {
  const root = await mkdtemp(join(tmpdir(), "clipboard-opencode-test-"))
  temporaryRoots.push(root)
  await mkdir(join(root, "packages/tui/src"), { recursive: true })
  await mkdir(join(root, "packages/tui/test"), { recursive: true })
  await writeFile(join(root, "package.json"), `${JSON.stringify({ name: "opencode", version }, null, 2)}\n`)
  await copyFile(PRISTINE_FIXTURE, join(root, "packages/tui/src/clipboard.ts"))
  return root
}

async function hash(path: string): Promise<string> {
  return createHash("sha256").update(await readFile(path)).digest("hex")
}

async function cli(command: string, root: string) {
  const child = Bun.spawn({
    cmd: [process.execPath, PATCH_SCRIPT, command, root],
    stdout: "pipe",
    stderr: "pipe",
  })
  const [code, stdout, stderr] = await Promise.all([
    child.exited,
    new Response(child.stdout).text(),
    new Response(child.stderr).text(),
  ])
  return { code, stdout, stderr }
}

function finalBunSummary(output: string) {
  const ran = [...output.matchAll(/^Ran (\d+) tests? across (\d+) files?.*$/gm)].at(-1)
  const before = output.slice(0, ran?.index ?? 0)
  const last = (pattern: RegExp) => Number([...before.matchAll(pattern)].at(-1)?.[1])
  return {
    pass: last(/^\s*(\d+) pass\s*$/gm),
    fail: last(/^\s*(\d+) fail\s*$/gm),
    assertions: last(/^\s*(\d+) expect\(\) calls\s*$/gm),
    tests: Number(ran?.[1]),
    files: Number(ran?.[2]),
    rawSummary: ran?.[0],
  }
}

test("apply is deterministic and idempotent, check works, and rollback restores pristine source", async () => {
  const first = await makeSource()
  const second = await makeSource()
  const adapter = join(first, "packages/tui/src/clipboard.ts")
  const core = join(first, "packages/tui/src/clipboard-termux.ts")
  const tests = join(first, "packages/tui/test/clipboard-termux.test.ts")

  expect((await cli("check", first)).stdout).toContain('"status":"pristine"')
  expect(await applyPatch(first)).toBe("applied")
  expect(await applyPatch(first)).toBe("applied")
  expect((await cli("check", first)).stdout).toContain('"status":"applied"')
  expect(await applyPatch(second)).toBe("applied")

  for (const relative of ["packages/tui/src/clipboard.ts", "packages/tui/src/clipboard-termux.ts", "packages/tui/test/clipboard-termux.test.ts"]) {
    expect(await hash(join(first, relative))).toBe(await hash(join(second, relative)))
  }
  expect(await hash(adapter)).toBe(await hash(PATCHED_ADAPTER))
  expect(await hash(core)).toBe(await hash(CORE_TEMPLATE))
  expect(await hash(tests)).toBe(await hash(TEST_TEMPLATE))

  expect(await rollbackPatch(first)).toBe("pristine")
  expect(await rollbackPatch(first)).toBe("pristine")
  expect(await hash(adapter)).toBe(await hash(PRISTINE_FIXTURE))
  expect(await Bun.file(core).exists()).toBe(false)
  expect(await Bun.file(tests).exists()).toBe(false)
  expect(await Bun.file(join(first, ".opencode-termux-clipboard")).exists()).toBe(false)
})

test("rejects an unsupported OpenCode version without modifying files", async () => {
  const root = await makeSource("2.3.1")
  const adapter = join(root, "packages/tui/src/clipboard.ts")
  await expect(applyPatch(root)).rejects.toThrow("Unsupported OpenCode source")
  expect(await hash(adapter)).toBe(await hash(PRISTINE_FIXTURE))
  expect(await Bun.file(join(root, "packages/tui/src/clipboard-termux.ts")).exists()).toBe(false)
})

test("refuses to overwrite a modified clipboard adapter", async () => {
  const root = await makeSource()
  const adapter = join(root, "packages/tui/src/clipboard.ts")
  await writeFile(adapter, "// locally modified\n")
  await expect(applyPatch(root)).rejects.toThrow("differs from the supported pristine and patched versions")
  expect(await readFile(adapter, "utf8")).toBe("// locally modified\n")
})

test("refuses to overwrite an unexpected existing core implementation", async () => {
  const root = await makeSource()
  const core = join(root, "packages/tui/src/clipboard-termux.ts")
  await writeFile(core, "// pre-existing local file\n")
  await expect(applyPatch(root)).rejects.toThrow("Partial or unexpected clipboard patch state")
  expect(await readFile(core, "utf8")).toBe("// pre-existing local file\n")
  expect(await hash(join(root, "packages/tui/src/clipboard.ts"))).toBe(await hash(PRISTINE_FIXTURE))
})

test("rejects a partially applied patch without deleting evidence", async () => {
  const root = await makeSource()
  await copyFile(PATCHED_ADAPTER, join(root, "packages/tui/src/clipboard.ts"))
  await expect(applyPatch(root)).rejects.toThrow("Patched core implementation")
  expect(await hash(join(root, "packages/tui/src/clipboard.ts"))).toBe(await hash(PATCHED_ADAPTER))
  expect(await Bun.file(join(root, ".opencode-termux-clipboard")).exists()).toBe(false)
})

test("rollback refuses to delete a modified patched file", async () => {
  const root = await makeSource()
  await applyPatch(root)
  const core = join(root, "packages/tui/src/clipboard-termux.ts")
  await writeFile(core, "// locally modified after patching\n")
  await expect(rollbackPatch(root)).rejects.toThrow("Modified patched core file")
  expect(await readFile(core, "utf8")).toBe("// locally modified after patching\n")
  expect(await hash(join(root, "packages/tui/src/clipboard.ts"))).toBe(await hash(PATCHED_ADAPTER))
})

test("CLI rejects invalid usage without touching source", async () => {
  const root = await makeSource()
  const result = await cli("unknown", root)
  expect(result.code).not.toBe(0)
  expect(result.stderr).toContain("Usage:")
  expect(await hash(join(root, "packages/tui/src/clipboard.ts"))).toBe(await hash(PRISTINE_FIXTURE))
})

test("patched OpenCode adapter passes all extracted and non-Termux compatibility tests", async () => {
  const root = await makeSource()
  await applyPatch(root)
  const corePackage = join(root, "node_modules/@opentui/core")
  await mkdir(corePackage, { recursive: true })
  await writeFile(
    join(corePackage, "package.json"),
    JSON.stringify({ name: "@opentui/core", type: "module", exports: "./index.js" }),
  )
  await writeFile(
    join(corePackage, "index.js"),
    [
      'export const createClipboard = () => { throw new Error("not used by adapter tests") }',
      'export const createHostClipboard = () => { throw new Error("not used by adapter tests") }',
      'export const createRendererClipboardAdapter = () => { throw new Error("not used by adapter tests") }',
      "export const decodePasteBytes = (bytes) => new TextDecoder().decode(bytes)",
      "",
    ].join("\n"),
  )

  const child = Bun.spawn({
    cmd: [process.execPath, "test", "packages/tui/test/clipboard-termux.test.ts"],
    cwd: root,
    stdout: "pipe",
    stderr: "pipe",
  })
  const [code, stdout, stderr] = await Promise.all([
    child.exited,
    new Response(child.stdout).text(),
    new Response(child.stderr).text(),
  ])
  const { rawSummary, ...counts } = finalBunSummary(stdout + stderr)
  expect(counts).toEqual({ pass: 19, fail: 0, assertions: 44, tests: 19, files: 1 })
  expect(rawSummary).toContain("Ran 19 tests across 1 file")
  expect(code).toBe(0)
}, 30_000)
