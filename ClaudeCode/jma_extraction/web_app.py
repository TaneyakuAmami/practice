"""データベースに登録した府県天気概況をブラウザで表示する Web 画面。

使い方:
    python web_app.py              # http://127.0.0.1:8000/ で起動
    python web_app.py --port 8080  # ポートを変更して起動

画面の「最新データを取得」ボタンで jma_weather_overview.py の取得・登録処理を実行できる。
標準ライブラリのみで動作する。
"""

from __future__ import annotations

import argparse
import html
import sqlite3
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from urllib.parse import parse_qs, urlencode, urlparse

from jma_weather_overview import DB_PATH, fetch_and_save

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "index.html"

# 取得処理を同時に複数実行しないためのロック
fetch_lock = threading.Lock()

# 発表官署ごとに最新の1件だけを取り出す
LATEST_SQL = """
SELECT w.report_time, w.area, w.office, w.text
FROM weather_overview AS w
WHERE w.report_time = (
    SELECT MAX(report_time) FROM weather_overview WHERE office = w.office
)
"""
ALL_SQL = "SELECT report_time, area, office, text FROM weather_overview"


def load_overviews(keyword: str, show_all: bool) -> list[sqlite3.Row]:
    """データベースから天気概況を発表日時の新しい順に取得する。"""
    if not DB_PATH.exists():
        return []
    sql = ALL_SQL if show_all else LATEST_SQL
    params: list[str] = []
    if keyword:
        sql = f"SELECT * FROM ({sql}) WHERE area LIKE ? OR office LIKE ?"
        params = [f"%{keyword}%"] * 2
    sql += " ORDER BY report_time DESC, office"
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:  # テーブル未作成
        return []
    finally:
        conn.close()


def format_time(value: str) -> str:
    try:
        return f"{datetime.fromisoformat(value):%Y年%m月%d日 %H:%M}"
    except ValueError:
        return value


def build_notice(query: dict[str, list[str]]) -> str:
    """取得ボタン実行後にリダイレクトされたときの結果メッセージを作る。"""
    status = query.get("status", [""])[0]

    def num(name: str) -> int:
        try:
            return int(query.get(name, ["0"])[0])
        except ValueError:
            return 0

    if status == "ok":
        message = f"最新データを取得しました（取得 {num('fetched')}件 ／ 新規登録 {num('inserted')}件）。"
        if num("failed"):
            message += f" {num('failed')}件は詳細の取得に失敗しました。"
            return f'<p class="notice warn">{message}</p>'
        return f'<p class="notice ok">{message}</p>'
    if status == "busy":
        return '<p class="notice warn">取得処理を実行中です。しばらく待ってから再度お試しください。</p>'
    if status == "error":
        return '<p class="notice error">データの取得に失敗しました。時間をおいて再度お試しください。</p>'
    return ""


def run_fetch() -> dict[str, str]:
    """取得・登録処理を実行し、結果をリダイレクト先のクエリとして返す。"""
    if not fetch_lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        inserted, fetched, errors = fetch_and_save()
    except Exception as e:  # noqa: BLE001
        print(f"データの取得に失敗しました: {e}", file=sys.stderr)
        return {"status": "error"}
    finally:
        fetch_lock.release()
    for message in errors:
        print(message, file=sys.stderr)
    return {"status": "ok", "fetched": str(fetched), "inserted": str(inserted), "failed": str(len(errors))}


def render_page(keyword: str, show_all: bool, notice: str = "") -> str:
    rows = load_overviews(keyword, show_all)
    if rows:
        cards = "\n".join(
            '<article class="card">'
            f"<h2>{html.escape(r['area'] or r['office'])}</h2>"
            f'<p class="meta">{format_time(r["report_time"])} 発表 ／ {html.escape(r["office"])}</p>'
            f'<p class="text">{html.escape(r["text"])}</p>'
            "</article>"
            for r in rows
        )
        summary = f"{len(rows)}件の天気概況"
    elif not DB_PATH.exists():
        cards = '<p class="empty">データがありません。「最新データを取得」ボタンを押してください。</p>'
        summary = ""
    else:
        cards = '<p class="empty">該当する天気概況が見つかりませんでした。</p>'
        summary = "0件"

    template = Template(TEMPLATE_PATH.read_text(encoding="utf-8"))
    return template.safe_substitute(
        keyword=html.escape(keyword, quote=True),
        all_checked="checked" if show_all else "",
        all_value="1" if show_all else "",
        summary=summary,
        notice=notice,
        cards=cards,
    )


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        if url.path != "/":
            self.send_error(404, "Not Found")
            return
        query = parse_qs(url.query)
        keyword = query.get("q", [""])[0].strip()
        show_all = query.get("all", [""])[0] == "1"
        body = render_page(keyword, show_all, build_notice(query)).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/fetch":
            self.send_error(404, "Not Found")
            return
        length = int(self.headers.get("Content-Length") or 0)
        form = parse_qs(self.rfile.read(length).decode("utf-8"))
        result = run_fetch()
        # 検索条件を引き継いで一覧画面に戻す（再読み込みで二重実行されないようリダイレクトする）
        params = {k: form[k][0] for k in ("q", "all") if form.get(k, [""])[0]}
        params.update(result)
        self.send_response(303)
        self.send_header("Location", "/?" + urlencode(params))
        self.send_header("Content-Length", "0")
        self.end_headers()


def main() -> None:
    parser = argparse.ArgumentParser(description="府県天気概況を表示する Web 画面を起動します。")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"http://{args.host}:{args.port}/ で起動しました（Ctrl+C で終了）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
