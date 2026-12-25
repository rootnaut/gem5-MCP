"""Draws docs/demo.svg. The numbers and guest output are copied from real runs."""
from html import escape
from pathlib import Path

LINES = [
    ("you", "> Make a PC with 1 GB of memory and a 64 KiB L1, and boot Linux on it."),
    ("tool", '● create_board(name="pc", memory="1GiB", l1d="64KiB", root="/dev/hda", ...)'),
    ("out", "  OK: gem5 built the board and all required ports are connected."),
    ("tool", '● start_run(board="pc", until="/ # ")'),
    ("bad", '  KERNEL PANIC: Cannot open root device "hda"'),
    ("out", "  -> Check root= ... kernels from about 5.10 on name it /dev/sda"),
    ("tool", '● create_board(name="pc", root="/dev/sda", ...)  ● start_run(board="pc", ...)'),
    ("good", "  BusyBox v1.36.1 built-in shell (ash)      / #"),
    ("", ""),
    ("you", "> Now stop at the very first instruction and take me to start_kernel."),
    ("tool", '● start_run(board="debug", wait_for_gdb=True)  ● gdb([...])'),
    ("out", "  => 0x1000000:  lea    0xe03f51(%rip),%rsp"),
    ("out", "     0x1000007:  call   0x10000e0"),
    ("out", "  (gdb) hbreak start_kernel"),
    ("out", "  (gdb) continue"),
    ("good", "  Breakpoint 1, 0xffffffff82123a96 in start_kernel ()"),
]
COLOR = {"you": "#ffffff", "tool": "#7ee787", "out": "#b1bac4", "good": "#ffa657", "bad": "#ff7b72", "": "#fff"}
W, STEP, TOP = 820, 24, 74
H = TOP + STEP * len(LINES) + 14
svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
       'aria-label="Claude creates a gem5 board, finds out why Linux does not boot, fixes it, and debugs the kernel from its first instruction">',
       f'<rect width="{W}" height="{H}" rx="12" fill="#0d1117" stroke="#30363d"/>',
       '<circle cx="24" cy="22" r="6" fill="#ff5f56"/><circle cx="44" cy="22" r="6" fill="#ffbd2e"/><circle cx="64" cy="22" r="6" fill="#27c93f"/>',
       f'<text x="{W // 2}" y="27" fill="#8b949e" font-family="sans-serif" font-size="13" text-anchor="middle">Claude Code + gem5-MCP</text>',
       '<g font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" font-size="15">']
for i, (kind, text) in enumerate(LINES):
    svg.append(f'<text x="24" y="{TOP + i * STEP}" fill="{COLOR[kind]}" xml:space="preserve">{escape(text)}</text>')
Path(__file__).with_name("demo.svg").write_text("\n".join([*svg, "</g></svg>"]) + "\n")
