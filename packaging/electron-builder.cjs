// Installer settings. packaging/build.py sets the MAS_PACKAGE_* values and starts electron-builder.
const { MAS_PACKAGE_NAME: name, MAS_PACKAGE_VERSION: version, MAS_PACKAGE_ENGINE: engine, MAS_PACKAGE_OUT: out, MAS_PACKAGE_ELECTRON: electron } = process.env;
if (!name || !version || !engine || !out || !electron) throw new Error("Start packaging/build.py instead.");
const slug = name.toLowerCase().replaceAll(" ", "-");

module.exports = {
  appId: name.replaceAll(" ", "."), // the same as APP_ID in src/paths.ts
  productName: name,
  electronVersion: electron,
  // "name" is the install folder below %LOCALAPPDATA%\Programs; "productName" is the data folder (src/paths.ts).
  extraMetadata: { name: slug, productName: name, version },
  directories: { output: out },
  files: ["dist/**/*.js", "assets/icon.ico", "package.json"],
  asarUnpack: ["assets/**"], // Windows reads icons only from real files
  extraResources: [{ from: engine, to: "engine" }],
  electronLanguages: ["en-US"],
  npmRebuild: false,
  publish: null, // no updates over the internet
  toolsets: { nsis: "1.2.1", winCodeSign: "1.1.0" },
  electronFuses: {
    runAsNode: false,
    enableNodeOptionsEnvironmentVariable: false,
    enableNodeCliInspectArguments: false,
    enableEmbeddedAsarIntegrityValidation: true,
    onlyLoadAppFromAsar: true,
    grantFileProtocolExtraPrivileges: false,
  },
  win: { target: [{ target: "nsis", arch: ["x64"] }], icon: "assets/icon.ico" },
  nsis: {
    oneClick: true,
    perMachine: false, // for this user only, so no administrator rights
    packElevateHelper: false,
    createDesktopShortcut: false,
    createStartMenuShortcut: true,
    shortcutName: name,
    uninstallDisplayName: name,
    deleteAppDataOnUninstall: false,
    differentialPackage: false,
    runAfterFinish: true,
    multiLanguageInstaller: false,
    installerLanguages: ["en_US"],
    include: "packaging/installer.nsh",
    artifactName: `${slug}-setup-\${version}.\${ext}`,
  },
};
