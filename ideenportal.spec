# PyInstaller-Konfiguration: eine einzelne ausführbare Datei inkl. Templates und CSS.
# Bauen:  pyinstaller ideenportal.spec
a = Analysis(
    ["app.py"],
    datas=[("templates", "templates"), ("static", "static")],
    hiddenimports=["waitress"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas,
    name="Ideenportal",
    console=True,          # Konsolenfenster zeigt Adresse + "zum Beenden schließen"
    upx=False,
)
