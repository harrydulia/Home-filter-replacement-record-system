(() => {
  "use strict";

  const enableButton = document.getElementById("enable-push-button");
  const disableButton = document.getElementById("disable-push-button");
  const testButton = document.getElementById("test-push-button");
  const runButton = document.getElementById("run-reminder-button");
  const statusChip = document.getElementById("push-status-chip");
  const subscriptionCount = document.getElementById("subscription-count");
  const csrfToken = window.filterManagerCsrf || "";
  const showToast = window.filterManagerToast || ((message) => alert(message));

  function urlBase64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const rawData = window.atob(base64);
    return Uint8Array.from([...rawData].map((character) => character.charCodeAt(0)));
  }

  function setStatus(label, state) {
    if (!statusChip) return;
    statusChip.textContent = label;
    statusChip.dataset.state = state;
  }

  async function getRegistration() {
    if (!("serviceWorker" in navigator)) {
      throw new Error("此瀏覽器不支援 Service Worker。請改用新版 Chrome、Edge、Firefox 或 Safari。");
    }
    await navigator.serviceWorker.register("/service-worker.js", { scope: "/" });
    return navigator.serviceWorker.ready;
  }

  async function getCurrentSubscription() {
    const registration = await getRegistration();
    return registration.pushManager.getSubscription();
  }

  async function syncStatus() {
    if (!("Notification" in window) || !("PushManager" in window)) {
      setStatus("瀏覽器不支援", "unsupported");
      enableButton && (enableButton.disabled = true);
      testButton && (testButton.disabled = true);
      return;
    }
    if (Notification.permission === "denied") {
      setStatus("通知已封鎖", "blocked");
      return;
    }
    try {
      const subscription = await getCurrentSubscription();
      if (subscription) {
        setStatus("此裝置已啟用", "enabled");
      } else if (Notification.permission === "granted") {
        setStatus("尚未完成訂閱", "warning");
      } else {
        setStatus("尚未啟用", "idle");
      }
    } catch (error) {
      setStatus("無法檢查", "error");
      console.warn(error);
    }
  }

  async function apiPost(url, payload = {}) {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify(payload),
    });
    let data = {};
    try {
      data = await response.json();
    } catch (_) {
      // Ignore invalid JSON so that the status text can still be shown.
    }
    if (!response.ok) {
      const detail = data.error || data.errors?.join("；") || `HTTP ${response.status}`;
      throw new Error(detail);
    }
    return data;
  }

  enableButton?.addEventListener("click", async () => {
    enableButton.disabled = true;
    try {
      if (!("Notification" in window)) throw new Error("此瀏覽器不支援通知功能。");
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        throw new Error("通知權限未允許。請在瀏覽器網站設定中開啟通知。");
      }
      const registration = await getRegistration();
      let subscription = await registration.pushManager.getSubscription();
      const wasAlreadySubscribed = Boolean(subscription);
      if (!subscription) {
        const keyResponse = await fetch("/api/push/public-key");
        const keyData = await keyResponse.json();
        subscription = await registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(keyData.public_key),
        });
      }
      await apiPost("/api/push/subscribe", subscription.toJSON());
      if (subscriptionCount && !wasAlreadySubscribed) {
        subscriptionCount.textContent = String(Number(subscriptionCount.textContent || 0) + 1);
      }
      setStatus("此裝置已啟用", "enabled");
      showToast("推播已啟用，建議立即傳送一次測試通知。", "success");
    } catch (error) {
      setStatus("啟用失敗", "error");
      showToast(error.message || String(error), "error");
    } finally {
      enableButton.disabled = false;
    }
  });

  disableButton?.addEventListener("click", async () => {
    disableButton.disabled = true;
    try {
      const subscription = await getCurrentSubscription();
      if (!subscription) {
        setStatus("尚未啟用", "idle");
        showToast("此裝置目前沒有推播訂閱。", "info");
        return;
      }
      await apiPost("/api/push/unsubscribe", { endpoint: subscription.endpoint });
      await subscription.unsubscribe();
      if (subscriptionCount) {
        subscriptionCount.textContent = String(Math.max(0, Number(subscriptionCount.textContent || 0) - 1));
      }
      setStatus("尚未啟用", "idle");
      showToast("此裝置的推播已停用。", "success");
    } catch (error) {
      showToast(error.message || String(error), "error");
    } finally {
      disableButton.disabled = false;
    }
  });

  testButton?.addEventListener("click", async () => {
    testButton.disabled = true;
    try {
      const result = await apiPost("/api/push/test");
      if (!result.attempted) {
        showToast("尚無已啟用推播的裝置，請先按「啟用此裝置推播」。", "info");
      } else {
        showToast(`測試通知已送出：${result.sent}/${result.attempted} 台裝置。`, "success");
      }
    } catch (error) {
      showToast(`測試通知失敗：${error.message || error}`, "error");
    } finally {
      testButton.disabled = false;
    }
  });

  runButton?.addEventListener("click", async () => {
    runButton.disabled = true;
    try {
      const result = await apiPost("/api/reminders/run");
      showToast(
        result.attempted
          ? `檢查完成，已送出 ${result.sent} 則到期提醒。`
          : "檢查完成；目前沒有新的提醒需要送出。",
        "success"
      );
    } catch (error) {
      showToast(`到期檢查失敗：${error.message || error}`, "error");
    } finally {
      runButton.disabled = false;
    }
  });

  syncStatus();
})();
