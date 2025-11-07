const { app, BrowserWindow, Menu } = require("electron");
const { spawn } = require("child_process");
const path = require("path");

const isDev = !app.isPackaged;
let backendProcess;

function resolveBackendCommand() {
  const customCmd = process.env.AGI_BACKEND_CMD;
  if (customCmd) {
    return {
      command: customCmd,
      args: process.env.AGI_BACKEND_ARGS ? process.env.AGI_BACKEND_ARGS.split(" ") : [],
    };
  }
  const command = process.platform === "win32" ? "python" : "python3";
  const script = path.join(__dirname, "..", "..", "main.py");
  return { command, args: [script] };
}

function startBackend() {
  const { command, args } = resolveBackendCommand();
  backendProcess = spawn(command, args, {
    cwd: path.join(__dirname, "..", ".."),
    stdio: "inherit",
    shell: false,
  });
  backendProcess.on("exit", (code) => {
    backendProcess = undefined;
    if (code !== 0) {
      console.error(`Backend process exited with code ${code}`);
    }
  });
}

function stopBackend() {
  if (backendProcess && !backendProcess.killed) {
    backendProcess.kill();
  }
}

function createWindow() {
  const window = new BrowserWindow({
    width: 1280,
    height: 800,
    backgroundColor: "#05090f",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
    },
  });

  if (isDev) {
    window.loadURL("http://localhost:5173");
    window.webContents.openDevTools({ mode: "detach" });
  } else {
    window.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  }

  const template = [
    {
      label: "Application",
      submenu: [
        { role: "reload" },
        { role: "forceReload" },
        { type: "separator" },
        { role: "toggleDevTools" },
        { type: "separator" },
        { role: "quit" },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

app.whenReady().then(() => {
  startBackend();
  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});

app.on("will-quit", () => {
  stopBackend();
});
