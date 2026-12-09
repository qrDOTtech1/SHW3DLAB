r"""Installe (ou met a jour) SHW Agent Ary depuis ce depot : python ary/installer_ary.py [--mcp] [--etat]

Pose ary/bin/*.exe dans %LOCALAPPDATA%\Programs\SHW Agent Ary, cree les raccourcis ; avec --mcp, enregistre aussi le
serveur MCP `shw-ary` dans Claude Code. Python 3 suffit, aucune dependance. Voir atelier/noyau/ary_maj.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.noyau import ary_maj  # noqa: E402

sys.exit(ary_maj.main())
