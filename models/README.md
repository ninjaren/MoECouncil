# 模型檔

這裡放 GGUF 格式的模型檔。下載腳本會把檔案直接放在這個資料夾，不保留模型庫裡的子資料夾。

| 檔案 | profile | 來源 | 大小 |
|---|---|---|---|
| `Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf` | `qwen4`（預設） | Hugging Face `unsloth/Qwen4-35B-A3B-GGUF` | 約 20.5GB |
| `Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf` | `qwen4`（Engram，留在 SSD 隨用隨讀） | 同上 | 約 11.5GB |
| `Qwen4-35B-A3B-abliterated-UD-IQ4_XS-00001-of-00002.gguf` | `qwen4-abl`（移除拒答，測試中） | Hugging Face `SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` | 約 20.5GB |
| `Qwen4-35B-A3B-abliterated-UD-IQ4_XS-00002-of-00002.gguf` | `qwen4-abl`（Engram） | 硬連結到 `qwen4` 的 00002（同一個檔案，不佔額外空間） | 約 11.5GB |
| `Qwen3.6-35B-A3B-UD-IQ4_XS.gguf` | `qwen3.6`（備用） | Hugging Face `unsloth/Qwen3.6-35B-A3B-GGUF` | 約 17.7GB |

- 下載目前的模型：執行 `..\scripts\download-model.ps1 -VerifyHash`
- 下載其他模型：先設定 `$env:MOE_MODEL = 'qwen3.6'`，再執行同一個指令
- 加入新模型時，在 `..\scripts\config.ps1` 的 `$ModelProfiles` 新增一組設定（Repo、Files、NCpuMoe、ModelArgs）
