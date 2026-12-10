"""把对账单 xlsx 渲染成 PNG 截图：LibreOffice 转 PDF，再用 PyMuPDF 渲染。

这是可选的取证步骤，需要本机安装 LibreOffice；对账与测试本身不依赖它。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def find_soffice() -> str:
    candidates = [
        shutil.which("soffice"),
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/usr/bin/soffice",
        "/usr/local/bin/soffice",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise SystemExit("未找到 LibreOffice（soffice），无法渲染截图")


def convert_to_pdf(xlsx_path: Path, out_dir: Path) -> Path:
    profile_dir = Path(tempfile.mkdtemp(prefix="lo-profile-"))
    cmd = [
        find_soffice(),
        "--headless",
        f"-env:UserInstallation=file:///{profile_dir.as_posix()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(xlsx_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=240)
    pdf_path = out_dir / (xlsx_path.stem + ".pdf")
    if not pdf_path.exists():
        raise SystemExit(f"PDF 未生成: {pdf_path}")
    return pdf_path


def render(pdf_path: Path, out_dir: Path) -> list[Path]:
    import fitz  # PyMuPDF

    outputs: list[Path] = []
    document = fitz.open(pdf_path)
    names = [
        "reconciliation-summary.png",
        "reconciliation-matrix.png",
        "reconciliation-orphans.png",
        "reconciliation-unmatched.png",
        "reconciliation-collisions.png",
    ]
    for index, page in enumerate(document):
        if index >= len(names):
            break
        pixmap = page.get_pixmap(dpi=150)
        target = out_dir / names[index]
        pixmap.save(target)
        outputs.append(target)
    document.close()
    return outputs


def stack_summary_and_matrix(images: list[Path], target: Path) -> Path:
    from PIL import Image

    pages = [Image.open(path).convert("RGB") for path in images]
    width = max(page.width for page in pages)
    gap = 24
    height = sum(page.height for page in pages) + gap * (len(pages) - 1)
    canvas = Image.new("RGB", (width, height), "white")
    top = 0
    for page in pages:
        canvas.paste(page, ((width - page.width) // 2, top))
        top += page.height + gap
    canvas.save(target, optimize=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="渲染对账单截图")
    parser.add_argument("--xlsx", default="evidence/reconciliation-report.xlsx")
    parser.add_argument("--out-dir", default="evidence")
    args = parser.parse_args()

    xlsx_path = PROJECT_ROOT / args.xlsx
    out_dir = PROJECT_ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = convert_to_pdf(xlsx_path, out_dir)
    pages = render(pdf_path, out_dir)
    if len(pages) >= 2:
        combined = stack_summary_and_matrix(pages[:2], out_dir / "reconciliation-report.png")
        print(f"combined={combined}")
    for page in pages:
        print(f"page={page}")
    print(f"pdf={pdf_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
