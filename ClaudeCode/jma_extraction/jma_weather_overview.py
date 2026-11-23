"""気象庁 防災情報XML（高頻度・定時フィード）から最新の府県天気概況を抽出する。

使い方:
    python jma_weather_overview.py              # 全国の最新の天気概況を out フォルダにCSV出力
    python jma_weather_overview.py 東京 大阪     # 発表官署名・対象地域名で絞り込み
    python jma_weather_overview.py --list       # 取得できる発表官署の一覧を表示

CSVはスクリプトと同じ階層の out フォルダに
weather_overview_YYYYMMDD_HHMMSS.csv という名前で保存される。
"""

from __future__ import annotations

import argparse
import csv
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
CSV_HEADER = ["発表日時", "対象地域", "発表官署", "天気概況"]
OUT_DIR = Path(__file__).resolve().parent / "out"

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


def main() -> int:
    parser = argparse.ArgumentParser(description="気象庁XMLから最新の府県天気概況を表示します。")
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

    # 対象地域名（例: 「東京都」）でも絞り込めるよう、詳細XMLは並列でまとめて取得する
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [(entry, pool.submit(fetch_overview, entry)) for entry in entries]

    overviews: list[Overview] = []
    for entry, future in futures:
        try:
            ov = future.result()
        except Exception as e:  # noqa: BLE001
            print(f"[{entry.office}] 詳細の取得に失敗しました: {e}", file=sys.stderr)
            continue
        if args.keywords and not any(k in ov.office or k in ov.area for k in args.keywords):
            continue
        overviews.append(ov)

    if not overviews:
        print("該当する天気概況が見つかりませんでした。", file=sys.stderr)
        return 1

    path = write_csv(overviews)
    print(f"{len(overviews)}件を {path} に出力しました。")
    return 0


def write_csv(overviews: list[Overview]) -> Path:
    """out フォルダに実行日時入りのファイル名でCSVを保存し、そのパスを返す。"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"weather_overview_{datetime.now(JST):%Y%m%d_%H%M%S}.csv"
    # Excelで開いても文字化けしないようBOM付きUTF-8で保存する
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADER)
        for ov in overviews:
            writer.writerow([ov.report_time.isoformat(), ov.area, ov.office, ov.text])
    return path


if __name__ == "__main__":
    sys.exit(main())
