# ESP32-S3 台灣 AI 語音對話機器人｜3 小時速成班

**180 分鐘完成一台能聽、能回答、能查資料的語音機器人。** 從三秒錄音回放開始，接著用 BOOT 按鍵進行第一輪 AI 對話，最後切換成免按鍵模式，觀察燈號並驗證網路搜尋結果。

**[開始上課：180 分鐘實作講義](docs/workshop-3h.md)** · [完整課程與 92 個規劃範例](https://github.com/youjunjer/esp32-taiwan-voice-robot/blob/main/docs/curriculum.md)

| 時段 | 作品進度 |
|---|---|
| 第 1 小時 | 找到序列埠，測試麥克風和喇叭，聽見自己的錄音 |
| 第 2 小時 | 完成按鍵對話，切換免按鍵模式，觀察收音與播放燈號 |
| 第 3 小時 | 搜尋公開資料、核對來源，分組展示作品 |

課堂使用預先燒錄的 ESP32-S3 與 Windows 電腦，透過 USB 連接。離線錄音不用金鑰，線上對話與搜尋需有可用的 OpenAI API 額度。實作使用板載 WS2812B，TFT 表情留作延伸專題。

## 課前安裝與操作參考

請在專案根目錄使用 PowerShell，先關閉會占用 COM7 的序列監控視窗。已安裝環境及燒錄韌體的電腦可從第二步開始。

1. 新電腦先安裝 Python 3.12、Arduino CLI、ESP32 Arduino Core 3.3.11，再執行下方指令。COM7 請依實際裝置調整。

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   arduino-cli compile --jobs 4 VoiceRobot
   arduino-cli upload -p COM7 VoiceRobot
   ```

2. 執行 `.\robot.cmd --setup`，在本機隱藏輸入提示貼上 OpenAI API Key 並按 Enter。金鑰會以明文存入已被 Git 忽略的 .env，請妥善保管。也可以直接使用 OPENAI_API_KEY 環境變數，環境變數優先於檔案。可調整的模型和聲音設定見 .env.example。
3. 執行 `.\robot.cmd` 或 `.\robot.cmd --port COM7`。看到「免按鍵模式」後直接對 ESP32 麥克風說話，停頓約一秒後等候回答。回答期間不接收新問題，等播完再開口。每輪最長 20 秒，按 Ctrl+C 結束。
4. 免按鍵模式下，ESP32 持續透過 USB 將音訊傳到電腦，由本機 WebRTC VAD 偵測人聲。觸發後會把最多 320 毫秒的開頭緩衝及後續發言傳至 OpenAI。附近人聲、電視或噪音也可能觸發，會產生 API 用量。請告知使用者聽到的是 AI 合成語音。若模型無權限，請確認專案的模型存取權限與計費狀態。

要改回按鍵模式，請執行 `.\robot.cmd --push-to-talk`。按住 BOOT 說話，放開後等候回答，每輪最長 12 秒。更新舊版時請重新安裝 requirements.txt 並燒錄韌體。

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

## 板端硬體測試

單獨執行以下指令時不會連網。測試前接好喇叭，請勿將耳朵靠近喇叭。

在專案根目錄開啟 PowerShell。先關閉占用 COM7 的序列監控視窗。每次執行 Python 工具都會重置開發板。

| 指令 | 功能 |
|---|---|
| `.\.venv\Scripts\python.exe audio_check.py m` | 量測左右聲道 RMS。可比較安靜和說話時的數值 |
| `.\.venv\Scripts\python.exe audio_check.py c` | 依序測試左、右、雙聲道輸出，比較各段麥克風 channel=L 的 A1250 值與背景 |
| `.\.venv\Scripts\python.exe audio_check.py t` | 播放 750 Hz 和 1250 Hz，檢查麥克風回收的訊號 |
| `.\.venv\Scripts\python.exe audio_check.py l` | 看到 Speak now 後說話 3 秒，從左聲道錄音並回放。末字是小寫 L |
| `.\.venv\Scripts\python.exe audio_check.py r` | 同上，改用右聲道 |

也可在 Arduino 序列監控視窗選 115200，傳送單一字母 m、t、c、l 或 r。錄音只存放於 PSRAM。Python 需要 pyserial 3.5，COM 埠變動時可加 `--port COM8` 指定。

測試以 16 kHz 取樣，輸入為雙聲道 32 位元，取每聲道高 16 位元分析，輸出為雙聲道 16 位元。DETECTED 表示兩個音的對應頻率振幅各自達到背景與另一段測試音中同頻振幅的至少 4 倍，分母下限為 1。INCONCLUSIVE 表示未達此條件，請再用錄音回放確認。未使用的聲道接近零屬正常。

## 原理圖

| 元件 | 訊號與 ESP32-S3 GPIO |
|---|---|
| U5 MSM261S3526Z0CM | WS 4、SCK 5、SD 6，L/R 經 R21 接地，預期左聲道 |
| U6 MAX98357 | DIN 7、BCLK 15、WS 16，喇叭接 J5 的 SPK+ 和 SPK- |
| U3 CH340C | UART0，COM7 |

若兩個聲道都是零，先檢查 U5 的 3.3 V 和共地，再確認圖上的 GPIO4、GPIO5、GPIO6 是否與主控的 IO4、IO5、IO6 分別導通。若有聲音輸入卻無法播放，請確認 U6 的 5 V、MODE 和 J5 喇叭連接。

## 編譯與上傳

Arduino CLI 使用 VoiceRobot/sketch.yaml 的預設設定。Arduino IDE 請選 ESP32S3 Dev Module、16MB Flash、OPI PSRAM、USB CDC On Boot Disabled、16M Flash (3MB APP/9.9MB FATFS)。ESP32 Arduino Core 3.3.11 已內建 ESP_I2S。

```powershell
arduino-cli compile --jobs 4 VoiceRobot
arduino-cli upload -p COM7 VoiceRobot
```
