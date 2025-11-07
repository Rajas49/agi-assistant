const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("agi", {
  version: "0.1.0",
});
