@echo off
setlocal

rem 気象庁「最新の1時間降水量（全観測所）」CSVをダウンロードして csv フォルダに保存する

set "URL=https://www.data.jma.go.jp/stats/data/mdrr/pre_rct/alltable/pre1h00_rct.csv"
set "OUT_DIR=%~dp0csv"
set "OUT_FILE=%OUT_DIR%\pre1h00_rct.csv"

if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"

echo ダウンロード中: %URL%
curl.exe -f -s -S -L -o "%OUT_FILE%" "%URL%"
if errorlevel 1 (
    echo ダウンロードに失敗しました。
    endlocal
    exit /b 1
)

echo 保存しました: %OUT_FILE%
endlocal
exit /b 0
