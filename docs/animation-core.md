# 動圖轉換核心

## 服務介面

第二階段的實作位於 `app/animation/`。圖片程式的入口、主視窗、導覽列與樣式無需引用此套件。建立 `MediaBackend` 只建立非視覺 Qt 訊號，首次呼叫 `open_source()` 才建立工作區和來源工作。預覽、縮圖與編碼各自在收到工作後啟動。使用 QApplication 或 QCoreApplication 的擁有執行緒管理控制器生命週期，結束時呼叫 `close()` 或使用 context manager。

- `open_source()` 會在背景取得影片資訊及 SQLite 時間索引。`sourceReady` 提供來源與世代。檔案變更或消失時，控制器取消工作、讓快取失效，並發出 `sourceInvalidated`。可使用 `TimelineState` 取得原有的裁切、逐格、播放速度及所選範圍循環狀態。
- `request_frame()` 以來源毫秒或明確索引讀取原片及已驗證輸出。`request_thumbnails()` 依可見區間要求縮圖。兩者各保留一項執行中與一項待處理請求，訊號會回傳呼叫端識別值供頁面捨棄過時結果。原圖與縮圖快取分別約 64 MiB 與 24 MiB，單張影格可能超過個別快取上限。
- `generate_preview()` 與 `export()` 接受以來源時間表示的存檔設定快照。`FormatSettings.resize_custom()` 保留比例鎖定，含旋轉及像素長寬比。輸出支援 GIF、APNG、動態 WebP，保留原始或自訂 FPS、速度、倒放、循環與各格式的壓縮設定。GIF 沿用色盤與抖色流程，APNG／WebP 沿用串流封裝、差分影格、有界編碼工作和精確快取。倒放維持磁碟暫存。
- `progressUpdated` 提供階段、實際完成量、整體百分比、耗時、編碼速度及可估計時的剩餘時間。缺少相同工作條件的量測時，整體剩餘時間可以未知。相同來源內容與設定可重用完整的已驗證預覽。估時資料只保留在目前會話記憶體。
- 匯出先校驗複本，再使用 Image Toolbox 的原子安全發佈。同名輸出會自動加上 `_1`、`_2`。指定來源本身或其硬連結會被拒絕。取消會停止媒體子程序並回收工作暫存。PyAV 和 Pillow 中正在執行的原生呼叫需要先返回，取消才會完成。可傳入 `log_path` 記錄診斷，日誌會在服務關閉時釋放。
- 日期時間、檔名、畫質選項與進度階段由未來的 Apple／macOS 極簡頁面呈現。播放、縮圖及工件回傳不依賴 GIF Studio 原本的視窗。

## 安裝與驗證

圖片基本安裝沿用 `requirements.txt`。動圖條件為 Python 3.11、Windows x64 或 macOS 14+ 原生 ARM64。PyAV 18.1.1 的公開 ARM64 wheel 最低為 macOS 14。macOS 13 可繼續使用原有圖片功能。未使用動圖前，圖片入口不載入 PyAV 或 NumPy。

Windows 開發環境執行以下命令。安裝指令會從 Gyan 的 8.1.2 發行版取得工具組，先校驗 ZIP，再解出兩個 x64 執行檔與授權文件。重跑會驗證既有工具組。離線環境可搭配 `--windows-archive` 指定同一份已下載的 ZIP。

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-animation.txt
.\.venv\Scripts\python.exe -m app.animation.dependencies --install
.\.venv\Scripts\python.exe -m app.animation.dependencies
.\.venv\Scripts\python.exe -m pip check
```

macOS 使用原生 3.11 與可獨立執行的 ARM64 FFmpeg／FFprobe 8.1.x 同版工具組。建議從 FFmpeg 8.1.x 正式原始碼建置或選用有可追溯校驗的原生工具組。核對發布者的簽章／SHA-256，或記錄自己建置的來源與檔案 SHA-256。命令接受兩個工具及其各自的 SHA-256，複製後驗證 ARM64、版本、GIF 編碼器及色盤濾鏡。Apple Silicon 實際編解碼仍待實機驗收。

```sh
.venv-macos/bin/python -m pip install --only-binary=:all: -r requirements-animation.txt
.venv-macos/bin/python -m app.animation.dependencies --install \
  --mac-ffmpeg /path/to/ffmpeg '<ffmpeg SHA-256>' \
  --mac-ffprobe /path/to/ffprobe '<ffprobe SHA-256>'
.venv-macos/bin/python -m app.animation.dependencies
```

工具放在 `.media-tools/<platform>/`，由本專案管理及忽略。程式不搜尋其他軟體目錄，也不會在開始轉換時下載工具。兩平台均使用 CPU 處理。既有封裝配置及圖片依賴沿用第一階段基線。

## 第三方來源與校驗

- 安裝指令供本機使用。若要隨軟體附帶編解碼器或工具組，請先確認[第三方授權與發布範圍](../THIRD_PARTY_NOTICES.md)。
- Windows FFmpeg／FFprobe 為 [Gyan 8.1.2 essentials x64](https://github.com/GyanD/codexffmpeg/releases/tag/8.1.2)。ZIP SHA-256 為 `db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec`。工具組附 GPL 第 3 版授權文件。其原始碼版本及組態見發行頁與 FFmpeg 的版本輸出。macOS 工具的授權依選定建置的組態及其附帶文件。 [FFmpeg 原始碼與簽章](https://ffmpeg.org/download.html) · [FFmpeg 授權](https://ffmpeg.org/legal.html)
- PyAV 採 BSD-3-Clause；wheel 包含 FFmpeg 共享程式庫及其授權資訊。NumPy 專案採 BSD-3-Clause，其 wheel 也包含第三方授權。PyPI 檔案頁有各平台 wheel 的 SHA-256，可先用 `pip download --only-binary=:all:` 取得目標 wheel 再核對。 [PyAV 18.1.1](https://pypi.org/project/av/18.1.1/#files) · [NumPy 2.4.6](https://pypi.org/project/numpy/2.4.6/#files)

## 測試與既有範圍

動圖測試沿用 GIF Studio 的合成真影片及框架無關案例，並加入來源變更、快取、實際匯出、並行同名輸出、取消與清理及缺少可選模組時的圖片功能測試。原有真正 iPhone HEIC、Apple 增益圖 JPEG 與其他圖片測試沿用 [跨平台基線文件](windows-cross-platform-baseline.md) 的指令與素材。

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-animation-dev.txt
.\.venv\Scripts\python.exe -B -m pytest -q tests/animation
```

媒體限制沿用 GIF Studio，包括 HDR／高位元深度／標記的廣色域影片、GIF 部分透明與各格式的延遲和容量上限。音訊播放及介面功能留給新版前端。macOS 原生編碼及 APFS 以實機回歸為準。安全發佈沿用現有檔案系統機制，在 macOS 需要輸出卷支援硬連結。
