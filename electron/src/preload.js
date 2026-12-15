"use strict";

/**
 * The page's only door to the desktop app (sandboxed preload, contextIsolation on).
 * Every call is checked again in the main process (channel, sender frame, arguments).
 */

const { contextBridge, ipcRenderer } = require("electron");

const info = ipcRenderer.sendSync("acpos:info");

if (info) {
  const onSetup = window.location.pathname === "/_desktop/setup.html";
  contextBridge.exposeInMainWorld("acposDesktop", {
    platform: info.platform,
    version: info.version,
    serverOrigin: info.serverOrigin,
    serverMode: info.serverMode,
    secureStore: {
      read: (key) => ipcRenderer.invoke("acpos:store:read", key),
      write: (key, value) => ipcRenderer.invoke("acpos:store:write", key, value),
      remove: (key) => ipcRenderer.invoke("acpos:store:remove", key),
    },
    changeServer: () => ipcRenderer.invoke("acpos:server:change"),
    switchServer: (address) => ipcRenderer.invoke("acpos:server:switch", address),
    // Step 7.5: printers and the cash drawer. Each answers { ok, problem? }.
    hardware: {
      settings: () => ipcRenderer.invoke("acpos:hw:settings"),
      save: (settings) => ipcRenderer.invoke("acpos:hw:save", settings),
      printers: () => ipcRenderer.invoke("acpos:hw:printers"),
      printPage: (size) => ipcRenderer.invoke("acpos:hw:print-page", size),
      printReceipt: (doc) => ipcRenderer.invoke("acpos:hw:print-receipt", doc),
      openDrawer: () => ipcRenderer.invoke("acpos:hw:drawer"),
    },
    // Step 29.6: the customer screen window. Each answers { available, open, ok?, problem? }.
    display: {
      status: () => ipcRenderer.invoke("acpos:display:status"),
      open: () => ipcRenderer.invoke("acpos:display:open"),
      close: () => ipcRenderer.invoke("acpos:display:close"),
    },
    // Step 8.8: { state: off|idle|checking|downloading|ready, version, problem }.
    updates: {
      status: () => ipcRenderer.invoke("acpos:update:status"),
      restart: () => ipcRenderer.invoke("acpos:update:restart"),
    },
    ...(onSetup
      ? {
          setup: {
            current: () => ipcRenderer.invoke("acpos:setup:current"),
            connect: (form) => ipcRenderer.invoke("acpos:setup:connect", form),
            cancel: () => ipcRenderer.invoke("acpos:setup:cancel"),
          },
        }
      : {}),
  });
}
