#!/usr/bin/env bash
# Installation Linux / macOS : environnement + lanceur + entrée de menu (Linux)
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dashboard.txt
cat > deeptradesim.sh <<EOF
#!/usr/bin/env bash
cd "$(pwd)" && .venv/bin/python launcher.py
EOF
chmod +x deeptradesim.sh
if [ -d "$HOME/.local/share/applications" ]; then
cat > "$HOME/.local/share/applications/deeptradesim.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=DeepTradeSim
Comment=Quantitative Research Platform
Exec=$(pwd)/deeptradesim.sh
Terminal=true
Categories=Office;Finance;
EOF
fi
echo "Installé. Lancer : ./deeptradesim.sh"
