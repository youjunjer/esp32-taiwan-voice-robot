# 用 Codex 打造 ESP32-S3 台灣 AI 語音對話機器人

**五、六年級｜3 小時 Codex 闖關課**　[🤖 學生圖解](docs/workshop-3h.md) · [🖨️ 三頁闖關護照](docs/robot-passport.pdf) · [16 組提示詞](docs/codex-16.md) · [課程 PowerPoint](slides/ESP32-Codex-3h.pptx) · [講師手冊](docs/instructor-3h.md)

**[🤖 下載學生版 AGENTS.md](https://raw.githubusercontent.com/youjunjer/esp32-taiwan-voice-robot/workshop-3h/student/AGENTS.md)**　老師只要將[這一份檔案](student/AGENTS.md)存到學生的獨立空資料夾，保留檔名 AGENTS.md。用 Codex 開啟該資料夾，開新對話說「開始闖關」。

學生兩人一組，從空資料夾開始，用 Codex 檢查 Windows 環境、開發 Arduino 韌體與 Python 程式，最後展示自己的語音機器人。這個分支的原始碼供講師示範與排錯，請將學生作品放在另一個目錄。帳號、金鑰及連線由老師管理，學生預設只在班內展示。

| 上課時間 | 實作 | 驗收 |
|---|---|---|
| 0–60 分 | P01–P05　建環境、讀原理圖、備份與燒錄 | 綠色呼吸燈 |
| 60–120 分 | P06–P11　收音、提示音、回放、USB 與 Realtime | 按鍵完成兩輪對話 |
| 120–180 分 | P12–P16　免按鍵、角色、搜尋、燈效與展示 | 展示作品並核對來源 |

## 講師參考程式操作

先完成講師手冊的環境與備份檢查。以下以 COM7 為例，請換成本機實際埠號。關閉序列監控，確認可以覆寫教學板後才執行 upload。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
arduino-cli compile --jobs 4 VoiceRobot
arduino-cli upload -p COM7 --upload-property upload.speed=115200 VoiceRobot
.\robot.cmd --offline --volume 1 --port COM7
```

離線通過後，依講義 P09 設定金鑰。取得現場收音同意後再連線，音訊與搜尋會產生 API 用量。執行下列任一模式，按 Ctrl+C 停止後再換下一個。

```powershell
.\robot.cmd --push-to-talk --no-search --volume 1 --port COM7
.\robot.cmd --no-search --volume 1 --port COM7
.\robot.cmd --volume 1 --port COM7
```

按鍵模式每輪最長 12 秒。免按鍵模式由 ESP32 麥克風持續送音到電腦，偵測到人聲才送出最多 320 毫秒的句首緩衝與後續發言，每輪最長 20 秒。播放期間暫停收音。請告知聽眾聲音由 AI 合成。


## WS2812B 狀態燈

板上的 U7 接 GPIO48，不需要另接電線。請一併更新 ESP32 韌體及 Python 程式。

| 燈色 | 狀態 |
|---|---|
| 綠色慢呼吸（3.2 秒） | 等待說話。免按鍵模式下已在本機偵測人聲 |
| 藍色恆亮 | 偵測到人聲，正在傳送發言，或正在按鍵錄音 |
| 黃色快呼吸（1 秒） | 正在連線或等候 AI 回覆 |
| 紫色閃爍（0.8 秒） | 正在搜尋網路 |
| 暖白色隨音量律動 | 播放回答時依每 20 毫秒的音訊振幅調整亮度，停頓時漸暗 |
| 紅色快閃（0.5 秒） | 音訊初始化、連線或通訊異常 |

## 免按鍵收音靈敏度

預設使用很低靈敏度（`VAD_SENSITIVITY=very_low`）。在最近 280 毫秒中，至少 200 毫秒要被判定為人聲，且各段 RMS 須達 75 和背景估計值的 3 倍。句首緩衝和停頓判斷維持不變。若輕聲說話不易觸發，可在 .env 設定 `VAD_SENSITIVITY=low` 恢復上一級，或設為 `normal` 使用一般靈敏度，重新啟動後生效。

## 自動上網查詢

語音模型會判斷是否需要查資料。可直接問「幫我上網查台北市今天的天氣」。一般聊天不必搜尋。查詢時會把簡短的文字問題送至 OpenAI Responses API，透過 web_search 取得資料。程式在終端機列出來源標題與連結，並請語音模型說明來源和時間。沒有可核對的引用時會回報無法查證。即時資訊可能有延遲，請核對來源的發布時間。

使用受限金鑰時，需要 Realtime 的 Request 和 Responses 的 Write 權限。每輪最多發出一次搜尋請求，搜尋工具與模型另計費。預設搜尋模型為 gpt-6-luna，可在 .env 設定 OPENAI_SEARCH_MODEL。使用 `.\robot.cmd --no-search` 可關閉搜尋並只用 Realtime。若 USB 傳輸中斷，線上程式最多重試兩次，重連後開始新對話。

## 播放音量

執行 `.\robot.cmd --volume 4` 使用最高音量。USB 播放第 1 到 4 級的振幅分別為 12.5%、25%、50%、100%，預設第 4 級。第 4 級相較舊版最高設定提高約 6 dB。先從低音量開始試聽。此設定不影響麥克風與板端測試音。

線上語音回覆以 20 毫秒為單位調整增益，較弱的語音最多放大兩倍，峰值以軟限幅控制在 32000 以內。此處的百分比是處理後送至 I2S 的數位振幅比例，實際音量也受擴大器、供電及喇叭影響。

## 離線驗證

- `.\robot.cmd --offline` 會立即錄製 3 秒並回放，使用 USB 傳輸，不傳雲端。此模式不需要金鑰。
- `.\.venv\Scripts\python.exe -m unittest -v` 使用本機 WebSocket 模擬兩輪回覆，不需要開發板或金鑰。
- 板端傳輸為單聲道 16 kHz PCM16，電腦轉為 24 kHz 後送往 Realtime，音訊回覆則轉回 16 kHz。錄音和回答不寫入本機檔案。

## 原理圖

| 元件 | 訊號與 ESP32-S3 GPIO |
|---|---|
| U5 MSM261S3526Z0CM | WS 4、SCK 5、SD 6，L/R 經 R21 接地，預期左聲道 |
| U6 MAX98357 | DIN 7、BCLK 15、WS 16，喇叭接 J5 的 SPK+ 和 SPK- |
| U3 CH340C | UART0，COM 埠依電腦而定 |

若收音讀值為零，先檢查 U5 的 3.3 V 和共地，再確認圖上的 GPIO4、GPIO5、GPIO6 是否與主控的 IO4、IO5、IO6 分別導通。若有聲音輸入卻無法播放，請確認 U6 的 5 V、MODE 和 J5 喇叭連接。

## 編譯與上傳

Arduino CLI 使用 VoiceRobot/sketch.yaml 的預設設定。Arduino IDE 請選 ESP32S3 Dev Module、16MB Flash、OPI PSRAM、USB CDC On Boot Disabled、16M Flash (3MB APP/9.9MB FATFS)。ESP32 Arduino Core 3.3.11 已內建 ESP_I2S。

```powershell
arduino-cli compile --jobs 4 VoiceRobot
arduino-cli upload -p COM7 VoiceRobot
```
