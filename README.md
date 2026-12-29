# esp32-台灣對話機器人

以 ESP32-S3 和 Arduino 開發的語音對話機器人。目前已完成 I2S 麥克風與喇叭測試，尚未整合線上對話服務。

此程式只做本機測試，不連網。開機後等待指令，沒有自動播音。測試前接好喇叭，請勿將耳朵靠近喇叭。

## 測試

在專案根目錄開啟 PowerShell。先關閉占用 COM7 的序列監控視窗。每次執行 Python 工具都會重置開發板。

| 指令 | 功能 |
|---|---|
| `python audio_check.py m` | 量測左右聲道 RMS。可比較安靜和說話時的數值 |
| `python audio_check.py t` | 播放 750 Hz 和 1250 Hz，檢查麥克風回收的訊號 |
| `python audio_check.py l` | 看到 Speak now 後說話 3 秒，從左聲道錄音並回放。末字是小寫 L |
| `python audio_check.py r` | 同上，改用右聲道 |

也可在 Arduino 序列監控視窗選 115200，傳送單一字母 m、t、l 或 r。錄音只存放於 PSRAM。Python 需要 pyserial 3.5，COM 埠變動時可加 `--port COM8` 指定。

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
