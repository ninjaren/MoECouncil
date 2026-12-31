# 介紹頁面

這裡是 LOCAL MoE 的對外介紹頁，準備放上 Cloudflare。整頁只有 HTML、CSS、一支小小的 JavaScript 和圖片，不用安裝任何東西，也不用先編譯。

**要上架的只有 `public\` 這個資料夾**，這份說明不會被放上網。

| 檔案 | 裡面是什麼 |
|---|---|
| `public\index.html` | 頁面內容。要改文字，改這裡 |
| `public\style.css` | 顏色、字體、版面 |
| `public\script.js` | 會議重播、點截圖放大、複製指令 |
| `public\img\` | 截圖和角色頭像 |
| `public\_headers` | 給 Cloudflare 看的設定：安全標頭、圖片快取一天 |

## 在自己電腦上先看

直接點兩下 `public\index.html` 就能看。想看跟上架後最接近的樣子，用下面這行開一個小網站：

```powershell
python -m http.server 8095 --bind 127.0.0.1 --directory website\public
```

再打開 http://127.0.0.1:8095 。看完按 Ctrl+C 關掉。

## 放上 Cloudflare Pages

兩種方法選一種。畫面上的按鈕名稱，Cloudflare 偶爾會改，意思差不多就對了。

**方法一：直接上傳資料夾**（最快，不用連 GitHub）

1. 登入 Cloudflare 後台，進「Workers & Pages」，建立一個 Pages 專案，選「上傳檔案」（Upload assets）。
2. 專案名稱會變成網址，例如取名 `local-moe`，網址就是 `local-moe.pages.dev`（名稱被別人用掉時，後面會多幾個字）。
3. 把 `website\public` 整個資料夾拖進去，按部署。

以後改了內容，要再上傳一次。

**方法二：連 GitHub**（以後推上 GitHub 就自動更新）

1. 先把 `website\` 提交並推上 GitHub。
2. 建立 Pages 專案時選「連接 Git」，挑 `MoECouncil` 這個專案。
3. 建置設定這樣填：

   | 欄位 | 填什麼 |
   |---|---|
   | Framework preset | None |
   | Build command | 留空 |
   | Build output directory | `website/public` |

## 上架後記得做一件事

分享到 LINE、Facebook 時的預覽圖，有些平台只認完整網址。拿到網址後，把 `index.html` 裡這一行的 `img/og.jpg` 換成完整網址：

```html
<meta property="og:image" content="https://你的網址/img/og.jpg">
```

## 截圖是怎麼來的

2026-12-31 用真的 Qwen4 模型跑出來的，沒有修改過對話內容。跑的時候另開了一個空白的示範環境，對話線、會議紀錄和工具資料夾都跟平常用的分開，所以畫面上沒有任何私人對話。以後要重截，也請用示範問題，不要直接截自己平常在用的畫面。
