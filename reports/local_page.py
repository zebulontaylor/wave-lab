"""Publish a standalone report and an optional same-directory revision marker."""

from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile


def replace(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() == text.encode("utf-8"):
        return
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(text)
    if path.exists():
        Path(f.name).chmod(path.stat().st_mode & 0o777)
    Path(f.name).replace(path)


def publish(path, html):
    # Custom copies are standalone. Only the two standard build outputs poll.
    if (path.resolve().parent != Path(__file__).resolve().parents[1] / "build"
            or path.name not in ("surfing.html", "pareto.html")):
        replace(path, html)
        return
    script = Path(__file__).with_name("refresh.js").read_text()
    revision = sha256((html + script).encode()).hexdigest()[:12]
    marker = path.name + ".revision.css"
    page = html.replace("</html>", "<script>\n" + script + "\n</script>\n</html>")
    replace(path, page.replace("BUILD_ID", revision))
    replace(path.with_name(marker), ":root{--wavepipe-revision:r" + revision + "}\n")
