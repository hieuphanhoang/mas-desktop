// The only things the page may ask of the desktop. No secret, no file access, no engine control.
import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("masDesktop", {
  pickFolders: () => ipcRenderer.invoke("mas:pick-folders"),
  openLink: (url: string) => ipcRenderer.invoke("mas:open-link", url),
  engineStatus: () => ipcRenderer.invoke("mas:engine-status"),
  quit: () => ipcRenderer.invoke("mas:quit"),
});
