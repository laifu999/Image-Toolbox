# Image Toolbox v1.1.0 跨平台基線

## 來源與範圍

基線程式為合併提交 `0527e3182dc63fd96c36f8ecd3b61a7d21317880`。第一親代 `033c6ac` 保留 Apple 增益圖 JPEG／MPO 的 SDR 主影像處理，且包含 `f627810` 的 macOS 回歸修正。第二親代 `0a16ac7` 保留 `main` 的提交紀錄。合併後的忽略規則涵蓋兩邊的規則，包括 `.venv-macos/`、`build/`、`dist/`、`.DS_Store`、`*.app/`、`*.exe`、`*.dmg` 和 `ImageOutput/`。

`codex/integrate-macos-support` 使用獨立 Git 工作樹。`feature/apple-style-ui` 使用原專案目錄。動圖核心後續在獨立開發分支移植。頁面等新版 Apple／macOS 極簡介面完成後再接入，沿用其配色、字體、圖示、圓角、按鈕、間距、深淺主題與介面縮放，遵循新版介面不使用玻璃特效的設計。

## Windows x64 回歸

Windows 11 組建 26200，Python 3.11.9，PySide6 Essentials／shiboken6 6.10.2，Pillow 13.0.0，pillow-heif 1.9.0。執行完整 unittest 探索，共 65 項，64 項通過，POSIX socket 目錄權限測試略過，耗時 81.155 秒，退出碼 0。`pip check` 退出碼 0。

覆蓋圖片格式轉換、壓縮、尺寸調整、重新命名、圖片資訊與中繼資料、批次進度與背景工作、取消、輸出防覆蓋及暫存清理、工作中關閉、單一實例轉送與重啟。登錄測試使用記憶體替身，捷徑測試指向暫存目錄，Qt 剪貼簿測試使用離屏程序內的剪貼簿。

Apple JPEG 測試由 Pillow 產生實際 JPEG/MPO 容器與 Apple XMP，也覆蓋無法確認為 SDR 主照片的 MPO。真實 HEIC 檔案使用 PhotoPrism 原檔，PNG／JPG 輸出與 ICC 驗證通過，iPhone 15 Pro 樣本另外確認 HDR 輔助影像。增益圖 JPEG／MPO 的驗證範圍為可重建的容器測試樣本。真實相機樣本的驗證範圍為下列兩張 HEIC。這輪使用 Windows，macOS 原生與 APFS 行為以該平台後續驗收為準。

| 真實 HEIC 樣本 | SHA-256 |
| --- | --- |
| [iPhone X IMG_3982.heic](https://dl.photoprism.app/samples/Brands/Apple/Apple%20iPhone%20X/) | `e6d7f24462ad998f29bcac8a89cf492093bdafc2f2766470d0dca32bf02ce4aa` |
| [iPhone 15 Pro iphone_15_pro.heic](https://dl.photoprism.app/samples/Brands/Apple/Apple%20iPhone%2015%20Pro/) | `c68e438f92341da271a731a059113db9395366f4c2f78ead5ded64deba7de463` |

```powershell
$env:QT_QPA_PLATFORM = 'offscreen:configfile=tests/offscreen.json'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:IMAGE_TOOLBOX_IPHONE_X = 'C:\path\IMG_3982.heic'
$env:IMAGE_TOOLBOX_IPHONE_15_PRO = 'C:\path\iphone_15_pro.heic'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B -m pip check
```

## Windows x64 效能

每輪啟動獨立程序，走正常應用程式入口並使用離屏 Qt、100% 介面縮放和獨立暫存設定。啟動時間由父程序呼叫子程序前量至主視窗首個排程事件。閒置取啟動後約五秒的程序 CPU 時間比率，100% 代表一個邏輯核心。記憶體在閒置取樣結束時量測，以 Windows 工作集和私有認可量表示。系統的檔案快取維持正常狀態。

固定素材為程式用種子 110 產生的 24 張 JPEG，包含 6 張 4000 × 3000 及 18 張 1600 × 1200。匯入計算清單完成與首張可預覽各自的耗時。每輪再選取 5 張未快取的大圖，接著重選 4 張已快取的大圖。批次透過一般圖片轉換工作池將 24 張 JPEG 轉成 WebP，畫質 90，計時至批次完成。每輪檢查輸出數量、結果預覽及工作結束。五輪共包含 25 筆未快取預覽及 20 筆已快取預覽。原始資料含每輪數值及素材指紋。

| 指標 | 中位數 | 最小–最大 |
| --- | ---: | ---: |
| 啟動到首個主視窗事件 | 709.2 ms | 701.8–755.6 ms |
| 閒置 CPU（單邏輯核心） | 0.31% | 0.00–0.31% |
| 閒置工作集 | 89.39 MiB | 89.38–90.05 MiB |
| 閒置私有認可量 | 57.30 MiB | 57.27–58.11 MiB |
| 匯入 24 張至清單 | 10.32 ms | 8.04–11.36 ms |
| 匯入至首張預覽 | 141.0 ms | 131.7–147.6 ms |
| 新 12 MP 原圖預覽 | 135.8 ms | 126.7–159.6 ms |
| 已快取 12 MP 原圖預覽 | 0.55 ms | 0.31–0.95 ms |
| 24 張 JPEG → WebP | 15.55 秒 | 15.25–15.94 秒 |

[原始量測 JSON](windows-x64-baseline.json)

```powershell
.\.venv\Scripts\python.exe -B scripts/windows_baseline.py --runs 5 --output windows-x64-baseline.json
```

## 下一階段的影片依賴

| 依賴 | Windows x64 | macOS ARM64 |
| --- | --- | --- |
| PyAV | PyPI 的 `av 18.1.1` 提供 CPython 3.11 相容的 x64 wheel，作為原核心相容性基準。 | 同版原生 ARM64 wheel 最低為 macOS 14。macOS 13 優先評估從同版 PyAV 與 FFmpeg 8.x 建立目標為 13 的 ARM64 wheel，於 macOS 13 驗證包含相依 dylib 在內的載入與編解碼。 |
| NumPy | `2.4.6` 有 CPython 3.11 x64 wheel。 | `2.4.6` 有 CPython 3.11 的 macOS 11+ ARM64 wheel，另提供 14+ 的建置。 |
| FFmpeg／FFprobe | 選擇同一支援版本的原生 x64 工具對，由 Image Toolbox 的媒體工具目錄管理，供 `ffprobe` 和 GIF 色盤編碼使用。Gyan 是 FFmpeg 官方下載頁列出的 Windows 來源。 | 選擇同版、架構為 ARM64 的工具對。較新的 macOS 可評估 Homebrew 的 `ffmpeg@8`。macOS 13 以能驗證最低版本與 dylib 的原生建置為準，另在實機驗證架構、版本、媒體 JSON、GIF 編碼及 `palettegen`／`paletteuse`。 |

PyAV wheel 所含的是 FFmpeg 函式庫。獨立的 `ffmpeg` 和 `ffprobe` 仍是既有動圖核心的執行依賴。媒體工具預設從 Image Toolbox 專用目錄取得，可提供明確的使用者指定路徑。GIF Studio 的跨專案絕對路徑會由本程式的工具查找取代。版本與來源驗證後再鎖定候選，並維持 CPU 解碼和編碼路徑。

Windows 另以隔離環境驗證 PyAV 18.1.1、NumPy 2.4.6 及由 Gyan 下載的 FFmpeg／FFprobe 8.1.2 essentials x64 工具對。ZIP SHA-256 與來源相符，兩個工具的 PE 架構均為 x64。FFprobe 成功讀取測試 MP4，PyAV／NumPy 取得四張 RGBA 影格，GIF 經色盤濾鏡編碼後由 FFprobe 確認四張實際影格。正式動圖版本仍以後續的三格式及跨平台驗收為準。 [Gyan 8.1.2 發行版](https://github.com/GyanD/codexffmpeg/releases/tag/8.1.2)

macOS 13 的圖片功能維持現有依賴與平台下限。若原生影片依賴尚未驗證，可先讓該版本的動圖頁顯示媒體依賴不相容，並把 macOS 14+ 動圖支援列為另一項明確的發行選擇。Qt、Pillow、pillow-heif 和現有 ARM64 打包設定沿用基線。[*PyAV 18.1.1*](https://pypi.org/project/av/18.1.1/#files) · [PyAV 原始碼建置說明](https://github.com/PyAV-Org/PyAV/blob/v18.1.1/docs/overview/installation.rst) · [NumPy 2.4.6](https://pypi.org/project/numpy/2.4.6/#files) · [FFmpeg 下載來源](https://ffmpeg.org/download.html) · [Homebrew ffmpeg@8](https://formulae.brew.sh/formula/ffmpeg@8)

影片模組、原生依賴、程序和快取延至首次使用動圖頁才初始化。核心移植保留 SQLite 時間索引、最新請求優先的預覽、有界編碼佇列、APNG／WebP 局部更新、倒放磁碟暫存和經驗證的輸出快取。驗收沿用這份圖片基線，另記錄進入動圖頁、匯入來源和釋放來源後的資源用量。
