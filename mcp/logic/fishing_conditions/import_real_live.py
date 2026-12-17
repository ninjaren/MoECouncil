"""從 real_live（釣魚平台）複製兩份資料過來，可以重跑：

  1. 釣點：users.db 的 spots 表，只取地點欄位（名稱、鄉鎮、座標、區域、魚種、環境）。
     不取提交者、審核者，也不碰使用者、私人釣點、留言、漁獲等其他表。資料庫用唯讀模式開啟。
  2. 釣魚知識：knowledge\\*.txt 原樣複製。

用法（在 F:\\moe\\mcp 底下）：python logic\\fishing_conditions\\import_real_live.py
"""

import csv
import shutil
import sqlite3
import sys
from pathlib import Path

REAL_LIVE = Path(r"F:\python_project\real_live")
DATA = Path(__file__).resolve().parent / "data"
COLUMNS = ["name", "township", "lat", "lng", "region", "route", "fish_types", "spot_env", "spot_type"]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    DATA.mkdir(exist_ok=True)
    con = sqlite3.connect(f"file:{REAL_LIVE / 'users.db'}?mode=ro", uri=True)
    rows = con.execute(f"select {', '.join(COLUMNS)} from spots where status = 'active' "
                       "and lat is not null and lng is not null order by name").fetchall()
    con.close()
    with open(DATA / "spots.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        w.writerows(rows)
    print(f"釣點：{len(rows)} 筆 → {DATA / 'spots.csv'}")

    target = DATA / "knowledge"
    target.mkdir(exist_ok=True)
    files = sorted((REAL_LIVE / "knowledge").glob("*.txt"))
    for src in files:
        shutil.copy2(src, target / src.name)
    print(f"釣魚知識：{len(files)} 份 → {target}")


if __name__ == "__main__":
    main()
