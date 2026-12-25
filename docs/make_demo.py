"""Draws docs/demo.svg. The numbers and guest output are copied from real runs."""
from html import escape
from pathlib import Path

LINES = [
    ("you", "> Boot Linux once, save it, then run Spectre on an out-of-order CPU."),
    ("", ""),
    ("tool", '● start_run(board="fast", run_id="boot", until="/ # ")'),
    ("out", "  Linux 5.15 at the shell prompt                                3.2 s"),
    ("tool", '● control_run(run_id="boot", action="checkpoint")'),
    ("out", "  whole machine saved                                           4.3 s"),
    ("tool", '● start_run(board="o3", run_id="lab", restore="boot")'),
    ("out", "  same shell, now on a detailed out-of-order CPU                8.6 s"),
    ("tool", '● console_send(run_id="lab", text="/root/spectre")'),
    ("out", "  SPECTRE cached=31 flushed=184 limit=107"),
    ("out", "  SPECTRE byte  0: got  71 'G' score 7/8 LEAKED"),
    ("out", "  SPECTRE byte  1: got  69 'E' score 8/8 LEAKED"),
    ("out", "  SPECTRE byte  2: got  77 'M' score 8/8 LEAKED"),
    ("out", "  SPECTRE byte  3: got  53 '5' score 8/8 LEAKED"),
    ("out", "  ..."),
    ("good", "  SPECTRE RESULT 16/16 bytes recovered"),
]
COLOR = {"you": "#ffffff", "tool": "#7ee787", "out": "#b1bac4", "good": "#ffa657", "": "#fff"}
W, STEP, TOP = 820, 24, 74
H = TOP + STEP * len(LINES) + 14
svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
       'aria-label="Claude boots Linux on gem5, saves it, continues on an out-of-order CPU and runs Spectre, which leaks 16 of 16 bytes">',
       f'<rect width="{W}" height="{H}" rx="12" fill="#0d1117" stroke="#30363d"/>',
       '<circle cx="24" cy="22" r="6" fill="#ff5f56"/><circle cx="44" cy="22" r="6" fill="#ffbd2e"/><circle cx="64" cy="22" r="6" fill="#27c93f"/>',
       f'<text x="{W // 2}" y="27" fill="#8b949e" font-family="sans-serif" font-size="13" text-anchor="middle">Claude Code + gem5-MCP</text>',
       '<g font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" font-size="15">']
for i, (kind, text) in enumerate(LINES):
    svg.append(f'<text x="24" y="{TOP + i * STEP}" fill="{COLOR[kind]}" xml:space="preserve">{escape(text)}</text>')
Path(__file__).with_name("demo.svg").write_text("\n".join([*svg, "</g></svg>"]) + "\n")
