"""
app_version.py
Risoluzione della versione dell'app a runtime.

La versione "sorgente di verità" sta SOLO in installer.iss (#define AppVersion).
- In sviluppo (python main.py): la leggiamo direttamente da installer.iss.
- Nell'exe compilato: build.ps1 genera version.py (APP_VERSION = "X.Y.Z")
  prima di PyInstaller, che lo include nel bundle.
"""
from __future__ import annotations

import re
from pathlib import Path


def get_app_version() -> str:
    # 1) version.py generato dalla build (presente solo nell'exe)
    try:
        from version import APP_VERSION  # type: ignore
        return APP_VERSION
    except ImportError:
        pass

    # 2) sviluppo: parse di installer.iss accanto ai sorgenti
    try:
        iss = Path(__file__).resolve().parent / "installer.iss"
        m = re.search(r'#define\s+AppVersion\s+"([^"]+)"', iss.read_text(encoding="utf-8"))
        if m:
            return m.group(1)
    except Exception:
        pass

    return "dev"


def parse_version(s: str) -> tuple[int, ...]:
    """'v1.3.3' / '1.3.3' → (1, 3, 3). Robusto a prefissi e suffissi."""
    nums = re.findall(r"\d+", s or "")
    return tuple(int(n) for n in nums[:3]) if nums else (0,)
