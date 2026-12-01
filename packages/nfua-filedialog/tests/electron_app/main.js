// Test client: an Electron app's dialog.showOpenDialog / showSaveDialog (what the Claude desktop
// app and Antigravity call). E2E_ELECTRON_MODE = open | save | dir, E2E_DOCS = start folder.
const { app, BrowserWindow, dialog } = require('electron');
app.whenReady().then(async () => {
  const w = new BrowserWindow({ width: 600, height: 400, title: 'electron client', show: true });
  await w.loadURL('data:text/html,<h1>electron client</h1>');
  const mode = process.env.E2E_ELECTRON_MODE || 'open';
  const docs = process.env.E2E_DOCS || app.getPath('home');
  let r;
  if (mode === 'save') {
    r = await dialog.showSaveDialog(w, { title: 'Save (Electron)', defaultPath: docs + '/electron.txt',
                                         filters: [{ name: 'Text', extensions: ['txt'] }] });
  } else {
    r = await dialog.showOpenDialog(w, { title: 'Open (Electron)', defaultPath: docs,
                                         properties: mode === 'dir' ? ['openDirectory'] : ['openFile'],
                                         filters: [{ name: 'Text', extensions: ['txt'] }, { name: 'All', extensions: ['*'] }] });
  }
  process.stdout.write('ELECTRON ' + JSON.stringify(r) + '\n');
  app.quit();
});
