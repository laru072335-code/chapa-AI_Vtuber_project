"""
ネット上のDBにアクセスするためのログイン処理
"""

import http.server
import json
import socketserver
import threading
import urllib.parse
import webbrowser

auth_token = None


class TimeoutHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        parsed_path = urllib.parse.urlparse(self.path)

        # フラグメント(#token=...)はブラウザがサーバーへ送らないため、
        # まずはHTMLを返してJS側から /token (POST) へ送ってもらう
        if parsed_path.path == "/callback":
            self.send_response(200)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            response_html = """
            <!doctype html>
            <html>
                <head>
                    <meta charset="utf-8" />
                </head>
                <body style="text-align: center; font-family: sans-serif; padding-top: 50px;">
                    <h2>認証処理中...</h2>
                    <p id="status">トークンを受け取っています。</p>
                    <script>
                        (async () => {
                            const statusEl = document.getElementById("status");
                            const hash = window.location.hash.startsWith("#")
                                ? window.location.hash.slice(1)
                                : "";
                            const params = new URLSearchParams(hash);
                            const token = params.get("token");

                            // URLフラグメントを消して履歴や画面上に残しにくくする
                            if (window.location.hash) {
                                history.replaceState(
                                    null,
                                    "",
                                    window.location.pathname + window.location.search
                                );
                            }

                            if (!token) {
                                statusEl.textContent = "トークンが見つかりませんでした。アプリに戻ってやり直してください。";
                                return;
                            }

                            try {
                                const res = await fetch("/token", {
                                    method: "POST",
                                    headers: { "Content-Type": "application/json" },
                                    body: JSON.stringify({ token }),
                                });
                                if (!res.ok) {
                                    throw new Error("Failed to send token");
                                }
                                document.body.innerHTML = `
                                    <h2>認証が完了しました！</h2>
                                    <p>このウィンドウを閉じて、アプリに戻ってください。</p>
                                `;
                                window.close();
                            } catch (err) {
                                statusEl.textContent = "アプリへのトークン送信に失敗しました。";
                            }
                        })();
                    </script>
                </body>
            </html>
            """
            self.wfile.write(response_html.encode("utf-8"))
            return

        # 「ブラウザが閉じられた（またはキャンセルされた）」場合に明示的にサーバーへ教えるためのエンドポイント
        elif parsed_path.path == "/cancel":
            self.send_response(200)
            self.end_headers()
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        self.send_error(404, "Not Found")

    def do_POST(self):
        global auth_token
        parsed_path = urllib.parse.urlparse(self.path)

        if parsed_path.path == "/token":
            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length)

            try:
                data = json.loads(raw_body.decode("utf-8"))
                token = data.get("token")
            except (UnicodeDecodeError, json.JSONDecodeError):
                self.send_error(400, "Invalid JSON")
                return

            if not token or not isinstance(token, str):
                self.send_error(400, "Missing token")
                return

            auth_token = token
            self.send_response(200)
            self.send_header("Content-type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"status": "ok"}')

            # トークンを受け取ったあとにシャットダウン
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        self.send_error(404, "Not Found")

    def log_message(self, format, *args):
        pass


class ThreadingHTTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True

    # タイムアウト時に呼び出されるメソッド
    def handle_timeout(self):
        print("\n[タイムアウト] 一定時間操作がなかったため、ログイン処理を中断します。")
        self.shutdown()


def login(url: str):
    global auth_token
    auth_token = None

    with ThreadingHTTPServer(("localhost", 0), TimeoutHTTPRequestHandler) as httpd:
        httpd.timeout = 60.0  # タイムアウト時間
        port = httpd.server_address[1]

        redirect_uri = f"http://localhost:{port}/callback"
        login_url = (
            f"{url}/login?redirect_uri="
            f"{urllib.parse.quote(redirect_uri, safe='')}"
        )

        print(f"ブラウザを開いて認証を行います（制限時間: 1分）: {login_url}")
        webbrowser.open(login_url)

        # サーバー稼働（タイムアウトまたはリクエスト完了で終了）
        httpd.serve_forever()

    return auth_token


if __name__ == "__main__":
    print("ログイン処理を開始します...")
    token = login("https://chapa-api-three.vercel.app")

    if token:
        print(f"\n[成功] 取得したトークン: {token}")
    else:
        print("\n[中断/失敗] ログインが完了しませんでした。")
