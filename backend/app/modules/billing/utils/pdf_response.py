import re

from fastapi.responses import Response


def pdf_response(content: bytes, filename: str) -> Response:
    """A PDF to save, never kept in a cache. Document numbers can be typed by people, so the name keeps safe characters only."""
    name = re.sub(r"[^A-Za-z0-9._-]", "-", filename)
    return Response(content=content, media_type="application/pdf",
                    headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{name}"'})
