# 介紹頁面

這裡是 LOCAL MoE 的對外介紹頁，網址是 https://moecouncil.allenlin.workers.dev 。整頁只有 HTML、CSS、一支小小的 JavaScript 和圖片，不用安裝任何東西，也不用先編譯。

**要上架的只有 `public\` 這個資料夾**，這份說明不會被放上網。

| 檔案 | 裡面是什麼 |
|---|---|
| `public\index.html` | 頁面內容。要改文字，改這裡 |
| `public\style.css` | 顏色、字體、版面 |
| `public\script.js` | 會議重播、點截圖放大、複製指令 |
| `public\img\` | 截圖和角色頭像 |
| `public\_headers` | 給 Cloudflare 看的設定：安全標頭、圖片快取一天 |
| `..\wrangler.jsonc` | 在專案最外層。告訴 Cloudflare 專案名稱和網站資料夾 |

## 在自己電腦上先看

直接點兩下 `public\index.html` 就能看。想看跟上架後最接近的樣子，用下面這行開一個小網站：

```powershell
python -m http.server 8095 --bind 127.0.0.1 --directory website\public
```

再打開 http://127.0.0.1:8095 。看完按 Ctrl+C 關掉。

## 放上 Cloudflare

用的是 Cloudflare Workers 連 GitHub 的方式：推上 `main`，網站就自動更新。專案最外層的 `wrangler.jsonc` 會告訴 Cloudflare 網站放在 `website/public`。

第一次設定：

1. 登入 Cloudflare 後台，進「Workers 和 Pages」，建立專案，連接 GitHub 上的 `MoECouncil`。
2. 專案名稱填 `moecouncil`。這個名稱要跟 `wrangler.jsonc` 裡的 `name` 一樣，不然會部署失敗。
3. 其他設定這樣填：

   | 欄位 | 填什麼 |
   |---|---|
   | 組建命令 | 留空 |
   | 部署命令 | `npx wrangler deploy` |
   | 根目錄 | `/` |

4. 部署完成後，專案頁面上會顯示網址，結尾是 `.workers.dev`。

**部署失敗時先看這裡：** 2026-12-31 第一次部署就失敗，那時專案裡還沒有 `wrangler.jsonc`，Cloudflare 不知道網站放在哪個資料夾。所以這個檔案不要刪，也不要搬位置。

## 換網址時記得改一個地方

分享到 LINE、Facebook 時的預覽圖，有些平台只認完整網址，所以 `index.html` 裡這一行寫的是完整網址。以後換網址或改用自己的網域，這裡要跟著改：

```html
<meta property="og:image" content="https://moecouncil.allenlin.workers.dev/img/og.jpg">
```

## 截圖是怎麼來的

2026-12-31 用真的 Qwen4 模型跑出來的，沒有修改過對話內容。跑的時候另開了一個空白的示範環境，對話線、會議紀錄和工具資料夾都跟平常用的分開，所以畫面上沒有任何私人對話。以後要重截，也請用示範問題，不要直接截自己平常在用的畫面。
