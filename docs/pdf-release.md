# PDF 轉 Markdown 使用與驗收

## Windows x64

使用 Windows 11 x64 和 64 位元 Python 3.11.9。Windows ZIP 內含主程式原始碼、介面資源和安裝腳本。完整解壓後先執行 install.bat，再用 start.vbs 開啟。PDF 解析引擎是選用項目，從「管理引擎」分別安裝引擎、下載模型。首次下載需要網路，不需要 API Key。確認兩組模型皆就緒後可離線解析，未就緒時請檢查管理視窗，不會切換至雲端。

| 選項 | 使用方式 |
| --- | --- |
| 解析品質 | 預設 Standard。Flash 適合快速擷取、Basic 適合較低資源裝置、Advanced 適合較難的版面，可能花更多時間。 |
| 指定頁碼 | 從 1 起算，輸入單頁或連續範圍，如 2 或 1-5。超出範圍的檔案會標為失敗，其他檔案繼續處理。 |
| 強制 OCR | 掃描件或文字層有誤時可勾選。執行紀錄顯示引擎回報的 parse_mode。文字、公式與表格仍需人工校對。 |
| 運算裝置 | 預設自動選擇，可指定 CPU 或 GPU。裝置不可用時看錯誤說明，再手動調整。 |
| 輸出 | Markdown 與 JSON 可搭配 images 資料夾。ZIP 內含 Markdown 和選擇保留的圖片。圖片預設 PNG，也支援 JPEG（透明處轉白底）、WebP。 |
| 檢視與取消 | 原始頁面可前後翻頁。結果以純文字顯示，長文件僅預覽前 1 MiB。取消會停止目前工作並略過剩餘檔案，保留已完成輸出。 |

### 路徑及移除

- 新安裝使用 `%LOCALAPPDATA%\Image Toolbox\MinerU\4.4.6`。原專案已有可寫入的 `.mineru\4.4.6` 時優先沿用，不複製或移動虛擬環境。從另一個目錄啟動新解壓的副本時，該副本不會搜尋其他專案目錄。
- 以管理視窗顯示的位置為準。更新／修復會下載核准版本，暫時需要新舊兩份空間。成功後才切換。移除採資源回收筒，清空前仍占磁碟空間。若資料夾含額外文件而被保護，先另行保存文件再重試。移除主程式前請先在管理視窗移除不再使用的擴充功能，留意其他共用使用者環境的安裝副本。
- 請勿將 PDF 及輸出放入引擎或模型目錄。來源唯讀時請選其他可寫入的位置。Windows 路徑包含空格或繁中可直接選取；超長路徑若受外部元件或檔案總管限制，可改用較短的本機路徑。過長的檔名會縮短以保留副檔名及衝突序號。
- [MinerU 4.4.6 授權原文](MinerU-4.4.6-LICENSE.md)、[依賴授權索引](mineru-dependencies.md)、[模型版本與授權待確認事項](mineru-engine.md)。權重再散布授權尚未完全確認。主程式安裝包不附引擎、模型或使用者文件。

### 在 Windows 建置本機安裝包

於完整 Git 工作目錄執行下列指令。打包只讀取目前 HEAD 提交內的程式與清單指定檔案，不包含本機未提交的內容。發布前請依 [安全性說明](../SECURITY.md) 核對提交、封裝內容與授權。產物在 dist，採原始碼安裝方式，需另備 Python。建置不會發布、改版號或上傳。

```powershell
.\.venv\Scripts\python.exe -B packaging\build_windows.py
```

## macOS Apple Silicon 待測

目前僅完成主程式打包資源配置，未在 Mac 建置或驗證 PDF 功能。Windows 的套件雜湊、DirectML 與虛擬環境不能直接套用到 ARM64。安裝按鈕在該平台停用。原生 Mac 需要另行確認 MinerU 4.4.6 宣告的 torch 依賴、可用後端、相容的模型及授權，建立 ARM64 專用鎖定檔，並改用獨立的外部 Python 3.11 啟動安裝流程。需下載大型依賴或模型時先確認容量、位置和用途。

以下只在目標 Mac 的完整專案目錄執行，需原生 ARM64 Python 3.11 與 macOS 13 以上。先驗證基本安裝和 PDF 介面模組，再用新的輸出目錄建立測試 App。

```sh
cd "/path/to/Image Toolbox"
set -e
test "$(uname -m)" = arm64
python3.11 -c 'import platform; assert platform.machine() == "arm64"'
sh scripts/install_macos.sh
.venv-macos/bin/python -B -c 'from app.ui.pages.pdf_manager import EngineDialog; from app.core.pdf_runtime import MODELS; assert len(MODELS) == 2'
.venv-macos/bin/python -m pip install --only-binary=:all: -r packaging/requirements-macos-build.txt
out=$(mktemp -d "$HOME/Image Toolbox PDF.XXXXXX")
.venv-macos/bin/python -m PyInstaller --distpath "$out/dist" --workpath "$out/build" "packaging/Image Toolbox macOS.spec"
bundle="$out/dist/Image Toolbox.app"
file "$bundle/Contents/MacOS/Image Toolbox"
codesign --verify --deep --strict "$bundle"
test -f "$bundle/Contents/Resources/app/core/pdf_models.json"
test -f "$bundle/Contents/Resources/app/workers/pdf_local.yaml"
test -f "$bundle/Contents/Resources/docs/MinerU-4.4.6-LICENSE.md"
printf '%s\n' "$bundle"
```

人工開啟該 App，確認 PDF 頁面、繁中排版、管理視窗和授權文字。等 ARM64 引擎完成相容配置後，再測試同一份代表性文件。此流程尚未驗證原生解析、簽署與公證。

## 目標裝置人工驗收

開啟 PDF 頁面，確認管理視窗的模型與運算裝置。選一份含繁中、公式、表格與圖片的代表性 PDF，最好檔名含空格。手動翻頁，以 Standard 和預設 PNG 輸出 Markdown 到新資料夾，確認原檔未變、文字可讀，移動整個輸出資料夾後圖片仍可顯示。
