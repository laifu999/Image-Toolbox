# Windows x64 動圖頁面整合驗證

整合提交 `abdb5f6` 保留動圖核心 `b4cfa33` 和 Apple 極簡前端 `bb2955c` 的歷史。動圖頁面使用既有編碼器及共用 Apple 介面元件。

## 原生存取違規

2026-12-13 22:13:32（UTC+8），Windows 系統記錄出現 `Application Popup` 事件 26，記錄編號 `158654`。`python.exe` 的指令 `0x00007FF98A2CE7FC` 嘗試讀取 `0xFFFFFFFFFFFFFFFF`。同時段的 Application 1000／1001 事件及 WER 報告中查無此程序的故障模組或傾印檔，無法確認是哪個 DLL 觸發。最初命令如下，使用 Qt 離屏平台。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/animation
```

整合修正前以獨立程序縮小至 `test_animation_controller.py` 後接 `test_animation_ui.py::test_lazy_navigation_and_missing_dependencies_preserve_image_tools`。原生錯誤碼為 `0xC0000005`（`-1073741819`）。Python 堆疊停在第一項動圖頁面測試的 `QApplication.processEvents()`，當時正在處理進頁事件。這次發生在測試執行中，與先前離屏測試在退出時出錯的階段不同。缺少原生堆疊，兩者是否共用同一故障模組仍待確認。

獨立的 Python 程序確認，原版工作執行緒在 `join()` 後仍透過繫結方法持有 Qt 接收物件。修正版在等待工作結束後清除該引用，接收物件即可釋放。影格轉換同時將像素緩衝區保持到 `QImage.copy()` 完成，以確保傳往 Qt 的影像有自己的資料。關閉會先取消請求與取消監看，然後等待探查、預覽、縮圖與編碼執行緒，接著關閉解碼器、SQLite 資源與日誌、清理暫存，最後由 Qt 所屬執行緒移除服務物件。已新增結束執行緒後接收物件可釋放的回歸測試。

## 離屏驗證

```powershell
$env:QT_QPA_PLATFORM = 'offscreen:configfile=tests/offscreen.json'
.\.venv\Scripts\python.exe -X faulthandler -B -m pytest -q -p no:cacheprovider tests/animation
.\.venv\Scripts\python.exe -X faulthandler -B -m unittest discover -s tests
.\.venv\Scripts\python.exe -X faulthandler -B -m pip check
```

圖片回歸使用基線同一組 iPhone X 與 iPhone 15 Pro 原始 HEIC。樣本 SHA-256 和環境變數見 [跨平台基線](windows-cross-platform-baseline.md)。動圖介面測試另外在 `QT_SCALE_FACTOR=1.5` 下執行。修正後各組於獨立程序啟用 `faulthandler`，保留 Windows 錯誤報告的預設行為並核對程序退出碼。

動圖 157 項通過，包含原有 147 項、9 項介面測試及 1 項資源釋放回歸。圖片 65 項中 64 項通過，原有 POSIX 權限測試在 Windows 依平台條件略過。1.5 倍離屏縮放下，9 項介面測試通過。`pip check` 通過。上述程序均以退出碼 0 結束。

## 一般圖片功能

固定 24 張 JPEG 素材，沿用 `scripts/windows_baseline.py`，每階段各執行五輪。表格記錄中位數。工作集和私有認可量的含義與原基線相同。量測涵蓋兩次整合的累積差異，共用 Apple 前端也在第三階段納入。

| Windows 離屏中位數 | 第一階段 | 第二階段 | 第三階段 |
| --- | ---: | ---: | ---: |
| 啟動到首個視窗事件 | 709.2 ms | 716.7 ms | 624.4 ms |
| 閒置 CPU（單邏輯核心） | 0.31% | 0.31% | 0.31% |
| 閒置工作集 | 89.39 MiB | 89.39 MiB | 86.79 MiB |
| 閒置私有認可量 | 57.30 MiB | 57.31 MiB | 54.56 MiB |
| 匯入 24 張至清單 | 10.32 ms | 9.60 ms | 10.22 ms |
| 匯入至首張預覽 | 141.0 ms | 132.2 ms | 127.8 ms |
| 新 12 MP 原圖預覽 | 135.8 ms | 130.7 ms | 123.8 ms |
| 已快取 12 MP 原圖預覽 | 0.55 ms | 0.50 ms | 0.53 ms |
| 24 張 JPEG → WebP | 15.55 s | 15.19 s | 14.44 s |

[第一階段原始資料](windows-x64-baseline.json) · [第二階段原始資料](windows-x64-animation-core.json) · [第三階段原始資料](windows-x64-animation-ui-images.json)

## 動圖工作量

`scripts/windows_animation_ui.py` 以固定的 320 × 180、30 FPS、60 格影片執行三輪。各輪使用獨立程序。表格記錄中位數，進頁及清除來源均包含等待介面完成的時間。

| 畫面狀態 | 工作集 | 私有認可量 |
| --- | ---: | ---: |
| 圖片頁 | 86.36 MiB | 54.52 MiB |
| 進入空白動圖頁 | 100.82 MiB | 66.04 MiB |
| 載入影片且有預覽 | 131.32 MiB | 96.21 MiB |
| 清除影片會話後 | 124.98 MiB | 88.96 MiB |

進頁 259.3 ms，開檔至預覽 343.8 ms，清除影片會話 45.0 ms。GIF、APNG、WebP 實際編碼預覽分別耗時 0.730、0.221、0.239 秒，重用驗證後預覽匯出分別耗時 16.6、17.0、15.8 ms。清除後 PyAV／NumPy 原生模組仍駐留於程序。讀取器、影片會話、工作執行緒與暫存已釋放。

Windows NumPy 初次載入時，這個工作量觀察到 OpenBLAS 預設工作執行緒讓載入影片後的私有認可量達約 450 MiB。初次載入 PyAV 前，動圖核心現在以 `OPENBLAS_NUM_THREADS=1` 作為預設，仍接受使用者設定。該預設在開始實際影片處理時才套用。 [OpenBLAS 執行環境變數](https://www.openmathlib.org/OpenBLAS/docs/runtime_variables/) · [動圖量測原始資料](windows-x64-animation-ui-media.json)

## 人工驗收

在 Windows 實機檢查高 DPI、跨螢幕縮放、原生拖放、全螢幕、檔案選擇器及 Explorer／瀏覽器開啟結果。在 Apple Silicon 實機檢查 macOS 14 以上動圖依賴與媒體輸出、macOS 13 圖片功能與動圖依賴提示、原生 Command 快捷鍵、Finder 開啟結果及系統外觀切換。以長影片及實體螢幕確認時間軸和實際播放流暢度。
