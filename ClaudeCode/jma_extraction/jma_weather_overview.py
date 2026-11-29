"""気象庁 防災情報XML（高頻度・定時フィード）から最新の府県天気概況を抽出する。

使い方:
    python jma_weather_overview.py              # 全国の最新の天気概況をデータベースに登録
    python jma_weather_overview.py 東京 大阪     # 発表官署名・対象地域名で絞り込み
    python jma_weather_overview.py --list       # 取得できる発表官署の一覧を表示

取得結果はスクリプトと同じ階層の out フォルダにある SQLite データベース
weather_overview.db の weather_overview テーブルに登録される。
同じ発表官署・発表日時のデータは重複登録しない。
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/regular.xml"
TARGET_TITLE = "府県天気概況"
JST = timezone(timedelta(hours=9))
OUT_DIR = Path(__file__).resolve().parent / "out"
DB_PATH = OUT_DIR / "weather_overview.db"

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS weather_overview (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    report_time TEXT NOT NULL,  -- 発表日時（ISO 8601, JST）
    area        TEXT NOT NULL,  -- 対象地域
    office      TEXT NOT NULL,  -- 発表官署
    text        TEXT NOT NULL,  -- 天気概況
    fetched_at  TEXT NOT NULL,  -- 取得日時（ISO 8601, JST）
    UNIQUE (office, report_time)
)
"""

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "jmx": "http://xml.kishou.go.jp/jmaxml1/",
    "ib": "http://xml.kishou.go.jp/jmaxml1/informationBasis1/",
    "body": "http://xml.kishou.go.jp/jmaxml1/body/meteorology1/",
}


@dataclass
class FeedEntry:
    office: str
    updated: datetime
    url: str


@dataclass
class Overview:
    office: str
    area: str
    report_time: datetime
    text: str


def fetch_xml(url: str) -> ET.Element:
    req = urllib.request.Request(url, headers={"User-Agent": "jma-weather-overview/1.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return ET.fromstring(res.read())


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(JST)


def latest_entries(feed: ET.Element) -> list[FeedEntry]:
    """フィードから府県天気概況を抽出し、発表官署ごとに最新の1件だけを残す。"""
    latest: dict[str, FeedEntry] = {}
    for entry in feed.findall("atom:entry", NS):
        if entry.findtext("atom:title", "", NS) != TARGET_TITLE:
            continue
        link = entry.find("atom:link", NS)
        if link is None:
            continue
        item = FeedEntry(
            office=entry.findtext("atom:author/atom:name", "", NS),
            updated=parse_time(entry.findtext("atom:updated", "", NS)),
            url=link.get("href", ""),
        )
        current = latest.get(item.office)
        if current is None or item.updated > current.updated:
            latest[item.office] = item
    return sorted(latest.values(), key=lambda e: e.updated, reverse=True)


def fetch_overview(entry: FeedEntry) -> Overview:
    report = fetch_xml(entry.url)
    report_time = report.findtext("ib:Head/ib:ReportDateTime", "", NS)
    return Overview(
        office=report.findtext("jmx:Control/jmx:PublishingOffice", entry.office, NS),
        area=report.findtext("body:Body/body:TargetArea/body:Name", "", NS),
        report_time=parse_time(report_time) if report_time else entry.updated,
        text=(report.findtext("body:Body/body:Comment/body:Text", "", NS) or "").strip(),
    )


def collect_overviews(
    entries: list[FeedEntry], keywords: list[str] | None = None
) -> tuple[list[Overview], list[str]]:
    """各発表官署の詳細XMLを取得し、(天気概況の一覧, エラーメッセージの一覧) を返す。"""
    # 対象地域名（例: 「東京都」）でも絞り込めるよう、詳細XMLは並列でまとめて取得する
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [(entry, pool.submit(fetch_overview, entry)) for entry in entries]

    overviews: list[Overview] = []
    errors: list[str] = []
    for entry, future in futures:
        try:
            ov = future.result()
        except Exception as e:  # noqa: BLE001
            errors.append(f"[{entry.office}] 詳細の取得に失敗しました: {e}")
            continue
        if keywords and not any(k in ov.office or k in ov.area for k in keywords):
            continue
        overviews.append(ov)
    return overviews, errors


def fetch_and_save() -> tuple[int, int, list[str]]:
    """全国の最新の天気概況を取得してデータベースに登録する。

    (新規登録件数, 取得件数, 詳細取得に失敗したエラーメッセージ) を返す。
    フィードの取得やデータベース登録に失敗した場合は例外を送出する。
    """
    entries = latest_entries(fetch_xml(FEED_URL))
    overviews, errors = collect_overviews(entries)
    inserted = save_to_db(overviews) if overviews else 0
    return inserted, len(overviews), errors


def main() -> int:
    parser = argparse.ArgumentParser(description="気象庁XMLから最新の府県天気概況を取得してデータベースに登録します。")
    parser.add_argument("keywords", nargs="*", help="発表官署名・地域名の絞り込みキーワード（部分一致）")
    parser.add_argument("--list", action="store_true", help="発表官署の一覧のみ表示")
    args = parser.parse_args()

    try:
        entries = latest_entries(fetch_xml(FEED_URL))
    except Exception as e:  # noqa: BLE001
        print(f"フィードの取得に失敗しました: {e}", file=sys.stderr)
        return 1

    if args.list:
        for e in entries:
            print(f"{e.updated:%Y-%m-%d %H:%M}  {e.office}")
        return 0

    overviews, errors = collect_overviews(entries, args.keywords)
    for message in errors:
        print(message, file=sys.stderr)

    if not overviews:
        print("該当する天気概況が見つかりませんでした。", file=sys.stderr)
        return 1

    try:
        inserted = save_to_db(overviews)
    except sqlite3.Error as e:
        print(f"データベースへの登録に失敗しました: {e}", file=sys.stderr)
        return 1
    skipped = len(overviews) - inserted
    print(f"{inserted}件を {DB_PATH} に登録しました（登録済みのためスキップ: {skipped}件）。")
    return 0


def save_to_db(overviews: list[Overview], db_path: Path = DB_PATH) -> int:
    """天気概況を SQLite に登録し、新規に登録した件数を返す。

    発表官署と発表日時が同じデータが既にある場合は登録しない。
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(JST).isoformat(timespec="seconds")
    rows = [(ov.report_time.isoformat(), ov.area, ov.office, ov.text, fetched_at) for ov in overviews]
    conn = sqlite3.connect(db_path)
    try:
        with conn:  # 正常終了でコミット、例外時はロールバック
            conn.execute(CREATE_TABLE_SQL)
            before = conn.total_changes
            conn.executemany(
                "INSERT OR IGNORE INTO weather_overview"
                " (report_time, area, office, text, fetched_at) VALUES (?, ?, ?, ?, ?)",
                rows,
            )
            return conn.total_changes - before
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
