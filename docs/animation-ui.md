# 動圖轉換

在 Image Toolbox 左側的「圖片資訊」下方選擇「動圖轉換」。首次進入頁面會檢查選用依賴。開啟影片時才載入原生解碼器、啟動媒體工作及建立短暫的時間索引。安裝方式與目前支援的平台見 [動圖核心](animation-core.md)。

## 操作

- 按「開啟影片」或將影片拖到預覽區。可並排、只看原始影片或只看輸出，使用同步檢視、滾輪縮放、平移、適應視窗和 100% 檢視。按 F11 或「全螢幕」會切換主視窗。
- 空白鍵播放／暫停，左右方向鍵逐格切換。預覽速度和循環與輸出參數各自獨立。拖曳時間軸的把手，或輸入毫秒精度的起點和終點。Ctrl／Command 加滾輪可在游標位置縮放，滾輪及水平捲軸可平移。範圍外的播放位置會在輸出預覽中標示。
- 設定 GIF、APNG 或動態 WebP。各格式獨立保存解析度、影格率、播放速度、倒放、循環及專屬的編碼選項。使用「產生預覽」查看實際編碼結果。變更與輸出有關的參數或片段後會標示過期，原有編碼快照可在參數相符時重用。
- 「匯出動圖」使用所選資料夾、檔名與格式。同名檔案會自動加上序號。底部顯示整體及階段進度、耗時與可估算的剩餘時間。「輸出結果」提供開檔、在瀏覽器開啟及在資料夾顯示。
- 「更多」提供重設頁面設定，以及由 FFmpeg 先建立實際媒體檔再解碼的示範影片。示範可播放、逐格及裁切，與原本的示範操作相同，匯出入口停用。
- 關閉影片或切到其他頁面會停止播放、取消正在進行的工作，並釋放影片、縮圖、已驗證預覽和暫存。已發佈的輸出檔可在選定的資料夾繼續使用。介面偏好依「記住參數」設定保存，來源與處理結果清單不寫入設定。

## 測試

```powershell
$env:QT_QPA_PLATFORM = 'offscreen:configfile=tests/offscreen.json'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B -m pytest -q tests/animation
```

iPhone 測試樣本環境變數與來源見 [跨平台基線](windows-cross-platform-baseline.md)。一般圖片工作量沿用 `scripts/windows_baseline.py`。另可執行 `scripts/windows_animation_ui.py --runs 3`，測量進頁、讀取固定影片、匯出及釋放會話前後的 Windows 程序資源。

整合後的回歸、Windows 崩潰排查及前後效能數據見 [Windows x64 動圖頁面整合驗證](windows-animation-ui-validation.md)。

Apple Silicon 的原生影片工具、Finder／瀏覽器動作、實體高 DPI 及原生全螢幕行為需在實機驗收。macOS 13 仍提供一般圖片工具，動圖需要 macOS 14 以上。
