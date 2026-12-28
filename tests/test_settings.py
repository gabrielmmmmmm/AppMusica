"""Testes das configurações persistidas (SettingsService)."""

from __future__ import annotations

from app.services.settings_service import SettingsService


def test_get_default_when_absent(db):
    service = SettingsService()
    assert service.get("page_size", 100) == 100
    assert service.get("tema_inexistente") is None


def test_set_and_persist_across_instances(db):
    SettingsService().set("page_size", 200)
    # nova instância lê do banco (sem cache obsoleto)
    fresh = SettingsService()
    fresh.invalidate_cache()
    assert fresh.get("page_size") == 200


def test_update_multiple_values(db):
    service = SettingsService()
    service.update({
        "auto_enrich": False,
        "musicbrainz_enabled": False,
        "cover_quality": "low",
    })
    other = SettingsService()
    other.invalidate_cache()
    assert other.get("auto_enrich") is False
    assert other.get("musicbrainz_enabled") is False
    assert other.get("cover_quality") == "low"


def test_reset_returns_default(db):
    SettingsService().set("page_size", 500)
    service = SettingsService()
    service.reset("page_size")
    service.invalidate_cache()
    assert service.get("page_size", 100) == 100


def test_all_returns_stored_values(db):
    service = SettingsService()
    service.set("theme", "light")
    values = service.all()
    assert values.get("theme") == "light"


def test_booleans_roundtrip(db):
    SettingsService().set("auto_backup_enabled", True)
    service = SettingsService()
    service.invalidate_cache()
    assert service.get("auto_backup_enabled") is True
