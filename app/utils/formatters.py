"""Utilitários de formatação de dados exibidos na interface."""

from __future__ import annotations


def format_duration(seconds: int | float | None) -> str:
    """Converte segundos em ``m:ss`` (ou ``h:mm:ss`` acima de 1 hora)."""
    if seconds is None or seconds < 0:
        return "—"
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_bitrate(kbps: int | None) -> str:
    return f"{kbps} kbps" if kbps else "—"


def format_year(year: int | None) -> str:
    return str(year) if year else "—"


def format_capacity_gb(gb: int | None) -> str:
    if not gb:
        return "—"
    if gb >= 1000:
        return f"{gb / 1000:.1f} TB"
    return f"{gb} GB"


def format_date(value) -> str:
    """Formata datetime (ou string ISO) no padrão pt-BR; retorna '—' se vazio."""
    if value is None:
        return "—"
    if isinstance(value, str):
        return value[:10]
    return value.strftime("%d/%m/%Y")


def parse_int(value: str | None) -> int | None:
    """Converte string em int; ''/None/válido inválido → None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def parse_duration(value: str | None) -> int | None:
    """Converte ``m:ss``, ``h:mm:ss`` ou número puro em segundos.

    Retorna ``None`` para vazio/inválido (sem lançar exceção).
    """
    if value is None:
        return None
    text = str(value).strip().replace(",", ".")
    if not text:
        return None
    try:
        if ":" in text:
            parts = [int(p) for p in text.split(":")]
            if not 2 <= len(parts) <= 3 or any(p < 0 for p in parts):
                return None
            total = 0
            for part in parts:
                total = total * 60 + part
            return total
        seconds = int(float(text))
        return seconds if seconds >= 0 else None
    except ValueError:
        return None
