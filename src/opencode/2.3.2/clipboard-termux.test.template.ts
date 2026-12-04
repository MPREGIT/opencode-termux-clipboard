import { expect, test } from "bun:test"
import type { ClipboardService as CoreClipboardService, ClipboardWriteOptions } from "@opentui/core"
import { createClipboardAdapter } from "../src/clipboard"
import {
  createTermuxClipboardWriter,
  isTermux,
  writeWithTermuxFallback,
  type TermuxSpawn,
} from "../src/clipboard-termux"

function mockProcess(options: { exitCode?: number; waitForKill?: boolean } = {}) {
  const chunks: string[] = []
  const commands: string[][] = []
  let killed = false
  let finish: (code: number) => void = () => {}
  const exited = new Promise<number>((resolve) => {
    finish = resolve
    if (!options.waitForKill) resolve(options.exitCode ?? 0)
  })
  const spawn: TermuxSpawn = (input) => {
    commands.push(input.cmd)
    return {
      stdin: {
        write(text) {
          chunks.push(text)
          return text.length
        },
        end() {},
      },
      exited,
      kill() {
        killed = true
        finish(137)
      },
    }
  }
  return {
    spawn,
    commands,
    text: () => chunks.join(""),
    killed: () => killed,
  }
}

test("detects Termux only on Android with Termux environment markers", () => {
  expect(isTermux({ TERMUX_VERSION: "googleplay.2026.10.09" }, "android")).toBe(true)
  expect(isTermux({ PREFIX: "/data/data/com.termux/files/usr" }, "android")).toBe(true)
  expect(isTermux({ TERMUX_VERSION: "googleplay.2026.10.09" }, "linux")).toBe(false)
  expect(isTermux({ PREFIX: "/usr" }, "android")).toBe(false)
  expect(isTermux({}, "android")).toBe(false)
})

test.each([
  ["short English", "Hello from OpenCode"],
  ["Persian", "سلام دنیا؛ متن فارسی با نیم‌فاصله و اعداد ۱۲۳"],
  ["mixed Persian and English", "## خلاصه\nOpenCode و Termux با **Markdown** کار می‌کنند."],
  ["newlines and Markdown", "# Title\n\n- one\n- two\n\n```ts\nconst value = true\n```\n"],
])("writes %s completely through stdin", async (_name, text) => {
  const process = mockProcess()
  const write = createTermuxClipboardWriter({ spawn: process.spawn })

  await write(text)

  expect(process.text()).toBe(text)
  expect(process.commands).toEqual([["termux-clipboard-set"]])
})

test("does not truncate a large transcript or place it in process arguments", async () => {
  const process = mockProcess()
  const write = createTermuxClipboardWriter({ spawn: process.spawn })
  const transcript = "# Session transcript\n\nEnglish متن فارسی\n".repeat(250_000)

  await write(transcript)

  expect(new TextEncoder().encode(transcript).byteLength).toBeGreaterThan(8 * 1024 * 1024)
  expect(process.text()).toBe(transcript)
  expect(process.commands).toEqual([["termux-clipboard-set"]])
  expect(process.commands[0]!.join("")).not.toContain("Session transcript")
})

test("handles a missing termux-clipboard-set command", async () => {
  const write = createTermuxClipboardWriter({
    spawn: () => {
      throw new Error("ENOENT")
    },
  })

  await expect(write("hello")).rejects.toThrow("Unable to start termux-clipboard-set")
})

test("rejects a nonzero clipboard subprocess exit", async () => {
  const process = mockProcess({ exitCode: 1 })
  const write = createTermuxClipboardWriter({ spawn: process.spawn })

  await expect(write("hello")).rejects.toThrow("termux-clipboard-set exited with code 1")
})

test("kills and rejects a clipboard subprocess that times out", async () => {
  const process = mockProcess({ waitForKill: true })
  const write = createTermuxClipboardWriter({ spawn: process.spawn, timeoutMs: 5 })

  await expect(write("hello")).rejects.toThrow("termux-clipboard-set timed out")
  expect(process.killed()).toBe(true)
})

test("uses only the native backend after a successful large transcript write", async () => {
  const process = mockProcess()
  const write = createTermuxClipboardWriter({ spawn: process.spawn })
  const transcript = "session line\n".repeat(100_000)
  let osc52Attempts = 0

  await writeWithTermuxFallback(transcript, write, async () => {
    osc52Attempts++
    return "attempted"
  })

  expect(process.text()).toBe(transcript)
  expect(osc52Attempts).toBe(0)
})

test("attempts but does not report success for an unverified OSC 52 fallback", async () => {
  let fallback = 0

  await expect(
    writeWithTermuxFallback(
      "کوتاه English",
      async () => {
        throw new Error("native failed")
      },
      async () => {
        fallback++
        return "attempted"
      },
    ),
  ).rejects.toThrow("termux-clipboard-set failed and the OSC 52 fallback could not be verified")
  expect(fallback).toBe(1)
})

test("permits one OSC 52 attempt for an exactly 4 KiB UTF-8 payload without reporting success", async () => {
  const text = "x".repeat(4 * 1024)
  let osc52Attempts = 0

  expect(new TextEncoder().encode(text).byteLength).toBe(4 * 1024)
  await expect(
    writeWithTermuxFallback(
      text,
      async () => {
        throw new Error("native failed")
      },
      async () => {
        osc52Attempts++
        return "attempted"
      },
    ),
  ).rejects.toThrow("the OSC 52 fallback could not be verified")
  expect(osc52Attempts).toBe(1)
})

test("makes no OSC 52 attempt for a payload slightly larger than 4 KiB", async () => {
  const text = "x".repeat(4 * 1024 + 1)
  let osc52Attempts = 0

  expect(new TextEncoder().encode(text).byteLength).toBe(4 * 1024 + 1)
  await expect(
    writeWithTermuxFallback(
      text,
      async () => {
        throw new Error("native failed")
      },
      async () => {
        osc52Attempts++
        return "attempted"
      },
    ),
  ).rejects.toThrow("native failed")
  expect(osc52Attempts).toBe(0)
})

test("uses UTF-8 bytes rather than Persian character count for the fallback limit", async () => {
  const text = "پ".repeat(4 * 1024)
  let osc52Attempts = 0

  expect(text.length).toBe(4 * 1024)
  expect(new TextEncoder().encode(text).byteLength).toBe(8 * 1024)
  await expect(
    writeWithTermuxFallback(
      text,
      async () => {
        throw new Error("native failed")
      },
      async () => {
        osc52Attempts++
        return "attempted"
      },
    ),
  ).rejects.toThrow("native failed")
  expect(osc52Attempts).toBe(0)
})

test("does not claim a large transcript succeeded through OSC 52 after native failure", async () => {
  let osc52Attempts = 0

  await expect(
    writeWithTermuxFallback(
      "x".repeat(32 * 1024 + 1),
      async () => {
        throw new Error("native failed")
      },
      async () => {
        osc52Attempts++
        return "attempted"
      },
    ),
  ).rejects.toThrow("native failed")
  expect(osc52Attempts).toBe(0)
})

test("rejects when both the native backend and OSC 52 fallback fail", async () => {
  await expect(
    writeWithTermuxFallback(
      "hello",
      async () => {
        throw new Error("native failed")
      },
      async () => "local-failure",
    ),
  ).rejects.toThrow("termux-clipboard-set failed and the OSC 52 fallback was not accepted")
})

function terminalOnlyClipboard(writes: ClipboardWriteOptions[]): CoreClipboardService {
  return {
    async read() {
      return { status: "empty" }
    },
    async writeText(_text, options) {
      writes.push(options)
      return {
        host: { status: "not-attempted" },
        terminal: { status: "attempted", capability: "unknown" },
      }
    },
    async clear() {
      return {
        host: { status: "not-attempted" },
        terminal: { status: "attempted", capability: "unknown" },
      }
    },
    async dispose() {},
  }
}

test("adapter awaits native success for a large transcript without writing OSC 52", async () => {
  const writes: ClipboardWriteOptions[] = []
  const transcript = "# Session\n\nEnglish و متن فارسی\n".repeat(250_000)
  let copied = ""
  const clipboard = createClipboardAdapter(terminalOnlyClipboard(writes), async (text) => {
    copied = text
  })

  await clipboard.write(transcript)

  expect(new TextEncoder().encode(copied).byteLength).toBeGreaterThan(8 * 1024 * 1024)
  expect(copied).toBe(transcript)
  expect(writes).toEqual([])
})

test("adapter rejects an unverified OSC 52 attempt instead of producing a false success notification", async () => {
  const writes: ClipboardWriteOptions[] = []
  const clipboard = createClipboardAdapter(terminalOnlyClipboard(writes), async () => {
    throw new Error("native failed")
  })

  await expect(clipboard.write("hello")).rejects.toThrow("the OSC 52 fallback could not be verified")
  expect(writes).toEqual([{ destination: "terminal-only", selection: "clipboard" }])
})

test("adapter preserves non-Termux behavior and NUL sanitization", async () => {
  const writes: Array<{ text: string; options: ClipboardWriteOptions }> = []
  const clipboard = createClipboardAdapter({
    async read() {
      return { status: "empty" }
    },
    async writeText(text, options) {
      writes.push({ text, options })
      return {
        host: { status: "written" },
        terminal: { status: "not-attempted" },
      }
    },
    async clear() {
      return {
        host: { status: "written" },
        terminal: { status: "not-attempted" },
      }
    },
    async dispose() {},
  })

  await clipboard.write("hello\0world")

  expect(writes).toEqual([
    {
      text: "helloworld",
      options: { destination: "all-available", selection: "clipboard" },
    },
  ])
})
