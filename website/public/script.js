// 沒有 JavaScript 時，會議內容全部攤開顯示；有的話改成一位一位看
document.documentElement.className = "js";

// ── 會議重播 ──
const tabs = [...document.querySelectorAll(".order button")];
const speeches = tabs.map(t => document.getElementById(t.getAttribute("aria-controls")));
const prev = document.getElementById("prev"), next = document.getElementById("next"), place = document.getElementById("place");
let at = 0;

function show(i, focus) {
  at = Math.max(0, Math.min(i, tabs.length - 1));
  tabs.forEach((t, n) => {
    t.setAttribute("aria-selected", n === at);
    t.tabIndex = n === at ? 0 : -1;
    speeches[n].hidden = n !== at;
  });
  prev.disabled = at === 0;
  next.disabled = at === tabs.length - 1;
  place.textContent = `第 ${at + 1} 段，共 ${tabs.length} 段`;
  const row = tabs[at].closest(".order");
  if (row.scrollWidth > row.clientWidth) row.scrollTo({ left: tabs[at].offsetLeft - 60, behavior: "smooth" });
  if (focus) tabs[at].focus({ preventScroll: true });
}

tabs.forEach((t, i) => {
  t.addEventListener("click", () => show(i));
  t.addEventListener("keydown", e => {
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
    if (step) { e.preventDefault(); show(at + step, true); }
  });
});
// 換下一位時，讓發言的開頭留在畫面上，不用自己捲回去
function turn(step) {
  show(at + step);
  const top = document.querySelector(".stage").getBoundingClientRect().top;
  if (top < 0) window.scrollBy({ top: top - 84 });
}
prev.addEventListener("click", () => turn(-1));
next.addEventListener("click", () => turn(1));
show(0);

// ── 點截圖放大 ──
const box = document.getElementById("zoom"), big = box.querySelector("img");
document.querySelectorAll("a.shot").forEach(a => a.addEventListener("click", e => {
  if (!box.showModal || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  big.src = a.href;
  big.alt = a.querySelector("img").alt;
  box.showModal();
}));
box.addEventListener("click", e => { if (e.target === box || e.target === big) box.close(); });

// ── 複製指令 ──
document.querySelectorAll(".code").forEach(c => {
  const b = document.createElement("button");
  b.type = "button"; b.textContent = "複製";
  b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(c.querySelector("pre").innerText.trim()); b.textContent = "已複製"; }
    catch { b.textContent = "請手動選取"; }
    setTimeout(() => b.textContent = "複製", 1800);
  });
  c.classList.add("has-copy"); c.append(b);
});
