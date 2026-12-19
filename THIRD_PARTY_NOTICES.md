# Image Toolbox 第三方元件與發布範圍

## 授權範圍

[MIT 授權](LICENSE) 適用於 Image Toolbox 的自有程式碼、腳本及原創文件。再散布這些內容的副本或重要部分時，請保留完整授權與著作權聲明。外部元件、模型、第三方授權文字及另有聲明的素材維持各自原條款。下載連結及安裝指令不授予額外的再散布權。

| 發布內容 | 需要確認的事項 |
| --- | --- |
| 原始碼及安裝腳本 | 隨附 LICENSE，保留所含第三方資料的署名與聲明。依賴清單列出安裝版本，不包含這些套件本身。 |
| 含 Python、Qt 或編解碼器的可執行版本 | 依實際納入的程式庫及連結方式判斷適用條款。若整體受 GPL 規範，須按相應 GPL 條款提供對應原始碼及相關權利，同時保留 MIT 聲明。 |
| 加入 PDF 引擎、模型或提供線上服務 | 逐項核對商用門檻、服務署名、模型來源及再散布權。引擎使用獨立環境不代表取得模型授權。 |

MIT 沒有對再散布加入額外用途限制。它不能消除不同版本 GPL、LGPL 或其他第三方條款之間可能存在的衝突。分開安裝也不足以單獨判定組合後的法律關係。

## 圖示與素材

依專案維護者提供的來源紀錄，主程式圖示（`assets/icons/icon.png`、`icon.ico`、`icon.icns`）及相關自製美術素材由 OpenAI GPT 生成，包含為不同平台轉製的版本。在維護者有權授權的範圍內，這些素材適用本專案的 [MIT 授權](LICENSE)，可隨專案公開、使用、修改、再散布及商用。請保留著作權聲明及完整授權文字。

此聲明不主張 AI 生成內容的獨占權，也不授予第三方商標權。若使用第三方圖示庫或其他外部素材，仍須依其原授權保留署名與相關聲明。

## 圖片工具與桌面介面

| 元件 | 授權與注意事項 |
| --- | --- |
| [Python](https://docs.python.org/3/license.html) | Python 3.11 採 PSF 授權及所附第三方條款。若附執行環境，保留對應版本的授權文件。 |
| [PySide6 Essentials、Shiboken6](https://doc.qt.io/qtforpython-6/licenses.html) | 6.10.2 套件標示 LGPL-3.0-only、GPL-2.0-only 或 GPL-3.0-only。逐一核對所附 Qt 模組及外掛。採 LGPL 時須附公告及授權文字、依條款提供對應函式庫原始碼與替換或重新連結的能力。詳見 [Qt 說明](https://www.qt.io/licensing/open-source-lgpl-obligations)。 |
| [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE) | 13.0.0，MIT-CMU。保留著作權、授權及所附編解碼器公告。 |
| [pillow-heif](https://github.com/bigcat88/pillow_heif/blob/master/LICENSES_bundled.txt) | 1.9.0 的 Python 原始碼採 BSD-3-Clause。本次檢查的 Windows wheel 在 LICENSES_bundled.txt 標示 GPLv2，含 x265（GPLv2）、libheif 和 libde265（LGPLv3）。不能僅按 BSD 條款散布整個 wheel。須另查目標平台實際檔案、組合授權相容性與 HEVC 專利適用情形。 |

## 動圖與 PDF 擴充功能

- [PyAV](https://github.com/PyAV-Org/PyAV) 18.1.1 採 BSD-3-Clause。檢查的 Windows wheel 內 avcodec 回報 LGPLv3 或後續版本。其餘共享函式庫及不同平台須各自核對。[NumPy](https://numpy.org/doc/stable/license.html) 2.4.6 包含 BSD、MIT 等多項授權，詳見 wheel 內的 licenses 目錄。
- [FFmpeg 與 FFprobe](https://ffmpeg.org/legal.html) 的授權依建置選項而定。Windows 使用的 Gyan 8.1.2 essentials 工具組附 GPLv3，來源及校驗方式見[動圖說明](docs/animation-core.md)。若再散布，須核對完整組態、第三方函式庫、授權副本與對應原始碼供應方式。
- [MinerU 4.4.6 授權原文](docs/MinerU-4.4.6-LICENSE.md) 採 [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0) 加附加條款。使用者與關聯企業合計月活躍使用者超過一億或每月總營收超過兩千萬美元，繼續商用前須取得商業授權。提供相關線上服務須顯著註明使用 MinerU。
- [PDF 引擎依賴索引](docs/mineru-dependencies.md) 涵蓋 PDFium、ONNX Runtime、DirectML、llama.cpp 等元件。套件授權欄位未必涵蓋所有內嵌原生程式庫。請保留各套件及依賴的 LICENSE、NOTICE、COPYING 與署名。
- [模型來源與固定版本](docs/mineru-engine.md) 記錄 ONNX、GGUF 與投影檔。Table/unet.onnx、部分轉換權重及 GGUF 量化版本的再散布權仍待確認。使用者下載前須自行確認適用條款。專案不附模型權重。

## 測試與打包工具

[PyInstaller](https://pyinstaller.org/en/stable/license.html) 的授權例外涵蓋特定打包用途，並不替代被打包程式庫的授權。pytest、pytest-qt 與 psutil 是開發測試依賴，來源版本範圍見 [requirements-animation-dev.txt](requirements-animation-dev.txt)。若另行附帶這些工具，請保留所使用版本的原始授權文件。

## 發布前檢查

目前官方發布範圍為原始碼及安裝指令，不附本機 Python 環境、模型、引擎、FFmpeg 或其他預先編譯的依賴。macOS 打包腳本供本機驗證，未完成對外散布審查。

若需提供整合安裝包，請按作業系統、架構和實際建置產物建立完整元件清單，核對各版本原文、相容性、署名、原始碼及安裝資訊義務。本索引不能替代應隨二進位檔交付的授權文件。
