import type { StackFrame } from "@/components/kokonutui/ai-stack-trace";

const FILE_LINE = /^ {2}File "(.+)", line (\d+), in (.+)$/;
const CARETS = /^ {4}\s*[~^]+[~^\s]*$/;
const EXCEPTION = /^([\w.]+(?:Error|Exception|Warning|Exit|Interrupt|Group)?):\s?(.*)$/;

/** A path as the card shows it: from the package (site-packages), from `cipher/`, or from `python3.x/`. */
function shortPath(path: string): string {
  const site = path.indexOf("site-packages/");
  if (site >= 0) return path.slice(site);
  const own = path.indexOf("/src/cipher/");
  if (own >= 0) return path.slice(own + "/src/".length);
  const runtime = /python3\.\d+\/.+$/.exec(path);
  return runtime ? runtime[0] : path;
}

/**
 * A Python traceback (`traceback.format_exc()`) as Kokonut's stack frames, innermost first,
 * plus the exception's name and message from its last line. Only the last traceback in a
 * chained one ("During handling of the above exception...") is read.
 */
export function parsePythonTraceback(trace: string): { frames: StackFrame[]; name?: string; message?: string } {
  const lines = trace.split("\n");
  const start = lines.findLastIndex((line) => line.startsWith("Traceback (most recent call last):"));
  if (start === -1) return { frames: [] };
  const frames: StackFrame[] = [];
  let exception: string | undefined;
  for (let i = start + 1; i < lines.length; i++) {
    const match = FILE_LINE.exec(lines[i]);
    if (match) {
      const [, path, line, fn] = match;
      const frame: StackFrame = {
        fn,
        file: shortPath(path),
        line: Number(line),
        library: path.includes("site-packages/") || !path.includes("/src/cipher/"),
      };
      const code = lines[i + 1];
      if (code?.startsWith("    ") && !FILE_LINE.test(code)) {
        frame.source = { start: frame.line, lines: [code.trim()] };
        const carets = lines[i + 2];
        if (carets && CARETS.test(carets)) {
          const indent = code.length - code.trimStart().length;
          frame.column = carets.search(/[~^]/) - indent + 1;
        }
      }
      frames.push(frame);
    } else if (lines[i] && !lines[i].startsWith(" ")) {
      exception = lines[i];
    }
  }
  const parsed = exception ? EXCEPTION.exec(exception) : null;
  return {
    frames: frames.reverse(),
    name: parsed?.[1].split(".").at(-1),
    message: parsed?.[2],
  };
}
