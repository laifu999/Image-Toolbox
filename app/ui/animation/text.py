"""Traditional Chinese display strings shared by the animation widgets."""

import re

STAGES = {
    "Reading video": "讀取影片",
    "Processing frames": "處理影格",
    "Generating palette": "建立色盤",
    "Encoding frames": "編碼影格",
    "Validating output": "驗證輸出",
    "Saving file": "儲存檔案",
}

# Keep the backend's diagnostics intact for logs and API callers. The page shows
# action-oriented messages in the application's language.
ERRORS = (
    (("source video changed", "The source video changed"), "來源影片已變更或移除，請重新開啟。"),
    (("HDR", "wide-gamut", "pixel format"), "來源色彩格式不受支援。請使用 SDR、8-bit 影片。"),
    (("partial transparency",), "GIF 無法保留部分透明，請改用 APNG 或動態 WebP。"),
    (("non-square", "pixel aspect"), "此格式無法保留來源像素比例，請選擇明確的輸出解析度。"),
    (("represent", "delay exceeds"), "所選格式無法表示這組影格延遲，請調整影格率或播放速度。"),
    (("play count exceeds",), "循環次數超過所選格式的上限。"),
    (("disk space", "No space"), "儲存空間不足，請清理空間或選擇其他輸出資料夾。"),
    (("Invalid trim", "no valid frames"), "裁切範圍無效或沒有可用影格。"),
    (("Invalid output file name",), "輸出檔名無效，請換一個名稱。"),
    (("source video can never",), "輸出位置與來源影片相同，請換一個檔名。"),
    (("ffmpeg", "ffprobe"), "無法使用媒體工具，請確認動圖依賴及影片格式。"),
)


def media_error(message):
    if re.search(r"[\u4e00-\u9fff]", message) and "\n" not in message:
        return message
    for needles, localized in ERRORS:
        if any(word.casefold() in message.casefold() for word in needles):
            return localized
    return "無法完成影片處理。請確認影片格式、輸出設定及檔案權限。"


def timestamp(ms):
    hours, rest = divmod(max(0, round(ms)), 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"
