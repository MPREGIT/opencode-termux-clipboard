const OSC52_FALLBACK_MAX_BYTES = 4 * 1024
const DEFAULT_TIMEOUT_MS = 10_000

type TermuxProcess = {
  stdin: {
    write(text: string): number | Promise<number>
    end(): unknown
  }
  exited: Promise<number>
  kill(signal?: string | number): void
}

export type TermuxSpawn = (options: {
  cmd: string[]
  stdin: "pipe"
  stdout: "ignore"
  stderr: "ignore"
}) => TermuxProcess

const spawnProcess: TermuxSpawn = (options) => Bun.spawn(options)

export function isTermux(
  env: Record<string, string | undefined> = process.env,
  platform: string = process.platform,
): boolean {
  if (platform !== "android") return false
  return Boolean(env.TERMUX_VERSION) || env.PREFIX === "/data/data/com.termux/files/usr"
}

export function createTermuxClipboardWriter(options: { spawn?: TermuxSpawn; timeoutMs?: number } = {}) {
  return async (text: string): Promise<void> => {
    let child: TermuxProcess
    try {
      child = (options.spawn ?? spawnProcess)({
        cmd: ["termux-clipboard-set"],
        stdin: "pipe",
        stdout: "ignore",
        stderr: "ignore",
      })
    } catch (cause) {
      throw new Error("Unable to start termux-clipboard-set", { cause })
    }

    let timedOut = false
    const timeout = setTimeout(() => {
      timedOut = true
      child.kill("SIGKILL")
    }, options.timeoutMs ?? DEFAULT_TIMEOUT_MS)
    timeout.unref()

    try {
      await child.stdin.write(text)
      await child.stdin.end()
      const code = await child.exited
      if (timedOut) throw new Error("termux-clipboard-set timed out")
      if (code !== 0) throw new Error(`termux-clipboard-set exited with code ${code}`)
    } catch (cause) {
      try {
        child.kill("SIGKILL")
      } catch {}
      await child.exited.catch(() => {})
      if (timedOut && !(cause instanceof Error && cause.message === "termux-clipboard-set timed out")) {
        throw new Error("termux-clipboard-set timed out", { cause })
      }
      throw cause
    } finally {
      clearTimeout(timeout)
    }
  }
}

export async function writeWithTermuxFallback(
  text: string,
  nativeWrite: (text: string) => Promise<void>,
  osc52Write: () => Promise<"attempted" | "local-failure" | "not-attempted">,
): Promise<void> {
  try {
    await nativeWrite(text)
    return
  } catch (cause) {
    // Older Termux versions have an 8192-character OSC buffer. Stay below it
    // using UTF-8 bytes, and never turn an unverified OSC 52 attempt into success.
    if (new TextEncoder().encode(text).byteLength > OSC52_FALLBACK_MAX_BYTES) throw cause
    if ((await osc52Write()) === "attempted") {
      throw new AggregateError([cause], "termux-clipboard-set failed and the OSC 52 fallback could not be verified")
    }
    throw new AggregateError([cause], "termux-clipboard-set failed and the OSC 52 fallback was not accepted")
  }
}
