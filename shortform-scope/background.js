// 밥상스코프 백그라운드: 크롬은 사이드 패널, 웨일은 사이드바(sidebar_action),
// 둘 다 안 되면 작은 창으로 연다.
const hasSidePanel = !!(chrome.sidePanel && chrome.sidePanel.open);

chrome.runtime.onInstalled.addListener(() => {
  if (hasSidePanel) chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
});

// 사이드 패널이 없는 브라우저(웨일 등): 아이콘을 누르면 분석 창을 띄운다.
let popupWindowId = null;
async function openPopup() {
  if (popupWindowId !== null) {
    try { await chrome.windows.update(popupWindowId, { focused: true }); return; } catch (e) { popupWindowId = null; }
  }
  const w = await chrome.windows.create({ url: "sidepanel.html", type: "popup", width: 440, height: 900 });
  popupWindowId = w.id;
}
chrome.windows.onRemoved.addListener((id) => { if (id === popupWindowId) popupWindowId = null; });
if (!hasSidePanel) chrome.action.onClicked.addListener(() => openPopup());

// Alt+Shift+R: 패널을 열고 분석을 시작시킨다.
// sidePanel.open()은 단축키를 누른 '그 순간'에만 허용되므로 await 없이 먼저 호출한다.
chrome.commands.onCommand.addListener((command, tab) => {
  if (command !== "analyze-current") return;
  chrome.storage.session.set({ pendingAnalyze: Date.now() });
  if (hasSidePanel && tab) chrome.sidePanel.open({ windowId: tab.windowId }).catch(() => {});
  else openPopup().catch(() => {});
  chrome.runtime.sendMessage({ type: "start-analysis" }).catch(() => {});
});
