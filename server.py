"""
本地代理服务器 — 解决 CORS 跨域问题
======================================
将 index.html 和 API 请求统一到同一端口，消除浏览器跨域拦截。

用法:
    python server.py              # 默认监听 8080
    python server.py --port 9000  # 自定义端口

然后浏览器打开 http://localhost:8080
"""

import argparse
import json
import sys
import urllib.request
import urllib.error
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

# ---------- 配置 ----------
UPSTREAM = "http://localhost:3000"       # 后端 API 地址
SCRIPT_DIR = Path(__file__).resolve().parent
INDEX_FILE = SCRIPT_DIR / "index.html"
GONGZONGHAO_FILE = SCRIPT_DIR / "gongzonghao.json"


class ProxyHandler(BaseHTTPRequestHandler):
    """处理所有 HTTP 请求：静态文件 + API 反向代理"""

    # ---------- 静态文件服务 ----------

    def serve_index(self):
        """返回 index.html"""
        try:
            html = INDEX_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(html)
        except FileNotFoundError:
            self.send_error(404, "index.html not found")

    # ---------- API 反向代理 ----------

    def proxy_api(self, method):
        """将 /api/* 请求转发到 UPSTREAM，透传响应"""
        # 构建上游 URL（保留 query string）
        upstream_url = f"{UPSTREAM}{self.path}"
        body = None

        # 读取请求体（POST / PUT 等）
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > 0:
            body = self.rfile.read(content_length)

        # 构建上游请求
        req = urllib.request.Request(
            upstream_url,
            data=body,
            method=method,
            headers={
                key: value
                for key, value in self.headers.items()
                if key.lower()
                not in ("host", "connection", "accept-encoding")
            },
        )

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                response_body = resp.read()
                self.send_response(resp.status)

                # 透传响应头
                for key, value in resp.getheaders():
                    if key.lower() not in (
                        "transfer-encoding",
                        "connection",
                        "content-encoding",
                    ):
                        self.send_header(key, value)
                self.send_header("Content-Length", str(len(response_body)))
                self.send_header(
                    "Access-Control-Allow-Origin", "*"
                )  # 兜底 CORS 头
                self.end_headers()
                self.wfile.write(response_body)

        except urllib.error.HTTPError as e:
            # 后端返回了错误状态码，仍然透传
            error_body = e.read() if e.fp else b""
            self.send_response(e.code)
            for key, value in e.headers.items():
                if key.lower() not in (
                    "transfer-encoding",
                    "connection",
                    "content-encoding",
                ):
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(error_body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(error_body)

        except urllib.error.URLError as e:
            self.send_error(502, f"无法连接后端服务: {e.reason}")

        except Exception as e:
            self.send_error(500, f"代理错误: {e}")

    # ---------- 常用公众号 JSON 管理 ----------

    def serve_gongzonghao(self):
        """返回 gongzonghao.json"""
        try:
            data = GONGZONGHAO_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
        except FileNotFoundError:
            self.send_error(404, "gongzonghao.json not found")

    def update_gongzonghao(self):
        """接收 POST body (JSON) 追加到 gongzonghao.json"""
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            self.send_error(400, "Empty body")
            return
        raw = self.rfile.read(content_length)
        try:
            new_entry = json.loads(raw)
        except json.JSONDecodeError:
            self.send_error(400, "Invalid JSON")
            return

        # Read existing data
        existing = []
        if GONGZONGHAO_FILE.exists():
            try:
                existing = json.loads(GONGZONGHAO_FILE.read_text(encoding="utf-8"))
                if not isinstance(existing, list):
                    existing = []
            except (json.JSONDecodeError, ValueError):
                existing = []

        # Dedup by fakeid
        if not any(e.get("fakeid") == new_entry.get("fakeid") for e in existing):
            existing.append({"name": new_entry.get("name", ""), "fakeid": new_entry.get("fakeid", "")})
            GONGZONGHAO_FILE.write_text(
                json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        resp = json.dumps({"ok": True}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    # ---------- 路由分发 ----------

    def do_GET(self):
        if self.path == "/gongzonghao.json":
            self.serve_gongzonghao()
        elif self.path.startswith("/api/"):
            self.proxy_api("GET")
        else:
            self.serve_index()

    def do_POST(self):
        if self.path == "/gongzonghao.json":
            self.update_gongzonghao()
        elif self.path.startswith("/api/"):
            self.proxy_api("POST")
        else:
            self.send_error(404)

    def do_PUT(self):
        if self.path.startswith("/api/"):
            self.proxy_api("PUT")
        else:
            self.send_error(404)

    def do_DELETE(self):
        if self.path.startswith("/api/"):
            self.proxy_api("DELETE")
        else:
            self.send_error(404)

    def do_OPTIONS(self):
        """预检请求 — 返回宽松的 CORS 头（兜底）"""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    # ---------- 日志 ----------

    def log_message(self, fmt, *args):
        """简洁的控制台日志格式"""
        print(f"[{self.log_date_time_string()}] {args[0]}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="本地代理服务器，解决 CORS 跨域问题")
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="监听端口 (默认: 8080)",
    )
    parser.add_argument(
        "--upstream",
        type=str,
        default="http://localhost:3000",
        help="后端 API 地址 (默认: http://localhost:3000)",
    )
    args = parser.parse_args()

    global UPSTREAM
    UPSTREAM = args.upstream.rstrip("/")

    server = HTTPServer(("0.0.0.0", args.port), ProxyHandler)
    print(f"=" * 56)
    print(f"  本地代理服务器已启动")
    print(f"  前端页面:  http://localhost:{args.port}")
    print(f"  API 上游:  {UPSTREAM}")
    print(f"  (所有 /api/* 请求将转发到上游)")
    print(f"=" * 56)
    print(f"  按 Ctrl+C 停止服务器")
    print()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务器已停止")
        server.server_close()
        sys.exit(0)


if __name__ == "__main__":
    main()
