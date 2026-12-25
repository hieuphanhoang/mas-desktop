const { contextBridge, ipcRenderer } = require("electron");
contextBridge.exposeInMainWorld("masShell", {
  restartEngine: () => ipcRenderer.invoke("spike:restart-engine"),
  quit: () => ipcRenderer.invoke("spike:quit"),
});
