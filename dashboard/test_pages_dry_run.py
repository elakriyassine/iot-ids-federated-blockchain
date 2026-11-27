"""Dry run script to verify each of the 4 dashboard pages (3_Systeme_v2.py)."""

import sys
from pathlib import Path

dashboard_dir = Path(__file__).resolve().parent
project_root = dashboard_dir.parent
sys.path.insert(0, str(dashboard_dir))
sys.path.insert(0, str(project_root))

pages = [
    dashboard_dir / "app.py",
    dashboard_dir / "pages" / "1_FL_Security.py",
    dashboard_dir / "pages" / "2_Intelligence.py",
    dashboard_dir / "pages" / "3_Systeme_v2.py",
]

print(f"--- Starting Dry Run of All {len(pages)} Pages ---")

for p in pages:
    print(f"\nChecking syntax & execution setup for: {p.name}")
    assert p.exists(), f"Page {p} does not exist!"
    content = p.read_text(encoding="utf-8")
    assert "st.set_page_config(" in content and "layout=\"wide\"" in content, f"Page {p.name} missing layout='wide'!"
    assert "apply_theme()" in content, f"Page {p.name} missing apply_theme()!"
    assert "render_sidebar()" in content, f"Page {p.name} missing render_sidebar()!"
    print(f"PASS: {p.name} conforms to critical SOC page setup rules.")

print(f"\n--- ALL {len(pages)} PAGES PASSED STATIC & ARCHITECTURE CHECKS ---")
