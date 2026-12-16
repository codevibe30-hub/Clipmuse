#!/usr/bin/env python3
"""MCP server Clipmuse (stdio, JSON-RPC 2.0, tanpa dependensi tambahan).

Agent lain bisa memanggil Clipmuse sebagai tool:
  clipmuse_transkrip  — unduh resolusi tertinggi + transkrip saja
  clipmuse_dari_json  — potong klip dari JSON pilihan agent pemanggil
  clipmuse_clip       — pipeline penuh, momen dipilih endpoint LLM (.env)

Pasang di konfigurasi MCP agent-mu:
  {"mcpServers": {"clipmuse": {"command": "python3",
   "args": ["/path/ke/Clipmuse/mcp_server.py"]}}}
"""
import json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).parent
CLIPPER = ROOT / "clipper.py"

TOOLS = [
    {"name": "clipmuse_transkrip",
     "description": "Unduh video (resolusi paling tinggi) dan tulis transkrip bertimestamp ke hasil/transkrip.json. Agent pemanggil lalu memilih momen sendiri (dia otaknya).",
     "inputSchema": {"type": "object", "properties": {
         "sumber": {"type": "string", "description": "URL YouTube atau path file lokal"},
         "mode": {"type": "string", "enum": ["podcast", "gamer"], "default": "podcast"},
         "hasil": {"type": "string", "default": "hasil"}},
         "required": ["sumber"]}},
    {"name": "clipmuse_dari_json",
     "description": "Potong klip 9:16 + face tracking + subtitle kinetik + cover + caption dari JSON pilihan momen agent pemanggil: [{start,end,judul,alasan,skor,caption,hashtag}].",
     "inputSchema": {"type": "object", "properties": {
         "sumber": {"type": "string"},
         "pilihan_json": {"type": "string", "description": "path file JSON pilihan momen"},
         "mode": {"type": "string", "enum": ["podcast", "gamer"], "default": "podcast"},
         "hasil": {"type": "string", "default": "hasil"}},
         "required": ["sumber", "pilihan_json"]}},
    {"name": "clipmuse_clip",
     "description": "Pipeline penuh: momen dipilih endpoint LLM terkonfigurasi (.env). Batch 5-10 klip sekaligus dengan jumlah=8. Keluaran klip + cover + caption + laporan.json berperingkat skor.",
     "inputSchema": {"type": "object", "properties": {
         "sumber": {"type": "string"},
         "jumlah": {"type": "integer", "default": 3, "description": "jumlah klip (batch: 5-10)"},
         "mode": {"type": "string", "enum": ["podcast", "gamer"], "default": "podcast"},
         "hasil": {"type": "string", "default": "hasil"}},
         "required": ["sumber"]}},
]

def jalankan(args):
    p = subprocess.run([sys.executable, str(CLIPPER)] + args,
                       capture_output=True, text=True, cwd=ROOT, timeout=3600)
    keluaran = (p.stdout + p.stderr).strip()
    return {"content": [{"type": "text", "text": keluaran[-8000:]}],
            "isError": p.returncode != 0}

def panggil_tool(nama, arg):
    hasil = arg.get("hasil", "hasil")
    mode = arg.get("mode", "podcast")
    if nama == "clipmuse_transkrip":
        return jalankan([arg["sumber"], "--transkrip-saja", "--mode", mode, "--hasil", hasil])
    if nama == "clipmuse_dari_json":
        return jalankan([arg["sumber"], "--dari-json", arg["pilihan_json"],
                         "--mode", mode, "--hasil", hasil])
    if nama == "clipmuse_clip":
        return jalankan([arg["sumber"], "--klip", str(arg.get("jumlah", 3)),
                         "--mode", mode, "--hasil", hasil])
    return {"content": [{"type": "text", "text": f"tool tidak dikenal: {nama}"}], "isError": True}

def main():
    for baris in sys.stdin:
        baris = baris.strip()
        if not baris:
            continue
        try:
            req = json.loads(baris)
        except json.JSONDecodeError:
            continue
        metode, rid = req.get("method"), req.get("id")
        if metode == "initialize":
            hasil = {"protocolVersion": req.get("params", {}).get("protocolVersion", "2024-11-05"),
                     "capabilities": {"tools": {}},
                     "serverInfo": {"name": "clipmuse", "version": "1.1.0"}}
        elif metode == "tools/list":
            hasil = {"tools": TOOLS}
        elif metode == "tools/call":
            p = req.get("params", {})
            hasil = panggil_tool(p.get("name"), p.get("arguments", {}))
        elif metode == "ping":
            hasil = {}
        else:
            if rid is None:
                continue
            print(json.dumps({"jsonrpc": "2.0", "id": rid,
                              "error": {"code": -32601, "message": f"method tidak dikenal: {metode}"}}),
                  flush=True)
            continue
        if rid is not None:
            print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": hasil}), flush=True)

if __name__ == "__main__":
    main()
