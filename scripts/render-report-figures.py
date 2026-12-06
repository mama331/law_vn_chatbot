"""Compile editable TikZ diagrams and export standalone PNG assets."""
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = root / "docs/figures"
temporary = root / "tmp/pdfs/figures"
output = root / "output/figures"
temporary.mkdir(parents=True, exist_ok=True)
output.mkdir(parents=True, exist_ok=True)
for figure in sorted(source.glob("*.tex")):
    if figure.stem == "styles":
        continue
    wrapper = temporary / figure.name
    wrapper.write_text(
        r"\documentclass[border=8pt]{standalone}" "\n"
        r"\usepackage{fontspec}\setmainfont{Times New Roman}" "\n"
        r"\usepackage{tikz}\usetikzlibrary{arrows.meta,positioning,calc}" "\n"
        f"\\input{{{(source / 'styles.tex').as_posix()}}}\n"
        f"\\begin{{document}}\\input{{{figure.as_posix()}}}\\end{{document}}\n",
        encoding="utf-8")
    subprocess.run(["tectonic", str(wrapper), "--outdir", str(temporary)], cwd=root, check=True)
    subprocess.run(["pdftoppm", "-singlefile", "-scale-to", "2000", "-png",
                    str(wrapper.with_suffix(".pdf")), str(output / figure.stem)], cwd=root, check=True)
    print(output / f"{figure.stem}.png")
