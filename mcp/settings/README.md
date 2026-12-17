# settings：可以上 git 的設定

| 位置 | 放什麼 |
|---|---|
| `trade_check\entry_checklist.yaml`（預計） | 進場前要過的檢查項目 |
| `trade_check\position_limits.yaml`（預計） | 單筆金額、單一標的占比等上限 |
| `fishing_conditions\go_or_not.yaml`（預計） | 適不適合出門的門檻，例如風速、浪高、降雨機率超過多少就不去。海釣和池釣分開設 |
| `client_setup_examples\` | 把這些 server 接到 Cline、Continue、Claude Code 的設定範例 |

規則用文字寫在這裡，不寫死在程式裡。改規則不用動程式，git 也看得出規則怎麼演變。

**金鑰和實際持倉不要放這裡**，請放 `F:\moe\不上git\mcp\`。
